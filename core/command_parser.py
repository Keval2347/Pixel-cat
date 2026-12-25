"""Extensible offline pattern-matching Command Parser (no AI, no network, no external keylogging)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import re
from typing import Callable, Optional


@dataclass
class CommandResult:
    """Structured result emitted by `CommandParser.parse`."""

    ok: bool
    kind: str
    params: dict = field(default_factory=dict)
    message: str = ""
    needs_confirmation: bool = False
    is_confused: bool = False


@dataclass(frozen=True)
class CommandSpec:
    """Registry entry describing one command family for help & extensibility."""

    name: str
    syntax: str
    description: str
    examples: tuple[str, ...]
    parser: Callable[[str, str, datetime], Optional[CommandResult]]


def format_clock_time(dt: datetime, now: Optional[datetime] = None) -> str:
    """Format `dt` like `4:45 PM` (or `6:30 PM tomorrow` if next calendar day)."""
    hour_12 = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    base = f"{hour_12}:{dt.minute:02d} {ampm}"
    if now is not None and dt.date() > now.date():
        return f"{base} tomorrow"
    return base


def _short_reminder_label(text: str) -> str:
    clean = " ".join(text.strip().split())
    lower = clean.lower()
    if lower == "drink water" or lower == "water":
        return "Water"
    if lower.startswith("drink "):
        rest = clean[6:].strip()
        if rest:
            return rest[0].upper() + rest[1:]
    return (clean[0].upper() + clean[1:]) if clean else "Reminder"


def _clean_task_phrase(raw: str) -> str:
    s = " ".join(raw.strip().split())
    if s.lower().startswith("to "):
        s = s[3:].strip()
    return s.rstrip(".!?")


# ----------------------------------------------------------------------
# Individual Command Matchers (register new future modules right below!)
# ----------------------------------------------------------------------
def _parse_help(norm: str, _raw: str, _now: datetime) -> Optional[CommandResult]:
    if norm in ("help", "?", "commands", "list commands", "show help") or norm.startswith("help "):
        return CommandResult(ok=True, kind="help", message="")
    return None


def _parse_remind_relative(norm: str, raw: str, now: datetime) -> Optional[CommandResult]:
    # Require explicit word boundary after units so "m" never steals "in" from "min"
    raw_clean = " ".join(raw.split())
    m_front = re.match(
        r"^remind(?:\s+me)?\s+in\s+"
        r"(?:(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b\s*)?"
        r"(?:(\d+(?:\.\d+)?)\s*(?:minutes?|mins?|m)\b\s*)?"
        r"(?:to\s+)?(.*)?$",
        raw_clean,
        flags=re.IGNORECASE,
    )
    if m_front and (m_front.group(1) or m_front.group(2)):
        hours = float(m_front.group(1) or 0.0)
        mins = float(m_front.group(2) or 0.0)
        total_min = int(round(hours * 60.0 + mins))
        body = _clean_task_phrase(m_front.group(3) or "")
        if not body:
            return CommandResult(
                ok=False,
                kind="error",
                is_confused=True,
                message="Remind you to do what? Try: 'remind me in 15 min to drink water'.",
            )
        if total_min <= 0 or total_min > 7 * 24 * 60:
            return CommandResult(
                ok=False,
                kind="error",
                is_confused=True,
                message="Reminder time must be between 1 minute and 7 days.",
            )
        due = now + timedelta(minutes=total_min)
        label = _short_reminder_label(body)
        return CommandResult(
            ok=True,
            kind="add_reminder",
            params={"text": body, "due_at": due, "priority": "normal"},
            message=f"Okay! {label} reminder at {format_clock_time(due, now)}.",
        )

    # Suffix style: "remind me to drink water in 15 min"
    m_back = re.match(
        r"^remind(?:\s+me)?\s+(?:to\s+)?(.+?)\s+in\s+(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b\s*$",
        raw_clean,
        flags=re.IGNORECASE,
    )
    if m_back:
        body = _clean_task_phrase(m_back.group(1))
        val = float(m_back.group(2))
        unit = m_back.group(3).lower()
        total_min = int(round(val * 60.0 if unit.startswith("h") else val))
        if not body or total_min <= 0 or total_min > 7 * 24 * 60:
            return CommandResult(
                ok=False,
                kind="error",
                is_confused=True,
                message="I couldn't read that reminder duration. Try: 'remind me in 15 min to drink water'.",
            )
        due = now + timedelta(minutes=total_min)
        label = _short_reminder_label(body)
        return CommandResult(
            ok=True,
            kind="add_reminder",
            params={"text": body, "due_at": due, "priority": "normal"},
            message=f"Okay! {label} reminder at {format_clock_time(due, now)}.",
        )
    return None


def _parse_clock_hm(hour_s: str, min_s: Optional[str], ampm_s: Optional[str]) -> Optional[tuple[int, int]]:
    hour = int(hour_s)
    minute = int(min_s) if min_s is not None else 0
    if minute < 0 or minute > 59:
        return None
    if ampm_s:
        ap = ampm_s.lower()
        if hour < 1 or hour > 12:
            return None
        if ap == "am":
            hour = 0 if hour == 12 else hour
        elif ap == "pm":
            hour = 12 if hour == 12 else hour + 12
    else:
        if hour < 0 or hour > 23:
            return None
    return hour, minute


def _parse_remind_clock(norm: str, raw: str, now: datetime) -> Optional[CommandResult]:
    raw_clean = " ".join(raw.split())
    # "remind me at 6:30 pm to call home" or "remind me to call home at 6:30 pm"
    m_front = re.match(
        r"^remind(?:\s+me)?\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?(?:\s+(?:to\s+)?(.+))?$",
        raw_clean,
        flags=re.IGNORECASE,
    )
    m_back = re.match(
        r"^remind(?:\s+me)?\s+(?:to\s+)?(.+?)\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$",
        raw_clean,
        flags=re.IGNORECASE,
    )
    body = ""
    hm: Optional[tuple[int, int]] = None
    if m_front:
        hm = _parse_clock_hm(m_front.group(1), m_front.group(2), m_front.group(3))
        body = _clean_task_phrase(m_front.group(4) or "")
    elif m_back:
        hm = _parse_clock_hm(m_back.group(2), m_back.group(3), m_back.group(4))
        body = _clean_task_phrase(m_back.group(1))
    else:
        return None

    if hm is None:
        return CommandResult(
            ok=False,
            kind="error",
            is_confused=True,
            message="That clock time doesn't look valid. Try e.g. '6:30 pm' or '18:30'.",
        )
    if not body:
        return CommandResult(
            ok=False,
            kind="error",
            is_confused=True,
            message="What should I remind you about at that time? Try: 'remind me at 6:30 pm to call home'.",
        )

    due = now.replace(hour=hm[0], minute=hm[1], second=0, microsecond=0)
    if due <= now:
        due = due + timedelta(days=1)
    label = _short_reminder_label(body)
    return CommandResult(
        ok=True,
        kind="add_reminder",
        params={"text": body, "due_at": due, "priority": "normal"},
        message=f"Okay! {label} reminder at {format_clock_time(due, now)}.",
    )


def _parse_show_reminders(norm: str, _raw: str, _now: datetime) -> Optional[CommandResult]:
    if norm in ("show reminders", "list reminders", "reminders", "my reminders", "show my reminders"):
        return CommandResult(ok=True, kind="show_reminders")
    return None


def _parse_cancel_reminder(norm: str, raw: str, _now: datetime) -> Optional[CommandResult]:
    m = re.match(r"^(?:cancel|delete|remove)\s+reminders?(?:\s+(.+))?$", " ".join(raw.split()), flags=re.IGNORECASE)
    if not m:
        return None
    query = (m.group(1) or "").strip()
    return CommandResult(
        ok=True,
        kind="cancel_reminder",
        params={"query": query},
        needs_confirmation=True,
    )


def _parse_pomodoro(norm: str, _raw: str, _now: datetime) -> Optional[CommandResult]:
    m_start = re.match(r"^(?:start\s+(?:pomodoro|focus|timer)|focus(?:\s+start)?)(?:\s+(\d+)\s*(?:m|min|mins|minutes)?)?$", norm)
    if m_start:
        mins = int(m_start.group(1)) if m_start.group(1) else None
        if mins is not None and (mins < 1 or mins > 180):
            return CommandResult(ok=False, kind="error", is_confused=True, message="Focus minutes must be between 1 and 180.")
        return CommandResult(
            ok=True,
            kind="pomodoro_start",
            params={"minutes": mins},
            message=f"Focus timer started ({mins} min)!" if mins else "Focus timer started!",
        )
    if norm in ("start break", "short break", "take break", "take a break"):
        return CommandResult(ok=True, kind="pomodoro_break", params={"break_type": "short_break"}, message="Starting a short break!")
    if norm in ("long break", "start long break"):
        return CommandResult(ok=True, kind="pomodoro_break", params={"break_type": "long_break"}, message="Starting a long break!")
    if norm in ("pause", "pause pomodoro", "pause focus", "pause timer"):
        return CommandResult(ok=True, kind="pomodoro_pause", message="Pomodoro paused.")
    if norm in ("resume", "continue", "resume pomodoro", "resume focus", "resume timer"):
        return CommandResult(ok=True, kind="pomodoro_resume", message="Pomodoro resumed!")
    if norm in ("skip", "skip session", "skip break", "next session"):
        return CommandResult(ok=True, kind="pomodoro_skip", message="Skipped to next Pomodoro session.")
    if norm in ("stop", "stop pomodoro", "stop focus", "stop timer", "reset pomodoro", "reset timer"):
        return CommandResult(ok=True, kind="pomodoro_stop", message="Pomodoro stopped and reset.")
    if norm in ("pomodoro status", "focus status", "time left", "timer status"):
        return CommandResult(ok=True, kind="pomodoro_status")
    m_ext = re.match(r"^(?:add|extend)(?:\s+focus)?\s+(\d+)\s*(?:m|min|mins|minutes)$", norm)
    if m_ext:
        mins = int(m_ext.group(1))
        if 1 <= mins <= 60:
            return CommandResult(ok=True, kind="pomodoro_extend", params={"minutes": mins}, message=f"Added {mins} minutes to timer!")
    return None


def _parse_tasks(norm: str, raw: str, now: datetime) -> Optional[CommandResult]:
    raw_clean = " ".join(raw.split())
    m_add = re.match(r"^add\s+task(?:\s+(.+))?$", raw_clean, flags=re.IGNORECASE)
    if m_add:
        body = (m_add.group(1) or "").strip()
        if not body:
            return CommandResult(
                ok=False,
                kind="error",
                is_confused=True,
                message="What task should I add? Try: 'add task revise OS chapter 3'.",
            )
        priority = None
        due_date = now.strftime("%Y-%m-%d")
        # Optional trailing priority token: "... high" / "... low" / "... medium"
        pm = re.match(r"^(.+?)\s+(high|medium|low)$", body, flags=re.IGNORECASE)
        if pm:
            body = pm.group(1).strip()
            priority = pm.group(2).lower()
        return CommandResult(
            ok=True,
            kind="add_task",
            params={"title": body, "priority": priority, "due_date": due_date},
            message=f"Added task: '{body}'" + (f" ({priority} priority)" if priority else "") + ".",
        )

    if norm in ("show tasks", "list tasks", "tasks", "my tasks", "pending tasks", "today tasks", "overdue tasks"):
        fmode = "overdue" if "overdue" in norm else ("today" if "today" in norm else "pending")
        return CommandResult(ok=True, kind="show_tasks", params={"filter": fmode})

    m_done = re.match(r"^(?:complete|finish|done)\s+task(?:\s+(.+))?$", raw_clean, flags=re.IGNORECASE)
    if m_done:
        query = (m_done.group(1) or "").strip()
        if not query:
            return CommandResult(ok=False, kind="error", is_confused=True, message="Which task did you finish? Try: 'complete task 1' or part of its title.")
        return CommandResult(ok=True, kind="complete_task", params={"query": query})

    m_del = re.match(r"^(?:delete|remove)\s+task(?:\s+(.+))?$", raw_clean, flags=re.IGNORECASE)
    if m_del:
        query = (m_del.group(1) or "").strip()
        return CommandResult(
            ok=True,
            kind="delete_task",
            params={"query": query},
            needs_confirmation=True,
        )
    return None


def _parse_reports_and_views(norm: str, _raw: str, _now: datetime) -> Optional[CommandResult]:
    if norm in ("show my report", "show report", "report", "daily report", "report card", "my report"):
        return CommandResult(ok=True, kind="show_report")
    if norm in ("show stats", "stats", "statistics", "screen time", "wellbeing", "digital wellbeing"):
        return CommandResult(ok=True, kind="show_stats")
    if norm in ("show calendar", "calendar", "schedule", "today schedule", "upcoming events", "events", "next event"):
        return CommandResult(ok=True, kind="show_calendar")
    if norm in ("exam countdown", "exams", "next exam", "show exams"):
        return CommandResult(ok=True, kind="exam_countdown")
    if norm in ("system status", "laptop status", "battery", "cpu", "ram", "health", "laptop health"):
        return CommandResult(ok=True, kind="system_status")
    if norm in ("open hub", "productivity hub", "hub"):
        return CommandResult(ok=True, kind="open_hub", params={"tab": 0})
    if norm in ("open focus", "focus tab"):
        return CommandResult(ok=True, kind="open_hub", params={"tab": 0})
    if norm in ("open tasks", "tasks tab"):
        return CommandResult(ok=True, kind="open_hub", params={"tab": 1})
    if norm in ("open calendar", "calendar tab"):
        return CommandResult(ok=True, kind="open_hub", params={"tab": 2})
    if norm in ("open settings", "settings", "preferences"):
        return CommandResult(ok=True, kind="open_settings")
    if norm in ("time", "what time is it", "current time", "today", "date", "what is the date"):
        return CommandResult(ok=True, kind="current_time")
    return None


def _parse_add_event(norm: str, raw: str, now: datetime) -> Optional[CommandResult]:
    raw_clean = " ".join(raw.split())
    m = re.match(
        r"^add\s+event\s+(.+?)(?:\s+on\s+(\d{4}-\d{2}-\d{2}))?\s+at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*$",
        raw_clean,
        flags=re.IGNORECASE,
    )
    if not m:
        return None
    title = m.group(1).strip()
    date_str = m.group(2) or now.strftime("%Y-%m-%d")
    hm = _parse_clock_hm(m.group(3), m.group(4), m.group(5))
    if not title or hm is None:
        return CommandResult(
            ok=False,
            kind="error",
            is_confused=True,
            message="Please format events like: 'add event Team Sync at 4:00 pm' or 'add event Viva on 2026-12-28 at 10:00 am'.",
        )
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError:
        return CommandResult(ok=False, kind="error", is_confused=True, message="Date should be YYYY-MM-DD.")
    start_hm = f"{hm[0]:02d}:{hm[1]:02d}"
    return CommandResult(
        ok=True,
        kind="add_event",
        params={"title": title, "event_date": date_str, "start_time": start_hm},
        message=f"Added calendar event '{title}' on {date_str} at {start_hm}.",
    )


def _parse_cat_actions(norm: str, _raw: str, _now: datetime) -> Optional[CommandResult]:
    if norm in ("viva", "viva me", "ask me a question", "quiz me"):
        return CommandResult(ok=True, kind="trigger_viva")
    if norm in ("chai", "chai break", "tea break"):
        return CommandResult(ok=True, kind="trigger_chai")
    m_pers = re.match(r"^(?:personality|set personality|be)\s+(friendly|lazy|playful|sarcastic)$", norm)
    if m_pers:
        p = m_pers.group(1)
        return CommandResult(ok=True, kind="set_personality", params={"personality": p}, message=f"Personality switched to {p}!")
    if norm in ("dnd on", "do not disturb on", "mute"):
        return CommandResult(ok=True, kind="set_dnd", params={"enabled": True}, message="Do Not Disturb turned ON.")
    if norm in ("dnd off", "do not disturb off", "unmute"):
        return CommandResult(ok=True, kind="set_dnd", params={"enabled": False}, message="Do Not Disturb turned OFF.")
    if norm in ("sleep", "take a nap", "go to sleep"):
        return CommandResult(ok=True, kind="cat_sleep", message="Goodnight... Zzz")
    if norm in ("wake", "wake up"):
        return CommandResult(ok=True, kind="cat_wake", message="Yawn~ I'm awake!")
    if norm in ("hide", "hide cat"):
        return CommandResult(ok=True, kind="toggle_cat", params={"visible": False}, message="Hiding into the system tray!")
    if norm in ("show", "show cat"):
        return CommandResult(ok=True, kind="toggle_cat", params={"visible": True}, message="Ta-da! I'm back!")
    return None


class CommandParser:
    """Offline, extensible pattern-matching command parser."""

    def __init__(self) -> None:
        self._specs: list[CommandSpec] = []
        self._register_defaults()

    def register(self, spec: CommandSpec) -> None:
        """Register an additional command specification (used for future extensions)."""
        self._specs.append(spec)

    @property
    def specs(self) -> tuple[CommandSpec, ...]:
        return tuple(self._specs)

    def _register_defaults(self) -> None:
        self._specs = [
            CommandSpec("help", "help", "List all commands with examples", ("help",), _parse_help),
            CommandSpec(
                "remind_relative",
                "remind me in <N> min/hr to <text>",
                "Set a timer reminder in minutes or hours",
                ("remind me in 15 min to drink water", "remind me in 1 hr to take a break"),
                _parse_remind_relative,
            ),
            CommandSpec(
                "remind_clock",
                "remind me at <time> to <text>",
                "Set a clock-time reminder (12h am/pm or 24h)",
                ("remind me at 6:30 pm to call home", "remind me at 21:00 to stretch"),
                _parse_remind_clock,
            ),
            CommandSpec("show_reminders", "show reminders", "View all pending reminders", ("show reminders",), _parse_show_reminders),
            CommandSpec(
                "cancel_reminder",
                "cancel reminder [id or text]",
                "Pick & confirm cancelling a reminder",
                ("cancel reminder", "cancel reminder water"),
                _parse_cancel_reminder,
            ),
            CommandSpec(
                "pomodoro",
                "start pomodoro [min] | start break | pause | resume | skip | stop | focus status",
                "Control your Pomodoro timer",
                ("start pomodoro", "pause", "stop", "focus status"),
                _parse_pomodoro,
            ),
            CommandSpec(
                "tasks",
                "add task <text> [high/medium/low] | show tasks | complete task <name> | delete task <name>",
                "Manage tasks quickly (asks before deleting)",
                ("add task revise DSA high", "show tasks", "complete task DSA"),
                _parse_tasks,
            ),
            CommandSpec(
                "reports",
                "show my report | show stats | show calendar | exam countdown | laptop status | time | settings",
                "Check reports, schedule, exams, time & laptop health",
                ("show my report", "exam countdown", "laptop status", "what time is it"),
                _parse_reports_and_views,
            ),
            CommandSpec(
                "add_event",
                "add event <title> [on YYYY-MM-DD] at <time>",
                "Add an event directly to your local Calendar",
                ("add event Demo at 5:00 pm",),
                _parse_add_event,
            ),
            CommandSpec(
                "cat_actions",
                "viva | chai break | personality <type> | dnd on/off | sleep | wake up",
                "Interact with Pixel Cat directly",
                ("viva", "chai break", "personality playful", "dnd on"),
                _parse_cat_actions,
            ),
        ]

    def help_text(self) -> str:
        lines = ["Available commands:"]
        for spec in self._specs:
            ex = " | ".join(f'"{e}"' for e in spec.examples)
            lines.append(f"- {spec.syntax}  ({ex})")
        return "\n".join(lines)

    def parse(self, raw_text: str, now: Optional[datetime] = None) -> CommandResult:
        """Parse `raw_text` safely using pattern matching only; never guess on bad input."""
        dt_now = now or datetime.now()
        collapsed = " ".join((raw_text or "").strip().split())
        if not collapsed:
            return CommandResult(
                ok=False,
                kind="error",
                is_confused=True,
                message="You didn't type a command. Type 'help' to see what I can do!",
            )

        norm = collapsed.lower()
        for spec in self._specs:
            res = spec.parser(norm, collapsed, dt_now)
            if res is not None:
                return res

        # Contextual confused messages without guessing/executing anything unintended
        if "remind" in norm:
            msg = (
                f"I got confused by '{collapsed}'. Tell me the time and what to remind you "
                "(e.g. 'remind me in 15 min to drink water' or 'remind me at 6:30 pm to call home'), or type 'help'."
            )
        elif norm.startswith(("task", "add", "delete", "cancel")):
            msg = f"I'm not sure what target you meant in '{collapsed}'. Type 'help' for exact examples."
        else:
            msg = f"Hmm, I didn't understand '{collapsed}'. Type 'help' or rewrite your command!"

        return CommandResult(ok=False, kind="error", is_confused=True, message=msg)
