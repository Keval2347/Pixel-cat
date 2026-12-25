"""Tests for Part 2 Fun Features (5-8) and Part 3 Useful Features (9-11)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtWidgets import QApplication

from core.calendar_manager import CalendarManager
from core.focus_manager import FocusManager
from core.fun_features import FunFeaturesManager
from core.mood_engine import Mood, MoodEngine
from core.notification_manager import NotificationManager
from core.personality_manager import PersonalityManager
from core.productivity_manager import ProductivityManager
from core.state_machine import CatStateMachine
from core.stuck_helper import StuckHelperManager
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from core.wellbeing_manager import WellbeingManager
from data.database import DatabaseManager
from ui.calendar_window import CalendarWidget
from ui.effects_controller import EffectsController
from ui.report_card_window import DailyReportCardDialog, build_daily_report
from ui.settings_window import SettingsWindow
from ui.stuck_helper_dialog import StuckHelperDialog
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_fun_stack(tmp_path: Path):
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    sm = CatStateMachine()
    mood = MoodEngine(cfg)
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    effects = EffectsController(assets_dir, cfg)
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)
    fun = FunFeaturesManager(cfg, sm, mood, effects, nm)
    return cfg, sm, mood, effects, nm, fun


def test_viva_mode_stares_varies_questions_and_respects_toggle(tmp_path: Path) -> None:
    cfg, sm, mood, effects, nm, fun = _make_fun_stack(tmp_path)
    sent: list[str] = []
    nm.notify_requested.connect(lambda txt, _d, _m, _e: sent.append(txt))

    q1 = fun.trigger_viva(immediate=True)
    nm.dismiss_current()
    q2 = fun.trigger_viva(immediate=True)
    assert q1 is not None and q2 is not None and q1 != q2
    assert len(sent) == 2

    cfg.set("features", "viva_mode_enabled", False)
    assert fun.trigger_viva(immediate=True) is None

    fun.stop()
    nm.stop()
    effects.stop()


def test_copy_paste_judge_burst_and_toggle(tmp_path: Path) -> None:
    cfg, sm, mood, effects, nm, fun = _make_fun_stack(tmp_path)
    # Two pastes are fine, third rapid paste triggers judge
    assert fun.on_clipboard_action("paste", now_monotonic=10.0) is None
    assert fun.on_clipboard_action("paste", now_monotonic=12.0) is None
    quip1 = fun.on_clipboard_action("paste", now_monotonic=14.0)
    assert quip1 is not None

    # After cooldown, next burst picks a different quip
    nm.dismiss_current()
    fun.on_clipboard_action("paste", now_monotonic=70.0)
    fun.on_clipboard_action("paste", now_monotonic=71.0)
    quip2 = fun.on_clipboard_action("paste", now_monotonic=72.0)
    assert quip2 is not None and quip2 != quip1

    cfg.set("features", "copy_paste_judge_enabled", False)
    assert fun.on_clipboard_action("paste", now_monotonic=200.0) is None

    fun.stop()
    nm.stop()
    effects.stop()


def test_chai_break_shows_cup_and_respects_toggle(tmp_path: Path) -> None:
    cfg, sm, mood, effects, nm, fun = _make_fun_stack(tmp_path)
    assert fun.on_activity_streak(2700, now_monotonic=100.0) is not None
    assert effects.current_effect_pixmap() is not None
    assert effects._active_effect == "chai"

    cfg.set("features", "chai_break_enabled", False)
    assert fun.trigger_chai_break(force=True, now_monotonic=5000.0) is None

    fun.stop()
    nm.stop()
    effects.stop()


def test_uttarayan_jan_14_kite_chase_and_toggle(tmp_path: Path) -> None:
    cfg, sm, mood, effects, nm, fun = _make_fun_stack(tmp_path)
    chases: list[bool] = []
    fun.kite_chase_requested.connect(lambda: chases.append(True))

    # Non-festival date
    assert fun.check_festival(date(2026, 7, 20)) is None
    assert chases == []

    # 14 January -> Uttarayan!
    assert fun.check_festival(date(2026, 1, 14)) == "uttarayan"
    assert len(chases) == 1
    assert effects._active_effect == "kite"

    cfg.set("features", "festival_mode_enabled", False)
    assert fun.check_festival(date(2026, 1, 14)) is None

    fun.stop()
    nm.stop()
    effects.stop()


def test_exam_countdown_seriousness_and_calendar_widget(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "exam.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    cal = CalendarManager(db, cfg)
    fm = FocusManager(db, cfg)
    tm = TaskManager(db, cfg)
    sm = SystemMonitor(cfg)
    csm = CatStateMachine()
    mood = MoodEngine(cfg)
    pers = PersonalityManager(cfg)
    effects = EffectsController(Path(__file__).resolve().parent.parent / "assets", cfg)
    nm = NotificationManager(cfg, is_typing_fn=lambda: False, is_fullscreen_fn=lambda: False)
    pm = ProductivityManager(cfg, csm, mood, pers, effects, nm, fm, tm, cal, sm)

    now = datetime(2026, 5, 1, 10, 0)
    exam_far = (now + timedelta(days=10)).strftime("%Y-%m-%d")
    ev = cal.add_event("OS Midterm Exam", exam_far, "09:00")

    res_far = cal.next_exam_countdown(now=now)
    assert res_far is not None and res_far["days_left"] == 10 and res_far["seriousness"] == "low"

    # Closer exam (2 days away) makes seriousness high and shifts mood
    ev.event_date = (now + timedelta(days=2)).strftime("%Y-%m-%d")
    cal.update_event(ev)
    res_close = pm.apply_exam_mood(now=now)
    assert res_close is not None and res_close["seriousness"] == "high"
    assert mood.mood == Mood.FOCUSED
    assert csm.state.value == "concerned"

    cw = CalendarWidget(cal)
    assert "exam" in cw._lbl_exam.text().lower()

    cw.close()
    pm.stop()
    nm.stop()
    effects.stop()
    fm.stop()
    db.close()


def test_daily_report_card_and_stuck_helper_save_and_skip(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "part3.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    fm = FocusManager(db, cfg)
    tm = TaskManager(db, cfg)
    wb = WellbeingManager(db, lambda: 1.0, cfg, start_timer=False)

    t1 = tm.add_task("Finish module", due_date=datetime.now().strftime("%Y-%m-%d"))
    tm.complete_task(t1.id)
    wb.record_sample(idle_sec=1.0, dt_seconds=1800)
    wb.flush()

    rep = build_daily_report(fm, tm, wb)
    assert rep["tasks_done"] == 1
    assert rep["longest_streak_seconds"] == 1800

    dlg_rep = DailyReportCardDialog(fm, tm, wb)
    assert "1 of 1" in dlg_rep._lbl_tasks.text()
    assert "30m" in dlg_rep._lbl_streak.text()
    dlg_rep.close()

    # Stuck helper varied prompts + local save vs skip
    sh = StuckHelperManager(db, cfg)
    p1 = sh.next_prompt()
    p2 = sh.next_prompt()
    assert p1 != p2
    assert sh.should_prompt_after_focus(25) is True

    dlg_skip = StuckHelperDialog(sh, 25)
    dlg_skip._input.setText("Should not save on skip")
    dlg_skip.reject()
    assert sh.recent_notes() == []

    dlg_save = StuckHelperDialog(sh, 30)
    dlg_save._input.setText("Debugging ctypes vtable offset")
    dlg_save._on_save()
    notes = sh.recent_notes()
    assert len(notes) == 1 and notes[0]["note"] == "Debugging ctypes vtable offset"
    assert notes[0]["session_minutes"] == 30

    # Settings dialog persists all Part 2 & 3 toggles
    sdlg = SettingsWindow(cfg)
    sdlg._chk_viva.setChecked(False)
    sdlg._chk_festival.setChecked(False)
    sdlg._chk_stuck_helper.setChecked(False)
    sdlg._on_save()
    reloaded = ConfigManager(tmp_path / "settings.json")
    assert reloaded.get("features", "viva_mode_enabled") is False
    assert reloaded.get("features", "festival_mode_enabled") is False
    assert reloaded.get("features", "stuck_helper_enabled") is False
    sdlg.close()

    wb.stop()
    fm.stop()
    db.close()
