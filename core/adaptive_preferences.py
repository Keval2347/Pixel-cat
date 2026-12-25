"""Lightweight, transparent local adaptive interaction preferences (no ML, no cloud)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager

DEFAULT_ADAPTIVE: dict[str, Any] = {
    "pet_count": 0,
    "dialogue_dismissed_count": 0,
    "dialogue_engaged_count": 0,
    "cursor_game_count": 0,
    "focus_sessions_count": 0,
    "dialogue_multiplier": 1.0,
    "playful_multiplier": 1.0,
    "explore_multiplier": 1.0,
}


class AdaptivePreferences:
    """Adjusts behaviour probabilities gently from permitted local interaction metadata."""

    def __init__(
        self,
        storage_path: Path,
        config: ConfigManager,
        behavior_config: BehaviorConfig,
    ) -> None:
        self.storage_path = storage_path
        self._config = config
        self._bcfg = behavior_config
        self._data: dict[str, Any] = copy.deepcopy(DEFAULT_ADAPTIVE)
        self.load()

    @property
    def enabled(self) -> bool:
        return bool(self._config.get("features", "adaptive_learning_enabled", True))

    def load(self) -> dict[str, Any]:
        self._data = copy.deepcopy(DEFAULT_ADAPTIVE)
        if self.storage_path.exists():
            try:
                raw = json.loads(self.storage_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k in DEFAULT_ADAPTIVE:
                        if k in raw:
                            self._data[k] = raw[k]
            except (OSError, json.JSONDecodeError):
                pass
        else:
            self.save()
        return self._data

    def save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(json.dumps(self._data, indent=2), encoding="utf-8")

    def _clamp_mult(self, val: float) -> float:
        return round(
            max(self._bcfg.adaptive_min_multiplier, min(self._bcfg.adaptive_max_multiplier, val)),
            3,
        )

    def record_pet(self) -> None:
        if not self.enabled:
            return
        self._data["pet_count"] = int(self._data.get("pet_count", 0)) + 1
        self._data["playful_multiplier"] = self._clamp_mult(
            float(self._data.get("playful_multiplier", 1.0)) + self._bcfg.adaptive_learning_step * 0.5
        )

    def record_cursor_game(self) -> None:
        if not self.enabled:
            return
        self._data["cursor_game_count"] = int(self._data.get("cursor_game_count", 0)) + 1
        self._data["playful_multiplier"] = self._clamp_mult(
            float(self._data.get("playful_multiplier", 1.0)) + self._bcfg.adaptive_learning_step * 0.5
        )

    def record_dialogue_dismissed(self) -> None:
        if not self.enabled:
            return
        self._data["dialogue_dismissed_count"] = int(self._data.get("dialogue_dismissed_count", 0)) + 1
        self._data["dialogue_multiplier"] = self._clamp_mult(
            float(self._data.get("dialogue_multiplier", 1.0)) - self._bcfg.adaptive_learning_step
        )

    def record_dialogue_engaged(self) -> None:
        if not self.enabled:
            return
        self._data["dialogue_engaged_count"] = int(self._data.get("dialogue_engaged_count", 0)) + 1
        self._data["dialogue_multiplier"] = self._clamp_mult(
            float(self._data.get("dialogue_multiplier", 1.0)) + self._bcfg.adaptive_learning_step * 0.5
        )

    def record_focus_session(self) -> None:
        if not self.enabled:
            return
        self._data["focus_sessions_count"] = int(self._data.get("focus_sessions_count", 0)) + 1

    @property
    def dialogue_multiplier(self) -> float:
        if not self.enabled:
            return 1.0
        return float(self._data.get("dialogue_multiplier", 1.0))

    @property
    def playful_multiplier(self) -> float:
        if not self.enabled:
            return 1.0
        return float(self._data.get("playful_multiplier", 1.0))

    @property
    def explore_multiplier(self) -> float:
        if not self.enabled:
            return 1.0
        return float(self._data.get("explore_multiplier", 1.0))

    def reset(self) -> None:
        self._data = copy.deepcopy(DEFAULT_ADAPTIVE)
        self.save()
