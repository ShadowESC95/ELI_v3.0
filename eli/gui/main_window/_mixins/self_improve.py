"""The Self-Improve tab: the failure record, lessons and how tasks went."""
from __future__ import annotations

from eli.gui.main_window._common import *  # noqa: F401,F403


class SelfImproveMixin:
    def _update_failures_display(self, text: str):
        self.failures_display.setPlainText(text)

    def _update_improvements_display(self, text: str):
        self.improvements_display.append(text)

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
        """Diagnose open failures (unless diagnose is off), then list what ELI has learned, how it went about its tasks
        and the improvements logged in the analysis window."""
        def worker():
            from eli.runtime.self_improvement import analysis_lines, get_self_improvement, learned_lines
            said = []
            if diagnose:
                try:
                    said += analysis_lines(get_self_improvement().analyze_and_improve()) + [""]
                except Exception as e:
                    said += [f"The diagnosis could not run: {e}", ""]
            said += learned_lines()
            self.self_improve_improvements_signal.emit("\n".join(said))
        import threading
        threading.Thread(target=worker, daemon=True).start()
