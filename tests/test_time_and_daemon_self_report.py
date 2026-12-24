"""Two things ELI got wrong about itself, from one live 2.3.8 session.

**The clock.** At 10:47 ELI opened with "Morning's barely past noon" and the user
had to correct it. `part_of_day()` had existed in eli/runtime/reflection.py all
along and was correct, but only the proactive daemon's greeting and the daily-report
title called it — the chat prompt never carried the time, so the model guessed.
Three separate output blocklists already stripped "current time (authoritative" from
replies, filtering a string nothing produced: the consumers outlived the producer.

**The daemon.** In the same session the startup log said "Daemon started — continuous
learning active", the daemon visibly produced world suggestions, a news digest and a
pattern analysis, and the identity audit reported `daemon_running=False pid=0`.
`frontier_status` only looked for `proactive/daemon.pid`, and the GUI runs the daemon
as a thread inside its own process, so no pid file is ever written. Disowning a
capability you are actively using is the same class of fault as claiming one you lack.
"""
import re
from datetime import datetime


# ── the clock ─────────────────────────────────────────────────────────────────

def _reply_system(text: str = "what's on for this afternoon?") -> str:
    """The system prompt a reply is written under, built by the engine as a turn builds it."""
    from eli.kernel.engine import CognitiveEngine
    return CognitiveEngine.__new__(CognitiveEngine)._build_enhanced_system(compact=True, user_input=text)


def test_the_prompt_carries_the_current_time_once():
    assert _reply_system().count("CURRENT TIME (authoritative") == 1, "the model has no idea what time it is, or is told it twice"


def test_the_time_in_the_prompt_is_actually_now():
    m = re.search(r"CURRENT TIME[^\n]*?(\d{2}):(\d{2})", _reply_system())
    assert m, "no clock time found in the prompt"
    now = datetime.now()
    prompt_minutes = int(m.group(1)) * 60 + int(m.group(2))
    real_minutes = now.hour * 60 + now.minute
    assert abs(prompt_minutes - real_minutes) <= 2, "the injected time is not the wall clock"


def test_the_part_of_day_matches_the_hour():
    from eli.runtime.reflection import part_of_day
    assert f"({part_of_day()};" in _reply_system(), f"the prompt does not say it is {part_of_day()}"


def test_a_greeting_is_told_the_time_once_too():
    from eli.kernel.engine import CognitiveEngine
    eng = CognitiveEngine.__new__(CognitiveEngine)
    eng.session_id = "clock-check"
    brief = eng._build_phatic_handoff_brief("morning!")
    assert "CURRENT TIME (authoritative" not in brief, "the brief's rules name the clock; the time is stated once"
    assert eng._build_phatic_minimal_system("morning!", situation_brief=brief).count("CURRENT TIME (authoritative") == 1


# ── the daemon ────────────────────────────────────────────────────────────────

def test_is_running_does_not_construct_a_daemon():
    """A status check that creates the thing it reports on is not a status check."""
    import eli.planning.proactive_daemon as pd
    before = pd._daemon
    pd.is_running()
    assert pd._daemon is before


def test_no_daemon_reports_not_running(monkeypatch):
    import eli.planning.proactive_daemon as pd
    monkeypatch.setattr(pd, "_daemon", None, raising=False)
    state = pd.is_running()
    assert state["running"] is False and state["mode"] == "none"


def test_a_live_in_process_daemon_is_reported_running(monkeypatch):
    import eli.planning.proactive_daemon as pd

    class _Live:
        running = True

    class _Thread:
        @staticmethod
        def is_alive():
            return True

    monkeypatch.setattr(pd, "_daemon", _Live(), raising=False)
    monkeypatch.setattr(pd, "_daemon_thread", _Thread(), raising=False)
    assert pd.is_running()["running"] is True


def test_a_dead_thread_is_not_reported_running(monkeypatch):
    """The flag stays True if the thread dies without calling stop(), so the flag
    alone would keep claiming the daemon is alive after it crashed."""
    import eli.planning.proactive_daemon as pd

    class _Live:
        running = True

    class _Dead:
        @staticmethod
        def is_alive():
            return False

    monkeypatch.setattr(pd, "_daemon", _Live(), raising=False)
    monkeypatch.setattr(pd, "_daemon_thread", _Dead(), raising=False)
    state = pd.is_running()
    assert state["running"] is False
    assert state["thread_alive"] is False
    assert state["flag"] is True          # the discrepancy stays visible


def test_frontier_status_prefers_the_in_process_answer(monkeypatch):
    import eli.planning.proactive_daemon as pd

    class _Live:
        running = True

    class _Thread:
        @staticmethod
        def is_alive():
            return True

    monkeypatch.setattr(pd, "_daemon", _Live(), raising=False)
    monkeypatch.setattr(pd, "_daemon_thread", _Thread(), raising=False)

    from eli.runtime.frontier_status import build_frontier_status_report
    proactive = build_frontier_status_report("")["proactive"]
    assert proactive["running"] is True
    assert proactive["detected_via"] == "in_process"
    assert proactive["pid"] == 0, "in-process daemons have no pid, and that is fine"


# "Start proactive mode" started `python -m eli.proactive.proactive_daemon`, a module that does not exist,
# and kept the dead child's PID; "stop proactive mode" then signalled that PID, which on Windows ends
# whatever program has been given the number since.

class _Worker:
    """A stand-in daemon: its loop runs until it is stopped, and pauses as the real one does."""

    def __init__(self):
        import threading
        self.running, self.paused, self._end = False, False, threading.Event()

    def run(self):
        self.running = True
        self._end.wait(30)

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False


def _own_daemon(monkeypatch):
    import eli.planning.proactive_daemon as pd
    worker = _Worker()
    monkeypatch.setattr(pd, "_daemon", worker, raising=False)
    monkeypatch.setattr(pd, "_daemon_thread", None, raising=False)
    monkeypatch.setattr(pd, "_daemon_started", False, raising=False)
    return pd, worker


def _pid_record(pid: int):
    from eli.core.paths import proactive_dir
    record = proactive_dir() / "daemon.pid"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(str(pid), encoding="utf-8")
    return record


def _child(*argv: str):
    import subprocess
    import sys
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", *argv])


def test_start_and_stop_run_the_daemon_in_elis_own_process(monkeypatch):
    import subprocess
    from eli.execution.effectors import self_maintenance as sm
    pd, worker = _own_daemon(monkeypatch)
    started = []
    real_popen = subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: started.append(a) or real_popen(*a, **k))
    try:
        out = sm.proactive_start()
        assert started == [], f"a separate process was started: {started}"
        assert out["ok"] and out["running"] and pd.is_running()["running"]
        assert sm.proactive_status()["running"] is True
        stopped = sm.proactive_stop()
        assert stopped["ok"] and stopped["running"] is False and worker.paused
        assert "PAUSED" in sm.proactive_status()["content"]
        assert sm.proactive_start()["running"] is True and not worker.paused, "a stopped daemon did not start again"
    finally:
        worker._end.set()


def test_the_status_bar_says_what_the_daemon_is_doing(monkeypatch):
    """The window's label said "active" whenever a daemon had been started, a stopped one too."""
    import pytest
    pytest.importorskip("PySide6")
    from eli.gui.main_window._mixins.features import FeaturesMixin
    from eli.execution.effectors import self_maintenance as sm
    pd, worker = _own_daemon(monkeypatch)

    class _Label:
        text = ""

        def setText(self, text):
            self.text = text

        def setToolTip(self, _tip):
            pass

    window = type("W", (), {"_proactive_status_label": _Label(), "_proactive_daemon": worker,
                            "_proactive_event_count": 0})()
    try:
        sm.proactive_start()
        FeaturesMixin._update_proactive_status_label(window)
        assert "active" in window._proactive_status_label.text
        sm.proactive_stop()
        FeaturesMixin._update_proactive_status_label(window)
        assert "paused" in window._proactive_status_label.text
    finally:
        worker._end.set()


def test_a_daemon_whose_thread_ended_is_started_again(monkeypatch):
    """start_daemon ran once per process: the window's restart after a crash returned the dead daemon."""
    pd, worker = _own_daemon(monkeypatch)
    pd.start_daemon()
    worker._end.set()
    pd._daemon_thread.join(5)
    assert not pd.is_running()["running"]
    worker._end.clear()
    try:
        pd.start_daemon()
        assert pd.is_running()["running"] and pd._daemon_thread.is_alive()
    finally:
        worker._end.set()


def test_stop_never_ends_a_program_that_is_not_elis_daemon(monkeypatch):
    from eli.execution.effectors import self_maintenance as sm
    _own_daemon(monkeypatch)
    other = _child()
    record = _pid_record(other.pid)
    try:
        assert sm.proactive_status()["running"] is False, "another program's PID read as the daemon"
        sm.proactive_stop()
        assert other.poll() is None, "stop proactive mode ended another program"
        assert not record.exists()
    finally:
        other.kill()
        other.wait(5)
        record.unlink(missing_ok=True)


def test_stop_ends_a_recorded_process_that_is_still_elis_daemon(monkeypatch):
    from eli.execution.effectors import self_maintenance as sm
    _own_daemon(monkeypatch)
    daemon = _child("eli.planning.proactive_daemon")
    record = _pid_record(daemon.pid)
    try:
        assert sm.proactive_status()["running"] is True
        sm.proactive_stop()
        assert daemon.wait(10) is not None and not record.exists()
    finally:
        if daemon.poll() is None:
            daemon.kill()
        record.unlink(missing_ok=True)


# ── the probe budget ──────────────────────────────────────────────────────────

