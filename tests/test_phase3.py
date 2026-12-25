"""Phase 3 tests: SQLite, Pomodoro, Tasks, System Monitor, Calendar, Notifications, Hub."""

from datetime import datetime, timedelta
from pathlib import Path
from PySide6.QtWidgets import QApplication

from core.calendar_manager import CalendarManager
from core.focus_manager import FocusManager
from core.notification_manager import NotificationManager, NotifyPriority
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from data.database import DatabaseManager
from ui.productivity_hub import ProductivityHub
from ui.settings_window import SettingsWindow
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_database_migrations_backup_and_export(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "test.db")
    assert db.get_schema_version() == 3

    backup_path = db.backup_to(tmp_path / "backup.db")
    assert backup_path.exists()

    export_path = db.export_all_json(tmp_path / "export.json")
    assert export_path.exists()
    db.close()


def test_focus_manager_lifecycle_persistence_and_stats(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "test.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("focus", "auto_transition", False)

    fm = FocusManager(db, cfg)
    fm.start("focus")
    assert fm.status == "running"
    fm.pause()
    assert fm.status == "paused"
    fm.resume()
    assert fm.status == "running"

    # Skip does not record completion
    fm.skip()
    assert fm.get_statistics()["total_sessions"] == 0

    # Complete a focus session
    fm.start("focus")
    fm.complete_current_session()
    stats = fm.get_statistics()
    assert stats["total_sessions"] == 1
    assert stats["today_sessions"] == 1

    # Persistence across restart
    fm.start("focus")
    fm.pause()
    fm.stop()

    fm2 = FocusManager(db, cfg)
    assert fm2.status == "paused"
    assert fm2.session_type == "focus"
    fm2.reset()
    fm2.stop()
    db.close()


def test_task_manager_crud_overdue_and_reminders(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "test.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    tm = TaskManager(db, cfg)

    now = datetime(2026, 12, 10, 10, 0)
    t1 = tm.add_task("Assignment", due_date="2026-12-10", due_time="10:10", priority="high", category="College")
    t2 = tm.add_task("Old Task", due_date="2026-12-09", due_time="09:00", priority="low")

    assert tm.is_overdue(t2, now=now) is True
    assert tm.is_overdue(t1, now=now) is False

    # Reminder triggers once
    rem = tm.check_due_reminders(now=now)
    assert len(rem) == 2
    assert tm.check_due_reminders(now=now) == []

    # Complete & reopen
    tm.complete_task(t1.id)  # type: ignore[arg-type]
    assert tm.get_task(t1.id).completed is True  # type: ignore[union-attr]
    tm.reopen_task(t1.id)  # type: ignore[arg-type]
    assert tm.get_task(t1.id).completed is False  # type: ignore[union-attr]

    tm.delete_task(t2.id)  # type: ignore[arg-type]
    assert len(tm.list_tasks("all")) == 1
    db.close()


def test_system_monitor_readings_and_sustained_alerts(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = SystemMonitor(cfg)
    snap = sm.poll_once(now_monotonic=100.0)
    assert "cpu_percent" in snap
    assert "ram_percent" in snap
    assert "disk_percent" in snap
    assert snap["temperature_c"] == "Unavailable" or isinstance(snap["temperature_c"], float)

    alerts: list[str] = []
    sm.alert_triggered.connect(lambda kind, _msg, _sev: alerts.append(kind))

    # Momentary spike (1 poll) should not alert
    sm._snapshot["cpu_percent"] = 95.0
    sm._evaluate_alerts(now=200.0)
    assert "high_cpu" not in alerts

    # 3 consecutive high polls triggers alert once
    sm._evaluate_alerts(now=210.0)
    sm._evaluate_alerts(now=220.0)
    assert alerts.count("high_cpu") == 1
    # Cooldown prevents immediate repeat
    sm._evaluate_alerts(now=230.0)
    assert alerts.count("high_cpu") == 1


def test_calendar_ics_import_and_reminders(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "test.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    cm = CalendarManager(db, cfg)

    ics_file = tmp_path / "sample.ics"
    ics_file.write_text(
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:evt-1\r\n"
        "SUMMARY:Team Standup\r\n"
        "DTSTART:20261210T103000\r\n"
        "DTEND:20261210T110000\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:evt-2\r\n"
        "SUMMARY:Overlapping Sync\r\n"
        "DTSTART:20261210T103000\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n",
        encoding="utf-8",
    )
    assert cm.import_ics(ics_file) == 2
    # Re-importing same UIDs deduplicates
    assert cm.import_ics(ics_file) == 0

    now = datetime(2026, 12, 10, 10, 20)
    assert len(cm.today_events(now=now)) == 2
    due = cm.check_due_reminders(now=now)
    assert len(due) == 2
    assert cm.check_due_reminders(now=now) == []

    # Invalid ICS raises ValueError
    bad_ics = tmp_path / "bad.ics"
    bad_ics.write_text("not an ics", encoding="utf-8")
    try:
        cm.import_ics(bad_ics)
        assert False, "Expected ValueError"
    except ValueError:
        pass
    db.close()


def test_notification_manager_priority_and_dedup(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)

    sent: list[str] = []
    nm.notify_requested.connect(lambda txt, _d, _m, _e: sent.append(txt))

    assert nm.send("Low msg", priority=NotifyPriority.LOW, dedup_key="k1", now_monotonic=100.0) is True
    # Duplicate key blocked within cooldown
    assert nm.send("Low msg", priority=NotifyPriority.LOW, dedup_key="k1", now_monotonic=110.0) is False
    # Critical overrides active notification
    assert nm.send("Battery 3%!", priority=NotifyPriority.CRITICAL, now_monotonic=101.0) is True
    assert len(sent) == 2


def test_productivity_hub_and_phase3_settings(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "test.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    fm = FocusManager(db, cfg)
    tm = TaskManager(db, cfg)
    cm = CalendarManager(db, cfg)
    sm = SystemMonitor(cfg)

    hub = ProductivityHub(cfg, fm, tm, cm, sm)
    assert hub._tabs.count() == 5

    dlg = SettingsWindow(cfg)
    dlg._spin_focus_min.setValue(30)
    dlg._spin_sys_freq.setValue(12)
    dlg._on_save()

    reloaded = ConfigManager(tmp_path / "settings.json")
    assert reloaded.get("focus", "focus_minutes") == 30
    assert reloaded.get("system", "poll_interval_seconds") == 12

    dlg.close()
    hub.close()
    fm.stop()
    db.close()
