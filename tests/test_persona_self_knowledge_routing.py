"""Persona self-knowledge must stay in CHAT, not the SELF_REPORT runtime one-liner."""
from __future__ import annotations

import pytest

from eli.execution.router_enhanced import route
from eli.execution.routing.command_parser import is_identity_depth_followup


@pytest.mark.parametrize("question", [
    "what do you know about yourself?",
    "what else can you tell me about yourself?",
    "what do you know of yourself",
    "describe yourself",
])
def test_persona_self_knowledge_stays_chat(question):
    r = route(question)
    assert r["action"] == "CHAT"
    assert r["meta"]["matched_by"] in {
        "identity.persona_chat",
        "eli.followup.identity_depth",
    }


@pytest.mark.parametrize("question", [
    "be more in depth eli",
    "go deeper",
    "tell me more",
    "what else",
])
def test_identity_depth_followup_stays_conversational(question):
    assert is_identity_depth_followup(question)
    r = route(question)
    assert r["action"] == "CHAT"


def test_who_are_you_is_a_conversation_not_the_runtime_report():
    """A control contract after routing turned these into the runtime report; the person who asked
    rejected it as a tech dump and wanted ELI to talk about itself."""
    assert route("who are you")["action"] == "CHAT"
    assert route("do you know who you are?")["action"] == "CHAT"


def test_reasoning_modes_request_not_hijacked_by_depth_guard():
    assert not is_identity_depth_followup("explain all your reasoning modes in depth")
    r = route("explain all your reasoning modes")
    assert r["action"] == "EXPLAIN_ALL_REASONING_MODES"
