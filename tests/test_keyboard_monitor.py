"""Tests for keyboard monitor privacy and special key mapping."""

from pynput import keyboard
from core.keyboard_monitor import KeyboardMonitor, classify_typing_speed, resolve_key_label


def test_typing_timeout_clamped_under_one_second() -> None:
    km = KeyboardMonitor(inactivity_timeout_seconds=5.0)
    assert km._inactivity_timeout_ms <= 1000
    km_default = KeyboardMonitor()
    assert km_default._inactivity_timeout_ms == 800


def test_ordinary_keys_never_expose_characters() -> None:
    secret_key = keyboard.KeyCode.from_char("p")
    assert resolve_key_label(secret_key) == "GENERIC"


def test_special_keys_mapped() -> None:
    assert resolve_key_label(keyboard.Key.ctrl_l) == "CTRL"
    assert resolve_key_label(keyboard.Key.shift_r) == "SHIFT"
    assert resolve_key_label(keyboard.Key.enter) == "ENTER"
    assert resolve_key_label(keyboard.Key.space) == "SPACE"
    assert resolve_key_label(keyboard.Key.esc) == "ESC"
    assert resolve_key_label(keyboard.Key.cmd) == "WIN"


def test_typing_speed_tiers() -> None:
    assert classify_typing_speed(0.5) == "very_slow"
    assert classify_typing_speed(2.0) == "slow"
    assert classify_typing_speed(4.0) == "moderate"
    assert classify_typing_speed(6.0) == "fast"
    assert classify_typing_speed(9.0) == "very_fast"
