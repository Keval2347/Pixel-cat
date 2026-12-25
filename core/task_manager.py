"""SQLite-backed Smart Task Manager with reminders, sorting, and progress tracking."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from data.database import DatabaseManager
from data.models import TaskItem
from utils.config_manager import ConfigManager

logger = logging.getLogger("pixel_cat.task_manager")

DEFAULT_CATEGORIES = ["College", "Coding", "Personal", "Work", "Other"]
PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


class TaskManager(QObject):
    """Manages local tasks, overdue detection, sorting, auto-pruning, and due reminders."""

    tasks_changed = Signal()
    reminder_due = Signal(object, bool)  # (TaskItem, is_overdue)
    task_completed = Signal(int)
    task_deleted = Signal(int)

    RECENT_REACTION_DAYS = 3
    AUTO_DELETE_DAYS = 15

    def __init__(
        self,
        db: DatabaseManager,
        config: ConfigManager,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._db = db
        self._config = config

        self._reminder_timer = QTimer(self)
        self._reminder_timer.setInterval(60_000)
        self._reminder_timer.timeout.connect(self.check_due_reminders)

    def start(self) -> None:
        self.prune_old_tasks(self.AUTO_DELETE_DAYS)
        self._reminder_timer.start()

    def stop(self) -> None:
        self._reminder_timer.stop()

    @staticmethod
    def _row_to_task(row) -> TaskItem:
        return TaskItem(
            id=int(row["id"]),
            title=str(row["title"]),
            description=str(row["description"] or ""),
            due_date=row["due_date"],
            due_time=row["due_time"],
            priority=str(row["priority"]),
            category=str(row["category"]),
            completed=bool(row["completed"]),
            completed_at=row["completed_at"],
            reminder_minutes_before=int(row["reminder_minutes_before"]),
            reminded_at=row["reminded_at"],
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )

    def add_task(
        self,
        title: str,
        description: str = "",
        due_date: Optional[str] = None,
        due_time: Optional[str] = None,
        priority: Optional[str] = None,
        category: str = "Personal",
        reminder_minutes_before: Optional[int] = None,
    ) -> TaskItem:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Task title cannot be empty.")

        now_iso = datetime.now().isoformat(timespec="seconds")
        prio = (priority or str(self._config.get("tasks", "default_priority", "medium"))).lower()
        if prio not in PRIORITY_ORDER:
            prio = "medium"
        rem_mins = (
            int(reminder_minutes_before)
            if reminder_minutes_before is not None
            else int(self._config.get("tasks", "default_reminder_minutes", 15))
        )

        new_id = self._db.execute(
            """
            INSERT INTO tasks
            (title, description, due_date, due_time, priority, category, completed, reminder_minutes_before, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
            """,
            (clean_title, description.strip(), due_date or None, due_time or None, prio, category.strip() or "Personal", rem_mins, now_iso, now_iso),
        )
        self.tasks_changed.emit()
        return self.get_task(new_id)  # type: ignore[return-value]

    def get_task(self, task_id: int) -> Optional[TaskItem]:
        row = self._db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        return self._row_to_task(row) if row else None

    def update_task(self, task: TaskItem) -> None:
        if task.id is None:
            return
        now_iso = datetime.now().isoformat(timespec="seconds")
        self._db.execute(
            """
            UPDATE tasks
            SET title = ?, description = ?, due_date = ?, due_time = ?, priority = ?,
                category = ?, reminder_minutes_before = ?, reminded_at = NULL, updated_at = ?
            WHERE id = ?
            """,
            (
                task.title.strip(),
                task.description.strip(),
                task.due_date or None,
                task.due_time or None,
                task.priority,
                task.category.strip() or "Personal",
                int(task.reminder_minutes_before),
                now_iso,
                task.id,
            ),
        )
        self.tasks_changed.emit()

    def delete_task(self, task_id: int) -> None:
        self._db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.task_deleted.emit(task_id)
        self.tasks_changed.emit()

    def complete_task(self, task_id: int) -> None:
        now_iso = datetime.now().isoformat(timespec="seconds")
        self._db.execute(
            "UPDATE tasks SET completed = 1, completed_at = ?, updated_at = ? WHERE id = ?",
            (now_iso, now_iso, task_id),
        )
        self.task_completed.emit(task_id)
        self.tasks_changed.emit()

    def reopen_task(self, task_id: int) -> None:
        now_iso = datetime.now().isoformat(timespec="seconds")
        self._db.execute(
            "UPDATE tasks SET completed = 0, completed_at = NULL, updated_at = ? WHERE id = ?",
            (now_iso, task_id),
        )
        self.tasks_changed.emit()

    def is_overdue(self, task: TaskItem, now: Optional[datetime] = None) -> bool:
        if task.completed or not task.due_date:
            return False
        dt_now = now or datetime.now()
        try:
            if task.due_time:
                due_dt = datetime.strptime(f"{task.due_date} {task.due_time}", "%Y-%m-%d %H:%M")
                return dt_now > due_dt
            due_d = datetime.strptime(task.due_date, "%Y-%m-%d").date()
            return dt_now.date() > due_d
        except ValueError:
            return False

    def list_tasks(
        self,
        filter_mode: str = "all",
        search: str = "",
        sort_by: str = "deadline",
        now: Optional[datetime] = None,
    ) -> list[TaskItem]:
        rows = self._db.query_all("SELECT * FROM tasks")
        tasks = [self._row_to_task(r) for r in rows]
        dt_now = now or datetime.now()
        today_str = dt_now.strftime("%Y-%m-%d")

        if filter_mode == "pending":
            tasks = [t for t in tasks if not t.completed]
        elif filter_mode == "completed":
            tasks = [t for t in tasks if t.completed]
        elif filter_mode == "overdue":
            tasks = [t for t in tasks if self.is_overdue(t, dt_now)]
        elif filter_mode == "today":
            tasks = [t for t in tasks if t.due_date == today_str]
        elif filter_mode == "upcoming":
            tasks = [t for t in tasks if not t.completed and t.due_date and t.due_date > today_str]

        if search.strip():
            q = search.strip().lower()
            tasks = [t for t in tasks if q in t.title.lower() or q in t.description.lower() or q in t.category.lower()]

        if sort_by == "priority":
            tasks.sort(key=lambda t: (t.completed, PRIORITY_ORDER.get(t.priority, 1), t.due_date or "9999-99-99"))
        else:
            tasks.sort(key=lambda t: (t.completed, t.due_date or "9999-99-99", t.due_time or "23:59", PRIORITY_ORDER.get(t.priority, 1)))
        return tasks

    def get_categories(self) -> list[str]:
        rows = self._db.query_all("SELECT DISTINCT category FROM tasks")
        cats = list(DEFAULT_CATEGORIES)
        for r in rows:
            c = str(r["category"])
            if c and c not in cats:
                cats.append(c)
        return cats

    def today_progress(self, now: Optional[datetime] = None) -> tuple[int, int]:
        today_str = (now or datetime.now()).strftime("%Y-%m-%d")
        rows = self._db.query_all(
            "SELECT completed FROM tasks WHERE due_date = ? OR (completed = 1 AND substr(completed_at, 1, 10) = ?)",
            (today_str, today_str),
        )
        total = len(rows)
        done = sum(1 for r in rows if r["completed"])
        return done, total

    def prune_old_tasks(self, max_age_days: int = 15, now: Optional[datetime] = None) -> int:
        """Automatically delete stale/completed tasks older than `max_age_days` (default 15)."""
        dt_now = now or datetime.now()
        cutoff_date = (dt_now.date() - timedelta(days=max_age_days)).strftime("%Y-%m-%d")
        cutoff_iso = (dt_now - timedelta(days=max_age_days)).isoformat(timespec="seconds")
        rows = self._db.query_all(
            """
            SELECT id FROM tasks
            WHERE (completed = 1 AND COALESCE(completed_at, updated_at, created_at) <= ?)
               OR (due_date IS NOT NULL AND due_date <= ?)
               OR (due_date IS NULL AND COALESCE(updated_at, created_at) <= ?)
            """,
            (cutoff_iso, cutoff_date, cutoff_iso),
        )
        if not rows:
            return 0
        ids = [int(r["id"]) for r in rows]
        placeholders = ",".join("?" for _ in ids)
        self._db.execute(f"DELETE FROM tasks WHERE id IN ({placeholders})", tuple(ids))
        logger.info("Auto-pruned %d old task(s) older than %d days.", len(ids), max_age_days)
        for tid in ids:
            self.task_deleted.emit(tid)
        self.tasks_changed.emit()
        return len(ids)

    def check_due_reminders(self, now: Optional[datetime] = None) -> list[TaskItem]:
        """Auto-prune >15d tasks and remind once only for tasks within the last 3 days onward."""
        dt_now = now or datetime.now()
        self.prune_old_tasks(self.AUTO_DELETE_DAYS, now=dt_now)

        if not self._config.get("tasks", "reminders_enabled", True):
            return []

        cutoff_3d = dt_now.date() - timedelta(days=self.RECENT_REACTION_DAYS)
        pending = self.list_tasks(filter_mode="pending", now=dt_now)
        triggered: list[TaskItem] = []

        for task in pending:
            if not task.due_date or task.reminded_at is not None:
                continue
            try:
                due_d = datetime.strptime(task.due_date, "%Y-%m-%d").date()
            except ValueError:
                continue

            # Ignore tasks older than 3 days so stale past tasks never spam notifications
            if due_d < cutoff_3d:
                continue

            if task.due_time:
                try:
                    due_dt = datetime.strptime(f"{task.due_date} {task.due_time}", "%Y-%m-%d %H:%M")
                except ValueError:
                    continue
                remind_at = due_dt - timedelta(minutes=max(0, task.reminder_minutes_before))
                overdue = dt_now > due_dt
                should_trigger = dt_now >= remind_at
            else:
                # Without explicit time, a task due today is due today (not overdue until next day)
                overdue = dt_now.date() > due_d
                should_trigger = dt_now.date() >= due_d

            if should_trigger:
                self._db.execute(
                    "UPDATE tasks SET reminded_at = ? WHERE id = ?",
                    (dt_now.isoformat(timespec="seconds"), task.id),
                )
                task.reminded_at = dt_now.isoformat(timespec="seconds")
                triggered.append(task)
                self.reminder_due.emit(task, overdue)

        return triggered
