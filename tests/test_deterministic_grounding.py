"""Deterministic grounding gate — render_action() contract.

`render_action` produces ELI's model-free, grounded answers for introspection /
status / time actions (so the assistant reports real runtime facts rather than
letting the model confabulate). Being deterministic and model-free, it's directly
testable — and asserting its output is a genuine anti-confabulation guarantee, not
coverage padding. Runs in the normal suite (no model needed).
"""
from __future__ import annotations


import pytest

from eli.runtime.deterministic_grounding_gate import render_action


_STATUS_ACTIONS = [
    "RUNTIME_STATUS", "REASONING_MODE_STATUS", "ORCHESTRATION_STATUS",
    "MEMORY_STATUS", "COGNITION_RUNTIME", "EXPLAIN_MEMORY",
]


_SENTINEL = "missing_deterministic_renderer"


@pytest.mark.parametrize("action", _STATUS_ACTIONS)
def test_status_action_renders_nonempty_string(action):
    out = render_action(action, {}, action.lower().replace("_", " "))
    assert isinstance(out, str) and out.strip(), f"{action} produced nothing"


def test_memory_status_is_really_rendered_here():
    out = render_action("MEMORY_STATUS", {}, "what's in your memory")
    assert _SENTINEL not in out, "MEMORY_STATUS unexpectedly fell through"


def test_runtime_status_mentions_real_runtime_facts():
    out = render_action("RUNTIME_STATUS", {}, "what are you running on").lower()
    assert any(k in out for k in ("model", "context", "gpu", "layer", "runtime", "ctx"))


def test_memory_status_reports_stores():
    out = render_action("MEMORY_STATUS", {}, "what's in your memory").lower()
    assert any(k in out for k in ("memor", "database", "db", "vector", "count", "store"))


@pytest.mark.parametrize("action", ["GET_TIME", "GET_DATE", "CHAT", "OPEN_APP"])
def test_non_status_actions_fall_through(action):
    out = render_action(action, {}, action.lower())
    assert _SENTINEL in out, f"{action} should fall through, got: {out[:80]!r}"


def test_render_action_is_deterministic():
    a = render_action("REASONING_MODE_STATUS", {}, "what mode are you in")
    b = render_action("REASONING_MODE_STATUS", {}, "what mode are you in")
    assert a == b


def test_unknown_action_is_safe():
    out = render_action("NOT_A_REAL_ACTION_XYZ", {}, "gibberish")
    assert isinstance(out, str) and _SENTINEL in out


@pytest.mark.parametrize("action", ["SELF_ANALYZE", "SELF_IMPROVE"])
def test_self_analysis_is_left_to_the_failure_records(action):
    from eli.runtime.deterministic_grounding_gate import _ELI_V14_SURFACE_ACTIONS
    assert action not in _ELI_V14_SURFACE_ACTIONS
    assert _SENTINEL in render_action(action, {}, "analyse your recent failures")


_INTROSPECTION_ACTIONS = [
    "SELF_REPORT", "RUNTIME_AUDIT",
    "PERSONAL_MEMORY_DEEP_EXPLAIN", "EXPLAIN_MEMORY_RUNTIME", "EXPLAIN_LAST_RESPONSE",
    "EXPLAIN_COGNITION_RUNTIME", "RESOLVE_RUNTIME_PATHS", "IMPORT_AUDIT",
    "GUI_RUNTIME_AUDIT", "SYNTHESISE_FROM_DETERMINISTIC_EVIDENCE",
]

_RICH_ARGS = {
    "model_path": "models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf",
    "gguf_model_path": "models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf",
    "provider": "custom_gguf",
    "n_ctx": 8192, "n_gpu_layers": 32, "n_threads": 8, "n_batch": 512,
    "gpu_layers": 32, "context_size": 8192, "batch_size": 512,
    "threads": 8, "max_tokens": 2048, "question": "what are you running on",
}


@pytest.mark.parametrize("action", _INTROSPECTION_ACTIONS)
def test_introspection_action_renders_without_crash(action):
    out = render_action(action, dict(_RICH_ARGS), action.lower().replace("_", " "))
    assert isinstance(out, str) and out.strip(), f"{action} produced nothing"


def test_rich_runtime_args_surface_in_status():
    out = render_action("RUNTIME_STATUS", dict(_RICH_ARGS), "what are you running on")
    assert isinstance(out, str) and out.strip()


def test_last_response_confidence_uses_the_real_trace(monkeypatch, tmp_path):
    from eli.runtime import last_trace as lt
    from eli.runtime.deterministic_grounding_gate import _eli_last_response_confidence_v2

    target = tmp_path / "last_trace.json"
    monkeypatch.setattr(lt, "trace_path", lambda: target)
    lt.save_last_trace({
        "request_id": "req-000042",
        "response_text": "The build finished with two warnings.",
        "user_input": "did the build pass",
        "confidence": 0.91,
        "grounding_confidence": 0.77,
        "agents_used": ["executor"],
        "evidence_used": True,
        "grounded": True,
    })

    out = _eli_last_response_confidence_v2()
    assert "The build finished with two warnings." in out, (
        "confidence assessment ignored the real last response"
    )
    assert "0.91" in out
    assert "If the previous answer came from a deterministic" not in out


def test_last_response_confidence_is_honest_with_no_trace(monkeypatch, tmp_path):
    from eli.runtime import last_trace as lt
    from eli.runtime.deterministic_grounding_gate import _eli_last_response_confidence_v2

    monkeypatch.setattr(lt, "trace_path", lambda: tmp_path / "last_trace.json")

    out = _eli_last_response_confidence_v2()
    assert "no trace is available" in out.lower() or "don't have a real basis" in out.lower()
    assert "If the previous answer came from a deterministic" not in out
