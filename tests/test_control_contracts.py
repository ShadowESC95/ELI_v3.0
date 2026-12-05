"""Control contracts — action normalisation, control classification, control-text
routing, and the anti-confabulation evidence check.

These govern which turns are treated as grounded "control" surfaces (status/identity
reported from real evidence) versus free chat, and the guard that rejects an output
which contradicts or dodges its evidence. Pure, model-free logic. Runs in the normal
suite.
"""
from __future__ import annotations

import pytest

from eli.runtime import control_contracts as cc


# --------------------------------------------------------------------------- #
# normalise_action
# --------------------------------------------------------------------------- #
def test_normalise_action():
    assert cc.normalise_action("runtime_status") == "RUNTIME_STATUS"
    assert cc.normalise_action("  chat ") == "CHAT"
    assert cc.normalise_action(None) == "CHAT"
    assert cc.normalise_action("") == "CHAT"


# --------------------------------------------------------------------------- #
# is_control_action
# --------------------------------------------------------------------------- #
def test_is_control_action_true_for_status():
    assert cc.is_control_action("RUNTIME_STATUS") is True
    assert cc.is_control_action("runtime_status") is True  # normalised first


def test_is_control_action_false_for_chat_and_side_effects():
    assert cc.is_control_action("CHAT") is False
    assert cc.is_control_action("OPEN_APP") is False
    assert cc.is_control_action(None) is False


# --------------------------------------------------------------------------- #
# the control routes come from the router; nothing after it puts another in its place
# --------------------------------------------------------------------------- #
def test_route_self_update():
    from eli.execution.router_enhanced import route
    assert route("update yourself")["action"] == "SELF_UPDATE"
    assert route("self-update")["action"] == "SELF_UPDATE"


def test_route_last_response_trace():
    from eli.execution.router_enhanced import route
    assert route("what is your confidence in your last response")["action"] == "EXPLAIN_LAST_RESPONSE"


def test_route_plain_chat_is_not_control():
    from eli.execution.router_enhanced import route
    assert route("tell me a joke about cats")["action"] == "CHAT"


# --------------------------------------------------------------------------- #
# output_violates_evidence — the anti-confabulation guard
# --------------------------------------------------------------------------- #
def test_empty_output_violates():
    assert cc.output_violates_evidence("", "some evidence") is True
    assert cc.output_violates_evidence("   ", "some evidence") is True


def test_question_echo_violates():
    # Echoing a question back instead of answering from evidence is a violation.
    assert cc.output_violates_evidence("How do you feel today?", "") is True


def test_grounded_statement_does_not_violate():
    # A plain declarative answer consistent with the evidence passes the guard.
    ok = cc.output_violates_evidence(
        "The GPU is running at 45 degrees.", "gpu temperature 45 degrees"
    )
    assert ok is False


# --------------------------------------------------------------------------- #
# output_violates_evidence — concrete runtime-parameter terms
#
# These seven terms (context size, gpu layers, batch size, cpu threads, model
# path, user database, agent database) used to be blanket-exempted from the
# evidence check, so the model could state any value for them with zero
# evidence backing. The exemption existed because evidence renders these
# under a machine-style key (n_gpu_layers, batch_size/n_batch, model_path,
# user_db, agent_db) while prose says the human phrase — a naive substring
# check of the phrase against machine-keyed evidence would false-positive.
# _CONCRETE_TERM_ALIASES closes the confabulation hole while still accepting
# evidence phrased under its real key.
# --------------------------------------------------------------------------- #
def test_gpu_layers_claim_with_no_evidence_violates():
    # No mention of GPU layers anywhere in the evidence — this used to be
    # silently allowed through by the blanket exemption.
    assert cc.output_violates_evidence(
        "I'm using 32 gpu layers on this run.", "provider: custom_gguf"
    ) is True


def test_gpu_layers_claim_grounded_by_machine_key_does_not_violate():
    # Evidence phrases the same fact under its real key (n_gpu_layers), not
    # the human phrase "gpu layers" — must still be accepted.
    assert cc.output_violates_evidence(
        "I'm using 32 gpu layers on this run.", '{"n_gpu_layers": 32}'
    ) is False


def test_batch_size_claim_with_no_evidence_violates():
    assert cc.output_violates_evidence(
        "The batch size is 512.", "provider: custom_gguf"
    ) is True


def test_batch_size_claim_grounded_by_machine_key_does_not_violate():
    assert cc.output_violates_evidence(
        "The batch size is 512.", '{"batch_size": 512}'
    ) is False


def test_user_database_claim_with_no_evidence_violates():
    assert cc.output_violates_evidence(
        "I checked your user database for that.", "provider: custom_gguf"
    ) is True


def test_user_database_claim_grounded_by_machine_key_does_not_violate():
    assert cc.output_violates_evidence(
        "I checked your user database for that.", "- user_db: /data/db/user.sqlite3"
    ) is False


def test_a_request_said_outright_is_not_turned_into_a_diagnostic():
    """A complaint and a request in one message: the request was replaced by a diagnostic after routing
    and its raw evidence packet was shown as the answer. The router's route is what is carried out."""
    from eli.execution.router_enhanced import route
    said = "what is wrong with you, do I have to spell it out?? search for the harbour festival dates!"
    assert route(said)["action"] in ("WEB_SEARCH", "OPEN_BROWSER")


def test_a_diagnostic_is_told_in_words_unless_the_raw_trace_is_asked_for():
    from eli.runtime.control_contracts import EXPLAINED_IN_WORDS, asks_for_raw

    assert {"META_DIAGNOSTIC", "ROUTING_FAULT_EXPLAIN"} <= EXPLAINED_IN_WORDS
    for wanted in ("show me the raw trace", "give me the full trace of that", "paste the debug output",
                   "dump the json packet"):
        assert asks_for_raw(wanted), wanted
    for not_wanted in ("why was that so difficult?", "what went wrong there", "are all my searches going to be like this?"):
        assert not asks_for_raw(not_wanted), not_wanted
    # "never send me a raw data diagnostic or dump unless i specifically mention that i want the raw logs/data
    # dump": the runtime report reached the person whole when they asked why replies were slow
    for wanted in ("give me the raw data", "i want the data dump", "show me the raw logs", "full report please"):
        assert asks_for_raw(wanted), wanted
    assert not asks_for_raw("why exactly is your response time up to 2 minutes now?")
    import inspect
    from eli.kernel import engine
    from eli.runtime.deterministic_introspection import DIAGNOSTIC_ACTIONS
    assert {"EXPLAIN_COGNITION_RUNTIME", "EXPLAIN_LAST_RESPONSE", "RUNTIME_STATUS"} <= DIAGNOSTIC_ACTIONS
    assert "_action_upper in DIAGNOSTIC_ACTIONS" in inspect.getsource(engine), \
        "every diagnostic of ELI's own is told in words, not only the two above"


@pytest.mark.parametrize("said", [
    "explain how memory works in the brain", "explain how RAG works",
    "explain the difference between sqlite and postgres", "why do people search for meaning",
    "what image processing library should I use",
    # the router's own runtime-audit rule still takes these two (found with the control contracts'
    # removal, not changed by it): questions about ELI's reports are read by question frames next
    pytest.param("my health check went fine", marks=pytest.mark.xfail(
        strict=True, reason="router audit.runtime.preempt reads 'health check' as ELI's audit")),
    pytest.param("i need diagnostics for my car", marks=pytest.mark.xfail(
        strict=True, reason="router audit.runtime.preempt reads 'diagnostics' as ELI's audit")),
])
def test_a_question_about_the_world_is_not_turned_into_a_report_on_eli(said):
    """A control contract after routing put each in place of the router's choice as a report on ELI's
    own pipeline, search routing, runtime or image job. It is gone: the router's route stands."""
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == "CHAT"


def test_a_question_about_eli_reaches_its_report():
    from eli.execution.router_enhanced import route
    assert route("explain your cognition pipeline")["action"] == "EXPLAIN_COGNITION_RUNTIME"
    assert route("why did you search the web")["action"] == "ROUTING_FAULT_EXPLAIN"
    assert route("how do you know my name")["action"] == "NAME_SOURCE_AUDIT"
