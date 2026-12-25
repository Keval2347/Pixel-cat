"""Local JSON configuration management for Pixel Cat."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

DEFAULT_SETTINGS: dict[str, Any] = {
    "window": {
        "x": None,
        "y": None,
        "scale": 4,
        "visible": True,
    },
    "features": {
        "cursor_reactions": True,
        "typing_reactions": True,
        "reminders": True,
        "time_greetings": True,
        "petting_reactions": True,
        "cursor_games": True,
        "random_conversations": True,
        "visual_effects": True,
        "do_not_disturb": False,
        "debug_overlay": False,
        "adaptive_learning_enabled": True,
        "viva_mode_enabled": True,
        "copy_paste_judge_enabled": True,
        "chai_break_enabled": True,
        "festival_mode_enabled": True,
        "exam_countdown_enabled": True,
        "stuck_helper_enabled": True,
    },
    "environment": {
        "respect_fullscreen": True,
        "lock_sleep_enabled": True,
    },
    "spatial": {
        "enabled": True,
    },
    "behavior": {
        "caret_offset_x_px": 56,
        "follow_trigger_radius_px": 170,
        "follow_tired_min_s": 20.0,
        "follow_tired_max_s": 40.0,
        "roam_across_all_monitors": True,
        "roam_window_tops": True,
    },
    "personality": {
        "active": "friendly",
    },
    "dialogue": {
        "unsolicited_frequency_minutes": 15,
    },
    "focus": {
        "focus_minutes": 25,
        "short_break_minutes": 5,
        "long_break_minutes": 15,
        "long_break_interval": 4,
        "auto_transition": True,
        "focus_reminders": True,
    },
    "tasks": {
        "default_reminder_minutes": 15,
        "reminders_enabled": True,
        "default_priority": "medium",
    },
    "system": {
        "poll_interval_seconds": 8,
        "battery_alerts": True,
        "cpu_alerts": True,
        "cpu_threshold": 85,
        "ram_alerts": True,
        "ram_threshold": 90,
        "disk_alerts": True,
        "temp_alerts": True,
    },
    "calendar": {
        "default_reminder_minutes": 15,
        "reminders_enabled": True,
    },
    "privacy": {
        "system_monitoring_enabled": True,
        "store_productivity_history": True,
    },
    "idle": {
        "sleepy_threshold_seconds": 120,
        "sleep_threshold_seconds": 300,
        "return_greeting_min_idle_seconds": 600,
    },
    "reminders": {
        "frequency_minutes": 45,
        "quiet_hours_enabled": True,
        "quiet_hours_start": "22:00",
        "quiet_hours_end": "07:00",
    },
    "typing": {
        "inactivity_timeout_seconds": 0.8,
        "rolling_window_seconds": 2.5,
    },
    "hotkeys": {
        "command_box": "Ctrl+Shift+Space",
    },
}


class ConfigManager:
    """Loads, validates, and persists JSON settings."""

    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self._settings: dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> dict[str, Any]:
        """Load settings from disk, merging with defaults for missing keys."""
        self._settings = copy.deepcopy(DEFAULT_SETTINGS)
        if self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._deep_merge(self._settings, raw)
            except (OSError, json.JSONDecodeError):
                pass
        else:
            self.save()
        return self._settings

    def save(self) -> None:
        """Persist current settings to disk."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(
            json.dumps(self._settings, indent=2),
            encoding="utf-8",
        )

    def get(self, section: str, key: str, default: Any = None) -> Any:
        """Return a setting value by section and key."""
        return self._settings.get(section, {}).get(key, default)

    def set(self, section: str, key: str, value: Any, save: bool = True) -> None:
        """Update a setting value and optionally save."""
        if section not in self._settings or not isinstance(self._settings[section], dict):
            self._settings[section] = {}
        self._settings[section][key] = value
        if save:
            self.save()

    @property
    def data(self) -> dict[str, Any]:
        """Return a copy of all settings."""
        return copy.deepcopy(self._settings)

    def update_from_dict(self, updates: dict[str, Any], save: bool = True) -> None:
        """Merge a nested dictionary into settings."""
        self._deep_merge(self._settings, updates)
        if save:
            self.save()

    @staticmethod
    def _deep_merge(target: dict[str, Any], source: dict[str, Any]) -> None:
        for key, value in source.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                ConfigManager._deep_merge(target[key], value)
            else:
                target[key] = value
