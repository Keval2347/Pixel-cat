"""Windows system idle detection and fullscreen check using ctypes."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys

logger = logging.getLogger("pixel_cat.idle_detector")


class LASTINPUTINFO(ctypes.Structure):
    """Win32 LASTINPUTINFO structure."""

    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


class IdleDetector:
    """Queries Windows GetLastInputInfo for accurate system idle duration."""

    def __init__(self) -> None:
        self._is_windows = sys.platform == "win32"

    def get_idle_seconds(self) -> float:
        """Return seconds since the last user input event across the OS."""
        if not self._is_windows:
            return 0.0

        try:
            lii = LASTINPUTINFO()
            lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
                return 0.0
            tick_now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
            elapsed_ms = (tick_now - lii.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
        except Exception as exc:
            logger.debug("GetLastInputInfo failed: %s", exc)
            return 0.0

    def is_foreground_fullscreen(self) -> bool:
        """Best-effort check if the active foreground window covers an entire monitor."""
        if not self._is_windows:
            return False

        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return False

            # Ignore desktop / shell windows
            shell_hwnd = user32.GetShellWindow()
            desktop_hwnd = user32.GetDesktopWindow()
            if hwnd in (shell_hwnd, desktop_hwnd):
                return False

            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return False

            monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
            if not monitor:
                return False

            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]

            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if not user32.GetMonitorInfoW(monitor, ctypes.byref(mi)):
                return False

            m = mi.rcMonitor
            return (
                rect.left <= m.left
                and rect.top <= m.top
                and rect.right >= m.right
                and rect.bottom >= m.bottom
            )
        except Exception:
            return False
