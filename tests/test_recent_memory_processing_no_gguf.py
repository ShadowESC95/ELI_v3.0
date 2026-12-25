from __future__ import annotations

import pytest


PROMPT = "What memories have you been processing lately?"


def _kept(tmp_path, monkeypatch):
    """What the person and the world gave ELI, beside ELI's own guesses, reflections and bookkeeping."""
    import sqlite3
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.core.paths import user_db_path
    from eli.memory.memory import Memory
    mem = Memory(db_path=user_db_path())
    mem.store_memory("The allotment gate code changed to the one on the shed door.", source="user")
    mem.store_memory("They probably keep bees at the allotment.", source="assistant")
    mem.store_memory("Reflection: I answered twelve questions about the allotment today.", kind="reflection",
                     source="eli_reflection")
    mem.add_observation(category="system", observation="Proactive daemon started", source="system")
    mem.add_observation(category="behavior_pattern", observation="Asks about the allotment on Saturday mornings.",
                        source="habit_detector")
    with sqlite3.connect(user_db_path()) as con:
        assert con.execute("SELECT COUNT(*) FROM memories").fetchone()[0] == 3


def test_what_eli_kept_for_itself_is_not_shown_as_memory_it_processed(tmp_path, monkeypatch):
    """The answer lists what the person and the world gave ELI, never ELI's own guesses, reflections or
    bookkeeping, by the one rule every reader uses (eli/core/self_provenance)."""
    from eli.execution.executor_enhanced import execute
    _kept(tmp_path, monkeypatch)
    said = execute("MEMORY_STATUS", {"memory_scope": "recent_processing", "question": PROMPT})["content"]
    assert "gate code changed" in said and "Saturday mornings" in said
    for kept_for_itself in ("keep bees", "twelve questions", "Proactive daemon started"):
        assert kept_for_itself not in said, kept_for_itself
    assert "- long-term memory rows: 3" in said


@pytest.mark.parametrize("mode", ("quick", "chain_of_thought", "self_consistency"))
def test_the_question_gets_what_was_kept_in_every_mode(tmp_path, monkeypatch, mode):
    """With no model to word it, as here, the answer is the report itself, without the instructions meant for the
    model."""
    from eli.kernel.engine import CognitiveEngine
    _kept(tmp_path, monkeypatch)
    out = CognitiveEngine(auto_init_gguf=False).process(PROMPT, reasoning_mode=mode)
    said = str(out.get("content") or "")
    assert out.get("action") == "MEMORY_STATUS" and out.get("ok") is True
    assert "gate code changed" in said and "keep bees" not in said
    assert "should not claim" not in said


def test_rows_that_only_repeat_the_question_do_not_hide_older_ones(tmp_path, monkeypatch):
    """The newest rows were taken first and the ones repeating the question dropped after, so a question asked
    a few times left nothing of what was learned before it."""
    from eli.core.paths import user_db_path
    from eli.execution.executor_enhanced import execute
    from eli.memory.memory import Memory
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    mem = Memory(db_path=user_db_path())
    mem.log_learning_event("turn", input_text="Where is the allotment gate code kept?",
                           output_text="On the shed door.", timestamp=1000.0)
    for n, asked in enumerate(("this morning", "at lunch", "after tea", "this evening", "just now")):
        mem.log_learning_event("turn", input_text=PROMPT, output_text=f"Asked {asked}.", timestamp=2000.0 + n)
    said = execute("MEMORY_STATUS", {"memory_scope": "recent_processing", "question": PROMPT})["content"]
    assert "On the shed door" in said and "Asked " not in said
