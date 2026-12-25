"""Phase 3.5 tests: Autonomous Life Engine, EnvironmentMonitor, SpatialMemory, Physics, AdaptivePrefs."""

from datetime import datetime
from pathlib import Path
import random
from unittest.mock import MagicMock
from PySide6.QtCore import QPoint, QRect, QSize
from PySide6.QtWidgets import QApplication

from core.adaptive_preferences import AdaptivePreferences
from core.behaviour_scheduler import BehaviourScheduler, SchedulerContext
from core.energy_manager import EnergyManager
from core.environment_monitor import EnvironmentMonitor, WTS_SESSION_LOCK, WTS_SESSION_UNLOCK
from core.event_bus import EventBus
from core.mood_engine import Mood, MoodEngine
from core.movement_physics import MovementPhysics
from core.personality_manager import PersonalityManager, PersonalityType
from core.spatial_memory import SpatialMemory
from ui.debug_overlay import DebugOverlay
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_scheduler_no_repeat_cooldowns_and_deterministic_seed(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig()
    pm = PersonalityManager(cfg)
    me = MoodEngine()
    em = EnergyManager(85.0)
    sched = BehaviourScheduler(bcfg, pm, me, em, rng=random.Random(42))

    ctx = SchedulerContext(now_dt=datetime(2026, 12, 10, 10, 0))
    prev_name = None
    for i in range(25):
        beh, dur = sched.select_next(ctx, now_monotonic=100.0 + i * 5.0)
        assert beh.name != prev_name
        assert dur > 0
        prev_name = beh.name

    assert len(sched.get_cooldowns(now_monotonic=100.0)) > 0


def test_scheduler_personality_energy_time_and_focus(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig()
    pm = PersonalityManager(cfg)
    me = MoodEngine()
    em = EnergyManager(85.0)
    sched = BehaviourScheduler(bcfg, pm, me, em, rng=random.Random(7))

    morning = datetime(2026, 12, 10, 9, 0)
    night = datetime(2026, 12, 10, 23, 30)

    # Playful vs Lazy weight differences
    pm.set_personality(PersonalityType.PLAYFUL)
    w_playful = sched.compute_weights(SchedulerContext(now_dt=morning), now_monotonic=100.0)
    pm.set_personality(PersonalityType.LAZY)
    w_lazy = sched.compute_weights(SchedulerContext(now_dt=morning), now_monotonic=100.0)
    assert w_playful["chase_insect"] > w_lazy["chase_insect"]
    assert w_lazy["sit_quietly"] > w_playful["sit_quietly"]

    # Low energy boosts resting over playing
    pm.set_personality(PersonalityType.FRIENDLY)
    em.adjust(-65.0)  # drops to ~20 (very_low)
    w_tired = sched.compute_weights(SchedulerContext(now_dt=night), now_monotonic=100.0)
    assert w_tired["sit_quietly"] > w_tired.get("chase_insect", 0.0)

    # Focus mode suppresses playing and exploring
    w_focus = sched.compute_weights(SchedulerContext(is_focusing=True, now_dt=morning), now_monotonic=100.0)
    assert "chase_insect" not in w_focus
    assert "roam_desktop" not in w_focus
    assert "sit_quietly" in w_focus

    # Cursor games disabled -> no watch_cursor
    w_nocursor = sched.compute_weights(SchedulerContext(cursor_games_enabled=False, now_dt=morning), now_monotonic=100.0)
    assert "watch_cursor" not in w_nocursor


def test_energy_tier_changed_signal() -> None:
    _ensure_qapp()
    em = EnergyManager(initial_energy=80.0)
    tiers: list[str] = []
    em.energy_tier_changed.connect(tiers.append)
    em.adjust(-40.0)  # 40 -> low (<45)
    em.adjust(-20.0)  # 20 -> very_low (<25)
    assert "low" in tiers
    assert "very_low" in tiers


def test_environment_monitor_lock_unlock_fullscreen_and_presence(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig(fullscreen_debounce_count=2, user_away_threshold_s=100.0)
    bus = EventBus()

    mock_idle = MagicMock()
    mock_idle.is_foreground_fullscreen.return_value = True
    mock_idle.get_idle_seconds.return_value = 150.0

    env = EnvironmentMonitor(cfg, bcfg, bus, idle_detector=mock_idle)

    # Lock / unlock
    env.handle_session_change(WTS_SESSION_LOCK)
    assert env.is_locked is True
    env.handle_session_change(WTS_SESSION_UNLOCK)
    assert env.is_locked is False

    # Fullscreen debounce requires 2 consecutive polls
    env.poll_once()
    assert env.is_fullscreen is False
    env.poll_once()
    assert env.is_fullscreen is True
    assert env.is_away is True

    # Monitor change event
    env._on_display_changed()
    kinds = [ev.kind for ev in iter(lambda: bus.pop_next(), None)]
    assert "WORKSTATION_LOCKED" in kinds
    assert "WORKSTATION_UNLOCKED" in kinds
    assert "FULLSCREEN_ENTERED" in kinds
    assert "USER_AWAY" in kinds
    assert "MONITOR_CONFIGURATION_CHANGED" in kinds
    env.stop()


def test_spatial_memory_negative_coords_disconnected_monitor_and_reset(tmp_path: Path) -> None:
    smem = SpatialMemory(tmp_path / "spatial.json", cell_size_px=100, favourite_threshold=3)
    left_monitor = QRect(-1920, 0, 1920, 1040)
    primary_monitor = QRect(0, 0, 1920, 1040)

    # Visit spot on left (negative-coordinate) monitor 3 times -> becomes favourite
    neg_pt = QPoint(-800, 500)
    for _ in range(3):
        smem.record_visit(neg_pt, kind="rest")
    smem.save()

    reloaded = SpatialMemory(tmp_path / "spatial.json", cell_size_px=100, favourite_threshold=3)
    assert len(reloaded.get_favourites(kind="rest")) == 1

    # If left monitor disconnects, ensure_accessible recovers cat onto primary_monitor without stranding
    recovered = SpatialMemory.ensure_accessible(neg_pt, QSize(128, 146), [primary_monitor])
    assert primary_monitor.contains(recovered)

    # pick_favourite_spot ignores favourites on disconnected monitor
    assert reloaded.pick_favourite_spot([primary_monitor], QSize(128, 146)) is None
    # Works when left monitor is present
    reloaded._data["recent_cells"] = []
    assert reloaded.pick_favourite_spot([left_monitor, primary_monitor], QSize(128, 146)) is not None

    reloaded.reset()
    assert reloaded.get_favourites() == []


def test_adaptive_preferences_persist_disable_and_reset(tmp_path: Path) -> None:
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig()
    ap = AdaptivePreferences(tmp_path / "adaptive.json", cfg, bcfg)

    ap.record_dialogue_dismissed()
    ap.record_pet()
    assert ap.dialogue_multiplier < 1.0
    assert ap.playful_multiplier > 1.0
    ap.save()

    reloaded = AdaptivePreferences(tmp_path / "adaptive.json", cfg, bcfg)
    assert reloaded.dialogue_multiplier < 1.0

    # Disabling returns neutral 1.0
    cfg.set("features", "adaptive_learning_enabled", False)
    assert reloaded.dialogue_multiplier == 1.0
    assert reloaded.playful_multiplier == 1.0

    cfg.set("features", "adaptive_learning_enabled", True)
    reloaded.reset()
    assert reloaded.dialogue_multiplier == 1.0
    assert reloaded.playful_multiplier == 1.0


def test_movement_physics_acceleration_jump_and_stop() -> None:
    bcfg = BehaviorConfig(anticipation_ms=50, overshoot_ms=50)
    phys = MovementPhysics(bcfg, rng=random.Random(1))
    assert phys.is_active is False

    phys.start_move(QPoint(0, 0), QPoint(120, 0), max_speed=8.0, with_anticipation=True, with_jump=True, now_monotonic=10.0)
    assert phys.is_active is True

    # Anticipation frame
    out0 = phys.step(now_monotonic=10.01)
    assert out0.squash_y < 0

    # Advance until finished
    saw_jump = False
    t = 10.06
    for _ in range(80):
        out = phys.step(now_monotonic=t)
        if out.jump_offset_y < -1.0:
            saw_jump = True
        if out.finished:
            break
        t += 0.016

    assert saw_jump is True
    assert phys.is_active is False


def test_debug_overlay_extended_details_and_manual_trigger() -> None:
    _ensure_qapp()
    dbg = DebugOverlay()
    triggered: list[str] = []
    dbg.trigger_behaviour_requested.connect(triggered.append)
    dbg.update_details({
        "mode": "roam",
        "state": "walking",
        "priority": 15,
        "mood": "playful",
        "personality": "playful",
        "behaviour": "chase_insect",
        "energy": 76.5,
        "speed": 7.2,
        "target": "(400, 300)",
        "monitor": "\\\\.\\DISPLAY1",
        "env": "NORMAL",
    })
    assert "chase_insect" in dbg._label.text()
    assert "76.5" in dbg._label.text()
    dbg.trigger_behaviour_requested.emit("groom_paws")
    assert triggered == ["groom_paws"]
    dbg.close()
