"""Screen analysis + local UI grounding."""
from __future__ import annotations

import pytest

from eli.perception.screen_analysis import (
    analysis_depth_from_text,
    asks_one_thing,
    build_screen_analysis_prompt,
    wants_prior_screen_recall,
    wants_research_link,
)


def test_depth_from_in_depth_phrase():
    assert analysis_depth_from_text("analyze my screen in depth") == "deep"
    assert analysis_depth_from_text("exactly what is on my screen") == "deep"


def test_research_and_memory_intent():
    assert wants_research_link("how does this relate to my research")
    assert wants_prior_screen_recall("do you remember seeing this before")


def test_build_prompt_includes_user_question():
    p = build_screen_analysis_prompt("what app is open?", depth="standard")
    assert "what app is open?" in p


@pytest.mark.parametrize("asked, one", [
    ("which app is on my display?", True), ("what does the error on my screen say", True), ("how many tabs are on the screen", True), ("is spotify on my screen", True),
    ("what's on my screen", False), ("read my screen", False), ("tell me what is on it", False), ("can you see this", False), ("what do you see", False),
    ("exactly what is on my screen", False), ("", False)])
def test_one_question_is_asked_on_its_own_and_the_whole_screen_is_described(asked, one):
    assert asks_one_thing(asked) is one
    assert ("ONLY what is actually visible" in build_screen_analysis_prompt(asked, depth="standard")) is one


def test_ui_ground_local_only_by_default(monkeypatch):
    import eli.perception.ui_ground as ug
    monkeypatch.setattr(ug, "_setting", lambda k, d="": d)
    assert ug.configured_precision_backend() == ""
    assert ug.configured_agent_backend() == ""
