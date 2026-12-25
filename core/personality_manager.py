"""Personality presets and behavioural profiles for Pixel Cat."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from PySide6.QtCore import QObject, Signal

from utils.config_manager import ConfigManager


class PersonalityType(str, Enum):
    FRIENDLY = "friendly"
    LAZY = "lazy"
    PLAYFUL = "playful"
    SARCASTIC = "sarcastic"


@dataclass(frozen=True)
class PersonalityProfile:
    key: PersonalityType
    display_name: str
    description: str
    baseline_mood: str
    pet_mood: str
    drag_mood: str
    wander_min_ms: int
    wander_max_ms: int
    cursor_follow_chance: float
    sleepy_threshold_scale: float
    idle_mood_pool: tuple[str, ...]
    unsolicited_talk_chance: float


PERSONALITY_PROFILES: dict[PersonalityType, PersonalityProfile] = {
    PersonalityType.FRIENDLY: PersonalityProfile(
        key=PersonalityType.FRIENDLY,
        display_name="Friendly",
        description="Warm, affectionate, loves petting, gentle reminders and positive chats.",
        baseline_mood="happy",
        pet_mood="affectionate",
        drag_mood="surprised",
        wander_min_ms=10000,
        wander_max_ms=18000,
        cursor_follow_chance=0.35,
        sleepy_threshold_scale=1.0,
        idle_mood_pool=("happy", "curious", "relaxed", "affectionate"),
        unsolicited_talk_chance=0.45,
    ),
    PersonalityType.LAZY: PersonalityProfile(
        key=PersonalityType.LAZY,
        display_name="Lazy",
        description="Sleepy, slow-paced, ignores the cursor often, and loves naps.",
        baseline_mood="relaxed",
        pet_mood="relaxed",
        drag_mood="annoyed",
        wander_min_ms=18000,
        wander_max_ms=32000,
        cursor_follow_chance=0.12,
        sleepy_threshold_scale=0.65,
        idle_mood_pool=("relaxed", "sleepy", "shy"),
        unsolicited_talk_chance=0.25,
    ),
    PersonalityType.PLAYFUL: PersonalityProfile(
        key=PersonalityType.PLAYFUL,
        display_name="Playful",
        description="Energetic, chases your cursor, loves dragging/petting and silly faces.",
        baseline_mood="playful",
        pet_mood="playful",
        drag_mood="playful",
        wander_min_ms=7000,
        wander_max_ms=13000,
        cursor_follow_chance=0.65,
        sleepy_threshold_scale=1.25,
        idle_mood_pool=("playful", "excited", "curious", "happy"),
        unsolicited_talk_chance=0.55,
    ),
    PersonalityType.SARCASTIC: PersonalityProfile(
        key=PersonalityType.SARCASTIC,
        display_name="Sarcastic",
        description="Witty, dramatic, easily unimpressed, and teasingly observant.",
        baseline_mood="curious",
        pet_mood="shy",
        drag_mood="annoyed",
        wander_min_ms=12000,
        wander_max_ms=22000,
        cursor_follow_chance=0.22,
        sleepy_threshold_scale=1.0,
        idle_mood_pool=("curious", "annoyed", "focused", "playful"),
        unsolicited_talk_chance=0.40,
    ),
}


class PersonalityManager(QObject):
    """Manages active personality selection and behavioural parameters."""

    personality_changed = Signal(str)

    def __init__(self, config: ConfigManager, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._config = config
        raw = str(config.get("personality", "active", PersonalityType.FRIENDLY.value)).lower()
        self._current = self._parse_type(raw)

    @staticmethod
    def _parse_type(value: str) -> PersonalityType:
        for pt in PersonalityType:
            if pt.value == value:
                return pt
        return PersonalityType.FRIENDLY

    @property
    def current(self) -> PersonalityType:
        return self._current

    @property
    def profile(self) -> PersonalityProfile:
        return PERSONALITY_PROFILES[self._current]

    def set_personality(self, value: str | PersonalityType) -> bool:
        target = value if isinstance(value, PersonalityType) else self._parse_type(str(value).lower())
        changed = target != self._current
        self._current = target
        self._config.set("personality", "active", target.value)
        if changed:
            self.personality_changed.emit(target.value)
        return changed
