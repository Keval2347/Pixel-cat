"""Autonomous Life Engine & Context-Aware Behaviour Scheduler for Pixel Cat."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import random
import time
from typing import Optional

from core.adaptive_preferences import AdaptivePreferences
from core.energy_manager import EnergyManager
from core.mood_engine import Mood, MoodEngine
from core.personality_manager import PersonalityManager, PersonalityType
from core.state_machine import Priority
from utils.behavior_config import BehaviorConfig
from utils.time_manager import get_time_period

ALL_PERSONALITIES = frozenset(p.value for p in PersonalityType)


@dataclass(frozen=True)
class AutonomousBehaviour:
    name: str
    category: str              # grooming | playing | exploring | resting | observing
    base_weight: float
    min_duration_ms: int
    max_duration_ms: int
    cooldown_s: float
    energy_cost: float         # negative = recovers energy
    allowed_personalities: frozenset[str] = ALL_PERSONALITIES
    interruptible: bool = True
    requires_move: bool = False
    requires_cursor_games: bool = False


@dataclass
class SchedulerContext:
    is_typing: bool = False
    is_away: bool = False
    is_focusing: bool = False
    is_fullscreen: bool = False
    cursor_games_enabled: bool = True
    current_priority: int = Priority.IDLE
    now_dt: Optional[datetime] = None


def build_behaviour_catalog(bcfg: BehaviorConfig) -> list[AutonomousBehaviour]:
    """Build autonomous behaviour definitions from central BehaviorConfig."""
    return [
        # Grooming
        AutonomousBehaviour("groom_paws", "grooming", 1.1, bcfg.groom_min_ms, bcfg.groom_max_ms, bcfg.groom_cooldown_s, bcfg.groom_energy_cost),
        AutonomousBehaviour("wash_face", "grooming", 0.9, bcfg.groom_min_ms, bcfg.groom_max_ms, bcfg.groom_cooldown_s, bcfg.groom_energy_cost),
        AutonomousBehaviour("clean_ears", "grooming", 0.7, bcfg.groom_min_ms, bcfg.groom_max_ms, bcfg.groom_cooldown_s * 1.2, bcfg.groom_energy_cost),
        # Playing
        AutonomousBehaviour("play_tail", "playing", 0.9, bcfg.play_min_ms, bcfg.play_max_ms, bcfg.play_cooldown_s, bcfg.play_energy_cost * 0.7),
        AutonomousBehaviour("chase_insect", "playing", 1.1, bcfg.play_min_ms, bcfg.play_max_ms, bcfg.play_cooldown_s, bcfg.play_energy_cost, requires_move=True),
        AutonomousBehaviour("play_pixel_spark", "playing", 0.85, bcfg.play_min_ms, bcfg.play_max_ms, bcfg.play_cooldown_s, bcfg.play_energy_cost * 0.6),
        AutonomousBehaviour("playful_jump", "playing", 0.85, bcfg.play_min_ms, bcfg.play_max_ms, bcfg.play_cooldown_s, bcfg.play_energy_cost, requires_move=True),
        AutonomousBehaviour("short_sprint", "playing", 0.75, bcfg.play_min_ms, bcfg.play_max_ms, bcfg.play_cooldown_s * 1.2, bcfg.play_energy_cost * 1.2, requires_move=True),
        # Exploring
        AutonomousBehaviour("roam_desktop", "exploring", 1.2, bcfg.explore_min_ms, bcfg.explore_max_ms, bcfg.explore_cooldown_s, bcfg.explore_energy_cost, requires_move=True),
        AutonomousBehaviour("visit_favourite", "exploring", 1.0, bcfg.explore_min_ms, bcfg.explore_max_ms, bcfg.explore_cooldown_s * 1.2, bcfg.explore_energy_cost * 0.8, requires_move=True),
        AutonomousBehaviour("explore_edges", "exploring", 0.9, bcfg.explore_min_ms, bcfg.explore_max_ms, bcfg.explore_cooldown_s * 1.1, bcfg.explore_energy_cost, requires_move=True),
        AutonomousBehaviour("peek_edge", "exploring", 0.8, bcfg.explore_min_ms, bcfg.explore_max_ms, bcfg.explore_cooldown_s * 1.3, bcfg.explore_energy_cost * 0.7, requires_move=True),
        # Resting (includes quiet sitting)
        AutonomousBehaviour("sit_quietly", "resting", 1.4, bcfg.rest_min_ms, bcfg.rest_max_ms, bcfg.rest_cooldown_s * 0.6, -bcfg.rest_energy_gain * 0.5),
        AutonomousBehaviour("stretch", "resting", 1.0, bcfg.rest_min_ms, bcfg.rest_max_ms, bcfg.rest_cooldown_s, -bcfg.rest_energy_gain * 0.4),
        AutonomousBehaviour("yawn", "resting", 0.75, 1400, 2200, bcfg.rest_cooldown_s * 1.2, -bcfg.rest_energy_gain * 0.6),
        AutonomousBehaviour("curl_rest", "resting", 0.85, bcfg.rest_min_ms, bcfg.rest_max_ms, bcfg.rest_cooldown_s * 1.4, -bcfg.rest_energy_gain),
        # Observing
        AutonomousBehaviour("watch_cursor", "observing", 1.0, bcfg.observe_min_ms, bcfg.observe_max_ms, bcfg.observe_cooldown_s, bcfg.observe_energy_cost, requires_cursor_games=True),
        AutonomousBehaviour("look_around", "observing", 1.15, bcfg.observe_min_ms, bcfg.observe_max_ms, bcfg.observe_cooldown_s, bcfg.observe_energy_cost),
        AutonomousBehaviour("turn_head", "observing", 0.95, bcfg.observe_min_ms, bcfg.observe_max_ms, bcfg.observe_cooldown_s, bcfg.observe_energy_cost),
    ]


class BehaviourScheduler:
    """Selects context-aware, non-repeating autonomous behaviours using weighted sampling."""

    def __init__(
        self,
        behavior_config: BehaviorConfig,
        personality: PersonalityManager,
        mood_engine: MoodEngine,
        energy: EnergyManager,
        adaptive_prefs: Optional[AdaptivePreferences] = None,
        rng: Optional[random.Random] = None,
    ) -> None:
        self._bcfg = behavior_config
        self._personality = personality
        self._mood = mood_engine
        self._energy = energy
        self._adaptive = adaptive_prefs
        self._rng = rng or random.Random()

        self._catalog: dict[str, AutonomousBehaviour] = {
            b.name: b for b in build_behaviour_catalog(behavior_config)
        }
        self._cooldown_until: dict[str, float] = {}
        self._last_behaviour: Optional[str] = None
        self._current_behaviour: Optional[AutonomousBehaviour] = None

    @property
    def current_behaviour(self) -> Optional[AutonomousBehaviour]:
        return self._current_behaviour

    @property
    def last_behaviour_name(self) -> Optional[str]:
        return self._last_behaviour

    def get_cooldowns(self, now_monotonic: Optional[float] = None) -> dict[str, float]:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        return {k: round(v - now, 1) for k, v in self._cooldown_until.items() if v > now}

    def should_interrupt(self, incoming_priority: int) -> bool:
        if self._current_behaviour is None:
            return True
        if not self._current_behaviour.interruptible and incoming_priority < Priority.ALERT:
            return False
        return incoming_priority > Priority.ROAM

    def complete_current(self) -> None:
        self._current_behaviour = None

    def compute_weights(
        self,
        ctx: SchedulerContext,
        now_monotonic: Optional[float] = None,
    ) -> dict[str, float]:
        """Compute context-sensitive selection weights for every eligible behaviour."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        pkey = self._personality.current.value
        energy_tier = self._energy.tier
        mood = self._mood.mood
        period = get_time_period(ctx.now_dt)

        weights: dict[str, float] = {}
        for name, b in self._catalog.items():
            if name == self._last_behaviour:
                continue
            if pkey not in b.allowed_personalities:
                continue
            if now < self._cooldown_until.get(name, 0.0):
                continue
            if b.requires_cursor_games and not ctx.cursor_games_enabled:
                continue
            if ctx.is_typing and (b.requires_move or b.category == "playing"):
                continue
            if ctx.is_focusing and b.category in ("playing", "exploring"):
                continue
            if ctx.is_fullscreen and b.requires_move:
                continue

            w = b.base_weight

            # Personality modifiers
            if pkey == PersonalityType.LAZY.value:
                if b.category == "resting":
                    w *= 2.0
                elif b.category in ("playing", "exploring"):
                    w *= 0.45
            elif pkey == PersonalityType.PLAYFUL.value:
                if b.category in ("playing", "exploring"):
                    w *= 1.85
                elif b.category == "resting":
                    w *= 0.65
            elif pkey == PersonalityType.FRIENDLY.value:
                if b.category in ("grooming", "observing", "resting"):
                    w *= 1.35
            elif pkey == PersonalityType.SARCASTIC.value:
                if b.category == "observing":
                    w *= 1.5

            # Energy modifiers
            if energy_tier in ("low", "very_low"):
                if b.category in ("resting", "grooming"):
                    w *= 2.3 if energy_tier == "very_low" else 1.6
                elif b.category == "playing":
                    w *= 0.25 if energy_tier == "very_low" else 0.5
                elif b.category == "exploring":
                    w *= 0.5
            elif energy_tier == "high":
                if b.category in ("playing", "exploring"):
                    w *= 1.35

            # Time-of-day soft preferences
            if period == "morning":
                if b.category in ("exploring", "observing"):
                    w *= 1.35
            elif period == "afternoon":
                if b.category in ("observing", "resting"):
                    w *= 1.25
            elif period == "evening":
                if b.category in ("playing", "grooming"):
                    w *= 1.3
            elif period == "night":
                if b.category in ("resting", "grooming"):
                    w *= 1.65
                elif b.category == "playing":
                    w *= 0.55

            # Mood & user presence modifiers
            if mood in (Mood.PLAYFUL, Mood.EXCITED) and b.category == "playing":
                w *= 1.4
            elif mood in (Mood.SLEEPY, Mood.RELAXED) and b.category == "resting":
                w *= 1.4

            if ctx.is_away and b.category == "exploring":
                w *= 1.35
            if ctx.is_focusing and b.category in ("resting", "observing"):
                w *= 1.5

            # Adaptive interaction preferences
            if self._adaptive is not None:
                if b.category == "playing":
                    w *= self._adaptive.playful_multiplier
                elif b.category == "exploring":
                    w *= self._adaptive.explore_multiplier

            if w > 0.01:
                weights[name] = round(w, 4)

        return weights

    def select_next(
        self,
        ctx: SchedulerContext,
        now_monotonic: Optional[float] = None,
    ) -> tuple[AutonomousBehaviour, int]:
        """Select the next autonomous behaviour and duration, recording cooldowns & energy."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        weights = self.compute_weights(ctx, now_monotonic=now)

        if not weights:
            chosen = self._catalog["sit_quietly"]
        else:
            names = list(weights.keys())
            w_vals = list(weights.values())
            picked_name = self._rng.choices(names, weights=w_vals, k=1)[0]
            chosen = self._catalog[picked_name]

        duration_ms = self._rng.randint(chosen.min_duration_ms, chosen.max_duration_ms)
        self._last_behaviour = chosen.name
        self._current_behaviour = chosen
        self._cooldown_until[chosen.name] = now + chosen.cooldown_s
        if chosen.energy_cost != 0.0:
            self._energy.adjust(-chosen.energy_cost)

        return chosen, duration_ms

    def trigger_manual(self, name: str) -> Optional[tuple[AutonomousBehaviour, int]]:
        """Force-select a specific behaviour (e.g., from DebugOverlay)."""
        b = self._catalog.get(name)
        if b is None:
            return None
        dur = (b.min_duration_ms + b.max_duration_ms) // 2
        self._last_behaviour = b.name
        self._current_behaviour = b
        return b, dur
