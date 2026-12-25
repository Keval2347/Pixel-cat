"""v2 SQLite schema migration adding daily digital wellbeing metrics."""

from __future__ import annotations

import sqlite3

VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS daily_wellbeing (
    day_date TEXT PRIMARY KEY,
    active_seconds INTEGER NOT NULL DEFAULT 0,
    idle_seconds INTEGER NOT NULL DEFAULT 0,
    sleep_count INTEGER NOT NULL DEFAULT 0,
    longest_streak_seconds INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
"""


def apply(conn: sqlite3.Connection) -> None:
    """Apply v2 schema idempotently."""
    conn.executescript(SCHEMA_SQL)
