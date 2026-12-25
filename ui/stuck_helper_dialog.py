"""Lightweight one-line Stuck Helper dialog shown after long focus sessions."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.stuck_helper import StuckHelperManager


class StuckHelperDialog(QDialog):
    """Non-intrusive popup asking what the user is stuck on, with Save or Skip."""

    def __init__(
        self,
        stuck_mgr: StuckHelperManager,
        session_minutes: int,
        prompt_text: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._mgr = stuck_mgr
        self._session_minutes = session_minutes
        self.setWindowTitle("Pixel Cat - Quick Check-in")
        self.setMinimumWidth(360)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        root = QVBoxLayout(self)
        prompt = prompt_text or self._mgr.next_prompt()
        lbl = QLabel(prompt, self)
        lbl.setWordWrap(True)
        root.addWidget(lbl)

        self._input = QLineEdit(self)
        self._input.setPlaceholderText("One-line note (saved only on this PC)...")
        self._input.setMaxLength(240)
        root.addWidget(self._input)

        note_hint = QLabel("Stored locally in data/pixel_cat.db — press Skip anytime.", self)
        note_hint.setStyleSheet("color: #666; font-size: 8pt;")
        root.addWidget(note_hint)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_skip = QPushButton("Skip", self)
        btn_save = QPushButton("Save Note", self)
        btn_save.setDefault(True)
        btn_skip.clicked.connect(self.reject)
        btn_save.clicked.connect(self._on_save)
        btns.addWidget(btn_skip)
        btns.addWidget(btn_save)
        root.addLayout(btns)

    def _on_save(self) -> None:
        self._mgr.save_note(self._input.text(), self._session_minutes)
        self.accept()
