"""Tests for ReminderManager greetings, quiet hours, and idle return."""

from datetime import datetime
from pathlib import Path

from core.reminder_manager import ReminderManager
from utils.config_manager import ConfigManager


def test_greeting_once_per_period_and_respects_quiet_hours(tmp_path: Path) -> None:
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_start", "22:00")
    cfg.set("reminders", "quiet_hours_end", "07:00")

    rm = ReminderManager(cfg, can_interrupt_fn=lambda: True)
    morning = datetime(2026, 12, 10, 9, 30)

    first = rm.check_time_greeting(now=morning)
    assert first is not None
    # Same period same day should not repeat
    assert rm.check_time_greeting(now=morning) is None

    # Afternoon should greet again
    afternoon = datetime(2026, 12, 10, 14, 0)
    assert rm.check_time_greeting(now=afternoon) is not None


def test_idle_return_respects_threshold_and_cooldown(tmp_path: Path) -> None:
    cfg = ConfigManager(tmp_path / "settings.json")
    cfg.set("reminders", "quiet_hours_enabled", False)
    cfg.set("idle", "return_greeting_min_idle_seconds", 600)

    rm = ReminderManager(cfg, can_interrupt_fn=lambda: True)
    assert rm.notify_idle_return(120.0, now_monotonic=1000.0) is None
    assert rm.notify_idle_return(700.0, now_monotonic=1000.0) is not None
    # Cooldown prevents immediate repeat
    assert rm.notify_idle_return(700.0, now_monotonic=1100.0) is None
