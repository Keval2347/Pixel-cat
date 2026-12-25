"""Thread-safe SQLite database wrapper with schema versioning and backup/export."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
import logging
from pathlib import Path
import shutil
import sqlite3
import threading
from typing import Any, Iterator

from data.migrations import v1_initial, v2_wellbeing, v3_stuck_notes, v4_reminders

logger = logging.getLogger("pixel_cat.database")

MIGRATIONS = [
    (v1_initial.VERSION, v1_initial.apply),
    (v2_wellbeing.VERSION, v2_wellbeing.apply),
    (v3_stuck_notes.VERSION, v3_stuck_notes.apply),
    (v4_reminders.VERSION, v4_reminders.apply),
]


class DatabaseManager:
    """Manages local SQLite connection, schema migrations, backups, and exports."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON;")
        self._conn.execute("PRAGMA journal_mode = WAL;")
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            row = self._conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
            current_version = int(row["v"]) if row and row["v"] is not None else 0

            for version, apply_fn in MIGRATIONS:
                if version > current_version:
                    logger.info("Applying database migration v%d...", version)
                    apply_fn(self._conn)
                    self._conn.execute(
                        "INSERT OR REPLACE INTO schema_version (version, applied_at) VALUES (?, ?)",
                        (version, datetime.now().isoformat(timespec="seconds")),
                    )
                    self._conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def query_all(self, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def query_one(self, sql: str, params: tuple[Any, ...] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> int:
        with self.transaction() as conn:
            cur = conn.execute(sql, params)
            return int(cur.lastrowid or 0)

    def get_schema_version(self) -> int:
        row = self.query_one("SELECT MAX(version) AS v FROM schema_version")
        return int(row["v"]) if row and row["v"] is not None else 0

    def backup_to(self, dest_path: Path) -> Path:
        """Create a safe SQLite online backup at `dest_path`."""
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn.commit()
            shutil.copy2(self.db_path, dest_path)
        return dest_path

    def export_all_json(self, dest_path: Path) -> Path:
        """Export tasks, calendar events, and focus sessions to a portable JSON file."""
        with self._lock:
            payload = {
                "exported_at": datetime.now().isoformat(timespec="seconds"),
                "schema_version": self.get_schema_version(),
                "tasks": [dict(r) for r in self._conn.execute("SELECT * FROM tasks").fetchall()],
                "calendar_events": [dict(r) for r in self._conn.execute("SELECT * FROM calendar_events").fetchall()],
                "focus_sessions": [dict(r) for r in self._conn.execute("SELECT * FROM focus_sessions").fetchall()],
                "daily_wellbeing": [dict(r) for r in self._conn.execute("SELECT * FROM daily_wellbeing").fetchall()],
                "stuck_notes": [dict(r) for r in self._conn.execute("SELECT * FROM stuck_notes").fetchall()],
                "custom_reminders": [dict(r) for r in self._conn.execute("SELECT * FROM custom_reminders").fetchall()],
            }
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return dest_path

    def close(self) -> None:
        with self._lock:
            self._conn.close()
