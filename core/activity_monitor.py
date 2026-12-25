"""Coordinates mouse, keyboard, sleep, window events, and agile motion controllers."""

from __future__ import annotations

import logging
import math
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Signal

from core.adaptive_preferences import AdaptivePreferences
from core.behaviour_scheduler import AutonomousBehaviour, BehaviourScheduler, SchedulerContext
from core.caret_tracker import CaretTracker
from core.dialogue_manager import DialogueManager
from core.energy_manager import EnergyManager
from core.environment_monitor import EnvironmentMonitor
from core.event_bus import EventBus, EventPriority
from core.idle_detector import IdleDetector
from core.keyboard_monitor import KeyboardMonitor
from core.mood_engine import Mood, MoodEngine
from core.motion_controller import MotionController, physical_to_logical
from core.mouse_monitor import MouseMonitor
from core.movement_physics import MovementPhysics
from core.personality_manager import PersonalityManager
from core.reminder_manager import ReminderManager
from core.sleep_controller import SleepController
from core.spatial_memory import SpatialMemory
from core.state_machine import CatState, CatStateMachine, Priority
from core.ui_inspector import UIClickInspector
from core.window_event_handler import WindowEventHandler
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.activity_monitor")

IDLE_BEHAVIOR_WEIGHTS: dict[str, float] = {
    "grooming": 0.21,
    "chase_bug": 0.22,
    "stretch": 0.17,
    "peek_edge": 0.17,
    "play_cursor": 0.06,
    "look_around": 0.17,
}


class ActivityMonitor(QObject):
    """Central coordinator wiring sleep, window/clipboard events, input, and 60 FPS motion."""

    eye_target_changed = Signal(int, int)
    facing_changed = Signal(bool)
    running_changed = Signal(bool)
    move_requested = Signal(int, int)
    move_to_requested = Signal(int, int)
    physics_updated = Signal(float, float, float, float, float)
    reclamp_requested = Signal()
    debug_updated = Signal(dict)
    event_feedback = Signal(str, str, bool)
    event_message_requested = Signal(str, str, str, int)
    typing_feedback = Signal(str, str)
    typing_ended = Signal()
    speech_requested = Signal(str, int)
    sleep_state_changed = Signal(bool)
    clipboard_shortcut_seen = Signal(str)

    def __init__(
        self,
        config: ConfigManager,
        state_machine: CatStateMachine,
        cat_geometry_fn: Callable[[], QRect],
        personality: Optional[PersonalityManager] = None,
        mood_engine: Optional[MoodEngine] = None,
        energy_manager: Optional[EnergyManager] = None,
        dialogue_manager: Optional[DialogueManager] = None,
        behavior_config: Optional[BehaviorConfig] = None,
        event_bus: Optional[EventBus] = None,
        behaviour_scheduler: Optional[BehaviourScheduler] = None,
        movement_physics: Optional[MovementPhysics] = None,
        spatial_memory: Optional[SpatialMemory] = None,
        environment_monitor: Optional[EnvironmentMonitor] = None,
        adaptive_prefs: Optional[AdaptivePreferences] = None,
        click_inspector: Optional[Callable[[int, int], str]] = None,
        db=None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._sm = state_machine
        self._get_cat_rect = cat_geometry_fn
        self._personality = personality
        self._mood = mood_engine
        self._energy = energy_manager
        self._dialogue = dialogue_manager
        self._bcfg = behavior_config or BehaviorConfig.from_config_manager(config)
        self._bus = event_bus or EventBus(parent=self)
        self._scheduler = behaviour_scheduler
        self._env = environment_monitor
        self._adaptive = adaptive_prefs

        self._idle_detector = IdleDetector()
        self._caret = CaretTracker()
        self._ui_inspector = UIClickInspector()
        self._inspect_click = click_inspector or self._ui_inspector.inspect_point
        self._keyboard = KeyboardMonitor(
            rolling_window_seconds=float(config.get("typing", "rolling_window_seconds", 2.5)),
            inactivity_timeout_seconds=self._bcfg.typing_stop_timeout_s,
            parent=self,
        )
        self._mouse = MouseMonitor(move_throttle_ms=40, min_move_distance_px=8, parent=self)
        self._reminders = ReminderManager(
            config=config,
            can_interrupt_fn=self._can_show_reminder,
            db=db,
            parent=self,
        )

        # Runtime flags & timers
        self._is_focusing = False
        self._last_eye_dir: tuple[int, int] = (0, 0)
        self._last_cursor_ts: float = 0.0
        self._last_idle_behavior: Optional[str] = None

        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(2000)

        self._blink_timer = QTimer(self)
        self._wander_timer = QTimer(self)
        self._caret_timer = QTimer(self)
        self._caret_timer.setInterval(max(120, self._bcfg.caret_poll_ms))
        self._event_timer = QTimer(self)
        self._event_timer.setInterval(180)

        # Composed modular controllers
        self._motion = MotionController(
            config=config,
            behavior_config=self._bcfg,
            state_machine=state_machine,
            cat_geometry_fn=cat_geometry_fn,
            caret=self._caret,
            bus=self._bus,
            movement_physics=movement_physics,
            spatial_memory=spatial_memory,
            behaviour_scheduler=behaviour_scheduler,
            on_tired_sleep_fn=self._trigger_tired_sleep,
            on_debug_update_fn=self._emit_debug_snapshot,
            parent=self,
        )
        self._sleep = SleepController(
            config=config,
            behavior_config=self._bcfg,
            state_machine=state_machine,
            idle_detector=self._idle_detector,
            reminders=self._reminders,
            stop_motion_fn=self._motion.stop_motion,
            pause_bg_timers_fn=self._pause_bg_timers,
            resume_bg_timers_fn=self._resume_bg_timers,
            set_idle_interval_fn=self._idle_timer.setInterval,
            on_wake_reset_fn=self._on_wake_reset,
            personality=personality,
            mood_engine=mood_engine,
            energy_manager=energy_manager,
            dialogue_manager=dialogue_manager,
            parent=self,
        )
        self._events = WindowEventHandler(
            bus=self._bus,
            state_machine=state_machine,
            caret=self._caret,
            behavior_config=self._bcfg,
            wake_fn=self._sleep.wake_up,
            enter_sleep_fn=self._sleep.enter_sleep,
            is_sleeping_fn=lambda: self._sleep.is_sleeping,
            is_focusing_fn=lambda: self._is_focusing,
            start_sprint_fn=self._motion.start_sprint_to,
            reclamp_fn=self.reclamp_requested.emit,
            emit_debug_fn=self._emit_debug_snapshot,
            parent=self,
        )

        self._connect_signals()

    # Backwards-compatible state accessors preserved for tests/inspectors
    @property
    def _is_sleeping(self) -> bool:
        return self._sleep.is_sleeping

    @property
    def _motion_mode(self) -> str:
        return self._motion.motion_mode

    @_motion_mode.setter
    def _motion_mode(self, value: str) -> None:
        self._motion.motion_mode = value

    @property
    def _follow_cooldown_until(self) -> float:
        return self._motion.follow_cooldown_until

    @_follow_cooldown_until.setter
    def _follow_cooldown_until(self, value: float) -> None:
        self._motion.follow_cooldown_until = value

    @property
    def _last_cursor_pos(self) -> Optional[QPoint]:
        return self._motion.last_cursor_pos

    @_last_cursor_pos.setter
    def _last_cursor_pos(self, value: Optional[QPoint]) -> None:
        self._motion.last_cursor_pos = value

    def _connect_signals(self) -> None:
        self._idle_timer.timeout.connect(self._sleep.check_system_idle)
        self._blink_timer.timeout.connect(self._on_blink_tick)
        self._wander_timer.timeout.connect(self._on_wander_tick)
        self._caret_timer.timeout.connect(self._on_caret_poll)
        self._event_timer.timeout.connect(self._events.process_queue)

        self._keyboard.key_activity.connect(self._on_key_activity)
        self._keyboard.shortcut_detected.connect(self._events.on_shortcut_detected)
        self._keyboard.shortcut_detected.connect(self.clipboard_shortcut_seen)
        self._keyboard.typing_stopped.connect(self._on_typing_stopped)
        self._mouse.cursor_moved.connect(self._on_cursor_moved)
        self._mouse.mouse_clicked.connect(self._on_mouse_clicked)
        self._reminders.message_ready.connect(self._on_reminder_message)

        self._sleep.sleep_state_changed.connect(self.sleep_state_changed)
        self._motion.facing_changed.connect(self.facing_changed)
        self._motion.running_changed.connect(self.running_changed)
        self._motion.move_to_requested.connect(self.move_to_requested)
        self._motion.physics_updated.connect(self.physics_updated)
        self._events.event_feedback.connect(self.event_feedback)
        self._events.event_message_requested.connect(self.event_message_requested)
        self._bus.subscribe("*", self._events.handle_bus_event)

    def start(self) -> None:
        """Start all enabled monitors and timers."""
        self.apply_config()
        self._idle_timer.start()
        self._schedule_next_blink()
        self._schedule_next_wander()
        self._event_timer.start()
        self._reminders.start()

    def stop(self) -> None:
        """Stop all monitors and timers cleanly."""
        self._motion.stop_motion()
        self._idle_timer.stop()
        self._blink_timer.stop()
        self._wander_timer.stop()
        self._caret_timer.stop()
        self._event_timer.stop()
        self._reminders.stop()
        self._keyboard.stop()
        self._mouse.stop()
        self._ui_inspector.shutdown()

    def apply_config(self) -> None:
        """Apply current settings and BehaviorConfig overrides."""
        self._bcfg = BehaviorConfig.from_config_manager(self._config)
        self._motion.update_config(self._bcfg)
        self._sleep.update_config(self._bcfg)
        self._events.update_config(self._bcfg)
        self._caret_timer.setInterval(max(120, self._bcfg.caret_poll_ms))

        cursor_enabled = bool(self._config.get("features", "cursor_reactions", True))
        typing_enabled = bool(self._config.get("features", "typing_reactions", True))
        self._mouse.set_enabled(cursor_enabled)
        self._keyboard.set_enabled(typing_enabled)
        self._reminders.apply_config()

        if not typing_enabled and self._sm.state == CatState.TYPING:
            self._sm.end_state(CatState.TYPING)
            self._caret_timer.stop()
            self.typing_ended.emit()

    def set_focus_mode(self, focusing: bool) -> None:
        self._is_focusing = focusing

    def can_interrupt(self) -> bool:
        if self._is_focusing:
            return False
        return self._can_show_reminder()

    def _can_show_reminder(self) -> bool:
        if self._sm.state in (CatState.TYPING, CatState.DRAGGING, CatState.SLEEPING, CatState.WAKING, CatState.ALERT):
            return False
        if self._idle_detector.is_foreground_fullscreen():
            return False
        return True

    def _pause_bg_timers(self) -> None:
        self._wander_timer.stop()
        self._blink_timer.stop()
        self._event_timer.stop()

    def _resume_bg_timers(self) -> None:
        self._schedule_next_blink()
        self._schedule_next_wander()
        self._event_timer.start()

    def _on_wake_reset(self, cooldown_s: float) -> None:
        self._is_focusing = False
        self._motion.follow_cooldown_until = time.monotonic() + cooldown_s

    def _emit_debug_snapshot(self) -> None:
        self.debug_updated.emit(self.get_debug_snapshot())

    # ------------------------------------------------------------------
    # Idle / Blink / Wander Scheduling
    # ------------------------------------------------------------------
    def _pick_weighted_idle_behavior(self) -> str:
        candidates = {k: v for k, v in IDLE_BEHAVIOR_WEIGHTS.items() if k != self._last_idle_behavior}
        chosen = random.choices(list(candidates.keys()), weights=list(candidates.values()), k=1)[0]
        self._last_idle_behavior = chosen
        return chosen

    def _schedule_next_blink(self) -> None:
        self._blink_timer.start(random.randint(3500, 7000))

    def _on_blink_tick(self) -> None:
        if self._sm.state == CatState.IDLE:
            self._sm.request_state(CatState.BLINKING, Priority.BLINK, duration_ms=420)
        self._schedule_next_blink()

    def _schedule_next_wander(self) -> None:
        min_ms = self._bcfg.roam_interval_min_ms
        max_ms = self._bcfg.roam_interval_max_ms
        if self._personality is not None:
            prof = self._personality.profile
            min_ms = min(min_ms, prof.wander_min_ms)
            max_ms = min(max_ms, prof.wander_max_ms)
        if self._energy is not None:
            mult = 1.0 / max(0.5, self._energy.activity_multiplier)
            min_ms = int(min_ms * mult)
            max_ms = int(max_ms * mult)
        self._wander_timer.start(random.randint(min_ms, max(min_ms + 500, max_ms)))

    def _build_scheduler_context(self) -> SchedulerContext:
        return SchedulerContext(
            is_typing=(self._sm.state == CatState.TYPING),
            is_away=(self._env.is_away if self._env else False),
            is_focusing=self._is_focusing,
            is_fullscreen=(self._env.is_fullscreen if self._env else self._idle_detector.is_foreground_fullscreen()),
            cursor_games_enabled=bool(self._config.get("features", "cursor_games", True)),
            current_priority=int(self._sm.priority),
        )

    def get_debug_snapshot(self) -> dict:
        """Return diagnostic telemetry for DebugOverlay."""
        cur_b = self._scheduler.current_behaviour.name if (self._scheduler and self._scheduler.current_behaviour) else "none"
        cooldowns = self._scheduler.get_cooldowns() if self._scheduler else {}
        weights = self._scheduler.compute_weights(self._build_scheduler_context()) if self._scheduler else {}
        tgt = self._motion.physics_target
        return {
            "mode": self._sm.mode.value,
            "state": self._sm.state.value,
            "priority": int(self._sm.priority),
            "mood": self._mood.mood.value if self._mood else "happy",
            "personality": self._personality.current.value if self._personality else "friendly",
            "behaviour": cur_b,
            "energy": round(self._energy.energy, 1) if self._energy else 80.0,
            "speed": self._motion.current_speed,
            "target": f"({tgt.x()}, {tgt.y()})" if tgt else "none",
            "cooldowns": cooldowns,
            "env": self._env.status_summary() if self._env else "NORMAL",
            "weights": dict(sorted(weights.items(), key=lambda kv: -kv[1])[:5]),
        }

    def trigger_autonomous_behaviour(self, name: str) -> bool:
        """Manually trigger a named autonomous behaviour (used by DebugOverlay)."""
        if self._scheduler is None:
            return False
        res = self._scheduler.trigger_manual(name)
        if res is None:
            return False
        beh, dur = res
        self._motion.execute_autonomous_behaviour(beh, dur)
        return True

    def _on_wander_tick(self) -> None:
        if self._sm.state == CatState.IDLE and not self._sleep.is_sleeping and not self._sleep.is_sleepy:
            if self._personality is not None and self._mood is not None:
                self._mood.recover_towards(self._personality.profile.baseline_mood)

            if self._scheduler is not None:
                beh, dur = self._scheduler.select_next(self._build_scheduler_context())
                self._motion.execute_autonomous_behaviour(beh, dur)
            else:
                self._motion.execute_idle_behavior(self._pick_weighted_idle_behavior())

            if not self._is_focusing and self._dialogue is not None:
                talk_chance = self._personality.profile.unsolicited_talk_chance if self._personality else 0.35
                if self._adaptive is not None:
                    talk_chance *= self._adaptive.dialogue_multiplier
                if random.random() < talk_chance:
                    self._dialogue.trigger_unsolicited("idle")

        self._emit_debug_snapshot()
        self._schedule_next_wander()

    # ------------------------------------------------------------------
    # Typing & Caret
    # ------------------------------------------------------------------
    def _on_key_activity(self, key_label: str, speed_tier: str) -> None:
        if self._sleep.is_sleeping:
            self._sleep.wake_up()
        if not self._config.get("features", "typing_reactions", True):
            return
        if self._sm.state == CatState.WALKING:
            self._motion.stop_motion()

        was_typing = self._sm.state == CatState.TYPING
        self._sm.request_state(CatState.TYPING, Priority.TYPING)
        self.typing_feedback.emit(key_label, speed_tier)

        if self._mood is not None:
            if speed_tier in ("fast", "very_fast"):
                self._mood.transition(Mood.EXCITED, intensity=0.8)
            elif speed_tier in ("very_slow", "slow"):
                self._mood.transition(Mood.RELAXED, intensity=0.6)
            else:
                self._mood.transition(Mood.FOCUSED, intensity=0.7)

        if not was_typing:
            self._motion.move_near_caret(sprint=True)
            self._caret_timer.start()

    def _on_typing_stopped(self) -> None:
        self._caret_timer.stop()
        if self._motion.motion_mode == "caret":
            self._motion.stop_motion()
        self._sm.end_state(CatState.TYPING)
        self.typing_ended.emit()
        if self._mood is not None:
            self._mood.transition(Mood.RELAXED, intensity=0.55)

    def _on_caret_poll(self) -> None:
        if self._sm.state != CatState.TYPING:
            self._caret_timer.stop()
            return
        self._motion.move_near_caret(sprint=False)

    # ------------------------------------------------------------------
    # Mouse Cursor & Click Handling
    # ------------------------------------------------------------------
    def _on_cursor_moved(self, x: int, y: int) -> None:
        pt = physical_to_logical(x, y)
        lx, ly = pt.x(), pt.y()
        now = time.monotonic()
        dt = max(0.01, now - self._last_cursor_ts) if self._last_cursor_ts > 0 else 0.1
        speed_px_s = 0.0
        if self._motion.last_cursor_pos is not None:
            speed_px_s = math.hypot(lx - self._motion.last_cursor_pos.x(), ly - self._motion.last_cursor_pos.y()) / dt
        self._motion.last_cursor_pos = pt
        self._last_cursor_ts = now

        if self._sleep.is_sleeping:
            dist = math.hypot(lx - self._get_cat_rect().center().x(), ly - self._get_cat_rect().center().y())
            if speed_px_s >= self._bcfg.wake_fast_cursor_speed_px_s and dist < 240:
                self._sleep.wake_up()
            return

        if not self._config.get("features", "cursor_reactions", True):
            return
        if self._sm.state in (CatState.TYPING, CatState.DRAGGING, CatState.WAKING, CatState.ALERT):
            return

        center = self._get_cat_rect().center()
        dx_px, dy_px = lx - center.x(), ly - center.y()
        dist = math.hypot(dx_px, dy_px)

        ex = -1 if dx_px < -30 else (1 if dx_px > 30 else 0)
        ey = -1 if dy_px < -30 else (1 if dy_px > 30 else 0)
        if (ex, ey) != self._last_eye_dir:
            self._last_eye_dir = (ex, ey)
            self.eye_target_changed.emit(ex, ey)

        if self._sm.state == CatState.IDLE and abs(dx_px) > 45:
            self.facing_changed.emit(dx_px < 0)

        cursor_games = bool(self._config.get("features", "cursor_games", True)) and not self._is_focusing
        if (
            cursor_games
            and self._motion.motion_mode != "follow"
            and now >= self._motion.follow_cooldown_until
            and speed_px_s <= self._bcfg.follow_max_approach_speed_px_s
            and self._bcfg.follow_stop_distance_px < dist <= self._bcfg.follow_trigger_radius_px
        ):
            self._motion.follow_cooldown_until = now + self._bcfg.follow_cooldown_s
            pers_factor = self._personality.profile.cursor_follow_chance if self._personality else 0.4
            chance = min(0.55, self._bcfg.follow_approach_probability * (0.6 + pers_factor))
            if random.random() < chance:
                self._motion.start_follow_cursor()

    def _on_mouse_clicked(self, x: int, y: int, button_name: str) -> None:
        if self._sleep.is_sleeping:
            self._sleep.wake_up()
            return
        if not self._config.get("features", "cursor_reactions", True):
            return

        pt = physical_to_logical(x, y)
        if self._get_cat_rect().contains(pt):
            return

        target_kind = self._inspect_click(x, y)
        if target_kind == "none":
            return
        ev_kind = {"link": "link_clicked", "tab": "tab_clicked"}.get(target_kind, "button_clicked")
        self._bus.publish(
            ev_kind,
            {"pos": pt, "button": button_name},
            priority=EventPriority.NORMAL,
            cooldown_s=self._bcfg.event_click_cooldown_s,
        )

    def _on_reminder_message(self, text: str, suggested_state: str) -> None:
        state_map = {"greeting": CatState.GREETING, "concerned": CatState.CONCERNED, "happy": CatState.HAPPY}
        target_state = state_map.get(suggested_state, CatState.HAPPY)
        if self._sm.request_state(target_state, Priority.REMINDER_GREETING, duration_ms=3200):
            self.speech_requested.emit(text, 5500)

    # ------------------------------------------------------------------
    # Thin Delegation Hooks (preserved for existing callers & unit tests)
    # ------------------------------------------------------------------
    @property
    def reminders(self) -> ReminderManager:
        return self._reminders

    def set_alert_freeze_checker(self, fn: Optional[Callable[[], bool]]) -> None:
        self._motion.set_alert_freeze_checker(fn)

    def start_alert_pester(self, alert_id: str, priority_level: str = "high") -> None:
        self._motion.start_alert_pester(
            alert_id,
            self._sleep.is_sleeping,
            self._sleep.wake_up,
            priority_level=priority_level,
        )

    def stop_alert_pester(self, alert_id: str) -> None:
        self._motion.stop_alert_pester(alert_id)

    def _compute_caret_cat_target(self) -> Optional[QPoint]:
        return self._motion.compute_caret_cat_target()

    def _process_event_queue(self) -> None:
        self._events.process_queue()

    def _enter_sleep(self, idle_sec: float) -> None:
        self._sleep.enter_sleep(idle_sec)

    def _wake_up(self) -> None:
        self._sleep.wake_up()

    def _check_system_idle(self) -> None:
        self._sleep.check_system_idle()

    def _trigger_tired_sleep(self) -> None:
        self._sleep.trigger_tired_sleep()

    def trigger_kite_chase(self) -> None:
        """Playful kite-chasing sprint used on Uttarayan (Jan 14)."""
        if self._sleep.is_sleeping:
            return
        self._motion.start_sprint_to(
            self._motion.pick_roam_target(),
            speed=self._bcfg.sprint_speed_px,
            with_jump=True,
            end_state=CatState.PLAYFUL,
        )
