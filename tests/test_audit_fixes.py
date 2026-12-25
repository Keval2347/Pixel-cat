"""Integration audit tests: conflict matrix, concurrency, caret fallback, sleep/resume, natural follow, performance."""

from pathlib import Path
import threading
import time
from unittest.mock import patch
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from core.activity_monitor import ActivityMonitor, physical_to_logical
from core.event_bus import EventBus, EventPriority
from core.focus_manager import FocusManager
from core.state_machine import CatState, CatStateMachine, FSMMode, Priority
from core.system_monitor import SystemMonitor
from data.database import DatabaseManager
from ui.animation_controller import AnimationController
from ui.effects_controller import EffectsController
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_state_machine_conflict_matrix() -> None:
    sm = CatStateMachine()

    # Alert arrives while typing -> ALERT wins
    assert sm.request_state(CatState.TYPING, Priority.TYPING) is True
    assert sm.request_state(CatState.ALERT, Priority.ALERT) is True
    assert sm.mode == FSMMode.ALERT
    sm.end_state(CatState.ALERT)

    # Typing arrives while following cursor -> TYPE wins
    assert sm.request_state(CatState.WALKING, Priority.FOLLOW) is True
    assert sm.mode == FSMMode.FOLLOW
    assert sm.request_state(CatState.TYPING, Priority.TYPING) is True
    assert sm.mode == FSMMode.TYPE
    sm.end_state(CatState.TYPING)

    # Important alert occurs while sleeping -> ALERT wins
    assert sm.request_state(CatState.SLEEPING, Priority.SLEEP, force=True) is True
    assert sm.request_state(CatState.ALERT, Priority.ALERT) is True
    assert sm.mode == FSMMode.ALERT
    sm.reset_to_idle()

    # Petting cat during roaming -> AFFECTIONATE wins
    assert sm.request_state(CatState.WALKING, Priority.ROAM) is True
    assert sm.request_state(CatState.AFFECTIONATE, Priority.DIRECT_INTERACTION) is True
    assert sm.state == CatState.AFFECTIONATE


def test_event_bus_thread_safety_concurrent_publish() -> None:
    _ensure_qapp()
    bus = EventBus(max_queue_size=100)
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            for j in range(25):
                bus.publish(f"evt_{idx}_{j}", priority=EventPriority.NORMAL)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(bus.snapshot_queue()) == 100


def test_natural_cursor_follow_cooldown_and_fast_sweep(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    bcfg = BehaviorConfig(follow_trigger_radius_px=130, follow_stop_distance_px=60, follow_cooldown_s=45.0)
    sm = CatStateMachine()
    am = ActivityMonitor(cfg, sm, lambda: QRect(200, 200, 128, 146), behavior_config=bcfg)

    # Fast cursor sweep past cat should NOT trigger cursor following
    am._last_cursor_pos = None
    am._on_cursor_moved(100, 100)
    am._last_cursor_ts -= 0.01
    am._on_cursor_moved(300, 270)  # huge jump in 10ms -> very fast sweep
    assert am._motion_mode != "follow"

    # When in cooldown, cursor proximity must not trigger follow
    am._follow_cooldown_until = time.monotonic() + 40.0
    am._on_cursor_moved(260, 260)
    assert am._motion_mode != "follow"
    am.stop()


def test_caret_fallback_for_large_window_and_missing_caret(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    am = ActivityMonitor(cfg, sm, lambda: QRect(100, 100, 128, 146))

    # Case 1: Caret unavailable & window rect unavailable -> None (no crash)
    with patch.object(am._caret, "get_caret_rect", return_value=None), patch.object(
        am._caret, "get_active_window_rect", return_value=None
    ):
        assert am._compute_caret_cat_target() is None

    # Case 2: Large Electron/browser focus rect -> stays inside screen bounds
    with patch.object(am._caret, "get_caret_rect", return_value=QRect(50, 50, 900, 600)):
        target = am._compute_caret_cat_target()
        assert target is not None
        assert target.x() >= 0 and target.y() >= 0
    am.stop()


def test_sleep_pauses_background_timers_and_tail_idle_save(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    am = ActivityMonitor(cfg, sm, lambda: QRect(100, 100, 128, 146))
    am.start()
    assert am._wander_timer.isActive()
    assert am._event_timer.isActive()

    am._enter_sleep(300.0)
    assert not am._wander_timer.isActive()
    assert not am._blink_timer.isActive()
    assert not am._event_timer.isActive()

    am._wake_up()
    assert am._wander_timer.isActive()
    assert am._event_timer.isActive()
    am.stop()

    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    ec = EffectsController(assets_dir, cfg)
    assert not ec._tail_timer.isActive()
    ec.set_tail_active(True)
    assert ec._tail_timer.isActive()
    ec.set_tail_active(False)
    assert not ec._tail_timer.isActive()
    ec.stop()

    ac = AnimationController(assets_dir)
    emits: list[int] = []
    ac.frame_updated.connect(lambda: emits.append(1))
    ac.set_physics(0.5, 0.1, 0.0)
    ac.set_physics(0.5, 0.1, 0.0)  # identical -> no extra repaint
    assert len(emits) == 1
    ac.stop()


def test_focus_sleep_resume_reconciliation_and_extend(tmp_path: Path) -> None:
    _ensure_qapp()
    db = DatabaseManager(tmp_path / "test.db")
    cfg = ConfigManager(tmp_path / "settings.json")
    fm = FocusManager(db, cfg)

    fm.start("focus")
    rem_before = fm.remaining_seconds()
    fm.extend_minutes(5)
    assert fm.remaining_seconds() >= rem_before + 295

    # Simulate Windows sleep/resume: wall clock jumped 120s ahead of monotonic
    fm._run_start_wall = time.time() - 130.0
    fm._run_start_mono = time.monotonic() - 2.0
    fm._on_tick()
    assert fm.elapsed_seconds() >= 125

    fm.reset()
    fm.stop()
    db.close()


def test_system_monitor_missing_sensors_graceful(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = SystemMonitor(cfg)
    with patch("psutil.sensors_battery", return_value=None), patch(
        "psutil.sensors_temperatures", side_effect=AttributeError("no sensors"), create=True
    ):
        snap = sm.poll_once(now_monotonic=100.0)
        assert snap["battery_percent"] is None
        assert snap["temperature_c"] == "Unavailable"


def test_physical_to_logical_returns_qpoint() -> None:
    _ensure_qapp()
    pt = physical_to_logical(100, 200)
    assert pt.x() >= 0 and pt.y() >= 0
