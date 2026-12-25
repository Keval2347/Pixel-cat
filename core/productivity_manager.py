"""Connects Pomodoro, Tasks, Calendar, and System Awareness to Cat personality & mood."""

from __future__ import annotations

import random
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.calendar_manager import CalendarManager
from core.focus_manager import FocusManager
from core.mood_engine import Mood, MoodEngine
from core.notification_manager import NotificationManager, NotifyPriority
from core.personality_manager import PersonalityManager
from core.state_machine import CatState, CatStateMachine, Priority
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from data.models import CalendarEvent, TaskItem
from ui.effects_controller import EffectsController
from utils.config_manager import ConfigManager


class ProductivityManager(QObject):
    """Bridges Phase 3 productivity modules with Phase 1/2 cat mood, state, and notifications."""

    stuck_helper_requested = Signal(int)  # completed focus session minutes

    def __init__(
        self,
        config: ConfigManager,
        state_machine: CatStateMachine,
        mood_engine: MoodEngine,
        personality: PersonalityManager,
        effects: EffectsController,
        notifications: NotificationManager,
        focus: FocusManager,
        tasks: TaskManager,
        calendar: CalendarManager,
        system: SystemMonitor,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._sm = state_machine
        self._mood = mood_engine
        self._personality = personality
        self._effects = effects
        self._notify = notifications
        self._focus = focus
        self._tasks = tasks
        self._calendar = calendar
        self._system = system

        self._connect_signals()
        self._exam_timer = QTimer(self)
        self._exam_timer.setInterval(15 * 60 * 1000)
        self._exam_timer.timeout.connect(self.apply_exam_mood)
        self._exam_timer.start()

    def _connect_signals(self) -> None:
        self._focus.session_started.connect(self._on_focus_started)
        self._focus.session_completed.connect(self._on_focus_completed)
        self._tasks.reminder_due.connect(self._on_task_reminder)
        self._tasks.task_completed.connect(lambda tid: self._notify.acknowledge_alert(f"task_{tid}"))
        self._tasks.task_deleted.connect(lambda tid: self._notify.acknowledge_alert(f"task_{tid}"))
        self._calendar.event_reminder_due.connect(self._on_calendar_reminder)
        self._calendar.event_deleted.connect(lambda eid: self._notify.acknowledge_alert(f"event_{eid}"))
        self._calendar.events_changed.connect(self.apply_exam_mood)
        self._system.alert_triggered.connect(self._on_system_alert)
        self._system.power_plug_changed.connect(self._on_power_plug_changed)
        self._system.battery_step_reached.connect(self._on_battery_step)

    def apply_exam_mood(self, now: Optional[datetime] = None) -> Optional[dict]:
        """Make the cat look more serious as an upcoming calendar exam approaches."""
        if not self._config.get("features", "exam_countdown_enabled", True):
            return None
        exam = self._calendar.next_exam_countdown(now=now)
        if exam is None:
            return None
        seriousness = exam["seriousness"]
        days = int(exam["days_left"])
        ev = exam["event"]
        if seriousness == "critical":
            self._mood.transition(Mood.FOCUSED, intensity=0.95, force=True)
            self._safe_set_state(CatState.CONCERNED, duration_ms=3000)
            self._notify.send(
                f"Exam day TODAY: {ev.title}! Stay calm and focused.",
                priority=NotifyPriority.HIGH,
                dedup_key=f"exam_cd_{ev.id}_{days}",
                dedup_cooldown_s=3600.0,
                effect_hint="exclamation",
            )
        elif seriousness == "high":
            self._mood.transition(Mood.FOCUSED, intensity=0.9, force=True)
            self._safe_set_state(CatState.CONCERNED, duration_ms=2800)
            self._notify.send(
                f"Exam countdown: {days} day(s) until {ev.title}. Serious mode!",
                priority=NotifyPriority.NORMAL,
                dedup_key=f"exam_cd_{ev.id}_{days}",
                dedup_cooldown_s=7200.0,
            )
        elif seriousness == "medium":
            self._mood.transition(Mood.FOCUSED, intensity=0.7)
            self._safe_set_state(CatState.FOCUSED, duration_ms=2200)
        return exam

    def _on_power_plug_changed(
        self,
        plugged: bool,
        pct: int,
        message: str,
        mood_hint: str,
        effect_hint: str,
        is_important: bool,
    ) -> None:
        self._mood.transition(mood_hint, intensity=0.85, force=True)
        if plugged:
            self._safe_set_state(CatState.EXCITED, duration_ms=2600)
        elif pct < 20:
            self._safe_set_state(CatState.ALERT, duration_ms=4000)
        elif pct <= 50:
            self._safe_set_state(CatState.CONCERNED, duration_ms=2800)
        else:
            self._safe_set_state(CatState.RELAXED, duration_ms=2400)

        self._effects.show_effect(effect_hint, 2200)
        if is_important:
            self._notify.send_important(f"power_unplug_low_{pct}", message, effect_hint=effect_hint)
        else:
            self._notify.send(
                message,
                priority=NotifyPriority.HIGH,
                dedup_key=f"power_plug_{plugged}",
                dedup_cooldown_s=2.0,
                duration_ms=4000,
                mood_hint=mood_hint,
                effect_hint=effect_hint,
            )

    def _on_battery_step(
        self,
        step_pct: int,
        _exact_pct: int,
        plugged: bool,
        message: str,
        mood_hint: str,
        is_important: bool,
    ) -> None:
        self._mood.transition(mood_hint, intensity=0.8, force=True)
        if is_important:
            self._safe_set_state(CatState.CONCERNED, duration_ms=3500)
            self._effects.show_effect("exclamation", 2200)
            self._notify.send_important(f"battery_step_{step_pct}", message, effect_hint="exclamation")
            return

        state = CatState.EXCITED if (plugged and step_pct >= 50) else (CatState.HAPPY if plugged else CatState.CONCERNED)
        effect = "bolt" if plugged else "question"
        self._safe_set_state(state, duration_ms=2600)
        self._effects.show_effect(effect, 2000)
        self._notify.send(
            message,
            priority=NotifyPriority.HIGH,
            dedup_key=f"battery_step_{'chg' if plugged else 'dis'}_{step_pct}",
            dedup_cooldown_s=30.0,
            duration_ms=4000,
            mood_hint=mood_hint,
            effect_hint=effect,
        )

    def _safe_set_state(self, state: CatState, duration_ms: int = 2600) -> None:
        """Never overwrite dragging, waking, or active petting."""
        if self._sm.state in (CatState.DRAGGING, CatState.WAKING, CatState.AFFECTIONATE):
            return
        self._sm.request_state(state, Priority.REMINDER_GREETING, duration_ms=duration_ms)

    def _on_focus_started(self, session_type: str) -> None:
        pkey = self._personality.current.value
        if session_type == "focus":
            self._mood.transition(Mood.FOCUSED, intensity=0.75, force=True)
            self._safe_set_state(CatState.FOCUSED, duration_ms=3000)
            lines = {
                "friendly": "Okay! Let's concentrate together!",
                "lazy": "25 minutes? Fine... I'll watch quietly.",
                "playful": "Focus mode! Ready, set, go!",
                "sarcastic": "Focusing now? Let's see how long this lasts.",
            }
            if self._config.get("focus", "focus_reminders", True):
                self._notify.send(
                    lines.get(pkey, "Okay! Let's concentrate."),
                    priority=NotifyPriority.HIGH,
                    dedup_key="focus_start",
                    dedup_cooldown_s=10.0,
                    mood_hint="focused",
                    effect_hint="spark",
                )
        elif session_type == "short_break":
            self._mood.transition(Mood.RELAXED, intensity=0.7, force=True)
            self._safe_set_state(CatState.STRETCH, duration_ms=2400)
            if self._config.get("focus", "focus_reminders", True):
                self._notify.send(
                    "Break time! Stretch and drink some water.",
                    priority=NotifyPriority.HIGH,
                    dedup_key="short_break_start",
                    dedup_cooldown_s=10.0,
                    effect_hint="spark",
                )
        else:
            self._mood.transition(Mood.SLEEPY, intensity=0.7, force=True)
            self._safe_set_state(CatState.RELAXED, duration_ms=3000)
            if self._config.get("focus", "focus_reminders", True):
                self._notify.send(
                    "Long break! Rest your eyes and recharge.",
                    priority=NotifyPriority.HIGH,
                    dedup_key="long_break_start",
                    dedup_cooldown_s=10.0,
                    effect_hint="zzz",
                )

    def _on_focus_completed(self, session_type: str, _auto_next: bool) -> None:
        if session_type == "focus":
            self._mood.transition(Mood.HAPPY, intensity=0.9, force=True)
            self._safe_set_state(CatState.EXCITED, duration_ms=2600)
            self._effects.show_effect("star", 1600)
            if self._config.get("focus", "focus_reminders", True):
                self._notify.send(
                    "Nice work! Focus session complete!",
                    priority=NotifyPriority.HIGH,
                    dedup_key="focus_done",
                    dedup_cooldown_s=5.0,
                    effect_hint="star",
                )
            mins = max(1, int(getattr(self._focus, "last_completed_minutes", 0)))
            if mins >= 25 and self._config.get("features", "stuck_helper_enabled", True):
                self.stuck_helper_requested.emit(mins)

    def on_task_completed_by_user(self) -> None:
        self._mood.transition(Mood.HAPPY, intensity=0.8, force=True)
        self._safe_set_state(CatState.HAPPY, duration_ms=2000)
        self._effects.show_effect("star", 1200)
        self._notify.send(
            "Yay! One less thing to worry about.",
            priority=NotifyPriority.NORMAL,
            dedup_key="task_done",
            dedup_cooldown_s=15.0,
            effect_hint="star",
        )

    def _on_task_reminder(self, task: TaskItem, is_overdue: bool) -> None:
        self._mood.transition(Mood.CURIOUS, intensity=0.75)
        self._safe_set_state(CatState.CONCERNED if is_overdue else CatState.CURIOUS, duration_ms=3000)
        self._effects.show_effect("exclamation" if is_overdue else "question", 1500)
        prefix = "Overdue task: " if is_overdue else ("High priority task: " if task.priority == "high" else "Task reminder: ")
        text = f"{prefix}{task.title}"
        if task.priority == "high" or is_overdue:
            plevel = "high"
            self._notify.send_important(
                f"task_{task.id}",
                text,
                effect_hint="exclamation",
                priority_level=plevel,
                ack_label="Got it",
            )
        else:
            self._notify.send(
                text,
                priority=NotifyPriority.HIGH,
                dedup_key=f"task_{task.id}",
                dedup_cooldown_s=300.0,
                duration_ms=7000,
                effect_hint="question",
            )

    def _on_calendar_reminder(self, ev: CalendarEvent) -> None:
        self._mood.transition(Mood.CURIOUS, intensity=0.75)
        self._safe_set_state(CatState.CURIOUS, duration_ms=2800)
        self._effects.show_effect("exclamation", 1400)
        self._notify.send_important(
            f"event_{ev.id}",
            f"Scheduled ({ev.start_time}): {ev.title}",
            effect_hint="exclamation",
            priority_level="normal",
            ack_label="Got it",
        )

    def _on_system_alert(self, alert_type: str, short_msg: str, severity: str) -> None:
        if alert_type == "battery_critical":
            self._mood.transition(Mood.SURPRISED, intensity=0.95, force=True)
            self._safe_set_state(CatState.ALERT, duration_ms=5000)
            self._effects.show_effect("exclamation", 2000)
            self._notify.send_important(
                f"sys_{alert_type}",
                short_msg,
                effect_hint="exclamation",
                priority_level="critical",
                ack_label="Got it",
            )
        elif alert_type == "battery_low":
            self._mood.transition(Mood.SAD, intensity=0.75)
            self._safe_set_state(CatState.CONCERNED, duration_ms=2800)
            self._effects.show_effect("exclamation", 1500)
            self._notify.send(short_msg, priority=NotifyPriority.URGENT, dedup_key=alert_type, dedup_cooldown_s=300.0)
        elif alert_type == "charging":
            self._mood.transition(Mood.RELAXED, intensity=0.7)
            self._safe_set_state(CatState.HAPPY, duration_ms=2000)
            self._notify.send(short_msg, priority=NotifyPriority.LOW, dedup_key=alert_type, dedup_cooldown_s=120.0)
        elif alert_type == "high_cpu":
            self._mood.transition(Mood.SURPRISED, intensity=0.7)
            self._safe_set_state(CatState.CONCERNED, duration_ms=2600)
            self._notify.send(short_msg, priority=NotifyPriority.HIGH, dedup_key=alert_type, dedup_cooldown_s=600.0)
        elif alert_type == "high_ram":
            self._mood.transition(Mood.CONFUSED if hasattr(Mood, "CONFUSED") else Mood.CURIOUS, intensity=0.7)
            self._safe_set_state(CatState.CONFUSED, duration_ms=2600)
            self._notify.send(short_msg, priority=NotifyPriority.HIGH, dedup_key=alert_type, dedup_cooldown_s=600.0)
        else:
            prio = NotifyPriority.URGENT if severity == "urgent" else NotifyPriority.HIGH
            self._safe_set_state(CatState.CONCERNED, duration_ms=2500)
            self._notify.send(short_msg, priority=prio, dedup_key=alert_type, dedup_cooldown_s=600.0)

    def stop(self) -> None:
        self._exam_timer.stop()
