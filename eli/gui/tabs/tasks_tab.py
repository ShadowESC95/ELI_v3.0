"""ELI v3 — Tasks tab.

On top, the tasks ELI works through by itself (planning.work_loop): how far each is, what waits for a
yes, what it changed and the way to put that back.

Below, the home for ADVANCED / SCHEDULED / OVERNIGHT background work: anything submitted
to the shared BackgroundTasks pool — coding jobs, and timed tasks created by
"research X overnight", "build Y at 2am", etc. (runtime.scheduled_tasks).

Shows every job (scheduled / running / done / failed / cancelled) with its kind,
status, scheduled time, and a one-line note; click a row to see its full result;
cancel a selected job (a scheduled job is un-armed; a running one is best-effort).

Threading rule: only the GUI thread touches Qt — a QTimer polls the pool's status.
"""
from __future__ import annotations

from datetime import datetime

from eli.gui.panels._qt import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QTextEdit, QAbstractItemView, QHeaderView, QTimer, Qt,
    QDialog, QFormLayout, QLineEdit, QComboBox, QListWidget, QMessageBox,
)
from eli.utils.log import get_logger

log = get_logger(__name__)

_STATUS_COLOR = {
    "scheduled": "#22d3ee", "running": "#ffd166", "done": "#34f5c5",
    "failed": "#ff5d73", "cancelled": "#8aa4c8", "queued": "#c4a5ff",
    "interrupted": "#fb923c",
}


class TasksTab(QWidget):
    """Live view of all background + scheduled tasks."""

    def __init__(self, parent_window=None):
        super().__init__()
        self._parent_window = parent_window
        self._rows: list = []  # row index -> job id
        self._goals: list = []  # row index -> work_loop.progress_report's row
        self._goals_read = None  # when the files behind that were written
        self._build_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(1500)
        self._refresh()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Tasks ELI works through by itself, in your pauses"))
        self.goals = QTableWidget(0, 4)
        self.goals.setHorizontalHeaderLabels(["Task", "State", "Done", "Last step"])
        self.goals.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.goals.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.goals.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.goals.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.goals.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.goals.itemSelectionChanged.connect(self._on_goal)
        layout.addWidget(self.goals, stretch=2)
        goal_row = QHBoxLayout()
        self.goal_buttons = {}
        for name, tip, does in (
                ("Yes", "Go on with this task, with the step that waits when one does.", lambda: self._answer(True)),
                ("Always", "Yes, and ELI may take this same step by itself from now on.", lambda: self._answer(True, always=True)),
                ("No", "Not that step: ELI looks for another way. With no step waiting, the task is put away.", lambda: self._answer(False)),
                ("Pause", "Pause this task, or go on with it.", self._pause_goal),
                ("Undo", "Put back everything this task changed on disk.", self._undo_goal)):
            button = QPushButton(name)
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, run=does: run())
            goal_row.addWidget(button)
            self.goal_buttons[name] = button
        allowed = QPushButton("Always allowed…")
        allowed.setToolTip("The steps you said ELI may always take by itself, and taking that back.")
        allowed.clicked.connect(self._show_allowed)
        goal_row.addStretch()
        goal_row.addWidget(allowed)
        layout.addLayout(goal_row)

        hdr = QLabel(
            "🗓️  Advanced & scheduled tasks — coding jobs and overnight work "
            "(e.g. “research X overnight”, “build Y at 2am”). Results also surface "
            "in the Proactive panel."
        )
        hdr.setWordWrap(True)
        layout.addWidget(hdr)

        filt_row = QHBoxLayout()
        filt_row.addWidget(QLabel("Project:"))
        self.project_filter = QComboBox()
        self.project_filter.addItem("All projects")
        self.project_filter.currentTextChanged.connect(lambda *_: self._refresh())
        filt_row.addWidget(self.project_filter)
        filt_row.addStretch()
        layout.addLayout(filt_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Kind", "Status", "When / Elapsed", "Note"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._on_select)
        layout.addWidget(self.table, stretch=3)

        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setPlaceholderText("Select a task to see its full result.")
        layout.addWidget(self.result, stretch=2)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("➕ Add task")
        add_btn.setToolTip("Schedule an overnight/timed task (same as saying it in chat).")
        add_btn.clicked.connect(self._add_task)
        btn_row.addWidget(add_btn)
        self.edit_btn = QPushButton("✏️ Edit / reschedule")
        self.edit_btn.setToolTip("Change the request or time of a selected SCHEDULED task.")
        self.edit_btn.clicked.connect(self._edit_task)
        btn_row.addWidget(self.edit_btn)
        refresh_btn = QPushButton("🔄 Refresh")
        refresh_btn.clicked.connect(self._refresh)
        btn_row.addWidget(refresh_btn)
        self.cancel_btn = QPushButton("✕ Cancel selected")
        self.cancel_btn.clicked.connect(self._cancel_selected)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addStretch()
        self.summary = QLabel("")
        btn_row.addWidget(self.summary)
        layout.addLayout(btn_row)

    # ── data ──
    def _bt(self):
        try:
            from eli.runtime.background_tasks import get_background_tasks
            return get_background_tasks()
        except Exception:
            return None

    def _selected_jid(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._rows):
            return self._rows[r]
        return None

    def _selected_goal(self) -> dict:
        r = self.goals.currentRow()
        return self._goals[r] if 0 <= r < len(self._goals) else {}

    def _refresh_goals(self):
        from eli.planning.goal_tick import pending_goal_proposals
        from eli.planning.work_loop import progress_report
        from eli.planning.goal_store import goal_store_path
        from eli.planning.proposal_queue import queue_path
        written = [f.stat().st_mtime_ns if f.exists() else 0 for f in (goal_store_path(), queue_path())]
        if written != self._goals_read:
            self._goals_read = written
            asked = {p["goal_id"]: p["proposal_id"] for p in pending_goal_proposals()}
            rows = [{**g, "proposal_id": asked.get(g["goal_id"], "")} for g in progress_report()["goals"]]
            keep = self._selected_goal().get("goal_id")
            self._goals = rows
            self.goals.blockSignals(True)
            self.goals.setRowCount(len(rows))
            for i, g in enumerate(rows):
                for c, text in enumerate((
                        g["title"], _goal_state(g), f"{g['met']} of {g['asked']}",
                        g["waiting"] or g["last_step"])):
                    self.goals.setItem(i, c, QTableWidgetItem(text))
                if g["goal_id"] == keep:
                    self.goals.selectRow(i)
            self.goals.blockSignals(False)
        g = self._selected_goal()
        for name in ("Yes", "Always", "No"):
            self.goal_buttons[name].setEnabled(bool(g.get("proposal_id")) and (name != "Always" or bool(g["waiting"])))
        self.goal_buttons["Pause"].setEnabled(g.get("status") == "active")
        self.goal_buttons["Pause"].setText("Pause" if g.get("enabled", True) else "Go on")
        self.goal_buttons["Undo"].setEnabled(bool(g))

    def _on_goal(self):
        g = self._selected_goal()
        if g:
            from eli.planning.goal_store import goal_named
            from eli.planning.work_loop import report
            self._show(report(goal_named(g["goal_id"])))
        self._refresh_goals()

    def _answer(self, yes: bool, always: bool = False):
        from eli.planning.goal_tick import answer_goal_proposal
        out = answer_goal_proposal(self._selected_goal().get("proposal_id", ""), yes, always=always)
        if not out["ok"]:
            self._show(out["detail"])
        self._refresh_goals()

    def _pause_goal(self):
        from eli.planning.operator_goal_actions import set_goal_enabled
        g = self._selected_goal()
        set_goal_enabled(g["goal_id"], not g["enabled"])
        self._refresh_goals()

    def _undo_goal(self):
        """As a job: what is put back can be large, and the window is not to wait for it."""
        from eli.execution.executor_enhanced import execute
        g = self._selected_goal()
        jid = self._bt().submit(f"undo {g['title']}", execute, "UNDO", {"goal": g["goal_id"]})
        self._show(f"Putting back what \"{g['title']}\" changed, as job #{jid} below.")

    def _show_allowed(self):
        self._allowed_dialog().exec()

    def _allowed_dialog(self) -> "QDialog":
        from eli.runtime.authority_gate import allow_own_work, own_work, standing
        dlg = QDialog(self)
        dlg.setWindowTitle("Always allowed")
        box = QVBoxLayout(dlg)
        kept = QListWidget()
        allowed = own_work()
        kept.addItems([f"{this} ({standing(this)})" for this in allowed])
        box.addWidget(QLabel("You said ELI may take these steps by itself, without asking:"))
        box.addWidget(kept)
        stop = QPushButton("Ask me again about the selected one")

        def _ask_again():
            if kept.currentItem() is not None:
                allow_own_work(allowed.pop(kept.currentRow()), False)
                kept.takeItem(kept.currentRow())
        stop.clicked.connect(_ask_again)
        box.addWidget(stop)
        return dlg

    def _refresh(self):
        self._refresh_goals()
        bt = self._bt()
        if bt is None:
            return
        try:
            tasks = bt.list(limit=50, housekeeping=True)
        except Exception as e:
            log.debug(f"[TASKS] list failed: {e}")
            return
        # Project filter: repopulate the dropdown from distinct project owners,
        # then filter the displayed rows. Signals blocked to avoid re-entrancy.
        projects = sorted({(t.get("meta") or {}).get("project") for t in tasks
                           if (t.get("meta") or {}).get("project")})
        sel = self.project_filter.currentText()
        self.project_filter.blockSignals(True)
        self.project_filter.clear()
        self.project_filter.addItems(["All projects"] + projects)
        idx = self.project_filter.findText(sel)
        self.project_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.project_filter.blockSignals(False)
        chosen = self.project_filter.currentText()
        if chosen and chosen != "All projects":
            tasks = [t for t in tasks if (t.get("meta") or {}).get("project") == chosen]
        keep = self._selected_jid()
        self.table.setRowCount(len(tasks))
        self._rows = []
        for i, t in enumerate(tasks):
            jid = t.get("id")
            self._rows.append(jid)
            status = str(t.get("status") or "")
            if status == "scheduled" and t.get("scheduled_for"):
                whenc = "@ " + datetime.fromtimestamp(float(t["scheduled_for"])).strftime("%H:%M %d %b")
            else:
                whenc = f"{t.get('elapsed_s', 0)}s"
            vals = [str(jid), str(t.get("kind") or ""), status, whenc, _note(t)]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 2:
                    col = _STATUS_COLOR.get(status)
                    if col:
                        item.setForeground(Qt.GlobalColor.white)
                self.table.setItem(i, c, item)
        # restore selection
        if keep in self._rows:
            self.table.selectRow(self._rows.index(keep))
        try:
            st = bt.stats()
            self.summary.setText(
                "  ".join(f"{k}:{v}" for k, v in (st.get("by_status") or {}).items()))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    def _on_select(self):
        jid = self._selected_jid()
        bt = self._bt()
        if jid is None or bt is None:
            return
        d = bt.get(jid, include_result=True) or {}
        res = d.get("result")
        body = [f"**Task #{jid}**: {d.get('name') or d.get('kind')} ({d.get('status')})"]
        if d.get("error"):
            body.append("ERROR:\n\n```\n" + str(d["error"]) + "\n```")
        if res is not None:
            body.append(_format_result(res))
        elif _note(d):
            body.append(_note(d))
        self._show("\n\n".join(body))

    def _show(self, text: str):
        try:
            from eli.runtime.rich_document import put_html, to_html
            html, images = to_html(text, color=self.result.palette().text().color().name(),
                                   font=self.result.font(),
                                   scale=self.result.devicePixelRatioF())
            put_html(self.result.document(), html, images)
        except Exception:
            log.debug("task result shown as plain text", exc_info=True)
            self.result.setPlainText(text)

    def _cancel_selected(self):
        jid = self._selected_jid()
        bt = self._bt()
        if jid is None or bt is None:
            return
        ok = bt.cancel(jid)             # a cancel that takes also drops the stored record
        self.result.setPlainText(f"Cancel job #{jid}: {'cancelled' if ok else 'could not cancel (already running/finished)'}")
        self._refresh()

    # ── add / edit (Habits-style CRUD) ──
    def _task_dialog(self, title: str, request: str = "", when: str = "overnight",
                     kind: str = "auto"):
        """Modal for a scheduled task. Returns (request, when, kind) or None."""
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        form = QFormLayout(dlg)
        req_edit = QLineEdit(request)
        req_edit.setPlaceholderText("e.g. research a new battery chemistry")
        when_edit = QLineEdit(when)
        when_edit.setPlaceholderText("overnight · tonight · at 2am · in 3 hours · tomorrow")
        kind_combo = QComboBox()
        # Every kind the scheduler can dispatch (scheduled_tasks._WORKERS), so editing keeps the job's kind.
        from eli.runtime.task_admin import KNOWN_KINDS
        kind_combo.addItems(list(KNOWN_KINDS))
        kind_combo.setCurrentText(kind if kind in KNOWN_KINDS else "auto")
        form.addRow("Task:", req_edit)
        form.addRow("When:", when_edit)
        form.addRow("Kind:", kind_combo)
        btns = QHBoxLayout()
        ok = QPushButton("Schedule"); cancel = QPushButton("Cancel")
        ok.clicked.connect(dlg.accept); cancel.clicked.connect(dlg.reject)
        btns.addStretch(); btns.addWidget(cancel); btns.addWidget(ok)
        form.addRow(btns)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        r = req_edit.text().strip()
        if not r:
            QMessageBox.warning(self, "Task", "A task description is required.")
            return None
        return r, when_edit.text().strip() or "overnight", kind_combo.currentText()

    def _schedule(self, request: str, when: str, kind: str, recurring: bool = False):
        from eli.runtime.scheduled_tasks import schedule_request
        return schedule_request(request, when_spec=when,
                                kind=(None if kind == "auto" else kind),
                                recurring=bool(recurring))

    def _add_task(self):
        vals = self._task_dialog("Add scheduled task")
        if not vals:
            return
        r = self._schedule(*vals)
        if r.get("ok"):
            self.result.setPlainText(f"Scheduled job #{r['job_id']} ({r['kind']}) for {r['when_human']}.")
        else:
            QMessageBox.warning(self, "Task", f"Couldn't schedule: {r.get('error')}")
        self._refresh()

    def _edit_task(self):
        jid = self._selected_jid()
        bt = self._bt()
        if jid is None or bt is None:
            return
        d = bt.get(jid) or {}
        if d.get("status") != "scheduled":
            QMessageBox.information(self, "Edit", "Only a SCHEDULED task can be edited/rescheduled.")
            return
        meta = d.get("meta") or {}
        vals = self._task_dialog("Edit / reschedule task",
                                 request=str(meta.get("request") or ""),
                                 when=str(meta.get("when_spec") or "overnight"),
                                 kind=str(meta.get("kind") or "auto"))
        if not vals:
            return
        bt.cancel(jid)                  # un-arm the old timer and drop its stored record
        # Preserve recurrence: editing a nightly job keeps it recurring.
        r = self._schedule(*vals, recurring=bool(meta.get("recurring")))
        if r.get("ok"):
            self.result.setPlainText(f"Rescheduled → job #{r['job_id']} ({r['kind']}) for {r['when_human']}.")
        else:
            QMessageBox.warning(self, "Task", f"Couldn't reschedule: {r.get('error')}")
        self._refresh()


def _goal_state(g) -> str:
    if g["status"] != "active":
        return "finished" if g["status"] == "done" else f"given up: {g['stop_reason']}"
    if g["proposal_id"]:
        return "waits for your answer" if g["waiting"] else "suggested: shall I?"
    return "paused" if not g["enabled"] else "working on it" if g["agreed"] else "not started"


def _note(t) -> str:
    """What the job is, and while it runs how far it has got."""
    note = str(t.get("note") or "") if t.get("status") != "running" else ""
    if not note:
        note = str(t.get("name") or "")
    p = t.get("progress") or {}
    if t.get("status") == "running" and p.get("total"):
        note += f" · {p.get('stage') or 'working'} {p.get('done', 0)}/{p['total']}"
        if t.get("eta_s"):
            note += f" · about {max(1, round(float(t['eta_s']) / 60))} min left"
    return note


def _format_result(res) -> str:
    """The whole result: the task view is where it is read in full."""
    try:
        if isinstance(res, dict):
            for k in ("answer", "report", "reflection", "script_path", "path", "content", "response"):
                if res.get(k):
                    return str(res[k])
            import json
            return "```\n" + json.dumps(res, indent=2, default=str) + "\n```"
        return str(res)
    except Exception:
        return repr(res)
