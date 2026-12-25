"""Compact floating Pomodoro HUD pill anchored next to the top of Pixel Cat."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget


class PomodoroHUD(QWidget):
    """Minimal timer pill showing only running time by default; reveals controls on hover."""

    pause_resume_clicked = Signal()
    reset_clicked = Signal()
    skip_clicked = Signal()
    extend_clicked = Signal()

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

        self._anchor_rect = QRect(0, 0, 128, 128)
        self._controls_visible = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)

        self._lbl_time = QLabel("25:00", self)
        self._lbl_time.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
        self._lbl_time.setStyleSheet("color: #231F20; background: transparent;")
        layout.addWidget(self._lbl_time)

        self._controls = QWidget(self)
        c_layout = QHBoxLayout(self._controls)
        c_layout.setContentsMargins(2, 0, 0, 0)
        c_layout.setSpacing(3)

        self._btn_toggle = QPushButton("II", self._controls)
        self._btn_extend = QPushButton("+5", self._controls)
        self._btn_reset = QPushButton("R", self._controls)
        self._btn_skip = QPushButton(">>", self._controls)
        self._btn_toggle.setToolTip("Pause / Resume")
        self._btn_extend.setToolTip("Add 5 minutes")
        self._btn_reset.setToolTip("Reset")
        self._btn_skip.setToolTip("Skip session")

        for btn in (self._btn_toggle, self._btn_extend, self._btn_reset, self._btn_skip):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setFixedSize(22, 18)
            btn.setStyleSheet(
                "QPushButton { background: #F4A261; color: #231F20; border: 1px solid #231F20; "
                "font-family: Consolas; font-size: 8pt; font-weight: bold; }"
                "QPushButton:hover { background: #E9C46A; }"
            )
            c_layout.addWidget(btn)

        self._controls.hide()
        layout.addWidget(self._controls)

        self._btn_toggle.clicked.connect(self.pause_resume_clicked.emit)
        self._btn_extend.clicked.connect(self.extend_clicked.emit)
        self._btn_reset.clicked.connect(self.reset_clicked.emit)
        self._btn_skip.clicked.connect(self.skip_clicked.emit)

    def update_timer(self, remaining_seconds: int, session_type: str, status: str, anchor_rect: QRect) -> None:
        self._anchor_rect = anchor_rect
        if status == "idle":
            self.hide()
            return

        mins, secs = divmod(max(0, remaining_seconds), 60)
        tag = "F" if session_type == "focus" else "B"
        self._lbl_time.setText(f"{tag} {mins:02d}:{secs:02d}")
        self._btn_toggle.setText(">" if status == "paused" else "II")
        self.adjustSize()
        self._reposition()
        if not self.isVisible():
            self.show()
            self.raise_()

    def follow_anchor(self, anchor_rect: QRect) -> None:
        self._anchor_rect = anchor_rect
        if self.isVisible():
            self._reposition()

    def _reposition(self) -> None:
        x = self._anchor_rect.right() - self.width() + 8
        y = self._anchor_rect.top() - self.height() - 2
        screen = QGuiApplication.screenAt(self._anchor_rect.center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(x, avail.right() - self.width() - 4))
            if y < avail.top() + 4:
                y = self._anchor_rect.top() + 4
        self.move(QPoint(x, y))

    def enterEvent(self, event) -> None:
        self._controls_visible = True
        self._controls.show()
        self.adjustSize()
        self._reposition()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._controls_visible = False
        self._controls.hide()
        self.adjustSize()
        self._reposition()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setBrush(QColor(253, 246, 227, 240))
        painter.setPen(QPen(QColor(35, 31, 32, 255), 2))
        painter.drawRect(rect)
