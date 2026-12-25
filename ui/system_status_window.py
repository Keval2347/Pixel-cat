"""Compact Laptop System Status widget."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtWidgets import (
    QFormLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.system_monitor import SystemMonitor


class SystemStatusWidget(QWidget):
    """Displays CPU, RAM, Disk, Battery, and Temperature gracefully."""

    def __init__(self, sys_mon: SystemMonitor, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._sys = sys_mon

        root = QVBoxLayout(self)
        form = QFormLayout()

        self._bar_cpu = QProgressBar(self)
        self._bar_ram = QProgressBar(self)
        self._bar_disk = QProgressBar(self)
        self._lbl_ram = QLabel("0 / 0 GB", self)
        self._lbl_disk = QLabel("0 GB free", self)
        self._lbl_bat = QLabel("Unavailable", self)
        self._lbl_temp = QLabel("Unavailable", self)

        form.addRow("CPU:", self._bar_cpu)
        form.addRow("RAM:", self._bar_ram)
        form.addRow("Memory Detail:", self._lbl_ram)
        form.addRow("Disk:", self._bar_disk)
        form.addRow("Disk Free:", self._lbl_disk)
        form.addRow("Battery:", self._lbl_bat)
        form.addRow("CPU Temp:", self._lbl_temp)
        root.addLayout(form)

        btn_refresh = QPushButton("Refresh Now", self)
        btn_refresh.clicked.connect(lambda: self._sys.poll_once())
        root.addWidget(btn_refresh)
        root.addStretch()

        self._sys.snapshot_updated.connect(self.update_snapshot)
        self.update_snapshot(self._sys.snapshot)

    def update_snapshot(self, snap: dict[str, Any]) -> None:
        self._bar_cpu.setValue(int(round(snap.get("cpu_percent", 0))))
        self._bar_ram.setValue(int(round(snap.get("ram_percent", 0))))
        self._lbl_ram.setText(f"{snap.get('ram_used_gb', 0)} / {snap.get('ram_total_gb', 0)} GB")
        self._bar_disk.setValue(int(round(snap.get("disk_percent", 0))))
        self._lbl_disk.setText(f"{snap.get('disk_free_gb', 0)} GB free")

        bat = snap.get("battery_percent")
        if bat is None:
            self._lbl_bat.setText("Unavailable (Desktop / No sensor)")
        else:
            state = "Charging" if snap.get("battery_plugged") else "Discharging"
            secs = snap.get("battery_secs_left")
            eta = f" (~{secs // 60} min left)" if secs and not snap.get("battery_plugged") else ""
            self._lbl_bat.setText(f"{bat}% ({state}){eta}")

        temp = snap.get("temperature_c", "Unavailable")
        self._lbl_temp.setText(f"{temp} °C" if isinstance(temp, (int, float)) else "Unavailable")
