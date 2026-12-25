"""Local Digital Wellbeing tracker measuring real active, idle/timeout, and break metrics."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from data.database import DatabaseManager
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.wellbeing")


def format_duration_short(seconds: int) -> str:
    """Format seconds into readable compact text such as `1h 12m` or `4m 20s`."""
    secs = max(0, int(seconds))
    hours, rem = divmod(secs, 3600)
    minutes, sec = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes}m"
    if minutes > 0:
        return f"{minutes}m {sec}s" if secs < 300 else f"{minutes}m"
    return f"{sec}s"


class WellbeingManager(QObject):
    """Samples Windows idle state periodically and persists daily wellbeing to SQLite."""

    stats_updated = Signal()

    def __init__(
        self,
        db: DatabaseManager,
        get_idle_seconds_fn: Callable[[], float],
        config: ConfigManager,
        active_idle_cutoff_s: float = 60.0,
        poll_interval_ms: int = 5000,
        flush_interval_s: float = 30.0,
        start_timer: bool = True,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._get_idle_seconds = get_idle_seconds_fn
        self._config = config
        self._active_idle_cutoff_s = max(5.0, float(active_idle_cutoff_s))
        self._flush_interval_s = max(5.0, float(flush_interval_s))

        self._day_date: str = datetime.now().strftime("%Y-%m-%d")
        self._active_seconds: int = 0
        self._idle_seconds: int = 0
        self._sleep_count: int = 0
        self._current_streak_seconds: int = 0
        self._longest_streak_seconds: int = 0
        self._dirty: bool = False

        now = time.monotonic()
        self._last_tick_mono: float = now
        self._last_flush_mono: float = now

        self._load_day(self._day_date)

        self._timer = QTimer(self)
        self._timer.setInterval(max(1000, int(poll_interval_ms)))
        self._timer.timeout.connect(self.tick)
        if start_timer:
            self._timer.start()

    def _load_day(self, day_date: str) -> None:
        row = self._db.query_one(
            """
            SELECT active_seconds, idle_seconds, sleep_count, longest_streak_seconds
            FROM daily_wellbeing
            WHERE day_date = ?
            """,
            (day_date,),
        )
        if row:
            self._active_seconds = int(row["active_seconds"])
            self._idle_seconds = int(row["idle_seconds"])
            self._sleep_count = int(row["sleep_count"])
            self._longest_streak_seconds = int(row["longest_streak_seconds"])
        else:
            self._active_seconds = 0
            self._idle_seconds = 0
            self._sleep_count = 0
            self._longest_streak_seconds = 0
        self._current_streak_seconds = 0
        self._day_date = day_date
        self._dirty = False

    def _rollover_if_needed(self, today_str: str) -> None:
        if today_str != self._day_date:
            self.flush()
            self._load_day(today_str)

    def tick(self) -> None:
        """Sample current user idle duration using monotonic elapsed delta."""
        now = time.monotonic()
        raw_dt = now - self._last_tick_mono
        self._last_tick_mono = now
        dt = int(round(raw_dt))
        if dt <= 0:
            return
        # Guard against OS suspend/hibernate jumps inflating active time
        if dt > 120:
            self._current_streak_seconds = 0
            return

        try:
            idle_sec = float(self._get_idle_seconds())
        except Exception:
            idle_sec = 0.0

        self.record_sample(idle_sec, dt)
        if now - self._last_flush_mono >= self._flush_interval_s:
            self.flush()
            self._last_flush_mono = now

    def record_sample(self, idle_sec: float, dt_seconds: int, day_date: Optional[str] = None) -> None:
        """Apply one observation interval (`dt_seconds`) based on current `idle_sec`."""
        if dt_seconds <= 0:
            return
        today_str = day_date or datetime.now().strftime("%Y-%m-%d")
        self._rollover_if_needed(today_str)

        if idle_sec >= self._active_idle_cutoff_s:
            self._idle_seconds += int(dt_seconds)
            self._current_streak_seconds = 0
        else:
            self._active_seconds += int(dt_seconds)
            self._current_streak_seconds += int(dt_seconds)
            if self._current_streak_seconds > self._longest_streak_seconds:
                self._longest_streak_seconds = self._current_streak_seconds

        self._dirty = True
        self.stats_updated.emit()

    def record_sleep_entered(self) -> None:
        """Record an automatic idle/sleep timeout transition."""
        today_str = datetime.now().strftime("%Y-%m-%d")
        self._rollover_if_needed(today_str)
        self._sleep_count += 1
        self._current_streak_seconds = 0
        self._dirty = True
        self.flush()
        self.stats_updated.emit()

    def flush(self) -> None:
        """Persist today's counters to SQLite if modified."""
        if not self._dirty:
            return
        now_iso = datetime.now().isoformat(timespec="seconds")
        try:
            self._db.execute(
                """
                INSERT INTO daily_wellbeing
                    (day_date, active_seconds, idle_seconds, sleep_count, longest_streak_seconds, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(day_date) DO UPDATE SET
                    active_seconds = excluded.active_seconds,
                    idle_seconds = excluded.idle_seconds,
                    sleep_count = excluded.sleep_count,
                    longest_streak_seconds = excluded.longest_streak_seconds,
                    updated_at = excluded.updated_at
                """,
                (
                    self._day_date,
                    self._active_seconds,
                    self._idle_seconds,
                    self._sleep_count,
                    self._longest_streak_seconds,
                    now_iso,
                ),
            )
            self._dirty = False
        except Exception as exc:
            logger.debug("Wellbeing flush skipped: %s", exc)

    def get_summary(self) -> dict:
        """Return live today totals plus 7-day active/idle history."""
        today_str = datetime.now().strftime("%Y-%m-%d")
        self._rollover_if_needed(today_str)
        week_ago_str = (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")

        rows = self._db.query_all(
            """
            SELECT day_date, active_seconds, idle_seconds, sleep_count, longest_streak_seconds
            FROM daily_wellbeing
            WHERE day_date >= ?
            ORDER BY day_date ASC
            """,
            (week_ago_str,),
        )
        day_map = {
            r["day_date"]: (int(r["active_seconds"]), int(r["idle_seconds"]))
            for r in rows
        }
        # Overlay live in-memory numbers for today even before flush interval
        day_map[self._day_date] = (self._active_seconds, self._idle_seconds)

        last_7_days: list[tuple[str, int, int]] = []
        weekly_active_secs = 0
        for i in range(6, -1, -1):
            d = (datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d")
            act_s, idle_s = day_map.get(d, (0, 0))
            weekly_active_secs += act_s
            last_7_days.append((d, act_s // 60, idle_s // 60))

        return {
            "today_active_seconds": self._active_seconds,
            "today_idle_seconds": self._idle_seconds,
            "today_sleep_count": self._sleep_count,
            "current_streak_seconds": self._current_streak_seconds,
            "longest_streak_seconds": self._longest_streak_seconds,
            "weekly_active_minutes": weekly_active_secs // 60,
            "last_7_days": last_7_days,
        }

    def clear_statistics(self) -> None:
        """Clear stored digital wellbeing history."""
        self._db.execute("DELETE FROM daily_wellbeing")
        self._active_seconds = 0
        self._idle_seconds = 0
        self._sleep_count = 0
        self._current_streak_seconds = 0
        self._longest_streak_seconds = 0
        self._dirty = False
        self.stats_updated.emit()

    def stop(self) -> None:
        self._timer.stop()
        self.flush()
