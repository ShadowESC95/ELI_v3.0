"""What ELI tells a person of themselves is theirs: the owner's facts, name and id never reach anyone else."""
from __future__ import annotations

import sqlite3

import pytest


@pytest.fixture()
def two_users(tmp_path, monkeypatch):
    """One user.sqlite3 holding the owner's facts and messages and another API user's message."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.kernel import request_context as rc, state
    owner = state.get_active_user_id()
    db = tmp_path / "db" / "user.sqlite3"
    db.parent.mkdir()
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE memories (id INTEGER PRIMARY KEY, text TEXT, value TEXT, content TEXT, tags TEXT, kind TEXT,
                               source TEXT, ts REAL, timestamp REAL);
        CREATE TABLE user_patterns (id INTEGER PRIMARY KEY, pattern_type TEXT, pattern_data TEXT, ts REAL,
                                    timestamp REAL);
        CREATE TABLE conversation_turns (id INTEGER PRIMARY KEY, role TEXT, content TEXT, ts REAL, timestamp REAL,
                                         user_id TEXT);
    """)
    con.execute("INSERT INTO memories(text, kind, source, ts) VALUES ('My favourite colour is green.', 'fact', 'user', 1)")
    con.execute("INSERT INTO user_patterns(pattern_type, pattern_data, ts) VALUES ('preference.drink', 'User prefers oolong tea', 1)")
    con.execute("INSERT INTO conversation_turns(role, content, ts, user_id) VALUES ('user', 'my name is Rowan', 1, ?)", (owner,))
    con.execute("INSERT INTO conversation_turns(role, content, ts, user_id) VALUES ('user', 'my name is Tamsin', 2, 'api-user-b')")
    con.commit()
    con.close()
    monkeypatch.setattr(state, "load_user_profile",
                        lambda user_id=None: {"name": "Rowan"} if user_id in (None, owner) else {})

    def asked_by(uid):
        return rc.user_id_var.set(uid)
    return asked_by, rc.user_id_var


def test_another_user_is_not_shown_the_owners_facts_or_messages(two_users):
    from eli.runtime.personal_memory_clean_response import build_clean_personal_memory_response
    asked_by, var = two_users
    token = asked_by("api-user-b")
    try:
        clean = build_clean_personal_memory_response("what do you know about me in depth")
    finally:
        var.reset(token)
    assert "green" not in clean and "oolong" not in clean and "Rowan" not in clean


def test_the_owner_still_sees_their_own(two_users):
    from eli.runtime.personal_memory_clean_response import build_clean_personal_memory_response
    clean = build_clean_personal_memory_response("what do you know about me")
    assert "green" in clean and "Rowan" in clean


def test_a_member_asking_who_they_are_is_told_of_themselves(tmp_path, monkeypatch):
    """Who-am-I gave the install owner's user ID to whoever asked, and counted every user's memories as theirs."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    from eli.execution.executor_enhanced import execute
    from eli.kernel import request_context as rc, state
    from eli.memory.memory import get_memory
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    owner = state.get_active_user_id()
    get_memory().store_memory("my bike is red")
    ask = {"identity_scope": "memory_presence_only"}
    token = rc.user_id_var.set("member-7")
    try:
        said = execute("USER_IDENTITY_SUMMARY", ask)["content"]
    finally:
        rc.user_id_var.reset(token)
    assert "No: I hold nothing of yours yet." in said and "Active user ID: member-7" in said, said
    assert owner not in said
    said = execute("USER_IDENTITY_SUMMARY", ask)["content"]
    assert "I hold 1 memory" in said and f"Active user ID: {owner}" in said, said


def test_the_name_is_shown_as_it_is_kept(monkeypatch):
    """str.title() turned "McKenna van der Berg" into "Mckenna Van Der Berg"."""
    from eli.runtime import personal_memory_clean_response as clean
    monkeypatch.setattr(clean, "_collect_facts", lambda *a, **k: (["Drinks oolong tea"], {}))
    monkeypatch.setattr("eli.kernel.state.get_user_name", lambda user_id=None: "McKenna van der Berg")
    assert "name is McKenna van der Berg " in clean.build_clean_personal_memory_response("what do you know about me")
