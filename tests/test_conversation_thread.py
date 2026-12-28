from __future__ import annotations

import contextvars
import uuid
from unittest.mock import patch

import pytest

from eli.execution.router_enhanced import route
from eli.runtime.conversation_thread import (
    build_thread_aware_query,
    expand_web_query,
    extract_search_subject,
    extract_thread_topic,
    set_route_context,
    web_query_has_substance,
)


def test_extract_thread_topic_dead_city():
    turns = [
        {"role": "user", "content": "I'm watching Blue Harbor blue harbor"},
        {"role": "assistant", "content": "Nice spinoff."},
    ]
    assert "blue harbor" in extract_thread_topic(turns).lower()


def test_expand_season_reviews_with_topic():
    q = expand_web_query(
        "some reviews for season 3",
        "Blue Harbor Season Two",
    )
    assert "blue harbor" in q.lower()
    assert "season 3" in q.lower()


@pytest.fixture
def own_stores(tmp_path, monkeypatch):
    from tests._state_env import state_env
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)


def _searched(said, *turns):
    """What `said` has ELI search the web for after `turns`; "" when it is not a search."""
    from eli.kernel.request_context import turn_facts_var
    from eli.memory import get_memory

    def conversation():
        turn_facts_var.set({"session_id": f"thread-{uuid.uuid4().hex}"})
        for role, content in turns:
            get_memory().add_conversation_turn(role, content, session_id=turn_facts_var.get()["session_id"])
        set_route_context(thread_topic=extract_thread_topic([{"role": r, "content": c} for r, c in turns]))
        got = route(said)
        return got["args"]["query"] if got["action"] == "WEB_SEARCH" else ""
    return contextvars.copy_context().run(conversation)


KITES = (("user", "tell me about solar kites"), ("assistant", "They fly on the wind."))
SHOW = (("user", "we're watching Blue Harbor season 3"), ("assistant", "The keeper found the door."))


@patch("eli.core.config.network_allowed", lambda: True)
@pytest.mark.parametrize("said", ["do a web search", "dude do a web search", "search the web", "look it up", "google it", "that's wrong, search the web",
                                  "you're guessing, look it up", "if you are so curious search the web and come with some facts"])
def test_a_search_with_nothing_named_is_for_what_the_talk_is_about(own_stores, said):
    assert _searched(said, *KITES) == "solar kites"
    assert _searched(said, *SHOW) == "Blue Harbor season 3"


@patch("eli.core.config.network_allowed", lambda: True)
def test_a_search_for_part_of_it_names_the_whole(own_stores):
    assert _searched("wanna do a web search and get some reviews for season 3", *SHOW) == "Blue Harbor reviews for season 3"


@patch("eli.core.config.network_allowed", lambda: True)
@pytest.mark.parametrize("said", ["YOU DON'T HAVE TO SEARCH THE WEB FOR THAT", "I won't search the web again going forward.", "No web search for future questions.",
                                  "Tell me if that is wrong", "The web search was not needed.", "why did you search the web for that?", "that's wrong"])
def test_words_about_a_search_are_not_one(own_stores, said):
    """The engine searched for the last subject on any of these before the router read them."""
    assert _searched(said, *KITES) == ""


@patch("eli.core.config.network_allowed", lambda: True)
def test_router_web_query_uses_thread_context():
    set_route_context(thread_topic="Blue Harbor Season Two")
    try:
        r = route("wanna do a web search and get some reviews for season 3")
        assert r["action"] == "WEB_SEARCH"
        q = (r.get("args") or {}).get("query", "")
        assert "blue harbor" in q.lower()
        assert "season 3" in q.lower()
    finally:
        set_route_context(thread_topic="")


def test_extract_search_subject_mid_sentence():
    subj = extract_search_subject(
        "damn straight, wanna do a web search and get some reviews for season 3"
    )
    assert "season 3" in subj.lower()


def test_build_thread_aware_query():
    turns = [{"role": "user", "content": "Blue Harbor season 3"}]
    q = build_thread_aware_query("reviews for season 3", turns)
    assert "blue harbor" in q.lower()


def test_web_query_has_substance():
    assert web_query_has_substance("Blue Harbor season 3 reviews")
    assert not web_query_has_substance("do a web search")
    assert not web_query_has_substance("look it up")


def test_a_search_asked_for_with_no_subject_looks_up_what_the_talk_is_about():
    """"do a web search, you should be smart enough to do that" searched for that sentence,
    when the talk was about the newest film in a series ELI had just named as playing."""
    from eli.runtime.conversation_thread import build_thread_aware_query, extract_thread_topic
    turns = [
        {"role": "user", "content": "whats playing?"},
        {"role": "assistant", "content": "▶ Playing: Harbour Lights: Undertow — firefox.instance_1_7."},
        {"role": "user", "content": "thoughts on the new one?"},
        {"role": "assistant", "content": "If you're watching something else on that tab, tell me what it is."},
        {"role": "user", "content": "im talking about the newest film"},
        {"role": "assistant", "content": "I may be watching something else in my head; which one do you mean?"},
    ]
    assert extract_thread_topic(turns) == "Harbour Lights: Undertow", "what is playing, not a placeholder"
    query = build_thread_aware_query("dude do a web search, you should be smart enough to do that when you need to confirm!!", turns)
    low = query.lower()
    assert "harbour lights" in low and "newest" in low, query
    assert "smart enough" not in low, "a remark to ELI is not what to look up"


def test_a_placeholder_is_never_taken_for_a_title():
    from eli.runtime.conversation_thread import extract_thread_topic
    assert extract_thread_topic([{"role": "assistant", "content": "Are you watching something else on that tab?"}]) == ""


def test_a_turns_thread_topic_ends_with_the_turn(monkeypatch):
    """The topic was a process-wide value the engine set each turn and never cleared: a bare
    'do a search' in a later turn, or another user's, searched an earlier reply's subject."""
    from eli.kernel.engine import CognitiveEngine
    from eli.runtime.conversation_thread import get_route_thread_topic
    eng = CognitiveEngine()
    seen = []

    def _turn(user_input, **k):
        seen.append(get_route_thread_topic())
        set_route_context(thread_topic="harbour tide tables")
        return {"ok": True, "content": "ok"}

    monkeypatch.setattr(eng, "_process_impl", _turn)
    eng.process("tell me about the harbour")
    eng.process("do a search")
    assert seen == ["", ""] and get_route_thread_topic() == ""
