"""Asking ELI's opinion on a pasted passage is not asking for a row count.

The count shortcut tested for its trigger words with plain substring matching, and "count" lives inside
"encountered" while "total" lives inside "totally". So a paragraph containing both "memory" and
"encountered", handed to ELI with "what do you think of this?", was classified as "how many memories do
you have?" and answered with a database row count. It fired three times on the same paste before the
user gave up, and ELI then claimed it could not see the text at all.

The count answer now follows the router (kernel/engine: the report shortcuts answer the routed action),
so these hold of the router's reading.
"""
from __future__ import annotations

import pytest

from eli.execution.router_enhanced import route


def is_count_q(text):
    r = route(text) or {}
    return r.get("action") == "MEMORY_STATUS" and (r.get("args") or {}).get("memory_scope") == "count_only"


PASTED = (
    "what do you think of this? Other local projects might have a few of these "
    "pieces, but nothing I've encountered integrates them into a cohesive, "
    "always-on personality like Eli does, or even my own memory features."
)


@pytest.mark.parametrize("q", [
    "how many memories do you have",
    "what is the total number of memories",
    "how many memory rows are there",
    "give me a count of your memories",
])
def test_real_count_questions_still_route(q):
    assert is_count_q(q), q


@pytest.mark.parametrize("q", [
    PASTED,
    "i totally forgot what memory feels like",
    "nothing i have encountered stresses my memory like this",
    "your opinion on my memory system?",
    "what's your take on the memory design?",
    "thoughts on how memory should work?",
])
def test_these_are_not_count_questions(q):
    assert not is_count_q(q), q


def test_substring_collisions_specifically():
    """The two words that caused it. Keep them pinned."""
    assert not is_count_q("i encountered a memory leak")
    assert not is_count_q("memory is totally fine")


def test_asking_for_an_opinion_wins_over_the_keywords():
    """Even a sentence that genuinely contains both trigger words is a request
    for a view when it is framed as one."""
    assert not is_count_q("what do you think of the total memory count")
