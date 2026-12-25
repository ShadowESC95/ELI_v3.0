"""Tests for the memory audit."""
from __future__ import annotations

from eli.runtime.memory_audit import explain_belief


def test_explain_belief_returns_text():
    text = explain_belief("runtime status")
    assert "Memory audit" in text
    assert isinstance(text, str)


def test_the_audit_keeps_what_was_said_apart_from_what_was_stored_and_leaves_out_the_question(tmp_path, monkeypatch):
    """It listed the person's messages as stored memories, the question asking among them."""
    from eli.kernel import request_context as rc
    from eli.memory.memory import get_memory
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    mem = get_memory()
    mem.add_conversation_turn("user", "remember that my van is green", session_id="s")
    mem.store_memory("my van is green")
    mem.add_conversation_turn("user", "memory audit for my van", session_id="s")
    token = rc.turn_facts_var.set({"user_input": "memory audit for my van", "request_id": "req-audit"})
    try:
        text = explain_belief("my van")
    finally:
        rc.turn_facts_var.reset(token)
    stored, _, said = text.partition("What you said that matched:")
    assert "my van is green" in stored and "remember that my van is green" not in stored
    assert "remember that my van is green" in said
    assert "memory audit for my van" not in text.replace("Memory audit for: my van", "")
