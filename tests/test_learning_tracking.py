import sqlite3

from eli.memory.memory import Memory
from eli.runtime.evidence_ledger import recent_events, record_event, repeated_event_signals


def _count(db, table):
    with sqlite3.connect(str(db)) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_user_turn_updates_profile_patterns_and_replay_buffer(tmp_path):
    db = tmp_path / "user.sqlite3"
    mem = Memory(db_path=db)

    mem.add_conversation_turn(
        "user",
        "I prefer in depth diagnostics and no bullshit when debugging ELI memory.",
        session_id="test-session",
        user_id="local-user",
    )

    assert _count(db, "conversation_turns") == 1
    assert _count(db, "learning_replay") == 1
    assert _count(db, "user_patterns") >= 1
    assert _count(db, "runtime_events") == 1, "the turn is in the ledger once; the replay row is not mirrored"


def test_an_app_launch_is_counted_once(tmp_path, monkeypatch):
    """Each launch was filed twice (an app command beside its launch event): the tally said six for three launches,
    and habit detection found a habit after two."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.kernel.engine import CognitiveEngine
    eng = CognitiveEngine()
    eng.memory = Memory(db_path=tmp_path / "user.sqlite3")
    launch = {"action": "OPEN_APP", "args": {"name": "steam"}, "confidence": 0.9, "meta": {}}
    eng._learn_from_result(dict(launch), {"ok": True, "cmd": "steam"})
    eng._learn_from_result(dict(launch), {"ok": True, "cmd": "steam"})
    assert [h["name"] for h in eng.memory.get_detected_habits(min_count=3)] == []
    eng._learn_from_result(dict(launch), {"ok": True, "cmd": "steam"})
    assert {h["name"]: h["count"] for h in eng.memory.get_detected_habits(min_count=3)}.get("steam") == 3
    assert {r["action"]: r["count"] for r in eng.memory.get_requested_action_log()}["steam"] == 3
    assert _count(eng.memory.db_path, "habit_rules") == 0, "opening an app makes no scheduled rule (it ran at midnight)"
    assert _count(eng.memory.db_path, "learning_replay") == 3


def test_launches_filed_twice_before_are_folded_back_once(tmp_path):
    db = tmp_path / "old.sqlite3"
    Memory(db_path=db)._get_connection().close()
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO habits (name, count, user_id) VALUES ('steam', 4, '')")
        for _ in range(2):
            conn.execute("INSERT INTO habit_events (event_type, name, details) VALUES ('app_cmd', 'steam', '{}')")
            conn.execute("INSERT INTO habit_events (event_type, name, details) "
                         "VALUES ('app_launch', 'app_launch', '{\"app\": \"steam\"}')")
            conn.execute("INSERT INTO user_patterns (pattern_type, pattern_data) VALUES ('app_cmd', '{}')")

    def opened_again(name):
        copy = tmp_path / name
        with sqlite3.connect(db) as src, sqlite3.connect(copy) as dst:
            src.backup(dst)
        Memory(db_path=copy)._get_connection().close()
        return copy

    once = opened_again("once.sqlite3")
    with sqlite3.connect(once) as conn:
        assert conn.execute("SELECT count FROM habits WHERE name = 'steam'").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM habit_events WHERE event_type = 'app_cmd'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM habit_events WHERE event_type = 'app_launch'").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM user_patterns WHERE pattern_type = 'app_cmd'").fetchone()[0] == 0
    db = once
    with sqlite3.connect(opened_again("twice.sqlite3")) as conn:
        assert conn.execute("SELECT count FROM habits WHERE name = 'steam'").fetchone()[0] == 2


def test_a_rule_without_a_time_is_never_read_as_midnight(tmp_path):
    import sqlite3
    db = tmp_path / "user.sqlite3"
    mem = Memory(db_path=db)
    mem._get_connection().close()
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO habit_rules (name, command, enabled) VALUES ('notes', 'notes', 1)")
    conn.commit()
    conn.close()
    assert mem.get_habit_rules() == []
    assert mem.add_habit_rule("tea", "open tea timer", 7, 30)
    assert [(r["name"], r["hour"], r["minute"]) for r in mem.get_habit_rules()] == [("tea", 7, 30)]


def test_runtime_evidence_ledger_tracks_repeated_events(tmp_path):
    db = tmp_path / "user.sqlite3"

    import time as _time
    t0 = _time.time() - 30
    t1 = _time.time() - 5

    record_event(
        "executor_action",
        source="test",
        action="LIST_DIR",
        subject="/missing",
        content="Path not found",
        payload={"error": "Path not found"},
        outcome="failed",
        db_path=db,
        timestamp=t0,
    )
    record_event(
        "executor_action",
        source="test",
        action="LIST_DIR",
        subject="/missing",
        content="Path not found",
        payload={"error": "Path not found"},
        outcome="failed",
        db_path=db,
        timestamp=t1,
    )

    rows = recent_events(limit=5, db_path=db)
    repeats = repeated_event_signals(limit=5, db_path=db)

    assert len(rows) == 2
    assert repeats
    assert repeats[0]["count"] == 2
