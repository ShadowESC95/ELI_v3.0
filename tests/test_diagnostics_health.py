"""Audit now catches LIVE issues (subsystem health + data integrity + logged
failures), and the habit scheduler actually runs active app-launch habits while
still blocking bare ACTION tokens."""
from __future__ import annotations
import sqlite3
import pytest


def test_runtime_audit_includes_health_probes():
    from eli.execution.executor_enhanced import _runtime_health_probes, _runtime_audit_report
    probes = _runtime_health_probes()
    names = {p["name"] for p in probes}
    assert {"plugin_manager", "memory", "agent_bus", "habit_integrity",
            "recent_failures"} <= names
    for p in probes:
        assert "ok" in p and "detail" in p and p["detail"]
    rep = _runtime_audit_report()
    assert "health_probes" in rep and rep["health_probes"]


def test_health_probe_flags_malformed_habits(tmp_path, monkeypatch):
    from eli.memory.memory import Memory
    mem = Memory(db_path=str(tmp_path / "user.sqlite3"))
    mem.add_habit_rule("spotify", "spotify", 9, 0)
    mem.add_habit_rule("Open firefox at 09:30", "open firefox", 9, 30)
    mem.add_habit_rule("Play the news when ELI starts", "play the news", trigger="start")
    monkeypatch.setattr("eli.memory.get_memory", lambda: mem)
    from eli.execution.executor_enhanced import _runtime_health_probes
    hp = {p["name"]: p for p in _runtime_health_probes()}
    assert hp["habit_integrity"]["ok"] is False
    assert "un-schedulable" in hp["habit_integrity"]["detail"] and "1 " in hp["habit_integrity"]["detail"]


def test_scheduler_runs_app_habit_but_skips_action_token(monkeypatch):
    from eli.planning import habits_scheduler as HS
    calls = []

    class FakeEngine:
        def process(self, cmd, source=None):
            calls.append(cmd)
            return {"ok": True, "content": "done"}

    monkeypatch.setattr("eli.kernel.engine.get_engine", lambda: FakeEngine())
    sched = HS.HabitScheduler.__new__(HS.HabitScheduler)

    class FakeMem:
        def record_habit_run(self, rid): pass
    sched.memory = FakeMem()

    sched._execute_rule({"id": 1, "name": "firefox", "command": "firefox"})
    assert calls == ["firefox"], "active app-launch habit must run"
    calls.clear()
    sched._execute_rule({"id": 2, "name": "GET_WEATHER", "command": "GET_WEATHER"})
    assert calls == [], "bare ACTION token must be skipped"
