"""Tests for Digital Wellbeing SQLite tracking, live Statistics UI, and genuine click logic."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication
from pynput import keyboard

from core.activity_monitor import ActivityMonitor
from core.calendar_manager import CalendarManager
from core.environment_monitor import EnvironmentMonitor
from core.event_bus import EventBus, EventPriority
from core.focus_manager import FocusManager
from core.keyboard_monitor import KeyboardMonitor
from core.notification_manager import NotificationManager, NotifyPriority
from core.state_machine import CatState, CatStateMachine
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from core.ui_inspector import (
    UIA_BUTTON,
    UIA_HYPERLINK,
    UIA_PANE,
    UIA_TABITEM,
    UIA_TEXT,
    classify_uia_control_type,
)
from core.wellbeing_manager import WellbeingManager, format_duration_short
from data.database import DatabaseManager
from data.migrations import v1_initial
from ui.productivity_hub import ProductivityHub
from ui.statistics_window import StatisticsWidget
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_v2_migration_preserves_v1_data(tmp_path: Path) -> None:
    db_path = tmp_path / "upgrade.db"
    # Create v1 database manually with an existing task
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    v1_initial.apply(conn)
    conn.execute(
        "INSERT INTO schema_version (version, applied_at) VALUES (1, '2026-12-10T10:00:00')"
    )
    conn.execute(
        "INSERT INTO tasks (title, created_at, updated_at) VALUES ('Old task', '2026-12-10T10:00:00', '2026-12-10T10:00:00')"
    )
    conn.commit()
    conn.close()

    # Re-open with DatabaseManager -> auto-migrates without losing v1 data
    db = DatabaseManager(db_path)
    assert db.get_schema_version() == 4
    row = db.query_one("SELECT title FROM tasks WHERE title = 'Old task'")
    assert row is not None and row["title"] == "Old task"
    tbl = db.query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='daily_wellbeing'"
    )
    assert tbl is not None
    db.close()


def test_wellbeing_manager_tracks_and_persists(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "wb.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    today = datetime.now().strftime("%Y-%m-%d")

    wb = WellbeingManager(
        db,
        lambda: 5.0,
        cfg,
        active_idle_cutoff_s=60.0,
        start_timer=False,
    )
    wb.record_sample(idle_sec=3.0, dt_seconds=120, day_date=today)
    wb.record_sample(idle_sec=10.0, dt_seconds=60, day_date=today)
    wb.record_sample(idle_sec=75.0, dt_seconds=45, day_date=today)
    wb.record_sleep_entered()
    wb.flush()

    summary = wb.get_summary()
    assert summary["today_active_seconds"] == 180
    assert summary["today_idle_seconds"] == 45
    assert summary["today_sleep_count"] == 1
    assert summary["longest_streak_seconds"] == 180
    assert summary["current_streak_seconds"] == 0
    assert format_duration_short(180) == "3m 0s"
    wb.stop()

    # Reload from SQLite
    wb2 = WellbeingManager(db, lambda: 0.0, cfg, start_timer=False)
    s2 = wb2.get_summary()
    assert s2["today_active_seconds"] == 180
    assert s2["today_idle_seconds"] == 45
    assert s2["today_sleep_count"] == 1
    wb2.stop()
    db.close()


def test_statistics_widget_displays_live_wellbeing_and_hub_refresh(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "stats.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    fm = FocusManager(db, cfg)
    tm = TaskManager(db, cfg)
    cm = CalendarManager(db, cfg)
    sm = SystemMonitor(cfg)
    wb = WellbeingManager(db, lambda: 1.0, cfg, start_timer=False)

    wb.record_sample(idle_sec=2.0, dt_seconds=150)
    wb.record_sample(idle_sec=90.0, dt_seconds=70)
    wb.flush()

    hub = ProductivityHub(cfg, fm, tm, cm, sm, wb)
    stats_w: StatisticsWidget = hub.stats_tab
    hub.open_tab(4)
    assert stats_w._lbl_active_today.text() == "2m 30s"
    assert stats_w._lbl_idle_today.text() == "1m 10s"

    # Update live counters and confirm UI updates automatically via signal
    wb.record_sample(idle_sec=2.0, dt_seconds=30)
    assert stats_w._lbl_active_today.text() == "3m 0s"

    hub.close()
    wb.stop()
    fm.stop()
    db.close()


def test_uia_control_type_classification() -> None:
    assert classify_uia_control_type(UIA_BUTTON) == "button"
    assert classify_uia_control_type(UIA_HYPERLINK) == "link"
    assert classify_uia_control_type(UIA_TABITEM) == "tab"
    assert classify_uia_control_type(UIA_TEXT) == "none"
    assert classify_uia_control_type(UIA_PANE) == "none"


def test_ui_inspector_safe_outside_windows(monkeypatch) -> None:
    import ctypes
    import importlib
    import sys
    import core.ui_inspector as mod

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delattr(ctypes, "WINFUNCTYPE", raising=False)
    reloaded = importlib.reload(mod)
    insp = reloaded.UIClickInspector()
    assert insp.inspect_point(10, 10) == "none"
    insp.shutdown()

    # Restore original Windows module state after monkeypatch reverts
    monkeypatch.undo()
    importlib.reload(mod)


def test_genuine_click_only_reacts_to_buttons_links_tabs(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig(event_click_cooldown_s=0.0)
    sm = CatStateMachine()
    bus = EventBus()

    def _mock_inspector(x: int, _y: int) -> str:
        if x == 300:
            return "button"
        if x == 400:
            return "link"
        if x == 500:
            return "tab"
        return "none"

    am = ActivityMonitor(
        cfg,
        sm,
        lambda: QRect(100, 100, 128, 146),
        event_bus=bus,
        behavior_config=bcfg,
        click_inspector=_mock_inspector,
    )

    badges: list[str] = []
    messages: list[tuple[str, str]] = []
    eyes: list[tuple[int, int]] = []
    am.event_feedback.connect(lambda badge, _eff, _ok: badges.append(badge))
    am.event_message_requested.connect(lambda kind, txt, _eff, _dur: messages.append((kind, txt)))
    am.eye_target_changed.connect(lambda ex, ey: eyes.append((ex, ey)))

    # 1. Random click at empty place -> does NOTHING (no event, no eye change, no badge, no message)
    am._on_mouse_clicked(900, 700, "left")
    assert bus.snapshot_queue() == []
    am._process_event_queue()
    assert sm.state == CatState.IDLE
    assert badges == []
    assert messages == []
    assert eyes == []

    # 2. Clicking an actual button -> CURIOUS + Button! + message
    am._on_mouse_clicked(300, 200, "left")
    am._process_event_queue()
    assert sm.state == CatState.CURIOUS
    assert badges[-1] == "Button!"
    assert messages[-1][0] == "button_clicked" and len(messages[-1][1]) > 0

    # 3. Clicking an actual link -> EXCITED + Link! + message
    sm.request_state(CatState.IDLE, force=True)
    am._on_mouse_clicked(400, 200, "left")
    am._process_event_queue()
    assert sm.state == CatState.EXCITED
    assert badges[-1] == "Link!"
    assert messages[-1][0] == "link_clicked" and "link" in messages[-1][1].lower()

    # 4. Clicking an actual tab -> CURIOUS + Tab! + message
    sm.request_state(CatState.IDLE, force=True)
    am._on_mouse_clicked(500, 200, "left")
    am._process_event_queue()
    assert sm.state == CatState.CURIOUS
    assert badges[-1] == "Tab!"
    assert messages[-1][0] == "tab_clicked" and len(messages[-1][1]) > 0

    # 5. Debug trigger ("source": "debug") still emits interactive feedback
    sm.request_state(CatState.IDLE, force=True)
    bus.publish("click", {"pos": QPoint(164, 173), "source": "debug"}, priority=EventPriority.NORMAL)
    am._process_event_queue()
    assert badges[-1] in ("Button!", "Pounce!")
    assert messages[-1][0] == "click"

    am.stop()


def test_keyboard_and_window_lifecycle_events_emit_messages(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig(event_window_cooldown_s=0.0)
    bus = EventBus()
    sm = CatStateMachine()
    env = EnvironmentMonitor(cfg, bcfg, bus)

    # Window lifecycle tracking via process_window_snapshot
    assert env.process_window_snapshot({10: (False, False)}, fg_hwnd=10, now_monotonic=1.0) == []
    assert env.process_window_snapshot({10: (True, False)}, fg_hwnd=10, now_monotonic=2.0) == ["window_maximized"]
    assert env.process_window_snapshot({10: (False, True)}, fg_hwnd=10, now_monotonic=3.0) == ["window_minimized"]
    assert env.process_window_snapshot({10: (False, False)}, fg_hwnd=10, now_monotonic=4.0) == ["window_restored"]
    assert env.process_window_snapshot({10: (False, False), 20: (False, False)}, fg_hwnd=20, now_monotonic=5.0) == ["window_opened"]
    assert env.process_window_snapshot({10: (False, False)}, fg_hwnd=10, now_monotonic=6.0) == ["window_closed"]
    assert env.process_window_snapshot({10: (False, False)}, fg_hwnd=10, fg_is_new_tab=True, now_monotonic=7.0) == ["tab_opened"]

    # Process all queued window events through ActivityMonitor -> messages emitted
    am = ActivityMonitor(cfg, sm, lambda: QRect(100, 100, 128, 146), event_bus=bus, behavior_config=bcfg)
    msgs: list[tuple[str, str]] = []
    am.event_message_requested.connect(lambda kind, txt, _e, _d: msgs.append((kind, txt)))
    while bus.snapshot_queue():
        am._process_event_queue()
    kinds = [k for k, _ in msgs]
    assert kinds == [
        "window_maximized",
        "window_minimized",
        "window_restored",
        "window_opened",
        "window_closed",
        "tab_opened",
    ]
    am.stop()
    env.stop()

    # Shortcuts Ctrl+T, Ctrl+N, Alt+F4
    km = KeyboardMonitor()
    seen: list[str] = []
    km._internal_shortcut.disconnect()
    km._internal_shortcut.connect(seen.append)
    km._on_press(keyboard.Key.ctrl_l)
    km._on_press(keyboard.KeyCode.from_char("\x14"))  # Ctrl+T
    km._on_press(keyboard.KeyCode.from_char("\x0e"))  # Ctrl+N
    km._on_release(keyboard.Key.ctrl_l)
    km._on_press(keyboard.Key.alt_l)
    km._on_press(keyboard.Key.f4)
    km._on_release(keyboard.Key.alt_l)
    assert seen == ["tab_opened", "window_opened", "window_closed"]


def test_notification_manager_allows_ui_event_messages_and_updates_normal_bubble(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", True)
    cfg.set("reminders", "quiet_hours_start", "00:00")
    cfg.set("reminders", "quiet_hours_end", "23:59")
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)

    emitted: list[str] = []
    nm.notify_requested.connect(lambda txt, _d, _m, _e: emitted.append(txt))

    assert nm.send(
        "Clicked a button!",
        priority=NotifyPriority.NORMAL,
        dedup_key="ui_event_button_clicked",
        dedup_cooldown_s=2.0,
        min_spacing_s=0.8,
        duration_ms=3200,
        now_monotonic=100.0,
    ) is True
    assert nm.send(
        "Maximized! Full screen focus!",
        priority=NotifyPriority.NORMAL,
        dedup_key="ui_event_window_maximized",
        dedup_cooldown_s=2.0,
        min_spacing_s=0.8,
        duration_ms=3200,
        now_monotonic=101.0,
    ) is True
    assert len(emitted) == 2
    nm.stop()
