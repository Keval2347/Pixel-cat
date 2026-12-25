"""Local time helpers for greetings and quiet hours."""

from __future__ import annotations

from datetime import datetime, time


def get_time_period(now: datetime | None = None) -> str:
    """Return 'morning', 'afternoon', 'evening', or 'night' based on local time."""
    dt = now or datetime.now()
    hour = dt.hour
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    return "night"


def parse_hhmm(value: str, fallback: time) -> time:
    """Parse an HH:MM string into a datetime.time object."""
    try:
        parts = value.strip().split(":")
        if len(parts) != 2:
            return fallback
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except (ValueError, TypeError):
        return fallback


def is_in_quiet_hours(
    start_str: str,
    end_str: str,
    now: datetime | None = None,
) -> bool:
    """Return True if the current local time falls within quiet hours."""
    dt = now or datetime.now()
    current = dt.time()
    start = parse_hhmm(start_str, time(22, 0))
    end = parse_hhmm(end_str, time(7, 0))

    if start <= end:
        return start <= current < end
    return current >= start or current < end
