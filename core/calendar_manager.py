"""SQLite-backed Calendar & Schedule Assistant with .ics import and reminders."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import re
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from data.database import DatabaseManager
from data.models import CalendarEvent
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.calendar_manager")


EXAM_KEYWORDS: tuple[str, ...] = (
    "exam",
    "viva",
    "test",
    "midterm",
    "final",
    "quiz",
    "practical",
    "assessment",
    "submission",
)


def _unfold_ics_lines(raw_text: str) -> list[str]:
    """Unfold RFC 5545 folded lines (CRLF/LF followed by space or tab)."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    unfolded = re.sub(r"\n[ \t]", "", normalized)
    return [line.strip() for line in unfolded.split("\n") if line.strip()]


def _parse_ics_datetime(value: str) -> tuple[str, str]:
    """Parse ICS DTSTART/DTEND into (YYYY-MM-DD, HH:MM). Converts UTC 'Z' to local time."""
    val = value.strip()
    if len(val) == 8 and val.isdigit():
        dt = datetime.strptime(val, "%Y%m%d")
        return dt.strftime("%Y-%m-%d"), "09:00"

    is_utc = val.endswith("Z")
    clean = val.rstrip("Z")
    if "T" in clean:
        fmt = "%Y%m%dT%H%M%S" if len(clean) >= 15 else "%Y%m%dT%H%M"
        dt = datetime.strptime(clean[:15], fmt)
        if is_utc:
            dt = dt.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")

    raise ValueError(f"Unsupported ICS datetime format: {value}")


class CalendarManager(QObject):
    """Manages local calendar events, .ics imports, and upcoming reminders."""

    events_changed = Signal()
    event_reminder_due = Signal(object)  # CalendarEvent
    event_deleted = Signal(int)

    def __init__(
        self,
        db: DatabaseManager,
        config: ConfigManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._config = config
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self.check_due_reminders)

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    @staticmethod
    def _row_to_event(row) -> CalendarEvent:
        return CalendarEvent(
            id=int(row["id"]),
            uid=row["uid"],
            title=str(row["title"]),
            event_date=str(row["event_date"]),
            start_time=str(row["start_time"]),
            end_time=str(row["end_time"] or ""),
            description=str(row["description"] or ""),
            reminder_minutes_before=int(row["reminder_minutes_before"]),
            reminded_at=row["reminded_at"],
            source=str(row["source"]),
            created_at=str(row["created_at"]),
        )

    def add_event(
        self,
        title: str,
        event_date: str,
        start_time: str,
        end_time: str = "",
        description: str = "",
        reminder_minutes_before: Optional[int] = None,
        source: str = "manual",
        uid: Optional[str] = None,
    ) -> CalendarEvent:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Event title cannot be empty.")

        rem_mins = (
            int(reminder_minutes_before)
            if reminder_minutes_before is not None
            else int(self._config.get("calendar", "default_reminder_minutes", 15))
        )
        now_iso = datetime.now().isoformat(timespec="seconds")

        new_id = self._db.execute(
            """
            INSERT INTO calendar_events
            (uid, title, event_date, start_time, end_time, description, reminder_minutes_before, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (uid, clean_title, event_date, start_time, end_time, description.strip(), rem_mins, source, now_iso),
        )
        self.events_changed.emit()
        return self.get_event(new_id)  # type: ignore[return-value]

    def get_event(self, event_id: int) -> Optional[CalendarEvent]:
        row = self._db.query_one("SELECT * FROM calendar_events WHERE id = ?", (event_id,))
        return self._row_to_event(row) if row else None

    def update_event(self, ev: CalendarEvent) -> None:
        if ev.id is None:
            return
        self._db.execute(
            """
            UPDATE calendar_events
            SET title = ?, event_date = ?, start_time = ?, end_time = ?,
                description = ?, reminder_minutes_before = ?, reminded_at = NULL
            WHERE id = ?
            """,
            (ev.title.strip(), ev.event_date, ev.start_time, ev.end_time, ev.description.strip(), int(ev.reminder_minutes_before), ev.id),
        )
        self.events_changed.emit()

    def delete_event(self, event_id: int) -> None:
        self._db.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
        self.event_deleted.emit(event_id)
        self.events_changed.emit()

    def today_events(self, now: Optional[datetime] = None) -> list[CalendarEvent]:
        today_str = (now or datetime.now()).strftime("%Y-%m-%d")
        rows = self._db.query_all(
            "SELECT * FROM calendar_events WHERE event_date = ? ORDER BY start_time ASC",
            (today_str,),
        )
        return [self._row_to_event(r) for r in rows]

    def upcoming_events(self, now: Optional[datetime] = None, limit: int = 50) -> list[CalendarEvent]:
        today_str = (now or datetime.now()).strftime("%Y-%m-%d")
        rows = self._db.query_all(
            "SELECT * FROM calendar_events WHERE event_date >= ? ORDER BY event_date ASC, start_time ASC LIMIT ?",
            (today_str, limit),
        )
        return [self._row_to_event(r) for r in rows]

    def next_event(self, now: Optional[datetime] = None) -> Optional[CalendarEvent]:
        dt_now = now or datetime.now()
        today_str = dt_now.strftime("%Y-%m-%d")
        now_hm = dt_now.strftime("%H:%M")
        row = self._db.query_one(
            """
            SELECT * FROM calendar_events
            WHERE event_date > ? OR (event_date = ? AND start_time >= ?)
            ORDER BY event_date ASC, start_time ASC
            LIMIT 1
            """,
            (today_str, today_str, now_hm),
        )
        return self._row_to_event(row) if row else None

    def import_ics(self, ics_path: Path) -> int:
        """Parse and import VEVENT entries from an .ics file. Raises ValueError on invalid ICS."""
        if not ics_path.exists():
            raise ValueError(f"File not found: {ics_path}")

        text = ics_path.read_text(encoding="utf-8", errors="replace")
        if "BEGIN:VCALENDAR" not in text or "BEGIN:VEVENT" not in text:
            raise ValueError("Invalid .ics file: missing VCALENDAR or VEVENT blocks.")

        lines = _unfold_ics_lines(text)
        events_parsed: list[dict[str, str]] = []
        current: Optional[dict[str, str]] = None

        for line in lines:
            if line == "BEGIN:VEVENT":
                current = {}
            elif line == "END:VEVENT":
                if current is not None:
                    events_parsed.append(current)
                    current = None
            elif current is not None and ":" in line:
                key_part, val = line.split(":", 1)
                key = key_part.split(";", 1)[0].upper()
                current[key] = val.replace("\\n", "\n").replace("\\,", ",")

        imported = 0
        for item in events_parsed:
            title = item.get("SUMMARY", "").strip()
            dtstart = item.get("DTSTART", "").strip()
            if not title or not dtstart:
                continue
            try:
                ev_date, start_hm = _parse_ics_datetime(dtstart)
                end_hm = ""
                if item.get("DTEND"):
                    _, end_hm = _parse_ics_datetime(item["DTEND"])
            except ValueError:
                continue

            uid = item.get("UID", "").strip() or None
            # Deduplicate by UID or (title, date, start_time)
            if uid:
                existing = self._db.query_one("SELECT id FROM calendar_events WHERE uid = ?", (uid,))
            else:
                existing = self._db.query_one(
                    "SELECT id FROM calendar_events WHERE title = ? AND event_date = ? AND start_time = ?",
                    (title, ev_date, start_hm),
                )
            if existing is not None:
                continue

            self.add_event(
                title=title,
                event_date=ev_date,
                start_time=start_hm,
                end_time=end_hm,
                description=item.get("DESCRIPTION", ""),
                source="ics",
                uid=uid,
            )
            imported += 1

        return imported

    def check_due_reminders(self, now: Optional[datetime] = None) -> list[CalendarEvent]:
        """Emit event_reminder_due once per event when inside its reminder window."""
        if not self._config.get("calendar", "reminders_enabled", True):
            return []

        dt_now = now or datetime.now()
        events = self.upcoming_events(now=dt_now, limit=30)
        triggered: list[CalendarEvent] = []

        for ev in events:
            if ev.reminded_at is not None:
                continue
            try:
                ev_dt = datetime.strptime(f"{ev.event_date} {ev.start_time}", "%Y-%m-%d %H:%M")
            except ValueError:
                continue

            remind_at = ev_dt - timedelta(minutes=max(0, ev.reminder_minutes_before))
            # Remind if within window and not more than 10 min past start
            if remind_at <= dt_now <= (ev_dt + timedelta(minutes=10)):
                self._db.execute(
                    "UPDATE calendar_events SET reminded_at = ? WHERE id = ?",
                    (dt_now.isoformat(timespec="seconds"), ev.id),
                )
                ev.reminded_at = dt_now.isoformat(timespec="seconds")
                triggered.append(ev)
                self.event_reminder_due.emit(ev)

        return triggered

    def upcoming_exams(self, now: Optional[datetime] = None) -> list[dict]:
        """Return upcoming calendar events matching exam keywords with days_left and seriousness."""
        dt_now = (now or datetime.now()).date()
        results: list[dict] = []
        for ev in self.upcoming_events(now=now, limit=60):
            hay = f"{ev.title} {ev.description}".lower()
            if not any(kw in hay for kw in EXAM_KEYWORDS):
                continue
            try:
                ev_day = datetime.strptime(ev.event_date, "%Y-%m-%d").date()
            except ValueError:
                continue
            days_left = (ev_day - dt_now).days
            if days_left < 0:
                continue
            if days_left == 0:
                seriousness = "critical"
            elif days_left <= 3:
                seriousness = "high"
            elif days_left <= 7:
                seriousness = "medium"
            else:
                seriousness = "low"
            results.append({"event": ev, "days_left": days_left, "seriousness": seriousness})
        return results

    def next_exam_countdown(self, now: Optional[datetime] = None) -> Optional[dict]:
        exams = self.upcoming_exams(now=now)
        return exams[0] if exams else None
