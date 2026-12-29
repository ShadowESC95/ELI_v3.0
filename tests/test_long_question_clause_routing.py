"""A question at the end of a longer message is the thing asked for ("the old one is broken now anyway. What's the morning
report?"), and a question about ELI is not a thing to schedule."""
import pytest

from eli.execution.router_enhanced import route
from eli.execution.routing.work_for_later import _QUESTION_RX


def _action(text):
    return str((route(text) or {}).get("action") or "").upper()


LIVE_CASE = ("No, i don't want to go round in circles either, "
             "the old one is broken now anyway. What's the morning report?")


def test_the_live_case_reaches_the_report_route():
    assert _action(LIVE_CASE) == "MORNING_REPORT"


def test_the_clause_route_is_labelled_so_it_is_traceable_in_logs():
    assert route(LIVE_CASE)["meta"]["read_as"] == "message.asked_last"


def test_a_trailing_news_request_also_survives():
    text = "So anyway that whole thing was a mess and I gave up on it. What's the news?"
    assert _action(text) == "NEWS_FETCH"


def test_short_forms_are_unchanged():
    assert _action("morning report") == "MORNING_REPORT"
    assert _action("what's the morning report?") == "MORNING_REPORT"


@pytest.mark.parametrize("text", [
    "I was thinking about what you said earlier and I wonder whether you actually enjoy any of this or not?",
    "I've been up since five and my head is pounding and everything hurts. How are you?",
    "Honestly after everything that happened today I am not sure I even want to keep going with this, you know?",
])
def test_long_conversational_questions_still_route_to_chat(text):
    """The guard exists to keep these away from the LLM intent resolver. Losing that
    would trade one misroute class for a worse one."""
    assert _action(text) == "CHAT"


def test_guard_confidence_still_blocks_the_llm_resolver():
    """0.85 is what stops the engine handing it to llm_intent; 0.6 would not."""
    r = route("I was thinking about what you said earlier and I wonder whether you "
              "actually enjoy any of this or not?")
    assert r["confidence"] >= 0.85


def test_wallclock_exemption_still_works():
    """The hand-carved case that motivated the general fix must not regress."""
    assert _action("Eli, what is the date, the day, and what is the time right now please?") == "TIME"


@pytest.mark.parametrize("text", [
    "I gave up on it. I really do not understand why any of this keeps happening to me over and over again?",
    "My brother bought a new laptop. How much ram does it have?",
    "we were talking about kites. is there one in the shed?",
])
def test_a_last_question_that_points_back_is_answered_with_the_rest(text):
    assert _action(text) == "CHAT"


def test_clause_routing_does_not_recurse_indefinitely():
    assert _action("A. " * 30 + "What's the morning report?") in ("MORNING_REPORT", "CHAT")


@pytest.mark.parametrize("text", [
    "Do you ever get tired of me asking you the same kinds of questions over and over again every day?",
    "Are you doing anything in the background every day?",
    "Did you run the backup last night?",
    "Have you been checking that every morning?",
])
def test_questions_about_eli_are_not_scheduled(text):
    assert _action(text) != "SCHEDULE_TASK", text


@pytest.mark.parametrize("text", [
    "can you open spotify at 8pm?",
    "could you get the news at 7am?",
    "would you run the backup tonight?",
])
def test_polite_requests_still_schedule(text):
    """"can/could/would you" is a request, not a question about ELI. Rejecting these
    would break scheduling for anyone who asks politely."""
    assert _action(text) == "SCHEDULE_TASK", text


@pytest.mark.parametrize("text", [
    "get a morning report ready for tomorrow",
    "open spotify at 8pm",
    "get the news at 7am",
])
def test_plain_imperatives_still_schedule(text):
    """The three examples the prepass docstring promises."""
    assert _action(text) == "SCHEDULE_TASK", text


def test_question_rx_distinguishes_asking_from_requesting():
    assert _QUESTION_RX.search("Do you ever get tired of this every day?")
    assert _QUESTION_RX.search("what is on tonight?")
    assert not _QUESTION_RX.search("can you open spotify at 8pm?")
    assert not _QUESTION_RX.search("could you get the news at 7am?")


def test_a_report_is_not_a_repo():
    """'repo' matched inside 'report', so 'broken ... morning report' was routed as a codebase audit."""
    from eli.execution.routing.own_code import route_code_question as audit
    assert not audit("the old one is broken now anyway. What's the morning report?")
    assert not audit("is the engineer around, status please")
    assert audit("audit the repo for missing imports")
    assert audit("check the router.py for what is wrong")


@pytest.mark.parametrize("said", ["my wifi router is broken", "check my router settings",
                                  "how is the engine in my car running", "what's the status of the oil pipeline"])
def test_a_router_or_engine_of_the_world_is_not_elis_codebase(said):
    """Each of these ran a codebase RUNTIME_AUDIT of ELI's own code at 0.99."""
    from eli.execution.router_enhanced import route
    from eli.execution.routing.own_code import route_code_question as audit
    assert not audit(said)
    assert route(said)["action"] != "RUNTIME_AUDIT"


def test_elis_own_parts_still_get_the_codebase_audit():
    from eli.execution.routing.own_code import route_code_question as audit
    assert audit("how is your router doing") and audit("audit router_enhanced") and audit("check the executor_enhanced.py")
