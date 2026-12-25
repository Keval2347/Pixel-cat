"""Entry point for Pixel Cat - Phase 1, Phase 2, Phase 3, and Agile/Event Upgrade."""

from __future__ import annotations

import ctypes
from pathlib import Path
import sys

from PySide6.QtCore import QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from assets.generate_sprites import generate_all_assets
from core.activity_monitor import ActivityMonitor
from core.adaptive_preferences import AdaptivePreferences
from core.behaviour_memory import BehaviourMemory
from core.behaviour_scheduler import BehaviourScheduler
from core.calendar_manager import CalendarManager
from core.command_executor import CommandExecutor
from core.command_parser import CommandParser
from core.dialogue_manager import DialogueManager
from core.energy_manager import EnergyManager
from core.environment_monitor import EnvironmentMonitor
from core.event_bus import EventBus, EventPriority
from core.focus_manager import FocusManager
from core.fun_features import FunFeaturesManager
from core.hotkey_manager import GlobalHotkeyManager
from core.interaction_manager import InteractionManager
from core.mood_engine import MoodEngine
from core.movement_physics import MovementPhysics
from core.notification_manager import NotificationManager, NotifyPriority
from core.personality_manager import PersonalityManager
from core.productivity_manager import ProductivityManager
from core.spatial_memory import SpatialMemory
from core.state_machine import CatState, CatStateMachine
from core.stuck_helper import StuckHelperManager
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from core.wellbeing_manager import WellbeingManager
from data.database import DatabaseManager
from ui.animation_controller import AnimationController
from ui.command_box import CommandBox
from ui.debug_overlay import DebugOverlay
from ui.effects_controller import EffectsController
from ui.pet_window import PetWindow
from ui.pomodoro_hud import PomodoroHUD
from ui.productivity_hub import ProductivityHub
from ui.report_card_window import DailyReportCardDialog
from ui.settings_window import SettingsWindow
from ui.speech_bubble import SpeechBubble
from ui.stuck_helper_dialog import StuckHelperDialog
from ui.task_window import QuickTaskDialog
from ui.tray_manager import TrayManager
from utils.behavior_config import BehaviorConfig
from utils.config_manager import ConfigManager
from utils.logger import setup_logger
from utils.paths import resource_base_dir, writable_data_dir

ERROR_ALREADY_EXISTS = 183


def acquire_single_instance_mutex(name: str = "PixelCatDesktopCompanionMutex") -> object | None:
    """Return a Win32 mutex handle, or None if another instance is already running."""
    if sys.platform != "win32":
        return object()
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        ctypes.windll.kernel32.CloseHandle(handle)
        return None
    return handle


def main() -> int:
    mutex = acquire_single_instance_mutex()
    if mutex is None:
        return 0

    res_dir = resource_base_dir()
    data_dir = writable_data_dir()
    assets_dir = res_dir / "assets"
    dialogues_path = res_dir / "config" / "dialogues.json"
    config_path = data_dir / "config" / "settings.json"
    memory_path = data_dir / "config" / "memory.json"
    spatial_path = data_dir / "config" / "spatial_memory.json"
    adaptive_path = data_dir / "config" / "adaptive_prefs.json"
    db_path = data_dir / "data" / "pixel_cat.db"
    log_dir = data_dir / "logs"

    logger = setup_logger(log_dir=log_dir)
    logger.info("Starting Pixel Cat...")

    if (
        not (assets_dir / "animations.json").exists()
        or not (assets_dir / "effects").exists()
        or not (assets_dir / "effects" / "chai_0.png").exists()
        or not (assets_dir / "effects" / "kite_0.png").exists()
    ):
        logger.info("Generating pixel-art assets...")
        generate_all_assets(assets_dir)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Pixel Cat")

    config = ConfigManager(config_path)
    behavior_cfg = BehaviorConfig.from_config_manager(config)
    db = DatabaseManager(db_path)
    memory = BehaviourMemory(memory_path)
    spatial_memory = SpatialMemory(
        spatial_path,
        cell_size_px=behavior_cfg.spatial_cell_size_px,
        favourite_threshold=behavior_cfg.spatial_favourite_threshold_visits,
        avoid_radius_px=behavior_cfg.spatial_avoid_radius_px,
    )
    adaptive_prefs = AdaptivePreferences(adaptive_path, config, behavior_cfg)
    personality_mgr = PersonalityManager(config)
    mood_engine = MoodEngine(initial_mood=memory.mood)
    energy_mgr = EnergyManager(initial_energy=memory.energy)
    state_machine = CatStateMachine()
    event_bus = EventBus()
    movement_physics = MovementPhysics(behavior_cfg)
    behaviour_scheduler = BehaviourScheduler(
        behavior_cfg,
        personality_mgr,
        mood_engine,
        energy_mgr,
        adaptive_prefs=adaptive_prefs,
    )
    env_monitor = EnvironmentMonitor(config, behavior_cfg, event_bus)

    anim_controller = AnimationController(assets_dir)
    effects_controller = EffectsController(assets_dir, config)
    effects_controller.set_tail_style(mood_engine.tail_style)

    pet_window = PetWindow(config, state_machine, anim_controller, effects_controller=effects_controller)
    speech_bubble = SpeechBubble()
    pomodoro_hud = PomodoroHUD()
    debug_overlay = DebugOverlay()
    tray = TrayManager(assets_dir)
    settings_dialog: list[SettingsWindow | None] = [None]

    monitor_ref: list[ActivityMonitor | None] = [None]

    dialogue_mgr = DialogueManager(
        dialogues_path=dialogues_path,
        config=config,
        personality=personality_mgr,
        memory=memory,
        can_interrupt_fn=lambda: monitor_ref[0].can_interrupt() if monitor_ref[0] else True,
    )

    interaction_mgr = InteractionManager(
        config=config,
        state_machine=state_machine,
        mood_engine=mood_engine,
        personality=personality_mgr,
        energy=energy_mgr,
        memory=memory,
        dialogue=dialogue_mgr,
    )

    activity_monitor = ActivityMonitor(
        config=config,
        state_machine=state_machine,
        cat_geometry_fn=pet_window.geometry,
        personality=personality_mgr,
        mood_engine=mood_engine,
        energy_manager=energy_mgr,
        dialogue_manager=dialogue_mgr,
        behavior_config=behavior_cfg,
        event_bus=event_bus,
        behaviour_scheduler=behaviour_scheduler,
        movement_physics=movement_physics,
        spatial_memory=spatial_memory,
        environment_monitor=env_monitor,
        adaptive_prefs=adaptive_prefs,
        db=db,
    )
    monitor_ref[0] = activity_monitor

    notification_mgr = NotificationManager(
        config=config,
        is_typing_fn=lambda: state_machine.state == CatState.TYPING,
        is_fullscreen_fn=activity_monitor._idle_detector.is_foreground_fullscreen,
        behavior_config=behavior_cfg,
    )
    focus_mgr = FocusManager(db, config)
    task_mgr = TaskManager(db, config)
    calendar_mgr = CalendarManager(db, config)
    system_mon = SystemMonitor(config)
    wellbeing_mgr = WellbeingManager(db, activity_monitor._idle_detector.get_idle_seconds, config)
    stuck_mgr = StuckHelperManager(db, config)
    fun_mgr = FunFeaturesManager(
        config=config,
        state_machine=state_machine,
        mood_engine=mood_engine,
        effects=effects_controller,
        notifications=notification_mgr,
        can_interrupt_fn=activity_monitor.can_interrupt,
    )

    productivity_mgr = ProductivityManager(
        config=config,
        state_machine=state_machine,
        mood_engine=mood_engine,
        personality=personality_mgr,
        effects=effects_controller,
        notifications=notification_mgr,
        focus=focus_mgr,
        tasks=task_mgr,
        calendar=calendar_mgr,
        system=system_mon,
    )

    hub = ProductivityHub(config, focus_mgr, task_mgr, calendar_mgr, system_mon, wellbeing_mgr)
    hub.task_completed_by_user.connect(productivity_mgr.on_task_completed_by_user)

    fun_mgr.kite_chase_requested.connect(activity_monitor.trigger_kite_chase)
    activity_monitor.clipboard_shortcut_seen.connect(fun_mgr.on_clipboard_action)
    wellbeing_mgr.stats_updated.connect(
        lambda: fun_mgr.on_activity_streak(wellbeing_mgr.get_summary()["current_streak_seconds"])
    )
    focus_mgr.session_completed.connect(
        lambda stype, _auto: fun_mgr.on_focus_completed(focus_mgr.last_completed_minutes)
        if stype == "focus"
        else None
    )
    productivity_mgr.stuck_helper_requested.connect(
        lambda mins: QTimer.singleShot(450, lambda: StuckHelperDialog(stuck_mgr, mins).exec())
    )

    # Wire state machine & 60 FPS activity monitor -> UI
    def _push_debug() -> None:
        if debug_overlay.isVisible():
            snap = activity_monitor.get_debug_snapshot()
            snap["monitor"] = pet_window.current_monitor_name()
            debug_overlay.update_details(snap)

    def on_state_changed(new_state: str, prev_state: str) -> None:
        anim_controller.set_state(new_state, prev_state)
        debug_overlay.update_fsm(state_machine.mode.value, new_state, state_machine.priority)
        _push_debug()

    state_machine.state_changed.connect(on_state_changed)
    event_bus.queue_changed.connect(debug_overlay.update_queue)
    energy_mgr.energy_tier_changed.connect(
        lambda tier: event_bus.publish("ENERGY_LEVEL_CHANGED", {"tier": tier}, priority=EventPriority.LOW)
    )

    activity_monitor.eye_target_changed.connect(anim_controller.set_eye_offset)
    activity_monitor.facing_changed.connect(anim_controller.set_facing_left)
    activity_monitor.running_changed.connect(anim_controller.set_running)
    activity_monitor.physics_updated.connect(anim_controller.set_physics)
    activity_monitor.move_requested.connect(pet_window.move_by)
    activity_monitor.move_to_requested.connect(pet_window.move_to)
    activity_monitor.reclamp_requested.connect(pet_window.ensure_on_valid_screen)
    activity_monitor.debug_updated.connect(
        lambda d: debug_overlay.update_details({**d, "monitor": pet_window.current_monitor_name()})
        if debug_overlay.isVisible()
        else None
    )
    debug_overlay.trigger_behaviour_requested.connect(activity_monitor.trigger_autonomous_behaviour)

    def on_test_event(kind: str) -> None:
        if kind == "notification":
            event_bus.publish("notification", {"source": "debug"}, priority=EventPriority.NORMAL)
            notification_mgr.send("New notification detected!", priority=NotifyPriority.HIGH, duration_ms=4000, effect_hint="exclamation")
        elif kind == "tab_closed":
            event_bus.publish("tab_closed", {"source": "debug"}, priority=EventPriority.NORMAL)
        elif kind == "click":
            pt = pet_window.geometry().center()
            event_bus.publish("click", {"pos": pt, "source": "debug"}, priority=EventPriority.NORMAL)
        elif kind in ("copy", "paste"):
            event_bus.publish("clipboard_action", {"action": kind, "item_kind": "text"}, priority=EventPriority.NORMAL)
        elif kind == "plug_in":
            pct = system_mon.snapshot.get("battery_percent") or 63
            system_mon.power_plug_changed.emit(True, int(pct), f"Plugged in! Charging at {pct}% ⚡", "happy", "bolt", False)
        elif kind == "plug_out":
            pct = system_mon.snapshot.get("battery_percent") or 42
            mood = "relaxed" if pct > 50 else ("concerned" if pct >= 20 else "surprised")
            system_mon.power_plug_changed.emit(False, int(pct), f"Unplugged at {pct}% 🔋", mood, "question", pct < 20)
        elif kind == "battery_step":
            system_mon.battery_step_reached.emit(45, 45, True, "Charging: 45% and climbing ⚡", "happy", False)

    debug_overlay.trigger_test_event_requested.connect(on_test_event)

    def on_event_feedback(badge_text: str, effect_hint: str, _reacted: bool) -> None:
        if effect_hint:
            effects_controller.show_effect(effect_hint, 1300)
        if badge_text and pet_window.isVisible():
            pet_window.show_event_badge(badge_text, 1800)

    activity_monitor.event_feedback.connect(on_event_feedback)
    env_monitor.power_status_changed.connect(system_mon.on_power_event)
    activity_monitor.typing_feedback.connect(anim_controller.set_typing_feedback)
    activity_monitor.typing_ended.connect(anim_controller.clear_typing_feedback)
    activity_monitor.sleep_state_changed.connect(tray.set_sleeping)
    activity_monitor.sleep_state_changed.connect(
        lambda sleeping: wellbeing_mgr.record_sleep_entered() if sleeping else None
    )

    def show_speech(text: str, dur: int) -> None:
        if pet_window.isVisible():
            speech_bubble.show_message(text, pet_window.geometry(), dur)

    def on_central_notification(text: str, dur: int, _mood: str, effect_hint: str) -> None:
        if effect_hint:
            effects_controller.show_effect(effect_hint, 1400)
        show_speech(text, dur)

    def on_important_alert(alert_id: str, text: str, effect_hint: str) -> None:
        if effect_hint:
            effects_controller.show_effect(effect_hint, 2000)
        meta = notification_mgr.get_alert_meta(alert_id)
        if pet_window.isVisible():
            activity_monitor.start_alert_pester(alert_id, priority_level=meta["priority_level"])
            speech_bubble.show_important_alert(
                alert_id,
                text,
                pet_window.geometry(),
                priority_level=meta["priority_level"],
                ack_label=meta["ack_label"],
            )

    def is_cursor_near_alert() -> bool:
        margin = behavior_cfg.alert_hover_freeze_margin_px
        cursor_pt = QCursor.pos()
        if speech_bubble.isVisible() and speech_bubble.geometry().adjusted(-margin, -margin, margin, margin).contains(cursor_pt):
            return True
        if pet_window.isVisible() and pet_window.geometry().adjusted(-margin, -margin, margin, margin).contains(cursor_pt):
            return True
        return False

    activity_monitor.set_alert_freeze_checker(is_cursor_near_alert)

    def on_custom_reminder_due(rem, is_missed: bool) -> None:
        prefix = "Missed reminder: " if is_missed else "Reminder: "
        notification_mgr.send_important(
            f"crem_{rem.id}",
            f"{prefix}{rem.text}",
            effect_hint="exclamation",
            priority_level=rem.priority or "normal",
            ack_label="Done",
        )

    def on_alert_acked(aid: str) -> None:
        if aid.startswith("crem_"):
            try:
                activity_monitor.reminders.complete_custom_reminder(int(aid.split("_", 1)[1]))
            except ValueError:
                pass
        notification_mgr.acknowledge_alert(aid)

    def on_alert_snoozed(aid: str) -> None:
        if aid.startswith("crem_"):
            try:
                activity_monitor.reminders.snooze_custom_reminder(int(aid.split("_", 1)[1]), minutes=5)
            except ValueError:
                pass
        notification_mgr.snooze_alert(aid)
        adaptive_prefs.record_dialogue_dismissed()

    activity_monitor.reminders.custom_reminder_due.connect(on_custom_reminder_due)
    notification_mgr.notify_requested.connect(on_central_notification)
    notification_mgr.important_alert_requested.connect(on_important_alert)
    notification_mgr.important_alert_resolved.connect(activity_monitor.stop_alert_pester)

    speech_bubble.alert_acknowledged.connect(on_alert_acked)
    speech_bubble.alert_snoozed.connect(on_alert_snoozed)

    activity_monitor.speech_requested.connect(
        lambda text, dur: notification_mgr.send(text, priority=NotifyPriority.LOW, duration_ms=dur)
    )
    activity_monitor.event_message_requested.connect(
        lambda kind, text, _eff, dur: notification_mgr.send(
            text,
            priority=NotifyPriority.NORMAL,
            dedup_key=f"ui_event_{kind}",
            dedup_cooldown_s=2.0,
            min_spacing_s=0.8,
            duration_ms=dur,
        )
    )
    dialogue_mgr.dialogue_ready.connect(
        lambda text, dur: notification_mgr.send(text, priority=NotifyPriority.NORMAL, duration_ms=dur)
    )

    pet_window.position_changed.connect(speech_bubble.follow_anchor)
    pet_window.position_changed.connect(pomodoro_hud.follow_anchor)

    # Wire Pomodoro HUD next to top of cat
    def on_focus_tick(rem: int, stype: str, status: str) -> None:
        if pet_window.isVisible():
            pomodoro_hud.update_timer(rem, stype, status, pet_window.geometry())

    def on_hud_toggle_pause() -> None:
        if focus_mgr.status == "running":
            focus_mgr.pause()
        elif focus_mgr.status == "paused":
            focus_mgr.resume()

    focus_mgr.tick.connect(on_focus_tick)
    pomodoro_hud.pause_resume_clicked.connect(on_hud_toggle_pause)
    pomodoro_hud.extend_clicked.connect(lambda: focus_mgr.extend_minutes(5))
    pomodoro_hud.reset_clicked.connect(focus_mgr.reset)
    pomodoro_hud.skip_clicked.connect(focus_mgr.skip)

    # Focus mode coordination
    def sync_focus_mode() -> None:
        is_focus = focus_mgr.status == "running" and focus_mgr.session_type == "focus"
        activity_monitor.set_focus_mode(is_focus)

    focus_mgr.session_started.connect(lambda _t: (sync_focus_mode(), adaptive_prefs.record_focus_session()))
    focus_mgr.session_paused.connect(sync_focus_mode)
    focus_mgr.session_reset.connect(sync_focus_mode)
    focus_mgr.session_completed.connect(lambda _t, _a: sync_focus_mode())

    # Wire Phase 2 interactions, mood, effects & cat clipboard reactions
    pet_window.single_clicked.connect(interaction_mgr.on_single_click)
    pet_window.double_clicked.connect(interaction_mgr.on_double_click)
    pet_window.pet_motion_detected.connect(
        lambda: adaptive_prefs.record_pet() if interaction_mgr.on_pet_motion() else None
    )
    drag_origin: list = [None]

    def _on_drag_start() -> None:
        drag_origin[0] = pet_window.pos()
        interaction_mgr.on_drag_start()

    def _on_drag_end() -> None:
        if drag_origin[0] is not None:
            spatial_memory.record_avoidance(drag_origin[0])
        spatial_memory.record_visit(pet_window.pos(), kind="sit")
        interaction_mgr.on_drag_end()

    pet_window.drag_started.connect(_on_drag_start)
    pet_window.drag_moved.connect(interaction_mgr.on_drag_move)
    pet_window.drag_ended.connect(_on_drag_end)
    pet_window.cat_clipboard_action.connect(
        lambda act: event_bus.publish("cat_clipboard", {"action": act}, priority=EventPriority.IMPORTANT)
    )

    interaction_mgr.effect_requested.connect(effects_controller.show_effect)
    mood_engine.mood_changed.connect(lambda _m, tail: effects_controller.set_tail_style(tail))
    personality_mgr.personality_changed.connect(
        lambda _p: dialogue_mgr.trigger_interactive("personality_change", min_cooldown_s=0.0)
    )

    def sync_overlays() -> None:
        dnd = bool(config.get("features", "do_not_disturb", False))
        dbg = bool(config.get("features", "debug_overlay", False))
        tray.sync_flags(dnd, dbg)
        debug_overlay.setVisible(dbg)
        if dbg:
            debug_overlay.update_fsm(state_machine.mode.value, state_machine.state.value, state_machine.priority)
            debug_overlay.update_queue(event_bus.snapshot_queue())

    def toggle_dnd() -> None:
        cur = bool(config.get("features", "do_not_disturb", False))
        config.set("features", "do_not_disturb", not cur)
        sync_overlays()

    def toggle_debug_overlay() -> None:
        cur = bool(config.get("features", "debug_overlay", False))
        config.set("features", "debug_overlay", not cur)
        sync_overlays()

    def toggle_visibility() -> None:
        visible = not pet_window.isVisible()
        pet_window.setVisible(visible)
        if not visible:
            speech_bubble.hide()
            pomodoro_hud.hide()
        elif focus_mgr.status != "idle":
            pomodoro_hud.update_timer(
                focus_mgr.remaining_seconds(), focus_mgr.session_type, focus_mgr.status, pet_window.geometry()
            )
        tray.set_cat_visible(visible)
        config.set("window", "visible", visible)

    def open_quick_task() -> None:
        QuickTaskDialog(task_mgr).exec()

    def open_report_card() -> None:
        DailyReportCardDialog(focus_mgr, task_mgr, wellbeing_mgr).exec()

    def apply_toggle_cat(visible: bool) -> None:
        pet_window.setVisible(visible)
        if not visible:
            speech_bubble.hide()
            pomodoro_hud.hide()
        tray.set_cat_visible(visible)
        config.set("window", "visible", visible)

    cmd_parser = CommandParser()
    cmd_executor = CommandExecutor(
        parser=cmd_parser,
        config=config,
        state_machine=state_machine,
        effects=effects_controller,
        reminders=activity_monitor.reminders,
        focus=focus_mgr,
        tasks=task_mgr,
        calendar=calendar_mgr,
        system=system_mon,
        wellbeing=wellbeing_mgr,
        personality=personality_mgr,
        fun=fun_mgr,
        notify_bubble_fn=lambda msg: notification_mgr.send(
            msg,
            priority=NotifyPriority.HIGH,
            dedup_key="ui_event_cmd_reply",
            dedup_cooldown_s=0.5,
            duration_ms=4200,
        ),
        open_report_fn=lambda: QTimer.singleShot(50, open_report_card),
        open_hub_fn=hub.open_tab,
        open_settings_fn=lambda: QTimer.singleShot(50, open_settings),
        toggle_cat_fn=apply_toggle_cat,
        sleep_fn=lambda: activity_monitor._enter_sleep(0.0),
        wake_fn=activity_monitor._wake_up,
        sync_overlays_fn=sync_overlays,
        apply_personality_fn=personality_mgr.set_personality,
    )
    command_box = CommandBox(cmd_executor)
    hotkey_mgr = GlobalHotkeyManager()

    def open_command_box() -> None:
        shortcut = str(config.get("hotkeys", "command_box", "Ctrl+Shift+Space"))
        anchor = pet_window.geometry() if pet_window.isVisible() else None
        command_box.open_near(anchor, shortcut_hint=shortcut)

    hotkey_mgr.activated.connect(open_command_box)

    def on_settings_saved() -> None:
        personality_mgr.set_personality(str(config.get("personality", "active", "friendly")))
        activity_monitor.apply_config()
        system_mon.apply_config()
        hotkey_mgr.register_hotkey(str(config.get("hotkeys", "command_box", "Ctrl+Shift+Space")))
        sync_overlays()

    def on_reset_mood() -> None:
        baseline = personality_mgr.profile.baseline_mood
        mood_engine.reset(baseline)
        memory.reset_mood(baseline)
        effects_controller.set_tail_style(mood_engine.tail_style)

    def on_reset_history() -> None:
        baseline = personality_mgr.profile.baseline_mood
        memory.reset_history(baseline)
        energy_mgr.reset()
        mood_engine.reset(baseline)
        effects_controller.set_tail_style(mood_engine.tail_style)

    def on_export_data() -> None:
        path_str, _ = QFileDialog.getSaveFileName(None, "Export Pixel Cat Data", "pixel_cat_export.json", "JSON (*.json)")
        if path_str:
            db.export_all_json(Path(path_str))
            QMessageBox.information(None, "Export Complete", f"Exported data to {path_str}")

    def on_backup_db() -> None:
        path_str, _ = QFileDialog.getSaveFileName(None, "Back Up Pixel Cat Database", "pixel_cat_backup.db", "SQLite DB (*.db)")
        if path_str:
            db.backup_to(Path(path_str))
            QMessageBox.information(None, "Backup Complete", f"Saved backup to {path_str}")

    def open_settings() -> None:
        if settings_dialog[0] is None:
            dlg = SettingsWindow(config)
            dlg.settings_saved.connect(on_settings_saved)
            dlg.toggle_visibility_requested.connect(toggle_visibility)
            dlg.exit_requested.connect(app.quit)
            dlg.reset_mood_requested.connect(on_reset_mood)
            dlg.reset_history_requested.connect(on_reset_history)
            dlg.reset_spatial_requested.connect(spatial_memory.reset)
            dlg.reset_adaptive_requested.connect(adaptive_prefs.reset)
            dlg.clear_stats_requested.connect(
                lambda: (focus_mgr.clear_statistics(), wellbeing_mgr.clear_statistics())
            )
            dlg.export_data_requested.connect(on_export_data)
            dlg.backup_db_requested.connect(on_backup_db)
            settings_dialog[0] = dlg
        dlg = settings_dialog[0]
        dlg.load_from_config()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    hub.settings_requested.connect(open_settings)

    tray.command_box_requested.connect(open_command_box)
    tray.productivity_requested.connect(lambda: hub.open_tab(0))
    tray.quick_task_requested.connect(open_quick_task)
    tray.report_card_requested.connect(open_report_card)
    tray.dnd_toggled.connect(toggle_dnd)
    tray.debug_overlay_toggled.connect(toggle_debug_overlay)
    tray.toggle_visibility_requested.connect(toggle_visibility)
    tray.settings_requested.connect(open_settings)
    tray.exit_requested.connect(app.quit)

    pet_window.command_box_requested.connect(open_command_box)
    pet_window.productivity_requested.connect(lambda: hub.open_tab(0))
    pet_window.quick_task_requested.connect(open_quick_task)
    pet_window.report_card_requested.connect(open_report_card)
    pet_window.dnd_toggled.connect(toggle_dnd)
    pet_window.debug_overlay_toggled.connect(toggle_debug_overlay)
    pet_window.hide_requested.connect(toggle_visibility)
    pet_window.settings_requested.connect(open_settings)
    pet_window.exit_requested.connect(app.quit)

    def cleanup() -> None:
        logger.info("Shutting down Pixel Cat...")
        hotkey_mgr.stop()
        command_box.hide()
        activity_monitor.stop()
        env_monitor.stop()
        fun_mgr.stop()
        productivity_mgr.stop()
        notification_mgr.stop()
        focus_mgr.stop()
        task_mgr.stop()
        calendar_mgr.stop()
        system_mon.stop()
        wellbeing_mgr.stop()
        anim_controller.stop()
        effects_controller.stop()
        memory.mood = mood_engine.mood.value
        memory.personality = personality_mgr.current.value
        memory.energy = energy_mgr.energy
        memory.save()
        spatial_memory.set_last_position(pet_window.pos())
        spatial_memory.save()
        adaptive_prefs.save()
        pet_window.save_position()
        speech_bubble.hide()
        pomodoro_hud.hide()
        debug_overlay.hide()
        hub.hide()
        tray.hide()
        db.close()

    app.aboutToQuit.connect(cleanup)

    # Show UI and start monitors
    initial_visible = bool(config.get("window", "visible", True))
    pet_window.setVisible(initial_visible)
    tray.set_cat_visible(initial_visible)
    tray.show()
    sync_overlays()

    def start_services() -> None:
        activity_monitor.start()
        env_monitor.start(int(pet_window.winId()))
        task_mgr.start()
        calendar_mgr.start()
        system_mon.start()
        fun_mgr.start()
        hotkey_mgr.register_hotkey(str(config.get("hotkeys", "command_box", "Ctrl+Shift+Space")))
        productivity_mgr.apply_exam_mood()
        sync_focus_mode()
        QTimer.singleShot(1800, activity_monitor.reminders.check_missed_reminders)
        if focus_mgr.status != "idle" and pet_window.isVisible():
            pomodoro_hud.update_timer(
                focus_mgr.remaining_seconds(), focus_mgr.session_type, focus_mgr.status, pet_window.geometry()
            )

    QTimer.singleShot(150, start_services)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
