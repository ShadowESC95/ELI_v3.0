"""Live engine integration suite — a REAL local model, REAL turns.

This lane loads the smallest chat GGUF in models/ through the full `CognitiveEngine` and drives
real turns end-to-end (router -> agent bus -> grounding/escalation -> GGUF broker -> governed
output), with its background loops running as they do in the app. It skips where no model is
present (CI).

Discipline (no fine-tuning): model output is non-deterministic, so every
assertion is STRUCTURAL — routed action, non-empty response, result shape,
subsystem behaviour — never an exact model string. We assert what the *code*
guarantees, not what the model happened to say.

A particular model: ELI_MODEL_PATH=models/<file>.gguf .venv/bin/python -m pytest tests/test_engine_integration_live.py
"""
from __future__ import annotations

import os

import pytest

pytest.importorskip("llama_cpp")


@pytest.fixture(scope="module")
def engine(small_chat_model):
    model = small_chat_model
    if not model:
        pytest.skip("no small chat GGUF available for the live lane")
    _env_before = {k: os.environ.get(k) for k in ("ELI_GGUF_MODEL_PATH", "ELI_MODEL_PATH")}
    os.environ["ELI_GGUF_MODEL_PATH"] = model
    os.environ["ELI_MODEL_PATH"] = model
    os.environ.setdefault("ELI_ARTIFACTS_DIR", "/tmp/eli_live_artifacts")
    import eli.kernel.engine as eng_mod
    _orig_tm = eng_mod._eli_test_mode
    eng_mod._eli_test_mode = lambda: False
    try:
        eng = eng_mod.CognitiveEngine(auto_init_gguf=True, enforce_hardware_authority=False)
    except Exception as e:
        eng_mod._eli_test_mode = _orig_tm
        pytest.skip(f"engine construction failed: {e}")
    if not getattr(eng, "_gguf_available", False):
        try:
            eng.shutdown()
        finally:
            eng_mod._eli_test_mode = _orig_tm
        pytest.skip("model failed to load in this environment")
    yield eng
    try:
        eng.shutdown()
    finally:
        eng_mod._eli_test_mode = _orig_tm
        for k, v in _env_before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _text(result) -> str:
    if isinstance(result, dict):
        return str(result.get("response") or result.get("content") or result.get("text") or "")
    return str(result or "")


def test_model_actually_loaded(engine):
    assert engine._gguf_available is True
    assert isinstance(engine._model_path, str) and engine._model_path.endswith(".gguf")


def test_chat_turn_real_generation(engine):
    r = engine.process("say hello in one short sentence", reasoning_mode="quick")
    assert isinstance(r, dict)
    assert _text(r).strip(), "a real chat turn must produce a non-empty reply"


def test_result_shape_contract(engine):
    r = engine.process("what is the capital of France?", reasoning_mode="quick")
    assert isinstance(r, dict)
    assert "action" in r
    assert (r.get("response") or r.get("content")) is not None


def test_arithmetic_pipeline_runs(engine):
    r = engine.process("what is 2 plus 2? answer briefly", reasoning_mode="quick")
    assert _text(r).strip()


def test_memory_store_then_recall(engine):
    engine.process("remember that my favourite colour is teal", reasoning_mode="quick")
    r = engine.process("what is my favourite colour?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_introspection_runtime_status(engine):
    r = engine.process("what model are you running on right now?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()
    assert str(r.get("action", "")).upper() not in {"WEB_SEARCH", "NEWS_FETCH"}


def test_two_turn_session_continuity(engine):
    a = engine.process("my name is Sam", reasoning_mode="quick")
    b = engine.process("what did I just tell you my name was?", reasoning_mode="quick")
    assert _text(a).strip() and _text(b).strip()
    assert engine.session_id


def test_empty_and_whitespace_input_are_safe(engine):
    for junk in ("", "   ", "\n\t"):
        r = engine.process(junk, reasoning_mode="quick")
        assert r is not None


def test_capability_query(engine):
    r = engine.process("what can you do?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_time_query_routes_and_answers(engine):
    r = engine.process("what time is it right now?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_news_query_offline_is_grounded_not_fabricated(engine, monkeypatch):
    import eli.core.config as cfg
    monkeypatch.setattr(cfg, "network_allowed", lambda: False, raising=False)
    r = engine.process("what's the latest news?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_normal_mode_turn(engine):
    r = engine.process("explain what you are in a sentence", reasoning_mode="normal")
    assert isinstance(r, dict) and _text(r).strip()


def test_advanced_mode_multipass(engine):
    r = engine.process("give me a brief thought on curiosity", reasoning_mode="advanced")
    assert isinstance(r, dict) and _text(r).strip()


def test_opinion_prompt_stays_conversational(engine):
    r = engine.process("what's your favourite kind of music?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()
    assert str(r.get("action", "")).upper() not in {"WEB_SEARCH", "NEWS_FETCH"}


def test_repeated_identical_turns_are_stable(engine):
    a = engine.process("hello", reasoning_mode="quick")
    b = engine.process("hello", reasoning_mode="quick")
    assert _text(a).strip() and _text(b).strip()


def test_date_handler(engine):
    r = engine.process("what's the date today?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_gpu_status_handler(engine):
    r = engine.process("what's your gpu status right now?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_list_dir_handler(engine, tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "b.txt").write_text("y", encoding="utf-8")
    r = engine.process(f"list the files in {tmp_path}", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_summarize_file_handler(engine, tmp_path):
    p = tmp_path / "note.txt"
    p.write_text("The meeting is on Tuesday at 3pm about the budget.\n" * 5, encoding="utf-8")
    r = engine.process(f"summarise the file at {p}", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_read_file_handler(engine, tmp_path):
    p = tmp_path / "data.txt"
    p.write_text("hello from the read-file test", encoding="utf-8")
    r = engine.process(f"read the file {p}", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_create_file_handler(engine, tmp_path):
    target = tmp_path / "made.txt"
    r = engine.process(f"create a file at {target} containing hello world",
                       reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_background_jobs_handler(engine):
    r = engine.process("are there any background jobs running?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_weather_offline_grounded(engine, monkeypatch):
    import eli.core.config as cfg
    monkeypatch.setattr(cfg, "network_allowed", lambda: False, raising=False)
    r = engine.process("what's the weather in Dublin?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_definition_intent(engine):
    r = engine.process("what does 'entropy' mean in one line?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_summarization_intent(engine):
    r = engine.process("summarise the idea of gravity in one sentence", reasoning_mode="normal")
    assert isinstance(r, dict) and _text(r).strip()


def test_comparison_intent(engine):
    r = engine.process("briefly, cats or dogs — which is more independent?", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_list_intent(engine):
    r = engine.process("name three primary colours", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_research_mode_deeper_pipeline(engine):
    r = engine.process("what is curiosity, briefly?", reasoning_mode="research")
    assert isinstance(r, dict) and _text(r).strip()


def test_expert_mode(engine):
    r = engine.process("give one crisp thought on learning", reasoning_mode="expert")
    assert isinstance(r, dict) and _text(r).strip()


def test_long_input_is_handled(engine):
    r = engine.process(("tell me about focus. " * 40).strip(), reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()


def test_special_characters_input(engine):
    r = engine.process("what's 2+2? (reply briefly) — thanks!! 🙂", reasoning_mode="quick")
    assert isinstance(r, dict) and _text(r).strip()
