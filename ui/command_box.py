"""Compact floating Command Box widget triggered by hotkey, tray, or cat button."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.command_executor import CommandExecutor, ExecutionOutcome, PickChoice


class CommandBox(QWidget):
    """Retro floating command box (Enter runs, Esc closes, inline picker & Yes/No confirm)."""

    def __init__(self, executor: CommandExecutor, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._executor = executor
        self._choices: list[PickChoice] = []
        self._pending_confirm_action: Optional[Callable[[], str]] = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMinimumWidth(340)
        self.setMaximumWidth(440)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        self._lbl_title = QLabel("Pixel Cat Command Box", self)
        self._lbl_title.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        self._lbl_title.setStyleSheet("color: #6B7280; background: transparent;")
        btn_close = QPushButton("x", self)
        btn_close.setFixedSize(18, 18)
        btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_close.setStyleSheet(
            "QPushButton { background: #F4A261; color: #231F20; border: 1px solid #231F20; "
            "font-family: Consolas; font-size: 8pt; font-weight: bold; }"
            "QPushButton:hover { background: #E9C46A; }"
        )
        btn_close.clicked.connect(self.close_box)
        hdr.addWidget(self._lbl_title)
        hdr.addStretch()
        hdr.addWidget(btn_close)
        root.addLayout(hdr)

        self._input = QLineEdit(self)
        self._input.setFont(QFont("Consolas", 10))
        self._input.setPlaceholderText("Type command (e.g. help, remind me in 15 min to drink water)...")
        self._input.setStyleSheet(
            "QLineEdit { background: #FFFFFF; color: #231F20; border: 2px solid #231F20; padding: 4px 6px; }"
        )
        self._input.returnPressed.connect(self._on_submit)
        root.addWidget(self._input)

        self._lbl_output = QLabel("", self)
        self._lbl_output.setWordWrap(True)
        self._lbl_output.setFont(QFont("Consolas", 8))
        self._lbl_output.setStyleSheet("color: #231F20; background: transparent;")
        self._lbl_output.hide()
        root.addWidget(self._lbl_output)

        self._list = QListWidget(self)
        self._list.setMaximumHeight(120)
        self._list.setFont(QFont("Consolas", 8))
        self._list.itemClicked.connect(self._on_choice_picked)
        self._list.hide()
        root.addWidget(self._list)

        self._confirm_row = QWidget(self)
        c_layout = QHBoxLayout(self._confirm_row)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(6)
        self._btn_yes = QPushButton("Yes, Confirm", self._confirm_row)
        self._btn_no = QPushButton("No, Keep", self._confirm_row)
        for btn, bg in ((self._btn_yes, "#FCA5A5"), (self._btn_no, "#E5E7EB")):
            btn.setStyleSheet(
                f"QPushButton {{ background: {bg}; color: #231F20; border: 1px solid #231F20; "
                f"padding: 3px 8px; font-family: Consolas; font-size: 8pt; font-weight: bold; }}"
            )
        self._btn_yes.clicked.connect(self._on_confirm_yes)
        self._btn_no.clicked.connect(self._on_confirm_no)
        c_layout.addWidget(self._btn_yes)
        c_layout.addWidget(self._btn_no)
        c_layout.addStretch()
        self._confirm_row.hide()
        root.addWidget(self._confirm_row)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close_box()
            event.accept()
            return
        super().keyPressEvent(event)

    def open_near(self, anchor_rect: Optional[QRect] = None, shortcut_hint: str = "Ctrl+Shift+Space") -> None:
        """Show Command Box focused cleanly near `anchor_rect` or screen center."""
        self._lbl_title.setText(f"Pixel Cat Command Box ({shortcut_hint} | Esc closes)")
        self._clear_interactive_state()
        self._lbl_output.hide()
        self.adjustSize()

        screen = (
            (QGuiApplication.screenAt(anchor_rect.center()) if anchor_rect is not None else None)
            or QGuiApplication.primaryScreen()
        )
        if anchor_rect is not None and screen is not None:
            avail = screen.availableGeometry()
            x = anchor_rect.center().x() - (self.width() // 2)
            y = anchor_rect.bottom() + 6
            if y + self.height() > avail.bottom() - 8:
                y = anchor_rect.top() - self.height() - 6
            x = max(avail.left() + 8, min(x, avail.right() - self.width() - 8))
            y = max(avail.top() + 8, min(y, avail.bottom() - self.height() - 8))
            self.move(QPoint(x, y))
        elif screen is not None:
            avail = screen.availableGeometry()
            self.move(
                avail.center().x() - (self.width() // 2),
                avail.center().y() - (self.height() // 2),
            )

        self.show()
        self.raise_()
        self.activateWindow()
        self._input.clear()
        self._input.setFocus()

    def close_box(self) -> None:
        self._clear_interactive_state()
        self._lbl_output.hide()
        self._input.clear()
        self.hide()

    def _clear_interactive_state(self) -> None:
        self._choices.clear()
        self._pending_confirm_action = None
        self._list.clear()
        self._list.hide()
        self._confirm_row.hide()

    def _on_submit(self) -> None:
        raw = self._input.text()
        self._clear_interactive_state()
        outcome = self._executor.execute_text(raw)
        self._apply_outcome(outcome)
        if outcome.ok and not outcome.choices and outcome.confirm_action is None:
            self._input.clear()

    def _apply_outcome(self, outcome: ExecutionOutcome) -> None:
        color = "#B91C1C" if outcome.confused else "#231F20"
        self._lbl_output.setStyleSheet(f"color: {color}; background: transparent;")
        display_msg = outcome.confirm_prompt or outcome.message
        if display_msg:
            self._lbl_output.setText(display_msg)
            self._lbl_output.show()
        else:
            self._lbl_output.hide()

        if outcome.choices:
            self._choices = list(outcome.choices)
            self._list.clear()
            for ch in self._choices:
                self._list.addItem(QListWidgetItem(ch.label))
            self._list.show()

        if outcome.confirm_action is not None:
            self._pending_confirm_action = outcome.confirm_action
            self._confirm_row.show()

        self.adjustSize()

    def _on_choice_picked(self, item: QListWidgetItem) -> None:
        idx = self._list.row(item)
        if 0 <= idx < len(self._choices):
            choice = self._choices[idx]
            self._list.hide()
            self._choices.clear()
            self._pending_confirm_action = choice.action
            self._lbl_output.setStyleSheet("color: #231F20; background: transparent;")
            self._lbl_output.setText(choice.confirm_prompt)
            self._lbl_output.show()
            self._confirm_row.show()
            self.adjustSize()

    def _on_confirm_yes(self) -> None:
        act = self._pending_confirm_action
        self._clear_interactive_state()
        if act is not None:
            msg = act()
            self._lbl_output.setStyleSheet("color: #231F20; background: transparent;")
            self._lbl_output.setText(msg)
            self._lbl_output.show()
            self._input.clear()
            self.adjustSize()

    def _on_confirm_no(self) -> None:
        self._clear_interactive_state()
        self._lbl_output.setStyleSheet("color: #231F20; background: transparent;")
        self._lbl_output.setText("Okay, kept everything unchanged.")
        self._lbl_output.show()
        self.adjustSize()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setBrush(QColor(255, 250, 240, 250))
        painter.setPen(QPen(QColor(35, 31, 32, 255), 2))
        painter.drawRect(rect)
