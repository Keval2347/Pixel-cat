"""Manages temporary pixel effects and independent tail animations."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QPixmap

from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.effects_controller")


class EffectsController(QObject):
    """Drives temporary pixel effects (hearts, stars, ?, !, zzz) and independent tail frames."""

    visual_updated = Signal()

    def __init__(
        self,
        assets_dir: Path,
        config: ConfigManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._assets_dir = assets_dir
        self._config = config

        self._effects: dict[str, list[QPixmap]] = {}
        self._active_effect: Optional[str] = None
        self._effect_frame = 0

        self._tail_specs: dict[str, dict] = {}
        self._tail_frames: dict[str, list[QPixmap]] = {}
        self._tail_style = "relaxed"
        self._tail_frame = 0

        self._effect_anim_timer = QTimer(self)
        self._effect_anim_timer.setInterval(260)
        self._effect_anim_timer.timeout.connect(self._advance_effect)

        self._effect_clear_timer = QTimer(self)
        self._effect_clear_timer.setSingleShot(True)
        self._effect_clear_timer.timeout.connect(self.clear_effect)

        self._tail_timer = QTimer(self)
        self._tail_timer.timeout.connect(self._advance_tail)
        self._tail_active = False

        self._load_assets()
        self.set_tail_style("relaxed")

    def _load_assets(self) -> None:
        effects_dir = self._assets_dir / "effects"
        if effects_dir.exists():
            for name in ("heart", "star", "question", "exclamation", "zzz", "spark", "dust", "bolt", "chai", "kite"):
                frames = []
                for idx in range(4):
                    p = effects_dir / f"{name}_{idx}.png"
                    if not p.exists():
                        break
                    pm = QPixmap(str(p))
                    if not pm.isNull():
                        frames.append(pm)
                if frames:
                    self._effects[name] = frames

        tail_dir = self._assets_dir / "sprites" / "tail"
        tail_json = tail_dir / "tail.json"
        if tail_json.exists():
            try:
                self._tail_specs = json.loads(tail_json.read_text(encoding="utf-8"))
                for tname, spec in self._tail_specs.items():
                    frames = []
                    for fname in spec.get("frames", []):
                        p = tail_dir / fname
                        if p.exists():
                            pm = QPixmap(str(p))
                            if not pm.isNull():
                                frames.append(pm)
                    if frames:
                        self._tail_frames[tname] = frames
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("Failed to load tail.json: %s", exc)

    def show_effect(self, effect_name: str, duration_ms: int = 1200) -> None:
        """Display a temporary pixel effect if visual effects are enabled."""
        if not self._config.get("features", "visual_effects", True):
            return
        if effect_name not in self._effects:
            return
        self._active_effect = effect_name
        self._effect_frame = 0
        self._effect_anim_timer.start()
        self._effect_clear_timer.start(max(400, duration_ms))
        self.visual_updated.emit()

    def clear_effect(self) -> None:
        if self._active_effect is not None:
            self._active_effect = None
            self._effect_anim_timer.stop()
            self.visual_updated.emit()

    def current_effect_pixmap(self) -> Optional[QPixmap]:
        if not self._active_effect:
            return None
        frames = self._effects.get(self._active_effect)
        if not frames:
            return None
        return frames[self._effect_frame % len(frames)]

    def set_tail_active(self, active: bool) -> None:
        """Start or stop the independent tail timer so idle states avoid wasted repaints."""
        self._tail_active = active
        if active and self._tail_style in self._tail_frames:
            interval = int(self._tail_specs.get(self._tail_style, {}).get("interval_ms", 400))
            self._tail_timer.start(interval)
        else:
            self._tail_timer.stop()

    def set_tail_style(self, style: str) -> None:
        """Switch independent tail animation style."""
        target = style if style in self._tail_frames else "relaxed"
        if target not in self._tail_frames:
            return
        if target != self._tail_style:
            self._tail_style = target
            self._tail_frame = 0
            if self._tail_active:
                interval = int(self._tail_specs.get(target, {}).get("interval_ms", 400))
                self._tail_timer.start(interval)
            self.visual_updated.emit()

    @property
    def tail_style(self) -> str:
        return self._tail_style

    def current_tail_pixmap(self) -> Optional[QPixmap]:
        frames = self._tail_frames.get(self._tail_style)
        if not frames:
            return None
        return frames[self._tail_frame % len(frames)]

    def _advance_effect(self) -> None:
        if self._active_effect:
            self._effect_frame += 1
            self.visual_updated.emit()

    def _advance_tail(self) -> None:
        if self._tail_style in self._tail_frames:
            self._tail_frame += 1
            self.visual_updated.emit()

    def stop(self) -> None:
        self._effect_anim_timer.stop()
        self._effect_clear_timer.stop()
        self._tail_timer.stop()
