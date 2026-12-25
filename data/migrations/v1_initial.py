"""Initial v1 SQLite schema for Pixel Cat Phase 3."""

from __future__ import annotations

import sqlite3

VERSION = 1

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    due_date TEXT,
    due_time TEXT,
    priority TEXT NOT NULL DEFAULT 'medium',
    category TEXT NOT NULL DEFAULT 'Personal',
    completed INTEGER NOT NULL DEFAULT 0,
    completed_at TEXT,
    reminder_minutes_before INTEGER NOT NULL DEFAULT 15,
    reminded_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_status_due ON tasks (completed, due_date);
CREATE INDEX IF NOT EXISTS idx_tasks_category ON tasks (category);

CREATE TABLE IF NOT EXISTS focus_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_type TEXT NOT NULL,
    planned_seconds INTEGER NOT NULL,
    actual_seconds INTEGER NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    ended_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_focus_started ON focus_sessions (started_at, completed);

CREATE TABLE IF NOT EXISTS active_pomodoro (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    session_type TEXT NOT NULL,
    status TEXT NOT NULL,
    planned_seconds INTEGER NOT NULL,
    elapsed_before_pause INTEGER NOT NULL DEFAULT 0,
    started_wall_ts REAL,
    completed_focus_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    reminder_minutes_before INTEGER NOT NULL DEFAULT 15,
    reminded_at TEXT,
    source TEXT NOT NULL DEFAULT 'manual',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_date_time ON calendar_events (event_date, start_time);
CREATE INDEX IF NOT EXISTS idx_events_uid ON calendar_events (uid);
"""


def apply(conn: sqlite3.Connection) -> None:
    """Apply v1 schema idempotently."""
    conn.executescript(SCHEMA_SQL)
