"""Pomodoro & Focus Assistant with monotonic timing, SQLite persistence, and statistics."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import time
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from data.database import DatabaseManager
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.focus_manager")


class FocusManager(QObject):
    """Manages Pomodoro focus/break sessions, persistence across restarts, and stats."""

    tick = Signal(int, str, str)               # (remaining_seconds, session_type, status)
    session_started = Signal(str)              # session_type
    session_completed = Signal(str, bool)      # (session_type, auto_transition)
    session_paused = Signal()
    session_reset = Signal()
    stats_updated = Signal()

    def __init__(
        self,
        db: DatabaseManager,
        config: ConfigManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._config = config

        self._session_type = "focus"           # focus | short_break | long_break
        self._status = "idle"                  # idle | running | paused
        self._planned_seconds = self._duration_for("focus")
        self._elapsed_before_pause = 0
        self._run_start_mono: Optional[float] = None
        self._run_start_wall: Optional[float] = None
        self._session_started_iso: Optional[str] = None
        self._completed_focus_count = 0
        self.last_completed_minutes = 0

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._on_tick)

        self._restore_active_session()

    def _duration_for(self, session_type: str) -> int:
        if session_type == "short_break":
            mins = int(self._config.get("focus", "short_break_minutes", 5))
        elif session_type == "long_break":
            mins = int(self._config.get("focus", "long_break_minutes", 15))
        else:
            mins = int(self._config.get("focus", "focus_minutes", 25))
        return max(60, mins * 60)

    @property
    def session_type(self) -> str:
        return self._session_type

    @property
    def status(self) -> str:
        return self._status

    @property
    def completed_focus_count(self) -> int:
        return self._completed_focus_count

    def elapsed_seconds(self) -> int:
        if self._status == "running" and self._run_start_mono is not None:
            return self._elapsed_before_pause + max(0, int(time.monotonic() - self._run_start_mono))
        return self._elapsed_before_pause

    def remaining_seconds(self) -> int:
        return max(0, self._planned_seconds - self.elapsed_seconds())

    def start(self, session_type: Optional[str] = None) -> None:
        if session_type is not None:
            self._session_type = session_type
            self._planned_seconds = self._duration_for(session_type)
            self._elapsed_before_pause = 0
        elif self._status == "idle":
            self._planned_seconds = self._duration_for(self._session_type)
            self._elapsed_before_pause = 0

        self._status = "running"
        self._run_start_mono = time.monotonic()
        self._run_start_wall = time.time()
        if not self._session_started_iso:
            self._session_started_iso = datetime.now().isoformat(timespec="seconds")

        self._persist_active()
        self._timer.start()
        self.session_started.emit(self._session_type)
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

    def pause(self) -> None:
        if self._status != "running":
            return
        self._elapsed_before_pause = self.elapsed_seconds()
        self._run_start_mono = None
        self._run_start_wall = None
        self._status = "paused"
        self._timer.stop()
        self._persist_active()
        self.session_paused.emit()
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

    def resume(self) -> None:
        if self._status != "paused":
            return
        self._status = "running"
        self._run_start_mono = time.monotonic()
        self._run_start_wall = time.time()
        self._persist_active()
        self._timer.start()
        self.session_started.emit(self._session_type)
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

    def reset(self) -> None:
        self._timer.stop()
        self._status = "idle"
        self._elapsed_before_pause = 0
        self._run_start_mono = None
        self._run_start_wall = None
        self._session_started_iso = None
        self._planned_seconds = self._duration_for(self._session_type)
        self._clear_active_db()
        self.session_reset.emit()
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

    def skip(self) -> None:
        """Skip current session without falsely recording it as completed."""
        self._timer.stop()
        self._status = "idle"
        self._elapsed_before_pause = 0
        self._run_start_mono = None
        self._run_start_wall = None
        self._session_started_iso = None
        self._session_type = self._next_session_type(completed_current=False)
        self._planned_seconds = self._duration_for(self._session_type)
        self._clear_active_db()
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

    def extend_minutes(self, minutes: int = 5) -> None:
        """Add extra minutes to an active or paused session."""
        if self._status == "idle":
            return
        self._planned_seconds += max(1, minutes) * 60
        self._persist_active()
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

    def _next_session_type(self, completed_current: bool) -> str:
        if self._session_type == "focus":
            interval = max(2, int(self._config.get("focus", "long_break_interval", 4)))
            if completed_current and (self._completed_focus_count % interval == 0):
                return "long_break"
            return "short_break"
        return "focus"

    def _on_tick(self) -> None:
        if self._status != "running":
            return
        # Handle Windows sleep/resume wall-clock jump gracefully
        if self._run_start_wall is not None and self._run_start_mono is not None:
            wall_delta = time.time() - self._run_start_wall
            mono_delta = time.monotonic() - self._run_start_mono
            if wall_delta - mono_delta > 5.0:
                self._elapsed_before_pause += int(wall_delta)
                self._run_start_mono = time.monotonic()
                self._run_start_wall = time.time()

        rem = self.remaining_seconds()
        self.tick.emit(rem, self._session_type, self._status)
        if rem <= 0:
            self.complete_current_session()

    def complete_current_session(self) -> None:
        """Mark the current session completed, record to SQLite, and optionally auto-advance."""
        self._timer.stop()
        finished_type = self._session_type
        actual = max(1, min(self._planned_seconds, self.elapsed_seconds() or self._planned_seconds))
        started_iso = self._session_started_iso or datetime.now().isoformat(timespec="seconds")
        ended_iso = datetime.now().isoformat(timespec="seconds")

        if self._config.get("privacy", "store_productivity_history", True):
            self._db.execute(
                """
                INSERT INTO focus_sessions (session_type, planned_seconds, actual_seconds, completed, started_at, ended_at)
                VALUES (?, ?, ?, 1, ?, ?)
                """,
                (finished_type, self._planned_seconds, actual, started_iso, ended_iso),
            )

        if finished_type == "focus":
            self._completed_focus_count += 1
            self.last_completed_minutes = max(1, actual // 60)

        self._status = "idle"
        self._elapsed_before_pause = 0
        self._run_start_mono = None
        self._run_start_wall = None
        self._session_started_iso = None
        self._session_type = self._next_session_type(completed_current=True)
        self._planned_seconds = self._duration_for(self._session_type)
        self._clear_active_db()

        auto_next = bool(self._config.get("focus", "auto_transition", True))
        self.stats_updated.emit()
        self.session_completed.emit(finished_type, auto_next)
        self.tick.emit(self.remaining_seconds(), self._session_type, self._status)

        if auto_next:
            self.start(self._session_type)

    def _persist_active(self) -> None:
        self._db.execute(
            """
            INSERT OR REPLACE INTO active_pomodoro
            (id, session_type, status, planned_seconds, elapsed_before_pause, started_wall_ts, completed_focus_count, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self._session_type,
                self._status,
                self._planned_seconds,
                self._elapsed_before_pause,
                self._run_start_wall,
                self._completed_focus_count,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )

    def _clear_active_db(self) -> None:
        self._db.execute("DELETE FROM active_pomodoro WHERE id = 1")

    def _restore_active_session(self) -> None:
        row = self._db.query_one("SELECT * FROM active_pomodoro WHERE id = 1")
        if row is None:
            return
        self._session_type = str(row["session_type"])
        self._status = str(row["status"])
        self._planned_seconds = int(row["planned_seconds"])
        self._elapsed_before_pause = int(row["elapsed_before_pause"])
        self._completed_focus_count = int(row["completed_focus_count"])
        wall_ts = row["started_wall_ts"]

        if self._status == "running" and wall_ts is not None:
            delta = max(0, int(time.time() - float(wall_ts)))
            self._elapsed_before_pause += delta
            if self.remaining_seconds() <= 0:
                self._clear_active_db()
                self._status = "idle"
                self._elapsed_before_pause = 0
                self._planned_seconds = self._duration_for(self._session_type)
            else:
                self._run_start_mono = time.monotonic()
                self._run_start_wall = time.time()
                self._timer.start()

    def get_statistics(self) -> dict:
        """Return today's, 7-day, and overall focus statistics from SQLite."""
        today_str = datetime.now().strftime("%Y-%m-%d")
        week_ago_str = (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")

        today_row = self._db.query_one(
            """
            SELECT COUNT(*) AS cnt, COALESCE(SUM(actual_seconds), 0) AS secs
            FROM focus_sessions
            WHERE session_type = 'focus' AND completed = 1 AND substr(started_at, 1, 10) = ?
            """,
            (today_str,),
        )
        total_row = self._db.query_one(
            """
            SELECT COUNT(*) AS cnt, COALESCE(SUM(actual_seconds), 0) AS secs
            FROM focus_sessions
            WHERE session_type = 'focus' AND completed = 1
            """
        )
        week_rows = self._db.query_all(
            """
            SELECT substr(started_at, 1, 10) AS day, COUNT(*) AS cnt, COALESCE(SUM(actual_seconds), 0) AS secs
            FROM focus_sessions
            WHERE session_type = 'focus' AND completed = 1 AND substr(started_at, 1, 10) >= ?
            GROUP BY day
            ORDER BY day ASC
            """,
            (week_ago_str,),
        )

        day_map = {r["day"]: (int(r["cnt"]), int(r["secs"]) // 60) for r in week_rows}
        last_7_days: list[tuple[str, int, int]] = []
        weekly_minutes = 0
        for i in range(6, -1, -1):
            d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            cnt, mins = day_map.get(d, (0, 0))
            weekly_minutes += mins
            last_7_days.append((d, mins, cnt))

        total_cnt = int(total_row["cnt"]) if total_row else 0
        total_mins = (int(total_row["secs"]) // 60) if total_row else 0
        avg_mins = round(total_mins / total_cnt, 1) if total_cnt > 0 else 0.0

        return {
            "today_sessions": int(today_row["cnt"]) if today_row else 0,
            "today_minutes": (int(today_row["secs"]) // 60) if today_row else 0,
            "weekly_minutes": weekly_minutes,
            "total_sessions": total_cnt,
            "total_minutes": total_mins,
            "avg_duration_minutes": avg_mins,
            "last_7_days": last_7_days,
        }

    def clear_statistics(self) -> None:
        self._db.execute("DELETE FROM focus_sessions")
        self.stats_updated.emit()

    def stop(self) -> None:
        if self._status == "running":
            self._elapsed_before_pause = self.elapsed_seconds()
            self._run_start_wall = time.time()
            self._persist_active()
        self._timer.stop()
