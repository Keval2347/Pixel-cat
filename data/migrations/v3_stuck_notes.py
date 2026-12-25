"""v3 SQLite schema migration adding local-only stuck_notes storage."""

from __future__ import annotations

import sqlite3

VERSION = 3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS stuck_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    note TEXT NOT NULL,
    session_minutes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_stuck_created ON stuck_notes (created_at);
"""


def apply(conn: sqlite3.Connection) -> None:
    """Apply v3 schema idempotently."""
    conn.executescript(SCHEMA_SQL)
