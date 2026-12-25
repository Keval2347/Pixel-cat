"""Data models for Pixel Cat Phase 3 SQLite storage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class TaskItem:
    id: Optional[int]
    title: str
    description: str = ""
    due_date: Optional[str] = None          # YYYY-MM-DD
    due_time: Optional[str] = None          # HH:MM
    priority: str = "medium"                # low | medium | high
    category: str = "Personal"
    completed: bool = False
    completed_at: Optional[str] = None
    reminder_minutes_before: int = 15
    reminded_at: Optional[str] = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class FocusSessionRecord:
    id: Optional[int]
    session_type: str                       # focus | short_break | long_break
    planned_seconds: int
    actual_seconds: int
    completed: bool
    started_at: str
    ended_at: Optional[str] = None


@dataclass
class CalendarEvent:
    id: Optional[int]
    title: str
    event_date: str                         # YYYY-MM-DD
    start_time: str                         # HH:MM
    end_time: str = ""                      # HH:MM
    description: str = ""
    reminder_minutes_before: int = 15
    reminded_at: Optional[str] = None
    source: str = "manual"                  # manual | ics
    uid: Optional[str] = None
    created_at: str = ""


@dataclass
class CustomReminder:
    id: Optional[int]
    text: str
    due_at: str                             # YYYY-MM-DDTHH:MM:SS
    priority: str = "normal"                # low | normal | high
    status: str = "pending"                 # pending | done | cancelled
    snoozed_until: Optional[str] = None
    missed_notified: bool = False
    created_at: str = ""
    updated_at: str = ""
