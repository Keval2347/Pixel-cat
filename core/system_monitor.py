"""Lightweight Windows system awareness module using psutil."""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Optional

import psutil
from PySide6.QtCore import QObject, QTimer, Signal

from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.system_monitor")


CHARGING_MILESTONE_MESSAGES: dict[int, tuple[str, str]] = {
    10: ("Just waking up ⚡", "sleepy"),
    20: ("Getting some juice ⚡", "happy"),
    30: ("Charging steadily ⚡", "relaxed"),
    40: ("Powering up ⚡", "happy"),
    50: ("Halfway there! ⚡", "excited"),
    60: ("Over the hump ⚡", "happy"),
    70: ("Cruising along ⚡", "playful"),
    80: ("Plenty of power ⚡", "happy"),
    90: ("Almost full! ⚡", "excited"),
    100: ("Fully charged, unplug me 😸", "happy"),
}


class SystemMonitor(QObject):
    """Polls CPU/RAM/disk gently and battery/temperature less frequently, with sustained alert logic."""

    snapshot_updated = Signal(dict)
    alert_triggered = Signal(str, str, str)                     # (alert_type, short_message, severity)
    charging_milestone = Signal(int, int, str, str)             # (milestone_pct, exact_pct, message, mood_hint)
    power_plug_changed = Signal(bool, int, str, str, str, bool) # (plugged, pct, msg, mood, effect, is_important)
    battery_step_reached = Signal(int, int, bool, str, str, bool) # (step, pct, plugged, msg, mood, is_important)

    def __init__(self, config: ConfigManager, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._config = config
        self._snapshot: dict[str, Any] = {
            "cpu_percent": 0.0,
            "ram_percent": 0.0,
            "ram_used_gb": 0.0,
            "ram_total_gb": 0.0,
            "disk_percent": 0.0,
            "disk_free_gb": 0.0,
            "battery_percent": None,
            "battery_plugged": None,
            "battery_secs_left": None,
            "temperature_c": "Unavailable",
        }

        self._high_cpu_streak = 0
        self._high_ram_streak = 0
        self._last_battery_poll = 0.0
        self._last_temp_poll = 0.0
        self._alert_cooldowns: dict[str, float] = {}
        self._was_plugged: Optional[bool] = None
        self._last_plug_change_ts: float = -1e9
        self._last_bat_pct: Optional[int] = None
        self._shown_charging_milestones: set[int] = set()
        self._shown_steps: set[int] = set()

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self.poll_once)

        self._power_debounce_timer = QTimer(self)
        self._power_debounce_timer.setSingleShot(True)
        self._power_debounce_timer.setInterval(900)
        self._power_debounce_timer.timeout.connect(self.check_battery_now)

    @property
    def snapshot(self) -> dict[str, Any]:
        return dict(self._snapshot)

    def start(self) -> None:
        if not self._config.get("privacy", "system_monitoring_enabled", True):
            return
        freq_s = max(3, int(self._config.get("system", "poll_interval_seconds", 8)))
        self._poll_timer.setInterval(freq_s * 1000)
        # Prime psutil cpu_percent baseline
        psutil.cpu_percent(interval=None)
        self.poll_once()
        self._poll_timer.start()

    def stop(self) -> None:
        self._poll_timer.stop()
        self._power_debounce_timer.stop()

    def on_power_event(self) -> None:
        """Called on OS WM_POWERBROADCAST; debounces loose-cable flickers."""
        self._power_debounce_timer.start()

    def check_battery_now(self) -> dict[str, Any]:
        """Immediate battery check (used after power event debounce)."""
        now = time.monotonic()
        self._last_battery_poll = now
        self._poll_battery()
        self._evaluate_alerts(now)
        self.snapshot_updated.emit(self.snapshot)
        return self.snapshot

    def apply_config(self) -> None:
        self.stop()
        self.start()

    def poll_once(self, now_monotonic: Optional[float] = None) -> dict[str, Any]:
        """Collect system metrics without heavy polling, and evaluate sustained alerts."""
        if not self._config.get("privacy", "system_monitoring_enabled", True):
            return self._snapshot

        now = now_monotonic if now_monotonic is not None else time.monotonic()

        try:
            cpu = float(psutil.cpu_percent(interval=None))
            vm = psutil.virtual_memory()
            ram_pct = float(vm.percent)
            ram_used = round(vm.used / (1024 ** 3), 1)
            ram_total = round(vm.total / (1024 ** 3), 1)

            drive = os.path.splitdrive(os.getcwd())[0] or "C:"
            disk = psutil.disk_usage(drive + "\\")
            disk_pct = float(disk.percent)
            disk_free = round(disk.free / (1024 ** 3), 1)

            self._snapshot.update(
                {
                    "cpu_percent": cpu,
                    "ram_percent": ram_pct,
                    "ram_used_gb": ram_used,
                    "ram_total_gb": ram_total,
                    "disk_percent": disk_pct,
                    "disk_free_gb": disk_free,
                }
            )
        except Exception as exc:
            logger.debug("System metric poll error: %s", exc)

        # Battery: poll every 5s as lightweight fallback for OS power events
        if now - self._last_battery_poll >= 5.0 or self._last_battery_poll == 0.0:
            self._last_battery_poll = now
            self._poll_battery()

        # Temperature: poll every 60s when supported, else Unavailable
        if now - self._last_temp_poll >= 60.0 or self._last_temp_poll == 0.0:
            self._last_temp_poll = now
            self._poll_temperature()

        self._evaluate_alerts(now)
        self.snapshot_updated.emit(self.snapshot)
        return self.snapshot

    def _poll_battery(self) -> None:
        try:
            bat = psutil.sensors_battery()
            if bat is None:
                self._snapshot["battery_percent"] = None
                self._snapshot["battery_plugged"] = None
                self._snapshot["battery_secs_left"] = None
            else:
                self._snapshot["battery_percent"] = int(round(bat.percent))
                self._snapshot["battery_plugged"] = bool(bat.power_plugged)
                secs = bat.secsleft if isinstance(bat.secsleft, (int, float)) and bat.secsleft > 0 else None
                self._snapshot["battery_secs_left"] = int(secs) if secs is not None else None
        except Exception:
            self._snapshot["battery_percent"] = None

    def _poll_temperature(self) -> None:
        try:
            if hasattr(psutil, "sensors_temperatures"):
                temps = psutil.sensors_temperatures()
                if temps:
                    for entries in temps.values():
                        if entries and entries[0].current is not None:
                            self._snapshot["temperature_c"] = round(float(entries[0].current), 1)
                            return
        except Exception:
            pass
        self._snapshot["temperature_c"] = "Unavailable"

    def _can_alert(self, key: str, now: float, cooldown_s: float = 600.0) -> bool:
        last = self._alert_cooldowns.get(key, -1e9)
        if (now - last) >= cooldown_s:
            self._alert_cooldowns[key] = now
            return True
        return False

    def _evaluate_alerts(self, now: float) -> None:
        cpu = float(self._snapshot["cpu_percent"])
        ram = float(self._snapshot["ram_percent"])
        disk_free_pct = 100.0 - float(self._snapshot["disk_percent"])
        bat_pct = self._snapshot["battery_percent"]
        plugged = self._snapshot["battery_plugged"]

        # Plug-in / Plug-out detection (debounced) + 5% & 10% step trackers
        if plugged is not None:
            if self._was_plugged is not None and plugged != self._was_plugged:
                if (now - self._last_plug_change_ts) >= 1.5:
                    self._last_plug_change_ts = now
                    self._shown_charging_milestones.clear()
                    self._shown_steps.clear()
                    pct = bat_pct if bat_pct is not None else 0
                    if plugged:
                        self.power_plug_changed.emit(
                            True,
                            pct,
                            f"Plugged in! Charging at {pct}% ⚡",
                            "happy",
                            "bolt",
                            False,
                        )
                    else:
                        if pct > 50:
                            mood, eff, imp = "relaxed", "spark", False
                        elif pct >= 20:
                            mood, eff, imp = "concerned", "question", False
                        else:
                            mood, eff, imp = "surprised", "exclamation", True
                        icon = "🪫" if pct < 20 else "🔋"
                        self.power_plug_changed.emit(
                            False,
                            pct,
                            f"Unplugged at {pct}% {icon}",
                            mood,
                            eff,
                            imp,
                        )
                self._was_plugged = plugged

            if self._was_plugged is None:
                self._was_plugged = plugged

            if bat_pct is not None:
                self._check_battery_steps(bat_pct, plugged)
                self._last_bat_pct = bat_pct

        # Battery alerts
        if self._config.get("system", "battery_alerts", True) and bat_pct is not None and not plugged:
            if bat_pct < 5 and self._can_alert("bat_critical", now, cooldown_s=180.0):
                self.alert_triggered.emit("battery_critical", f"Critical battery: {bat_pct}%! Plug in now!", "critical")
            elif bat_pct < 10 and self._can_alert("bat_important", now, cooldown_s=300.0):
                self.alert_triggered.emit("battery_low", f"Battery very low ({bat_pct}%). Plug in soon!", "urgent")
            elif bat_pct < 20 and self._can_alert("bat_gentle", now, cooldown_s=600.0):
                self.alert_triggered.emit("battery_low", f"Battery is getting low ({bat_pct}%).", "warning")

        # Sustained CPU (>85% for 3+ consecutive polls)
        cpu_thresh = float(self._config.get("system", "cpu_threshold", 85))
        if self._config.get("system", "cpu_alerts", True) and cpu >= cpu_thresh:
            self._high_cpu_streak += 1
            if self._high_cpu_streak >= 3 and self._can_alert("high_cpu", now, cooldown_s=600.0):
                self.alert_triggered.emit("high_cpu", f"High CPU ({cpu:.0f}%): laptop is working hard!", "warning")
        else:
            self._high_cpu_streak = 0

        # Sustained RAM (>90% for 3+ consecutive polls)
        ram_thresh = float(self._config.get("system", "ram_threshold", 90))
        if self._config.get("system", "ram_alerts", True) and ram >= ram_thresh:
            self._high_ram_streak += 1
            if self._high_ram_streak >= 3 and self._can_alert("high_ram", now, cooldown_s=600.0):
                self.alert_triggered.emit("high_ram", f"High RAM usage ({ram:.0f}%). Memory is tight!", "warning")
        else:
            self._high_ram_streak = 0

        # Low disk (<10% free)
        if self._config.get("system", "disk_alerts", True) and disk_free_pct < 10.0:
            if self._can_alert("low_disk", now, cooldown_s=1800.0):
                self.alert_triggered.emit(
                    "low_disk",
                    f"Low disk space: {self._snapshot['disk_free_gb']} GB free.",
                    "warning",
                )

        # Temperature (only if numeric and supported)
        temp = self._snapshot["temperature_c"]
        if self._config.get("system", "temp_alerts", True) and isinstance(temp, (int, float)):
            if temp >= 85.0 and self._can_alert("high_temp", now, cooldown_s=600.0):
                self.alert_triggered.emit("high_temp", f"High CPU temp ({temp}°C)!", "urgent")

    def _check_battery_steps(self, bat_pct: int, plugged: bool) -> None:
        """Emit 5% trend steps and rich 10% milestones once per direction per plug session."""
        prev = self._last_bat_pct
        crossed: list[int] = []

        if plugged:
            for m in range(5, 101, 5):
                if m in self._shown_steps:
                    continue
                if prev is None:
                    if bat_pct == m:
                        crossed.append(m)
                elif prev < m <= bat_pct:
                    crossed.append(m)
            if crossed:
                target = max(crossed)
                for m in crossed:
                    self._shown_steps.add(m)
                    if m % 10 == 0:
                        self._shown_charging_milestones.add(m)
                if target % 10 == 0:
                    msg, mood_hint = CHARGING_MILESTONE_MESSAGES.get(target, (f"Charging {bat_pct}% ⚡", "happy"))
                    full_msg = f"{msg} ({bat_pct}%)"
                    self.charging_milestone.emit(target, bat_pct, full_msg, mood_hint)
                    self.battery_step_reached.emit(target, bat_pct, True, full_msg, mood_hint, False)
                else:
                    self.battery_step_reached.emit(
                        target,
                        bat_pct,
                        True,
                        f"Charging: {bat_pct}% and climbing ⚡",
                        "happy",
                        False,
                    )
        else:
            for m in range(5, 101, 5):
                if m in self._shown_steps:
                    continue
                if prev is not None and bat_pct <= m < prev:
                    crossed.append(m)
            if crossed:
                target = min(crossed)
                for m in crossed:
                    self._shown_steps.add(m)
                is_low = bat_pct <= 20
                self.battery_step_reached.emit(
                    target,
                    bat_pct,
                    False,
                    f"Battery dropping: {bat_pct}% 🪫",
                    "surprised" if is_low else "concerned",
                    is_low,
                )

    def _check_charging_milestones(self, bat_pct: int) -> None:
        """Backward-compatible wrapper for 10% milestone check."""
        self._check_battery_steps(bat_pct, plugged=True)
