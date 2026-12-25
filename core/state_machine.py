"""Central state machine with priority-based transitions for Pixel Cat."""

from __future__ import annotations

from enum import Enum
import logging
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

logger = logging.getLogger("pixel_cat.state_machine")


class CatState(str, Enum):
    """Supported behavioural and animation states."""

    IDLE = "idle"
    BLINKING = "blinking"
    HAPPY = "happy"
    CONFUSED = "confused"
    SURPRISED = "surprised"
    TYPING = "typing"
    SLEEPING = "sleeping"
    WAKING = "waking"
    WALKING = "walking"
    DRAGGING = "dragging"
    GREETING = "greeting"
    CONCERNED = "concerned"
    # Phase 2 states
    EXCITED = "excited"
    CURIOUS = "curious"
    RELAXED = "relaxed"
    SLEEPY = "sleepy"
    SAD = "sad"
    ANNOYED = "annoyed"
    SHY = "shy"
    PLAYFUL = "playful"
    FOCUSED = "focused"
    AFFECTIONATE = "affectionate"
    WINK = "wink"
    SETTLING = "settling"
    STRETCH = "stretch"
    # Phase 4 agility, event & alert states
    GROOMING = "grooming"
    POUNCE = "pounce"
    PEEK = "peek"
    YAWN = "yawn"
    SKID = "skid"
    DIZZY = "dizzy"
    SNIP = "snip"
    DROP = "drop"
    ALERT = "alert"


class FSMMode(str, Enum):
    """Top-level finite state machine modes: alert > typing > react > follow > roam > idle."""

    IDLE = "idle"
    ROAM = "roam"
    FOLLOW = "follow"
    TYPE = "type"
    SLEEP = "sleep"
    ALERT = "alert"
    REACT = "react"


class Priority(int, Enum):
    """Strict state priority: alert > typing > event reaction > follow > roam > idle."""

    IDLE = 0
    BLINK = 5
    ROAM = 15
    SLEEP = 25
    FOLLOW = 35
    CURSOR_REACTION = 55
    EVENT_REACTION = 55
    REMINDER_GREETING = 60
    TYPING = 70
    WAKING = 85
    ALERT = 95
    DIRECT_INTERACTION = 100


STATE_TO_MODE: dict[CatState, FSMMode] = {
    CatState.IDLE: FSMMode.IDLE,
    CatState.BLINKING: FSMMode.IDLE,
    CatState.RELAXED: FSMMode.IDLE,
    CatState.GROOMING: FSMMode.IDLE,
    CatState.STRETCH: FSMMode.IDLE,
    CatState.WALKING: FSMMode.ROAM,
    CatState.PEEK: FSMMode.ROAM,
    CatState.SKID: FSMMode.ROAM,
    CatState.SLEEPING: FSMMode.SLEEP,
    CatState.SLEEPY: FSMMode.SLEEP,
    CatState.YAWN: FSMMode.SLEEP,
    CatState.TYPING: FSMMode.TYPE,
    CatState.ALERT: FSMMode.ALERT,
    CatState.HAPPY: FSMMode.REACT,
    CatState.CONFUSED: FSMMode.REACT,
    CatState.SURPRISED: FSMMode.REACT,
    CatState.WAKING: FSMMode.REACT,
    CatState.DRAGGING: FSMMode.REACT,
    CatState.GREETING: FSMMode.REACT,
    CatState.CONCERNED: FSMMode.REACT,
    CatState.EXCITED: FSMMode.REACT,
    CatState.CURIOUS: FSMMode.REACT,
    CatState.SAD: FSMMode.REACT,
    CatState.ANNOYED: FSMMode.REACT,
    CatState.SHY: FSMMode.REACT,
    CatState.PLAYFUL: FSMMode.REACT,
    CatState.FOCUSED: FSMMode.REACT,
    CatState.AFFECTIONATE: FSMMode.REACT,
    CatState.WINK: FSMMode.REACT,
    CatState.SETTLING: FSMMode.REACT,
    CatState.POUNCE: FSMMode.REACT,
    CatState.DIZZY: FSMMode.REACT,
    CatState.SNIP: FSMMode.REACT,
    CatState.DROP: FSMMode.REACT,
}


STATE_DEFAULT_PRIORITY: dict[CatState, int] = {
    CatState.IDLE: Priority.IDLE,
    CatState.BLINKING: Priority.BLINK,
    CatState.SLEEPING: Priority.SLEEP,
    CatState.WALKING: Priority.ROAM,
    CatState.GROOMING: Priority.ROAM,
    CatState.PEEK: Priority.ROAM,
    CatState.SKID: Priority.ROAM,
    CatState.YAWN: Priority.SLEEP,
    CatState.CONFUSED: Priority.EVENT_REACTION,
    CatState.SURPRISED: Priority.EVENT_REACTION,
    CatState.HAPPY: Priority.EVENT_REACTION,
    CatState.POUNCE: Priority.EVENT_REACTION,
    CatState.DIZZY: Priority.EVENT_REACTION,
    CatState.SNIP: Priority.EVENT_REACTION,
    CatState.DROP: Priority.EVENT_REACTION,
    CatState.GREETING: Priority.REMINDER_GREETING,
    CatState.CONCERNED: Priority.REMINDER_GREETING,
    CatState.EXCITED: Priority.EVENT_REACTION,
    CatState.CURIOUS: Priority.EVENT_REACTION,
    CatState.RELAXED: Priority.IDLE,
    CatState.SLEEPY: Priority.SLEEP,
    CatState.SAD: Priority.EVENT_REACTION,
    CatState.ANNOYED: Priority.EVENT_REACTION,
    CatState.SHY: Priority.EVENT_REACTION,
    CatState.PLAYFUL: Priority.EVENT_REACTION,
    CatState.FOCUSED: Priority.EVENT_REACTION,
    CatState.AFFECTIONATE: Priority.DIRECT_INTERACTION,
    CatState.WINK: Priority.DIRECT_INTERACTION,
    CatState.SETTLING: Priority.DIRECT_INTERACTION,
    CatState.STRETCH: Priority.ROAM,
    CatState.TYPING: Priority.TYPING,
    CatState.WAKING: Priority.WAKING,
    CatState.ALERT: Priority.ALERT,
    CatState.DRAGGING: Priority.DIRECT_INTERACTION,
}


class CatStateMachine(QObject):
    """Manages Pixel Cat's active state, priority arbitration, and auto-expiry."""

    state_changed = Signal(str, str)  # (new_state, previous_state)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._state: CatState = CatState.IDLE
        self._current_priority: int = Priority.IDLE
        self._expiry_timer = QTimer(self)
        self._expiry_timer.setSingleShot(True)
        self._expiry_timer.timeout.connect(self._on_state_expired)

    @property
    def state(self) -> CatState:
        """Return the current CatState."""
        return self._state

    @property
    def mode(self) -> FSMMode:
        """Return the top-level FSM mode (idle/roam/follow/type/sleep/alert/react)."""
        if self._state == CatState.WALKING and self._current_priority == Priority.FOLLOW:
            return FSMMode.FOLLOW
        return STATE_TO_MODE.get(self._state, FSMMode.IDLE)

    @property
    def priority(self) -> int:
        """Return the active priority tier."""
        return self._current_priority

    def request_state(
        self,
        new_state: CatState,
        priority: Optional[int] = None,
        duration_ms: Optional[int] = None,
        force: bool = False,
    ) -> bool:
        """
        Attempt to transition to `new_state`.

        Transitions succeed if `force=True`, if `priority >= current_priority`,
        or if transitioning to IDLE explicitly via `reset_to_idle`.
        Returns True if the state was accepted (even if refreshing duration).
        """
        target_priority = (
            priority if priority is not None else STATE_DEFAULT_PRIORITY.get(new_state, Priority.IDLE)
        )

        # Do not let low-priority events wake a sleeping cat unless waking/alert/dragging.
        if self._state == CatState.SLEEPING and not force:
            if new_state not in (CatState.WAKING, CatState.DRAGGING, CatState.SLEEPING, CatState.ALERT):
                return False

        if not force and target_priority < self._current_priority:
            return False

        prev_state = self._state
        self._state = new_state
        self._current_priority = target_priority

        self._expiry_timer.stop()
        if duration_ms is not None and duration_ms > 0:
            self._expiry_timer.start(duration_ms)

        if prev_state != new_state:
            logger.debug("State transition: %s -> %s (prio=%d)", prev_state.value, new_state.value, target_priority)
            self.state_changed.emit(new_state.value, prev_state.value)

        return True

    def reset_to_idle(self) -> None:
        """Force immediate return to IDLE."""
        self._expiry_timer.stop()
        prev_state = self._state
        self._state = CatState.IDLE
        self._current_priority = Priority.IDLE
        if prev_state != CatState.IDLE:
            logger.debug("State reset: %s -> idle", prev_state.value)
            self.state_changed.emit(CatState.IDLE.value, prev_state.value)

    def end_state(self, expected_state: CatState) -> None:
        """Return to IDLE only if currently in `expected_state`."""
        if self._state == expected_state:
            self.reset_to_idle()

    def _on_state_expired(self) -> None:
        """Handle timed state completion."""
        self.reset_to_idle()
