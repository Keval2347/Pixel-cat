"""Compact Live Digital Wellbeing, Focus & Task Statistics widget."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.focus_manager import FocusManager
from core.task_manager import TaskManager
from core.wellbeing_manager import WellbeingManager, format_duration_short
from ui.report_card_window import DailyReportCardDialog


class StatisticsWidget(QWidget):
    """Displays live Digital Wellbeing, Focus, and Task statistics."""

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

        root = QVBoxLayout(self)
        summary = QFormLayout()

        self._lbl_active_today = QLabel("0s", self)
        self._lbl_idle_today = QLabel("0s", self)
        self._lbl_streak = QLabel("0s (best 0s)", self)
        self._lbl_sleeps = QLabel("0", self)
        self._lbl_today = QLabel("0 sessions (0 min)", self)
        self._lbl_week = QLabel("0 min", self)
        self._lbl_total = QLabel("0 sessions (avg 0.0 min)", self)
        self._lbl_tasks = QLabel("0 of 0 completed", self)

        summary.addRow("Active Screen Today:", self._lbl_active_today)
        summary.addRow("Idle / Timeout Today:", self._lbl_idle_today)
        summary.addRow("Active Streak:", self._lbl_streak)
        summary.addRow("Breaks / Sleeps Today:", self._lbl_sleeps)
        summary.addRow("Today's Focus:", self._lbl_today)
        summary.addRow("Last 7 Days Focus:", self._lbl_week)
        summary.addRow("All-Time Focus:", self._lbl_total)
        summary.addRow("Today's Tasks:", self._lbl_tasks)
        root.addLayout(summary)

        root.addWidget(QLabel("Last 7 Days (Active / Focus min):", self))
        self._day_bars: list[tuple[QLabel, QProgressBar]] = []
        bars_layout = QFormLayout()
        for _ in range(7):
            lbl = QLabel("", self)
            bar = QProgressBar(self)
            bar.setMaximumHeight(12)
            bar.setFormat("%v min")
            bars_layout.addRow(lbl, bar)
            self._day_bars.append((lbl, bar))
        root.addLayout(bars_layout)
        self._btn_report_card = QPushButton("Open Daily Report Card...", self)
        self._btn_report_card.clicked.connect(self.open_report_card)
        root.addWidget(self._btn_report_card)
        root.addStretch()

        self._live_timer = QTimer(self)
        self._live_timer.setInterval(5000)
        self._live_timer.timeout.connect(self.refresh)

        self._focus.stats_updated.connect(self.refresh)
        self._tasks.tasks_changed.connect(self.refresh)
        if self._wellbeing is not None:
            self._wellbeing.stats_updated.connect(self.refresh)
        self.refresh()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.refresh()
        self._live_timer.start()

    def hideEvent(self, event: QHideEvent) -> None:
        self._live_timer.stop()
        super().hideEvent(event)

    def refresh(self) -> None:
        stats = self._focus.get_statistics()
        done, total = self._tasks.today_progress()

        wb = self._wellbeing.get_summary() if self._wellbeing is not None else None
        if wb is not None:
            self._lbl_active_today.setText(format_duration_short(wb["today_active_seconds"]))
            self._lbl_idle_today.setText(format_duration_short(wb["today_idle_seconds"]))
            self._lbl_streak.setText(
                f"{format_duration_short(wb['current_streak_seconds'])} "
                f"(best {format_duration_short(wb['longest_streak_seconds'])})"
            )
            self._lbl_sleeps.setText(str(wb["today_sleep_count"]))
        else:
            self._lbl_active_today.setText("0s")
            self._lbl_idle_today.setText("0s")
            self._lbl_streak.setText("0s (best 0s)")
            self._lbl_sleeps.setText("0")

        # Include elapsed seconds of an actively running focus session live in Today's Focus
        live_focus_extra_min = 0
        if self._focus.status == "running" and self._focus.session_type == "focus":
            live_focus_extra_min = self._focus.elapsed_seconds() // 60
        today_focus_mins = stats["today_minutes"] + live_focus_extra_min

        self._lbl_today.setText(f"{stats['today_sessions']} sessions ({today_focus_mins} min)")
        self._lbl_week.setText(f"{stats['weekly_minutes'] + live_focus_extra_min} min")
        self._lbl_total.setText(f"{stats['total_sessions']} sessions (avg {stats['avg_duration_minutes']} min)")
        self._lbl_tasks.setText(f"{done} of {total} completed")

        focus_days = stats["last_7_days"]
        wb_map: dict[str, tuple[int, int]] = {}
        if wb is not None:
            wb_map = {d: (act_m, idle_m) for d, act_m, idle_m in wb["last_7_days"]}

        combined_values: list[tuple[str, int, int, int]] = []
        for idx, (day_str, focus_mins, _cnt) in enumerate(focus_days):
            act_m, idle_m = wb_map.get(day_str, (0, 0))
            eff_focus = focus_mins + (live_focus_extra_min if idx == len(focus_days) - 1 else 0)
            bar_val = max(act_m, eff_focus) if wb is not None else eff_focus
            combined_values.append((day_str, bar_val, act_m, eff_focus))

        peak = max([v for _, v, _, _ in combined_values] + [30])
        for idx, (day_str, bar_val, act_m, eff_focus) in enumerate(combined_values):
            lbl, bar = self._day_bars[idx]
            lbl.setText(day_str[5:])  # MM-DD
            bar.setMaximum(peak)
            bar.setValue(bar_val)
            bar.setToolTip(f"{day_str}: Active {act_m} min | Focus {eff_focus} min")

    def open_report_card(self) -> None:
        dlg = DailyReportCardDialog(self._focus, self._tasks, self._wellbeing, self)
        dlg.exec()
