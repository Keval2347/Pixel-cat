"""Centralized priority-based notification manager preventing overlap and spam."""

from __future__ import annotations

from enum import IntEnum
import logging
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager
from utils.time_manager import is_in_quiet_hours

logger = logging.getLogger("pixel_cat.notification_manager")


class NotifyPriority(IntEnum):
    LOW = 10
    NORMAL = 20
    HIGH = 30
    URGENT = 40
    CRITICAL = 50


def compute_reading_duration_ms(
    text: str,
    ms_per_word: int = 200,
    min_ms: int = 5000,
) -> int:
    """Compute comfortable reading duration (~200ms per word, minimum 5s)."""
    words = max(1, len(text.split()))
    return max(min_ms, words * ms_per_word)


class NotificationManager(QObject):
    """Coordinates all speech-bubble and system/productivity alerts without overlap."""

    notify_requested = Signal(str, int, str, str)          # (text, duration_ms, mood_hint, effect_hint)
    important_alert_requested = Signal(str, str, str)      # (alert_id, text, effect_hint)
    important_alert_resolved = Signal(str)                 # (alert_id)

    def __init__(
        self,
        config: ConfigManager,
        is_typing_fn: Callable[[], bool],
        is_fullscreen_fn: Callable[[], bool],
        behavior_config: Optional[BehaviorConfig] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._is_typing = is_typing_fn
        self._is_fullscreen = is_fullscreen_fn
        self._bcfg = behavior_config or BehaviorConfig.from_config_manager(config)

        self._active_until = 0.0
        self._active_priority = 0
        self._last_any_ts = 0.0
        self._dedup_cache: dict[str, float] = {}
        self._pending_important: dict[str, dict] = {}
        self._snoozed_until: dict[str, float] = {}
        self._displayed_alert_id: Optional[str] = None

        self._repeat_timer = QTimer(self)
        self._repeat_timer.setInterval(15_000)
        self._repeat_timer.timeout.connect(self._check_important_repeats)
        self._repeat_timer.start()

    def is_dnd(self) -> bool:
        return bool(self._config.get("features", "do_not_disturb", False))

    def _is_quiet_hours(self) -> bool:
        if not self._config.get("reminders", "quiet_hours_enabled", True):
            return False
        start = str(self._config.get("reminders", "quiet_hours_start", "22:00"))
        end = str(self._config.get("reminders", "quiet_hours_end", "07:00"))
        return is_in_quiet_hours(start, end)

    def dismiss_current(self) -> None:
        self._active_until = 0.0
        self._active_priority = 0

    def send(
        self,
        text: str,
        priority: NotifyPriority = NotifyPriority.NORMAL,
        dedup_key: Optional[str] = None,
        dedup_cooldown_s: float = 120.0,
        min_spacing_s: float = 8.0,
        duration_ms: int = 5000,
        mood_hint: str = "",
        effect_hint: str = "",
        now_monotonic: Optional[float] = None,
    ) -> bool:
        """Attempt to emit a notification, enforcing priority, cooldowns, and quiet hours."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()

        is_ui_event = bool(dedup_key and dedup_key.startswith("ui_event_"))

        if self.is_dnd() and priority < NotifyPriority.CRITICAL:
            logger.debug("Notification dropped (DND): %s", text)
            return False

        if not is_ui_event and priority < NotifyPriority.CRITICAL and self._is_quiet_hours():
            logger.debug("Notification dropped (quiet hours): %s", text)
            return False

        if priority < NotifyPriority.CRITICAL and self._is_fullscreen():
            logger.debug("Notification dropped (fullscreen): %s", text)
            return False

        if priority <= NotifyPriority.NORMAL and self._is_typing():
            logger.debug("Notification dropped (typing): %s", text)
            return False

        # Duplicate prevention
        if dedup_key:
            last_key_ts = self._dedup_cache.get(dedup_key, -1e9)
            if (now - last_key_ts) < dedup_cooldown_s:
                logger.debug("Notification dropped (dedup %s): %s", dedup_key, text)
                return False

        # Do not overlap active higher/equal priority notification (newer UI events can update prior normal bubbles)
        if now < self._active_until:
            if is_ui_event and self._active_priority <= NotifyPriority.NORMAL:
                pass
            elif priority <= self._active_priority:
                logger.debug("Notification dropped (active prio=%s >= %s): %s", self._active_priority, priority, text)
                return False

        # Only pace low/normal chatter; HIGH/URGENT/CRITICAL must not be swallowed by recent chat
        if priority <= NotifyPriority.NORMAL and (now - self._last_any_ts) < min_spacing_s:
            logger.debug("Notification dropped (spacing): %s", text)
            return False

        effective_dur = max(
            duration_ms,
            compute_reading_duration_ms(
                text,
                ms_per_word=self._bcfg.alert_ms_per_word,
                min_ms=self._bcfg.alert_min_duration_ms,
            ),
        )
        # Allow explicit short durations for charging/plug/trend and live UI reaction bubbles
        if dedup_key and dedup_key.startswith(("charging_milestone_", "battery_step_", "power_plug_", "ui_event_")):
            effective_dur = duration_ms

        self._active_until = now + (effective_dur / 1000.0)
        self._active_priority = int(priority)
        self._last_any_ts = now
        if dedup_key:
            self._dedup_cache[dedup_key] = now

        logger.debug("Notification emitted (prio=%s, dur=%dms): %s", priority.name, effective_dur, text)
        self.notify_requested.emit(text, effective_dur, mood_hint, effect_hint)
        return True

    def send_important(
        self,
        alert_id: str,
        text: str,
        effect_hint: str = "exclamation",
        now_monotonic: Optional[float] = None,
        priority_level: str = "high",
        ack_label: str = "Got it",
    ) -> bool:
        """Emit a persistent important alert requiring Snooze or Got it / Done."""
        if self.is_dnd():
            return False
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if now < self._snoozed_until.get(alert_id, 0.0):
            return False

        self._pending_important[alert_id] = {
            "text": text,
            "effect_hint": effect_hint,
            "last_sent": now,
            "priority_level": priority_level if priority_level in ("low", "normal", "high", "critical") else "high",
            "ack_label": ack_label or "Got it",
        }
        # Show one important alert at a time so multiple alerts never overwrite before being read
        if self._displayed_alert_id is None or self._displayed_alert_id == alert_id:
            self._displayed_alert_id = alert_id
            self._active_priority = int(NotifyPriority.CRITICAL)
            self._active_until = now + 30.0
            self.important_alert_requested.emit(alert_id, text, effect_hint)
        return True

    def get_alert_meta(self, alert_id: str) -> dict:
        info = self._pending_important.get(alert_id, {})
        return {
            "priority_level": str(info.get("priority_level", "high")),
            "ack_label": str(info.get("ack_label", "Got it")),
        }

    def _promote_next_important(self, now: float) -> None:
        if self._displayed_alert_id is not None or self.is_dnd() or not self._pending_important:
            return
        for aid, info in list(self._pending_important.items()):
            if now < self._snoozed_until.get(aid, 0.0):
                continue
            self._displayed_alert_id = aid
            info["last_sent"] = now
            self._active_priority = int(NotifyPriority.CRITICAL)
            self._active_until = now + 30.0
            self.important_alert_requested.emit(aid, info["text"], info["effect_hint"])
            return

    def acknowledge_alert(self, alert_id: str) -> None:
        self._pending_important.pop(alert_id, None)
        self._snoozed_until.pop(alert_id, None)
        was_displayed = self._displayed_alert_id == alert_id
        if was_displayed:
            self._displayed_alert_id = None
            self.dismiss_current()
        self.important_alert_resolved.emit(alert_id)
        if was_displayed:
            self._promote_next_important(time.monotonic())

    def snooze_alert(self, alert_id: str, now_monotonic: Optional[float] = None) -> None:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._snoozed_until[alert_id] = now + self._bcfg.alert_snooze_duration_s
        was_displayed = self._displayed_alert_id == alert_id
        if was_displayed:
            self._displayed_alert_id = None
            self.dismiss_current()
        self.important_alert_resolved.emit(alert_id)
        if was_displayed:
            self._promote_next_important(now)

    def _check_important_repeats(self) -> None:
        if self.is_dnd() or self._is_fullscreen() or self._is_typing() or not self._pending_important:
            return
        if self._displayed_alert_id is not None:
            return
        now = time.monotonic()
        for alert_id, info in list(self._pending_important.items()):
            if now < self._snoozed_until.get(alert_id, 0.0):
                continue
            if (now - info["last_sent"]) >= self._bcfg.alert_repeat_interval_s:
                self._displayed_alert_id = alert_id
                info["last_sent"] = now
                self.important_alert_requested.emit(alert_id, info["text"], info["effect_hint"])
                return

    def stop(self) -> None:
        self._repeat_timer.stop()
        self._pending_important.clear()
        self._snoozed_until.clear()
