"""Sleep, wake-up, and system inactivity lifecycle controller for Pixel Cat."""

from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.energy_manager import EnergyManager
from core.idle_detector import IdleDetector
from core.mood_engine import Mood, MoodEngine
from core.personality_manager import PersonalityManager
from core.reminder_manager import ReminderManager
from core.state_machine import CatState, CatStateMachine, Priority
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.sleep_controller")


class SleepController(QObject):
    """Monitors OS inactivity and drives sleepy, sleeping, and wake transitions."""

    sleep_state_changed = Signal(bool)

    def __init__(
        self,
        config: ConfigManager,
        behavior_config: BehaviorConfig,
        state_machine: CatStateMachine,
        idle_detector: IdleDetector,
        reminders: ReminderManager,
        stop_motion_fn: Callable[[], None],
        pause_bg_timers_fn: Callable[[], None],
        resume_bg_timers_fn: Callable[[], None],
        set_idle_interval_fn: Callable[[int], None],
        on_wake_reset_fn: Callable[[float], None],
        personality: Optional[PersonalityManager] = None,
        mood_engine: Optional[MoodEngine] = None,
        energy_manager: Optional[EnergyManager] = None,
        dialogue_manager=None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._bcfg = behavior_config
        self._sm = state_machine
        self._idle_detector = idle_detector
        self._reminders = reminders
        self._stop_motion = stop_motion_fn
        self._pause_bg_timers = pause_bg_timers_fn
        self._resume_bg_timers = resume_bg_timers_fn
        self._set_idle_interval = set_idle_interval_fn
        self._on_wake_reset = on_wake_reset_fn
        self._personality = personality
        self._mood = mood_engine
        self._energy = energy_manager
        self._dialogue = dialogue_manager

        self.is_sleeping = False
        self.is_sleepy = False
        self.max_idle_before_wake = 0.0

    def update_config(self, bcfg: BehaviorConfig) -> None:
        self._bcfg = bcfg

    def check_system_idle(self) -> None:
        idle_sec = self._idle_detector.get_idle_seconds()
        scale = self._personality.profile.sleepy_threshold_scale if self._personality else 1.0
        sleepy_thresh = float(self._config.get("idle", "sleepy_threshold_seconds", 120)) * scale
        sleep_thresh = float(self._config.get("idle", "sleep_threshold_seconds", 300)) * scale

        if self.is_sleeping:
            self.max_idle_before_wake = max(self.max_idle_before_wake, idle_sec)
            if self._energy is not None:
                self._energy.on_sleep_tick()
            if idle_sec < 2.0:
                self.wake_up()
            return

        if idle_sec >= sleep_thresh:
            self.enter_sleep(idle_sec)
        elif idle_sec >= sleepy_thresh:
            if self._energy is not None:
                self._energy.on_idle_tick()
            if not self.is_sleepy:
                self.is_sleepy = True
                if self._mood is not None:
                    self._mood.transition(Mood.SLEEPY, intensity=0.7)
                self._sm.request_state(CatState.SLEEPY, Priority.SLEEP, duration_ms=1500)
        else:
            self.is_sleepy = False
            if self._energy is not None and idle_sec < 10.0:
                self._energy.on_rest_tick()

    def trigger_tired_sleep(self) -> None:
        self._stop_motion()
        if self._mood is not None:
            self._mood.transition(Mood.SLEEPY, intensity=0.8, force=True)
        self._sm.request_state(CatState.YAWN, Priority.SLEEP, duration_ms=1000, force=True)
        QTimer.singleShot(1050, lambda: self.enter_sleep(idle_sec=0.0))

    def enter_sleep(self, idle_sec: float) -> None:
        if self.is_sleeping:
            return
        self._stop_motion()
        self._pause_bg_timers()
        self.is_sleeping = True
        self.is_sleepy = False
        self.max_idle_before_wake = idle_sec
        self._set_idle_interval(1200)
        self._sm.request_state(CatState.SLEEPING, Priority.SLEEP, force=True)
        self.sleep_state_changed.emit(True)
        logger.info("Entering sleep mode (idle=%.1fs).", idle_sec)

    def wake_up(self) -> None:
        if not self.is_sleeping:
            return
        slept_for = self.max_idle_before_wake
        self.is_sleeping = False
        self.is_sleepy = False
        self.max_idle_before_wake = 0.0
        self._on_wake_reset(self._bcfg.follow_wake_cooldown_s)
        self._set_idle_interval(2000)
        self._resume_bg_timers()
        self._sm.request_state(CatState.WAKING, Priority.WAKING, duration_ms=1300, force=True)
        self.sleep_state_changed.emit(False)
        logger.info("Waking up after %.1fs idle.", slept_for)

        if self._mood is not None:
            wake_mood = Mood.RELAXED if (self._personality and self._personality.current.value == "lazy") else Mood.EXCITED
            self._mood.transition(wake_mood, intensity=0.8, force=True)

        def _after_wake() -> None:
            min_idle = float(self._config.get("idle", "return_greeting_min_idle_seconds", 600))
            if self._dialogue is not None and slept_for >= min_idle:
                self._dialogue.trigger_interactive("idle_return", min_cooldown_s=10.0)
            else:
                self._reminders.notify_idle_return(slept_for, time.monotonic())

        QTimer.singleShot(1450, _after_wake)
