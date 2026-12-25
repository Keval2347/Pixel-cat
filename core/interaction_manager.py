"""Direct interaction handler: single/double/repeated clicks, petting, and dragging."""

from __future__ import annotations

from collections import deque
import random
import time
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.behaviour_memory import BehaviourMemory
from core.dialogue_manager import DialogueManager
from core.energy_manager import EnergyManager
from core.mood_engine import Mood, MoodEngine
from core.personality_manager import PersonalityManager
from core.state_machine import CatState, CatStateMachine, Priority
from utils.config_manager import ConfigManager


class InteractionManager(QObject):
    """Translates direct cat interactions into mood, energy, state, effects, and dialogue."""

    effect_requested = Signal(str, int)  # (effect_name, duration_ms)

    def __init__(
        self,
        config: ConfigManager,
        state_machine: CatStateMachine,
        mood_engine: MoodEngine,
        personality: PersonalityManager,
        energy: EnergyManager,
        memory: BehaviourMemory,
        dialogue: DialogueManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._sm = state_machine
        self._mood = mood_engine
        self._personality = personality
        self._energy = energy
        self._memory = memory
        self._dialogue = dialogue

        self._click_times: deque[float] = deque()
        self._pet_motion_times: deque[float] = deque()
        self._is_petting = False

        self._pet_stop_timer = QTimer(self)
        self._pet_stop_timer.setSingleShot(True)
        self._pet_stop_timer.setInterval(950)
        self._pet_stop_timer.timeout.connect(self.on_pet_stopped)

    def on_single_click(self, now_monotonic: Optional[float] = None) -> None:
        """Handle single click: wake if sleeping, or varied reaction + repeated click check."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._memory.record_interaction("clicks")

        if self._sm.state == CatState.SLEEPING:
            self._sm.request_state(CatState.WAKING, Priority.WAKING, duration_ms=1300, force=True)
            self._mood.transition(Mood.CURIOUS, intensity=0.6, force=True, now_monotonic=now)
            return

        # Track repeated clicks
        self._click_times.append(now)
        while self._click_times and (now - self._click_times[0]) > 3.0:
            self._click_times.popleft()

        if len(self._click_times) >= 4:
            self._click_times.clear()
            self._on_repeated_clicks(now)
            return

        # Varied single-click expressions
        profile = self._personality.profile
        if profile.key.value == "sarcastic":
            choices = (CatState.CONFUSED, CatState.BLINKING, CatState.ANNOYED)
        elif profile.key.value == "lazy":
            choices = (CatState.BLINKING, CatState.SLEEPY, CatState.RELAXED)
        elif profile.key.value == "playful":
            choices = (CatState.WINK, CatState.SURPRISED, CatState.PLAYFUL, CatState.HAPPY)
        else:
            choices = (CatState.HAPPY, CatState.SURPRISED, CatState.WINK, CatState.BLINKING)

        chosen = random.choice(choices)
        self._sm.request_state(chosen, Priority.DIRECT_INTERACTION, duration_ms=1200)
        if chosen in (CatState.HAPPY, CatState.WINK):
            self._mood.transition(Mood.HAPPY, intensity=0.7, now_monotonic=now)
            self.effect_requested.emit("spark", 1000)
        elif chosen == CatState.SURPRISED:
            self._mood.transition(Mood.SURPRISED, intensity=0.65, now_monotonic=now)
            self.effect_requested.emit("exclamation", 900)

    def on_double_click(self, now_monotonic: Optional[float] = None) -> None:
        """Handle double-click: special happy/curious reaction and occasional dialogue."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._memory.record_interaction("double_clicks")
        self._energy.on_playful_action()

        if self._personality.current.value == "lazy":
            self._mood.transition(Mood.CURIOUS, intensity=0.65, force=True, now_monotonic=now)
            self._sm.request_state(CatState.CURIOUS, Priority.DIRECT_INTERACTION, duration_ms=1600)
            self.effect_requested.emit("question", 1200)
        else:
            self._mood.transition(Mood.EXCITED, intensity=0.85, force=True, now_monotonic=now)
            self._sm.request_state(CatState.EXCITED, Priority.DIRECT_INTERACTION, duration_ms=1600)
            self.effect_requested.emit("star", 1200)

        self._dialogue.trigger_interactive("double_click", min_cooldown_s=5.0, now_monotonic=now)

    def _on_repeated_clicks(self, now: float) -> None:
        if self._personality.current.value == "sarcastic":
            self._mood.transition(Mood.ANNOYED, intensity=0.75, force=True, now_monotonic=now)
            self._sm.request_state(CatState.ANNOYED, Priority.DIRECT_INTERACTION, duration_ms=1600)
            self.effect_requested.emit("exclamation", 1000)
        else:
            self._mood.transition(Mood.PLAYFUL, intensity=0.8, force=True, now_monotonic=now)
            self._sm.request_state(CatState.PLAYFUL, Priority.DIRECT_INTERACTION, duration_ms=1600)
            self.effect_requested.emit("question", 1000)
        self._dialogue.trigger_interactive("repeated_click", min_cooldown_s=6.0, now_monotonic=now)

    def on_pet_motion(self, now_monotonic: Optional[float] = None) -> bool:
        """Detect gentle repeated hover motion over the cat body (distinct from dragging)."""
        if not self._config.get("features", "petting_reactions", True):
            return False
        if self._sm.state in (CatState.DRAGGING, CatState.SLEEPING, CatState.WAKING):
            return False

        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._pet_motion_times.append(now)
        while self._pet_motion_times and (now - self._pet_motion_times[0]) > 1.4:
            self._pet_motion_times.popleft()

        if len(self._pet_motion_times) < 6:
            return False

        self._pet_stop_timer.start()
        if not self._is_petting:
            self._is_petting = True
            self._memory.record_interaction("pets")
            target_mood = self._personality.profile.pet_mood
            self._mood.transition(target_mood, intensity=0.9, force=True, now_monotonic=now)
            self._sm.request_state(CatState.AFFECTIONATE, Priority.DIRECT_INTERACTION, duration_ms=2200)
            self.effect_requested.emit("heart", 1600)
            if random.random() < 0.6:
                self._dialogue.trigger_interactive("petting", min_cooldown_s=7.0, now_monotonic=now)
        else:
            # Keep affectionate state alive gently while petting continues
            self._sm.request_state(CatState.AFFECTIONATE, Priority.DIRECT_INTERACTION, duration_ms=1400)
            if random.random() < 0.15:
                self.effect_requested.emit("heart", 1200)
        return True

    def on_pet_stopped(self) -> None:
        """Gradually recover after petting ends without interrupting higher-priority work."""
        if not self._is_petting:
            return
        self._is_petting = False
        self._pet_motion_times.clear()
        if self._sm.state == CatState.AFFECTIONATE:
            self._sm.end_state(CatState.AFFECTIONATE)

    def on_drag_start(self, now_monotonic: Optional[float] = None) -> None:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._is_petting = False
        self._pet_stop_timer.stop()
        self._memory.record_interaction("drags")
        self._energy.on_playful_action()
        self._mood.transition(Mood.SURPRISED, intensity=0.8, force=True, now_monotonic=now)
        self._sm.request_state(CatState.DRAGGING, Priority.DIRECT_INTERACTION, force=True)
        self.effect_requested.emit("exclamation", 900)

    def on_drag_move(self, now_monotonic: Optional[float] = None) -> None:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        drag_mood = self._personality.profile.drag_mood
        self._mood.transition(drag_mood, intensity=0.75, now_monotonic=now)

    def on_drag_end(self, now_monotonic: Optional[float] = None) -> None:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._sm.request_state(CatState.SETTLING, Priority.DIRECT_INTERACTION, duration_ms=550, force=True)
        if random.random() < 0.45:
            self._dialogue.trigger_interactive("dragging", min_cooldown_s=6.0, now_monotonic=now)
