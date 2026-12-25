"""v4 SQLite schema migration adding persistent custom_reminders table."""

from __future__ import annotations

import sqlite3

VERSION = 4

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS custom_reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due_at TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'pending',
    snoozed_until TEXT,
    missed_notified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_custom_reminders_status_due ON custom_reminders (status, due_at);
"""


def apply(conn: sqlite3.Connection) -> None:
    """Apply v4 schema idempotently."""
    conn.executescript(SCHEMA_SQL)
