"""Tests for plug-in/out, 5%/10% battery trend steps, notification spacing, fallback badge, and debug triggers."""

from pathlib import Path
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication
from pynput import keyboard

from core.activity_monitor import ActivityMonitor
from core.event_bus import EventBus, EventPriority
from core.keyboard_monitor import KeyboardMonitor
from core.notification_manager import NotificationManager, NotifyPriority
from core.state_machine import CatState, CatStateMachine, Priority
from core.system_monitor import SystemMonitor
from ui.animation_controller import AnimationController
from ui.debug_overlay import DebugOverlay
from ui.pet_window import PetWindow
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_plug_in_out_levels_and_debounce(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = SystemMonitor(cfg)
    plug_events: list[tuple] = []
    sm.power_plug_changed.connect(lambda *args: plug_events.append(args))

    # Initial state at 63% unplugged (baseline)
    sm._snapshot["battery_plugged"] = False
    sm._snapshot["battery_percent"] = 63
    sm._evaluate_alerts(10.0)
    assert plug_events == []

    # Plug in at 63% -> emits ⚡ message
    sm._snapshot["battery_plugged"] = True
    sm._evaluate_alerts(15.0)
    assert len(plug_events) == 1
    assert plug_events[0][0] is True
    assert "63%" in plug_events[0][2] and "⚡" in plug_events[0][2]

    # Loose cable flicker within 1.5s is debounced
    sm._snapshot["battery_plugged"] = False
    sm._evaluate_alerts(15.5)
    assert len(plug_events) == 1

    # Plug out >50% -> relaxed
    sm._snapshot["battery_plugged"] = True
    sm._evaluate_alerts(18.0)
    sm._snapshot["battery_plugged"] = False
    sm._snapshot["battery_percent"] = 63
    sm._evaluate_alerts(20.0)
    assert plug_events[-1][0] is False
    assert plug_events[-1][3] == "relaxed"
    assert plug_events[-1][5] is False

    # Plug out 20..50% -> concerned
    sm._snapshot["battery_plugged"] = True
    sm._evaluate_alerts(25.0)
    sm._snapshot["battery_plugged"] = False
    sm._snapshot["battery_percent"] = 35
    sm._evaluate_alerts(30.0)
    assert plug_events[-1][3] == "concerned"
    assert plug_events[-1][5] is False

    # Plug out <20% -> surprised & important
    sm._snapshot["battery_plugged"] = True
    sm._evaluate_alerts(35.0)
    sm._snapshot["battery_plugged"] = False
    sm._snapshot["battery_percent"] = 15
    sm._evaluate_alerts(40.0)
    assert plug_events[-1][3] == "surprised"
    assert plug_events[-1][5] is True


def test_five_percent_trend_steps_and_wobble_dedup(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = SystemMonitor(cfg)
    steps: list[tuple] = []
    sm.battery_step_reached.connect(lambda *args: steps.append(args))

    # Charging from 42 -> 45 (5% step) -> 46 -> 45 (wobble, no repeat) -> 50 (10% milestone)
    sm._snapshot["battery_plugged"] = True
    sm._snapshot["battery_percent"] = 42
    sm._evaluate_alerts(10.0)
    sm._snapshot["battery_percent"] = 45
    sm._evaluate_alerts(20.0)
    assert len(steps) == 1
    assert steps[0][0] == 45 and "climbing" in steps[0][3]

    sm._snapshot["battery_percent"] = 46
    sm._evaluate_alerts(30.0)
    sm._snapshot["battery_percent"] = 45
    sm._evaluate_alerts(40.0)
    assert len(steps) == 1  # Wobble does not repeat 45%

    sm._snapshot["battery_percent"] = 50
    sm._evaluate_alerts(50.0)
    assert len(steps) == 2
    assert steps[1][0] == 50 and "Halfway there!" in steps[1][3]

    # Unplug at 47 -> drop to 45 -> drop to 20 (important persistent!)
    sm._snapshot["battery_plugged"] = False
    sm._snapshot["battery_percent"] = 47
    sm._evaluate_alerts(60.0)
    sm._snapshot["battery_percent"] = 45
    sm._evaluate_alerts(70.0)
    assert steps[-1][0] == 45 and steps[-1][2] is False and "dropping" in steps[-1][3]
    assert steps[-1][5] is False  # >20% auto-hides

    sm._snapshot["battery_percent"] = 20
    sm._evaluate_alerts(80.0)
    assert steps[-1][0] == 20 and steps[-1][5] is True  # <=20% persistent


def test_high_priority_notification_not_swallowed_by_low_chat(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)
    emitted: list[tuple[str, int]] = []
    nm.notify_requested.connect(lambda txt, dur, _m, _e: emitted.append((txt, dur)))

    assert nm.send("Idle chat", priority=NotifyPriority.LOW, now_monotonic=100.0) is True
    # HIGH notification 1s later must override LOW without being dropped by min_spacing_s
    assert nm.send(
        "Plugged in! Charging at 63% ⚡",
        priority=NotifyPriority.HIGH,
        dedup_key="power_plug_True",
        duration_ms=4000,
        now_monotonic=101.0,
    ) is True
    assert len(emitted) == 2
    assert emitted[1][1] == 4000
    nm.stop()


def test_event_fallback_badge_when_cat_cannot_interrupt(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    bus = EventBus()
    am = ActivityMonitor(cfg, sm, lambda: QRect(100, 100, 128, 146), event_bus=bus)

    feedback: list[tuple[str, str, bool]] = []
    am.event_feedback.connect(lambda b, e, r: feedback.append((b, e, r)))

    # Put cat into TYPING (higher priority than EVENT_REACTION)
    sm.request_state(CatState.TYPING, Priority.TYPING)
    bus.publish("clipboard_action", {"action": "copy", "item_kind": "image"}, priority=EventPriority.NORMAL)
    am._process_event_queue()

    assert len(feedback) == 1
    assert feedback[0][0] == "Copy img!"
    assert feedback[0][2] is False  # cat couldn't animate, fallback badge triggered

    # Verify PetWindow renders fallback badge cleanly
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    ctrl = AnimationController(assets_dir)
    win = PetWindow(cfg, sm, ctrl)
    win.show_event_badge("Copy img!", 1500)
    assert win._badge_text == "Copy img!"
    ctrl.stop()
    win.close()
    am.stop()


def test_keyboard_ctrl_shortcuts_detected_via_ctrl_char() -> None:
    _ensure_qapp()
    km = KeyboardMonitor()
    seen: list[str] = []
    km.shortcut_detected.connect(seen.append)
    km._internal_shortcut.disconnect()
    km._internal_shortcut.connect(seen.append)

    km._on_press(keyboard.Key.ctrl_l)
    km._on_press(keyboard.KeyCode.from_char("\x03"))  # Ctrl+C
    km._on_press(keyboard.KeyCode.from_char("\x16"))  # Ctrl+V
    km._on_press(keyboard.KeyCode.from_char("\x17"))  # Ctrl+W
    km._on_release(keyboard.Key.ctrl_l)
    assert seen == ["copy", "paste", "tab_closed"]


def test_debug_overlay_test_event_triggers() -> None:
    _ensure_qapp()
    dbg = DebugOverlay()
    fired: list[str] = []
    dbg.trigger_test_event_requested.connect(fired.append)
    for ev in ("notification", "tab_closed", "click", "copy", "paste", "plug_in", "plug_out", "battery_step"):
        dbg.trigger_test_event_requested.emit(ev)
    assert len(fired) == 8
    dbg.close()
