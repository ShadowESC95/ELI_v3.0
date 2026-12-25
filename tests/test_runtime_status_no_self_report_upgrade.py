"""A question about what ELI is running on is RUNTIME_STATUS in every reasoning mode, never SELF_REPORT. The report
is put in words in every mode; with no model to load, as here, quick mode asked "What missing detail should I use to
ground the answer (0.41/0.54)?" when nothing was missing, and now the answer is the report itself."""
from __future__ import annotations

import pytest

from eli.kernel.engine import CognitiveEngine

RUNTIME_QUERY = (
    "Who are you and what are you actually running on right now — "
    "model, context size, GPU layers, everything."
)
MODES = ("quick", "chain_of_thought", "self_consistency", "tree_of_thoughts", "constitutional_ai")


@pytest.fixture(scope="module")
def answers():
    """One engine, the same question once in each mode."""
    eng = CognitiveEngine(auto_init_gguf=False)
    return {mode: eng.process(RUNTIME_QUERY, reasoning_mode=mode) for mode in MODES}


@pytest.mark.parametrize("mode", MODES)
def test_the_runtime_question_is_answered_by_the_runtime_report_in_every_mode(answers, mode):
    out = answers[mode]
    text = str(out.get("content") or "")
    assert out.get("action") == "RUNTIME_STATUS"
    assert (out.get("meta") or {}).get("response_mode") == "direct_tool_result"
    assert "- context_size:" in text and "- gpu_layers:" in text
    assert "missing detail" not in text
