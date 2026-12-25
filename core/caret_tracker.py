"""Windows caret, active window, and visible window-top tracking via Win32 ctypes."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
from typing import Optional

from PySide6.QtCore import QPoint, QRect


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


class CaretTracker:
    """Locates the active caret/textbox and foreground window geometry on Windows."""

    def __init__(self) -> None:
        self._is_windows = sys.platform == "win32"

    def get_caret_rect(self) -> Optional[QRect]:
        """Return global screen QRect of the active Win32 caret, or None if unavailable."""
        if not self._is_windows:
            return None
        try:
            user32 = ctypes.windll.user32
            fg_hwnd = user32.GetForegroundWindow()
            if not fg_hwnd:
                return None

            tid = user32.GetWindowThreadProcessId(fg_hwnd, None)
            if not tid:
                return None

            gti = GUITHREADINFO()
            gti.cbSize = ctypes.sizeof(GUITHREADINFO)
            if not user32.GetGUIThreadInfo(tid, ctypes.byref(gti)):
                return None

            target_hwnd = gti.hwndCaret or gti.hwndFocus
            rc = gti.rcCaret
            if target_hwnd and (rc.right > rc.left or rc.bottom > rc.top):
                pt = wintypes.POINT(rc.left, rc.top)
                if user32.ClientToScreen(target_hwnd, ctypes.byref(pt)):
                    w = max(2, rc.right - rc.left)
                    h = max(14, rc.bottom - rc.top)
                    return QRect(pt.x, pt.y, w, h)

            # Fallback to focused control rect if caret rect isn't populated
            if gti.hwndFocus:
                win_rc = wintypes.RECT()
                if user32.GetWindowRect(gti.hwndFocus, ctypes.byref(win_rc)):
                    return QRect(
                        win_rc.left,
                        win_rc.top,
                        max(20, win_rc.right - win_rc.left),
                        max(20, win_rc.bottom - win_rc.top),
                    )
        except Exception:
            return None
        return None

    def get_active_window_rect(self) -> Optional[QRect]:
        """Return global screen QRect of the foreground window, or None."""
        if not self._is_windows:
            return None
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return None
            shell = user32.GetShellWindow()
            desktop = user32.GetDesktopWindow()
            if hwnd in (shell, desktop):
                return None
            rc = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                w = rc.right - rc.left
                h = rc.bottom - rc.top
                if w > 80 and h > 80:
                    return QRect(rc.left, rc.top, w, h)
        except Exception:
            return None
        return None

    def get_foreground_title(self) -> str:
        """Return foreground window title (used only for tab-close/title-change detection, never logged)."""
        if not self._is_windows:
            return ""
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ""
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value
        except Exception:
            return ""
