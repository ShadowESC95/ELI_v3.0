"""Proactive → Waiting for you: everything ELI put forward and has no answer to yet (planning.waiting), each answered here."""
from __future__ import annotations

import threading

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from eli.gui import design
from eli.gui.widgets.rows import Rows, button, row
from eli.utils.log import get_logger

log = get_logger(__name__)

_KINDS = {"habit": ("Habit", design.GOOD), "task": ("Task", design.BRAND_A), "fix": ("Fix for ELI", design.VIOLET)}
_ANSWERS = {"yes": ("Yes", "send", "Go ahead with it."),
            "always": ("Always", "plain", "Yes, and ELI may take this same step by itself from now on."),
            "no": ("No", "plain", "Not this. ELI learns from it what to put forward.")}


class WaitingPanel(QWidget):
    """Read and answered off the window's thread: a fix is checked on a copy of the code before it goes in."""
    counted = Signal(int)
    _read = Signal(list)
    _came_of_it = Signal(object, str)

    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        self.said = QLabel("")
        self.said.setWordWrap(True)
        self.said.setStyleSheet(f"color: {design.GOOD}; padding: 2px 4px;")
        self.said.hide()
        self.rows = Rows("Nothing is waiting for your answer. When ELI finds something it could do for you, a step it needs "
                         "your yes for, or a fix for its own code, it is listed here.")
        column.addWidget(self.said)
        column.addWidget(self.rows)
        self._shown = None
        self._answered = []
        self._reading = self._stale = False
        self._read.connect(self._came)
        self._came_of_it.connect(self._told)
        self._timer = QTimer(self)
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def refresh(self) -> None:
        if not self._reading:
            self._reading = True
            threading.Thread(target=self._read_now, daemon=True, name="eli-waiting").start()

    def _read_now(self) -> None:
        from eli.planning.waiting import waiting
        try:
            self._read.emit(waiting())
        except RuntimeError:
            log.debug("the window closed while what waits was read")

    def _came(self, items: list) -> None:
        self._reading = False
        if self._stale:   # begun before the last answer was given: it still lists what was answered
            self._stale = False
            self.refresh()
        else:
            self._show(items)

    def _show(self, items: list) -> None:
        items = [item for item in items if (item["kind"], item["id"]) not in self._answered]
        if items == self._shown:
            return
        self._shown = items
        self.counted.emit(len(items))
        self.rows.show_rows(self._row(item) for item in items)

    def _row(self, item: dict) -> QWidget:
        kind, colour = _KINDS[item["kind"]]
        controls = [button(words, lambda i=item, s=said: self.answer(i, s), look, tip)
                    for said, (words, look, tip) in _ANSWERS.items() if said in item["answers"]]
        return row(item["title"], item["detail"], *controls, badge=kind, colour=colour)

    def answer(self, item: dict, said: str) -> None:
        this = (item["kind"], item["id"])
        self._answered.append(this)
        self._show(self._shown or [])

        def give():
            from eli.planning.waiting import answer
            try:
                came = answer(*this, said)
            except Exception as failure:
                log.warning("an answer was not taken", exc_info=True)
                came = f"That did not work: {failure}"
            self._came_of_it.emit(this, came)
        threading.Thread(target=give, daemon=True, name="eli-answer").start()

    def _told(self, this: tuple, words: str) -> None:
        self._answered.remove(this)
        self._stale = self._reading
        self.said.setText(words)
        self.said.setVisible(bool(words))
        self.refresh()
