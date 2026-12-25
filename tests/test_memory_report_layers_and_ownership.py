"""The memory report says what memory is: two layers, with self-improvement records owned by the agent database."""
import sqlite3
import time

from eli.memory.memory import AGENT_OWNED_TABLES, Memory


def test_report_names_both_layers_and_the_owner_of_self_improvement(tmp_path, monkeypatch):
    from eli.execution import executor_enhanced as ex
    from eli.memory.memory import get_agent_memory, get_memory
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    mem = get_memory()
    mem.add_conversation_turn("user", "the shed roof leaks", session_id="s")
    mem.store_memory("the shed roof leaks")
    get_agent_memory()
    text = ex._format_memory_runtime(ex._explain_memory_runtime_report())
    layers = text[text.index("Two memory layers (live):"):]
    assert "1. Conversation history: 1 turns" in layers and "2. Distilled memory: 1 memories" in layers
    assert "user_said" in layers and "memories_archive" in layers
    owned = next(line for line in layers.splitlines() if line.startswith("- Self-improvement records"))
    assert all(f"{t} 0" in owned for t in AGENT_OWNED_TABLES)


def test_a_learning_event_is_stored_once(tmp_path):
    mem = Memory(db_path=tmp_path / "user.sqlite3")
    mem.log_learning_event("conversation_turn", input_text="hello", output_text="hi", action="CHAT")
    con = sqlite3.connect(mem.db_path)
    assert con.execute("select count(*) from learning_replay").fetchone()[0] == 1
    tables = {r[0] for r in con.execute("select name from sqlite_master")}
    assert "runtime_events" not in tables or not con.execute(
        "select count(*) from runtime_events where source='memory.log_learning_event'").fetchone()[0]


def test_upkeep_never_deletes_from_the_chained_evidence_ledger(tmp_path, monkeypatch):
    """The daily upkeep deleted the ledger copies of replay rows an older version wrote, between chained
    rows: the chain was broken for good and its check reported a deleted row."""
    from eli.runtime import evidence_ledger as led
    db = tmp_path / "user.sqlite3"
    mem = Memory(db_path=db)
    for i, source in enumerate(("executor", "memory.log_learning_event", "executor")):
        led.record_event("learning_replay" if i == 1 else "tool_execution", source=source, content=f"row {i}",
                         db_path=db, timestamp=time.time() - 100 + i * 20)
    assert led.verify_chain(db).get("ok") is True
    out = mem.tidy_learning_tables()
    assert "error" not in out and "replay_mirrors_removed" not in out
    assert led.verify_chain(db).get("ok") is True, "the chain stands after the upkeep"
    con = sqlite3.connect(db)
    assert con.execute("select count(*) from runtime_events").fetchone()[0] == 3
