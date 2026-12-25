"""Tests for BehaviorConfig, charging milestones, EventBus, FSM priorities, alerts, and HUD."""

from pathlib import Path
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from core.activity_monitor import ActivityMonitor
from core.event_bus import EventBus, EventPriority
from core.notification_manager import NotificationManager, NotifyPriority, compute_reading_duration_ms
from core.state_machine import CatState, CatStateMachine, FSMMode, Priority
from core.system_monitor import SystemMonitor
from ui.debug_overlay import DebugOverlay
from ui.pomodoro_hud import PomodoroHUD
from ui.speech_bubble import SpeechBubble
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_behavior_config_central_overrides(tmp_path: Path) -> None:
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("behavior", "caret_offset_x_px", 72)
    bcfg = BehaviorConfig.from_config_manager(cfg)
    assert bcfg.caret_offset_x_px == 72
    assert bcfg.physics_fps_ms == 16


def test_charging_milestones_jumps_and_unplug_reset(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    sys_mon = SystemMonitor(cfg)
    milestones: list[tuple[int, int, str]] = []
    sys_mon.charging_milestone.connect(lambda m, exact, msg, _mood: milestones.append((m, exact, msg)))

    # Start plugged at 38% -> no milestone
    sys_mon._snapshot["battery_plugged"] = True
    sys_mon._snapshot["battery_percent"] = 38
    sys_mon._evaluate_alerts(100.0)
    assert milestones == []

    # Jump 38% -> 41% crosses 40% milestone
    sys_mon._snapshot["battery_percent"] = 41
    sys_mon._evaluate_alerts(150.0)
    assert len(milestones) == 1
    assert milestones[0][0] == 40
    assert milestones[0][1] == 41

    # Staying at 42% does NOT re-trigger 40%
    sys_mon._snapshot["battery_percent"] = 42
    sys_mon._evaluate_alerts(200.0)
    assert len(milestones) == 1

    # Unplug resets tracker; plugging back and crossing 40% again triggers once more
    sys_mon._snapshot["battery_plugged"] = False
    sys_mon._snapshot["battery_percent"] = 39
    sys_mon._evaluate_alerts(250.0)
    sys_mon._snapshot["battery_plugged"] = True
    sys_mon._snapshot["battery_percent"] = 40
    sys_mon._evaluate_alerts(300.0)
    assert len(milestones) == 2
    assert milestones[1][0] == 40
    sm.reset_to_idle()


def test_event_bus_priority_and_throttling() -> None:
    _ensure_qapp()
    bus = EventBus()
    assert bus.publish("click", priority=EventPriority.LOW, cooldown_s=2.0, now_monotonic=10.0) is True
    # Throttled within 2.0s
    assert bus.publish("click", priority=EventPriority.LOW, cooldown_s=2.0, now_monotonic=11.0) is False
    assert bus.publish("cat_clipboard", priority=EventPriority.IMPORTANT, now_monotonic=10.5) is True

    first = bus.pop_next()
    assert first is not None and first.kind == "cat_clipboard"
    second = bus.pop_next()
    assert second is not None and second.kind == "click"


def test_fsm_strict_priority_order() -> None:
    sm = CatStateMachine()
    assert sm.mode == FSMMode.IDLE

    assert sm.request_state(CatState.WALKING, Priority.ROAM) is True
    assert sm.mode == FSMMode.ROAM

    assert sm.request_state(CatState.WALKING, Priority.FOLLOW) is True
    assert sm.mode == FSMMode.FOLLOW

    assert sm.request_state(CatState.CURIOUS, Priority.EVENT_REACTION) is True
    assert sm.mode == FSMMode.REACT

    assert sm.request_state(CatState.TYPING, Priority.TYPING) is True
    assert sm.mode == FSMMode.TYPE

    # Follow cannot override typing
    assert sm.request_state(CatState.WALKING, Priority.FOLLOW) is False

    # Alert overrides typing
    assert sm.request_state(CatState.ALERT, Priority.ALERT) is True
    assert sm.mode == FSMMode.ALERT


def test_weighted_idle_picker_no_consecutive_repeat(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    am = ActivityMonitor(cfg, sm, lambda: QRect(100, 100, 128, 146))
    prev = None
    for _ in range(30):
        choice = am._pick_weighted_idle_behavior()
        assert choice != prev
        prev = choice
    am.stop()


def test_reading_duration_dnd_and_important_alerts(tmp_path: Path) -> None:
    _ensure_qapp()
    assert compute_reading_duration_ms("short") == 5000
    long_text = " ".join(["word"] * 40)
    assert compute_reading_duration_ms(long_text) == 8000

    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)

    # DND blocks alerts
    cfg.set("features", "do_not_disturb", True)
    assert nm.send("Hello", priority=NotifyPriority.HIGH, now_monotonic=100.0) is False
    assert nm.send_important("a1", "Important!", now_monotonic=100.0) is False

    cfg.set("features", "do_not_disturb", False)
    assert nm.send_important("a1", "Important!", now_monotonic=105.0) is True
    nm.snooze_alert("a1", now_monotonic=106.0)
    assert nm.send_important("a1", "Important!", now_monotonic=110.0) is False
    nm.acknowledge_alert("a1")
    nm.stop()


def test_hud_debug_overlay_and_persistent_bubble() -> None:
    _ensure_qapp()
    hud = PomodoroHUD()
    hud.update_timer(1500, "focus", "running", QRect(200, 200, 128, 146))
    assert hud.isVisible()
    assert not hud._controls.isVisible()
    hud.hide()

    dbg = DebugOverlay()
    dbg.update_fsm("roam", "walking", 15)
    dbg.update_queue(["[IMPORTANT] cat_clipboard"])
    assert "roam" in dbg._label.text()
    dbg.close()

    bubble = SpeechBubble()
    acked: list[str] = []
    bubble.alert_acknowledged.connect(acked.append)
    bubble.show_important_alert("a99", "Check battery!", QRect(200, 200, 128, 146))
    assert bubble._btn_row.isVisible()
    bubble._btn_ack.click()
    assert acked == ["a99"]
    bubble.close()
