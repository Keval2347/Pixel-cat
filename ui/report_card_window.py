"""Daily Report Card summary builder and compact retro dialog."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.focus_manager import FocusManager
from core.task_manager import TaskManager
from core.wellbeing_manager import WellbeingManager, format_duration_short


def build_daily_report(
    focus_mgr: FocusManager,
    task_mgr: TaskManager,
    wellbeing_mgr: Optional[WellbeingManager] = None,
) -> dict:
    """Assemble today's focus time, tasks completed, and longest active streak."""
    fstats = focus_mgr.get_statistics()
    live_extra_min = (
        focus_mgr.elapsed_seconds() // 60
        if (focus_mgr.status == "running" and focus_mgr.session_type == "focus")
        else 0
    )
    focus_min = int(fstats["today_minutes"]) + live_extra_min
    focus_sessions = int(fstats["today_sessions"])

    done, total = task_mgr.today_progress()
    wb = wellbeing_mgr.get_summary() if wellbeing_mgr is not None else {}
    longest_streak_s = int(wb.get("longest_streak_seconds", 0))
    active_s = int(wb.get("today_active_seconds", 0))
    idle_s = int(wb.get("today_idle_seconds", 0))

    score = (focus_min // 25) * 2 + done * 2 + (1 if longest_streak_s >= 1800 else 0)
    if score >= 8:
        grade, verdict = "S", "Purr-fect productivity day!"
    elif score >= 5:
        grade, verdict = "A", "Strong, steady progress today!"
    elif score >= 3:
        grade, verdict = "B", "Good momentum — keep going!"
    elif score >= 1:
        grade, verdict = "C", "Nice start! One small step at a time."
    else:
        grade, verdict = "Warming Up", "Fresh day! Ready whenever you are."

    return {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "focus_minutes": focus_min,
        "focus_sessions": focus_sessions,
        "tasks_done": done,
        "tasks_total": total,
        "longest_streak_seconds": longest_streak_s,
        "active_seconds": active_s,
        "idle_seconds": idle_s,
        "grade": grade,
        "verdict": verdict,
    }


class DailyReportCardDialog(QDialog):
    """Displays today's focus time, completed tasks, longest streak, and grade."""

    def __init__(
        self,
        focus_mgr: FocusManager,
        task_mgr: TaskManager,
        wellbeing_mgr: Optional[WellbeingManager] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._focus = focus_mgr
        self._tasks = task_mgr
        self._wellbeing = wellbeing_mgr

        self.setWindowTitle("Pixel Cat - Daily Report Card")
        self.setMinimumWidth(340)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        root = QVBoxLayout(self)
        self._lbl_header = QLabel("", self)
        self._lbl_header.setStyleSheet("font-weight: bold; font-size: 11pt;")
        root.addWidget(self._lbl_header)

        form = QFormLayout()
        self._lbl_focus = QLabel("", self)
        self._lbl_tasks = QLabel("", self)
        self._lbl_streak = QLabel("", self)
        self._lbl_active = QLabel("", self)
        self._lbl_grade = QLabel("", self)
        form.addRow("Focus Time:", self._lbl_focus)
        form.addRow("Tasks Done:", self._lbl_tasks)
        form.addRow("Longest Streak:", self._lbl_streak)
        form.addRow("Active Screen Time:", self._lbl_active)
        form.addRow("Cat Grade:", self._lbl_grade)
        root.addLayout(form)

        self._lbl_verdict = QLabel("", self)
        self._lbl_verdict.setWordWrap(True)
        self._lbl_verdict.setStyleSheet("font-style: italic; color: #555;")
        root.addWidget(self._lbl_verdict)

        btns = QHBoxLayout()
        btns.addStretch()
        btn_refresh = QPushButton("Refresh", self)
        btn_close = QPushButton("Close", self)
        btn_refresh.clicked.connect(self.refresh)
        btn_close.clicked.connect(self.accept)
        btns.addWidget(btn_refresh)
        btns.addWidget(btn_close)
        root.addLayout(btns)

        self.refresh()

    def refresh(self) -> None:
        rep = build_daily_report(self._focus, self._tasks, self._wellbeing)
        self._lbl_header.setText(f"Daily Report Card — {rep['date']}")
        self._lbl_focus.setText(f"{rep['focus_minutes']} min ({rep['focus_sessions']} sessions)")
        self._lbl_tasks.setText(f"{rep['tasks_done']} of {rep['tasks_total']} completed")
        self._lbl_streak.setText(format_duration_short(rep["longest_streak_seconds"]))
        self._lbl_active.setText(format_duration_short(rep["active_seconds"]))
        self._lbl_grade.setText(rep["grade"])
        self._lbl_verdict.setText(rep["verdict"])
