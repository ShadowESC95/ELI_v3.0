"""Regression tests for failure-log direct return and deterministic self-fix patches."""
from __future__ import annotations

import pytest


def test_explain_failure_log_is_system_action():
    from eli.cognition.agent_bus import SystemAgent

    assert "EXPLAIN_FAILURE_LOG" in SystemAgent.SYSTEM_ACTIONS
    assert "EXPLAIN_GGUF_DIAGNOSTICS" in SystemAgent.SYSTEM_ACTIONS
    assert "EXPLAIN_LAST_FAILURE" in SystemAgent.SYSTEM_ACTIONS


def test_explain_failure_log_agent_selection_is_system_only():
    from eli.cognition.agent_bus import _select_agents_for_intent

    selected = _select_agents_for_intent("what are the failures?", "EXPLAIN_FAILURE_LOG")
    assert selected == {"system"}


def test_a_document_named_is_drafted_on_that_name_and_says_why_none_was_written():
    """With no model loaded nothing can be drafted: the answer names the topic it took from the name and the
    cause, where it once said "model unavailable or below the quality threshold" whichever happened."""
    from eli.execution.executor_enhanced import execute

    result = execute("CREATE_DOCUMENT", {"name": "new agent", "target": "new agent"})
    assert result["ok"] is False
    assert result["error"] == "No document on new agent was written: no language model is loaded."


def test_create_doc_is_the_document_draft_by_another_name():
    from eli.execution.executor_enhanced import execute

    result = execute("CREATE_DOC", {"topic": "alias smoke test"})
    assert result["action"] == "GENERATE_DOCUMENT"
    assert result["error"] == "No document on alias smoke test was written: no language model is loaded."


def test_self_fix_routes_to_self_patch():
    from eli.execution.router_enhanced import route

    intent = route("self fix")
    assert intent.get("action") == "SELF_PATCH"
