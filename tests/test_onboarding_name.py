"""Regression: onboarding must not store a greeting as the user's name.

Reported from a first-run on Arch: the user answered the name question with
"Hello and Good Morning" (a longer greeting, not a name), and ELI captured the
greeting AS the name and moved straight to the next question — the name step was
effectively skipped/verified against nothing. The name step now extracts a real
name from greetings/introductions and re-asks when there is no name.
"""
from __future__ import annotations

import pytest

from eli.onboarding import interview as I


@pytest.mark.parametrize("text,expected", [
    ("Hello and Good Morning", ""),
    ("Good morning", ""),
    ("yo", ""),
    ("Hi, I'm Keith", "Keith"),
    ("call me Sam", "Sam"),
    ("Keith", "Keith"),
    ("hey there, my name is Bob", "Bob"),
    ("Good afternoon, this is Alex", "Alex"),
    ("I would like you to help me build a website", ""),
])
def test_extract_name(text, expected):
    assert I._extract_name(text) == expected


def test_greeting_at_name_step_reasks_not_stores(tmp_path, monkeypatch):
    """A greeting at the name step re-asks; it is NOT stored as the name, and the
    interview does NOT advance to the next step."""
    state = tmp_path / "onboarding_state.json"
    monkeypatch.setattr(I, "_state_file", lambda: state)
    captured = {}
    monkeypatch.setattr("eli.kernel.state.set_user_name",
                        lambda n: captured.__setitem__("name", n), raising=False)

    I._set_onboarding_state("name", {})
    reply = I.onboarding_intercept("Hello and Good Morning")

    assert reply is not None and "call you" in reply.lower()
    st = I.get_onboarding_state()
    assert st["step"] == "name"
    assert not st["answers"].get("name")
    assert "name" not in captured


def test_real_name_after_reask_advances(tmp_path, monkeypatch):
    state = tmp_path / "onboarding_state.json"
    monkeypatch.setattr(I, "_state_file", lambda: state)
    monkeypatch.setattr("eli.kernel.state.set_user_name", lambda n: None, raising=False)

    I._set_onboarding_state("name", {})
    I.onboarding_intercept("Hello and Good Morning")
    reply = I.onboarding_intercept("I'm Keith")

    st = I.get_onboarding_state()
    assert st["answers"].get("name") == "Keith"
    assert st["step"] == "role"
    assert reply is not None


@pytest.mark.parametrize("reply", [
    "Greetings and Salutations!", "Salutations", "sup", "what's up", "hola",
    "Good day to you", "greetings friend", "hi there friend",
    "nice to meet you", "pleased to meet you", "!!!",
])
def test_greetings_and_filler_are_never_stored_as_a_name(reply):
    from eli.onboarding.interview import _extract_name
    assert _extract_name(reply) == ""


@pytest.mark.parametrize("reply", ["Hello ELI", "hey eli", "hi assistant", "yo computer"])
def test_addressing_eli_is_not_the_users_name(reply):
    """'hello ELI' must not make the user's name 'ELI' — they'd be called that forever."""
    from eli.onboarding.interview import _extract_name
    assert _extract_name(reply) == ""


@pytest.mark.parametrize("reply,expected", [
    ("Hi, I'm Keith", "Keith"),
    ("call me Sam", "Sam"),
    ("my name is Rowan", "Rowan"),
    ("hello, my name is Ada", "Ada"),
    ("I'm Mary Anne", "Mary Anne"),
    ("Node815", "Node815"),
    ("Dr. Chen", "Dr. Chen"),
    ("Jean-Luc", "Jean-Luc"),
])
def test_real_names_still_captured_through_greetings(reply, expected):
    from eli.onboarding.interview import _extract_name
    assert _extract_name(reply) == expected


@pytest.fixture()
def interview(tmp_path, monkeypatch):
    """The interview with its state in this test's folder and no real name store."""
    monkeypatch.setattr(I, "_state_file", lambda: tmp_path / "onboarding_state.json")
    stored = {}
    monkeypatch.setattr("eli.kernel.state.set_user_name",
                        lambda n: stored.__setitem__("name", n), raising=False)
    return stored


@pytest.mark.parametrize("typed", ["resume", "pause", "louder", "vol up", "mute", "next",
                                   "resume browser", "help"])
def test_a_command_typed_at_the_name_question_is_carried_out_not_stored_as_the_name(typed, interview):
    """"resume" answered "what should I call you?" and ELI then said "Your name is resume." The
    words are not listed anywhere here: the router is asked, as it is for every message."""
    from eli.execution.router_enhanced import route

    I._set_onboarding_state("name", {})
    assert I.onboarding_intercept(typed, route=route) is None, "it goes on to be carried out"
    assert "name" not in interview and not I.is_onboarding_active()


@pytest.mark.parametrize("typed,name", [
    ("tomas", "tomas"), ("Mark", "Mark"), ("Will", "Will"), ("June", "June"), ("Rose", "Rose"),
    ("call me Pause", "Pause"),
    ("hi, my name is Stop", "Stop"),
])
def test_a_name_is_still_a_name_with_the_router_asked(typed, name, interview):
    from eli.execution.router_enhanced import route

    I._set_onboarding_state("name", {})
    reply = I.onboarding_intercept(typed, route=route)
    assert reply is not None and interview.get("name") == name
    assert I.get_onboarding_state()["step"] == "role"


def test_a_command_from_a_new_user_is_carried_out_not_met_with_a_question(interview, monkeypatch):
    from eli.execution.router_enhanced import route

    monkeypatch.setattr(I, "_profile_missing", lambda db_path=None: True)
    assert I.onboarding_intercept("resume", route=route) is None
    assert not I.is_onboarding_active()
    assert "call you" in (I.onboarding_intercept("hi", route=route) or "").lower()


def test_picking_an_offered_choice_is_an_answer_whatever_the_router_makes_of_it(interview):
    key = next(iter(I._ROLE_OPTIONS))
    I._set_onboarding_state("role", {"name": "Keith"})
    reply = I.onboarding_intercept(key, route=lambda text: {
        "action": "PLAY_MEDIA", "confidence": 0.9, "meta": {"matched_by": "some.rule"}})
    assert reply is not None and I.get_onboarding_state()["step"] == "style"


@pytest.mark.parametrize("intent,expected", [
    ({"action": "PLAY_MEDIA", "confidence": 0.88, "meta": {"matched_by": "media.bare_command"}}, True),
    ({"action": "NOOP", "confidence": 0.999, "meta": {"matched_by": "eli.tiny_chat_fragment_guard"}}, False),
    ({"action": "CHAT", "confidence": 0.9, "meta": {"matched_by": "chat.greeting"}}, False),
    ({"action": "OPEN_APP", "confidence": 0.9, "meta": {"matched_by": "fallback.chat"}}, False),
    ({"action": "OPEN_APP", "confidence": 0.3, "meta": {"matched_by": "apps.open"}}, False),
    (None, False),
])
def test_what_the_router_calls_a_command(intent, expected):
    from eli.execution.route_contracts import is_command

    assert is_command(intent) is expected


def test_the_engine_gives_the_interview_the_router_s_answer():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "eli/kernel/engine.py").read_text(encoding="utf-8")
    call = source[source.index("_ob_intercept(user_input"):][:240]
    assert "route=_route_once" in call, "asked once per turn: routing a message is not free of effects"


def test_it_is_offered_once_and_a_question_is_answered_not_met_with_it(interview, monkeypatch):
    from eli.execution.router_enhanced import route
    monkeypatch.setattr(I, "_profile_missing", lambda db_path=None: True)
    assert I.onboarding_intercept("where are the pdfs?", route=route) is None
    assert "call you" in I.onboarding_intercept("hi there", route=route)
    assert I.onboarding_intercept("skip", route=route)
    assert I.onboarding_intercept("hi there", route=route) is None
    assert I.onboarding_intercept("i know what day it is", route=route) is None


def test_what_eli_knows_of_me_is_answered_on_a_new_profile_and_during_the_interview(interview, monkeypatch):
    """"what do you know about me" holds "know about me", one of the phrases that ask for the
    interview: on a new profile it began the interview in place of the answer the router had for
    it, and while the interview ran it was told "we're doing that now". Which one a test got
    depended on whether an earlier test had made a profile."""
    from eli.execution.router_enhanced import route

    monkeypatch.setattr(I, "_profile_missing", lambda db_path=None: True)
    assert I.onboarding_intercept("what do you know about me", route=route) is None
    assert not I.is_onboarding_active()
    I._set_onboarding_state("role", {"name": "Robin"})
    assert I.onboarding_intercept("what do you know about me?", route=route) is None
    assert not I.is_onboarding_active()
    assert "call you" in (I.onboarding_intercept("can we do the onboarding questions?", route=route) or "").lower()


@pytest.mark.parametrize("record,on_a_card", [
    ({"provider": "gguf", "load_mode": "GPU", "n_gpu_layers": 25}, True),
    ({"provider": "ollama", "load_mode": "GPU"}, True),
    ({"provider": "gguf", "load_mode": "CPU", "n_gpu_layers": 0}, False),
])
def test_the_interview_asks_its_own_questions_when_the_loaded_model_runs_on_a_card(monkeypatch, record, on_a_card):
    """It read a record nothing filled any more, so everyone got the ready-made questions, card or no card."""
    from eli.cognition import gguf_inference as gi
    monkeypatch.setattr(gi, "_live_runtime_params", record, raising=False)
    monkeypatch.setattr(gi, "_llm", None)
    assert I._gpu_offload_active() is False, "a record left by a model that is gone says nothing"
    monkeypatch.setattr(gi, "_llm", object())
    assert I._gpu_offload_active() is on_a_card
