"""MEMORY_RECALL must never dispatch with an empty query."""
from __future__ import annotations

import pytest

from eli.cognition import llm_intent
from eli.execution.router_enhanced import route_intent


def test_llm_intent_memory_recall_fills_empty_query(monkeypatch):
    raw = {
        "action": "MEMORY_RECALL",
        "args": {},
        "confidence": 0.85,
    }
    import json

    class _FakeGGUF:
        @staticmethod
        def chat_completion(*_a, **_k):
            return json.dumps(raw)

    monkeypatch.setattr(llm_intent, "gguf_inference", _FakeGGUF)
    monkeypatch.setattr(llm_intent, "_GRAMMAR_CACHE", {})
    monkeypatch.setattr(llm_intent, "_cache", {})
    out = llm_intent.parse_with_llm("Do you remember what we were talking about with the boiler?")
    assert out["action"] == "MEMORY_RECALL"
    assert str(out["args"].get("query") or "").strip()


def test_a_period_question_goes_to_chat_which_reads_that_period(monkeypatch):
    """Live 2026-10-03: "Give me your exact memory and timestamps over the past 3 days" was
    guessed as MEMORY_RECALL, a topic search with no dates, and answered from 25 September."""
    import json

    class _FakeGGUF:
        @staticmethod
        def chat_completion(*_a, **_k):
            return json.dumps({"action": "MEMORY_RECALL", "args": {"query": "past 3 days"}, "confidence": 0.9})

    monkeypatch.setattr(llm_intent, "gguf_inference", _FakeGGUF)
    monkeypatch.setattr(llm_intent, "_GRAMMAR_CACHE", {})
    monkeypatch.setattr(llm_intent, "_cache", {})
    out = llm_intent.parse_with_llm("Give me your exact memory and timestamps over the past 3 days")
    assert out["action"] == "CHAT"
    assert route_intent("Do you remember what we were talking about last week?")["action"] == "CHAT"


def test_router_recalls_conversation_by_phrase():
    text = "Do you remember what we were talking about?"
    out = route_intent(text)
    assert out["action"] == "MEMORY_RECALL"
    assert str(out["args"].get("query") or "").strip() == text


def test_how_the_memory_is_doing_gets_the_health_report_not_a_recall():
    """Live 2026-10-09: "and the memory- how is that doing?" fell to the model's intent guess,
    which recalled "memory status" and dumped eighteen stored messages, private ones included."""
    from eli.execution.router_enhanced import route
    for text in ("All good my end, and the memory- how is that doing?", "how is your memory doing?",
                 "how's the memory holding up", "is your memory working now?"):
        out = route(text)
        assert out["action"] == "MEMORY_STATUS" and out["args"]["memory_scope"] == "health", text
    assert route("what do you remember about lisbon?")["action"] == "MEMORY_RECALL"
    assert route("how is your memory of the trip to lisbon?")["action"] != "MEMORY_STATUS"


def test_the_health_report_is_the_short_one(monkeypatch):
    from eli.execution.executor_enhanced import execute
    from eli.memory import memory_truth
    monkeypatch.setattr(memory_truth, "memory_truth_report", lambda: {
        "summary": {"user_memories": 3, "user_memory_fts": 3, "user_conversation_turns": 9,
                    "user_conversations": 2}, "databases": {}, "vectors": {}})
    out = execute("MEMORY_STATUS", {"memory_scope": "health"})
    assert out["content"].startswith("Memory system") and "all stores reachable" in out["content"]
    assert "sqlite3" not in out["content"]


def test_every_recalled_memory_says_when_it_is_from(monkeypatch):
    """Asked "when was that?" after a recall, ELI made a time up: nothing it showed had a date."""
    import time as _time
    from eli.execution.executor_enhanced import execute
    from eli.memory import memory as memory_mod
    when = _time.mktime((2026, 9, 28, 21, 15, 0, 0, 0, -1))

    class _Mem:
        def search_memory(self, q, limit=20):
            return [{"id": 1, "ts": when, "text": "i am collecting a friend in lisbon"},
                    {"id": "kg:context", "ts": 0, "text": "[Lisbon] (place)"}]
    monkeypatch.setattr(memory_mod, "get_memory", lambda *a, **k: _Mem())
    out = execute("MEMORY_RECALL", {"query": "lisbon"})["content"]
    assert "Mon 28 Sep 21:15" in out and "you said “i am collecting a friend in lisbon”" in out
    assert "Lisbon (place)" in out and "you said “(place)”" not in out and "[] [Lisbon]" not in out


@pytest.mark.parametrize("text", [
    "give me a timestamp and summary of our conversations over the past 5 days",
    "check all the logs mentioned above please bud, judt double check- in fact, timestamp and summary of our "
    "conversations/sessions over the past 5 days please",
    "Eli, tell me what we have been discussing the past week please, with timestamps",
    "what have we discussed this week",
    "give me a summary of our chats over the past 3 days with timestamps",
])
def test_a_request_about_the_conversation_over_a_period_it_names_reads_that_period(text):
    """Live: the first of these had no rule, and the model's guess at an action was a status
    report ("I cannot provide a summary ... I am running Qwen3.6-35B ... 41 layers")."""
    got = route_intent(text)
    assert got["action"] == "CHAT" and got["meta"]["matched_by"] == "memory.temporal_recall_as_chat"


@pytest.mark.parametrize("text", ["can we talk about last week's match", "our session today was good",
                                  "let us discuss the plan for tomorrow"])
def test_talk_that_names_a_day_is_not_a_request_to_recall(text):
    assert route_intent(text)["meta"]["matched_by"] != "memory.temporal_recall_as_chat"


def test_the_memory_count_reads_the_stores_where_they_are_and_counts_conversations_by_session(tmp_path, monkeypatch):
    """The health report read <data>/db/user.sqlite3 whatever ELI_USER_DB said, counted the legacy
    `conversations` table nothing writes (always 0 conversations), and said 'all stores reachable'
    with a database missing."""
    from eli.memory import get_memory_status, memory_truth
    from eli.memory.memory import Memory
    user = tmp_path / "elsewhere" / "user.sqlite3"
    user.parent.mkdir()
    monkeypatch.setenv("ELI_USER_DB", str(user))
    monkeypatch.setenv("ELI_AGENT_DB", str(tmp_path / "agent.sqlite3"))
    monkeypatch.setattr("eli.memory.vector_store.get_vector_store", lambda: None)
    mem = Memory(db_path=user)
    for session in ("morning", "evening"):
        mem.add_conversation_turn("user", f"hello from the {session} chat", session_id=session)
    report = memory_truth.memory_truth_report()
    assert report["databases"]["user"]["path"] == str(user)
    assert report["summary"]["user_conversation_turns"] == 2 and report["summary"]["user_conversations"] == 2
    assert any("missing" in e for e in report["databases"]["agent"]["errors"]), "the agent database is not there"
    words = memory_truth.format_memory_truth(report)
    assert "across 2 conversations" in words and "all stores reachable" not in words
    status = get_memory_status(user)
    assert status["ok"] and status["conversation_turns"] == 2 and status["distinct_sessions"] == 2
    gone = get_memory_status(tmp_path / "nothing.sqlite3")
    assert gone["ok"] is False and "database_not_found" in gone["error"]


def test_every_memory_count_answer_reads_the_one_counter(tmp_path, monkeypatch):
    """The engine's two count answers, the memory-runtime report and MEMORY_STATS each counted the
    stores their own way: one counted a table nothing writes for conversations, one looked for the
    failures in the user's store, one read the vector index from a fixed folder."""
    from eli.execution import executor_enhanced as ex
    from eli.execution.effectors import status_reports
    from eli.memory import memory_truth
    from eli.memory.memory import Memory
    user, agent = tmp_path / "user.sqlite3", tmp_path / "agent.sqlite3"
    monkeypatch.setenv("ELI_USER_DB", str(user))
    monkeypatch.setenv("ELI_MEMORY_DB", str(user))
    monkeypatch.setenv("ELI_AGENT_DB", str(agent))
    monkeypatch.setattr("eli.memory.vector_store.get_vector_store", lambda: None)
    mem = Memory(db_path=user)
    for session in ("morning", "evening"):
        mem.add_conversation_turn("user", f"hello from the {session} chat", session_id=session)
    mem.store_memory("The blue kettle lives on the kitchen windowsill now.", source="user")
    Memory(db_path=str(agent), db_type="agent").log_failure("OPEN_APP (name)", error="KeyError: 'name'")
    monkeypatch.setattr("eli.memory.get_memory", lambda *a, **k: mem)
    truth = memory_truth.memory_truth_report()
    have = truth["databases"]["user"]["counts"]
    _path, counts = memory_truth.memory_counts()
    assert counts["long_term_memory_rows"] == have["memories"] and counts["conversation_turns"] == 2
    assert counts["conversation_records"] == 2, "conversations are the sessions the turns belong to"
    said = ex.execute("MEMORY_STATUS", {"memory_scope": "count_only"})["content"]
    assert f"long_term_memory_rows: {have['memories']}" in said and "conversation_turns: 2" in said
    stats = status_reports._h_memory_stats("MEMORY_STATS", {})["counts"]
    assert stats["conversations"] == 2 and stats["failures"] == truth["databases"]["agent"]["counts"]["failures"] == 1
    assert stats["memories"] == have["memories"]


def test_the_memory_status_lists_every_table_that_holds_rows(tmp_path, monkeypatch):
    """Its list of tables read both databases again through a LIKE filter whose wildcards also left out a table with
    "fts" one letter in."""
    import sqlite3
    from eli.execution.executor_enhanced import execute
    from eli.memory.memory import Memory
    user = tmp_path / "user.sqlite3"
    for name in ("ELI_USER_DB", "ELI_MEMORY_DB"):
        monkeypatch.setenv(name, str(user))
    monkeypatch.setenv("ELI_AGENT_DB", str(tmp_path / "agent.sqlite3"))
    Memory(db_path=user)
    with sqlite3.connect(user) as con:
        con.execute("CREATE TABLE shifts_log (day TEXT)")
        con.execute("INSERT INTO shifts_log VALUES ('monday')")
    listed = execute("MEMORY_STATUS", {})["content"].split("DATABASE SCHEMA", 1)[1]
    assert "shifts_log(1)" in listed and "_fts_" not in listed


def test_what_the_memories_hold_is_read_from_the_store_in_use(tmp_path, monkeypatch):
    """It read a database under the program's own folder, which an installed ELI does not have, so it
    found nothing; and a question put to ELI, or ELI saying how many memories it has, is no memory."""
    from eli.execution.executor_enhanced import execute
    from eli.memory.memory import Memory
    user = tmp_path / "user.sqlite3"
    monkeypatch.setenv("ELI_USER_DB", str(user))
    monkeypatch.setenv("ELI_MEMORY_DB", str(user))
    monkeypatch.setattr("eli.memory.vector_store.get_vector_store", lambda: None)
    mem = Memory(db_path=user)
    mem.store_memory("The blue kettle lives on the kitchen windowsill now.", source="user")
    mem.store_memory("what is on the windowsill?", source="user")
    mem.store_memory("I have 1,234 memories stored.", source="assistant")
    said = execute("MEMORY_STATUS", {"memory_scope": "contents", "question": "what do your memories contain"})["content"]
    assert "blue kettle lives on the kitchen windowsill" in said
    assert "what is on the windowsill" not in said and "1,234 memories" not in said
