"""SelfImproveMixin — 4 EliMainWindow methods (v3 GUI mixin split)."""
from __future__ import annotations

import time
from eli.gui.main_window._common import *  # noqa: F401,F403


class SelfImproveMixin:
    def _update_failures_display(self, text: str):
        self.failures_display.setPlainText(text)

    def _update_improvements_display(self, text: str):
        self.improvements_display.append(text)

    # ── fix candidates: the owner's yes or no, the same gated applier as in chat ──
    def _si_refresh_candidates(self):
        def worker():
            try:
                from eli.runtime.self_improvement import get_self_improvement
                self.self_improve_candidates_signal.emit(list(get_self_improvement().waiting_candidates()))
            except Exception as e:
                self.self_improve_improvements_signal.emit(f"Could not read the fix candidates: {e}")
        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _update_candidates(self, candidates: list):
        self._si_candidates = {int(c["id"]): c for c in candidates or []}
        self.candidates_list.clear()
        self.candidate_display.clear()
        from eli.runtime.self_improvement import candidate_lines
        for c in candidates or []:
            item = QListWidgetItem(candidate_lines([c])[0])
            item.setData(Qt.ItemDataRole.UserRole, int(c["id"]))
            self.candidates_list.addItem(item)

    def _si_show_candidate(self, current, _previous=None):
        if current is None:
            self.candidate_display.clear()
            return
        from eli.runtime.self_improvement import candidate_lines
        c = getattr(self, "_si_candidates", {}).get(current.data(Qt.ItemDataRole.UserRole))
        self.candidate_display.setPlainText("\n".join(candidate_lines([c])) if c else "")

    def _si_decide_candidate(self, approve: bool):
        item = self.candidates_list.currentItem()
        if item is None:
            self.self_improve_improvements_signal.emit("Pick a fix candidate first.")
            return
        cid = int(item.data(Qt.ItemDataRole.UserRole))

        def worker():
            try:
                from eli.execution.executor_enhanced import execute
                res = execute("APPROVE_CANDIDATE", {"candidate_ids": [cid],
                                                    "decision": "approve" if approve else "decline"})
                self.self_improve_improvements_signal.emit(str(res.get("content") or res.get("error") or res))
            except Exception as e:
                self.self_improve_improvements_signal.emit(f"Candidate {cid} could not be decided: {e}")
            self._si_refresh_candidates()
        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _si_approve_candidate(self):
        self._si_decide_candidate(True)

    def _si_decline_candidate(self):
        self._si_decide_candidate(False)

    def _si_analyze_failures(self):
        def worker():
            try:
                from eli.runtime.self_improvement import failure_lines, get_self_improvement
                said = failure_lines(get_self_improvement().analyze_failures(min_cluster_size=1))
                self.self_improve_failures_signal.emit("\n".join(said) or "No failure on record.")
            except Exception as e:
                self.self_improve_failures_signal.emit(f"The failure record could not be read: {e}")
        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _si_run_cycle(self, *, diagnose: bool = True):
        """Diagnose the failures no diagnosis is open for (unless only what was learned is asked for), then what ELI has
        learned and how each lesson has done, how it went about its tasks, and the improvements logged, both in the
        analysis window."""
        def worker():
            from eli.runtime import lessons
            from eli.runtime.self_improvement import DEFAULT_ANALYSIS_DAYS, analysis_lines, get_self_improvement
            said = []
            if diagnose:
                try:
                    said += analysis_lines(get_self_improvement().analyze_and_improve()) + [""]
                except Exception as e:
                    said += [f"The diagnosis could not run: {e}", ""]
            try:
                said += ["What ELI has learned:"] + (lessons.lines() or ["nothing yet"])
            except Exception as e:
                said.append(f"The lessons could not be read: {e}")
            try:
                from eli.planning.work_loop import approach_lines
                tasks = approach_lines(since=time.time() - DEFAULT_ANALYSIS_DAYS * 86400)
            except Exception as e:
                tasks = [f"The tasks could not be read: {e}"]
            if tasks:
                said += ["", f"How ELI went about its tasks in the last {DEFAULT_ANALYSIS_DAYS} days:"] + tasks
            try:
                rows = get_self_improvement().memory._get_connection().execute(
                    "SELECT category, description, status FROM improvements WHERE timestamp >= ? ORDER BY timestamp DESC",
                    (time.time() - DEFAULT_ANALYSIS_DAYS * 86400,)).fetchall()
            except Exception as e:
                rows, said = [], said + [f"The improvements could not be read: {e}"]
            if rows:
                said += ["", f"Improvements logged in the last {DEFAULT_ANALYSIS_DAYS} days:"]
                said += [f"[{status or 'pending'}] {category}: {description or ''}" for category, description, status in rows]
            self.self_improve_improvements_signal.emit("\n".join(said))
        import threading
        threading.Thread(target=worker, daemon=True).start()
