"""Compact Calendar & Schedule Assistant widget."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.calendar_manager import CalendarManager


class AddEventDialog(QDialog):
    """Dialog for adding a local calendar event."""

    def __init__(self, cal_mgr: CalendarManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cal = cal_mgr
        self.setWindowTitle("Add Calendar Event")
        self.setMinimumWidth(320)

        form = QFormLayout(self)
        self._title = QLineEdit(self)
        self._date = QLineEdit(datetime.now().strftime("%Y-%m-%d"), self)
        self._start = QLineEdit("10:00", self)
        self._end = QLineEdit("11:00", self)
        self._desc = QLineEdit(self)
        self._rem = QComboBox(self)
        self._rem.addItem("At event time", 0)
        self._rem.addItem("5 minutes before", 5)
        self._rem.addItem("15 minutes before", 15)
        self._rem.addItem("30 minutes before", 30)
        self._rem.addItem("1 hour before", 60)
        self._rem.setCurrentIndex(2)

        form.addRow("Title:", self._title)
        form.addRow("Date (YYYY-MM-DD):", self._date)
        form.addRow("Start (HH:MM):", self._start)
        form.addRow("End (HH:MM):", self._end)
        form.addRow("Description:", self._desc)
        form.addRow("Reminder:", self._rem)

        btns = QHBoxLayout()
        btns.addStretch()
        b_cancel = QPushButton("Cancel", self)
        b_save = QPushButton("Save", self)
        b_cancel.clicked.connect(self.reject)
        b_save.clicked.connect(self._on_save)
        btns.addWidget(b_cancel)
        btns.addWidget(b_save)
        form.addRow(btns)

    def _on_save(self) -> None:
        title = self._title.text().strip()
        if not title:
            QMessageBox.warning(self, "Missing Title", "Please enter an event title.")
            return
        self._cal.add_event(
            title=title,
            event_date=self._date.text().strip(),
            start_time=self._start.text().strip(),
            end_time=self._end.text().strip(),
            description=self._desc.text().strip(),
            reminder_minutes_before=int(self._rem.currentData()),
        )
        self.accept()


class CalendarWidget(QWidget):
    """Compact Calendar view with today's schedule, upcoming events, and .ics import."""

    def __init__(self, cal_mgr: CalendarManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._cal = cal_mgr
        self._build_ui()
        self._cal.events_changed.connect(self.refresh)
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        self._lbl_next = QLabel("Next event: None", self)
        self._lbl_next.setWordWrap(True)
        root.addWidget(self._lbl_next)

        self._lbl_exam = QLabel("Exam countdown: No upcoming exam on calendar", self)
        self._lbl_exam.setWordWrap(True)
        self._lbl_exam.setStyleSheet("font-weight: bold; color: #B45309;")
        root.addWidget(self._lbl_exam)

        top = QHBoxLayout()
        btn_add = QPushButton("Add Event...", self)
        btn_ics = QPushButton("Import .ics...", self)
        btn_del = QPushButton("Delete Selected", self)
        btn_add.clicked.connect(self._on_add)
        btn_ics.clicked.connect(self._on_import_ics)
        btn_del.clicked.connect(self._on_delete)
        top.addWidget(btn_add)
        top.addWidget(btn_ics)
        top.addWidget(btn_del)
        root.addLayout(top)

        self._list = QListWidget(self)
        root.addWidget(self._list)

    def _on_add(self) -> None:
        AddEventDialog(self._cal, self).exec()

    def _on_import_ics(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(self, "Import ICS Calendar", "", "Calendar Files (*.ics)")
        if not path_str:
            return
        try:
            count = self._cal.import_ics(Path(path_str))
            QMessageBox.information(self, "ICS Import", f"Imported {count} new event(s).")
        except ValueError as exc:
            QMessageBox.warning(self, "ICS Import Failed", str(exc))

    def _on_delete(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        eid = item.data(Qt.ItemDataRole.UserRole)
        if eid is not None:
            self._cal.delete_event(int(eid))

    def refresh(self) -> None:
        nxt = self._cal.next_event()
        if nxt:
            self._lbl_next.setText(f"Next event: {nxt.title} on {nxt.event_date} at {nxt.start_time}")
        else:
            self._lbl_next.setText("Next event: None scheduled")

        exam = self._cal.next_exam_countdown()
        if exam:
            ev = exam["event"]
            days = int(exam["days_left"])
            if days == 0:
                self._lbl_exam.setText(f"Exam countdown: {ev.title} is TODAY!")
                self._lbl_exam.setStyleSheet("font-weight: bold; color: #DC2626;")
            elif days == 1:
                self._lbl_exam.setText(f"Exam countdown: {ev.title} is TOMORROW (1 day left)!")
                self._lbl_exam.setStyleSheet("font-weight: bold; color: #D97706;")
            else:
                self._lbl_exam.setText(f"Exam countdown: {days} days until {ev.title} ({ev.event_date})")
                color = "#D97706" if days <= 7 else "#2563EB"
                self._lbl_exam.setStyleSheet(f"font-weight: bold; color: {color};")
        else:
            self._lbl_exam.setText("Exam countdown: No upcoming exam/viva/test on calendar")
            self._lbl_exam.setStyleSheet("color: #666;")

        self._list.clear()
        for ev in self._cal.upcoming_events():
            span = f"{ev.start_time}-{ev.end_time}" if ev.end_time else ev.start_time
            item = QListWidgetItem(f"{ev.event_date}  {span}  |  {ev.title} [{ev.source}]")
            item.setData(Qt.ItemDataRole.UserRole, ev.id)
            self._list.addItem(item)
