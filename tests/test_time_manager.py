"""Tests for time_manager period classification and quiet hours."""

from datetime import datetime
from utils.time_manager import get_time_period, is_in_quiet_hours


def test_time_periods() -> None:
    assert get_time_period(datetime(2026, 12, 10, 5, 0)) == "morning"
    assert get_time_period(datetime(2026, 12, 10, 11, 59)) == "morning"
    assert get_time_period(datetime(2026, 12, 10, 12, 0)) == "afternoon"
    assert get_time_period(datetime(2026, 12, 10, 16, 59)) == "afternoon"
    assert get_time_period(datetime(2026, 12, 10, 17, 0)) == "evening"
    assert get_time_period(datetime(2026, 12, 10, 20, 59)) == "evening"
    assert get_time_period(datetime(2026, 12, 10, 21, 0)) == "night"
    assert get_time_period(datetime(2026, 12, 10, 4, 59)) == "night"


def test_quiet_hours_overnight_and_daytime() -> None:
    # Overnight 22:00 - 07:00
    assert is_in_quiet_hours("22:00", "07:00", datetime(2026, 12, 10, 23, 30)) is True
    assert is_in_quiet_hours("22:00", "07:00", datetime(2026, 12, 10, 6, 59)) is True
    assert is_in_quiet_hours("22:00", "07:00", datetime(2026, 12, 10, 12, 0)) is False

    # Daytime 13:00 - 14:00
    assert is_in_quiet_hours("13:00", "14:00", datetime(2026, 12, 10, 13, 15)) is True
    assert is_in_quiet_hours("13:00", "14:00", datetime(2026, 12, 10, 14, 15)) is False
