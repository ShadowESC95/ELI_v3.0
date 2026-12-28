""""What was the last message you sent" is answered from this run's trace, with the message in it. A trace from
an earlier run was reported as the last reply: the file outlives the process and request ids restart every run."""
import json
import os

import pytest

from eli.runtime import last_trace as lt
from eli.runtime.last_trace import trace_header_line, trace_text


@pytest.fixture(autouse=True)
def isolated_trace(tmp_path, monkeypatch):
    target = tmp_path / "last_trace.json"
    monkeypatch.setattr(lt, "trace_path", lambda: target)
    yield target


def test_a_trace_from_this_run_is_returned():
    lt.save_last_trace({"route_action": "CHAT", "response_text": "hello"})
    assert lt.load_last_trace().get("response_text") == "hello"


def test_a_trace_from_a_previous_run_is_treated_as_absent(isolated_trace):
    """The live failure: a closed session's turn reported as 'your last response'."""
    lt.save_last_trace({"route_action": "PERSONAL_MEMORY_DEEP_EXPLAIN"})
    data = json.loads(isolated_trace.read_text())
    data["session_pid"] = os.getpid() + 99_999
    isolated_trace.write_text(json.dumps(data))

    assert lt.load_last_trace() == {}, "stale cross-session trace served as current"


def test_a_trace_with_no_session_marker_is_treated_as_absent(isolated_trace):
    """Files written before this fix carry no session_pid and must not be trusted."""
    isolated_trace.write_text(json.dumps({"route_action": "SELF_REPORT"}))
    assert lt.load_last_trace() == {}


def test_any_session_can_still_read_it_for_diagnostics(isolated_trace):
    lt.save_last_trace({"route_action": "CHAT"})
    data = json.loads(isolated_trace.read_text())
    data["session_pid"] = os.getpid() + 99_999
    isolated_trace.write_text(json.dumps(data))

    assert lt.load_last_trace(any_session=True).get("route_action") == "CHAT"


def test_missing_and_corrupt_files_are_survivable(isolated_trace):
    assert lt.load_last_trace() == {}
    isolated_trace.write_text("{not json")
    assert lt.load_last_trace() == {}


def test_saving_stamps_the_session():
    p = lt.save_last_trace({"route_action": "CHAT"})
    assert json.loads(p.read_text())["session_pid"] == os.getpid()


def _trace(**over):
    base = {
        "request_id": "req-000003", "route_action": "CHAT", "result_action": "CHAT",
        "confidence": 0.84, "probability": 0.84, "calibration": {"n": 0}, "grounding_confidence": 0.59,
        "agents_used": ["memory", "orchestrator"], "plan": "none",
        "evidence_used": True, "grounded": True,
        "response_text": "You're right—no need to correct you.",
        "response_truncated": False,
        "user_input": "I spelt it right, there is no need to correct me",
    }
    base.update(over)
    return base


def test_the_message_is_quoted():
    out = trace_text(_trace())
    assert "You're right—no need to correct you." in out


def test_the_message_comes_before_the_telemetry():
    """It answered with request ids and confidence scores and never said what the
    message was. The answer leads; the trace supports it."""
    out = trace_text(_trace())
    assert out.index("You're right") < out.index("request_id")


def test_what_it_was_replying_to_is_shown():
    assert "I spelt it right" in trace_text(_trace())


def test_truncation_is_marked_not_silent():
    out = trace_text(_trace(response_text="a" * 50, response_truncated=True))
    assert "…" in out


def test_telemetry_is_still_present():
    """The trace block is still wanted — it just is not the whole answer."""
    out = trace_text(_trace())
    for field in ("request_id", "agents_used", "grounding_confidence"):
        assert field in out


def test_a_trace_without_text_still_renders():
    """Traces written by paths that do not carry the reply must not crash the
    report — they just cannot lead with a quote."""
    out = trace_text(_trace(response_text="", user_input=""))
    assert "Previous-response trace evidence:" in out
    assert "Last message I sent:" not in out


def test_no_trace_says_so_rather_than_inventing_one():
    assert "trace_available: false" in trace_text({})


def test_header_line_states_action_its_chance_and_what_that_rests_on_agents_grounded():
    out = trace_header_line(_trace(route_action="NEWS_FETCH", probability=0.72, calibration={"n": 14},
                                     agents_used=["system", "voice", "file_code"], grounded=True))
    assert out == ("That was a NEWS_FETCH reply — a 72% chance of being right, from 14 settled replies, "
                   "3 agents, grounded.")
    unsettled = trace_header_line(_trace(probability=0.84, calibration={"n": 0}, agents_used=[], grounded=False))
    assert "an even chance until you say of a reply whether it was right" in unsettled
    assert "chance" not in trace_header_line(_trace(probability=None, confidence=None, agents_used=[]))


def test_header_line_empty_for_no_trace():
    assert trace_header_line({}) == ""


def test_header_line_derives_only_from_fields_already_in_the_trace():
    """No new data source — every word traces back to a field trace_text already uses."""
    out = trace_header_line(_trace(route_action="NEWS_FETCH", probability=None, agents_used=[], grounded=False))
    assert out == "That was a NEWS_FETCH reply — an action that has worked 84% of the time here."


def test_explain_last_response_leads_with_the_header_then_the_trace():
    from eli.execution.executor_enhanced import execute
    lt.save_last_trace(_trace())
    result = execute("EXPLAIN_LAST_RESPONSE", {})
    text = result["content"]
    assert text.startswith("That was a CHAT reply")
    assert text.index("That was a CHAT reply") < text.index("Previous-response trace evidence:")


def _asked(text):
    from eli.execution.router_enhanced import route
    routed = route(text)
    return routed["action"], (routed.get("args") or {}).get("about")


@pytest.mark.parametrize("text", [
    "how sure are you about that?", "how sure are you?", "hmm, how certain are you of that", "how confident were you in your last answer?",
    "how confident are you that you're right?", "what's your confidence in that?", "what are the odds that's right?",
    "what percentage sure are you?"])
def test_how_sure_eli_was_is_answered_from_the_record(text):
    """Asked this, the model made up "100%"; the chance the reply was given is on record."""
    assert _asked(text) == ("EXPLAIN_LAST_RESPONSE", "sureness")


@pytest.mark.parametrize("text", [
    "It was Sydney. how sure are you about that?", "how sure are you about the date of the battle of Hastings?",
    "how sure are you that it will rain tomorrow", "how confident are you feeling today", "are you sure about that?",
    "how long does it take to boil an egg", "how do you know it's raining", "clear the logs of the last run"])
def test_a_question_about_something_else_is_not_about_the_last_reply(text):
    assert _asked(text)[0] != "EXPLAIN_LAST_RESPONSE"


@pytest.mark.parametrize("text, about", [
    ("how long did that take?", "timing"), ("your last response was so slow", "timing"), ("how do you know that?", "source"),
    ("what is that based on?", "source"), ("is that hardcoded?", "written"), ("which agents contributed to that?", "agents"),
    ("show me the agent logs for the last response", "trace")])
def test_what_is_asked_of_the_last_reply_is_read(text, about):
    assert _asked(text) == ("EXPLAIN_LAST_RESPONSE", about)


def test_the_recorded_chance_is_said_alone():
    from eli.execution.effectors.introspection import _h_explain_last_response
    asked = lambda: _h_explain_last_response("EXPLAIN_LAST_RESPONSE", {"about": "sureness"})  # noqa: E731
    assert asked()["ok"] is False and "no reply on record" in asked()["content"]
    lt.save_last_trace({"route_action": "CHAT", "response_text": "Canberra.", "probability": 0.68, "calibration": {"n": 40}})
    assert asked()["content"] == "My last reply was given a 68% chance of being right, from 40 settled replies."
    lt.save_last_trace({"route_action": "OPEN_APP", "confidence": 0.92})
    assert asked()["content"] == "My last reply was an action that has worked 92% of the time here."
    lt.save_last_trace({"route_action": "CHAT", "response_text": "Hello."})
    assert asked()["content"] == "No chance was recorded for my last reply."
