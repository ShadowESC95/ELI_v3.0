"""Integration tests — live-path wiring for voice, memory audit, observability."""
from __future__ import annotations

from eli.execution.router_enhanced import route


def test_router_memory_audit_belief_question():
    r = route("why did you think I am a developer")
    assert str(r.get("action") or "").upper() == "MEMORY_AUDIT"
    assert r.get("args", {}).get("query")
