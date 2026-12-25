"""Loads sprite animations from assets/ and drives frame timing."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import time
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QColor, QPixmap

logger = logging.getLogger("pixel_cat.animation_controller")

TYPING_INTERVAL_BY_SPEED: dict[str, int] = {
    "very_slow": 280,
    "slow": 200,
    "moderate": 140,
    "fast": 100,
    "very_fast": 72,
}


class AnimationController(QObject):
    """Selects and advances sprite frames based on CatStateMachine state."""

    frame_updated = Signal()

    def __init__(self, assets_dir: Path, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._assets_dir = assets_dir
        self._animations: dict[str, dict] = {}
        self._frames: dict[str, list[QPixmap]] = {}

        self._current_state = "idle"
        self._frame_index = 0
        self._eye_offset: tuple[int, int] = (0, 0)
        self._facing_left = False
        self._is_running = False
        self._typing_speed = "moderate"
        self._active_key_label: Optional[str] = None
        self._last_key_pulse = 0.0
        self._speed_norm: float = 0.0
        self._squash_y: float = 0.0
        self._skid_factor: float = 0.0
        self._jump_offset_y: float = 0.0
        self._ear_flop_px: float = 0.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._advance_frame)

        self._key_clear_timer = QTimer(self)
        self._key_clear_timer.setSingleShot(True)
        self._key_clear_timer.timeout.connect(self._clear_key_label)

        self._load_assets()
        self.set_state("idle")

    def _load_assets(self) -> None:
        manifest_path = self._assets_dir / "animations.json"
        sprites_dir = self._assets_dir / "sprites"

        if manifest_path.exists():
            try:
                self._animations = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed to read animations.json: %s", exc)
                self._animations = {}

        for state_name, spec in self._animations.items():
            pixmaps: list[QPixmap] = []
            for filename in spec.get("frames", []):
                path = sprites_dir / filename
                if path.exists():
                    pm = QPixmap(str(path))
                    if not pm.isNull():
                        pixmaps.append(pm)
            if pixmaps:
                self._frames[state_name] = pixmaps

        if "idle" not in self._frames:
            logger.warning("Idle sprites missing; using fallback placeholder.")
            self._frames["idle"] = [self._create_fallback_pixmap()]

    @staticmethod
    def _create_fallback_pixmap() -> QPixmap:
        pm = QPixmap(32, 32)
        pm.fill(QColor(244, 162, 97, 255))
        return pm

    @property
    def current_state(self) -> str:
        return self._current_state

    @property
    def eye_offset(self) -> tuple[int, int]:
        return self._eye_offset

    @property
    def active_key_label(self) -> Optional[str]:
        return self._active_key_label

    @property
    def facing_left(self) -> bool:
        return self._facing_left

    def set_facing_left(self, facing_left: bool) -> None:
        if self._facing_left != facing_left:
            self._facing_left = facing_left
            self.frame_updated.emit()

    def set_running(self, running: bool) -> None:
        self._is_running = running
        if self._current_state == "walking":
            self._timer.setInterval(85 if running else 190)

    def set_physics(
        self,
        speed_norm: float,
        squash_y: float,
        skid_factor: float,
        jump_offset_y: float = 0.0,
        ear_flop_px: float = 0.0,
    ) -> None:
        """Update 60 FPS squash-and-stretch, skid, jump, and ear-flop physics parameters."""
        sn = max(0.0, min(1.0, round(speed_norm, 3)))
        sq = max(-0.22, min(0.22, round(squash_y, 3)))
        sk = max(0.0, min(1.0, round(skid_factor, 3)))
        jo = round(jump_offset_y, 2)
        ef = round(ear_flop_px, 2)
        if (sn, sq, sk, jo, ef) == (
            self._speed_norm,
            self._squash_y,
            self._skid_factor,
            self._jump_offset_y,
            self._ear_flop_px,
        ):
            return
        self._speed_norm = sn
        self._squash_y = sq
        self._skid_factor = sk
        self._jump_offset_y = jo
        self._ear_flop_px = ef
        self.frame_updated.emit()

    @property
    def physics_params(self) -> tuple[float, float, float]:
        return (self._speed_norm, self._squash_y, self._skid_factor)

    def current_pixmap(self) -> QPixmap:
        """Return the active QPixmap frame for the current state."""
        frames = self._frames.get(self._current_state) or self._frames["idle"]
        return frames[self._frame_index % len(frames)]

    def set_state(self, state_name: str, _prev_state: str = "") -> None:
        """Switch animation to `state_name`."""
        if state_name == "alert" and "alert" not in self._frames:
            target = "excited" if "excited" in self._frames else "idle"
        else:
            target = state_name if state_name in self._frames else "idle"
        self._current_state = target
        self._frame_index = 0

        if target != "typing":
            self._active_key_label = None
            self._key_clear_timer.stop()

        interval = self._get_interval_ms(target)
        self._timer.start(interval)
        self.frame_updated.emit()

    def _get_interval_ms(self, state_name: str) -> int:
        if state_name == "typing":
            return TYPING_INTERVAL_BY_SPEED.get(self._typing_speed, 140)
        if state_name == "walking":
            return 110 if self._is_running else 200
        spec = self._animations.get(state_name, {})
        return int(spec.get("interval_ms", 350))

    def set_eye_offset(self, dx: int, dy: int) -> None:
        """Update pupil look direction (-1, 0, 1)."""
        clamped = (max(-1, min(1, dx)), max(-1, min(1, dy)))
        if clamped != self._eye_offset:
            self._eye_offset = clamped
            if self._current_state == "idle":
                self.frame_updated.emit()

    def set_typing_feedback(self, key_label: str, speed_tier: str) -> None:
        """Update typing animation cadence, pulse frame on keypress, and show key badge."""
        self._typing_speed = speed_tier
        self._active_key_label = key_label
        self._key_clear_timer.start(380)

        now = time.monotonic()
        if self._current_state == "typing":
            self._timer.setInterval(self._get_interval_ms("typing"))
            if now - self._last_key_pulse >= 0.055:
                self._last_key_pulse = now
                frames = self._frames.get("typing") or self._frames["idle"]
                self._frame_index = (self._frame_index + 1) % len(frames)

        self.frame_updated.emit()

    def clear_typing_feedback(self) -> None:
        self._active_key_label = None
        self._key_clear_timer.stop()
        self.frame_updated.emit()

    def _clear_key_label(self) -> None:
        self._active_key_label = None
        self.frame_updated.emit()

    def _advance_frame(self) -> None:
        frames = self._frames.get(self._current_state) or self._frames["idle"]
        spec = self._animations.get(self._current_state, {})
        loop = spec.get("loop", True)

        if not loop and self._frame_index + 1 >= len(frames):
            self._timer.stop()
            return

        self._frame_index = (self._frame_index + 1) % len(frames)
        self.frame_updated.emit()

    def stop(self) -> None:
        self._timer.stop()
        self._key_clear_timer.stop()
