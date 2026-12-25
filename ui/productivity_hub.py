"""Unified Productivity Hub window with tabs for Focus, Tasks, Calendar, Laptop Status, Statistics."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabWidget, QVBoxLayout, QWidget

from core.calendar_manager import CalendarManager
from core.focus_manager import FocusManager
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from core.wellbeing_manager import WellbeingManager
from ui.calendar_window import CalendarWidget
from ui.focus_window import FocusWidget
from ui.statistics_window import StatisticsWidget
from ui.system_status_window import SystemStatusWidget
from ui.task_window import TaskWidget
from utils.config_manager import ConfigManager


class ProductivityHub(QWidget):
    """Compact tabbed productivity hub accessible from tray and cat context menu."""

    settings_requested = Signal()
    task_completed_by_user = Signal()

    def __init__(
        self,
        config: ConfigManager,
        focus_mgr: FocusManager,
        task_mgr: TaskManager,
        cal_mgr: CalendarManager,
        sys_mon: SystemMonitor,
        wellbeing_mgr: Optional[WellbeingManager] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pixel Cat - Productivity Hub")
        self.setMinimumSize(460, 420)

        root = QVBoxLayout(self)
        self._tabs = QTabWidget(self)

        self.focus_tab = FocusWidget(focus_mgr, config, self)
        self.task_tab = TaskWidget(task_mgr, self)
        self.calendar_tab = CalendarWidget(cal_mgr, self)
        self.system_tab = SystemStatusWidget(sys_mon, self)
        self.stats_tab = StatisticsWidget(focus_mgr, task_mgr, wellbeing_mgr, self)

        self.task_tab.task_completed_by_user.connect(self.task_completed_by_user.emit)

        self._tabs.addTab(self.focus_tab, "Focus Timer")
        self._tabs.addTab(self.task_tab, "My Tasks")
        self._tabs.addTab(self.calendar_tab, "Calendar")
        self._tabs.addTab(self.system_tab, "Laptop Status")
        self._tabs.addTab(self.stats_tab, "Statistics")
        self._tabs.currentChanged.connect(self._on_tab_changed)
        root.addWidget(self._tabs)

        footer = QHBoxLayout()
        footer.addStretch()
        btn_settings = QPushButton("Settings...", self)
        btn_close = QPushButton("Close", self)
        btn_settings.clicked.connect(self.settings_requested.emit)
        btn_close.clicked.connect(self.hide)
        footer.addWidget(btn_settings)
        footer.addWidget(btn_close)
        root.addLayout(footer)

    def _on_tab_changed(self, index: int) -> None:
        if self._tabs.widget(index) is self.stats_tab:
            self.stats_tab.refresh()

    def open_tab(self, index: int = 0) -> None:
        self._tabs.setCurrentIndex(index)
        if self._tabs.widget(index) is self.stats_tab:
            self.stats_tab.refresh()
        self.show()
        self.raise_()
        self.activateWindow()
