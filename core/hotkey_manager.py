"""Privacy-preserving Windows global hotkey listener using RegisterHotKey (no keylogging)."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Optional

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal
from PySide6.QtWidgets import QApplication

if sys.platform == "win32":
    from ctypes import wintypes
else:  # pragma: no cover - non-Windows safety
    wintypes = None  # type: ignore[assignment]

logger = logging.getLogger("pixel_cat.hotkey")

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_SPECIAL_VK: dict[str, int] = {
    "SPACE": 0x20,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "TAB": 0x09,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PAGEUP": 0x21,
    "PGDOWN": 0x22,
    "PAGEDOWN": 0x22,
    "LEFT": 0x25,
    "UP": 0x26,
    "RIGHT": 0x27,
    "DOWN": 0x28,
}
for _i in range(1, 13):
    _SPECIAL_VK[f"F{_i}"] = 0x70 + (_i - 1)


def parse_shortcut_string(shortcut: str) -> Optional[tuple[int, int]]:
    """Parse Qt-style shortcut like 'Ctrl+Shift+Space' into `(win32_mods, vk_code)`."""
    clean = (shortcut or "").strip()
    if not clean:
        return None
    parts = [p.strip() for p in clean.split("+") if p.strip()]
    if not parts:
        return None

    mods = 0
    vk: Optional[int] = None
    for idx, part in enumerate(parts):
        up = part.upper()
        if idx < len(parts) - 1:
            if up in ("CTRL", "CONTROL"):
                mods |= MOD_CONTROL
            elif up == "SHIFT":
                mods |= MOD_SHIFT
            elif up == "ALT":
                mods |= MOD_ALT
            elif up in ("META", "WIN", "SUPER"):
                mods |= MOD_WIN
            else:
                return None
        else:
            if up in _SPECIAL_VK:
                vk = _SPECIAL_VK[up]
            elif len(up) == 1 and ("A" <= up <= "Z" or "0" <= up <= "9"):
                vk = ord(up)
            else:
                return None

    if vk is None:
        return None
    return mods, vk


class _HotkeyNativeFilter(QAbstractNativeEventFilter):
    def __init__(self, hotkey_id: int, on_trigger) -> None:
        super().__init__()
        self._hotkey_id = hotkey_id
        self._on_trigger = on_trigger

    def nativeEventFilter(self, event_type, message):
        if (
            sys.platform == "win32"
            and wintypes is not None
            and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG")
        ):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and int(msg.wParam) == self._hotkey_id:
                    self._on_trigger()
                    return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    """Registers a single customizable OS shortcut cleanly without reading any other keys."""

    activated = Signal()

    def __init__(self, hotkey_id: int = 1, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._hotkey_id = hotkey_id
        self._registered = False
        self._current_shortcut = ""
        self._filter: Optional[_HotkeyNativeFilter] = None

    @property
    def current_shortcut(self) -> str:
        return self._current_shortcut

    def register_hotkey(self, shortcut: str) -> bool:
        """Register (or re-register) the configured shortcut on Windows."""
        self.unregister()
        parsed = parse_shortcut_string(shortcut)
        if parsed is None:
            logger.warning("Unsupported hotkey syntax: %r", shortcut)
            return False

        self._current_shortcut = shortcut.strip()
        if sys.platform != "win32":
            return True

        app = QApplication.instance()
        if app is not None and self._filter is None:
            self._filter = _HotkeyNativeFilter(self._hotkey_id, self.activated.emit)
            app.installNativeEventFilter(self._filter)

        mods, vk = parsed
        try:
            ok = bool(ctypes.windll.user32.RegisterHotKey(None, self._hotkey_id, mods | MOD_NOREPEAT, vk))
            self._registered = ok
            if ok:
                logger.info("Registered global hotkey: %s", self._current_shortcut)
            else:
                logger.warning("RegisterHotKey failed (in use?): %s", self._current_shortcut)
            return ok
        except Exception as exc:
            logger.warning("RegisterHotKey error: %s", exc)
            return False

    def unregister(self) -> None:
        if sys.platform == "win32" and self._registered:
            try:
                ctypes.windll.user32.UnregisterHotKey(None, self._hotkey_id)
            except Exception:
                pass
            self._registered = False

    def stop(self) -> None:
        self.unregister()
        if self._filter is not None:
            app = QApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._filter)
            self._filter = None
