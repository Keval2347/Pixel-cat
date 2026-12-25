"""Time-aware greetings, periodic reminders, and idle-return messages."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import random
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from data.database import DatabaseManager
from data.models import CustomReminder
from utils.config_manager import ConfigManager
from utils.time_manager import get_time_period, is_in_quiet_hours

logger = logging.getLogger("pixel_cat.reminder_manager")

GREETING_MESSAGES: dict[str, list[str]] = {
    "morning": [
        "Good morning! Ready for today?",
        "Morning! Let's take it step by step.",
    ],
    "afternoon": [
        "How's your day going?",
        "Good afternoon! Hope things are flowing.",
    ],
    "evening": [
        "Finally, some evening vibes!",
        "Good evening! Winding down soon?",
    ],
    "night": [
        "Still awake? Don't forget to rest!",
        "Late night session? Take care of yourself!",
    ],
}

REMINDER_MESSAGES: list[str] = [
    "Drink some water.",
    "Take a short break.",
    "How are you doing?",
    "You've been working for a while.",
]

IDLE_RETURN_MESSAGES: list[str] = [
    "You're back!",
    "Where did you disappear?",
    "I was taking a nap too!",
]


class ReminderManager(QObject):
    """Schedules greetings, periodic wellness nudges, and SQLite-backed custom reminders."""

    message_ready = Signal(str, str)          # (text, suggested_state)
    custom_reminder_due = Signal(object, bool)  # (CustomReminder, is_missed)
    reminders_changed = Signal()

    def __init__(
        self,
        config: ConfigManager,
        can_interrupt_fn,
        db: Optional[DatabaseManager] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._can_interrupt = can_interrupt_fn
        self._db = db
        self._last_greeted_period: Optional[str] = None
        self._last_greeted_date: Optional[str] = None
        self._last_reminder_text: Optional[str] = None
        self._last_return_time: float = 0.0
        self._live_alerted_ids: set[int] = set()

        self._reminder_timer = QTimer(self)
        self._reminder_timer.timeout.connect(self._on_reminder_tick)

        self._custom_timer = QTimer(self)
        self._custom_timer.setInterval(10_000)
        self._custom_timer.timeout.connect(self.check_custom_reminders)

        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self.check_time_greeting)

    def start(self) -> None:
        """Start reminder scheduling and schedule initial greeting."""
        self.apply_config()
        self._startup_timer.start(2500)
        if self._db is not None:
            self._custom_timer.start()

    def stop(self) -> None:
        """Stop all reminder timers."""
        self._startup_timer.stop()
        self._reminder_timer.stop()
        self._custom_timer.stop()

    def apply_config(self) -> None:
        """Reload interval and enabled flags from ConfigManager."""
        freq_min = max(5, int(self._config.get("reminders", "frequency_minutes", 45)))
        self._reminder_timer.setInterval(freq_min * 60 * 1000)
        if self._config.get("features", "reminders", True):
            if not self._reminder_timer.isActive():
                self._reminder_timer.start()
        else:
            self._reminder_timer.stop()

    def _is_quiet_hours(self, now: Optional[datetime] = None) -> bool:
        if not self._config.get("reminders", "quiet_hours_enabled", True):
            return False
        start = str(self._config.get("reminders", "quiet_hours_start", "22:00"))
        end = str(self._config.get("reminders", "quiet_hours_end", "07:00"))
        return is_in_quiet_hours(start, end, now=now)

    def check_time_greeting(self, now: Optional[datetime] = None) -> Optional[str]:
        """Emit a time-of-day greeting once per period per day if allowed."""
        if not self._config.get("features", "time_greetings", True):
            return None
        dt = now or datetime.now()
        if self._is_quiet_hours(dt):
            return None
        if not self._can_interrupt():
            return None

        period = get_time_period(dt)
        today = dt.strftime("%Y-%m-%d")

        if self._last_greeted_date == today and self._last_greeted_period == period:
            return None

        self._last_greeted_date = today
        self._last_greeted_period = period
        msg = random.choice(GREETING_MESSAGES[period])
        self.message_ready.emit(msg, "greeting")
        return msg

    def _on_reminder_tick(self) -> None:
        if not self._config.get("features", "reminders", True):
            return
        if self._is_quiet_hours():
            return
        if not self._can_interrupt():
            return

        # Also check if period rolled over for a fresh greeting
        if self.check_time_greeting() is not None:
            return

        candidates = [m for m in REMINDER_MESSAGES if m != self._last_reminder_text]
        msg = random.choice(candidates or REMINDER_MESSAGES)
        self._last_reminder_text = msg
        suggested = "concerned" if "working" in msg.lower() else "happy"
        self.message_ready.emit(msg, suggested)

    def notify_idle_return(self, idle_duration_seconds: float, now_monotonic: float) -> Optional[str]:
        """Occasionally greet the user when returning from a long idle period."""
        min_idle = float(self._config.get("idle", "return_greeting_min_idle_seconds", 600))
        if idle_duration_seconds < min_idle:
            return None
        if self._is_quiet_hours():
            return None
        # Cooldown of at least 10 minutes between return greetings
        if now_monotonic - self._last_return_time < 600:
            return None

        self._last_return_time = now_monotonic
        msg = random.choice(IDLE_RETURN_MESSAGES)
        self.message_ready.emit(msg, "happy")
        return msg

    # ------------------------------------------------------------------
    # Persistent User-Created Custom Reminders (SQLite)
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_custom(row) -> CustomReminder:
        return CustomReminder(
            id=int(row["id"]),
            text=str(row["text"]),
            due_at=str(row["due_at"]),
            priority=str(row["priority"] or "normal"),
            status=str(row["status"] or "pending"),
            snoozed_until=row["snoozed_until"],
            missed_notified=bool(row["missed_notified"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def schedule_custom_reminder(
        self,
        text: str,
        due_at: datetime,
        priority: str = "normal",
        now: Optional[datetime] = None,
    ) -> CustomReminder:
        if self._db is None:
            raise RuntimeError("ReminderManager requires DatabaseManager for custom reminders.")
        clean = " ".join(text.strip().split())
        if not clean:
            raise ValueError("Reminder text cannot be empty.")
        prio = priority if priority in ("low", "normal", "high") else "normal"
        now_iso = (now or datetime.now()).isoformat(timespec="seconds")
        due_iso = due_at.isoformat(timespec="seconds")
        new_id = self._db.execute(
            """
            INSERT INTO custom_reminders (text, due_at, priority, status, missed_notified, created_at, updated_at)
            VALUES (?, ?, ?, 'pending', 0, ?, ?)
            """,
            (clean, due_iso, prio, now_iso, now_iso),
        )
        self.reminders_changed.emit()
        row = self._db.query_one("SELECT * FROM custom_reminders WHERE id = ?", (new_id,))
        return self._row_to_custom(row)

    def list_pending_custom_reminders(self) -> list[CustomReminder]:
        if self._db is None:
            return []
        rows = self._db.query_all(
            "SELECT * FROM custom_reminders WHERE status = 'pending' ORDER BY COALESCE(snoozed_until, due_at) ASC"
        )
        return [self._row_to_custom(r) for r in rows]

    def find_custom_reminders(self, query: str) -> list[CustomReminder]:
        pending = self.list_pending_custom_reminders()
        q = query.strip().lstrip("#").lower()
        if not q:
            return pending
        if q.isdigit():
            rid = int(q)
            exact = [r for r in pending if r.id == rid]
            if exact:
                return exact
        return [r for r in pending if q in r.text.lower()]

    def complete_custom_reminder(self, reminder_id: int) -> None:
        if self._db is None:
            return
        now_iso = datetime.now().isoformat(timespec="seconds")
        self._db.execute(
            "UPDATE custom_reminders SET status = 'done', updated_at = ? WHERE id = ?",
            (now_iso, reminder_id),
        )
        self._live_alerted_ids.discard(reminder_id)
        self.reminders_changed.emit()

    def snooze_custom_reminder(
        self,
        reminder_id: int,
        minutes: int = 5,
        now: Optional[datetime] = None,
    ) -> None:
        if self._db is None:
            return
        dt_now = now or datetime.now()
        until_iso = (dt_now + timedelta(minutes=max(1, minutes))).isoformat(timespec="seconds")
        now_iso = dt_now.isoformat(timespec="seconds")
        self._db.execute(
            """
            UPDATE custom_reminders
            SET snoozed_until = ?, missed_notified = 0, updated_at = ?
            WHERE id = ? AND status = 'pending'
            """,
            (until_iso, now_iso, reminder_id),
        )
        self._live_alerted_ids.discard(reminder_id)
        self.reminders_changed.emit()

    def cancel_custom_reminder(self, reminder_id: int) -> None:
        if self._db is None:
            return
        now_iso = datetime.now().isoformat(timespec="seconds")
        self._db.execute(
            "UPDATE custom_reminders SET status = 'cancelled', updated_at = ? WHERE id = ?",
            (now_iso, reminder_id),
        )
        self._live_alerted_ids.discard(reminder_id)
        self.reminders_changed.emit()

    def check_missed_reminders(self, now: Optional[datetime] = None) -> list[CustomReminder]:
        """On startup, find any pending reminders missed while closed and emit each once."""
        if self._db is None:
            return []
        dt_now = now or datetime.now()
        now_iso = dt_now.isoformat(timespec="seconds")
        rows = self._db.query_all(
            """
            SELECT * FROM custom_reminders
            WHERE status = 'pending' AND missed_notified = 0 AND COALESCE(snoozed_until, due_at) < ?
            ORDER BY due_at ASC
            """,
            (now_iso,),
        )
        missed = [self._row_to_custom(r) for r in rows]
        for rem in missed:
            if rem.id is not None:
                self._db.execute(
                    "UPDATE custom_reminders SET missed_notified = 1, updated_at = ? WHERE id = ?",
                    (now_iso, rem.id),
                )
                rem.missed_notified = True
                self._live_alerted_ids.add(rem.id)
                self.custom_reminder_due.emit(rem, True)
        return missed

    def check_custom_reminders(self, now: Optional[datetime] = None) -> list[CustomReminder]:
        """Trigger due pending custom reminders while the app is running."""
        if self._db is None:
            return []
        dt_now = now or datetime.now()
        now_iso = dt_now.isoformat(timespec="seconds")
        rows = self._db.query_all(
            """
            SELECT * FROM custom_reminders
            WHERE status = 'pending' AND COALESCE(snoozed_until, due_at) <= ?
            ORDER BY due_at ASC
            """,
            (now_iso,),
        )
        due_list: list[CustomReminder] = []
        for row in rows:
            rem = self._row_to_custom(row)
            if rem.id is None or rem.id in self._live_alerted_ids:
                continue
            self._live_alerted_ids.add(rem.id)
            due_list.append(rem)
            self.custom_reminder_due.emit(rem, False)
        return due_list
