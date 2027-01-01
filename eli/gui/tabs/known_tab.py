"""Memory → What ELI knows: everything ELI keeps about the person, their work and this computer (eli/memory/known.py), to see, put
right and take away."""
from __future__ import annotations

import threading
from typing import Any

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QInputDialog, QLabel, QMessageBox, QVBoxLayout, QWidget

from eli.gui import design
from eli.gui.widgets.rows import Chooser, Rows, button, field, row
from eli.memory import known
from eli.utils.log import get_logger

log = get_logger(__name__)


class KnownTab(QWidget):
    """Read and changed off the window's thread: a store can hold many thousand rows."""
    _read = Signal(int, list)
    _done = Signal(str)

    def __init__(self, page: int = 60):
        super().__init__()
        self._page, self._shown, self._asked, self._items = page, page, 0, []
        column = QVBoxLayout(self)
        across = QHBoxLayout()
        self.store = Chooser(20)
        for key, (title, _read) in known.STORES.items():
            self.store.addItem(title, key)
        self.words = field(hint="Find in it")
        across.addWidget(self.store)
        across.addWidget(self.words, 1)
        column.addLayout(across)
        self.said = QLabel("")
        self.said.setWordWrap(True)
        self.said.setStyleSheet(f"color: {design.GOOD}; padding: 2px 4px;")
        self.said.hide()
        column.addWidget(self.said)
        self.rows = Rows("Nothing here.")
        column.addWidget(self.rows, 1)
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(250)
        self._typing.timeout.connect(self.refresh)
        self.words.textChanged.connect(lambda _text: self._typing.start())
        self.store.currentIndexChanged.connect(lambda _i: self.refresh())
        self._read.connect(self._came)
        self._done.connect(self._told)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def _away(self, does) -> None:
        threading.Thread(target=does, daemon=True, name="eli-known").start()

    def refresh(self) -> None:
        self._asked += 1
        self._shown = self._page
        asked, store, words = self._asked, self.store.currentData(), self.words.text()

        def read():
            try:
                found = known.listing(store, words)
            except Exception as failure:
                log.warning("what ELI knows could not be read", exc_info=True)
                found = [{"title": "This could not be read", "detail": str(failure), "can": ()}]
            try:
                self._read.emit(asked, found)
            except RuntimeError:
                log.debug("the window closed while this was read")
        self._away(read)

    def _came(self, asked: int, items: list) -> None:
        if asked == self._asked:
            self._items = items
            self._show()

    def _show(self) -> None:
        made = [self._row(item) for item in self._items[:self._shown]]
        left = len(self._items) - self._shown
        if left > 0:
            made.append(row(f"{left} more", "", button("Show more", self._more)))
        self.rows.show_rows(made)

    def _more(self) -> None:
        self._shown += self._page
        self._show()

    def _row(self, item: dict) -> QWidget:
        controls = []
        if "correct" in item["can"]:
            controls.append(button("Correct", lambda i=item: self._correct(i), tip="Put it in your own words."))
        if "forget" in item["can"]:
            controls.append(button("Forget", lambda i=item: self._forget(i), tip="Take it out of ELI, with what was made from it."))
        return row(item["title"], item["detail"], *controls)

    def _correct(self, item: dict) -> None:
        value, ok = QInputDialog.getMultiLineText(self, "Put it right", item["title"], item["value"])
        if ok:
            self._do(known.correct, item, value)

    def _forget(self, item: dict) -> None:
        buttons = QMessageBox.StandardButton
        if QMessageBox.question(self, "Forget this?", f"{item['title'][:300]}\n\nThis cannot be undone.",
                                buttons.Yes | buttons.No, buttons.No) == buttons.Yes:
            self._do(known.forget, item)

    def _do(self, what, *given: Any) -> None:
        def run():
            try:
                came = what(*given)
            except Exception as failure:
                log.warning("what ELI knows was not changed", exc_info=True)
                came = f"That did not work: {failure}"
            try:
                self._done.emit(came)
            except RuntimeError:
                log.debug("the window closed while this was changed")
        self._away(run)

    def _told(self, words: str) -> None:
        self.said.setText(words)
        self.said.setVisible(bool(words))
        self.refresh()
