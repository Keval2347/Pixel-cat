"""Tests for stationary clickable alerts, 3-day task reminder cutoff, and 15-day auto-pruning."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from core.activity_monitor import ActivityMonitor
from core.calendar_manager import CalendarManager
from core.focus_manager import FocusManager
from core.mood_engine import MoodEngine
from core.notification_manager import NotificationManager
from core.personality_manager import PersonalityManager
from core.productivity_manager import ProductivityManager
from core.state_machine import CatStateMachine
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from data.database import DatabaseManager
from ui.effects_controller import EffectsController
from ui.speech_bubble import SpeechBubble
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_alert_mode_priority_speeds_hover_freeze_and_button_labels(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    am = ActivityMonitor(cfg, sm, lambda: QRect(300, 300, 128, 146))
    bubble = SpeechBubble()

    frozen = [False]
    am.set_alert_freeze_checker(lambda: frozen[0])

    moved_positions: list[tuple[int, int]] = []
    am.move_to_requested.connect(lambda x, y: moved_positions.append((x, y)))

    # 1. Balanced patrol stays within tight readable zone when cursor is away
    bubble.show_important_alert(
        "crem_1",
        "Reminder: drink water",
        QRect(300, 300, 128, 146),
        priority_level="high",
        ack_label="Done",
    )
    am.start_alert_pester("crem_1", priority_level="high")
    for _ in range(15):
        am._motion.on_physics_tick()
    assert len(moved_positions) > 0
    assert all(abs(x - 300) <= 68 for x, _ in moved_positions)
    assert bubble._btn_ack.text() == "Done"

    # 2. Hovering near bubble/cat freezes motion immediately so clicking Done/Snooze never misses
    count_before_freeze = len(moved_positions)
    frozen[0] = True
    for _ in range(10):
        am._motion.on_physics_tick()
    assert len(moved_positions) == count_before_freeze

    acked: list[str] = []
    bubble.alert_acknowledged.connect(acked.append)
    bubble._btn_ack.click()
    assert acked == ["crem_1"]
    assert not bubble.isVisible()

    bubble.close()
    am.stop()


def test_important_alerts_queue_sequentially_and_resolve_on_task_complete(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "alerts.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)

    csm = CatStateMachine()
    mood = MoodEngine(cfg)
    pers = PersonalityManager(cfg)
    effects = EffectsController(Path(__file__).resolve().parent.parent / "assets", cfg)
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)
    fm = FocusManager(db, cfg)
    tm = TaskManager(db, cfg)
    cal = CalendarManager(db, cfg)
    sm = SystemMonitor(cfg)
    pm = ProductivityManager(cfg, csm, mood, pers, effects, nm, fm, tm, cal, sm)

    shown: list[str] = []
    resolved: list[str] = []
    nm.important_alert_requested.connect(lambda aid, _t, _e: shown.append(aid))
    nm.important_alert_resolved.connect(resolved.append)

    now = datetime(2026, 12, 25, 18, 0)
    t1 = tm.add_task("High task 1", due_date="2026-12-25", due_time="18:05", priority="high")
    t2 = tm.add_task("High task 2", due_date="2026-12-25", due_time="18:05", priority="high")

    tm.check_due_reminders(now=now)
    # Only one alert displayed at a time so t1 isn't immediately overwritten by t2
    assert shown == [f"task_{t1.id}"]

    # Completing t1 resolves its alert and automatically promotes t2
    tm.complete_task(t1.id)  # type: ignore[arg-type]
    assert f"task_{t1.id}" in resolved
    assert shown == [f"task_{t1.id}", f"task_{t2.id}"]

    pm.stop()
    nm.stop()
    effects.stop()
    fm.stop()
    db.close()


def test_task_today_without_time_not_overdue_and_3day_cutoff_and_15day_autodelete(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "prune.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    tm = TaskManager(db, cfg)

    now = datetime(2026, 12, 25, 18, 40)

    # 1. Task added for today without explicit due_time -> NOT treated as overdue on due date
    t_today = tm.add_task("Study today", due_date="2026-12-25", due_time=None, priority="high")
    # 2. Task from 2 days ago -> inside 3-day window -> triggers as overdue
    t_2d = tm.add_task("2d old", due_date=(now.date() - timedelta(days=2)).strftime("%Y-%m-%d"), due_time="10:00", priority="medium")
    # 3. Task from 5 days ago -> ignored (> 3 days), kept in DB until day 15
    t_5d = tm.add_task("5d ignored", due_date=(now.date() - timedelta(days=5)).strftime("%Y-%m-%d"), due_time="10:00", priority="high")
    # 4. Task from 15 days ago -> automatically deleted from DB on check
    t_15d = tm.add_task("15d stale", due_date=(now.date() - timedelta(days=15)).strftime("%Y-%m-%d"), priority="high")
    # 5. Completed task completed 20 days ago -> automatically deleted from DB
    t_done_old = tm.add_task("Old completed", due_date="2026-12-25", priority="low")
    db.execute(
        "UPDATE tasks SET completed = 1, completed_at = ?, updated_at = ? WHERE id = ?",
        ((now - timedelta(days=20)).isoformat(timespec="seconds"), (now - timedelta(days=20)).isoformat(timespec="seconds"), t_done_old.id),
    )

    events: list[tuple[int, bool]] = []
    tm.reminder_due.connect(lambda task, ov: events.append((task.id, ov)))

    tm.check_due_reminders(now=now)

    assert (t_today.id, False) in events  # triggered today, NOT marked overdue!
    assert (t_2d.id, True) in events      # triggered within last 3 days
    assert all(tid != t_5d.id for tid, _ in events)   # ignored (> 3 days)
    assert all(tid != t_15d.id for tid, _ in events)  # deleted (>= 15 days)

    assert tm.get_task(t_5d.id) is not None        # still kept before 15 days
    assert tm.get_task(t_15d.id) is None           # auto-deleted after 15 days
    assert tm.get_task(t_done_old.id) is None      # old completed task auto-deleted
    db.close()
