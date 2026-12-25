"""60 FPS agile movement, multi-monitor roaming, caret positioning, cursor follow, and pestering."""

from __future__ import annotations

import math
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from core.behaviour_scheduler import AutonomousBehaviour, BehaviourScheduler
from core.caret_tracker import CaretTracker
from core.event_bus import EventBus, EventPriority
from core.movement_physics import MovementPhysics
from core.spatial_memory import SpatialMemory
from core.state_machine import CatState, CatStateMachine, Priority
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager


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


class MotionController(QObject):
    """Drives roam, sprint, caret tracking, cursor following, and alert pester physics."""

    facing_changed = Signal(bool)
    running_changed = Signal(bool)
    move_to_requested = Signal(int, int)
    physics_updated = Signal(float, float, float, float, float)

    def __init__(
        self,
        config: ConfigManager,
        behavior_config: BehaviorConfig,
        state_machine: CatStateMachine,
        cat_geometry_fn: Callable[[], QRect],
        caret: CaretTracker,
        bus: EventBus,
        movement_physics: Optional[MovementPhysics] = None,
        spatial_memory: Optional[SpatialMemory] = None,
        behaviour_scheduler: Optional[BehaviourScheduler] = None,
        on_tired_sleep_fn: Optional[Callable[[], None]] = None,
        on_debug_update_fn: Optional[Callable[[], None]] = None,
        alert_freeze_fn: Optional[Callable[[], bool]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._bcfg = behavior_config
        self._sm = state_machine
        self._get_cat_rect = cat_geometry_fn
        self._caret = caret
        self._bus = bus
        self._physics = movement_physics or MovementPhysics(self._bcfg)
        self._spatial = spatial_memory
        self._scheduler = behaviour_scheduler
        self._on_tired_sleep = on_tired_sleep_fn
        self._emit_debug = on_debug_update_fn
        self._alert_freeze_fn = alert_freeze_fn

        self.motion_mode: str = "none"
        self.target_point: Optional[QPoint] = None
        self.follow_cooldown_until: float = 0.0
        self.last_cursor_pos: Optional[QPoint] = None

        self._vel_x: float = 0.0
        self._vel_y: float = 0.0
        self._pos_fx: Optional[float] = None
        self._pos_fy: Optional[float] = None
        self._motion_end_ts: float = 0.0
        self._anticipation_until: float = 0.0
        self._pending_sprint_target: Optional[QPoint] = None
        self._end_state_after_move: Optional[CatState] = None
        self._skid_until: float = 0.0

        self._follow_started_ts: float = 0.0
        self._follow_tired_limit_s: float = 30.0
        self._active_alert_ids: set[str] = set()
        self._alert_dir: int = 1
        self._alert_origin_x: float = 0.0
        self._alert_priority: str = "high"

        self.physics_timer = QTimer(self)
        self.physics_timer.setInterval(max(15, self._bcfg.physics_fps_ms))
        self.physics_timer.timeout.connect(self.on_physics_tick)

    @property
    def current_speed(self) -> float:
        return self._physics.current_speed

    @property
    def physics_target(self) -> Optional[QPoint]:
        return self._physics.target_point or self.target_point

    def update_config(self, bcfg: BehaviorConfig) -> None:
        self._bcfg = bcfg
        self._physics.update_config(bcfg)
        self.physics_timer.setInterval(max(15, bcfg.physics_fps_ms))

    def init_float_pos(self) -> None:
        r = self._get_cat_rect()
        self._pos_fx = float(r.x())
        self._pos_fy = float(r.y())

    # ------------------------------------------------------------------
    # Multi-monitor / Window-Top / Edge Coordinate Helpers
    # ------------------------------------------------------------------
    def virtual_desktop_bounds(self) -> QRect:
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1280, 720)
        if not self._bcfg.roam_across_all_monitors:
            return QGuiApplication.primaryScreen().availableGeometry()
        union = screens[0].availableGeometry()
        for scr in screens[1:]:
            union = union.united(scr.availableGeometry())
        return union

    def pick_screen_bounds(self) -> QRect:
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1280, 720)
        if not self._bcfg.roam_across_all_monitors:
            prim = QGuiApplication.primaryScreen()
            return prim.availableGeometry() if prim else screens[0].availableGeometry()
        return random.choice(screens).availableGeometry()

    def pick_roam_target(self) -> QPoint:
        cat_rect = self._get_cat_rect()
        if self._bcfg.roam_window_tops and random.random() < 0.35:
            win_rect = self._caret.get_active_window_rect()
            if win_rect is not None and win_rect.width() > cat_rect.width() + 40:
                logical_tl = physical_to_logical(win_rect.left(), win_rect.top())
                logical_br = physical_to_logical(win_rect.right(), win_rect.bottom())
                w_left, w_right, w_top = logical_tl.x(), logical_br.x(), logical_tl.y()
                if w_right - w_left > cat_rect.width() + 40:
                    tx = random.randint(w_left + 20, w_right - cat_rect.width() - 20)
                    ty = max(0, w_top - cat_rect.height() + 14)
                    return QPoint(tx, ty)

        bounds = self.pick_screen_bounds()
        tx = random.randint(bounds.left(), max(bounds.left(), bounds.right() - cat_rect.width()))
        ty = random.randint(bounds.top(), max(bounds.top(), bounds.bottom() - cat_rect.height()))
        return QPoint(tx, ty)

    def pick_edge_peek_target(self) -> QPoint:
        cat_rect = self._get_cat_rect()
        bounds = self.pick_screen_bounds()
        left_side = random.random() < 0.5
        tx = (
            bounds.left() + self._bcfg.edge_peek_margin_px
            if left_side
            else bounds.right() - cat_rect.width() - self._bcfg.edge_peek_margin_px
        )
        ty = random.randint(bounds.top() + 40, max(bounds.top() + 50, bounds.bottom() - cat_rect.height() - 20))
        return QPoint(tx, ty)

    # ------------------------------------------------------------------
    # Autonomous & Idle Execution
    # ------------------------------------------------------------------
    def execute_autonomous_behaviour(self, beh: AutonomousBehaviour, dur: int) -> None:
        self._bus.publish("AUTONOMOUS_BEHAVIOUR_STARTED", {"name": beh.name, "category": beh.category}, priority=EventPriority.LOW)
        name = beh.name
        if name in ("groom_paws", "wash_face", "clean_ears"):
            self._sm.request_state(CatState.GROOMING, Priority.ROAM, duration_ms=dur)
        elif name in ("play_tail", "play_pixel_spark"):
            self._sm.request_state(CatState.PLAYFUL, Priority.ROAM, duration_ms=dur)
        elif name in ("chase_insect", "short_sprint"):
            self.start_sprint_to(self.pick_roam_target(), speed=self._bcfg.pounce_speed_px)
        elif name == "playful_jump":
            self.start_sprint_to(self.pick_roam_target(), speed=self._bcfg.sprint_speed_px, with_jump=True, end_state=CatState.POUNCE)
        elif name == "roam_desktop":
            self.start_roam_to(self.pick_roam_target(), speed=self._bcfg.walk_speed_px)
        elif name == "visit_favourite":
            fav = None
            if self._spatial is not None:
                screens = [s.availableGeometry() for s in QGuiApplication.screens()]
                fav = self._spatial.pick_favourite_spot(screens, self._get_cat_rect().size())
            if fav is not None:
                self._bus.publish("FAVOURITE_LOCATION_SELECTED", {"x": fav.x(), "y": fav.y()}, priority=EventPriority.LOW)
                self.start_roam_to(fav, speed=self._bcfg.walk_speed_px)
            else:
                self.start_roam_to(self.pick_roam_target(), speed=self._bcfg.walk_speed_px)
        elif name in ("explore_edges", "peek_edge"):
            self.start_sprint_to(self.pick_edge_peek_target(), speed=self._bcfg.sprint_speed_px, end_state=CatState.PEEK)
        elif name == "sit_quietly":
            self._sm.request_state(CatState.RELAXED, Priority.ROAM, duration_ms=dur)
        elif name == "stretch":
            self._sm.request_state(CatState.STRETCH, Priority.ROAM, duration_ms=dur)
        elif name == "yawn":
            self._sm.request_state(CatState.YAWN, Priority.ROAM, duration_ms=dur)
        elif name == "curl_rest":
            self._sm.request_state(CatState.SLEEPY, Priority.ROAM, duration_ms=dur)
        elif name == "watch_cursor" and self.last_cursor_pos is not None:
            dx = self.last_cursor_pos.x() - self._get_cat_rect().center().x()
            self.facing_changed.emit(dx < 0)
            self._sm.request_state(CatState.CURIOUS, Priority.ROAM, duration_ms=dur)
        else:
            self.facing_changed.emit(random.random() < 0.5)
            self._sm.request_state(CatState.CURIOUS, Priority.ROAM, duration_ms=dur)
        if self._emit_debug:
            self._emit_debug()

    def execute_idle_behavior(self, behavior: str) -> None:
        if behavior == "grooming":
            self._sm.request_state(CatState.GROOMING, Priority.ROAM, duration_ms=2200)
        elif behavior == "stretch":
            self._sm.request_state(CatState.STRETCH, Priority.ROAM, duration_ms=1500)
        elif behavior == "chase_bug":
            self.start_sprint_to(self.pick_roam_target(), speed=self._bcfg.pounce_speed_px)
        elif behavior == "peek_edge":
            self.start_sprint_to(self.pick_edge_peek_target(), speed=self._bcfg.sprint_speed_px, end_state=CatState.PEEK)
        elif behavior == "play_cursor" and self.last_cursor_pos is not None and self._config.get("features", "cursor_games", True):
            self.start_follow_cursor()
        else:
            self.start_roam_to(self.pick_roam_target(), speed=self._bcfg.walk_speed_px)

    # ------------------------------------------------------------------
    # Motion Transitions & Alert Pestering
    # ------------------------------------------------------------------
    def start_roam_to(self, target: QPoint, speed: float) -> None:
        self.motion_mode = "roam"
        self.target_point = target
        self._end_state_after_move = None
        self.init_float_pos()
        self._physics.start_move(self._get_cat_rect().topLeft(), target, max_speed=speed, with_anticipation=False)
        self.running_changed.emit(speed >= self._bcfg.sprint_speed_px * 0.8)
        if self._sm.request_state(CatState.WALKING, Priority.ROAM, duration_ms=4200):
            self.physics_timer.start()

    def start_sprint_to(
        self,
        target: QPoint,
        speed: float,
        end_state: Optional[CatState] = None,
        with_jump: bool = False,
    ) -> None:
        self.motion_mode = "sprint"
        self.target_point = target
        self._end_state_after_move = end_state
        self.init_float_pos()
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
            self.physics_timer.start()

    def start_follow_cursor(self) -> None:
        now = time.monotonic()
        if now < self.follow_cooldown_until or self.last_cursor_pos is None:
            return
        if self._sm.state in (CatState.ALERT, CatState.TYPING, CatState.DRAGGING, CatState.SLEEPING):
            return
        self.motion_mode = "follow"
        self._follow_started_ts = now
        self._follow_tired_limit_s = random.uniform(self._bcfg.follow_tired_min_s, self._bcfg.follow_tired_max_s)
        self.init_float_pos()
        self.running_changed.emit(True)
        if self._sm.request_state(CatState.WALKING, Priority.FOLLOW):
            self.physics_timer.start()

    def _alert_speed_and_patrol(self) -> tuple[float, int]:
        prio = self._alert_priority
        if prio == "low":
            return self._bcfg.alert_speed_low_px, self._bcfg.alert_patrol_low_px
        if prio == "normal":
            return self._bcfg.alert_speed_normal_px, self._bcfg.alert_patrol_normal_px
        if prio == "critical":
            return self._bcfg.alert_speed_critical_px, self._bcfg.alert_patrol_critical_px
        return self._bcfg.alert_speed_high_px, self._bcfg.alert_patrol_high_px

    def set_alert_freeze_checker(self, fn: Optional[Callable[[], bool]]) -> None:
        self._alert_freeze_fn = fn

    def start_alert_pester(
        self,
        alert_id: str,
        is_sleeping: bool,
        wake_fn: Callable[[], None],
        priority_level: str = "high",
    ) -> None:
        self._active_alert_ids.add(alert_id)
        if is_sleeping:
            wake_fn()
        self.init_float_pos()
        self._alert_origin_x = float(self._pos_fx or 0.0)
        self._alert_priority = priority_level if priority_level in ("low", "normal", "high", "critical") else "high"
        self.motion_mode = "alert"
        self.running_changed.emit(self._alert_priority in ("high", "critical"))
        self._sm.request_state(CatState.ALERT, Priority.ALERT, force=True)
        self.physics_timer.start()

    def stop_alert_pester(self, alert_id: str) -> None:
        self._active_alert_ids.discard(alert_id)
        if not self._active_alert_ids:
            if self.motion_mode == "alert":
                self.stop_motion()
            self._sm.end_state(CatState.ALERT)

    def stop_motion(self) -> None:
        was_follow = self.motion_mode == "follow"
        self._physics.stop()
        self.physics_timer.stop()
        self.motion_mode = "none"
        self.target_point = None
        self._pending_sprint_target = None
        self._vel_x = 0.0
        self._vel_y = 0.0
        if was_follow:
            self.follow_cooldown_until = time.monotonic() + self._bcfg.follow_cooldown_s
        self.running_changed.emit(False)
        self.physics_updated.emit(0.0, 0.0, 0.0, 0.0, 0.0)
        self._sm.end_state(CatState.WALKING)

    def on_physics_tick(self) -> None:
        now = time.monotonic()
        if self._sm.state in (CatState.DRAGGING, CatState.SLEEPING, CatState.WAKING):
            self.stop_motion()
            return

        if self._pos_fx is None or self._pos_fy is None:
            self.init_float_pos()
        assert self._pos_fx is not None and self._pos_fy is not None

        if self.motion_mode == "anticipation":
            self.physics_updated.emit(0.1, -0.14, 0.0, 0.0, 0.0)
            if now >= self._anticipation_until:
                self.motion_mode = "sprint"
                self.target_point = self._pending_sprint_target
                self._motion_end_ts = now + 2.8
            return

        if self.motion_mode == "alert":
            if not self._active_alert_ids or self._sm.state != CatState.ALERT:
                self.stop_motion()
                return
            # Pause smoothly when mouse hovers over bubble/cat so clicking Done/Snooze/Got-it never misses
            if self._alert_freeze_fn is not None and self._alert_freeze_fn():
                self.running_changed.emit(False)
                self.physics_updated.emit(0.0, 0.0, 0.0, 0.0, 0.0)
                return
            speed, patrol = self._alert_speed_and_patrol()
            bounds = self.virtual_desktop_bounds()
            cat_w = self._get_cat_rect().width()
            min_x = max(float(bounds.left() + 8), self._alert_origin_x - patrol)
            max_x = min(float(bounds.right() - cat_w - 8), self._alert_origin_x + patrol)
            if speed > 0.0 and max_x > min_x + 4.0:
                nx = self._pos_fx + speed * self._alert_dir
                if nx <= min_x or nx >= max_x:
                    self._alert_dir *= -1
                    self._skid_until = now + 0.14
                    nx = max(min_x, min(nx, max_x))
                self._pos_fx = nx
                self.facing_changed.emit(self._alert_dir < 0)
                self.running_changed.emit(self._alert_priority in ("high", "critical"))
                bounce = abs(math.sin(now * 9.0)) * 0.12
                self.physics_updated.emit(min(1.0, speed / 4.0), bounce, 1.0 if now < self._skid_until else 0.0, -abs(math.sin(now * 9.0)) * 3.0, 0.0)
                self.move_to_requested.emit(int(round(self._pos_fx)), int(round(self._pos_fy)))
            else:
                bounce = abs(math.sin(now * 5.0)) * 0.08
                self.physics_updated.emit(0.0, bounce, 0.0, -abs(math.sin(now * 5.0)) * 2.0, 0.0)
            return

        if self.motion_mode == "follow":
            if self.last_cursor_pos is None or self._sm.state != CatState.WALKING:
                self.stop_motion()
                return
            elapsed_follow = now - self._follow_started_ts
            if elapsed_follow >= self._follow_tired_limit_s:
                if self._on_tired_sleep:
                    self._on_tired_sleep()
                return

            fatigue = max(0.35, 1.0 - max(0.0, (elapsed_follow / self._follow_tired_limit_s) - 0.65) * 1.6)
            center = self._get_cat_rect().center()
            dx = float(self.last_cursor_pos.x() - center.x())
            dy = float(self.last_cursor_pos.y() - center.y())
            dist = math.hypot(dx, dy)
            if dist <= self._bcfg.follow_stop_distance_px:
                self.physics_updated.emit(0.0, 0.0, 0.0, 0.0, 0.0)
                return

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
            self.physics_updated.emit(speed_norm, squash, 1.0 if now < self._skid_until else 0.0, 0.0, 0.0)
            self.move_to_requested.emit(int(round(self._pos_fx)), int(round(self._pos_fy)))
            return

        if self.motion_mode in ("roam", "sprint", "caret") and self._physics.is_active:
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
                mode_done = self.motion_mode
                end_state = self._end_state_after_move
                self.physics_timer.stop()
                self.motion_mode = "none"
                self.target_point = None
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
                if self._emit_debug:
                    self._emit_debug()

    # ------------------------------------------------------------------
    # Caret Anchor Positioning
    # ------------------------------------------------------------------
    def compute_caret_cat_target(self) -> Optional[QPoint]:
        caret_rect = self._caret.get_caret_rect()
        cat_r = self._get_cat_rect()
        bounds = self.pick_screen_bounds()

        if caret_rect is None:
            win_rect = self._caret.get_active_window_rect()
            if win_rect is None:
                return None
            br = physical_to_logical(win_rect.right(), win_rect.bottom())
            return QPoint(
                max(bounds.left(), min(br.x() - cat_r.width() - 16, bounds.right() - cat_r.width())),
                max(bounds.top(), min(br.y() - cat_r.height() - 24, bounds.bottom() - cat_r.height())),
            )

        if caret_rect.width() > 80 and caret_rect.height() > 80:
            if self.last_cursor_pos is not None:
                tx = self.last_cursor_pos.x() + self._bcfg.caret_offset_x_px
                ty = self.last_cursor_pos.y() - self._bcfg.caret_offset_y_px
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

    def move_near_caret(self, sprint: bool = False) -> None:
        target = self.compute_caret_cat_target()
        if target is None:
            return
        cur = self._get_cat_rect().topLeft()
        if (target - cur).manhattanLength() < self._bcfg.caret_reposition_threshold_px:
            return
        self.motion_mode = "caret"
        self.target_point = target
        self._end_state_after_move = None
        self.init_float_pos()
        self._physics.start_move(
            cur,
            target,
            max_speed=self._bcfg.sprint_speed_px if sprint else self._bcfg.walk_speed_px,
            with_anticipation=False,
        )
        self.running_changed.emit(sprint)
        self.physics_timer.start()
