"""Settings dialog for Pixel Cat (Phase 1, 2, and 3)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.personality_manager import PERSONALITY_PROFILES, PersonalityType
from utils.config_manager import ConfigManager


class SettingsWindow(QDialog):
    """Tabbed configuration UI accessible from the system tray."""

    settings_saved = Signal()
    toggle_visibility_requested = Signal()
    exit_requested = Signal()
    reset_mood_requested = Signal()
    reset_history_requested = Signal()
    reset_spatial_requested = Signal()
    reset_adaptive_requested = Signal()
    clear_stats_requested = Signal()
    export_data_requested = Signal()
    backup_db_requested = Signal()

    def __init__(self, config: ConfigManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Pixel Cat - Settings")
        self.setMinimumWidth(420)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self._build_ui()
        self.load_from_config()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        tabs = QTabWidget(self)
        root.addWidget(tabs)

        # --- Tab 1: General & Personality ---
        tab_general = QWidget(self)
        gen_layout = QVBoxLayout(tab_general)

        pers_box = QGroupBox("Personality & Interaction", tab_general)
        pers_layout = QVBoxLayout(pers_box)
        pers_form = QFormLayout()
        self._combo_personality = QComboBox(tab_general)
        for pt in PersonalityType:
            self._combo_personality.addItem(PERSONALITY_PROFILES[pt].display_name, pt.value)
        self._combo_personality.currentIndexChanged.connect(self._update_personality_preview)
        pers_form.addRow("Personality:", self._combo_personality)

        self._spin_dialogue_freq = QSpinBox(tab_general)
        self._spin_dialogue_freq.setRange(2, 120)
        self._spin_dialogue_freq.setSuffix(" min")
        pers_form.addRow("Unsolicited chat freq:", self._spin_dialogue_freq)
        pers_layout.addLayout(pers_form)

        self._lbl_pers_preview = QLabel("", tab_general)
        self._lbl_pers_preview.setWordWrap(True)
        self._lbl_pers_preview.setStyleSheet("color: #555; font-style: italic;")
        pers_layout.addWidget(self._lbl_pers_preview)

        self._chk_petting = QCheckBox("Enable petting reactions", tab_general)
        self._chk_cursor_games = QCheckBox("Enable cursor games & chasing", tab_general)
        self._chk_conversations = QCheckBox("Enable random conversations", tab_general)
        self._chk_effects = QCheckBox("Enable visual effects (hearts, stars)", tab_general)
        for chk in (self._chk_petting, self._chk_cursor_games, self._chk_conversations, self._chk_effects):
            pers_layout.addWidget(chk)

        reset_row = QHBoxLayout()
        btn_reset_mood = QPushButton("Reset Mood", tab_general)
        btn_reset_hist = QPushButton("Reset History", tab_general)
        btn_reset_mood.clicked.connect(self.reset_mood_requested.emit)
        btn_reset_hist.clicked.connect(self.reset_history_requested.emit)
        reset_row.addWidget(btn_reset_mood)
        reset_row.addWidget(btn_reset_hist)
        pers_layout.addLayout(reset_row)
        gen_layout.addWidget(pers_box)

        features_box = QGroupBox("Activity & Reminders", tab_general)
        features_layout = QVBoxLayout(features_box)
        self._chk_cursor = QCheckBox("Enable cursor reactions", tab_general)
        self._chk_typing = QCheckBox("Enable typing reactions (privacy-safe)", tab_general)
        self._chk_reminders = QCheckBox("Enable reminders", tab_general)
        self._chk_greetings = QCheckBox("Enable time-based greetings", tab_general)
        self._chk_dnd = QCheckBox("Do Not Disturb (suppress alerts & popups)", tab_general)
        self._chk_debug = QCheckBox("Show Debug Overlay (FSM state & EventBus)", tab_general)
        for chk in (self._chk_cursor, self._chk_typing, self._chk_reminders, self._chk_greetings, self._chk_dnd, self._chk_debug):
            features_layout.addWidget(chk)
        gen_layout.addWidget(features_box)

        fun_box = QGroupBox("Fun & Study Features", tab_general)
        fun_layout = QVBoxLayout(fun_box)
        self._chk_viva = QCheckBox("Viva mode (silent stare -> coding question)", tab_general)
        self._chk_paste_judge = QCheckBox("Copy-paste judge (witty comments on paste bursts)", tab_general)
        self._chk_chai = QCheckBox("Chai break (tiny cup + message after long work)", tab_general)
        self._chk_festival = QCheckBox("Festival mode (Uttarayan Jan 14 kite chase)", tab_general)
        self._chk_exam_cd = QCheckBox("Exam countdown seriousness (uses Calendar)", tab_general)
        self._chk_stuck_helper = QCheckBox("Stuck helper after long focus session", tab_general)
        for chk in (
            self._chk_viva,
            self._chk_paste_judge,
            self._chk_chai,
            self._chk_festival,
            self._chk_exam_cd,
            self._chk_stuck_helper,
        ):
            fun_layout.addWidget(chk)
        gen_layout.addWidget(fun_box)

        timing_box = QGroupBox("Sleep & Quiet Hours", tab_general)
        form = QFormLayout(timing_box)
        self._spin_sleep = QSpinBox(tab_general)
        self._spin_sleep.setRange(1, 120)
        self._spin_sleep.setSuffix(" min")
        form.addRow("Sleep threshold:", self._spin_sleep)

        self._spin_reminder = QSpinBox(tab_general)
        self._spin_reminder.setRange(5, 240)
        self._spin_reminder.setSuffix(" min")
        form.addRow("Reminder frequency:", self._spin_reminder)

        self._chk_quiet = QCheckBox("Enable quiet hours", tab_general)
        form.addRow(self._chk_quiet)

        quiet_row = QHBoxLayout()
        self._edit_quiet_start = QLineEdit(tab_general)
        self._edit_quiet_start.setMaximumWidth(80)
        self._edit_quiet_end = QLineEdit(tab_general)
        self._edit_quiet_end.setMaximumWidth(80)
        quiet_row.addWidget(self._edit_quiet_start)
        quiet_row.addWidget(self._edit_quiet_end)
        quiet_row.addStretch()
        form.addRow("Quiet hours (HH:MM):", quiet_row)

        hk_row = QHBoxLayout()
        self._edit_cmd_hotkey = QKeySequenceEdit(tab_general)
        self._edit_cmd_hotkey.setMaximumSequenceLength(1)
        btn_hk_reset = QPushButton("Reset", tab_general)
        btn_hk_reset.clicked.connect(
            lambda: self._edit_cmd_hotkey.setKeySequence(QKeySequence("Ctrl+Shift+Space"))
        )
        hk_row.addWidget(self._edit_cmd_hotkey)
        hk_row.addWidget(btn_hk_reset)
        form.addRow("Command Box shortcut:", hk_row)

        gen_layout.addWidget(timing_box)
        tabs.addTab(tab_general, "General")

        # --- Tab 2: Focus & Tasks ---
        tab_focus = QWidget(self)
        ft_layout = QVBoxLayout(tab_focus)

        focus_box = QGroupBox("Pomodoro & Focus", tab_focus)
        ff = QFormLayout(focus_box)
        self._spin_focus_min = QSpinBox(tab_focus)
        self._spin_focus_min.setRange(1, 120)
        self._spin_focus_min.setSuffix(" min")
        self._spin_short_min = QSpinBox(tab_focus)
        self._spin_short_min.setRange(1, 60)
        self._spin_short_min.setSuffix(" min")
        self._spin_long_min = QSpinBox(tab_focus)
        self._spin_long_min.setRange(1, 90)
        self._spin_long_min.setSuffix(" min")
        self._spin_long_int = QSpinBox(tab_focus)
        self._spin_long_int.setRange(2, 10)
        self._chk_focus_auto = QCheckBox("Auto-transition focus & breaks", tab_focus)
        self._chk_focus_rem = QCheckBox("Show focus notifications", tab_focus)
        ff.addRow("Focus duration:", self._spin_focus_min)
        ff.addRow("Short break:", self._spin_short_min)
        ff.addRow("Long break:", self._spin_long_min)
        ff.addRow("Long break after:", self._spin_long_int)
        ff.addRow(self._chk_focus_auto)
        ff.addRow(self._chk_focus_rem)
        ft_layout.addWidget(focus_box)

        task_box = QGroupBox("Tasks", tab_focus)
        tf = QFormLayout(task_box)
        self._spin_task_rem = QSpinBox(tab_focus)
        self._spin_task_rem.setRange(0, 240)
        self._spin_task_rem.setSuffix(" min before")
        self._combo_task_prio = QComboBox(tab_focus)
        self._combo_task_prio.addItems(["low", "medium", "high"])
        self._chk_task_rem = QCheckBox("Enable task reminders", tab_focus)
        tf.addRow("Default reminder:", self._spin_task_rem)
        tf.addRow("Default priority:", self._combo_task_prio)
        tf.addRow(self._chk_task_rem)
        ft_layout.addWidget(task_box)
        ft_layout.addStretch()
        tabs.addTab(tab_focus, "Focus & Tasks")

        # --- Tab 3: System & Calendar ---
        tab_sys = QWidget(self)
        sc_layout = QVBoxLayout(tab_sys)

        sys_box = QGroupBox("Laptop System Awareness", tab_sys)
        sf = QFormLayout(sys_box)
        self._spin_sys_freq = QSpinBox(tab_sys)
        self._spin_sys_freq.setRange(3, 60)
        self._spin_sys_freq.setSuffix(" sec")
        self._chk_bat_alerts = QCheckBox("Battery alerts (<20%, <10%, <5%)", tab_sys)
        self._chk_cpu_alerts = QCheckBox("Sustained high CPU alerts", tab_sys)
        self._chk_ram_alerts = QCheckBox("Sustained high RAM alerts", tab_sys)
        self._chk_disk_alerts = QCheckBox("Low disk space alerts (<10% free)", tab_sys)
        self._chk_temp_alerts = QCheckBox("Temperature alerts (when supported)", tab_sys)
        sf.addRow("CPU/RAM poll interval:", self._spin_sys_freq)
        for chk in (self._chk_bat_alerts, self._chk_cpu_alerts, self._chk_ram_alerts, self._chk_disk_alerts, self._chk_temp_alerts):
            sf.addRow(chk)
        sc_layout.addWidget(sys_box)

        cal_box = QGroupBox("Calendar", tab_sys)
        cf = QFormLayout(cal_box)
        self._spin_cal_rem = QSpinBox(tab_sys)
        self._spin_cal_rem.setRange(0, 120)
        self._spin_cal_rem.setSuffix(" min before")
        self._chk_cal_rem = QCheckBox("Enable calendar event reminders", tab_sys)
        cf.addRow("Default event reminder:", self._spin_cal_rem)
        cf.addRow(self._chk_cal_rem)
        sc_layout.addWidget(cal_box)
        sc_layout.addStretch()
        tabs.addTab(tab_sys, "System & Calendar")

        # --- Tab 4: Privacy & Data ---
        tab_priv = QWidget(self)
        pv_layout = QVBoxLayout(tab_priv)
        self._chk_sys_mon = QCheckBox("Enable system monitoring (local only)", tab_priv)
        self._chk_store_hist = QCheckBox("Store focus productivity history", tab_priv)
        self._chk_adaptive = QCheckBox("Enable adaptive local behaviour learning", tab_priv)
        pv_layout.addWidget(self._chk_sys_mon)
        pv_layout.addWidget(self._chk_store_hist)
        pv_layout.addWidget(self._chk_adaptive)

        btn_clear_stats = QPushButton("Clear Productivity Statistics", tab_priv)
        btn_reset_spatial = QPushButton("Reset Spatial Memory (Favourite Spots)", tab_priv)
        btn_reset_adaptive = QPushButton("Reset Adaptive Preferences", tab_priv)
        btn_export = QPushButton("Export User Data (JSON)...", tab_priv)
        btn_backup = QPushButton("Back Up Local Database...", tab_priv)
        btn_clear_stats.clicked.connect(self.clear_stats_requested.emit)
        btn_reset_spatial.clicked.connect(self.reset_spatial_requested.emit)
        btn_reset_adaptive.clicked.connect(self.reset_adaptive_requested.emit)
        btn_export.clicked.connect(self.export_data_requested.emit)
        btn_backup.clicked.connect(self.backup_db_requested.emit)
        pv_layout.addWidget(btn_clear_stats)
        pv_layout.addWidget(btn_reset_spatial)
        pv_layout.addWidget(btn_reset_adaptive)
        pv_layout.addWidget(btn_export)
        pv_layout.addWidget(btn_backup)
        pv_layout.addStretch()
        tabs.addTab(tab_priv, "Privacy & Data")

        # Quick controls + Save / Cancel
        ctrl_row = QHBoxLayout()
        self._btn_toggle = QPushButton("Show / Hide Cat", self)
        self._btn_exit = QPushButton("Exit App", self)
        self._btn_toggle.clicked.connect(self.toggle_visibility_requested.emit)
        self._btn_exit.clicked.connect(self._on_exit_clicked)
        ctrl_row.addWidget(self._btn_toggle)
        ctrl_row.addWidget(self._btn_exit)
        root.addLayout(ctrl_row)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("Cancel", self)
        btn_save = QPushButton("Save", self)
        btn_save.setDefault(True)
        btn_cancel.clicked.connect(self.reject)
        btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def _update_personality_preview(self) -> None:
        key = self._combo_personality.currentData()
        for pt, profile in PERSONALITY_PROFILES.items():
            if pt.value == key:
                self._lbl_pers_preview.setText(profile.description)
                return

    def load_from_config(self) -> None:
        active_pers = str(self._config.get("personality", "active", "friendly")).lower()
        idx = self._combo_personality.findData(active_pers)
        self._combo_personality.setCurrentIndex(max(0, idx))
        self._update_personality_preview()

        self._spin_dialogue_freq.setValue(max(2, int(self._config.get("dialogue", "unsolicited_frequency_minutes", 15))))
        self._chk_petting.setChecked(bool(self._config.get("features", "petting_reactions", True)))
        self._chk_cursor_games.setChecked(bool(self._config.get("features", "cursor_games", True)))
        self._chk_conversations.setChecked(bool(self._config.get("features", "random_conversations", True)))
        self._chk_effects.setChecked(bool(self._config.get("features", "visual_effects", True)))

        self._chk_cursor.setChecked(bool(self._config.get("features", "cursor_reactions", True)))
        self._chk_typing.setChecked(bool(self._config.get("features", "typing_reactions", True)))
        self._chk_reminders.setChecked(bool(self._config.get("features", "reminders", True)))
        self._chk_greetings.setChecked(bool(self._config.get("features", "time_greetings", True)))
        self._chk_dnd.setChecked(bool(self._config.get("features", "do_not_disturb", False)))
        self._chk_debug.setChecked(bool(self._config.get("features", "debug_overlay", False)))
        self._chk_viva.setChecked(bool(self._config.get("features", "viva_mode_enabled", True)))
        self._chk_paste_judge.setChecked(bool(self._config.get("features", "copy_paste_judge_enabled", True)))
        self._chk_chai.setChecked(bool(self._config.get("features", "chai_break_enabled", True)))
        self._chk_festival.setChecked(bool(self._config.get("features", "festival_mode_enabled", True)))
        self._chk_exam_cd.setChecked(bool(self._config.get("features", "exam_countdown_enabled", True)))
        self._chk_stuck_helper.setChecked(bool(self._config.get("features", "stuck_helper_enabled", True)))

        sleep_sec = int(self._config.get("idle", "sleep_threshold_seconds", 300))
        self._spin_sleep.setValue(max(1, sleep_sec // 60))
        self._spin_reminder.setValue(max(5, int(self._config.get("reminders", "frequency_minutes", 45))))
        self._chk_quiet.setChecked(bool(self._config.get("reminders", "quiet_hours_enabled", True)))
        self._edit_quiet_start.setText(str(self._config.get("reminders", "quiet_hours_start", "22:00")))
        self._edit_quiet_end.setText(str(self._config.get("reminders", "quiet_hours_end", "07:00")))
        self._edit_cmd_hotkey.setKeySequence(
            QKeySequence(str(self._config.get("hotkeys", "command_box", "Ctrl+Shift+Space")))
        )

        # Phase 3
        self._spin_focus_min.setValue(max(1, int(self._config.get("focus", "focus_minutes", 25))))
        self._spin_short_min.setValue(max(1, int(self._config.get("focus", "short_break_minutes", 5))))
        self._spin_long_min.setValue(max(1, int(self._config.get("focus", "long_break_minutes", 15))))
        self._spin_long_int.setValue(max(2, int(self._config.get("focus", "long_break_interval", 4))))
        self._chk_focus_auto.setChecked(bool(self._config.get("focus", "auto_transition", True)))
        self._chk_focus_rem.setChecked(bool(self._config.get("focus", "focus_reminders", True)))

        self._spin_task_rem.setValue(max(0, int(self._config.get("tasks", "default_reminder_minutes", 15))))
        self._combo_task_prio.setCurrentText(str(self._config.get("tasks", "default_priority", "medium")))
        self._chk_task_rem.setChecked(bool(self._config.get("tasks", "reminders_enabled", True)))

        self._spin_sys_freq.setValue(max(3, int(self._config.get("system", "poll_interval_seconds", 8))))
        self._chk_bat_alerts.setChecked(bool(self._config.get("system", "battery_alerts", True)))
        self._chk_cpu_alerts.setChecked(bool(self._config.get("system", "cpu_alerts", True)))
        self._chk_ram_alerts.setChecked(bool(self._config.get("system", "ram_alerts", True)))
        self._chk_disk_alerts.setChecked(bool(self._config.get("system", "disk_alerts", True)))
        self._chk_temp_alerts.setChecked(bool(self._config.get("system", "temp_alerts", True)))

        self._spin_cal_rem.setValue(max(0, int(self._config.get("calendar", "default_reminder_minutes", 15))))
        self._chk_cal_rem.setChecked(bool(self._config.get("calendar", "reminders_enabled", True)))

        self._chk_sys_mon.setChecked(bool(self._config.get("privacy", "system_monitoring_enabled", True)))
        self._chk_store_hist.setChecked(bool(self._config.get("privacy", "store_productivity_history", True)))
        self._chk_adaptive.setChecked(bool(self._config.get("features", "adaptive_learning_enabled", True)))

    def _on_save(self) -> None:
        sleep_sec = self._spin_sleep.value() * 60
        sleepy_sec = max(30, int(sleep_sec * 0.4))
        self._config.update_from_dict(
            {
                "personality": {
                    "active": self._combo_personality.currentData() or "friendly",
                },
                "dialogue": {
                    "unsolicited_frequency_minutes": self._spin_dialogue_freq.value(),
                },
                "features": {
                    "cursor_reactions": self._chk_cursor.isChecked(),
                    "typing_reactions": self._chk_typing.isChecked(),
                    "reminders": self._chk_reminders.isChecked(),
                    "time_greetings": self._chk_greetings.isChecked(),
                    "petting_reactions": self._chk_petting.isChecked(),
                    "cursor_games": self._chk_cursor_games.isChecked(),
                    "random_conversations": self._chk_conversations.isChecked(),
                    "visual_effects": self._chk_effects.isChecked(),
                    "do_not_disturb": self._chk_dnd.isChecked(),
                    "debug_overlay": self._chk_debug.isChecked(),
                    "adaptive_learning_enabled": self._chk_adaptive.isChecked(),
                    "viva_mode_enabled": self._chk_viva.isChecked(),
                    "copy_paste_judge_enabled": self._chk_paste_judge.isChecked(),
                    "chai_break_enabled": self._chk_chai.isChecked(),
                    "festival_mode_enabled": self._chk_festival.isChecked(),
                    "exam_countdown_enabled": self._chk_exam_cd.isChecked(),
                    "stuck_helper_enabled": self._chk_stuck_helper.isChecked(),
                },
                "idle": {
                    "sleepy_threshold_seconds": sleepy_sec,
                    "sleep_threshold_seconds": sleep_sec,
                },
                "reminders": {
                    "frequency_minutes": self._spin_reminder.value(),
                    "quiet_hours_enabled": self._chk_quiet.isChecked(),
                    "quiet_hours_start": self._edit_quiet_start.text().strip() or "22:00",
                    "quiet_hours_end": self._edit_quiet_end.text().strip() or "07:00",
                },
                "focus": {
                    "focus_minutes": self._spin_focus_min.value(),
                    "short_break_minutes": self._spin_short_min.value(),
                    "long_break_minutes": self._spin_long_min.value(),
                    "long_break_interval": self._spin_long_int.value(),
                    "auto_transition": self._chk_focus_auto.isChecked(),
                    "focus_reminders": self._chk_focus_rem.isChecked(),
                },
                "tasks": {
                    "default_reminder_minutes": self._spin_task_rem.value(),
                    "default_priority": self._combo_task_prio.currentText(),
                    "reminders_enabled": self._chk_task_rem.isChecked(),
                },
                "system": {
                    "poll_interval_seconds": self._spin_sys_freq.value(),
                    "battery_alerts": self._chk_bat_alerts.isChecked(),
                    "cpu_alerts": self._chk_cpu_alerts.isChecked(),
                    "ram_alerts": self._chk_ram_alerts.isChecked(),
                    "disk_alerts": self._chk_disk_alerts.isChecked(),
                    "temp_alerts": self._chk_temp_alerts.isChecked(),
                },
                "calendar": {
                    "default_reminder_minutes": self._spin_cal_rem.value(),
                    "reminders_enabled": self._chk_cal_rem.isChecked(),
                },
                "privacy": {
                    "system_monitoring_enabled": self._chk_sys_mon.isChecked(),
                    "store_productivity_history": self._chk_store_hist.isChecked(),
                },
                "hotkeys": {
                    "command_box": self._edit_cmd_hotkey.keySequence().toString(
                        QKeySequence.SequenceFormat.PortableText
                    ).strip()
                    or "Ctrl+Shift+Space",
                },
            }
        )
        self.settings_saved.emit()
        self.accept()

    def _on_exit_clicked(self) -> None:
        self.close()
        self.exit_requested.emit()
