"""Behaviour lock: "give me the raw metrics / agent logs for that cycle" is
answered from REAL logged telemetry, never a confabulated "I have no logs".

A real session: the user asked for raw metric breakdowns and agent logs; the
request routed to SELF_REPORT (a settings snapshot with no event rows), so ELI
concluded it had "no logs" — while agent_dispatches (per-agent timings) and
runtime_events held the exact data. Two things are locked:

  * routing  — such a request reaches EXPLAIN_LAST_RESPONSE, not SELF_REPORT
  * evidence — EXPLAIN_LAST_RESPONSE carries the real agent_dispatches +
    runtime_events telemetry
"""

import sqlite3

import pytest

from eli.execution.router_enhanced import route
from tests._state_env import state_env


@pytest.mark.parametrize("text", [
    "I want raw metric breakdowns and agent logs for that cycle",
    "show me the agent logs for the last response",
    "give me the metrics for that request",
    "what's the trace for the previous turn",
    "raw logs for that run please",
])
def test_metrics_request_routes_to_grounded_last_response(text):
    assert str(route(text).get("action")) == "EXPLAIN_LAST_RESPONSE"


@pytest.mark.parametrize("text", ["delete the logs", "play music", "clear that trace"])
def test_unrelated_requests_do_not_hijack_the_metrics_route(text):
    assert str(route(text).get("action")) != "EXPLAIN_LAST_RESPONSE"


@pytest.mark.parametrize("text", [
    "your logs are still saying that you are speaking the reply, but i am not hearing anything. "
    "you randomly respond by voice once every 10 turns/requests/chat",
    "the logs keep showing the reply was sent, and nothing arrived",
])
def test_a_complaint_that_mentions_the_logs_is_not_a_request_for_them(text):
    """Live: a complaint that the voice stays silent while the logs say it speaks got "My last
    response: text: … agents that contributed: none recorded …". It asks for no record."""
    assert str(route(text).get("action")) != "EXPLAIN_LAST_RESPONSE"


def _dispatched(tmp_path, monkeypatch, *rows):
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.core.paths import agent_db_path
    db = agent_db_path()
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE IF NOT EXISTS agent_dispatches (id INTEGER PRIMARY KEY, ts REAL, action TEXT,
                   agents_used TEXT, confidence REAL, elapsed_ms REAL, ok INTEGER, summary TEXT)""")
    con.executemany("INSERT INTO agent_dispatches (ts, action, agents_used, confidence, elapsed_ms, ok, summary) "
                    "VALUES (?,?,?,?,?,?,?)", rows)
    con.commit()
    con.close()


def test_last_response_evidence_includes_real_dispatch_telemetry(tmp_path, monkeypatch):
    _dispatched(tmp_path, monkeypatch, (1.0, "CHAT", "memory,orchestrator", 0.62, 809.0, 1, "x"))
    from eli.execution.executor_enhanced import execute
    from eli.runtime.last_trace import save_last_trace
    save_last_trace({"request_id": "req-1", "action": "CHAT"})
    ev = execute("EXPLAIN_LAST_RESPONSE", {})
    text = ev["content"]
    assert "Recent agent-dispatch telemetry" in text
    assert "elapsed=809ms" in text and "memory, orchestrator" in text
    assert ev["evidence_source"] == "last_trace+telemetry"


def test_evidence_ok_even_when_no_trace_but_telemetry_exists(tmp_path, monkeypatch):
    """It said it had no logs: the telemetry alone is something to answer from."""
    _dispatched(tmp_path, monkeypatch, (1.0, "CHAT", "memory", 0.9, 100.0, 1, "x"))
    from eli.execution.executor_enhanced import execute
    ev = execute("EXPLAIN_LAST_RESPONSE", {})
    assert ev["ok"] is True
    assert "Recent agent-dispatch telemetry" in ev["content"]


def test_recent_dispatches_reads_real_rows(tmp_path, monkeypatch):
    db = tmp_path / "agent.sqlite3"
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE agent_dispatches (id INTEGER PRIMARY KEY, ts REAL, action TEXT,
                   agents_used TEXT, confidence REAL, elapsed_ms REAL, ok INTEGER, summary TEXT)""")
    con.execute("INSERT INTO agent_dispatches (ts, action, agents_used, confidence, elapsed_ms, ok, summary) "
                "VALUES (2.0,'CHAT','memory,system',0.8,150.0,1,'ok')")
    con.commit(); con.close()
    import eli.cognition.agent_bus as ab
    monkeypatch.setattr("eli.core.paths.agent_db_path", lambda: db)
    rows = ab.recent_dispatches(5)
    assert rows and rows[0]["action"] == "CHAT"
    assert rows[0]["agents_used"] == ["memory", "system"]
