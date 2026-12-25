"""Coordinates 60 FPS agile movement, caret tracking, cursor follow/tiredness, and event reactions."""

from __future__ import annotations

import logging
import math
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, QRect, QSize, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from core.adaptive_preferences import AdaptivePreferences
from core.behaviour_scheduler import AutonomousBehaviour, BehaviourScheduler, SchedulerContext
from core.caret_tracker import CaretTracker
from core.dialogue_manager import DialogueManager
from core.energy_manager import EnergyManager
from core.environment_monitor import EnvironmentMonitor
from core.event_bus import CatEvent, EventBus, EventPriority
from core.idle_detector import IdleDetector
from core.keyboard_monitor import KeyboardMonitor
from core.mood_engine import Mood, MoodEngine
from core.mouse_monitor import MouseMonitor
from core.movement_physics import MovementPhysics
from core.personality_manager import PersonalityManager
from core.reminder_manager import ReminderManager
from core.spatial_memory import SpatialMemory
from core.state_machine import CatState, CatStateMachine, Priority
from core.ui_inspector import UIClickInspector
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


def physical_to_logical(px: int, py: int) -> QPoint:
    """Convert physical OS pointer coordinates (pynput) into Qt logical DIP coordinates."""
    screens = QGuiApplication.screens()
    if not screens:
        return QPoint(px, py)
    for scr in screens:
        g = scr.geometry()
        dpr = max(1.0, float(scr.devicePixelRatio()))
        phys_w = int(round(g.width() * dpr))
        phys_h = int(round(g.height() * dpr))
        if g.left() <= px < g.left() + phys_w and g.top() <= py < g.top() + phys_h:
            lx = g.left() + int(round((px - g.left()) / dpr))
            ly = g.top() + int(round((py - g.top()) / dpr))
            return QPoint(lx, ly)
    prim = QGuiApplication.primaryScreen()
    dpr = max(1.0, float(prim.devicePixelRatio())) if prim else 1.0
    return QPoint(int(round(px / dpr)), int(round(py / dpr)))


class ActivityMonitor(QObject):
    """Central coordinator driving 60 FPS physics, event reactions, typing, follow/tiredness, and sleep."""

    eye_target_changed = Signal(int, int)      # (dx, dy) in {-1, 0, 1}
    facing_changed = Signal(bool)              # True = facing left
    running_changed = Signal(bool)             # True = fast run / sprint
    move_requested = Signal(int, int)          # (dx, dy) pixels
    move_to_requested = Signal(int, int)       # (x, y) target top-left
    physics_updated = Signal(float, float, float, float, float)  # (speed_norm, squash_y, skid, jump_y, ear_flop)
    reclamp_requested = Signal()               # Screen config changed -> ensure valid screen
    debug_updated = Signal(dict)               # Live telemetry for DebugOverlay
    event_feedback = Signal(str, str, bool)    # (badge_text, effect_hint, cat_reacted)
    event_message_requested = Signal(str, str, str, int)  # (event_kind, text, effect_hint, duration_ms)
    typing_feedback = Signal(str, str)         # (key_label, speed_tier)
    typing_ended = Signal()
    speech_requested = Signal(str, int)        # (text, duration_ms)
    sleep_state_changed = Signal(bool)         # True when sleeping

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
        self._physics = movement_physics or MovementPhysics(self._bcfg)
        self._spatial = spatial_memory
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
            parent=self,
        )

        # Runtime flags & timers
        self._is_sleeping = False
        self._is_sleepy = False
        self._is_focusing = False
        self._max_idle_before_wake = 0.0
        self._last_eye_dir: tuple[int, int] = (0, 0)
        self._last_cursor_pos: Optional[QPoint] = None
        self._last_cursor_ts: float = 0.0
        self._last_idle_behavior: Optional[str] = None
        self._last_fg_title: str = ""

        # Agile 60 FPS motion state
        self._motion_mode: str = "none"  # none | roam | sprint | pounce | follow | caret | alert | anticipation | overshoot
        self._target_point: Optional[QPoint] = None
        self._vel_x: float = 0.0
        self._vel_y: float = 0.0
        self._pos_fx: Optional[float] = None
        self._pos_fy: Optional[float] = None
        self._motion_end_ts: float = 0.0
        self._anticipation_until: float = 0.0
        self._pending_sprint_target: Optional[QPoint] = None
        self._skid_until: float = 0.0

        # Cursor follow tiredness & wake cooldown
        self._follow_started_ts: float = 0.0
        self._follow_tired_limit_s: float = 30.0
        self._follow_cooldown_until: float = 0.0

        # Important alert pestering
        self._active_alert_ids: set[str] = set()
        self._alert_dir: int = 1

        # Timers
        self._idle_timer = QTimer(self)
        self._idle_timer.setInterval(2000)
        self._idle_timer.timeout.connect(self._check_system_idle)

        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._on_blink_tick)

        self._wander_timer = QTimer(self)
        self._wander_timer.timeout.connect(self._on_wander_tick)

        self._physics_timer = QTimer(self)
        self._physics_timer.setInterval(max(15, self._bcfg.physics_fps_ms))
        self._physics_timer.timeout.connect(self._on_physics_tick)

        self._caret_timer = QTimer(self)
        self._caret_timer.setInterval(max(120, self._bcfg.caret_poll_ms))
        self._caret_timer.timeout.connect(self._on_caret_poll)

        self._event_timer = QTimer(self)
        self._event_timer.setInterval(180)
        self._event_timer.timeout.connect(self._process_event_queue)

        self._connect_signals()

    def _connect_signals(self) -> None:
        self._keyboard.key_activity.connect(self._on_key_activity)
        self._keyboard.shortcut_detected.connect(self._on_shortcut_detected)
        self._keyboard.typing_stopped.connect(self._on_typing_stopped)
        self._mouse.cursor_moved.connect(self._on_cursor_moved)
        self._mouse.mouse_clicked.connect(self._on_mouse_clicked)
        self._reminders.message_ready.connect(self._on_reminder_message)
        self._bus.subscribe("*", self._handle_bus_event)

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
        self._stop_motion()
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
        self._physics.update_config(self._bcfg)
        self._physics_timer.setInterval(max(15, self._bcfg.physics_fps_ms))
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

    # ------------------------------------------------------------------
    # Weighted Idle Behavior Picker (never idle, never repeats twice)
    # ------------------------------------------------------------------
    def _pick_weighted_idle_behavior(self) -> str:
        candidates = {k: v for k, v in IDLE_BEHAVIOR_WEIGHTS.items() if k != self._last_idle_behavior}
        keys = list(candidates.keys())
        weights = list(candidates.values())
        chosen = random.choices(keys, weights=weights, k=1)[0]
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
        tgt = self._physics.target_point or self._target_point
        return {
            "mode": self._sm.mode.value,
            "state": self._sm.state.value,
            "priority": int(self._sm.priority),
            "mood": self._mood.mood.value if self._mood else "happy",
            "personality": self._personality.current.value if self._personality else "friendly",
            "behaviour": cur_b,
            "energy": round(self._energy.energy, 1) if self._energy else 80.0,
            "speed": self._physics.current_speed,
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
        self._execute_autonomous_behaviour(beh, dur)
        return True

    def _on_wander_tick(self) -> None:
        if self._sm.state == CatState.IDLE and not self._is_sleeping and not self._is_sleepy:
            if self._personality is not None and self._mood is not None:
                self._mood.recover_towards(self._personality.profile.baseline_mood)

            if self._scheduler is not None:
                ctx = self._build_scheduler_context()
                beh, dur = self._scheduler.select_next(ctx)
                self._execute_autonomous_behaviour(beh, dur)
            else:
                behavior = self._pick_weighted_idle_behavior()
                self._execute_idle_behavior(behavior)

            if not self._is_focusing and self._dialogue is not None:
                talk_chance = self._personality.profile.unsolicited_talk_chance if self._personality else 0.35
                if self._adaptive is not None:
                    talk_chance *= self._adaptive.dialogue_multiplier
                if random.random() < talk_chance:
                    self._dialogue.trigger_unsolicited("idle")

        self.debug_updated.emit(self.get_debug_snapshot())
        self._schedule_next_wander()

    def _execute_autonomous_behaviour(self, beh: AutonomousBehaviour, dur: int) -> None:
        self._bus.publish("AUTONOMOUS_BEHAVIOUR_STARTED", {"name": beh.name, "category": beh.category}, priority=EventPriority.LOW)
        name = beh.name
        if name in ("groom_paws", "wash_face", "clean_ears"):
            self._sm.request_state(CatState.GROOMING, Priority.ROAM, duration_ms=dur)
        elif name in ("play_tail", "play_pixel_spark"):
            self._sm.request_state(CatState.PLAYFUL, Priority.ROAM, duration_ms=dur)
        elif name in ("chase_insect", "short_sprint"):
            self._start_sprint_to(self._pick_roam_target(), speed=self._bcfg.pounce_speed_px)
        elif name == "playful_jump":
            self._start_sprint_to(self._pick_roam_target(), speed=self._bcfg.sprint_speed_px, with_jump=True, end_state=CatState.POUNCE)
        elif name == "roam_desktop":
            self._start_roam_to(self._pick_roam_target(), speed=self._bcfg.walk_speed_px)
        elif name == "visit_favourite":
            fav = None
            if self._spatial is not None:
                screens = [s.availableGeometry() for s in QGuiApplication.screens()]
                fav = self._spatial.pick_favourite_spot(screens, self._get_cat_rect().size())
            if fav is not None:
                self._bus.publish("FAVOURITE_LOCATION_SELECTED", {"x": fav.x(), "y": fav.y()}, priority=EventPriority.LOW)
                self._start_roam_to(fav, speed=self._bcfg.walk_speed_px)
            else:
                self._start_roam_to(self._pick_roam_target(), speed=self._bcfg.walk_speed_px)
        elif name in ("explore_edges", "peek_edge"):
            self._start_sprint_to(self._pick_edge_peek_target(), speed=self._bcfg.sprint_speed_px, end_state=CatState.PEEK)
        elif name == "sit_quietly":
            self._sm.request_state(CatState.RELAXED, Priority.ROAM, duration_ms=dur)
        elif name == "stretch":
            self._sm.request_state(CatState.STRETCH, Priority.ROAM, duration_ms=dur)
        elif name == "yawn":
            self._sm.request_state(CatState.YAWN, Priority.ROAM, duration_ms=dur)
        elif name == "curl_rest":
            self._sm.request_state(CatState.SLEEPY, Priority.ROAM, duration_ms=dur)
        elif name == "watch_cursor" and self._last_cursor_pos is not None:
            dx = self._last_cursor_pos.x() - self._get_cat_rect().center().x()
            self.facing_changed.emit(dx < 0)
            self._sm.request_state(CatState.CURIOUS, Priority.ROAM, duration_ms=dur)
        else:
            self.facing_changed.emit(random.random() < 0.5)
            self._sm.request_state(CatState.CURIOUS, Priority.ROAM, duration_ms=dur)
        self.debug_updated.emit(self.get_debug_snapshot())

    def _execute_idle_behavior(self, behavior: str) -> None:
        if behavior == "grooming":
            self._sm.request_state(CatState.GROOMING, Priority.ROAM, duration_ms=2200)
        elif behavior == "stretch":
            self._sm.request_state(CatState.STRETCH, Priority.ROAM, duration_ms=1500)
        elif behavior == "chase_bug":
            target = self._pick_roam_target()
            self._start_sprint_to(target, speed=self._bcfg.pounce_speed_px)
        elif behavior == "peek_edge":
            edge_pt = self._pick_edge_peek_target()
            self._start_sprint_to(edge_pt, speed=self._bcfg.sprint_speed_px, end_state=CatState.PEEK)
        elif behavior == "play_cursor" and self._last_cursor_pos is not None and self._config.get("features", "cursor_games", True):
            self._start_follow_cursor()
        else:
            # Look around + agile walk
            target = self._pick_roam_target()
            self._start_roam_to(target, speed=self._bcfg.walk_speed_px)

    # ------------------------------------------------------------------
    # Multi-monitor / Window-Top / Edge Coordinate Helpers
    # ------------------------------------------------------------------
    def _virtual_desktop_bounds(self) -> QRect:
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1280, 720)
        if not self._bcfg.roam_across_all_monitors:
            return QGuiApplication.primaryScreen().availableGeometry()
        union = screens[0].availableGeometry()
        for scr in screens[1:]:
            union = union.united(scr.availableGeometry())
        return union

    def _pick_screen_bounds(self) -> QRect:
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1280, 720)
        if not self._bcfg.roam_across_all_monitors:
            prim = QGuiApplication.primaryScreen()
            return prim.availableGeometry() if prim else screens[0].availableGeometry()
        return random.choice(screens).availableGeometry()

    def _pick_roam_target(self) -> QPoint:
        cat_rect = self._get_cat_rect()
        # Occasionally jump onto the top edge of the active window
        if self._bcfg.roam_window_tops and random.random() < 0.35:
            win_rect = self._caret.get_active_window_rect()
            if win_rect is not None and win_rect.width() > cat_rect.width() + 40:
                logical_tl = physical_to_logical(win_rect.left(), win_rect.top())
                logical_br = physical_to_logical(win_rect.right(), win_rect.bottom())
                w_left = logical_tl.x()
                w_right = logical_br.x()
                w_top = logical_tl.y()
                if w_right - w_left > cat_rect.width() + 40:
                    tx = random.randint(w_left + 20, w_right - cat_rect.width() - 20)
                    ty = max(0, w_top - cat_rect.height() + 14)
                    return QPoint(tx, ty)

        bounds = self._pick_screen_bounds()
        tx = random.randint(bounds.left(), max(bounds.left(), bounds.right() - cat_rect.width()))
        ty = random.randint(bounds.top(), max(bounds.top(), bounds.bottom() - cat_rect.height()))
        return QPoint(tx, ty)

    def _pick_edge_peek_target(self) -> QPoint:
        cat_rect = self._get_cat_rect()
        bounds = self._pick_screen_bounds()
        left_side = random.random() < 0.5
        tx = bounds.left() + self._bcfg.edge_peek_margin_px if left_side else bounds.right() - cat_rect.width() - self._bcfg.edge_peek_margin_px
        ty = random.randint(bounds.top() + 40, max(bounds.top() + 50, bounds.bottom() - cat_rect.height() - 20))
        return QPoint(tx, ty)

    # ------------------------------------------------------------------
    # Agile 60 FPS Movement & Physics Loop
    # ------------------------------------------------------------------
    def _start_roam_to(self, target: QPoint, speed: float) -> None:
        self._motion_mode = "roam"
        self._target_point = target
        self._end_state_after_move: Optional[CatState] = None
        self._init_float_pos()
        self._physics.start_move(self._get_cat_rect().topLeft(), target, max_speed=speed, with_anticipation=False)
        self.running_changed.emit(speed >= self._bcfg.sprint_speed_px * 0.8)
        if self._sm.request_state(CatState.WALKING, Priority.ROAM, duration_ms=4200):
            self._physics_timer.start()

    def _start_sprint_to(
        self,
        target: QPoint,
        speed: float,
        end_state: Optional[CatState] = None,
        with_jump: bool = False,
    ) -> None:
        """Play brief anticipation wiggle before launching into a fast sprint/jump."""
        self._motion_mode = "sprint"
        self._target_point = target
        self._end_state_after_move = end_state
        self._init_float_pos()
        self._physics.start_move(
            self._get_cat_rect().topLeft(),
            target,
            max_speed=speed,
            with_anticipation=True,
            with_jump=with_jump,
        )
        dx = target.x() - self._get_cat_rect().x()
        if abs(dx) > 4:
            self.facing_changed.emit(dx < 0)
        self.running_changed.emit(True)
        if self._sm.request_state(CatState.WALKING, Priority.ROAM, duration_ms=4200):
            self._physics_timer.start()

    def _start_follow_cursor(self) -> None:
        now = time.monotonic()
        if now < self._follow_cooldown_until or self._last_cursor_pos is None:
            return
        if self._sm.state in (CatState.ALERT, CatState.TYPING, CatState.DRAGGING, CatState.SLEEPING):
            return
        self._motion_mode = "follow"
        self._follow_started_ts = now
        self._follow_tired_limit_s = random.uniform(self._bcfg.follow_tired_min_s, self._bcfg.follow_tired_max_s)
        self._init_float_pos()
        self.running_changed.emit(True)
        if self._sm.request_state(CatState.WALKING, Priority.FOLLOW):
            self._physics_timer.start()

    def _init_float_pos(self) -> None:
        r = self._get_cat_rect()
        self._pos_fx = float(r.x())
        self._pos_fy = float(r.y())

    def _stop_motion(self) -> None:
        was_follow = self._motion_mode == "follow"
        self._physics.stop()
        self._physics_timer.stop()
        self._motion_mode = "none"
        self._target_point = None
        self._pending_sprint_target = None
        self._vel_x = 0.0
        self._vel_y = 0.0
        if was_follow:
            self._follow_cooldown_until = time.monotonic() + self._bcfg.follow_cooldown_s
        self.running_changed.emit(False)
        self.physics_updated.emit(0.0, 0.0, 0.0, 0.0, 0.0)
        self._sm.end_state(CatState.WALKING)

    def _on_physics_tick(self) -> None:
        now = time.monotonic()
        if self._sm.state in (CatState.DRAGGING, CatState.SLEEPING, CatState.WAKING):
            self._stop_motion()
            return

        if self._pos_fx is None or self._pos_fy is None:
            self._init_float_pos()
        assert self._pos_fx is not None and self._pos_fy is not None

        # Anticipation wiggle before sprint
        if self._motion_mode == "anticipation":
            self.physics_updated.emit(0.1, -0.14, 0.0)  # squash down before launch
            if now >= self._anticipation_until:
                self._motion_mode = "sprint"
                self._target_point = self._pending_sprint_target
                self._motion_end_ts = now + 2.8
            return

        # Important alert pestering: dart left-right & bounce
        if self._motion_mode == "alert":
            if not self._active_alert_ids or self._sm.state != CatState.ALERT:
                self._stop_motion()
                return
            bounds = self._virtual_desktop_bounds()
            cat_w = self._get_cat_rect().width()
            step_x = self._bcfg.alert_pester_speed_px * self._alert_dir
            nx = self._pos_fx + step_x
            if nx <= bounds.left() + 20 or nx >= bounds.right() - cat_w - 20:
                self._alert_dir *= -1
                self._skid_until = now + 0.16
            self._pos_fx = max(float(bounds.left()), min(nx, float(bounds.right() - cat_w)))
            self.facing_changed.emit(self._alert_dir < 0)
            bounce = abs(math.sin(now * 14.0)) * 0.18
            self.physics_updated.emit(1.0, bounce, 1.0 if now < self._skid_until else 0.0)
            self.move_to_requested.emit(int(round(self._pos_fx)), int(round(self._pos_fy)))
            return

        # Cursor following with easing + tiredness -> yawn -> sleep
        if self._motion_mode == "follow":
            if self._last_cursor_pos is None or self._sm.state != CatState.WALKING:
                self._stop_motion()
                return
            elapsed_follow = now - self._follow_started_ts
            if elapsed_follow >= self._follow_tired_limit_s:
                self._trigger_tired_sleep()
                return

            # Slow down smoothly in the final 25% of follow stamina
            fatigue = max(0.35, 1.0 - max(0.0, (elapsed_follow / self._follow_tired_limit_s) - 0.65) * 1.6)
            cat_rect = self._get_cat_rect()
            center = cat_rect.center()
            dx = float(self._last_cursor_pos.x() - center.x())
            dy = float(self._last_cursor_pos.y() - center.y())
            dist = math.hypot(dx, dy)
            if dist <= self._bcfg.follow_stop_distance_px:
                self.physics_updated.emit(0.0, 0.0, 0.0)
                return

            # Detect sharp turn -> skid!
            old_vx = self._vel_x
            ease = self._bcfg.follow_easing * fatigue
            target_vx = (dx / dist) * min(dist * ease, self._bcfg.sprint_speed_px * fatigue)
            target_vy = (dy / dist) * min(dist * ease, self._bcfg.sprint_speed_px * fatigue)
            if old_vx * target_vx < -4.0:
                self._skid_until = now + 0.16
            self._vel_x = target_vx
            self._vel_y = target_vy
            self._pos_fx += self._vel_x
            self._pos_fy += self._vel_y
            if abs(self._vel_x) > 0.4:
                self.facing_changed.emit(self._vel_x < 0)
            speed_norm = min(1.0, math.hypot(self._vel_x, self._vel_y) / self._bcfg.sprint_speed_px)
            squash = math.sin(now * 16.0) * self._bcfg.stretch_max * speed_norm
            self.physics_updated.emit(speed_norm, squash, 1.0 if now < self._skid_until else 0.0)
            self.move_to_requested.emit(int(round(self._pos_fx)), int(round(self._pos_fy)))
            return

        # Roam / Sprint / Caret delegated to MovementPhysics
        if self._motion_mode in ("roam", "sprint", "caret") and self._physics.is_active:
            out = self._physics.step(now)
            if out.facing_left is not None:
                self.facing_changed.emit(out.facing_left)
            if out.slipped:
                self._sm.request_state(CatState.SKID, Priority.ROAM, duration_ms=450)
            self.physics_updated.emit(
                out.speed_norm,
                out.squash_y,
                out.skid_factor,
                out.jump_offset_y,
                out.ear_flop_px,
            )
            if out.moved:
                self.move_to_requested.emit(out.x, out.y + int(round(out.jump_offset_y)))

            if out.finished:
                mode_done = self._motion_mode
                end_state = getattr(self, "_end_state_after_move", None)
                self._physics_timer.stop()
                self._motion_mode = "none"
                self._target_point = None
                self.running_changed.emit(False)
                if self._spatial is not None and mode_done in ("roam", "sprint"):
                    self._spatial.record_visit(QPoint(out.x, out.y), kind="sit" if end_state == CatState.PEEK else "explore")
                if self._scheduler is not None:
                    self._scheduler.complete_current()
                    self._bus.publish("AUTONOMOUS_BEHAVIOUR_COMPLETED", {"mode": mode_done}, priority=EventPriority.LOW)
                if mode_done == "caret":
                    return
                self._sm.end_state(CatState.WALKING)
                if end_state is not None:
                    self._sm.request_state(end_state, Priority.ROAM, duration_ms=1600)
                self.debug_updated.emit(self.get_debug_snapshot())

    def _trigger_tired_sleep(self) -> None:
        self._stop_motion()
        if self._mood is not None:
            self._mood.transition(Mood.SLEEPY, intensity=0.8, force=True)
        self._sm.request_state(CatState.YAWN, Priority.SLEEP, duration_ms=1000, force=True)
        QTimer.singleShot(1050, lambda: self._enter_sleep(idle_sec=0.0))

    # ------------------------------------------------------------------
    # Typing & Caret Tracking
    # ------------------------------------------------------------------
    def _on_key_activity(self, key_label: str, speed_tier: str) -> None:
        if self._is_sleeping:
            self._wake_up()
        if not self._config.get("features", "typing_reactions", True):
            return

        if self._sm.state == CatState.WALKING:
            self._stop_motion()

        was_typing = self._sm.state == CatState.TYPING
        self._sm.request_state(CatState.TYPING, Priority.TYPING)
        self.typing_feedback.emit(key_label, speed_tier)

        # Match mood to typing pace
        if self._mood is not None:
            if speed_tier in ("fast", "very_fast"):
                self._mood.transition(Mood.EXCITED, intensity=0.8)
            elif speed_tier in ("very_slow", "slow"):
                self._mood.transition(Mood.RELAXED, intensity=0.6)
            else:
                self._mood.transition(Mood.FOCUSED, intensity=0.7)

        if not was_typing:
            self._move_near_caret(sprint=True)
            self._caret_timer.start()

    def _on_typing_stopped(self) -> None:
        self._caret_timer.stop()
        if self._motion_mode == "caret":
            self._stop_motion()
        self._sm.end_state(CatState.TYPING)
        self.typing_ended.emit()
        if self._mood is not None:
            self._mood.transition(Mood.RELAXED, intensity=0.55)

    def _compute_caret_cat_target(self) -> Optional[QPoint]:
        caret_rect = self._caret.get_caret_rect()
        cat_r = self._get_cat_rect()
        bounds = self._pick_screen_bounds()

        if caret_rect is None:
            win_rect = self._caret.get_active_window_rect()
            if win_rect is None:
                return None
            br = physical_to_logical(win_rect.right(), win_rect.bottom())
            return QPoint(
                max(bounds.left(), min(br.x() - cat_r.width() - 16, bounds.right() - cat_r.width())),
                max(bounds.top(), min(br.y() - cat_r.height() - 24, bounds.bottom() - cat_r.height())),
            )

        # If GetGUIThreadInfo returned a large focus control (e.g. Electron/browser), anchor near cursor/bottom-right
        if caret_rect.width() > 80 and caret_rect.height() > 80:
            if self._last_cursor_pos is not None:
                tx = self._last_cursor_pos.x() + self._bcfg.caret_offset_x_px
                ty = self._last_cursor_pos.y() - self._bcfg.caret_offset_y_px
            else:
                br = physical_to_logical(caret_rect.right(), caret_rect.bottom())
                tx = br.x() - cat_r.width() - 20
                ty = br.y() - cat_r.height() - 24
        else:
            tl = physical_to_logical(caret_rect.left(), caret_rect.top())
            br = physical_to_logical(caret_rect.right(), caret_rect.bottom())
            tx = br.x() + self._bcfg.caret_offset_x_px
            if tx + cat_r.width() > bounds.right():
                tx = tl.x() - cat_r.width() - self._bcfg.caret_offset_x_px
            ty = tl.y() - self._bcfg.caret_offset_y_px

        tx = max(bounds.left(), min(tx, bounds.right() - cat_r.width()))
        ty = max(bounds.top(), min(ty, bounds.bottom() - cat_r.height()))
        return QPoint(tx, ty)

    def _move_near_caret(self, sprint: bool = False) -> None:
        target = self._compute_caret_cat_target()
        if target is None:
            return
        cur = self._get_cat_rect().topLeft()
        if (target - cur).manhattanLength() < self._bcfg.caret_reposition_threshold_px:
            return
        self._motion_mode = "caret"
        self._target_point = target
        self._end_state_after_move = None
        self._init_float_pos()
        self._physics.start_move(
            cur,
            target,
            max_speed=self._bcfg.sprint_speed_px if sprint else self._bcfg.walk_speed_px,
            with_anticipation=False,
        )
        self.running_changed.emit(sprint)
        self._physics_timer.start()

    def _on_caret_poll(self) -> None:
        if self._sm.state != CatState.TYPING:
            self._caret_timer.stop()
            return
        self._move_near_caret(sprint=False)

    # ------------------------------------------------------------------
    # Shortcuts & EventBus Handling
    # ------------------------------------------------------------------
    @staticmethod
    def _detect_clipboard_mime_kind() -> str:
        """Inspect only clipboard MIME type (image/files/text) without reading text contents."""
        try:
            cb = QApplication.clipboard()
            if cb is None:
                return "text"
            mime = cb.mimeData()
            if mime is None:
                return "text"
            if mime.hasImage():
                return "image"
            if mime.hasUrls():
                return "files"
        except Exception:
            pass
        return "text"

    def _on_shortcut_detected(self, action: str) -> None:
        if self._is_sleeping:
            self._wake_up()
        if action in ("copy", "cut", "paste"):
            item_kind = self._detect_clipboard_mime_kind()
            self._bus.publish(
                "clipboard_action",
                {"action": action, "item_kind": item_kind},
                priority=EventPriority.NORMAL,
                cooldown_s=self._bcfg.event_clipboard_cooldown_s,
            )
        elif action in ("tab_closed", "tab_opened", "window_opened", "window_closed"):
            cooldown = (
                self._bcfg.event_tab_closed_cooldown_s
                if action.startswith("tab_")
                else self._bcfg.event_window_cooldown_s
            )
            self._bus.publish(
                action,
                {"source": "shortcut"},
                priority=EventPriority.NORMAL,
                cooldown_s=cooldown,
            )

    def _process_event_queue(self) -> None:
        title = self._caret.get_foreground_title()
        if self._last_fg_title and title and title != self._last_fg_title:
            if "notification" in title.lower():
                self._bus.publish(
                    "notification",
                    {},
                    priority=EventPriority.NORMAL,
                    cooldown_s=self._bcfg.event_notification_cooldown_s,
                )
        self._last_fg_title = title

        self._bus.pop_next()

    def _handle_bus_event(self, ev: CatEvent) -> None:
        if ev.kind == "WORKSTATION_LOCKED":
            self._enter_sleep(idle_sec=0.0)
            self.debug_updated.emit(self.get_debug_snapshot())
            return
        if ev.kind == "WORKSTATION_UNLOCKED":
            self._wake_up()
            self.debug_updated.emit(self.get_debug_snapshot())
            return
        if ev.kind == "MONITOR_CONFIGURATION_CHANGED":
            self.reclamp_requested.emit()
            self.debug_updated.emit(self.get_debug_snapshot())
            return
        if ev.kind in (
            "FULLSCREEN_ENTERED",
            "FULLSCREEN_EXITED",
            "USER_AWAY",
            "USER_RETURNED",
            "ENERGY_LEVEL_CHANGED",
            "AUTONOMOUS_BEHAVIOUR_STARTED",
            "AUTONOMOUS_BEHAVIOUR_COMPLETED",
            "FAVOURITE_LOCATION_SELECTED",
        ):
            if ev.kind == "USER_RETURNED" and self._is_sleeping:
                self._wake_up()
            self.debug_updated.emit(self.get_debug_snapshot())
            return

        # Determine reaction target, short context message, and visible fallback badge
        badge_text = ""
        event_msg = ""
        effect_hint = "spark"
        target_state: Optional[CatState] = None
        dur_ms = 1200

        if ev.kind == "notification":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "exclamation", "Notif!", 1600
            event_msg = "Hey, a new notification popped up!"
        elif ev.kind == "button_clicked":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Button!", 1100
            event_msg = random.choice((
                "Clicked a button! What happens next?",
                "Boop! Button pressed.",
                "Ooh, pressing buttons!",
            ))
        elif ev.kind == "link_clicked":
            target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "Link!", 1200
            event_msg = random.choice((
                "Ooh, following a link!",
                "Off to check out that link~",
            ))
        elif ev.kind == "tab_clicked":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Tab!", 1000
            event_msg = random.choice((
                "Switching tabs!",
                "Checking another tab~",
            ))
        elif ev.kind == "tab_opened":
            target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "New Tab", 1300
            event_msg = random.choice((
                "New tab opened! What are we exploring?",
                "Fresh tab! Ready when you are.",
            ))
        elif ev.kind == "tab_closed":
            target_state = random.choice((CatState.SURPRISED, CatState.GREETING))
            effect_hint, badge_text, dur_ms = "spark", "Tab closed", 1300
            event_msg = random.choice((
                "Tab closed! Bye-bye tab~",
                "Keeping things tidy! Tab closed.",
            ))
        elif ev.kind == "window_opened":
            target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "New Window", 1300
            event_msg = random.choice((
                "Ooh, opened a new window!",
                "New app/window opened! Let's check it out.",
            ))
        elif ev.kind == "window_closed":
            target_state, effect_hint, badge_text, dur_ms = CatState.GREETING, "spark", "Win Closed", 1300
            event_msg = random.choice((
                "Window closed! Bye-bye~",
                "Closed that window! One step cleaner.",
            ))
        elif ev.kind == "window_minimized":
            target_state, effect_hint, badge_text, dur_ms = CatState.SLEEPY, "spark", "Minimized", 1200
            event_msg = random.choice((
                "Minimized! Tucked that window away.",
                "Shrunk it down to rest!",
            ))
        elif ev.kind == "window_maximized":
            target_state, effect_hint, badge_text, dur_ms = CatState.HAPPY, "star", "Maximized", 1300
            event_msg = random.choice((
                "Maximized! Full screen focus!",
                "Whoa, big screen mode!",
            ))
        elif ev.kind == "window_restored":
            target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Restored", 1000
            event_msg = "Window restored back to size!"
        elif ev.kind == "clipboard_action":
            act = ev.payload.get("action", "copy")
            item_kind = ev.payload.get("item_kind", "text")
            if act == "cut":
                target_state, effect_hint, badge_text, dur_ms = CatState.SNIP, "spark", f"Cut ({item_kind})", 1100
                event_msg = f"Snipped {item_kind} cleanly!"
            elif act == "paste":
                target_state, effect_hint, badge_text, dur_ms = CatState.DROP, "spark", f"Paste ({item_kind})", 1100
                event_msg = f"Dropped {item_kind} from clipboard!"
            elif item_kind == "image":
                target_state, effect_hint, badge_text, dur_ms = CatState.EXCITED, "star", "Copy img!", 1200
                event_msg = "Copied an image! Ooh~"
            elif item_kind == "files":
                target_state, effect_hint, badge_text, dur_ms = CatState.PLAYFUL, "star", "Copy file", 1100
                event_msg = "Copied file(s)!"
            else:
                target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "question", "Copied", 1100
                event_msg = "Copied to clipboard!"
        elif ev.kind == "cat_clipboard":
            act = ev.payload.get("action", "copy")
            if act == "cut":
                target_state, effect_hint, badge_text, dur_ms = CatState.SURPRISED, "exclamation", "Cut me?!", 1400
                event_msg = "Hey! Don't cut me!"
            elif act == "paste":
                target_state, effect_hint, badge_text, dur_ms = CatState.PLAYFUL, "star", "Pasted!", 1400
                event_msg = "Hehe, pasted right back!"
            else:
                target_state, effect_hint, badge_text, dur_ms = CatState.DIZZY, "question", "Cloned!", 1400
                event_msg = "Cloned a Pixel Cat?!"
        elif ev.kind == "click":
            if ev.payload.get("source") == "debug":
                if (
                    self._sm.state not in (CatState.ALERT, CatState.TYPING, CatState.DRAGGING, CatState.SLEEPING)
                    and not self._is_focusing
                ):
                    pt = ev.payload.get("pos")
                    if isinstance(pt, QPoint) and random.random() < self._bcfg.event_pounce_probability:
                        self._start_sprint_to(pt, speed=self._bcfg.pounce_speed_px, end_state=CatState.POUNCE)
                        self.event_feedback.emit("Pounce!", "star", True)
                        self.event_message_requested.emit("click", "Pounced on that button!", "star", 3000)
                        return
                target_state, effect_hint, badge_text, dur_ms = CatState.CURIOUS, "spark", "Button!", 900
                event_msg = "Clicked a button! (Test trigger)"
            else:
                return
        else:
            return

        # Attempt state transition; never silently drop feedback if blocked by higher-priority state
        can_react = (
            self._sm.state not in (CatState.ALERT, CatState.TYPING, CatState.DRAGGING, CatState.WAKING)
            and self._sm.request_state(target_state, Priority.EVENT_REACTION, duration_ms=dur_ms)
        )
        logger.debug("Event %s -> state=%s reacted=%s badge=%s", ev.kind, target_state.value, can_react, badge_text)
        self.event_feedback.emit(badge_text, effect_hint, can_react)
        if event_msg:
            self.event_message_requested.emit(ev.kind, event_msg, effect_hint, 3200)
        self.debug_updated.emit(self.get_debug_snapshot())

    # ------------------------------------------------------------------
    # Alert Pestering (Important Notifications)
    # ------------------------------------------------------------------
    def start_alert_pester(self, alert_id: str) -> None:
        self._active_alert_ids.add(alert_id)
        if self._is_sleeping:
            self._wake_up()
        self._init_float_pos()
        self._motion_mode = "alert"
        self.running_changed.emit(True)
        self._sm.request_state(CatState.ALERT, Priority.ALERT, force=True)
        self._physics_timer.start()

    def stop_alert_pester(self, alert_id: str) -> None:
        self._active_alert_ids.discard(alert_id)
        if not self._active_alert_ids:
            if self._motion_mode == "alert":
                self._stop_motion()
            self._sm.end_state(CatState.ALERT)

    # ------------------------------------------------------------------
    # Mouse Cursor & Click Handling
    # ------------------------------------------------------------------
    def _on_cursor_moved(self, x: int, y: int) -> None:
        pt = physical_to_logical(x, y)
        lx, ly = pt.x(), pt.y()
        now = time.monotonic()
        dt = max(0.01, now - self._last_cursor_ts) if self._last_cursor_ts > 0 else 0.1
        speed_px_s = 0.0
        if self._last_cursor_pos is not None:
            speed_px_s = math.hypot(lx - self._last_cursor_pos.x(), ly - self._last_cursor_pos.y()) / dt
        self._last_cursor_pos = pt
        self._last_cursor_ts = now

        if self._is_sleeping:
            # Wake on fast cursor approach near the sleeping cat
            dist = math.hypot(lx - self._get_cat_rect().center().x(), ly - self._get_cat_rect().center().y())
            if speed_px_s >= self._bcfg.wake_fast_cursor_speed_px_s and dist < 240:
                self._wake_up()
            return

        if not self._config.get("features", "cursor_reactions", True):
            return
        if self._sm.state in (CatState.TYPING, CatState.DRAGGING, CatState.WAKING, CatState.ALERT):
            return

        rect = self._get_cat_rect()
        center = rect.center()
        dx_px = lx - center.x()
        dy_px = ly - center.y()
        dist = math.hypot(dx_px, dy_px)

        ex = -1 if dx_px < -30 else (1 if dx_px > 30 else 0)
        ey = -1 if dy_px < -30 else (1 if dy_px > 30 else 0)
        if (ex, ey) != self._last_eye_dir:
            self._last_eye_dir = (ex, ey)
            self.eye_target_changed.emit(ex, ey)

        if self._sm.state == CatState.IDLE and abs(dx_px) > 45:
            self.facing_changed.emit(dx_px < 0)

        # Natural, non-needy cursor follow: only occasionally when cursor moves gently near cat
        cursor_games = bool(self._config.get("features", "cursor_games", True)) and not self._is_focusing
        if (
            cursor_games
            and self._motion_mode != "follow"
            and now >= self._follow_cooldown_until
            and speed_px_s <= self._bcfg.follow_max_approach_speed_px_s
            and self._bcfg.follow_stop_distance_px < dist <= self._bcfg.follow_trigger_radius_px
        ):
            # Set cooldown immediately so passing near the cat doesn't re-roll every 40ms
            self._follow_cooldown_until = now + self._bcfg.follow_cooldown_s
            pers_factor = self._personality.profile.cursor_follow_chance if self._personality else 0.4
            chance = min(0.55, self._bcfg.follow_approach_probability * (0.6 + pers_factor))
            if random.random() < chance:
                self._start_follow_cursor()

    def _on_mouse_clicked(self, x: int, y: int, button_name: str) -> None:
        if self._is_sleeping:
            self._wake_up()
            return
        if not self._config.get("features", "cursor_reactions", True):
            return

        pt = physical_to_logical(x, y)
        rect = self._get_cat_rect()
        if rect.contains(pt):
            return

        # Inspect only interactive UI control types (button/link/tab); random background clicks do NOTHING
        target_kind = self._inspect_click(x, y)
        if target_kind == "none":
            return

        if target_kind == "link":
            ev_kind = "link_clicked"
        elif target_kind == "tab":
            ev_kind = "tab_clicked"
        else:
            ev_kind = "button_clicked"

        self._bus.publish(
            ev_kind,
            {"pos": pt, "button": button_name},
            priority=EventPriority.NORMAL,
            cooldown_s=self._bcfg.event_click_cooldown_s,
        )

    def _on_reminder_message(self, text: str, suggested_state: str) -> None:
        state_map = {
            "greeting": CatState.GREETING,
            "concerned": CatState.CONCERNED,
            "happy": CatState.HAPPY,
        }
        target_state = state_map.get(suggested_state, CatState.HAPPY)
        if self._sm.request_state(target_state, Priority.REMINDER_GREETING, duration_ms=3200):
            self.speech_requested.emit(text, 5500)

    def _check_system_idle(self) -> None:
        idle_sec = self._idle_detector.get_idle_seconds()
        scale = self._personality.profile.sleepy_threshold_scale if self._personality else 1.0
        sleepy_thresh = float(self._config.get("idle", "sleepy_threshold_seconds", 120)) * scale
        sleep_thresh = float(self._config.get("idle", "sleep_threshold_seconds", 300)) * scale

        if self._is_sleeping:
            self._max_idle_before_wake = max(self._max_idle_before_wake, idle_sec)
            if self._energy is not None:
                self._energy.on_sleep_tick()
            if idle_sec < 2.0:
                self._wake_up()
            return

        if idle_sec >= sleep_thresh:
            self._enter_sleep(idle_sec)
        elif idle_sec >= sleepy_thresh:
            if self._energy is not None:
                self._energy.on_idle_tick()
            if not self._is_sleepy:
                self._is_sleepy = True
                if self._mood is not None:
                    self._mood.transition(Mood.SLEEPY, intensity=0.7)
                self._sm.request_state(CatState.SLEEPY, Priority.SLEEP, duration_ms=1500)
        else:
            self._is_sleepy = False
            if self._energy is not None and idle_sec < 10.0:
                self._energy.on_rest_tick()

    def _enter_sleep(self, idle_sec: float) -> None:
        if self._is_sleeping:
            return
        self._stop_motion()
        self._wander_timer.stop()
        self._blink_timer.stop()
        self._event_timer.stop()
        self._is_sleeping = True
        self._is_sleepy = False
        self._max_idle_before_wake = idle_sec
        self._idle_timer.setInterval(1200)
        self._sm.request_state(CatState.SLEEPING, Priority.SLEEP, force=True)
        self.sleep_state_changed.emit(True)
        logger.info("Entering sleep mode (idle=%.1fs).", idle_sec)

    def _wake_up(self) -> None:
        if not self._is_sleeping:
            return
        slept_for = self._max_idle_before_wake
        self._is_sleeping = False
        self._is_sleepy = False
        self._is_focusing = False
        self._max_idle_before_wake = 0.0
        self._follow_cooldown_until = time.monotonic() + self._bcfg.follow_wake_cooldown_s
        self._idle_timer.setInterval(2000)
        self._schedule_next_blink()
        self._schedule_next_wander()
        self._event_timer.start()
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
