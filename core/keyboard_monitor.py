"""Privacy-preserving global keyboard activity monitor using pynput."""

from __future__ import annotations

from collections import deque
import logging
import time
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal
from pynput import keyboard

logger = logging.getLogger("pixel_cat.keyboard_monitor")

SPECIAL_KEY_MAP: dict[keyboard.Key, str] = {
    keyboard.Key.ctrl: "CTRL",
    keyboard.Key.ctrl_l: "CTRL",
    keyboard.Key.ctrl_r: "CTRL",
    keyboard.Key.shift: "SHIFT",
    keyboard.Key.shift_l: "SHIFT",
    keyboard.Key.shift_r: "SHIFT",
    keyboard.Key.alt: "ALT",
    keyboard.Key.alt_l: "ALT",
    keyboard.Key.alt_r: "ALT",
    keyboard.Key.alt_gr: "ALT",
    keyboard.Key.caps_lock: "CAPS",
    keyboard.Key.tab: "TAB",
    keyboard.Key.esc: "ESC",
    keyboard.Key.enter: "ENTER",
    keyboard.Key.backspace: "BACKSPACE",
    keyboard.Key.space: "SPACE",
    keyboard.Key.delete: "DELETE",
    keyboard.Key.home: "HOME",
    keyboard.Key.end: "END",
    keyboard.Key.up: "UP",
    keyboard.Key.down: "DOWN",
    keyboard.Key.left: "LEFT",
    keyboard.Key.right: "RIGHT",
    keyboard.Key.cmd: "WIN",
    keyboard.Key.cmd_l: "WIN",
    keyboard.Key.cmd_r: "WIN",
}


def classify_typing_speed(keys_per_sec: float) -> str:
    """Map rolling keypress rate to a typing speed tier."""
    if keys_per_sec < 1.5:
        return "very_slow"
    if keys_per_sec < 3.0:
        return "slow"
    if keys_per_sec < 5.0:
        return "moderate"
    if keys_per_sec < 7.5:
        return "fast"
    return "very_fast"


def resolve_key_label(key: object) -> str:
    """Return a supported special key label or 'GENERIC' without inspecting typed characters."""
    if isinstance(key, keyboard.Key):
        return SPECIAL_KEY_MAP.get(key, "GENERIC")
    return "GENERIC"


class KeyboardMonitor(QObject):
    """Monitors global keypress timestamps and special key categories without logging text."""

    key_activity = Signal(str, str)  # (key_label_or_GENERIC, speed_tier)
    shortcut_detected = Signal(str)  # ("copy" | "cut" | "paste" | "tab_closed" | "tab_opened" | "window_opened" | "window_closed")
    typing_stopped = Signal()
    _internal_keypress = Signal(str, str)
    _internal_shortcut = Signal(str)

    def __init__(
        self,
        rolling_window_seconds: float = 2.5,
        inactivity_timeout_seconds: float = 0.8,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._rolling_window = max(1.0, rolling_window_seconds)
        clamped_timeout = min(1.0, max(0.3, inactivity_timeout_seconds))
        self._inactivity_timeout_ms = int(clamped_timeout * 1000)
        self._timestamps: deque[float] = deque()
        self._listener: Optional[keyboard.Listener] = None
        self._enabled = True
        self._ctrl_held = False
        self._alt_held = False

        self._stop_timer = QTimer(self)
        self._stop_timer.setSingleShot(True)
        self._stop_timer.timeout.connect(self._on_inactivity_timeout)

        # Route pynput thread events to Qt main thread before touching QTimer
        self._internal_keypress.connect(self._handle_keypress_main_thread)
        self._internal_shortcut.connect(self.shortcut_detected.emit)

    def start(self) -> None:
        """Start the global keyboard listener if enabled and not already running."""
        if not self._enabled or self._listener is not None:
            return
        try:
            self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
            self._listener.daemon = True
            self._listener.start()
            logger.info("Keyboard monitor started.")
        except Exception as exc:
            logger.warning("Failed to start keyboard monitor: %s", exc)
            self._listener = None

    def stop(self) -> None:
        """Stop the global keyboard listener cleanly."""
        self._stop_timer.stop()
        self._timestamps.clear()
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception as exc:
                logger.debug("Error stopping keyboard listener: %s", exc)
            finally:
                self._listener = None
            logger.info("Keyboard monitor stopped.")

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable keyboard monitoring."""
        self._enabled = enabled
        if enabled:
            self.start()
        else:
            self.stop()

    def _on_press(self, key: object) -> None:
        """pynput callback (background thread). Never reads or stores character text."""
        if not self._enabled:
            return
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            self._ctrl_held = True
        elif key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            self._alt_held = True
        elif self._alt_held and key == keyboard.Key.f4:
            self._internal_shortcut.emit("window_closed")
            return
        elif self._ctrl_held:
            # Map only standard navigation/clipboard shortcuts without storing characters.
            vk = getattr(key, "vk", None)
            ch = getattr(key, "char", None)
            if vk == 0x43 or ch == "\x03":
                self._internal_shortcut.emit("copy")
                return
            if vk == 0x58 or ch == "\x18":
                self._internal_shortcut.emit("cut")
                return
            if vk == 0x56 or ch == "\x16":
                self._internal_shortcut.emit("paste")
                return
            if vk == 0x54 or ch == "\x14":
                self._internal_shortcut.emit("tab_opened")
                return
            if vk == 0x4E or ch == "\x0E":
                self._internal_shortcut.emit("window_opened")
                return
            if vk == 0x57 or ch == "\x17" or key == keyboard.Key.f4:
                self._internal_shortcut.emit("tab_closed")
                return

        now = time.monotonic()
        self._timestamps.append(now)
        cutoff = now - self._rolling_window
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()

        rate = len(self._timestamps) / self._rolling_window
        tier = classify_typing_speed(rate)
        label = resolve_key_label(key)
        self._internal_keypress.emit(label, tier)

    def _on_release(self, key: object) -> None:
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            self._ctrl_held = False
        elif key in (keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr):
            self._alt_held = False

    def _handle_keypress_main_thread(self, label: str, tier: str) -> None:
        if not self._enabled:
            return
        self._stop_timer.start(self._inactivity_timeout_ms)
        self.key_activity.emit(label, tier)

    def _on_inactivity_timeout(self) -> None:
        self._timestamps.clear()
        self.typing_stopped.emit()
