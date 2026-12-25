"""Global mouse activity monitor using pynput with movement throttling."""

from __future__ import annotations

import logging
import time
from typing import Optional

from PySide6.QtCore import QObject, Signal
from pynput import mouse

logger = logging.getLogger("pixel_cat.mouse_monitor")


class MouseMonitor(QObject):
    """Monitors global mouse movement (throttled) and clicks."""

    cursor_moved = Signal(int, int)       # (x, y) in global screen coordinates
    mouse_clicked = Signal(int, int, str) # (x, y, button_name)

    def __init__(
        self,
        move_throttle_ms: int = 120,
        min_move_distance_px: int = 16,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._throttle_s = max(0.05, move_throttle_ms / 1000.0)
        self._min_dist_sq = min_move_distance_px * min_move_distance_px
        self._last_move_time = 0.0
        self._last_pos: tuple[int, int] = (0, 0)
        self._listener: Optional[mouse.Listener] = None
        self._enabled = True

    def start(self) -> None:
        """Start the global mouse listener if enabled."""
        if not self._enabled or self._listener is not None:
            return
        try:
            self._listener = mouse.Listener(
                on_move=self._on_move,
                on_click=self._on_click,
            )
            self._listener.daemon = True
            self._listener.start()
            logger.info("Mouse monitor started.")
        except Exception as exc:
            logger.warning("Failed to start mouse monitor: %s", exc)
            self._listener = None

    def stop(self) -> None:
        """Stop the global mouse listener cleanly."""
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception as exc:
                logger.debug("Error stopping mouse listener: %s", exc)
            finally:
                self._listener = None
            logger.info("Mouse monitor stopped.")

    def set_enabled(self, enabled: bool) -> None:
        """Enable or disable mouse monitoring."""
        self._enabled = enabled
        if enabled:
            self.start()
        else:
            self.stop()

    def _on_move(self, x: int, y: int) -> None:
        if not self._enabled:
            return
        now = time.monotonic()
        if now - self._last_move_time < self._throttle_s:
            return
        dx = x - self._last_pos[0]
        dy = y - self._last_pos[1]
        if (dx * dx + dy * dy) < self._min_dist_sq:
            return
        self._last_move_time = now
        self._last_pos = (int(x), int(y))
        self.cursor_moved.emit(int(x), int(y))

    def _on_click(self, x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        if not self._enabled or not pressed:
            return
        btn_name = getattr(button, "name", "unknown")
        self.mouse_clicked.emit(int(x), int(y), str(btn_name))
