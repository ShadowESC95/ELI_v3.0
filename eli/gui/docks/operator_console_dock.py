"""
Governed operator console for proposals, goals, autonomy policy, event feed, scheduler attention, and ranked operator priority.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QComboBox, QDockWidget, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTextEdit,
    QVBoxLayout, QWidget,
)
from eli.runtime.operator_state import operator_snapshot
from eli.execution.operator_actions import set_proposal_state
from eli.planning.operator_goal_actions import create_goal, set_goal_enabled
from eli.execution.operator_policy import VALID_POLICY_MODES, load_policy, set_policy_mode
from eli.runtime.operator_feed import safe_operator_feed
from eli.planning.autonomy_scheduler import scheduler_snapshot, scheduler_tick



class OperatorConsoleDock(QDockWidget):
    def __init__(self, parent=None):
        super().__init__("ELI Operator Console", parent)
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea |
            Qt.DockWidgetArea.RightDockWidgetArea
        )

        root = QWidget()
        layout = QVBoxLayout(root)

        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh")
        self.scheduler_btn = QPushButton("Scheduler Tick")
        self.goal_tick_btn = QPushButton("Goal Tick")
        self.drain_btn = QPushButton("Drain Proposals")
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.scheduler_btn)
        btn_row.addWidget(self.goal_tick_btn)
        btn_row.addWidget(self.drain_btn)
        layout.addLayout(btn_row)

        self.badges = QLabel("attention=0 | confirm=0 | blocked=0")
        layout.addWidget(self.badges)

        layout.addWidget(QLabel("Policy mode"))
        pol_row = QHBoxLayout()
        self.policy_mode = QComboBox()
        self.policy_mode.addItems(sorted(VALID_POLICY_MODES))
        self.policy_reason = QLineEdit()
        self.policy_reason.setPlaceholderText("Policy reason")
        self.policy_apply_btn = QPushButton("Apply Policy")
        pol_row.addWidget(self.policy_mode)
        pol_row.addWidget(self.policy_reason)
        pol_row.addWidget(self.policy_apply_btn)
        layout.addLayout(pol_row)

        self.summary = QTextEdit()
        self.summary.setReadOnly(True)
        layout.addWidget(self.summary)

        layout.addWidget(QLabel("Recent proposals"))
        self.proposals = QListWidget()
        layout.addWidget(self.proposals)

        proposal_row = QHBoxLayout()
        self.note = QLineEdit()
        self.note.setPlaceholderText("Operator note / reason")
        self.approve_btn = QPushButton("Approve")
        self.reject_btn = QPushButton("Reject")
        self.defer_btn = QPushButton("Defer")
        proposal_row.addWidget(self.note)
        proposal_row.addWidget(self.approve_btn)
        proposal_row.addWidget(self.reject_btn)
        proposal_row.addWidget(self.defer_btn)
        layout.addLayout(proposal_row)

        layout.addWidget(QLabel("Goal mission control"))
        goal_create = QHBoxLayout()
        self.goal_title = QLineEdit()
        self.goal_title.setPlaceholderText("Goal title")
        self.goal_objective = QLineEdit()
        self.goal_objective.setPlaceholderText("Goal objective")
        self.goal_create_btn = QPushButton("Create Goal")
        goal_create.addWidget(self.goal_title)
        goal_create.addWidget(self.goal_objective)
        goal_create.addWidget(self.goal_create_btn)
        layout.addLayout(goal_create)

        self.goals = QListWidget()
        layout.addWidget(self.goals)

        goal_toggle = QHBoxLayout()
        self.goal_enable_btn = QPushButton("Enable Goal")
        self.goal_disable_btn = QPushButton("Disable Goal")
        goal_toggle.addWidget(self.goal_enable_btn)
        goal_toggle.addWidget(self.goal_disable_btn)
        layout.addLayout(goal_toggle)

        layout.addWidget(QLabel("Attention queue"))
        self.attention = QTextEdit()
        self.attention.setReadOnly(True)
        layout.addWidget(self.attention)

        layout.addWidget(QLabel("Operator event feed"))
        self.feed = QTextEdit()
        self.feed.setReadOnly(True)
        layout.addWidget(self.feed)

        layout.addWidget(QLabel("Self model / autonomy"))
        self.self_model = QTextEdit()
        self.self_model.setReadOnly(True)
        layout.addWidget(self.self_model)

        self.setWidget(root)

        self.refresh_btn.clicked.connect(self.refresh_all)
        self.scheduler_btn.clicked.connect(self.run_scheduler_tick)
        self.goal_tick_btn.clicked.connect(self.run_goal_tick)
        self.drain_btn.clicked.connect(self.drain_to_memory)
        self.policy_apply_btn.clicked.connect(self.apply_policy_mode)

        self.approve_btn.clicked.connect(lambda: self._set_selected_state("approved"))
        self.reject_btn.clicked.connect(lambda: self._set_selected_state("rejected"))
        self.defer_btn.clicked.connect(lambda: self._set_selected_state("pending_confirmation"))

        self.goal_create_btn.clicked.connect(self.create_goal_from_ui)
        self.goal_enable_btn.clicked.connect(lambda: self._set_goal_enabled(True))
        self.goal_disable_btn.clicked.connect(lambda: self._set_goal_enabled(False))

        self._timer = QTimer(self)
        self._timer.setInterval(10000)
        self._timer.timeout.connect(self.refresh_all)
        self._timer.start()

        self.refresh_all()

    def _selected_proposal_id(self):
        item = self.proposals.currentItem()
        if not item:
            return None
        try:
            return item.data(Qt.ItemDataRole.UserRole)
        except Exception:
            return None

    def _selected_goal_id(self):
        item = self.goals.currentItem()
        if not item:
            return None
        try:
            return item.data(Qt.ItemDataRole.UserRole)
        except Exception:
            return None

    def _set_selected_state(self, state: str):
        pid = self._selected_proposal_id()
        if not pid:
            self.summary.append("No proposal selected.")
            return
        note = self.note.text().strip()
        out = set_proposal_state(pid, state, note=note, actor="operator_console")
        self.summary.append(f"proposal_state: {out}")
        self.refresh_all()

    def _set_goal_enabled(self, enabled: bool):
        gid = self._selected_goal_id()
        if not gid:
            self.summary.append("No goal selected.")
            return
        out = set_goal_enabled(gid, enabled)
        self.summary.append(f"goal_enabled: {out}")
        self.refresh_all()

    def create_goal_from_ui(self):
        title = self.goal_title.text().strip()
        objective = self.goal_objective.text().strip()
        out = create_goal(title=title, objective=objective or title)
        self.summary.append(f"goal_create: {out}")
        if out.get("ok"):
            self.goal_title.setText("")
            self.goal_objective.setText("")
        self.refresh_all()

    def apply_policy_mode(self):
        mode = self.policy_mode.currentText().strip()
        reason = self.policy_reason.text().strip()
        out = set_policy_mode(mode, actor="operator_console", reason=reason)
        self.summary.append(f"policy_apply: {out}")
        self.refresh_all()

    def run_scheduler_tick(self):
        try:
            out = scheduler_tick()
        except Exception as exc:
            out = {"ok": False, "error": str(exc)}
        self.summary.append(f"scheduler_tick: {out}")
        self.refresh_all()

    def run_goal_tick(self):
        try:
            from eli.planning.autonomy_controller import safe_goal_tick
            out = safe_goal_tick()
        except Exception as exc:
            out = {"ok": False, "error": str(exc)}
        self.summary.append(f"goal_tick: {out}")
        self.refresh_all()

    def drain_to_memory(self):
        try:
            from eli.planning.proposal_memory_bridge import drain_proposals_to_agent_memory
            out = drain_proposals_to_agent_memory(max_items=64, archive=True)
        except Exception as exc:
            out = {"ok": False, "error": str(exc)}
        self.summary.append(f"proposal_drain: {out}")
        self.refresh_all()

    def refresh_all(self):
        snap = operator_snapshot(limit=25)
        policy = load_policy()
        feed = safe_operator_feed(limit=25)
        sched = scheduler_snapshot(limit=25)

        psummary = snap.get("proposal_summary", {})
        gsummary = snap.get("goal_summary", {})
        smodel = snap.get("self_model", {})
        sstate = sched.get("state", {})
        attent_summary = sched.get("attention_summary", {})

        needs_now = int(attent_summary.get("needs_attention_now", 0) or 0)
        blocked = int(attent_summary.get("states", {}).get("blocked", 0) or 0)
        confirm = int(attent_summary.get("states", {}).get("pending_confirmation", 0) or 0)
        total_attention = sum(int(v) for v in (attent_summary.get("states", {}) or {}).values()) if isinstance(attent_summary.get("states", {}), dict) else 0
        self.badges.setText(f"attention={total_attention} | confirm={confirm} | blocked={blocked} | urgent={needs_now}")

        summary_lines = [
            "=== Operator Snapshot ===",
            f"policy={policy}",
            f"scheduler_state={sstate}",
            f"proposal_summary={psummary}",
            f"goal_summary={gsummary}",
            f"attention_summary={attent_summary}",
        ]
        self.summary.setPlainText("\n".join(summary_lines))

        try:
            idx = self.policy_mode.findText(policy.get("mode", "proposal_only"))
            if idx >= 0:
                self.policy_mode.setCurrentIndex(idx)
        except Exception:
            pass

        self.proposals.clear()
        for rec in snap.get("recent_proposals", {}).get("items", []):
            title = str(rec.get("title") or rec.get("summary") or rec.get("proposal_id") or "proposal")
            state = str(rec.get("approval_state") or "pending")
            pid = str(rec.get("proposal_id") or rec.get("id") or "")
            item = QListWidgetItem(f"[{state}] {title}")
            try:
                item.setData(Qt.ItemDataRole.UserRole, pid)
            except Exception:
                pass
            self.proposals.addItem(item)

        self.goals.clear()
        for goal in snap.get("active_goals", {}).get("items", []):
            title = str(goal.get("title") or goal.get("objective") or goal.get("goal_id") or "goal")
            priority = str(goal.get("priority") or "normal")
            state = str(goal.get("status") or "active")
            gid = str(goal.get("goal_id") or "")
            item = QListWidgetItem(f"[{priority}/{state}] {title}")
            try:
                item.setData(Qt.ItemDataRole.UserRole, gid)
            except Exception:
                pass
            self.goals.addItem(item)

        att_lines = []
        for rec in sched.get("attention", {}).get("items", []):
            att_lines.append(
                f"[score={rec.get('rank_score', 0):.1f}][{rec.get('severity')}/{rec.get('state')}] "
                f"{rec.get('title')} :: {rec.get('source')}"
            )
        self.attention.setPlainText("\n".join(att_lines))

        feed_lines = []
        for ev in feed.get("items", []):
            feed_lines.append(
                f"[rank={float(ev.get('rank_score', 0.0)):.1f}][{ev.get('kind')}] "
                f"{ev.get('state')} :: {ev.get('title')} :: {ev.get('source')}"
            )
        self.feed.setPlainText("\n".join(feed_lines))

        self.self_model.setPlainText(
            "=== Self Model ===\n"
            f"{smodel}\n"
        )
