"""Central tunable behavior, physics, timing, and distance configuration for Pixel Cat."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from utils.config_manager import ConfigManager


@dataclass
class BehaviorConfig:
    """Single source of truth for all tunable speeds, timeouts, and distances."""

    # Animation & adaptive physics
    physics_fps_ms: int = 16
    walk_speed_px: float = 3.2
    sprint_speed_px: float = 8.5
    pounce_speed_px: float = 11.0
    acceleration_px: float = 0.65
    deceleration_px: float = 0.80
    jump_height_px: float = 22.0
    jump_distance_px: float = 70.0
    slip_probability: float = 0.14
    anticipation_ms: int = 180
    overshoot_ms: int = 200
    overshoot_px: float = 8.0
    skid_turn_threshold_deg: float = 120.0
    squash_max: float = 0.16
    stretch_max: float = 0.18
    ear_flop_px: float = 2.0
    tail_wobble_deg: float = 8.0

    # Autonomous life & scheduling
    roam_interval_min_ms: int = 6000
    roam_interval_max_ms: int = 14000
    roam_steps_min: int = 40
    roam_steps_max: int = 110
    roam_across_all_monitors: bool = True
    roam_window_tops: bool = True
    edge_peek_margin_px: int = 6
    edge_hide_fraction: float = 0.35

    # Autonomous behaviour durations (ms), cooldowns (s), and energy costs
    groom_min_ms: int = 2200
    groom_max_ms: int = 4000
    groom_cooldown_s: float = 25.0
    groom_energy_cost: float = 0.4

    play_min_ms: int = 1800
    play_max_ms: int = 3500
    play_cooldown_s: float = 22.0
    play_energy_cost: float = 2.2

    explore_min_ms: int = 2400
    explore_max_ms: int = 4500
    explore_cooldown_s: float = 16.0
    explore_energy_cost: float = 1.6

    rest_min_ms: int = 3000
    rest_max_ms: int = 6000
    rest_cooldown_s: float = 20.0
    rest_energy_gain: float = 2.5

    observe_min_ms: int = 2000
    observe_max_ms: int = 4200
    observe_cooldown_s: float = 12.0
    observe_energy_cost: float = 0.1

    # Cursor following & tiredness
    follow_trigger_radius_px: int = 130
    follow_stop_distance_px: int = 68
    follow_easing: float = 0.14
    follow_approach_probability: float = 0.25
    follow_max_approach_speed_px_s: float = 450.0
    follow_cooldown_s: float = 45.0
    follow_tired_min_s: float = 20.0
    follow_tired_max_s: float = 40.0
    follow_wake_cooldown_s: float = 15.0
    wake_fast_cursor_speed_px_s: float = 950.0

    # Typing & caret tracking
    caret_offset_x_px: int = 56
    caret_offset_y_px: int = 12
    caret_reposition_threshold_px: int = 18
    caret_poll_ms: int = 250
    typing_stop_timeout_s: float = 0.8
    typing_fast_keys_per_sec: float = 5.5

    # Environmental awareness
    env_poll_ms: int = 2000
    fullscreen_debounce_count: int = 2
    user_away_threshold_s: float = 120.0

    # Spatial memory
    spatial_cell_size_px: int = 140
    spatial_favourite_threshold_visits: int = 3
    spatial_favourite_chance: float = 0.45
    spatial_avoid_radius_px: int = 90

    # Adaptive interaction learning
    adaptive_learning_step: float = 0.06
    adaptive_min_multiplier: float = 0.4
    adaptive_max_multiplier: float = 1.8

    # Charging milestones & notifications
    charging_bubble_duration_ms: int = 4000
    alert_ms_per_word: int = 200
    alert_min_duration_ms: int = 5000
    alert_repeat_interval_s: float = 180.0
    alert_snooze_duration_s: float = 300.0
    alert_pester_speed_px: float = 9.5
    alert_speed_low_px: float = 0.8
    alert_speed_normal_px: float = 1.6
    alert_speed_high_px: float = 2.6
    alert_speed_critical_px: float = 3.4
    alert_patrol_low_px: int = 24
    alert_patrol_normal_px: int = 44
    alert_patrol_high_px: int = 64
    alert_patrol_critical_px: int = 84
    alert_hover_freeze_margin_px: int = 50

    # Event bus throttling (seconds)
    click_near_radius_px: int = 160
    event_click_cooldown_s: float = 2.0
    event_window_cooldown_s: float = 1.5
    event_clipboard_cooldown_s: float = 1.5
    event_notification_cooldown_s: float = 3.0
    event_tab_closed_cooldown_s: float = 2.0
    event_pounce_probability: float = 0.35

    # Sleep thresholds (defaults mirrored from settings)
    sleepy_threshold_s: float = 120.0
    sleep_threshold_s: float = 300.0

    # Energy thresholds
    energy_high_threshold: float = 75.0
    energy_medium_threshold: float = 45.0
    energy_low_threshold: float = 25.0

    @classmethod
    def from_config_manager(cls, cfg: ConfigManager) -> "BehaviorConfig":
        """Load overrides from ConfigManager's `behavior` and `idle` sections."""
        inst = cls()
        raw: dict[str, Any] = cfg.data.get("behavior", {})
        if isinstance(raw, dict):
            for field_name in inst.__dataclass_fields__:
                if field_name in raw and raw[field_name] is not None:
                    default_val = getattr(inst, field_name)
                    try:
                        setattr(inst, field_name, type(default_val)(raw[field_name]))
                    except (TypeError, ValueError):
                        pass
        inst.sleepy_threshold_s = float(cfg.get("idle", "sleepy_threshold_seconds", inst.sleepy_threshold_s))
        inst.sleep_threshold_s = float(cfg.get("idle", "sleep_threshold_seconds", inst.sleep_threshold_s))
        return inst

    def to_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}
