"""Compact Smart Task Manager dashboard & Quick Add Task dialog."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.task_manager import TaskManager
from data.models import TaskItem


class QuickTaskDialog(QDialog):
    """Fast task entry dialog accessible from cat context menu or tray."""

    def __init__(self, task_mgr: TaskManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._tasks = task_mgr
        self.setWindowTitle("Quick Add Task")
        self.setMinimumWidth(320)

        layout = QFormLayout(self)
        self._title = QLineEdit(self)
        self._title.setPlaceholderText("e.g. Finish OS assignment")
        layout.addRow("Title:", self._title)

        self._due_date = QLineEdit(datetime.now().strftime("%Y-%m-%d"), self)
        self._due_date.setPlaceholderText("YYYY-MM-DD (optional)")
        layout.addRow("Due Date:", self._due_date)

        self._due_time = QLineEdit(self)
        self._due_time.setPlaceholderText("HH:MM (optional)")
        layout.addRow("Due Time:", self._due_time)

        self._priority = QComboBox(self)
        self._priority.addItems(["low", "medium", "high"])
        self._priority.setCurrentText("medium")
        layout.addRow("Priority:", self._priority)

        self._category = QComboBox(self)
        self._category.setEditable(True)
        self._category.addItems(self._tasks.get_categories())
        layout.addRow("Category:", self._category)

        self._rem_mins = QSpinBox(self)
        self._rem_mins.setRange(0, 240)
        self._rem_mins.setValue(15)
        self._rem_mins.setSuffix(" min before")
        layout.addRow("Reminder:", self._rem_mins)

        btns = QHBoxLayout()
        btns.addStretch()
        b_cancel = QPushButton("Cancel", self)
        b_save = QPushButton("Save", self)
        b_save.setDefault(True)
        b_cancel.clicked.connect(self.reject)
        b_save.clicked.connect(self._on_save)
        btns.addWidget(b_cancel)
        btns.addWidget(b_save)
        layout.addRow(btns)

    def _on_save(self) -> None:
        title = self._title.text().strip()
        if not title:
            QMessageBox.warning(self, "Missing Title", "Please enter a task title.")
            return
        due_date = self._due_date.text().strip() or None
        due_time = self._due_time.text().strip() or None
        if due_date is not None:
            try:
                datetime.strptime(due_date, "%Y-%m-%d")
            except ValueError:
                QMessageBox.warning(self, "Invalid Date", "Please enter Due Date in YYYY-MM-DD format (or leave blank).")
                return
        if due_time is not None:
            try:
                datetime.strptime(due_time, "%H:%M")
            except ValueError:
                QMessageBox.warning(self, "Invalid Time", "Please enter Due Time in HH:MM 24-hour format (or leave blank).")
                return
        self._tasks.add_task(
            title=title,
            due_date=due_date,
            due_time=due_time,
            priority=self._priority.currentText(),
            category=self._category.currentText().strip() or "Personal",
            reminder_minutes_before=self._rem_mins.value(),
        )
        self.accept()


class TaskWidget(QWidget):
    """Compact Task Dashboard with filters, search, sorting, and daily progress."""

    task_completed_by_user = Signal()

    def __init__(self, task_mgr: TaskManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._tasks = task_mgr
        self._build_ui()
        self._tasks.tasks_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        # Progress bar
        prog_row = QHBoxLayout()
        self._lbl_progress = QLabel("Today's progress: 0 of 0 tasks completed", self)
        self._progress = QProgressBar(self)
        self._progress.setMaximumHeight(14)
        prog_row.addWidget(self._lbl_progress)
        prog_row.addWidget(self._progress)
        root.addLayout(prog_row)

        # Filter / Search / Sort bar
        top_row = QHBoxLayout()
        self._filter = QComboBox(self)
        self._filter.addItems(["pending", "today", "upcoming", "overdue", "completed", "all"])
        self._sort = QComboBox(self)
        self._sort.addItems(["deadline", "priority"])
        self._search = QLineEdit(self)
        self._search.setPlaceholderText("Search tasks...")
        top_row.addWidget(self._filter)
        top_row.addWidget(self._sort)
        top_row.addWidget(self._search)
        root.addLayout(top_row)

        # Quick inline add
        add_row = QHBoxLayout()
        self._quick_input = QLineEdit(self)
        self._quick_input.setPlaceholderText("Quick add task title...")
        btn_quick = QPushButton("Add", self)
        btn_full = QPushButton("Detailed...", self)
        add_row.addWidget(self._quick_input)
        add_row.addWidget(btn_quick)
        add_row.addWidget(btn_full)
        root.addLayout(add_row)

        # List
        self._list = QListWidget(self)
        root.addWidget(self._list)

        # Action buttons
        act_row = QHBoxLayout()
        btn_done = QPushButton("Complete / Reopen", self)
        btn_del = QPushButton("Delete", self)
        act_row.addWidget(btn_done)
        act_row.addWidget(btn_del)
        act_row.addStretch()
        root.addLayout(act_row)

        self._filter.currentTextChanged.connect(self.refresh)
        self._sort.currentTextChanged.connect(self.refresh)
        self._search.textChanged.connect(self.refresh)
        btn_quick.clicked.connect(self._on_quick_add)
        self._quick_input.returnPressed.connect(self._on_quick_add)
        btn_full.clicked.connect(self._on_detailed_add)
        btn_done.clicked.connect(self._on_toggle_complete)
        btn_del.clicked.connect(self._on_delete)

    def _on_quick_add(self) -> None:
        text = self._quick_input.text().strip()
        if not text:
            return
        self._tasks.add_task(title=text, due_date=datetime.now().strftime("%Y-%m-%d"))
        self._quick_input.clear()

    def _on_detailed_add(self) -> None:
        dlg = QuickTaskDialog(self._tasks, self)
        dlg.exec()

    def _selected_task(self) -> Optional[TaskItem]:
        item = self._list.currentItem()
        if item is None:
            return None
        tid = item.data(Qt.ItemDataRole.UserRole)
        return self._tasks.get_task(int(tid)) if tid is not None else None

    def _on_toggle_complete(self) -> None:
        task = self._selected_task()
        if task is None or task.id is None:
            return
        if task.completed:
            self._tasks.reopen_task(task.id)
        else:
            self._tasks.complete_task(task.id)
            self.task_completed_by_user.emit()

    def _on_delete(self) -> None:
        task = self._selected_task()
        if task is not None and task.id is not None:
            self._tasks.delete_task(task.id)

    def refresh(self) -> None:
        done, total = self._tasks.today_progress()
        self._lbl_progress.setText(f"Today's progress: {done} of {total} tasks completed")
        self._progress.setMaximum(max(1, total))
        self._progress.setValue(done if total > 0 else 0)

        self._list.clear()
        tasks = self._tasks.list_tasks(
            filter_mode=self._filter.currentText(),
            search=self._search.text(),
            sort_by=self._sort.currentText(),
        )
        for t in tasks:
            prefix = "[✓] " if t.completed else ("[!] " if self._tasks.is_overdue(t) else "[ ] ")
            due = f" | {t.due_date}" + (f" {t.due_time}" if t.due_time else "") if t.due_date else ""
            label = f"{prefix}{t.title} ({t.priority}, {t.category}{due})"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, t.id)
            self._list.addItem(item)
