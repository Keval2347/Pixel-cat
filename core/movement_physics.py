"""Smooth 60 FPS movement physics: acceleration, easing, jumps, skids, slips, and overshoot."""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
import time
from typing import Optional

from PySide6.QtCore import QPoint

from utils.behavior_config import BehaviorConfig


@dataclass
class PhysicsOutput:
    x: int
    y: int
    moved: bool = False
    speed_norm: float = 0.0
    squash_y: float = 0.0
    skid_factor: float = 0.0
    jump_offset_y: float = 0.0
    ear_flop_px: float = 0.0
    tail_wobble_deg: float = 0.0
    facing_left: Optional[bool] = None
    finished: bool = False
    slipped: bool = False


class MovementPhysics:
    """Computes accelerated, eased, squash-and-stretch desktop movement per frame."""

    def __init__(self, bcfg: BehaviorConfig, rng: Optional[random.Random] = None) -> None:
        self._bcfg = bcfg
        self._rng = rng or random.Random()

        self._active = False
        self._mode = "none"  # none | walk | sprint | jump | anticipation | overshoot
        self._pos_x = 0.0
        self._pos_y = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._speed = 0.0
        self._max_speed = bcfg.walk_speed_px
        self._target = QPoint(0, 0)
        self._true_target = QPoint(0, 0)
        self._phase_until = 0.0
        self._start_ts = 0.0
        self._skid_until = 0.0
        self._slipped_this_turn = False
        self._jump_progress = 0.0
        self._jump_duration_s = 0.45

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def current_speed(self) -> float:
        return round(self._speed, 2)

    @property
    def target_point(self) -> Optional[QPoint]:
        return self._true_target if self._active else None

    def update_config(self, bcfg: BehaviorConfig) -> None:
        self._bcfg = bcfg

    def start_move(
        self,
        start_pos: QPoint,
        target_pos: QPoint,
        max_speed: float,
        with_anticipation: bool = False,
        with_jump: bool = False,
        now_monotonic: Optional[float] = None,
    ) -> None:
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        self._pos_x = float(start_pos.x())
        self._pos_y = float(start_pos.y())
        self._true_target = QPoint(target_pos)
        self._target = QPoint(target_pos)
        self._max_speed = max(1.0, max_speed)
        self._speed = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0
        self._slipped_this_turn = False
        self._jump_progress = 0.0
        self._start_ts = now
        self._active = True

        if with_anticipation:
            self._mode = "anticipation"
            self._next_mode = "jump" if with_jump else "sprint"
            self._phase_until = now + (self._bcfg.anticipation_ms / 1000.0)
        elif with_jump:
            self._mode = "jump"
            self._phase_until = now + 2.5
        else:
            self._mode = "sprint" if max_speed >= self._bcfg.sprint_speed_px * 0.8 else "walk"
            self._phase_until = now + 4.0

    def stop(self) -> None:
        self._active = False
        self._mode = "none"
        self._speed = 0.0
        self._vel_x = 0.0
        self._vel_y = 0.0

    def step(self, now_monotonic: Optional[float] = None) -> PhysicsOutput:
        """Advance one physics frame and return transform & position."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if not self._active:
            return PhysicsOutput(int(round(self._pos_x)), int(round(self._pos_y)), finished=True)

        if self._mode == "anticipation":
            if now >= self._phase_until:
                self._mode = getattr(self, "_next_mode", "sprint")
                self._phase_until = now + 3.0
                self._start_ts = now
            dx = self._true_target.x() - self._pos_x
            return PhysicsOutput(
                x=int(round(self._pos_x)),
                y=int(round(self._pos_y)),
                squash_y=-0.15,
                facing_left=(dx < 0) if abs(dx) > 4 else None,
            )

        if self._mode == "overshoot":
            dx = self._true_target.x() - self._pos_x
            dy = self._true_target.y() - self._pos_y
            dist = math.hypot(dx, dy)
            if dist <= 1.5 or now >= self._phase_until:
                self._pos_x = float(self._true_target.x())
                self._pos_y = float(self._true_target.y())
                self.stop()
                return PhysicsOutput(
                    x=int(round(self._pos_x)),
                    y=int(round(self._pos_y)),
                    moved=True,
                    squash_y=-0.10,
                    finished=True,
                )
            ease = 0.28
            self._pos_x += dx * ease
            self._pos_y += dy * ease
            return PhysicsOutput(
                x=int(round(self._pos_x)),
                y=int(round(self._pos_y)),
                moved=True,
                squash_y=-0.06,
                skid_factor=0.6 if now < self._skid_until else 0.0,
            )

        dx = float(self._target.x()) - self._pos_x
        dy = float(self._target.y()) - self._pos_y
        dist = math.hypot(dx, dy)

        if dist <= 4.0 or now >= self._phase_until:
            if self._mode == "sprint" and self._speed >= self._bcfg.sprint_speed_px * 0.75 and dist <= 6.0:
                # Overshoot slightly past target then recover smoothly
                ux = self._vel_x / max(0.1, self._speed)
                uy = self._vel_y / max(0.1, self._speed)
                self._pos_x += ux * self._bcfg.overshoot_px
                self._pos_y += uy * self._bcfg.overshoot_px
                self._mode = "overshoot"
                self._phase_until = now + (self._bcfg.overshoot_ms / 1000.0)
                self._skid_until = now + 0.14
                return PhysicsOutput(
                    x=int(round(self._pos_x)),
                    y=int(round(self._pos_y)),
                    moved=True,
                    squash_y=-0.08,
                    skid_factor=0.9,
                )
            self._pos_x = float(self._true_target.x())
            self._pos_y = float(self._true_target.y())
            self.stop()
            return PhysicsOutput(
                x=int(round(self._pos_x)),
                y=int(round(self._pos_y)),
                moved=True,
                squash_y=-0.11,
                finished=True,
            )

        # Acceleration and smooth deceleration near arrival
        decel_zone = max(28.0, self._max_speed * 5.0)
        desired_speed = self._max_speed if dist > decel_zone else max(1.4, self._max_speed * (dist / decel_zone))
        if self._speed < desired_speed:
            self._speed = min(desired_speed, self._speed + self._bcfg.acceleration_px)
        else:
            self._speed = max(desired_speed, self._speed - self._bcfg.deceleration_px)

        old_vx = self._vel_x
        self._vel_x = (dx / dist) * min(dist, self._speed)
        self._vel_y = (dy / dist) * min(dist, self._speed)

        slipped = False
        if old_vx * self._vel_x < -3.0:
            self._skid_until = now + 0.18
            if not self._slipped_this_turn and self._rng.random() < self._bcfg.slip_probability:
                self._slipped_this_turn = True
                slipped = True

        self._pos_x += self._vel_x
        self._pos_y += self._vel_y

        speed_norm = min(1.0, self._speed / max(1.0, self._bcfg.sprint_speed_px))
        squash = math.sin(now * 16.0) * self._bcfg.stretch_max * speed_norm

        jump_offset = 0.0
        if self._mode == "jump":
            t = min(1.0, (now - self._start_ts) / self._jump_duration_s)
            jump_offset = -self._bcfg.jump_height_px * 4.0 * t * (1.0 - t)
            squash = 0.14 if 0.15 < t < 0.85 else -0.12

        ear_flop = (
            -self._bcfg.ear_flop_px
            if speed_norm >= 0.8
            else math.sin(now * 18.0) * self._bcfg.ear_flop_px * speed_norm
        )
        tail_wobble = math.sin(now * 20.0) * self._bcfg.tail_wobble_deg * speed_norm

        return PhysicsOutput(
            x=int(round(self._pos_x)),
            y=int(round(self._pos_y)),
            moved=True,
            speed_norm=speed_norm,
            squash_y=squash,
            skid_factor=1.0 if now < self._skid_until else 0.0,
            jump_offset_y=jump_offset,
            ear_flop_px=ear_flop,
            tail_wobble_deg=tail_wobble,
            facing_left=(self._vel_x < -0.25) if abs(self._vel_x) > 0.25 else None,
            slipped=slipped,
        )
