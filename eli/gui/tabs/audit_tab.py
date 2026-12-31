"""The Audit page: what ELI did, one row for each request with how it ended, whether that record was ever changed, and how the
last answer was put together."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget

from eli.gui import design
from eli.gui.widgets.background import start
from eli.gui.widgets.rows import Choice, Chooser, button, field, heading
from eli.runtime import orchestrator_audit_ledger as ledger

_COLUMNS = ("When", "What ELI did", "How it ended", "Took", "Sure")


def _name(action: str) -> str:
    return str(action or "").replace("_", " ").capitalize() or "Answered"


def _took(ms: Any) -> str:
    if ms is None:
        return ""
    return f"{float(ms):.0f} ms" if float(ms) < 1000 else f"{float(ms) / 1000:.1f} s"


def _ended(row: Dict[str, Any]) -> str:
    return str(row.get("outcome") or ("ok" if row.get("ok") else "failed"))


def _whole(found: Dict[str, Any]) -> tuple:
    """What the check of the record says, and its colour."""
    if found.get("__error__"):
        return f"The record could not be checked: {found['__error__']}", design.WARN
    if not found.get("ok"):
        broken = found.get("first_break") or {}
        return f"The record was changed after it was written, first at entry {broken.get('id')}: {broken.get('reason')}", design.BAD
    said = f"The record is whole: {found.get('checked', 0)} entries checked, none changed, removed or moved."
    if found.get("checked") and not found.get("keyed"):
        said += " It is not signed with this computer's own key."
    return said, design.GOOD


class RecordPage(QWidget):
    def __init__(self):
        super().__init__()
        self._rows: List[Dict[str, Any]] = []
        self._shown: List[Dict[str, Any]] = []
        self._reading = False
        column = QVBoxLayout(self)
        column.addWidget(heading("What ELI did", "Every request, command, background job and step ELI took by itself, and how it "
                                 "ended. What was said is not kept here."))
        self.whole = QLabel("Checking the record…")
        self.whole.setWordWrap(True)
        column.addWidget(self.whole)

        across = QHBoxLayout()
        self.search = field(hint="Find an action, a result or a request")
        self.search.textChanged.connect(lambda _: self._show())
        across.addWidget(self.search, 1)
        self.ended = Choice((("All", None), ("Worked", True), ("Did not", False)))
        self.ended.currentIndexChanged.connect(lambda _: self._show())
        across.addWidget(self.ended)
        self.source = Chooser(14)
        self.source.addItem("From anywhere", None)
        self.source.currentIndexChanged.connect(lambda _: self._show())
        across.addWidget(self.source)
        across.addWidget(button("Check again", self.refresh, tip="Read the record again and check that nothing in it was changed."))
        column.addLayout(across)

        self.table = QTableWidget(0, len(_COLUMNS))
        self.table.setHorizontalHeaderLabels(_COLUMNS)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for i in range(len(_COLUMNS)):
            self.table.horizontalHeader().setSectionResizeMode(
                i, QHeaderView.ResizeMode.Stretch if i in (1, 2) else QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._about)
        column.addWidget(self.table, 1)
        self.about = QLabel("Choose a row to see all that is kept of it.")
        self.about.setWordWrap(True)
        self.about.setTextInteractionFlags(self.about.textInteractionFlags().TextSelectableByMouse)
        self.about.setStyleSheet(f"color: {design.MUTED}; padding: 4px 2px;")
        column.addWidget(self.about)

        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self.isVisible() and self.refresh())
        self._timer.start(15_000)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        """The whole chain is walked, so not on the window's thread."""
        if not self._reading:
            self._reading = True
            start(lambda: {"whole": ledger.verify_chain(), "rows": ledger.recent_turns(limit=1000)}, self._read)

    def _read(self, came: Dict[str, Any]) -> None:
        self._reading = False
        words, colour = _whole(came if "__error__" in came else came["whole"])
        self.whole.setText(words)
        self.whole.setStyleSheet(f"color: {colour}; background: {design.alpha(colour, 0.10)}; border-radius: 8px; padding: 6px 10px;")
        rows = came.get("rows", self._rows)
        if rows != self._rows or not rows:
            self._rows = rows
            for source in sorted({r["source"] for r in rows if r["source"]}):
                if self.source.findData(source) < 0:
                    self.source.addItem(source.replace("_", " "), source)
            self._show()

    def _show(self) -> None:
        words, ended, source = self.search.text().lower().split(), self.ended.currentData(), self.source.currentData()
        self._shown = [r for r in self._rows if ended in (None, r["ok"]) and source in (None, r["source"])
                       and all(w in f"{_name(r['action'])} {r['action']} {_ended(r)} {r['request_id']} {r['agents_used']}".lower()
                               for w in words)]
        chosen = self._chosen()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._shown))
        today = time.strftime("%Y-%m-%d")
        for i, r in enumerate(self._shown):
            when = datetime.fromtimestamp(float(r["ts"] or 0))
            sure = "" if r["confidence"] is None else f"{float(r['confidence']):.0%}"
            for k, text in enumerate((when.strftime("%H:%M:%S" if when.strftime("%Y-%m-%d") == today else "%d %b %Y %H:%M"),
                                      ("↳ " if r["parent_request_id"] else "") + _name(r["action"]), _ended(r), _took(r["elapsed_ms"]), sure)):
                item = QTableWidgetItem(text)
                if k == 2:
                    item.setForeground(design.colour(design.GOOD if r["ok"] else design.BAD))
                self.table.setItem(i, k, item)
        self.table.clearSelection()
        self.table.blockSignals(False)
        kept = next((i for i, r in enumerate(self._shown) if r["id"] == chosen), None)
        if kept is not None:
            self.table.selectRow(kept)
        else:
            self._about()

    def _chosen(self) -> Any:
        return getattr(self, "_chosen_id", None)

    def _about(self) -> None:
        picked = self.table.selectionModel().selectedRows()
        if not picked:
            self._chosen_id = None
            self.about.setText("Choose a row to see all that is kept of it." if self._shown else
                               "Nothing here yet." if not self._rows else "Nothing in the record fits that.")
            return
        r = self._shown[picked[0].row()]
        self._chosen_id = r["id"]
        facts = (("Entry", r["id"]), ("When", datetime.fromtimestamp(float(r["ts"] or 0)).strftime("%d %b %Y %H:%M:%S")),
                 ("Action", r["action"]), ("Result", _ended(r)), ("Took", _took(r["elapsed_ms"])), ("From", r["source"]),
                 ("Reasoning", r["reasoning_mode"]), ("Agents", r["agents_used"]), ("Request", r["request_id"]),
                 ("Followed from", r["parent_request_id"]))
        self.about.setText("  ·  ".join(f"{name}: {value}" for name, value in facts if value not in (None, "")))


class AuditTab(QTabWidget):
    def __init__(self):
        super().__init__()
        from eli.gui.labs.orchestration_tab import _OrchestrationTab
        self.record, self.answer = RecordPage(), _OrchestrationTab()
        self.addTab(self.record, "What ELI did")
        self.addTab(self.answer, "How the last answer was made")
