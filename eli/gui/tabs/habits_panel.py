"""Proactive → Habits: what ELI does for the user by itself, at a time or whenever it starts."""
from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from PySide6.QtCore import QTime
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QTimeEdit, QVBoxLayout, QWidget)

from eli.gui import design
from eli.gui.widgets.rows import Rows, button, row, switch
from eli.planning.routines import AT_START, about, when_in_words

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class HabitsPanel(QWidget):
    def __init__(self, memory: Any, say: Callable[[str], None] = lambda words: None):
        super().__init__()
        self._memory, self._say = memory, say
        column = QVBoxLayout(self)
        top = QHBoxLayout()
        intro = QLabel("Tell ELI what to do for you by itself, or switch on what it found you ask for again and again.")
        intro.setWordWrap(True)
        intro.setStyleSheet(f"color: {design.MUTED};")
        top.addWidget(intro, 1)
        top.addWidget(button("Add a habit", self.add, "send"))
        column.addLayout(top)
        self.rows = Rows("No habits yet. Add one, or just use ELI: it puts forward what you ask for regularly.")
        column.addWidget(self.rows)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        rules = self._memory.get_habit_rules(enabled_only=False)
        self.rows.show_rows(self._row(r) for r in sorted(rules, key=lambda r: (not r["enabled"], r["trigger"] != AT_START,
                                                                               r["hour"], r["minute"])))

    def _row(self, rule: Dict[str, Any]) -> QWidget:
        return row(rule["command"], about(rule),
                   switch(rule["enabled"], lambda on: self.set_on(rule, on)),
                   button("Edit", lambda: self.edit(rule)), button("Delete", lambda: self.delete(rule), "stop"),
                   badge="" if rule["enabled"] or not rule["why"] else "Suggested by ELI", colour=design.VIOLET)

    def set_on(self, rule: Dict[str, Any], on: bool) -> None:
        """Switching on what ELI put forward is a yes to it: the offer in the chat closes too."""
        if on and rule["why"]:
            from eli.planning.waiting import answer
            self._say(answer("habit", rule["id"], "yes"))
        else:
            self._memory.toggle_habit_rule(rule["id"], on)
            self._say(f"“{rule['command']}” is {'on' if on else 'off'}.")
        self.refresh()

    def add(self) -> None:
        kept = self._asked()
        if kept:
            self._memory.add_habit_rule(**kept)
            self.refresh()

    def edit(self, rule: Dict[str, Any]) -> None:
        kept = self._asked(rule)
        if kept:
            self._memory.update_habit_rule(rule["id"], **{**kept, "days": kept["days"] or []})
            self.refresh()

    def delete(self, rule: Dict[str, Any]) -> None:
        if QMessageBox.question(self, "Delete a habit", f"Delete “{rule['command']}”, {when_in_words(rule)}?") \
                == QMessageBox.StandardButton.Yes:
            self._memory.delete_habit_rule(rule["id"])
            self.refresh()

    def _asked(self, rule: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        dialog = HabitDialog(self, rule or {})
        return dialog.kept() if dialog.exec() == QDialog.DialogCode.Accepted else None


class HabitDialog(QDialog):
    """What ELI is to do, in the words the user would ask for it with, and when."""

    def __init__(self, parent: QWidget, rule: Dict[str, Any]):
        super().__init__(parent)
        self.setWindowTitle("Change a habit" if rule else "Add a habit")
        form = QFormLayout(self)
        self.command = QLineEdit(str(rule.get("command") or ""))
        self.command.setPlaceholderText("Say it as you would in the chat: what's the weather in Lisbon")
        self.command.setMinimumWidth(self.command.fontMetrics().horizontalAdvance(self.command.placeholderText()) + 40)
        form.addRow("ELI does", self.command)
        self.when = QComboBox()
        self.when.addItem("At a time", "")
        self.when.addItem("Whenever ELI starts", AT_START)
        self.when.setCurrentIndex(max(0, self.when.findData(str(rule.get("trigger") or ""))))
        form.addRow("When", self.when)
        self.time = QTimeEdit(QTime(int(rule["hour"]), int(rule["minute"])) if rule else QTime.currentTime())
        form.addRow("Time", self.time)
        week = QWidget()
        across = QHBoxLayout(week)
        across.setContentsMargins(0, 0, 0, 0)
        self.days = []
        for n, day in enumerate(_DAYS):
            made = QPushButton(day)
            made.setCheckable(True)
            made.setChecked(n in (rule.get("days") or range(7)))
            made.setStyleSheet(design.switch(design.BRAND_A))
            across.addWidget(made)
            self.days.append(made)
        form.addRow("Days", week)
        self.when.currentIndexChanged.connect(lambda _: self._by_the_clock(form, week))
        self._by_the_clock(form, week)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self.command.textChanged.connect(lambda _: self._complete())
        for made in self.days:
            made.toggled.connect(lambda _: self._complete())
        self._complete()

    def _by_the_clock(self, form: QFormLayout, week: QWidget) -> None:
        for field in (self.time, week):
            form.setRowVisible(field, not self.when.currentData())

    def _complete(self) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            bool(self.command.text().strip()) and any(d.isChecked() for d in self.days))

    def kept(self) -> Dict[str, Any]:
        command = " ".join(self.command.text().split())
        days = [n for n, d in enumerate(self.days) if d.isChecked()]
        kept = {"command": command, "hour": self.time.time().hour(), "minute": self.time.time().minute(),
                "days": None if len(days) == 7 else days, "trigger": self.when.currentData()}
        return {**kept, "name": f"{command[:1].upper()}{command[1:]}, {when_in_words(kept)}"}
