"""Lightweight retro speech bubble widget with persistent important-alert actions."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


PRIORITY_PALETTES: dict[str, dict[str, tuple[int, int, int, int] | str]] = {
    "low": {
        "bg": (240, 249, 255, 252),
        "border": (59, 130, 246, 255),
        "btn_bg": "#BFDBFE",
        "btn_hover": "#93C5FD",
    },
    "normal": {
        "bg": (255, 247, 230, 252),
        "border": (217, 119, 6, 255),
        "btn_bg": "#FDE68A",
        "btn_hover": "#FCD34D",
    },
    "high": {
        "bg": (255, 235, 230, 252),
        "border": (220, 38, 38, 255),
        "btn_bg": "#FCA5A5",
        "btn_hover": "#F87171",
    },
    "critical": {
        "bg": (254, 222, 222, 254),
        "border": (185, 28, 28, 255),
        "btn_bg": "#F87171",
        "btn_hover": "#EF4444",
    },
}


class SpeechBubble(QWidget):
    """Frameless, non-focus-stealing pixel-style speech bubble."""

    alert_acknowledged = Signal(str)  # alert_id
    alert_snoozed = Signal(str)       # alert_id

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

        self._active_alert_id: Optional[str] = None
        self._is_persistent = False
        self._priority_level = "normal"

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 14)
        layout.setSpacing(6)

        self._label = QLabel("", self)
        self._label.setWordWrap(True)
        self._label.setMaximumWidth(230)
        self._label.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self._label.setStyleSheet("color: #231F20; background: transparent;")
        layout.addWidget(self._label)

        self._btn_row = QWidget(self)
        btn_layout = QHBoxLayout(self._btn_row)
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_layout.setSpacing(6)
        self._btn_snooze = QPushButton("Snooze", self._btn_row)
        self._btn_ack = QPushButton("Got it", self._btn_row)
        for btn in (self._btn_snooze, self._btn_ack):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setStyleSheet(
                "QPushButton { background: #F4A261; color: #231F20; border: 1px solid #231F20; "
                "padding: 2px 6px; font-family: Consolas; font-size: 8pt; font-weight: bold; }"
                "QPushButton:hover { background: #E9C46A; }"
            )
        btn_layout.addWidget(self._btn_snooze)
        btn_layout.addWidget(self._btn_ack)
        self._btn_row.hide()
        layout.addWidget(self._btn_row)

        self._btn_snooze.clicked.connect(self._on_snooze)
        self._btn_ack.clicked.connect(self._on_ack)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def _position_near(self, anchor_rect: QRect) -> None:
        """Position the speech bubble above (or below if near top edge) `anchor_rect`."""
        x = anchor_rect.center().x() - (self.width() // 2)
        y = anchor_rect.top() - self.height() - 4

        screen = QGuiApplication.screenAt(anchor_rect.center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 8, min(x, avail.right() - self.width() - 8))
            if y < avail.top() + 8:
                y = anchor_rect.bottom() + 4

        self.move(QPoint(x, y))

    def follow_anchor(self, anchor_rect: QRect) -> None:
        """Reposition the bubble to follow the cat when visible."""
        if self.isVisible():
            self._position_near(anchor_rect)

    def show_message(self, text: str, anchor_rect: QRect, duration_ms: int = 5000) -> None:
        """Display transient `text` above `anchor_rect` without stealing focus."""
        if self._is_persistent and self.isVisible():
            return  # Do not let low-priority chatter overwrite an unacknowledged alert
        self._active_alert_id = None
        self._is_persistent = False
        self.setMinimumWidth(0)
        self._btn_row.hide()
        self._label.setText(text)
        self.adjustSize()
        self._position_near(anchor_rect)
        self.show()
        self.raise_()
        self._hide_timer.start(max(1500, duration_ms))

    def show_important_alert(
        self,
        alert_id: str,
        text: str,
        anchor_rect: QRect,
        priority_level: str = "high",
        ack_label: str = "Got it",
    ) -> None:
        """Display priority-colored persistent alert with Snooze and Done / Got it buttons."""
        self._hide_timer.stop()
        self._active_alert_id = alert_id
        self._is_persistent = True
        self._priority_level = priority_level if priority_level in PRIORITY_PALETTES else "high"
        pal = PRIORITY_PALETTES[self._priority_level]
        btn_style = (
            f"QPushButton {{ background: {pal['btn_bg']}; color: #231F20; border: 1px solid #231F20; "
            f"padding: 2px 8px; font-family: Consolas; font-size: 8pt; font-weight: bold; }}"
            f"QPushButton:hover {{ background: {pal['btn_hover']}; }}"
        )
        self._btn_snooze.setStyleSheet(btn_style)
        self._btn_ack.setStyleSheet(btn_style)
        self._btn_ack.setText(ack_label or "Got it")
        self._label.setText(text)
        self.setMinimumWidth(210)
        self._btn_row.show()
        self.adjustSize()
        self._position_near(anchor_rect)
        self.show()
        self.raise_()
        self.update()

    def _on_snooze(self) -> None:
        aid = self._active_alert_id
        self._is_persistent = False
        self._active_alert_id = None
        self._btn_row.hide()
        self.hide()
        if aid:
            self.alert_snoozed.emit(aid)

    def _on_ack(self) -> None:
        aid = self._active_alert_id
        self._is_persistent = False
        self._active_alert_id = None
        self._btn_row.hide()
        self.hide()
        if aid:
            self.alert_acknowledged.emit(aid)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        rect = self.rect().adjusted(1, 1, -2, -8)
        if self._is_persistent:
            pal = PRIORITY_PALETTES.get(self._priority_level, PRIORITY_PALETTES["high"])
            bg = QColor(*pal["bg"])  # type: ignore[arg-type]
            border = QColor(*pal["border"])  # type: ignore[arg-type]
        else:
            bg = QColor(255, 250, 240, 248)
            border = QColor(35, 31, 32, 255)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 2))
        painter.drawRect(rect)

        cx = self.width() // 2
        by = rect.bottom()
        painter.fillRect(cx - 4, by, 8, 4, bg)
        painter.drawLine(cx - 4, by + 1, cx, by + 5)
        painter.drawLine(cx + 4, by + 1, cx, by + 5)
