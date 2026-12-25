"""Toggleable floating debug overlay showing full FSM, autonomous life, and EventBus telemetry."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class DebugOverlay(QWidget):
    """Lightweight non-focus-stealing diagnostic panel (disabled by default)."""

    trigger_behaviour_requested = Signal(str)
    trigger_test_event_requested = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._mode = "idle"
        self._state = "idle"
        self._priority = 0
        self._queue_items: list[str] = []
        self._details: dict[str, Any] = {
            "mood": "happy",
            "personality": "friendly",
            "behaviour": "none",
            "energy": 80.0,
            "speed": 0.0,
            "target": "none",
            "monitor": "primary",
            "cooldowns": {},
            "env": "NORMAL",
            "weights": {},
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(6)

        self._label = QLabel("", self)
        self._label.setFont(QFont("Consolas", 8))
        self._label.setStyleSheet("color: #EAF2F8; background: transparent;")
        layout.addWidget(self._label)

        # Optional manual behaviour trigger row for testing
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        for lbl, beh_name in (
            ("Groom", "groom_paws"),
            ("Play", "playful_jump"),
            ("Explore", "roam_desktop"),
            ("Rest", "sit_quietly"),
            ("Observe", "look_around"),
        ):
            btn = QPushButton(lbl, self)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setStyleSheet(
                "QPushButton { background: #2E4053; color: #F4A261; border: 1px solid #F4A261; "
                "padding: 2px 5px; font-family: Consolas; font-size: 7pt; }"
                "QPushButton:hover { background: #34495E; }"
            )
            btn.clicked.connect(lambda _c=False, b=beh_name: self.trigger_behaviour_requested.emit(b))
            btn_row.addWidget(btn)
        layout.addLayout(btn_row)

        # Test event triggers for verifying notification/event/battery pipeline
        ev_row = QHBoxLayout()
        ev_row.setSpacing(3)
        for lbl, ev_name in (
            ("Notif", "notification"),
            ("TabClose", "tab_closed"),
            ("Click", "click"),
            ("Copy", "copy"),
            ("Paste", "paste"),
            ("PlugIn", "plug_in"),
            ("PlugOut", "plug_out"),
            ("BatStep", "battery_step"),
        ):
            btn = QPushButton(lbl, self)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setStyleSheet(
                "QPushButton { background: #1B4F72; color: #EAF2F8; border: 1px solid #85C1E9; "
                "padding: 2px 4px; font-family: Consolas; font-size: 7pt; }"
                "QPushButton:hover { background: #21618C; }"
            )
            btn.clicked.connect(lambda _c=False, e=ev_name: self.trigger_test_event_requested.emit(e))
            ev_row.addWidget(btn)
        layout.addLayout(ev_row)

        self.move(16, 16)
        self._refresh()

    def update_fsm(self, mode: str, state: str, priority: int) -> None:
        self._mode = mode
        self._state = state
        self._priority = priority
        self._refresh()

    def update_queue(self, items: list[str]) -> None:
        self._queue_items = list(items[:6])
        self._refresh()

    def update_details(self, details: dict[str, Any]) -> None:
        self._details.update(details)
        if "mode" in details:
            self._mode = str(details["mode"])
        if "state" in details:
            self._state = str(details["state"])
        if "priority" in details:
            self._priority = int(details["priority"])
        self._refresh()

    def _refresh(self) -> None:
        q_str = ", ".join(self._queue_items) if self._queue_items else "(empty)"
        cd_dict = self._details.get("cooldowns") or {}
        cd_str = ", ".join(f"{k}:{v}s" for k, v in list(cd_dict.items())[:4]) or "none"
        w_dict = self._details.get("weights") or {}
        w_str = ", ".join(f"{k}:{v}" for k, v in list(w_dict.items())[:4]) or "none"

        self._label.setText(
            f"FSM Mode    : {self._mode} | State: {self._state} (prio={self._priority})\n"
            f"Mood / Pers : {self._details.get('mood')} / {self._details.get('personality')}\n"
            f"Behaviour   : {self._details.get('behaviour')} | Energy: {self._details.get('energy')}\n"
            f"Speed/Target: {self._details.get('speed')} px/f -> {self._details.get('target')}\n"
            f"Monitor/Env : {self._details.get('monitor')} | {self._details.get('env')}\n"
            f"Cooldowns   : {cd_str}\n"
            f"Top Weights : {w_str}\n"
            f"Event Queue : {q_str}"
        )
        self.adjustSize()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setBrush(QColor(24, 28, 36, 228))
        painter.setPen(QPen(QColor(244, 162, 97, 255), 1))
        painter.drawRect(rect)
