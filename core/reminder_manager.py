"""Time-aware greetings, periodic reminders, and idle-return messages."""

from __future__ import annotations

from datetime import datetime
import logging
import random
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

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
    """Schedules non-intrusive greetings, reminders, and idle-return messages."""

    message_ready = Signal(str, str)  # (text, suggested_state)

    def __init__(
        self,
        config: ConfigManager,
        can_interrupt_fn,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._can_interrupt = can_interrupt_fn
        self._last_greeted_period: Optional[str] = None
        self._last_greeted_date: Optional[str] = None
        self._last_reminder_text: Optional[str] = None
        self._last_return_time: float = 0.0

        self._reminder_timer = QTimer(self)
        self._reminder_timer.timeout.connect(self._on_reminder_tick)

        self._startup_timer = QTimer(self)
        self._startup_timer.setSingleShot(True)
        self._startup_timer.timeout.connect(self.check_time_greeting)

    def start(self) -> None:
        """Start reminder scheduling and schedule initial greeting."""
        self.apply_config()
        self._startup_timer.start(2500)

    def stop(self) -> None:
        """Stop all reminder timers."""
        self._startup_timer.stop()
        self._reminder_timer.stop()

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
