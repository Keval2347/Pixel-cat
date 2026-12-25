"""Structured mood engine with cooldowns, recovery, and animation/tail mapping."""

from __future__ import annotations

from enum import Enum
import time
from typing import Optional

from PySide6.QtCore import QObject, Signal

from core.state_machine import CatState


class Mood(str, Enum):
    HAPPY = "happy"
    EXCITED = "excited"
    CURIOUS = "curious"
    RELAXED = "relaxed"
    SLEEPY = "sleepy"
    SAD = "sad"
    ANNOYED = "annoyed"
    SHY = "shy"
    PLAYFUL = "playful"
    FOCUSED = "focused"
    SURPRISED = "surprised"
    AFFECTIONATE = "affectionate"


MOOD_TO_STATE: dict[Mood, CatState] = {
    Mood.HAPPY: CatState.HAPPY,
    Mood.EXCITED: CatState.EXCITED,
    Mood.CURIOUS: CatState.CURIOUS,
    Mood.RELAXED: CatState.RELAXED,
    Mood.SLEEPY: CatState.SLEEPY,
    Mood.SAD: CatState.SAD,
    Mood.ANNOYED: CatState.ANNOYED,
    Mood.SHY: CatState.SHY,
    Mood.PLAYFUL: CatState.PLAYFUL,
    Mood.FOCUSED: CatState.FOCUSED,
    Mood.SURPRISED: CatState.SURPRISED,
    Mood.AFFECTIONATE: CatState.AFFECTIONATE,
}

MOOD_TO_TAIL: dict[Mood, str] = {
    Mood.HAPPY: "happy",
    Mood.EXCITED: "excited",
    Mood.CURIOUS: "curious",
    Mood.RELAXED: "relaxed",
    Mood.SLEEPY: "sleepy",
    Mood.SAD: "sleepy",
    Mood.ANNOYED: "annoyed",
    Mood.SHY: "relaxed",
    Mood.PLAYFUL: "excited",
    Mood.FOCUSED: "relaxed",
    Mood.SURPRISED: "curious",
    Mood.AFFECTIONATE: "happy",
}

MOOD_TO_EFFECT: dict[Mood, Optional[str]] = {
    Mood.HAPPY: "spark",
    Mood.EXCITED: "star",
    Mood.CURIOUS: "question",
    Mood.RELAXED: None,
    Mood.SLEEPY: "zzz",
    Mood.SAD: None,
    Mood.ANNOYED: "exclamation",
    Mood.SHY: "heart",
    Mood.PLAYFUL: "star",
    Mood.FOCUSED: None,
    Mood.SURPRISED: "exclamation",
    Mood.AFFECTIONATE: "heart",
}


class MoodEngine(QObject):
    """Manages Pixel Cat's emotional state with structured transitions and recovery."""

    mood_changed = Signal(str, str)  # (new_mood, tail_style)

    def __init__(
        self,
        initial_mood: str = Mood.HAPPY.value,
        cooldown_seconds: float = 2.5,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._mood = self._parse_mood(initial_mood)
        self._intensity: float = 0.6
        self._cooldown_s = cooldown_seconds
        self._last_change_ts = 0.0

    @staticmethod
    def _parse_mood(value: str) -> Mood:
        for m in Mood:
            if m.value == value:
                return m
        return Mood.HAPPY

    @property
    def mood(self) -> Mood:
        return self._mood

    @property
    def intensity(self) -> float:
        return self._intensity

    @property
    def tail_style(self) -> str:
        return MOOD_TO_TAIL.get(self._mood, "relaxed")

    def state_for_mood(self, mood: Optional[Mood] = None) -> CatState:
        return MOOD_TO_STATE.get(mood or self._mood, CatState.IDLE)

    def effect_for_mood(self, mood: Optional[Mood] = None) -> Optional[str]:
        return MOOD_TO_EFFECT.get(mood or self._mood)

    def transition(
        self,
        target: Mood | str,
        intensity: float = 0.7,
        force: bool = False,
        now_monotonic: Optional[float] = None,
    ) -> bool:
        """Attempt a structured mood transition respecting cooldown unless forced."""
        target_mood = target if isinstance(target, Mood) else self._parse_mood(str(target))
        now = now_monotonic if now_monotonic is not None else time.monotonic()

        if not force and target_mood != self._mood:
            if (now - self._last_change_ts) < self._cooldown_s:
                return False

        self._intensity = max(0.1, min(1.0, intensity))
        changed = target_mood != self._mood
        self._mood = target_mood
        self._last_change_ts = now
        if changed:
            self.mood_changed.emit(self._mood.value, self.tail_style)
        return True

    def recover_towards(self, baseline: Mood | str, step: float = 0.08) -> None:
        """Gradually recover intensity and drift back toward baseline mood when calm."""
        base_mood = baseline if isinstance(baseline, Mood) else self._parse_mood(str(baseline))
        if self._mood == base_mood:
            self._intensity = max(0.4, self._intensity - step * 0.5)
            return

        self._intensity -= step
        if self._intensity <= 0.25:
            self.transition(base_mood, intensity=0.55, force=True)

    def reset(self, baseline: Mood | str = Mood.HAPPY) -> None:
        self.transition(baseline, intensity=0.6, force=True)
