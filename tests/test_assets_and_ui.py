"""Tests for sprite assets, AnimationController, and PetWindow."""

from pathlib import Path
from PySide6.QtWidgets import QApplication

from core.state_machine import CatState, CatStateMachine
from ui.animation_controller import AnimationController
from ui.pet_window import PetWindow
from utils.config_manager import ConfigManager


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_animation_controller_loads_all_states() -> None:
    _ensure_qapp()
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    ctrl = AnimationController(assets_dir)
    for state in CatState:
        ctrl.set_state(state.value)
        assert not ctrl.current_pixmap().isNull()
    ctrl.stop()


def test_animation_controller_missing_assets_fallback(tmp_path: Path) -> None:
    _ensure_qapp()
    ctrl = AnimationController(tmp_path)
    assert not ctrl.current_pixmap().isNull()
    ctrl.stop()


def test_pet_window_initializes_transparent(tmp_path: Path) -> None:
    _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    ctrl = AnimationController(assets_dir)
    win = PetWindow(cfg, sm, ctrl)
    assert win.width() == 128
    assert win.height() == 146
    ctrl.stop()
    win.close()


def test_pet_window_clamps_within_available_geometry(tmp_path: Path) -> None:
    app = _ensure_qapp()
    cfg = ConfigManager(tmp_path / "settings.json")
    sm = CatStateMachine()
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    ctrl = AnimationController(assets_dir)
    win = PetWindow(cfg, sm, ctrl)

    avail = app.primaryScreen().availableGeometry()
    clamped = win.clamp_to_available_bounds(win.pos().__class__(avail.right() + 500, avail.bottom() + 500))
    assert clamped.x() <= avail.right() - win.width() + 1
    assert clamped.y() <= avail.bottom() - win.height() + 1

    clamped_top = win.clamp_to_available_bounds(win.pos().__class__(avail.left() - 500, avail.top() - 500))
    assert clamped_top.x() >= avail.left()
    assert clamped_top.y() >= avail.top()

    ctrl.stop()
    win.close()


def test_speech_bubble_follows_anchor_when_moved() -> None:
    from PySide6.QtCore import QRect
    from ui.speech_bubble import SpeechBubble

    _ensure_qapp()
    bubble = SpeechBubble()
    bubble.show_message("Hello!", QRect(200, 300, 128, 146), duration_ms=3000)
    pos_before = bubble.pos()

    bubble.follow_anchor(QRect(500, 350, 128, 146))
    pos_after = bubble.pos()
    assert pos_after != pos_before
    assert pos_after.x() > pos_before.x()
    bubble.close()
