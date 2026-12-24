"""GGUF runtime report and preflight — portable, model-agnostic."""
from pathlib import Path

import pytest

from eli.cognition import model_load_diagnostics as mld
from eli.runtime import gguf_runtime_report as grr


def _language_model(p, arch):
    """A GGUF header of a language model: its architecture and a tokenizer (a file without one is no chat model)."""
    import struct
    kv = {"general.architecture": arch, "tokenizer.ggml.model": "gpt2"}
    with open(p, "wb") as f:
        f.write(b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", len(kv)))
        for k, v in kv.items():
            f.write(struct.pack("<Q", len(k)) + k.encode() + struct.pack("<I", 8) + struct.pack("<Q", len(v)) + v.encode())
    return p


def test_architecture_requires_modern_runtime_nemotron():
    assert mld.architecture_requires_modern_runtime("nemotron_h_moe") is True


def test_architecture_requires_modern_runtime_llama_legacy():
    assert mld.architecture_requires_modern_runtime("llama") is False
    assert mld.architecture_requires_modern_runtime("llama3") is False


def test_preflight_blocks_nemotron_on_old_runtime(monkeypatch, tmp_path):
    p = _language_model(tmp_path / "hybrid.gguf", "nemotron_h_moe")
    monkeypatch.setattr(mld, "installed_llama_version_tuple", lambda: (0, 3, 16))
    msg = mld.preflight_gguf_model(p)
    assert msg is not None
    assert "nemotron_h_moe" in msg
    assert "llama-cpp-python" in msg


def test_preflight_passes_on_modern_runtime(monkeypatch, tmp_path):
    p = _language_model(tmp_path / "hybrid.gguf", "nemotron_h_moe")
    monkeypatch.setattr(mld, "installed_llama_version_tuple", lambda: (0, 3, 35))
    assert mld.preflight_gguf_model(p) is None


def test_failure_log_report_mentions_executor_table(monkeypatch):
    monkeypatch.setattr(grr, "query_executor_failures", lambda limit=50: [])
    txt = grr.format_failure_log_report(limit=5)
    assert "agent.sqlite3" in txt
    assert "failures table" in txt
    assert "empty response after retry" in txt


def test_gguf_diagnostics_report_includes_runtime_version(monkeypatch):
    monkeypatch.setattr(mld, "installed_llama_version", lambda: "0.3.16")
    monkeypatch.setattr(mld, "installed_llama_version_tuple", lambda: (0, 3, 16))
    monkeypatch.setattr(mld, "gpu_pack_is_too_old", lambda: False)
    monkeypatch.setattr(
        "eli.runtime.deterministic_grounding_gate._inference_runtime_lines",
        lambda: "Inference runtime (live):",
    )
    txt = grr.format_gguf_diagnostics_report(question="nemotron")
    assert "llama-cpp-python: 0.3.16" in txt
    assert "unknown model architecture" in txt.lower() or "Common GGUF" in txt
    # The remedy is ELI's own build, never PyPI's: "pip install -U 'llama-cpp-python>=0.3.30'" took
    # upstream's newest release, whose bindings the pin corrects and for which no GPU pack exists.
    assert "pip install" not in txt and "llama-cpp-python>=" not in txt
    assert "scripts/eli_env.py llama" in txt


def test_a_window_rounded_up_is_not_called_reduced(monkeypatch):
    """Asked for 14000, llama.cpp gave 14080 and the report said "reduced to fit VRAM"."""
    from eli.runtime import deterministic_grounding_gate as g
    monkeypatch.setattr(g, "_runtime_snapshot", lambda: {
        "model_name": "m.gguf", "provider": "gguf",
        "requested": {"n_ctx": 14000}, "effective": {"n_ctx": 14080, "n_gpu_layers": 9}})
    out = g._inference_runtime_lines()
    assert "14080" in out and "rounded up" in out and "reduced" not in out


# ── every model file, checked ────────────────────────────────────────────────────────────────────────────────

def _gguf_file(p, kv):
    """A GGUF header holding `kv` (strings), no tensors."""
    import struct
    with open(p, "wb") as f:
        f.write(b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", 0) + struct.pack("<Q", len(kv)))
        for k, v in kv.items():
            f.write(struct.pack("<Q", len(k)) + k.encode() + struct.pack("<I", 8) + struct.pack("<Q", len(v)) + v.encode())
    return p


def test_every_model_file_in_the_folders_is_found_once(tmp_path):
    chat = {"general.architecture": "newlm", "tokenizer.ggml.model": "gpt2"}
    _gguf_file(tmp_path / "a.gguf", chat)
    (tmp_path / "sub").mkdir()
    _gguf_file(tmp_path / "sub" / "b.gguf", chat)
    _gguf_file(tmp_path / "m-00001-of-00002.gguf", chat)
    _gguf_file(tmp_path / "m-00002-of-00002.gguf", {})
    names = [p.name for p in grr.model_files([tmp_path, tmp_path / "sub"])]
    assert sorted(names) == ["a.gguf", "b.gguf", "m-00001-of-00002.gguf"]


def test_a_model_file_is_profiled_by_what_it_is_and_whether_it_opens(tmp_path, monkeypatch):
    monkeypatch.setattr(mld, "cannot_run", lambda p: "")
    chat = grr.model_profile(_gguf_file(tmp_path / "talk.gguf", {"general.architecture": "newlm",
                                                                 "tokenizer.ggml.model": "gpt2"}))
    assert chat["kind"] == "chat model" and chat["opens"] and not chat["why_not"]
    video = grr.model_profile(_gguf_file(tmp_path / "v.gguf", {
        "general.architecture": "newvid", "config": '{"transformer": {"_class_name": "XTransformer3DModel"}}'}))
    assert video["kind"].startswith("a video model") and not video["opens"] and "v.gguf" in video["why_not"]
    monkeypatch.setattr(mld, "cannot_run", lambda p: "talk.gguf (architecture 'newlm') cannot run on this ELI")
    assert grr.model_profile(tmp_path / "talk.gguf")["opens"] is False


class _Model:
    """ELI's call layer over a model that answers with `replies`, one per turn, in pieces."""

    def __init__(self, replies):
        self.replies, self.loaded, self.asked = list(replies), False, []
        self._llm = type("L", (), {"tokenize": lambda _s, b, add_bos=False: b.split()})()

    def load_request(self, path, **kw):
        return {"path": str(path)}

    def load_model(self, force_reload=False, request=None):
        self.loaded = True

    def unload_model(self):
        self.loaded = False

    def get_live_runtime_override(self):
        return {"model_path": "talk.gguf", "n_ctx": 8192, "n_gpu_layers": 32, "plan": ["a list is left out"]}

    def generate(self, messages=None, system="", max_tokens=0, temperature=0.0, stream=False):
        self.asked.append(messages)
        reply = self.replies.pop(0)
        return iter([{"response": w + " "} for w in reply.split()])


@pytest.mark.parametrize("replies,works,problem", [
    (["Hello there, nice to meet you.", "42", "84"], True, None),
    (["END OF THINKING", "42", "84"], False, "turn 1: the reply was empty"),
    (["Hello!", "<think>adding</think> 42", "84"], False, "markers"),
    (["Hello!", "43", "86"], False, "turn 2: asked for 42"),
])
def test_a_model_is_run_through_elis_own_calls_and_judged_as_a_reply_is(tmp_path, monkeypatch, replies, works, problem):
    from eli.cognition import gguf_inference as gi
    model = _Model(replies)
    for name in ("load_request", "load_model", "unload_model", "get_live_runtime_override", "generate"):
        monkeypatch.setattr(gi, name, getattr(model, name))
    monkeypatch.setattr(gi, "_llm", model._llm)
    monkeypatch.setattr(mld, "cannot_run", lambda p: "")
    monkeypatch.setattr(grr, "_free_memory", lambda: {"gpus_free_mb": {"0": 8000}, "ram_free_mb": 16000})
    out = grr.run_model(_gguf_file(tmp_path / "talk.gguf", {"general.architecture": "newlm",
                                                           "tokenizer.ggml.model": "gpt2"}))
    assert out["loaded"] and out["works"] is works and not model.loaded, out["problems"]
    assert len(out["turns"]) == 3 and out["placement"] == {"model_path": "talk.gguf", "n_ctx": 8192, "n_gpu_layers": 32}
    # the last turn is asked with the conversation before it, as ELI carries one
    assert len(model.asked[-1]) == 5 and model.asked[-1][-1]["content"].startswith("And that number doubled")
    if problem:
        assert any(problem in p for p in out["problems"]), out["problems"]


def test_the_check_prints_one_json_line_per_model(tmp_path, monkeypatch, capsys):
    import json
    monkeypatch.setattr(mld, "cannot_run", lambda p: "")
    _gguf_file(tmp_path / "talk.gguf", {"general.architecture": "newlm", "tokenizer.ggml.model": "gpt2"})
    _gguf_file(tmp_path / "pic.gguf", {"general.architecture": "newimg"})
    assert grr._main([str(tmp_path), "--only", "talk"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [r["model"] for r in rows] == ["talk.gguf"] and rows[0]["opens"]


def test_a_conversation_given_as_messages_asks_its_last_message_with_the_rest_laid_out_before_it():
    """The model check talks through a list of messages, as an API caller does. Every turn was joined into one message,
    ELI's own replies marked "ELI said previously", and a small model answered the first line, not the question
    asked. The last user message is the one to answer; the earlier turns are laid out as ELI's chat path lays them."""
    from eli.cognition.gguf_inference import _eli_normalize_prompt
    system, prompt = _eli_normalize_prompt(messages=[
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "What is 17 plus 25?"},
        {"role": "assistant", "content": "42"},
        {"role": "user", "content": "And that number doubled?"},
    ])
    assert system == "Be brief."
    head, _, asked = prompt.rpartition("\n\nUser: ")
    assert asked == "And that number doubled?"
    assert head.startswith("[Recent conversation") and "User: What is 17 plus 25?" in head and "ELI: 42" in head
    assert _eli_normalize_prompt(messages=[{"role": "user", "content": "Hello there"}]) == ("", "Hello there")
