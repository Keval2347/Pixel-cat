"""Tests for offline pattern CommandParser, persistent SQLite reminders, missed startup alerts, and priority palettes."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from core.command_parser import CommandParser, CommandSpec, CommandResult
from core.reminder_manager import ReminderManager
from data.database import DatabaseManager
from ui.speech_bubble import PRIORITY_PALETTES, SpeechBubble
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_command_parser_reminders_and_case_whitespace_insensitive() -> None:
    parser = CommandParser()
    now = datetime(2026, 12, 25, 16, 30)

    r1 = parser.parse("   ReMiNd   Me   In   15   MiN   to   drink water  ", now=now)
    assert r1.ok is True and r1.kind == "add_reminder"
    assert r1.params["text"] == "drink water"
    assert r1.params["due_at"] == datetime(2026, 12, 25, 16, 45)
    assert "4:45 PM" in r1.message

    r2 = parser.parse("remind me in 2 hours to stretch", now=now)
    assert r2.ok is True and r2.kind == "add_reminder"
    assert r2.params["due_at"] == datetime(2026, 12, 25, 18, 30)

    # Clock time ahead today
    r3 = parser.parse("remind me at 6:30 pm to call home", now=now)
    assert r3.ok is True and r3.kind == "add_reminder"
    assert r3.params["due_at"] == datetime(2026, 12, 25, 18, 30)
    assert "6:30 PM" in r3.message

    # Clock time already passed today -> rolls cleanly to tomorrow
    r4 = parser.parse("remind me at 9:00 am to take meds", now=now)
    assert r4.ok is True and r4.params["due_at"] == datetime(2026, 12, 26, 9, 0)
    assert "tomorrow" in r4.message.lower()


def test_command_parser_productivity_confirmation_and_extensibility() -> None:
    parser = CommandParser()

    assert parser.parse("start pomodoro").kind == "pomodoro_start"
    assert parser.parse("PAUSE").kind == "pomodoro_pause"
    assert parser.parse("stop").kind == "pomodoro_stop"
    assert parser.parse("show my report").kind == "show_report"
    assert parser.parse("show reminders").kind == "show_reminders"
    assert parser.parse("HELP").kind == "help"
    assert "remind me" in parser.help_text().lower()

    add_t = parser.parse("add task Prepare viva notes high")
    assert add_t.ok is True and add_t.kind == "add_task"
    assert add_t.params["title"] == "Prepare viva notes"
    assert add_t.params["priority"] == "high"

    cancel_r = parser.parse("cancel reminder water")
    assert cancel_r.ok is True and cancel_r.kind == "cancel_reminder"
    assert cancel_r.needs_confirmation is True

    ev = parser.parse("add event Viva Demo on 2026-12-28 at 10:30 am")
    assert ev.ok is True and ev.kind == "add_event"
    assert ev.params == {"title": "Viva Demo", "event_date": "2026-12-28", "start_time": "10:30"}
    assert parser.parse("what time is it").kind == "current_time"
    assert parser.parse("open tasks").params["tab"] == 1

    del_t = parser.parse("delete task Prepare viva notes")
    assert del_t.ok is True and del_t.kind == "delete_task"
    assert del_t.needs_confirmation is True

    # Extensible future handler registration (e.g., weather)
    parser.register(
        CommandSpec(
            "weather",
            "weather",
            "Check weather",
            ("weather",),
            lambda norm, _r, _n: CommandResult(True, "weather") if norm == "weather" else None,
        )
    )
    assert parser.parse("weather").kind == "weather"


def test_command_parser_wrong_inputs_return_confused_never_guess() -> None:
    parser = CommandParser()

    for bad in (
        "",
        "   ",
        "remind me",
        "remind me in 15 min",
        "remind me at 99:99 pm to test",
        "add task",
        "do my taxes please",
        "blah blah random",
    ):
        res = parser.parse(bad)
        assert res.ok is False
        assert res.kind == "error"
        assert res.is_confused is True
        assert len(res.message) > 5


def test_custom_reminders_survive_restart_and_missed_fires_once(tmp_path: Path) -> None:
    _ensure_qapp()
    db_path = tmp_path / "rem.db"
    cfg = ConfigManager(tmp_path / "settings.json")
    db1 = DatabaseManager(db_path)
    rm1 = ReminderManager(cfg, can_interrupt_fn=lambda: True, db=db1)

    t0 = datetime(2026, 12, 25, 16, 0)
    rem = rm1.schedule_custom_reminder("drink water", t0 + timedelta(minutes=15), now=t0)
    assert rem.id is not None
    rm1.stop()
    db1.close()

    # Reopen after the reminder time already passed -> missed reminder fires ONCE on startup
    db2 = DatabaseManager(db_path)
    rm2 = ReminderManager(cfg, can_interrupt_fn=lambda: True, db=db2)
    missed_seen: list[tuple[str, bool]] = []
    rm2.custom_reminder_due.connect(lambda r, is_missed: missed_seen.append((r.text, is_missed)))

    later = t0 + timedelta(minutes=30)
    missed = rm2.check_missed_reminders(now=later)
    assert len(missed) == 1
    assert missed_seen == [("drink water", True)]
    # Checking again does NOT spam a duplicate missed popup
    assert rm2.check_missed_reminders(now=later + timedelta(minutes=1)) == []

    # Snooze then complete/cancel persists properly
    rm2.snooze_custom_reminder(rem.id, minutes=5, now=later)
    assert len(rm2.list_pending_custom_reminders()) == 1
    assert rm2.check_custom_reminders(now=later + timedelta(minutes=6))[0].id == rem.id
    rm2.complete_custom_reminder(rem.id)
    assert rm2.list_pending_custom_reminders() == []

    rm2.stop()
    db2.close()


def test_speech_bubble_priority_colors_and_done_button() -> None:
    _ensure_qapp()
    b = SpeechBubble()
    for lvl in ("low", "normal", "high", "critical"):
        assert lvl in PRIORITY_PALETTES
        b.show_important_alert("id", f"Msg {lvl}", QRect(200, 200, 128, 146), priority_level=lvl, ack_label="Done")
        assert b._priority_level == lvl
        assert b._btn_ack.text() == "Done"
    b.close()


def test_global_hotkey_parsing_and_settings_persistence(tmp_path: Path) -> None:
    from PySide6.QtGui import QKeySequence
    from core.hotkey_manager import MOD_ALT, MOD_CONTROL, MOD_SHIFT, parse_shortcut_string
    from ui.settings_window import SettingsWindow

    _ensure_qapp()
    assert parse_shortcut_string("Ctrl+Shift+Space") == (MOD_CONTROL | MOD_SHIFT, 0x20)
    assert parse_shortcut_string("Ctrl+Alt+C") == (MOD_CONTROL | MOD_ALT, ord("C"))
    assert parse_shortcut_string("F9") == (0, 0x78)
    assert parse_shortcut_string("") is None
    assert parse_shortcut_string("BadKey+12345") is None

    cfg = ConfigManager(tmp_path / "settings.json")
    dlg = SettingsWindow(cfg)
    dlg._edit_cmd_hotkey.setKeySequence(QKeySequence("Ctrl+Alt+K"))
    dlg._on_save()
    reloaded = ConfigManager(tmp_path / "settings.json")
    assert reloaded.get("hotkeys", "command_box") == "Ctrl+Alt+K"
    dlg.close()


def test_command_box_execution_confirmation_picker_and_cat_button(tmp_path: Path) -> None:
    from PySide6.QtCore import Qt
    from core.calendar_manager import CalendarManager
    from core.command_executor import CommandExecutor
    from core.focus_manager import FocusManager
    from core.state_machine import CatState, CatStateMachine
    from core.system_monitor import SystemMonitor
    from core.task_manager import TaskManager
    from ui.animation_controller import AnimationController
    from ui.command_box import CommandBox
    from ui.effects_controller import EffectsController
    from ui.pet_window import PetWindow

    _ensure_qapp()
    db = DatabaseManager(tmp_path / "cmdbox.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    effects = EffectsController(assets_dir, cfg)
    ctrl = AnimationController(assets_dir)
    pet = PetWindow(cfg, sm, ctrl, effects)

    rm = ReminderManager(cfg, lambda: True, db=db)
    fm = FocusManager(db, cfg)
    tm = TaskManager(db, cfg)
    cm = CalendarManager(db, cfg)
    sys_mon = SystemMonitor(cfg)
    parser = CommandParser()

    opened_reports: list[bool] = []
    bubbles: list[str] = []
    ex = CommandExecutor(
        parser=parser,
        config=cfg,
        state_machine=sm,
        effects=effects,
        reminders=rm,
        focus=fm,
        tasks=tm,
        calendar=cm,
        system=sys_mon,
        notify_bubble_fn=bubbles.append,
        open_report_fn=lambda: opened_reports.append(True),
    )
    box = CommandBox(ex)
    box.open_near(pet.geometry())

    # 1. Wrong input makes cat confused & never adds fake reminders
    box._input.setText("abracadabra nonsense")
    box._on_submit()
    assert sm.state == CatState.CONFUSED
    assert "help" in box._lbl_output.text().lower()
    assert rm.list_pending_custom_reminders() == []

    # 2. Schedule 2 reminders, pick from list & verify "No" keeps, "Yes" cancels
    box._input.setText("remind me in 15 min to drink water")
    box._on_submit()
    box._input.setText("remind me in 20 min to stretch back")
    box._on_submit()
    assert len(rm.list_pending_custom_reminders()) == 2

    box._input.setText("cancel reminder")
    box._on_submit()
    assert box._list.isVisible() and box._list.count() == 2

    # Pick first reminder -> asks Yes/No BEFORE cancelling
    box._on_choice_picked(box._list.item(0))
    assert box._confirm_row.isVisible()
    assert len(rm.list_pending_custom_reminders()) == 2

    box._btn_no.click()
    assert len(rm.list_pending_custom_reminders()) == 2

    # Cancel specific reminder and click Yes -> now cancelled
    box._input.setText("cancel reminder water")
    box._on_submit()
    assert box._confirm_row.isVisible()
    box._btn_yes.click()
    assert len(rm.list_pending_custom_reminders()) == 1

    # 3. Pomodoro + add task + show my report
    box._input.setText("start pomodoro")
    box._on_submit()
    assert fm.status == "running"
    box._input.setText("pause")
    box._on_submit()
    assert fm.status == "paused"
    box._input.setText("stop")
    box._on_submit()
    assert fm.status == "idle"

    box._input.setText("add task Practice tree traversal")
    box._on_submit()
    assert len(tm.list_tasks("pending")) == 1

    box._input.setText("show my report")
    box._on_submit()
    assert opened_reports == [True]

    # 4. Cat button near cat emits command_box_requested; Esc closes box
    btn_clicked: list[bool] = []
    pet.command_box_requested.connect(lambda: btn_clicked.append(True))
    pet._btn_cmd.click()
    assert btn_clicked == [True]

    box.close_box()
    assert not box.isVisible()

    pet.close()
    ctrl.stop()
    effects.stop()
    rm.stop()
    fm.stop()
    db.close()
