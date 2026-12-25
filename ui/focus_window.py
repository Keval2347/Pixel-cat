"""Compact Pomodoro & Focus Timer window/widget."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.focus_manager import FocusManager
from utils.config_manager import ConfigManager


class FocusWidget(QWidget):
    """Compact Focus / Break timer controls and live countdown."""

    def __init__(
        self,
        focus_mgr: FocusManager,
        config: ConfigManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._focus = focus_mgr
        self._config = config
        self.setWindowTitle("Pixel Cat - Focus Timer")

        root = QVBoxLayout(self)
        root.setSpacing(10)

        self._lbl_type = QLabel("FOCUS SESSION", self)
        self._lbl_type.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_type.setFont(QFont("Consolas", 10, QFont.Weight.Bold))
        root.addWidget(self._lbl_type)

        self._lbl_time = QLabel("25:00", self)
        self._lbl_time.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_time.setFont(QFont("Consolas", 28, QFont.Weight.Bold))
        root.addWidget(self._lbl_time)

        self._lbl_count = QLabel("Completed today: 0", self)
        self._lbl_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self._lbl_count)

        btn_row = QHBoxLayout()
        self._btn_start = QPushButton("Start", self)
        self._btn_pause = QPushButton("Pause", self)
        self._btn_skip = QPushButton("Skip", self)
        self._btn_reset = QPushButton("Reset", self)
        for b in (self._btn_start, self._btn_pause, self._btn_skip, self._btn_reset):
            btn_row.addWidget(b)
        root.addLayout(btn_row)

        mode_row = QHBoxLayout()
        b_focus = QPushButton("Focus", self)
        b_short = QPushButton("Short Break", self)
        b_long = QPushButton("Long Break", self)
        b_focus.clicked.connect(lambda: self._switch_mode("focus"))
        b_short.clicked.connect(lambda: self._switch_mode("short_break"))
        b_long.clicked.connect(lambda: self._switch_mode("long_break"))
        for b in (b_focus, b_short, b_long):
            mode_row.addWidget(b)
        root.addLayout(mode_row)

        self._chk_auto = QCheckBox("Auto-transition between focus & breaks", self)
        self._chk_auto.setChecked(bool(self._config.get("focus", "auto_transition", True)))
        self._chk_auto.toggled.connect(lambda v: self._config.set("focus", "auto_transition", v))
        root.addWidget(self._chk_auto)

        self._btn_start.clicked.connect(self._on_start_resume)
        self._btn_pause.clicked.connect(self._focus.pause)
        self._btn_skip.clicked.connect(self._focus.skip)
        self._btn_reset.clicked.connect(self._focus.reset)

        self._focus.tick.connect(self._refresh)
        self._focus.stats_updated.connect(self._refresh_stats)
        self._refresh(self._focus.remaining_seconds(), self._focus.session_type, self._focus.status)
        self._refresh_stats()

    def _switch_mode(self, mode: str) -> None:
        self._focus.reset()
        self._focus._session_type = mode
        self._focus._planned_seconds = self._focus._duration_for(mode)
        self._refresh(self._focus.remaining_seconds(), mode, "idle")

    def _on_start_resume(self) -> None:
        if self._focus.status == "paused":
            self._focus.resume()
        elif self._focus.status == "idle":
            self._focus.start()

    def _refresh(self, rem_sec: int, session_type: str, status: str) -> None:
        mins, secs = divmod(max(0, rem_sec), 60)
        self._lbl_time.setText(f"{mins:02d}:{secs:02d}")
        titles = {
            "focus": "FOCUS SESSION",
            "short_break": "SHORT BREAK",
            "long_break": "LONG BREAK",
        }
        self._lbl_type.setText(f"{titles.get(session_type, 'FOCUS')} ({status.upper()})")
        self._btn_start.setText("Resume" if status == "paused" else "Start")
        self._btn_start.setEnabled(status != "running")
        self._btn_pause.setEnabled(status == "running")

    def _refresh_stats(self) -> None:
        stats = self._focus.get_statistics()
        self._lbl_count.setText(
            f"Completed today: {stats['today_sessions']}  |  Focus today: {stats['today_minutes']} min"
        )
