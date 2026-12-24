from __future__ import annotations

from eli.kernel.engine import CognitiveEngine


PROMPT = "What memories have you been processing lately?"


def _assert_recent_memory_result(out, *, quick: bool):
    assert isinstance(out, dict)
    assert out.get("action") == "MEMORY_STATUS"
    assert isinstance(out.get("content"), str)
    assert out.get("content")

    report = out.get("report") or {}
    assert report.get("gguf_used") in {False, None}
    if report.get("process_override") is not None:
        assert report.get("process_override") in {
            "recent_memory_processing_primary_middleware_v4",
            "recent_memory_processing_primary_middleware_v5",
        }

    if quick:
        assert out.get("ok") is True
        assert out.get("evidence_source") in {
            "recent_memory_processing_quick_direct_clean_v3",
            "recent_memory_processing_quick_direct_clean_v5",
        }
        assert report.get("quick_direct_allowed") is True
    else:
        assert out.get("evidence_source") in {
            "recent_memory_processing_nonquick_grounded_no_gguf_v4",
            "recent_memory_processing_sqlite_clean_v2",
            "recent_memory_processing_grounded_no_gguf_v5",
        } or str(out.get("evidence_source") or "").startswith("recent_memory_processing_")
        assert report.get("quick_direct_allowed") is False
        if out.get("ok") is True:
            assert report.get("synthesis_validated") is True
        else:
            assert report.get("synthesis_validated") is False
            assert report.get("direct_telemetry_returned") is False


def test_recent_memory_processing_quick_no_gguf():
    eng = CognitiveEngine()
    out = eng.process(PROMPT, reasoning_mode="quick")
    _assert_recent_memory_result(out, quick=True)


def test_recent_memory_processing_nonquick_no_gguf():
    eng = CognitiveEngine()
    for mode in ("chain_of_thought", "self_consistency"):
        out = eng.process(PROMPT, reasoning_mode=mode)
        _assert_recent_memory_result(out, quick=False)


def test_what_eli_kept_for_itself_is_not_shown_as_memory_it_processed(tmp_path, monkeypatch):
    """The answer lists what the person and the world gave ELI, never ELI's own guesses, reflections or
    bookkeeping, by the one rule every reader uses (eli/core/self_provenance)."""
    import sqlite3
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.core.paths import user_db_path
    from eli.execution.executor_enhanced import execute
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

    said = execute("MEMORY_STATUS", {"memory_scope": "recent_processing", "question": PROMPT})["content"]
    assert "gate code changed" in said and "Saturday mornings" in said
    for kept_for_itself in ("keep bees", "twelve questions", "Proactive daemon started"):
        assert kept_for_itself not in said, kept_for_itself
    assert "- long-term memory rows: 3" in said
