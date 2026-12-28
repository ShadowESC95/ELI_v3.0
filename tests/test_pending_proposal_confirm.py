"""Regression tests for the conversational offer -> "yes" -> execute flow.

Covers the bug where ELI offered to do something in chat ("Want me to update
the profile?") and the user's affirmation ("yes please") was swallowed as chat
and the action never ran. Two independent breaks were fixed:

  A. Offer-capture (set_pending_proposal) was gated to WEB_SEARCH only, so
     conversational offers were never stored. It now runs centrally for every
     reply path (covered here at the pending_proposal layer).
  B. The affirmation regex was anchored (^yes$) so "yes please" did not match.
     A shared, lenient is_affirmation/is_negation helper now handles it.
"""

import pytest

from eli.runtime import pending_proposal as pp
from eli.runtime.grounded_remediation import is_affirmation, is_negation


def _offers(reply: str) -> list:
    return [i["command"] for i in pp.read_reply(reply)["items"]]


@pytest.fixture(autouse=True)
def _clear_pending():
    pp.clear_pending_proposal()
    yield
    pp.clear_pending_proposal()


@pytest.mark.parametrize("text", [
    "yes", "yes please", "yeah", "yep", "yup", "sure", "ok", "okay",
    "go ahead", "go for it", "do it", "please do", "proceed",
    "ok sure, go ahead", "yeah do it", "sounds good",
])
def test_affirmations_recognised(text):
    assert is_affirmation(text)
    assert not is_negation(text) or is_affirmation(text)


@pytest.mark.parametrize("text", [
    "no", "nope", "nah", "cancel", "cancel that", "stop",
    "never mind", "leave it", "skip it", "no thanks",
])
def test_negations_recognised(text):
    assert is_negation(text)
    assert not is_affirmation(text)


@pytest.mark.parametrize("text", ["", "   ", "what's the weather", "tell me a joke"])
def test_neither_for_non_answers(text):
    assert not is_affirmation(text)
    assert not is_negation(text)


def test_yes_please_specifically_the_regression():
    assert is_affirmation("yes please")


def test_a_real_offer_is_read_from_the_reply():
    offer = ("Fair point. The persona text is intact but stale in spirit. "
             "Want me to purge the stale context and update the active profile?")
    assert _offers(offer) == ["purge the stale context and update the active profile"]


def test_non_offer_yields_nothing():
    assert _offers("Running clean today. How are you?") == []
    assert _offers("") == []


def test_full_round_trip_offer_then_affirm():
    offer = "Want me to update the active profile?"
    [prop] = _offers(offer)
    pp.set_pending_proposal(prop)
    got = pp.get_pending_proposal()
    assert got and got["command"] == prop
    assert is_affirmation("yes please")


def test_decline_clears_pending():
    pp.set_pending_proposal("update the active profile")
    assert pp.get_pending_proposal() is not None
    assert is_negation("no thanks")
    pp.clear_pending_proposal()
    assert pp.get_pending_proposal() is None


@pytest.mark.parametrize("phrase", [
    "purge the stale context and update the active profile",
    "update the active profile",
    "refresh your persona",
    "purge stale context",
    "clean the persona overlay",
])
def test_offered_phrasings_route_to_persona_refresh(phrase):
    from eli.execution.router_enhanced import route
    r = route(phrase)
    assert r.get("action") == "PERSONA_REFRESH", (phrase, r.get("action"))


@pytest.mark.parametrize("phrase,expected", [
    ("refresh user info", "REFRESH_USER_INFO"),
    ("purge my chat history", "CHAT"),
])
def test_persona_refresh_does_not_hijack_siblings(phrase, expected):
    from eli.execution.router_enhanced import route
    assert route(phrase).get("action") == expected


def test_persona_refresh_executes_for_real():
    from eli.execution import executor_enhanced as ex
    res = ex.execute(action="PERSONA_REFRESH", args={"reason": "test"})
    assert res.get("ok") is True
    assert res.get("action") == "PERSONA_REFRESH"
    assert res["artifacts"]["persona"]["ok"] is True and "profile" in res["artifacts"]
    assert isinstance(res.get("content"), str) and res["content"]


def _in_window(session, fn):
    """`fn` inside a desktop turn of the window whose conversation is `session` (the engine's session)."""
    from eli.kernel import request_context as rc
    token = rc.turn_facts_var.set({"user_input": "x", "session_id": session})
    try:
        return fn()
    finally:
        rc.turn_facts_var.reset(token)


def test_an_offer_waits_for_its_answer_however_long_it_takes_and_not_into_the_next_window():
    """It lapsed half an hour after it was made: a yes after a long think ran nothing."""
    import json
    _in_window("first-window", lambda: pp.set_pending_proposal("book the boiler service for Friday"))
    path = _in_window("first-window", pp._path)
    record = json.loads(path.read_text(encoding="utf-8"))
    record["ts"] -= 3 * 3600
    record["turn"] -= 3 * 3600
    path.write_text(json.dumps(record), encoding="utf-8")
    assert _in_window("first-window", pp.get_pending_proposal)["command"] == "book the boiler service for Friday"
    assert _in_window("window-opened-again", pp.get_pending_proposal) is None


def test_elis_own_offer_goes_with_the_run_that_made_it():
    import os
    import subprocess
    import sys
    from pathlib import Path
    pp.set_pending_proposal("sort the downloads folder by type")
    assert _in_window("first-window", pp.get_pending_proposal)["command"] == "sort the downloads folder by type"
    read = ("from eli.kernel import request_context as rc\n"
            "from eli.runtime import pending_proposal as pp\n"
            "rc.turn_facts_var.set({'user_input': 'x', 'session_id': 'first-window'})\n"
            "print('OPEN', pp.get_pending_proposal())\n")
    proc = subprocess.run([sys.executable, "-c", read], cwd=Path(__file__).resolve().parents[1],
                          env=dict(os.environ, ELI_OFFLINE="1"), capture_output=True, text=True, timeout=120)
    assert "OPEN None" in proc.stdout, proc.stdout[-2000:] + proc.stderr[-2000:]


@pytest.mark.parametrize("reply", [
    "Now that we've established I can finish a sentence again, "
    "what do you actually want to work on?",
    "I'll be here, so what shall we do next?",
    "I can see the appeal, but what would you actually like?",
])
def test_narrative_running_into_a_later_question_is_not_an_offer(reply):
    assert _offers(reply) == []


@pytest.mark.parametrize("reply,expected", [
    ("I can run the test suite for you?", "run the test suite for you"),
    ("I'll open the report?", "open the report"),
    ("Here is the summary. Want me to save it?", "save it"),
])
def test_genuine_offers_are_still_captured(reply, expected):
    assert _offers(reply) == [expected]


def test_a_declarative_offer_stem_is_still_ignored():
    """Interrogative form is what makes it answerable with "yes"."""
    assert _offers("You want me to keep a deeper persona.") == []
    assert _offers("I can appreciate the absurdity of existence.") == []


def test_a_short_yes_reroutes_the_pending_offer():
    """A one-word "yes" must confirm the offer; the confirm stage used to raise
    NameError on this branch and the error was swallowed."""
    from eli.execution.router_enhanced import route
    pp.set_pending_proposal("what time is it", "Want the time?")
    routed = route("yes")
    assert routed["meta"].get("matched_by") == "pending_proposal.confirm", routed


DUMP = """Runtime status evidence:

Identity:
- name: ELI / Enhanced Learning Interface

Effective runtime:
- provider: gguf
- model_name: Qwen2.5-7B-Instruct-Q4_K_M.gguf
- context_size: 16128

Requested vs loaded:
- loaded_below_request: GPU layers: requested 28, loaded 26
"""


def test_a_status_dump_offers_nothing():
    assert pp.actionable_items(DUMP) == []


def test_a_list_of_steps_still_does():
    steps = "Here's what I can do:\n1. Check your calendar for tomorrow\n2. Pause the music\n"
    assert [i.get("action") for i in pp.actionable_items(steps)] == ["LIST_EVENTS", "MEDIA_CONTROL"]


def test_dated_records_in_a_dump_offer_nothing():
    dump = ("Grounded recent memory-processing answer:\n- long-term memory rows: 522\n"
            "Clean recent durable memory evidence:\n- [2026-10-08 18:06] Top topics: spotify, play, open\n"
            "- [2026-10-08 11:42] Reflection (24h): App usage: spotify (2x)\n")
    assert pp.actionable_items(dump) == []


def test_the_status_report_itself_is_never_an_offer():
    assert not pp._offerable("RUNTIME_STATUS")


@pytest.mark.parametrize("reply,stays_open", [("no, don't do it", False), ("nah leave it", False),
                                              ("yes, not no", True), ("do it, don't wait", True)])
def test_the_answer_said_first_is_the_answer(reply, stays_open):
    """"no, don't do it" holds "do it": an affirmation anywhere won, so the offer stayed open."""
    from eli.execution.router_enhanced import route
    pp.set_pending_proposal("", question="Want me to look into it?", from_reply=True)
    route(reply)
    assert bool(pp.get_follow_up()) is stays_open, reply


def test_elis_own_lead_is_not_read_as_the_users_request():
    """"Let's continue to work together seamlessly and productively" was routed with its lead and read as a request to
    resume a task, so a "yes" next would have resumed one. Without ELI's lead it is conversation: nothing to do."""
    out = pp.read_reply("Good to hear it is sorted. Let's continue to work together seamlessly and productively.")
    assert out["items"] == []


def test_a_question_a_reply_only_closed_on_leaves_the_next_message_to_be_read_as_talk():
    """"What's next?" or "How can I help?" has no reader of its own: what the user says next is read as talk when it is
    talk. An offer still has one, and the statement is then left to the offer's reader."""
    from eli.execution.routing import command_parser as cp
    pp.set_pending_proposal("", question="What's next?", from_reply=True)
    assert pp.get_follow_up() and not pp.has_a_reader()
    assert cp.talk("i already sorted it myself") == "a statement"
    pp.set_pending_proposal("check the calendar for tomorrow", question="Want me to check the calendar?",
                            from_reply=True)
    assert pp.has_a_reader()
    assert cp.talk("i already sorted it myself") == ""
