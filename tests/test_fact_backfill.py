"""Conversations whose turns were never read for facts (from before the note had a USER FACTS section, or whose
note never came) wait on the list of notes still to write, and are read once each, at the owner's pause, with the
model the owner loaded."""
from __future__ import annotations

import os
import sqlite3
import stat

import pytest

from eli.runtime import profile_extractor as PE

NOTE = ("SUMMARY: worked on the electrolyser.\nCURRENT WORK: stack assembly.\nUSER FACTS:\n"
        "- User is building a solar-to-hydrogen electrolyser\n")


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """Four sessions: two never read (one with an older note that has no USER FACTS), one read, one running."""
    path = tmp_path / "user.sqlite3"
    PE.ensure_profile_tables(path)
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE IF NOT EXISTS conversation_turns (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "session_id TEXT, user_id TEXT, role TEXT, content TEXT, ts REAL, timestamp REAL)")
    for sid, start in (("old", 1000.0), ("older", 500.0), ("read", 2000.0), ("running", 3000.0)):
        for t in range(4):
            con.execute("INSERT INTO conversation_turns (session_id, user_id, role, content, ts, timestamp) "
                        "VALUES (?,?,?,?,?,?)", (sid, "u1", "user" if t % 2 == 0 else "assistant",
                                                 f"turn {t} of {sid}, about the electrolyser", start + t, start + t))
    for sid, content in (("read", NOTE), ("old", "SUMMARY: an older note, with no facts section")):
        con.execute("INSERT INTO session_summaries (session_id, user_id, summary, content, turns_count, started_at, "
                    "ended_at, source, timestamp, ts) VALUES (?, 'u1', 's', ?, 4, 0, 0, 'session_end', 0, 0)",
                    (sid, content))
    con.commit()
    con.close()
    monkeypatch.setattr(PE, "_user_db", lambda: path)
    monkeypatch.setattr(PE, "_pending_path", lambda: tmp_path / "pending.json")
    return path


def _patterns(path):
    con = sqlite3.connect(str(path))
    try:
        return con.execute("SELECT COUNT(*) FROM user_patterns").fetchone()[0]
    finally:
        con.close()


def test_sessions_never_read_wait_for_a_note_oldest_first(db):
    assert PE.queue_unread_sessions(running="running") == 2
    assert [(p["session_id"], p["user_id"]) for p in PE.pending_session_summaries()] == [("older", "u1"), ("old", "u1")]
    assert PE.queue_unread_sessions(running="running") == 0, "a session already waiting is not listed twice"


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes")
def test_the_list_of_notes_to_write_is_the_owners_alone(db, tmp_path):
    """It names whose conversations wait to be read, and it was written readable by every account on the machine."""
    PE.queue_unread_sessions(running="running")
    listed = tmp_path / "pending.json"
    assert listed.is_file() and stat.S_IMODE(listed.stat().st_mode) & 0o077 == 0


def test_with_no_model_loaded_nothing_is_read_and_nothing_is_lost(db):
    PE.queue_unread_sessions(running="running")
    assert PE.write_pending_session_summaries() == {"written": 0, "left": 2, "why": "no model is loaded"}
    assert len(PE.pending_session_summaries()) == 2


def test_each_session_is_read_once_and_its_facts_kept(db, monkeypatch):
    from tests._standin_model import SlowModel, install
    from eli.cognition import inference_broker as ib
    model = install(monkeypatch, SlowModel(reply=NOTE, reply_tokens=10))
    monkeypatch.setattr(PE, "_loaded_model_key", lambda: "standin.gguf|1")
    monkeypatch.setattr(ib, "background_turn", lambda window=None: "")
    before = _patterns(db)
    PE.queue_unread_sessions(running="running")
    assert PE.write_pending_session_summaries()["written"] == 2
    assert model.calls and all(c["bg"] for c in model.calls), "read as ELI's own work"
    assert _patterns(db) > before and PE.pending_session_summaries() == []
    assert PE.queue_unread_sessions(running="running") == 0, "read once"
    assert PE.queue_unread_sessions(running="") == 1, "the running session waits for its own close, then for this"


def test_a_store_with_no_conversations_lists_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(PE, "_pending_path", lambda: tmp_path / "pending.json")
    assert PE.queue_unread_sessions(db_path=tmp_path / "user.sqlite3") == 0
    assert PE.pending_session_summaries() == []
