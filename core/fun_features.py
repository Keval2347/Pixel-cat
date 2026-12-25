"""Part 2 Fun Features: Viva Mode, Copy-Paste Judge, Chai Break, and Festivals (Uttarayan)."""

from __future__ import annotations

from collections import deque
from datetime import date
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.mood_engine import Mood, MoodEngine
from core.notification_manager import NotificationManager, NotifyPriority
from core.state_machine import CatState, CatStateMachine, Priority
from ui.effects_controller import EffectsController
from utils.config_manager import ConfigManager

VIVA_PROMPTS: tuple[str, ...] = (
    "Explain your code.",
    "Why did you write this function like that?",
    "Walk me through this logic step by step.",
    "What happens here if the input is empty or invalid?",
    "What is the time complexity of what you just wrote?",
    "Convince me this doesn't rely on luck.",
    "If a viva examiner asked about edge cases here, what would you say?",
)

PASTE_JUDGE_QUIPS: tuple[str, ...] = (
    "Stack Overflow sends its regards.",
    "Ctrl+V working overtime today?",
    "Another snippet adopted without reading?",
    "Copy-paste speed reaching legendary levels.",
    "Did you at least understand what you just pasted?",
    "The clipboard is filing for overtime pay.",
)

CHAI_LINES: tuple[str, ...] = (
    "Chai break! Step back and sip something warm.",
    "Long session! Time for a hot cup of chai.",
    "Pause for chai — your brain earned five minutes.",
    "Steam's up! Grab some chai and stretch.",
)

# Extensible festival calendar: (month, day) -> festival_id
FESTIVALS: dict[tuple[int, int], str] = {
    (1, 14): "uttarayan",
}


class FunFeaturesManager(QObject):
    """Coordinates toggleable fun companions: Viva, Copy-Paste Judge, Chai Break, Uttarayan."""

    kite_chase_requested = Signal()

    def __init__(
        self,
        config: ConfigManager,
        state_machine: CatStateMachine,
        mood_engine: MoodEngine,
        effects: EffectsController,
        notifications: NotificationManager,
        can_interrupt_fn: Optional[Callable[[], bool]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._sm = state_machine
        self._mood = mood_engine
        self._effects = effects
        self._notify = notifications
        self._can_interrupt = can_interrupt_fn or (lambda: True)

        self._last_viva_prompt: Optional[str] = None
        self._last_paste_quip: Optional[str] = None
        self._last_chai_line: Optional[str] = None

        # Copy-paste burst tracking
        self._paste_timestamps: deque[float] = deque()
        self._paste_window_s = 25.0
        self._paste_threshold = 3
        self._last_judge_ts = -1e9
        self._judge_cooldown_s = 45.0

        # Chai break cooldown
        self._last_chai_ts = -1e9
        self._chai_cooldown_s = 2700.0  # 45 min

        # Uttarayan tracking
        self._greeted_festival_date: Optional[str] = None

        # Periodic timers
        self._viva_timer = QTimer(self)
        self._viva_timer.setInterval(20 * 60 * 1000)  # every 20 min when idle
        self._viva_timer.timeout.connect(self._on_viva_timer)

        self._festival_timer = QTimer(self)
        self._festival_timer.setInterval(8 * 60 * 1000)
        self._festival_timer.timeout.connect(self._on_festival_timer)

        self._viva_stare_timer = QTimer(self)
        self._viva_stare_timer.setSingleShot(True)
        self._viva_stare_timer.timeout.connect(self._deliver_viva_question)

    def start(self) -> None:
        self._viva_timer.start()
        self._festival_timer.start()
        QTimer.singleShot(3500, lambda: self.check_festival())

    def stop(self) -> None:
        self._viva_timer.stop()
        self._festival_timer.stop()
        self._viva_stare_timer.stop()

    @staticmethod
    def _pick_non_repeating(pool: tuple[str, ...], last: Optional[str]) -> str:
        choices = [x for x in pool if x != last] or list(pool)
        return random.choice(choices)

    # ------------------------------------------------------------------
    # 5. Viva Mode
    # ------------------------------------------------------------------
    def _on_viva_timer(self) -> None:
        if self._can_interrupt():
            self.trigger_viva(immediate=False)

    def trigger_viva(self, immediate: bool = False) -> Optional[str]:
        """Enter a silent stare, then ask a varied viva question."""
        if not self._config.get("features", "viva_mode_enabled", True):
            return None
        if self._sm.state in (CatState.SLEEPING, CatState.DRAGGING, CatState.ALERT, CatState.WAKING):
            return None

        self._mood.transition(Mood.FOCUSED, intensity=0.8, force=True)
        self._sm.request_state(CatState.FOCUSED, Priority.REMINDER_GREETING, duration_ms=3000)

        if immediate:
            return self._deliver_viva_question()
        self._viva_stare_timer.start(2200)
        return None

    def _deliver_viva_question(self) -> Optional[str]:
        if not self._config.get("features", "viva_mode_enabled", True):
            return None
        question = self._pick_non_repeating(VIVA_PROMPTS, self._last_viva_prompt)
        self._last_viva_prompt = question
        self._sm.request_state(CatState.CURIOUS, Priority.REMINDER_GREETING, duration_ms=2600)
        self._effects.show_effect("question", 1800)
        self._notify.send(
            question,
            priority=NotifyPriority.HIGH,
            dedup_key="viva_question",
            dedup_cooldown_s=0.0,
            duration_ms=5200,
            effect_hint="question",
        )
        return question

    # ------------------------------------------------------------------
    # 6. Copy-Paste Judge
    # ------------------------------------------------------------------
    def on_clipboard_action(self, action: str, now_monotonic: Optional[float] = None) -> Optional[str]:
        """Track quick consecutive pastes and issue varied sarcastic/playful quips."""
        if action != "paste" or not self._config.get("features", "copy_paste_judge_enabled", True):
            return None
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._paste_timestamps.append(now)
        cutoff = now - self._paste_window_s
        while self._paste_timestamps and self._paste_timestamps[0] < cutoff:
            self._paste_timestamps.popleft()

        if len(self._paste_timestamps) < self._paste_threshold:
            return None
        if (now - self._last_judge_ts) < self._judge_cooldown_s:
            return None

        self._last_judge_ts = now
        self._paste_timestamps.clear()
        quip = self._pick_non_repeating(PASTE_JUDGE_QUIPS, self._last_paste_quip)
        self._last_paste_quip = quip

        self._mood.transition(Mood.ANNOYED, intensity=0.75, force=True)
        self._sm.request_state(CatState.CONFUSED, Priority.EVENT_REACTION, duration_ms=2200)
        self._effects.show_effect("question", 1600)
        self._notify.send(
            quip,
            priority=NotifyPriority.HIGH,
            dedup_key="ui_event_paste_judge",
            dedup_cooldown_s=3.0,
            duration_ms=4200,
            effect_hint="question",
        )
        return quip

    # ------------------------------------------------------------------
    # 7. Chai Break
    # ------------------------------------------------------------------
    def on_activity_streak(self, streak_seconds: int, now_monotonic: Optional[float] = None) -> Optional[str]:
        if streak_seconds < 45 * 60:
            return None
        return self.trigger_chai_break(now_monotonic=now_monotonic)

    def on_focus_completed(self, minutes: int, now_monotonic: Optional[float] = None) -> Optional[str]:
        if minutes < 25:
            return None
        return self.trigger_chai_break(now_monotonic=now_monotonic)

    def trigger_chai_break(
        self,
        force: bool = False,
        now_monotonic: Optional[float] = None,
    ) -> Optional[str]:
        """Show tiny chai cup effect + warm break message after long work."""
        if not self._config.get("features", "chai_break_enabled", True):
            return None
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if not force and (now - self._last_chai_ts) < self._chai_cooldown_s:
            return None

        self._last_chai_ts = now
        msg = self._pick_non_repeating(CHAI_LINES, self._last_chai_line)
        self._last_chai_line = msg
        self._mood.transition(Mood.RELAXED, intensity=0.85, force=True)
        self._sm.request_state(CatState.HAPPY, Priority.REMINDER_GREETING, duration_ms=3000)
        self._effects.show_effect("chai", 4500)
        self._notify.send(
            msg,
            priority=NotifyPriority.HIGH,
            dedup_key="chai_break",
            dedup_cooldown_s=10.0,
            duration_ms=5200,
            effect_hint="chai",
        )
        return msg

    # ------------------------------------------------------------------
    # 8. Uttarayan (14 January Kite Chase) & Festival Registry
    # ------------------------------------------------------------------
    def _on_festival_timer(self) -> None:
        if self._can_interrupt():
            self.check_festival()

    def active_festival(self, today: Optional[date] = None) -> Optional[str]:
        d = today or date.today()
        return FESTIVALS.get((d.month, d.day))

    def check_festival(self, today: Optional[date] = None) -> Optional[str]:
        """Run festive behavior when enabled and today matches a registered festival."""
        if not self._config.get("features", "festival_mode_enabled", True):
            return None
        d = today or date.today()
        fest = self.active_festival(d)
        if fest != "uttarayan":
            return None

        self._mood.transition(Mood.PLAYFUL, intensity=0.9, force=True)
        self._effects.show_effect("kite", 4500)
        self.kite_chase_requested.emit()

        day_key = d.isoformat()
        if self._greeted_festival_date != day_key:
            self._greeted_festival_date = day_key
            self._notify.send(
                "Happy Uttarayan! Kai po che! Watch me chase that kite!",
                priority=NotifyPriority.HIGH,
                dedup_key=f"festival_{day_key}",
                dedup_cooldown_s=60.0,
                duration_ms=5200,
                effect_hint="kite",
            )
        return fest
