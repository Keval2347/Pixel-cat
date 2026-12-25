"""Environmental awareness: Windows lock/unlock, debounced fullscreen, user presence, and displays."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import sys
import time
from typing import Optional

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from core.event_bus import EventBus, EventPriority
from core.idle_detector import IdleDetector
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.environment_monitor")

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0

WM_POWERBROADCAST = 0x0218
PBT_APMPOWERSTATUSCHANGE = 0x000A

_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_NOACTIVATE = 0x08000000
_GW_OWNER = 4
_DWMWA_CLOAKED = 14
_IGNORED_WINDOW_CLASSES = frozenset({
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow",
    "Progman",
    "WorkerW",
    "Windows.UI.Core.CoreWindow",
    "XamlExplorerHostIslandWindow",
    "TaskListThumbnailWnd",
})


class _SessionNativeFilter(QAbstractNativeEventFilter):
    """Listens for Win32 session lock/unlock and power status change messages."""

    def __init__(self, on_session_change, on_power_change=None) -> None:
        super().__init__()
        self._on_session_change = on_session_change
        self._on_power_change = on_power_change

    def nativeEventFilter(self, event_type, message):
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_WTSSESSION_CHANGE:
                    self._on_session_change(int(msg.wParam))
                elif msg.message == WM_POWERBROADCAST and int(msg.wParam) == PBT_APMPOWERSTATUSCHANGE:
                    if self._on_power_change is not None:
                        self._on_power_change()
            except Exception:
                pass
        return False, 0


class EnvironmentMonitor(QObject):
    """Detects workstation lock/unlock, fullscreen apps, user presence, and monitor changes."""

    workstation_locked = Signal()
    workstation_unlocked = Signal()
    fullscreen_changed = Signal(bool)
    presence_changed = Signal(bool)     # True = away
    monitors_changed = Signal()
    power_status_changed = Signal()

    def __init__(
        self,
        config: ConfigManager,
        behavior_config: BehaviorConfig,
        event_bus: EventBus,
        idle_detector: Optional[IdleDetector] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._bcfg = behavior_config
        self._bus = event_bus
        self._idle = idle_detector or IdleDetector()

        self._is_locked = False
        self._is_fullscreen = False
        self._fullscreen_streak = 0
        self._non_fullscreen_streak = 0
        self._is_away = False
        self._toast_was_visible = False
        self._registered_hwnd: Optional[int] = None
        self._native_filter: Optional[_SessionNativeFilter] = None
        self._own_pid = os.getpid()

        self._known_windows: dict[int, tuple[bool, bool]] = {}
        self._win_seeded = False
        self._last_fg_hwnd = 0
        self._last_fg_was_new_tab = False

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(500, self._bcfg.env_poll_ms))
        self._poll_timer.timeout.connect(self.poll_once)

        self._window_timer = QTimer(self)
        self._window_timer.setInterval(350)
        self._window_timer.timeout.connect(self.poll_windows)

        app = QGuiApplication.instance()
        if app is not None:
            app.screenAdded.connect(self._on_display_changed)
            app.screenRemoved.connect(self._on_display_changed)
            app.primaryScreenChanged.connect(self._on_display_changed)

    @property
    def is_locked(self) -> bool:
        return self._is_locked

    @property
    def is_fullscreen(self) -> bool:
        return self._is_fullscreen

    @property
    def is_away(self) -> bool:
        return self._is_away

    def status_summary(self) -> str:
        parts = []
        if self._is_locked:
            parts.append("LOCKED")
        if self._is_fullscreen:
            parts.append("FULLSCREEN")
        if self._is_away:
            parts.append("AWAY")
        return ", ".join(parts) if parts else "NORMAL"

    def register_hwnd(self, hwnd: int) -> bool:
        """Register a top-level HWND for Win32 session lock/unlock & power notifications."""
        if sys.platform != "win32":
            return False
        app = QApplication.instance()
        if app is not None and self._native_filter is None:
            self._native_filter = _SessionNativeFilter(
                self.handle_session_change,
                self.power_status_changed.emit,
            )
            app.installNativeEventFilter(self._native_filter)
        if not hwnd:
            return False
        try:
            ok = bool(ctypes.windll.wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(hwnd), NOTIFY_FOR_THIS_SESSION))
            if ok:
                self._registered_hwnd = hwnd
                return True
        except Exception as exc:
            logger.debug("WTSRegisterSessionNotification unavailable: %s", exc)
        return False

    def start(self, hwnd: Optional[int] = None) -> None:
        if hwnd:
            self.register_hwnd(hwnd)
        self._poll_timer.setInterval(max(500, self._bcfg.env_poll_ms))
        self._poll_timer.start()
        if sys.platform == "win32":
            self.poll_windows()
            self._window_timer.start()

    def stop(self) -> None:
        self._poll_timer.stop()
        self._window_timer.stop()
        if sys.platform == "win32" and self._registered_hwnd:
            try:
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(wintypes.HWND(self._registered_hwnd))
            except Exception:
                pass
            self._registered_hwnd = None
        if self._native_filter is not None:
            app = QApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self._native_filter)
            self._native_filter = None

    def handle_session_change(self, event_code: int) -> None:
        """Process Win32 session lock/unlock events (also callable from tests)."""
        if not self._config.get("environment", "lock_sleep_enabled", True):
            return
        if event_code == WTS_SESSION_LOCK and not self._is_locked:
            self._is_locked = True
            self._bus.publish("WORKSTATION_LOCKED", {}, priority=EventPriority.IMPORTANT)
            self.workstation_locked.emit()
        elif event_code == WTS_SESSION_UNLOCK and self._is_locked:
            self._is_locked = False
            self._bus.publish("WORKSTATION_UNLOCKED", {}, priority=EventPriority.IMPORTANT)
            self.workstation_unlocked.emit()

    def poll_once(self) -> None:
        """Check debounced fullscreen state and user presence."""
        # Fullscreen check with debounce
        if self._config.get("environment", "respect_fullscreen", True):
            fs_now = self._idle.is_foreground_fullscreen()
            needed = max(1, self._bcfg.fullscreen_debounce_count)
            if fs_now:
                self._fullscreen_streak += 1
                self._non_fullscreen_streak = 0
                if not self._is_fullscreen and self._fullscreen_streak >= needed:
                    self._is_fullscreen = True
                    self._bus.publish("FULLSCREEN_ENTERED", {}, priority=EventPriority.NORMAL, cooldown_s=2.0)
                    self.fullscreen_changed.emit(True)
            else:
                self._non_fullscreen_streak += 1
                self._fullscreen_streak = 0
                if self._is_fullscreen and self._non_fullscreen_streak >= needed:
                    self._is_fullscreen = False
                    self._bus.publish("FULLSCREEN_EXITED", {}, priority=EventPriority.NORMAL, cooldown_s=2.0)
                    self.fullscreen_changed.emit(False)

        # User presence check
        idle_s = self._idle.get_idle_seconds()
        away_now = idle_s >= self._bcfg.user_away_threshold_s
        if away_now and not self._is_away:
            self._is_away = True
            self._bus.publish("USER_AWAY", {"idle_s": idle_s}, priority=EventPriority.LOW, cooldown_s=10.0)
            self.presence_changed.emit(True)
        elif not away_now and self._is_away:
            self._is_away = False
            self._bus.publish("USER_RETURNED", {"idle_s": idle_s}, priority=EventPriority.NORMAL, cooldown_s=5.0)
            self.presence_changed.emit(False)

        # Lightweight OS toast notification window presence check (reads no content)
        toast_now = self._is_toast_notification_visible()
        if toast_now and not self._toast_was_visible:
            self._bus.publish(
                "notification",
                {"source": "os_toast"},
                priority=EventPriority.NORMAL,
                cooldown_s=self._bcfg.event_notification_cooldown_s,
            )
        self._toast_was_visible = toast_now

    def _is_toast_notification_visible(self) -> bool:
        """Detect visible Windows 10/11 toast window ('New notification') without reading content."""
        if sys.platform != "win32":
            return False
        try:
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW("Windows.UI.Core.CoreWindow", "New notification")
            if hwnd and user32.IsWindowVisible(hwnd):
                return True
        except Exception:
            pass
        return False

    def _on_display_changed(self, *_args) -> None:
        self._bus.publish(
            "MONITOR_CONFIGURATION_CHANGED",
            {},
            priority=EventPriority.IMPORTANT,
            cooldown_s=1.0,
        )
        self.monitors_changed.emit()

    # ------------------------------------------------------------------
    # Window / Tab Lifecycle Awareness (Open, Close, Min, Max, Restore)
    # ------------------------------------------------------------------
    def _is_cloaked(self, hwnd: int) -> bool:
        try:
            cloaked = wintypes.DWORD(0)
            hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                wintypes.DWORD(_DWMWA_CLOAKED),
                ctypes.byref(cloaked),
                ctypes.sizeof(cloaked),
            )
            return hr == 0 and bool(cloaked.value)
        except Exception:
            return False

    def _snapshot_user_windows(self) -> tuple[dict[int, tuple[bool, bool]], int, bool]:
        """Enumerate visible/minimized top-level user app windows + foreground tab hint."""
        if sys.platform != "win32":
            return {}, 0, False

        user32 = ctypes.windll.user32
        shell = user32.GetShellWindow()
        desktop = user32.GetDesktopWindow()
        windows: dict[int, tuple[bool, bool]] = {}

        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd: int, _lparam: int) -> bool:
            if not hwnd or hwnd in (shell, desktop):
                return True
            if not user32.IsWindowVisible(hwnd):
                return True
            if user32.GetWindow(hwnd, _GW_OWNER):
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) == self._own_pid:
                return True
            ex_style = int(user32.GetWindowLongW(hwnd, _GWL_EXSTYLE))
            if ex_style & (_WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE):
                return True

            cls_buf = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls_buf, 64)
            if cls_buf.value in _IGNORED_WINDOW_CLASSES:
                return True

            is_iconic = bool(user32.IsIconic(hwnd))
            is_zoomed = bool(user32.IsZoomed(hwnd))
            if not is_iconic:
                rc = wintypes.RECT()
                if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
                    return True
                if (rc.right - rc.left) < 160 or (rc.bottom - rc.top) < 120:
                    return True
                if self._is_cloaked(hwnd):
                    return True

            windows[int(hwnd)] = (is_zoomed, is_iconic)
            return True

        try:
            user32.EnumWindows(EnumProc(_cb), 0)
            fg_hwnd = int(user32.GetForegroundWindow() or 0)
            fg_is_new_tab = False
            if fg_hwnd and fg_hwnd in windows:
                length = int(user32.GetWindowTextLengthW(fg_hwnd))
                if length > 0:
                    buf = ctypes.create_unicode_buffer(min(128, length + 1))
                    user32.GetWindowTextW(fg_hwnd, buf, len(buf))
                    low = buf.value.lower()
                    fg_is_new_tab = ("new tab" in low) or ("start page" in low)
            return windows, fg_hwnd, fg_is_new_tab
        except Exception:
            return {}, 0, False

    def poll_windows(self) -> None:
        windows, fg_hwnd, fg_is_new_tab = self._snapshot_user_windows()
        if windows:
            self.process_window_snapshot(windows, fg_hwnd=fg_hwnd, fg_is_new_tab=fg_is_new_tab)

    def process_window_snapshot(
        self,
        windows: dict[int, tuple[bool, bool]],
        fg_hwnd: int = 0,
        fg_is_new_tab: bool = False,
        now_monotonic: Optional[float] = None,
    ) -> list[str]:
        """Compare window snapshot against baseline and emit genuine lifecycle events."""
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        if not self._win_seeded:
            self._known_windows = dict(windows)
            self._last_fg_hwnd = fg_hwnd
            self._last_fg_was_new_tab = fg_is_new_tab
            self._win_seeded = True
            return []

        emitted: list[str] = []
        cooldown = float(self._bcfg.event_window_cooldown_s)

        # 1. State changes on already-known windows (min, max, restore)
        for hwnd, (now_zoomed, now_iconic) in windows.items():
            if hwnd not in self._known_windows:
                continue
            prev_zoomed, prev_iconic = self._known_windows[hwnd]
            if not prev_iconic and now_iconic:
                emitted.append("window_minimized")
                self._bus.publish("window_minimized", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)
                break
            if prev_iconic and not now_iconic:
                emitted.append("window_restored")
                self._bus.publish("window_restored", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)
                break
            if not prev_zoomed and now_zoomed:
                emitted.append("window_maximized")
                self._bus.publish("window_maximized", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)
                break
            if prev_zoomed and not now_zoomed and not now_iconic:
                emitted.append("window_restored")
                self._bus.publish("window_restored", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)
                break

        # 2. Newly opened real user window
        opened = [h for h in windows if h not in self._known_windows]
        if opened:
            emitted.append("window_opened")
            self._bus.publish("window_opened", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)

        # 3. Closed real user window
        closed = [h for h in self._known_windows if h not in windows]
        if closed and not emitted:
            emitted.append("window_closed")
            self._bus.publish("window_closed", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)

        # 4. New browser/editor tab opened inside existing foreground window
        if (
            not emitted
            and fg_hwnd != 0
            and fg_hwnd == self._last_fg_hwnd
            and fg_is_new_tab
            and not self._last_fg_was_new_tab
        ):
            emitted.append("tab_opened")
            self._bus.publish("tab_opened", {}, priority=EventPriority.NORMAL, cooldown_s=cooldown, now_monotonic=now)

        self._known_windows = dict(windows)
        self._last_fg_hwnd = fg_hwnd
        self._last_fg_was_new_tab = fg_is_new_tab
        return emitted
