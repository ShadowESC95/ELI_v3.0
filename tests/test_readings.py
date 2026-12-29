"""What this user's requests turned out to mean, and what that says of the next one (eli/runtime/readings.py)."""
from __future__ import annotations

import sqlite3
import time

import pytest

from eli.cognition import inference_broker
from eli.memory.memory import Memory
from eli.runtime import readings
from tests._state_env import state_env

MODEL = "llm_intent.resolver"


@pytest.fixture
def mem(tmp_path, monkeypatch):
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(readings, "_state", {})
    monkeypatch.setattr(readings, "_embedder", lambda: "")   # by the words they share: no embedding model is needed
    monkeypatch.setattr(inference_broker, "when_idle", lambda _review: None)   # each test reviews when it is ready to
    return Memory(db_path=tmp_path / "db" / "user.sqlite3")


def _asked(mem, said, action, outcome="ok", args=None, via=MODEL, right=None, way=None, session="s", model="m"):
    """A request as its turn leaves it, and what the user then made of it."""
    rid = f"req-{time.monotonic_ns()}"
    readings.keep({"user_input": said, "request_id": rid, "conversation": session,
                   "reading": {"action": action, "args": args or {}, "via": via, "model": model, "way": way},
                   "action_results": [{"action": action, "outcome": outcome}] if outcome else []}, mem)
    if right is not None:
        readings.reacted(rid, right, mem)
    held, state = readings.past(mem), readings._of(mem)[2]
    state.pop("rows")
    assert [dict(r, at=0) for r in readings.past(mem)[-1:]] == [dict(r, at=0) for r in held[-1:]], "held as it is read back"


def test_a_request_leaves_one_row_with_what_became_of_it(tmp_path, monkeypatch, mem):
    from eli.kernel.engine import CognitiveEngine
    eng = CognitiveEngine()
    eng.memory = mem
    eng.process("what time is it?", source="user", user_id="", session_id="one")
    eng.process("what time is it?", source="habit", user_id="", session_id="one")
    with sqlite3.connect(mem.db_path) as con:
        rows = con.execute("SELECT event_type, input_text, action, outcome FROM learning_replay").fetchall()
    assert rows == [("request", "what time is it?", "TIME", "ok")], "ELI's own work is not the user's asking"
    eng.process("no, that's wrong", source="user", user_id="", session_id="one")
    readings._state.clear()
    assert readings.past(mem)[0]["reward"] == -1.0


def test_a_request_kept_while_a_review_reads_the_others_is_held_with_them(mem):
    """The review held the rows it had read before the turn ended, so that request was missing until ELI was started again."""
    import threading
    _asked(mem, "what time is it?", "TIME")
    readings._state.clear()
    begun, turn_over, read = threading.Event(), threading.Event(), mem.learning_events

    def slowly(*a, **k):
        rows = read(*a, **k)
        begun.set()
        turn_over.wait(0.5)
        return rows
    mem.learning_events = slowly
    review = threading.Thread(target=readings.past, args=(mem,))
    review.start()
    assert begun.wait(20)
    readings.keep({"user_input": "play the harbour song", "request_id": "r2", "conversation": "s",
                   "reading": {"action": "PLAY_MEDIA", "args": {}, "via": MODEL}}, mem)
    turn_over.set()
    review.join()
    assert [r["said"] for r in readings.past(mem)] == ["what time is it?", "play the harbour song"]


def test_a_request_put_right_teaches_its_wording(mem):
    """The song is asked for in words no rule knows and taken for talk; the user asks again in words ELI reads."""
    from eli.kernel.engine import CognitiveEngine
    _asked(mem, "stick the harbour song on", "CHAT", outcome="", via="fallback.chat")
    assert readings.read("stick the river song on", memory=mem) is None
    _asked(mem, "play the harbour song", "PLAY_MEDIA", args={"query": "the harbour song"}, via="media.play")
    assert readings.past(mem)[0]["meant"] == ("PLAY_MEDIA", {"query": "the harbour song"})
    assert readings.review(mem) == 1
    found = readings.read("stick the river song on", memory=mem)
    assert (found["action"], found["args"]) == ("PLAY_MEDIA", {"query": "the river song"})
    assert found["meta"]["matched_by"] == readings.BY_WAY
    eng = CognitiveEngine()
    eng.memory = mem
    assert eng._parse_intent("stick the river song on", [])["args"] == {"query": "the river song"}
    misread = {"action": "OPEN_APP", "args": {"name": "the river song on"}}
    assert readings.read("stick the river song on", misread, memory=mem)["action"] == "PLAY_MEDIA", "a rule that reads it otherwise"
    assert readings.read("stick the river song on", dict(found), memory=mem) is None, "the rule reads it so already"


def test_a_wording_the_user_objects_to_is_dropped_for_good(mem):
    _asked(mem, "stick the harbour song on", "CHAT", outcome="", via="fallback.chat")
    _asked(mem, "play the harbour song", "PLAY_MEDIA", args={"query": "the harbour song"}, via="media.play")
    readings.review(mem)
    found = readings.read("stick the kettle on", memory=mem)
    _asked(mem, "stick the kettle on", found["action"], args=found["args"], via=readings.BY_WAY, way=found["meta"]["way"], right=False)
    assert readings.review(mem) == 0
    assert readings.by_wording("stick the river song on", mem) == {}


def test_a_wording_that_would_misread_another_request_is_not_kept(mem):
    _asked(mem, "stick a note on the harbour", "CREATE_NOTE", args={"text": "a note on the harbour"})
    _asked(mem, "stick the harbour song", "CHAT", outcome="", via="fallback.chat")
    _asked(mem, "play the harbour song", "PLAY_MEDIA", args={"query": "the harbour song"}, via="media.play")
    readings.review(mem)
    found = readings.by_wording("stick a note on the tide", mem)
    assert found.get("action") != "PLAY_MEDIA"


def test_the_same_words_are_read_by_what_came_just_before_in_the_same_conversation(mem):
    from eli.kernel import request_context
    for before, args, meant in (("play the harbour song", {"query": "the harbour song"}, "NEXT_TRACK"),
                                ("show me the news", {}, "NEWS_FETCH")):
        _asked(mem, before, "PLAY_MEDIA" if args else "NEWS_FETCH", args=args, via="media.play")
        _asked(mem, "next one", meant)
        readings.review(mem)
    _asked(mem, "play the river song", "PLAY_MEDIA", args={"query": "the river song"}, via="media.play")
    for conversation, meant in (("s", "NEXT_TRACK"), ("another", None)):
        token = request_context.turn_facts_var.set({"conversation": conversation})
        try:
            assert (readings.read("next one", memory=mem) or {}).get("action") == meant, conversation
            assert ("just before this" in readings.alike("next one", mem)) is (conversation == "s")
        finally:
            request_context.turn_facts_var.reset(token)


def test_experience_speaks_for_a_model_that_reads_worse_and_not_for_a_good_one(mem):
    def past(model, right):
        for n in range(24):
            good = n % 4 != 0 or right
            _asked(mem, f"list the programs on machine {n}", "LIST_APPS", via="app.list", model="other")
            _asked(mem, f"tell me about the tide at pier {n}", "CHAT", outcome="", via="fallback.chat", model="other", right=True)
            _asked(mem, f"tell me about the boats at pier {n}", "CHAT" if good else "LIST_APPS", outcome="" if good else "failed",
                   via="fallback.chat" if good else MODEL, model=model, right=None if good else False)
        readings.review(mem)
    past("strong", True)
    assert readings.experience("tell me about the tide at the pier", mem)["action"] == "CHAT"
    assert readings.read("tell me about the tide at the pier", model="strong", memory=mem) is None
    past("poor", False)
    assert readings.read("tell me about the tide at the pier", model="poor", memory=mem)["action"] == "CHAT"
    assert readings.read("tell me about the tide at the pier", model="strong", memory=mem) is None


def test_each_users_requests_are_their_own(mem):
    from eli.kernel import request_context
    from eli.runtime import api_users
    assert api_users.add_user("member-7", role="member")["ok"]
    _asked(mem, "stick the harbour song on", "PLAY_MEDIA", args={"query": "the harbour song"})
    readings.review(mem)
    token = request_context.user_id_var.set("member-7")
    try:
        assert readings.past(mem) == [] and readings.read("stick the river song on", memory=mem) is None
    finally:
        request_context.user_id_var.reset(token)
    assert readings.read("stick the river song on", memory=mem)["action"] == "PLAY_MEDIA"


def test_the_model_is_shown_how_the_like_was_to_be_read(mem, monkeypatch):
    from eli.cognition import gguf_inference, llm_intent
    from eli.core.runtime_settings import update_settings
    from eli.kernel import request_context
    from tests._an_ollama import AnOllama, MODEL as NAME
    _asked(mem, "stick the harbour song on", "PLAY_MEDIA", args={"query": "the harbour song"})
    _asked(mem, "how are the boats", "CHAT", outcome="", via="fallback.chat")
    token = request_context.turn_facts_var.set({"conversation": "s"})
    like = readings.alike("stick the river song on", mem)
    request_context.turn_facts_var.reset(token)
    assert like.splitlines()[0] == '- "stick the harbour song on": PLAY_MEDIA'
    assert like.splitlines()[-1] == '- just before this, "how are the boats": CHAT'
    ollama = AnOllama()
    try:
        ollama.says = ['{"action": "PLAY_MEDIA", "args": {"query": "the river song"}, "confidence": 0.9}']
        update_settings(provider="ollama", ollama_host=ollama.host, ollama_model=NAME)
        gguf_inference.load_model(force_reload=True)
        assert llm_intent.parse_with_llm("stick the river song on", "", like)["action"] == "PLAY_MEDIA"
        assert like in ollama.asked[-1][1]["prompt"]
    finally:
        gguf_inference.unload_model()
        ollama.close()


def test_with_nothing_alike_the_usual_is_all_there_is():
    """A request like none before it, read by a narrow likeness, was given no chance at all: nought over nought."""
    import numpy as np
    from eli.runtime.readings import _chances
    names, chances = _chances(np.zeros((1, 1), dtype="float32"), ["PLAY_MEDIA"], 0.0005, {"PLAY_MEDIA": 0.25, "SET_TIMER": 0.75})
    assert names == ["PLAY_MEDIA", "SET_TIMER"] and chances[0].tolist() == [0.25, 0.75]
