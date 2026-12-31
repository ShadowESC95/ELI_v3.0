"""A heavily-retrieved turn (real memory found, big SITUATION BRIEF + CONVERSATION
HISTORY) could get its system prompt truncated to fit the model's context window —
and the truncation was a blind head/tail character slice, on the wrong assumption
(stated in its own old comment) that retrieved evidence sits at the tail. It doesn't:
_build_enhanced_system() puts it in the middle, between the persona head and the
closing RESPONSE DISCIPLINE boilerplate. On a big enough brief/history, the slice
could land past the evidence block on both ends and drop it entirely — the model then
truthfully (from what it was shown) denies having any relevant memory, even though
retrieval genuinely found some (11 in window, 36 turns, 4575 chars assembled, in the
incident that surfaced this).

Fix: keep the evidence block whole first; only shrink the persona/rules head and the
closing-rules tail around it, and only eat into the evidence itself as a last resort.
Wired into both _get_chat_response truncation sites (broker path and the no-broker
direct-GGUF path), which is the sole generation chokepoint for every non-quick
reasoning mode (chain_of_thought, tree_of_thoughts, constitutional_ai,
self_consistency) — quick mode uses a separate streaming path that was already
evidence-aware.
"""
from __future__ import annotations

import pytest

from eli.kernel.stages.generation import _truncate_system_prompt_preserving_evidence


def _make_enhanced_system(pre_brief_chars, brief_chars, evidence_chars, tail_chars):
    """Shaped like the real _build_enhanced_system() output: persona/rules head, then
    SITUATION BRIEF, then CONVERSATION HISTORY (the actual retrieved evidence), then
    closing RESPONSE DISCIPLINE boilerplate.
    """
    return (
        ("P" * pre_brief_chars)
        + "--- SITUATION BRIEF (synthesised from agents + memory) ---\n"
        + ("B" * brief_chars)
        + "\n--- END BRIEF ---\n\n"
        + "--- CONVERSATION HISTORY (use this to answer questions about past exchanges) ---\n"
        + "REAL_RETRIEVED_MEMORY_MARKER_" + ("M" * evidence_chars)
        + "\n--- END HISTORY ---\n\n"
        + ("T" * tail_chars)
    )


def test_truncation_never_drops_the_evidence_block_when_it_fits_the_budget():
    """The exact failure shape from the DeepSeek-R1 CoT log: a large SITUATION BRIEF
    (13080 chars) pushes the head far enough that a blind 50/50 head+tail char slice
    can land past the CONVERSATION HISTORY block entirely, dropping all retrieved
    memory while keeping only persona/rules boilerplate.
    """
    full = _make_enhanced_system(
        pre_brief_chars=3000, brief_chars=13080, evidence_chars=4575, tail_chars=9000,
    )
    budget = 25866

    old_head = int(budget * 0.5)
    old_tail = budget - old_head
    old_result = full[:old_head] + full[-old_tail:]
    assert "REAL_RETRIEVED_MEMORY_MARKER_" not in old_result, (
        "sanity check: this fixture shape is the one that reproduced the bug"
    )

    new_result = _truncate_system_prompt_preserving_evidence(full, budget)
    assert len(new_result) <= budget
    assert "REAL_RETRIEVED_MEMORY_MARKER_" in new_result


def test_truncation_falls_back_to_head_tail_when_no_evidence_markers_present():
    text = "X" * 50000
    out = _truncate_system_prompt_preserving_evidence(text, 1000)
    assert len(out) <= 1100
    assert out.startswith("X" * 100)
    assert out.endswith("X" * 100)


def test_truncation_is_a_noop_under_budget():
    text = "short prompt, well under budget"
    assert _truncate_system_prompt_preserving_evidence(text, 10000) == text


def _prompt(memories, brief=3000, persona=2000, rules=3000):
    return ("P" * persona + "--- SITUATION BRIEF (synthesised from agents + memory) ---\n" + "Private guidance. " * (brief // 18)
            + "\n--- END BRIEF ---\n\n--- CONVERSATION HISTORY (use this to answer questions about past exchanges) ---\n"
            + "Verified stored memories (what the record holds):\n" + "\n".join(memories)
            + "\n--- END HISTORY ---\n\n" + "T" * rules)


@pytest.mark.parametrize("budget", [4000, 5000, 8000])
def test_what_does_not_fit_costs_the_weakest_memories_and_never_the_best(budget):
    """The middle of the evidence was cut out, and the best-ranked memories stand first in a list that starts there."""
    memories = [f"  - memory number {n:02d} of what the person said about it [memory_id={n} status=verified]" for n in range(1, 25)]
    out = _truncate_system_prompt_preserving_evidence(_prompt(memories), budget)
    kept = [m for m in memories if m in out]
    assert len(out) <= budget + 100 and len(kept) >= 10
    assert kept == memories[:len(kept)], "in the order they were ranked, from the first on"
    assert out.index("--- END BRIEF ---") < out.index(memories[0]) < out.index("--- END HISTORY ---")


def test_a_brief_that_fits_beside_the_memories_stays_whole():
    memories = [f"  - memory number {n:02d}" for n in range(1, 9)]
    full = _prompt(memories, brief=360, persona=9000, rules=9000)
    out = _truncate_system_prompt_preserving_evidence(full, 6000)
    assert "Private guidance. " * 20 in out and all(m in out for m in memories) and len(out) <= 6100
