"""System tray icon and menu management for Pixel Cat."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


class TrayManager(QObject):
    """Manages the Windows system tray icon and its Show/Hide, Settings, Exit menu."""

    toggle_visibility_requested = Signal()
    command_box_requested = Signal()
    productivity_requested = Signal()
    quick_task_requested = Signal()
    report_card_requested = Signal()
    dnd_toggled = Signal()
    debug_overlay_toggled = Signal()
    settings_requested = Signal()
    exit_requested = Signal()

    def __init__(self, assets_dir: Path, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._assets_dir = assets_dir
        self._active_icon = QIcon(str(assets_dir / "icons" / "tray_active.png"))
        self._sleep_icon = QIcon(str(assets_dir / "icons" / "tray_sleeping.png"))

        self._tray = QSystemTrayIcon(self._active_icon, self)
        self._tray.setToolTip("Pixel Cat")

        self._menu = QMenu()
        self._cmd_action = QAction("Command Box...", self)
        self._hub_action = QAction("Productivity Hub...", self)
        self._task_action = QAction("Quick Add Task...", self)
        self._report_action = QAction("Daily Report Card...", self)
        self._dnd_action = QAction("Do Not Disturb", self)
        self._dnd_action.setCheckable(True)
        self._debug_action = QAction("Debug Overlay", self)
        self._debug_action.setCheckable(True)
        self._toggle_action = QAction("Hide Cat", self)
        self._settings_action = QAction("Settings...", self)
        self._exit_action = QAction("Exit", self)

        self._menu.addAction(self._cmd_action)
        self._menu.addAction(self._hub_action)
        self._menu.addAction(self._task_action)
        self._menu.addAction(self._report_action)
        self._menu.addSeparator()
        self._menu.addAction(self._dnd_action)
        self._menu.addAction(self._debug_action)
        self._menu.addAction(self._toggle_action)
        self._menu.addAction(self._settings_action)
        self._menu.addSeparator()
        self._menu.addAction(self._exit_action)

        self._tray.setContextMenu(self._menu)

        self._cmd_action.triggered.connect(self.command_box_requested.emit)
        self._hub_action.triggered.connect(self.productivity_requested.emit)
        self._task_action.triggered.connect(self.quick_task_requested.emit)
        self._report_action.triggered.connect(self.report_card_requested.emit)
        self._dnd_action.triggered.connect(self.dnd_toggled.emit)
        self._debug_action.triggered.connect(self.debug_overlay_toggled.emit)
        self._toggle_action.triggered.connect(self.toggle_visibility_requested.emit)
        self._settings_action.triggered.connect(self.settings_requested.emit)
        self._exit_action.triggered.connect(self.exit_requested.emit)
        self._tray.activated.connect(self._on_activated)

    def sync_flags(self, dnd: bool, debug_overlay: bool) -> None:
        self._dnd_action.setChecked(dnd)
        self._debug_action.setChecked(debug_overlay)

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def set_cat_visible(self, visible: bool) -> None:
        self._toggle_action.setText("Hide Cat" if visible else "Show Cat")

    def set_sleeping(self, sleeping: bool) -> None:
        if sleeping and not self._sleep_icon.isNull():
            self._tray.setIcon(self._sleep_icon)
            self._tray.setToolTip("Pixel Cat (Sleeping)")
        else:
            self._tray.setIcon(self._active_icon)
            self._tray.setToolTip("Pixel Cat")

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.toggle_visibility_requested.emit()
