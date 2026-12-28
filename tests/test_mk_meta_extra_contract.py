from __future__ import annotations

import pytest


def test_mk_accepts_meta_extra_and_merges_into_meta():
    from eli.execution.routing._helpers import _mk

    out = _mk(
        "CHAT",
        {"message": "hi"},
        0.92,
        matched_by="chat.example",
        meta_extra={"response_contract": "nonquick_continuity_diagnostic",
                    "requires_plan": True},
    )

    assert out["action"] == "CHAT"
    assert out["meta"]["matched_by"] == "chat.example"
    assert out["meta"]["response_contract"] == "nonquick_continuity_diagnostic"
    assert out["meta"]["requires_plan"] is True


def test_named_parameters_win_over_meta_extra():
    """meta_extra must not let a caller quietly redefine the audited fields."""
    from eli.execution.routing._helpers import _mk

    out = _mk("CHAT", {}, 0.5, matched_by="real.source",
              meta_extra={"matched_by": "spoofed"})

    assert out["meta"]["matched_by"] == "real.source"


@pytest.mark.parametrize("text", ["why are you giving me short answers", "why do you talk like that", "so why did you say that"])
def test_why_eli_does_something_is_talk(text):
    """No model is asked to guess an action for it."""
    from eli.execution.router_enhanced import route

    out = route(text)
    assert out["action"] == "CHAT" and out["confidence"] > 0.8, out
