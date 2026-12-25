"""Executes parsed CommandResult objects against existing Pixel Cat managers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional

from core.calendar_manager import CalendarManager
from core.command_parser import CommandParser, CommandResult, format_clock_time
from core.focus_manager import FocusManager
from core.fun_features import FunFeaturesManager
from core.personality_manager import PersonalityManager
from core.reminder_manager import ReminderManager
from core.state_machine import CatState, CatStateMachine, Priority
from core.system_monitor import SystemMonitor
from core.task_manager import TaskManager
from core.wellbeing_manager import WellbeingManager, format_duration_short
from ui.effects_controller import EffectsController
from utils.config_manager import ConfigManager


@dataclass
class PickChoice:
    """Interactive choice entry when multiple reminders/tasks match cancel or delete."""

    label: str
    confirm_prompt: str
    action: Callable[[], str]


@dataclass
class ExecutionOutcome:
    """Outcome returned to the Command Box UI after running a command."""

    ok: bool
    message: str
    confused: bool = False
    choices: list[PickChoice] = field(default_factory=list)
    confirm_prompt: str = ""
    confirm_action: Optional[Callable[[], str]] = None


class CommandExecutor:
    """Runs offline pattern-matched commands using Pixel Cat's existing modules."""

    def __init__(
        self,
        parser: CommandParser,
        config: ConfigManager,
        state_machine: CatStateMachine,
        effects: EffectsController,
        reminders: ReminderManager,
        focus: FocusManager,
        tasks: TaskManager,
        calendar: CalendarManager,
        system: SystemMonitor,
        wellbeing: Optional[WellbeingManager] = None,
        personality: Optional[PersonalityManager] = None,
        fun: Optional[FunFeaturesManager] = None,
        notify_bubble_fn: Optional[Callable[[str], None]] = None,
        open_report_fn: Optional[Callable[[], None]] = None,
        open_hub_fn: Optional[Callable[[int], None]] = None,
        open_settings_fn: Optional[Callable[[], None]] = None,
        toggle_cat_fn: Optional[Callable[[bool], None]] = None,
        sleep_fn: Optional[Callable[[], None]] = None,
        wake_fn: Optional[Callable[[], None]] = None,
        sync_overlays_fn: Optional[Callable[[], None]] = None,
        apply_personality_fn: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._parser = parser
        self._config = config
        self._sm = state_machine
        self._effects = effects
        self._reminders = reminders
        self._focus = focus
        self._tasks = tasks
        self._calendar = calendar
        self._system = system
        self._wellbeing = wellbeing
        self._personality = personality
        self._fun = fun
        self._notify_bubble = notify_bubble_fn
        self._open_report = open_report_fn
        self._open_hub = open_hub_fn
        self._open_settings = open_settings_fn
        self._toggle_cat = toggle_cat_fn
        self._sleep = sleep_fn
        self._wake = wake_fn
        self._sync_overlays = sync_overlays_fn
        self._apply_personality = apply_personality_fn

    def _say(self, msg: str, state: CatState = CatState.HAPPY, effect: str = "spark") -> None:
        self._sm.request_state(state, Priority.EVENT_REACTION, duration_ms=2400)
        if effect:
            self._effects.show_effect(effect, 1400)
        if self._notify_bubble is not None and msg:
            self._notify_bubble(msg)

    def execute_text(self, raw_text: str, now: Optional[datetime] = None) -> ExecutionOutcome:
        res: CommandResult = self._parser.parse(raw_text, now=now)
        return self.execute_result(res, now=now)

    def execute_result(self, res: CommandResult, now: Optional[datetime] = None) -> ExecutionOutcome:
        dt_now = now or datetime.now()
        if not res.ok:
            self._say(res.message, state=CatState.CONFUSED, effect="question")
            return ExecutionOutcome(ok=False, message=res.message, confused=True)

        k = res.kind
        p = res.params

        if k == "help":
            self._say("Here are my commands!", state=CatState.CURIOUS, effect="spark")
            return ExecutionOutcome(ok=True, message=self._parser.help_text())

        if k == "add_reminder":
            due: datetime = p["due_at"]
            self._reminders.schedule_custom_reminder(p["text"], due, priority=p.get("priority", "normal"), now=dt_now)
            self._say(res.message, state=CatState.HAPPY, effect="spark")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "show_reminders":
            pending = self._reminders.list_pending_custom_reminders()
            if not pending:
                msg = "No pending reminders right now."
                self._say(msg, state=CatState.RELAXED, effect="")
                return ExecutionOutcome(ok=True, message=msg)
            lines = ["Pending reminders:"]
            for rem in pending:
                eff_iso = rem.snoozed_until or rem.due_at
                try:
                    t_str = format_clock_time(datetime.fromisoformat(eff_iso), dt_now)
                except ValueError:
                    t_str = eff_iso
                lines.append(f"#{rem.id}: {rem.text} (at {t_str})")
            return ExecutionOutcome(ok=True, message="\n".join(lines))

        if k == "cancel_reminder":
            query = str(p.get("query", ""))
            matches = self._reminders.find_custom_reminders(query)
            if not matches:
                msg = f"No pending reminder matched '{query}'." if query else "No pending reminders to cancel."
                return ExecutionOutcome(ok=False, message=msg, confused=True)

            def _make_cancel(rem):
                def _do() -> str:
                    self._reminders.cancel_custom_reminder(rem.id)
                    done_msg = f"Cancelled reminder: '{rem.text}'."
                    self._say(done_msg, state=CatState.RELAXED, effect="spark")
                    return done_msg
                return _do

            if len(matches) == 1:
                rem = matches[0]
                return ExecutionOutcome(
                    ok=True,
                    message="",
                    confirm_prompt=f"Cancel reminder #{rem.id}: '{rem.text}'?",
                    confirm_action=_make_cancel(rem),
                )

            choices: list[PickChoice] = []
            for rem in matches:
                eff = rem.snoozed_until or rem.due_at
                try:
                    t_str = format_clock_time(datetime.fromisoformat(eff), dt_now)
                except ValueError:
                    t_str = eff
                choices.append(
                    PickChoice(
                        label=f"#{rem.id}  {rem.text}  ({t_str})",
                        confirm_prompt=f"Cancel reminder #{rem.id}: '{rem.text}'?",
                        action=_make_cancel(rem),
                    )
                )
            return ExecutionOutcome(ok=True, message="Pick a reminder to cancel:", choices=choices)

        if k == "pomodoro_start":
            mins = p.get("minutes")
            if mins:
                self._config.set("focus", "focus_minutes", int(mins))
            self._focus.start("focus")
            self._say(res.message, state=CatState.FOCUSED, effect="spark")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_break":
            btype = str(p.get("break_type", "short_break"))
            self._focus.start(btype)
            self._say(res.message, state=CatState.RELAXED, effect="spark")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_pause":
            self._focus.pause()
            self._say(res.message, state=CatState.RELAXED, effect="")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_resume":
            self._focus.resume()
            self._say(res.message, state=CatState.FOCUSED, effect="spark")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_skip":
            self._focus.skip()
            self._say(res.message, state=CatState.CURIOUS, effect="spark")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_stop":
            self._focus.reset()
            self._say(res.message, state=CatState.RELAXED, effect="")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_extend":
            self._focus.extend_minutes(int(p.get("minutes", 5)))
            self._say(res.message, state=CatState.FOCUSED, effect="spark")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "pomodoro_status":
            mins, secs = divmod(self._focus.remaining_seconds(), 60)
            msg = f"Pomodoro ({self._focus.session_type}): {self._focus.status}, {mins:02d}:{secs:02d} left."
            self._say(msg, state=CatState.CURIOUS, effect="")
            return ExecutionOutcome(ok=True, message=msg)

        if k == "add_task":
            self._tasks.add_task(
                title=p["title"],
                due_date=p.get("due_date"),
                priority=p.get("priority"),
            )
            self._say(res.message, state=CatState.HAPPY, effect="star")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "show_tasks":
            fmode = str(p.get("filter", "pending"))
            items = self._tasks.list_tasks(filter_mode=fmode)
            if not items:
                return ExecutionOutcome(ok=True, message=f"No {fmode} tasks!")
            lines = [f"{fmode.title()} tasks:"]
            for t in items[:10]:
                due = f" ({t.due_date})" if t.due_date else ""
                lines.append(f"#{t.id} [{t.priority}] {t.title}{due}")
            return ExecutionOutcome(ok=True, message="\n".join(lines))

        if k == "complete_task":
            q = str(p.get("query", "")).lstrip("#")
            tasks = self._tasks.list_tasks(filter_mode="pending")
            match = [t for t in tasks if (q.isdigit() and t.id == int(q)) or q.lower() in t.title.lower()]
            if not match:
                return ExecutionOutcome(ok=False, message=f"No pending task matched '{q}'.", confused=True)
            if len(match) == 1:
                t = match[0]
                self._tasks.complete_task(t.id)  # type: ignore[arg-type]
                msg = f"Completed task #{t.id}: '{t.title}'!"
                self._say(msg, state=CatState.HAPPY, effect="star")
                return ExecutionOutcome(ok=True, message=msg)
            choices = [
                PickChoice(
                    label=f"#{t.id}  {t.title}",
                    confirm_prompt=f"Mark task #{t.id} '{t.title}' as completed?",
                    action=lambda tid=t.id, tt=t.title: (self._tasks.complete_task(tid), f"Completed '{tt}'!")[1],  # type: ignore[misc]
                )
                for t in match
            ]
            return ExecutionOutcome(ok=True, message="Multiple tasks matched — pick one to complete:", choices=choices)

        if k == "delete_task":
            q = str(p.get("query", "")).lstrip("#")
            tasks = self._tasks.list_tasks(filter_mode="all")
            matches = (
                [t for t in tasks if (q.isdigit() and t.id == int(q)) or q.lower() in t.title.lower()]
                if q
                else tasks
            )
            if not matches:
                return ExecutionOutcome(ok=False, message=f"No task matched '{q}'.", confused=True)

            def _make_del(task):
                def _do() -> str:
                    self._tasks.delete_task(task.id)
                    msg = f"Deleted task '{task.title}'."
                    self._say(msg, state=CatState.RELAXED, effect="spark")
                    return msg
                return _do

            if len(matches) == 1:
                t = matches[0]
                return ExecutionOutcome(
                    ok=True,
                    message="",
                    confirm_prompt=f"Delete task #{t.id}: '{t.title}'?",
                    confirm_action=_make_del(t),
                )
            choices = [
                PickChoice(
                    label=f"#{t.id} [{t.priority}] {t.title}",
                    confirm_prompt=f"Delete task #{t.id}: '{t.title}'?",
                    action=_make_del(t),
                )
                for t in matches[:10]
            ]
            return ExecutionOutcome(ok=True, message="Pick a task to delete:", choices=choices)

        if k == "add_event":
            ev = self._calendar.add_event(
                title=p["title"],
                event_date=p["event_date"],
                start_time=p["start_time"],
            )
            msg = f"Added event '{ev.title}' on {ev.event_date} at {ev.start_time}."
            self._say(msg, state=CatState.HAPPY, effect="star")
            return ExecutionOutcome(ok=True, message=msg)

        if k == "show_report":
            if self._open_report is not None:
                self._open_report()
            fstats = self._focus.get_statistics()
            done, total = self._tasks.today_progress()
            streak_s = self._wellbeing.get_summary()["longest_streak_seconds"] if self._wellbeing else 0
            msg = (
                f"Today's Report — Focus: {fstats['today_minutes']} min ({fstats['today_sessions']} sessions), "
                f"Tasks: {done}/{total}, Longest Streak: {format_duration_short(streak_s)}."
            )
            return ExecutionOutcome(ok=True, message=msg)

        if k == "show_stats":
            if self._open_hub is not None:
                self._open_hub(4)
            if self._wellbeing is not None:
                wb = self._wellbeing.get_summary()
                msg = (
                    f"Active: {format_duration_short(wb['today_active_seconds'])} | "
                    f"Idle: {format_duration_short(wb['today_idle_seconds'])} | "
                    f"Best streak: {format_duration_short(wb['longest_streak_seconds'])}"
                )
            else:
                msg = "Opened Statistics tab!"
            return ExecutionOutcome(ok=True, message=msg)

        if k == "show_calendar":
            events = self._calendar.upcoming_events(limit=6)
            if self._open_hub is not None:
                self._open_hub(2)
            if not events:
                return ExecutionOutcome(ok=True, message="No upcoming calendar events.")
            lines = ["Upcoming events:"] + [f"- {e.event_date} {e.start_time}: {e.title}" for e in events]
            return ExecutionOutcome(ok=True, message="\n".join(lines))

        if k == "exam_countdown":
            ex = self._calendar.next_exam_countdown()
            if ex is None:
                return ExecutionOutcome(ok=True, message="No upcoming exams/vivas found on Calendar.")
            ev = ex["event"]
            days = int(ex["days_left"])
            msg = f"Next exam: {ev.title} on {ev.event_date} ({'TODAY!' if days == 0 else f'{days} day(s) left'})."
            return ExecutionOutcome(ok=True, message=msg)

        if k == "system_status":
            snap = self._system.poll_once() if not self._system.snapshot else self._system.snapshot
            bat = snap.get("battery_percent")
            bat_str = f"{bat:.0f}% ({'charging' if snap.get('power_plugged') else 'battery'})" if bat is not None else "Unavailable"
            msg = (
                f"Battery: {bat_str} | CPU: {snap.get('cpu_percent', 0):.0f}% | "
                f"RAM: {snap.get('ram_percent', 0):.0f}% | Disk free: {100 - snap.get('disk_percent', 0):.0f}%"
            )
            return ExecutionOutcome(ok=True, message=msg)

        if k == "open_hub":
            if self._open_hub is not None:
                self._open_hub(int(p.get("tab", 0)))
            return ExecutionOutcome(ok=True, message="Opened Productivity Hub.")

        if k == "open_settings":
            if self._open_settings is not None:
                self._open_settings()
            return ExecutionOutcome(ok=True, message="Opened Settings.")

        if k == "current_time":
            msg = f"It is {format_clock_time(dt_now)} ({dt_now.strftime('%A, %Y-%m-%d')})."
            self._say(msg, state=CatState.CURIOUS, effect="")
            return ExecutionOutcome(ok=True, message=msg)

        if k == "trigger_viva":
            q = self._fun.trigger_viva(immediate=True) if self._fun else None
            return ExecutionOutcome(ok=True, message=q or "Viva mode is disabled in Settings.")

        if k == "trigger_chai":
            msg = self._fun.trigger_chai_break(force=True) if self._fun else None
            return ExecutionOutcome(ok=True, message=msg or "Chai break is disabled in Settings.")

        if k == "set_personality":
            pers = str(p["personality"])
            self._config.set("personality", "active", pers)
            if self._apply_personality is not None:
                self._apply_personality(pers)
            self._say(res.message, state=CatState.HAPPY, effect="heart")
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "set_dnd":
            self._config.set("features", "do_not_disturb", bool(p["enabled"]))
            if self._sync_overlays is not None:
                self._sync_overlays()
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "cat_sleep":
            if self._sleep is not None:
                self._sleep()
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "cat_wake":
            if self._wake is not None:
                self._wake()
            return ExecutionOutcome(ok=True, message=res.message)

        if k == "toggle_cat":
            if self._toggle_cat is not None:
                self._toggle_cat(bool(p.get("visible", True)))
            return ExecutionOutcome(ok=True, message=res.message)

        return ExecutionOutcome(ok=False, message="Command not handled.", confused=True)
