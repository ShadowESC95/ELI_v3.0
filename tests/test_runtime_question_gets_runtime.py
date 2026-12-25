"""Locks on "what is your context window?" being answered with the number.

Live at 2.2.0, running a 30B model with 8 of 99 layers on GPU:

    user> What is your current context window? You should have a reasonably
          high context window, no?
    ELI > Cognition runtime: /…/engine.py
          Memory module: /…/memory.py
          - gguf: lines [67, 69, 1712, 3775, …]      <- 60 grep line numbers
          - active_db: capability_proposals(0), conversation_turns(672), …
    user> What is your current context window?
    ELI > The provided evidence does not specify the current context window size.

It did not — and n_ctx was 12192, written to runtime_snapshot.json at startup
and printed six times in the same log. EXPLAIN_COGNITION_RUNTIME, the action
named for the runtime, described the ARCHITECTURE: module paths, grep hits and
SQLite table counts, with no field anywhere for the inference parameters.

The router had already worked it out — it routed with
``diagnostic_focus: "inference_runtime"`` — and both evidence producers ignored
that argument and returned the same text for every question.

Requested and effective are both reported because their divergence is usually
the real answer: that session asked for 99 GPU layers and got 8, which is why
single replies took 136 seconds.
"""
import pytest

from eli.runtime import runtime_snapshot as rs

SNAPSHOT = {
    "provider": "gguf",
    "model_name": "NVIDIA-Nemotron-3-Nano-Omni-30B-A3B-Reasoning-UD-Q4_K_XL.gguf",
    "n_ctx": 12192, "n_gpu_layers": 8, "n_batch": 128, "load_mode": "GPU",
    "requested": {"n_ctx": 12192, "n_gpu_layers": 99, "n_threads": 10, "n_batch": 128},
    "effective": {"n_ctx": 12192, "n_gpu_layers": 8, "n_threads": 10, "n_batch": 128},
}


@pytest.fixture
def saved(tmp_path, monkeypatch):
    """The lines of a snapshot written where the load writes it."""
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path))

    def _lines(snap):
        rs.save_snapshot(snap)
        return rs.inference_runtime_lines()
    return _lines


@pytest.fixture
def live_snapshot(saved):
    return saved(dict(SNAPSHOT))


def test_the_context_window_is_in_the_evidence(live_snapshot):
    assert "12192" in live_snapshot


def test_the_model_is_named(live_snapshot):
    assert "Nemotron" in live_snapshot


def test_requested_and_effective_gpu_layers_are_both_shown(live_snapshot):
    """8 of a requested 99 is the reason a reply took over two minutes. Showing
    only the effective number hides the cause; only the requested one lies."""
    assert "8" in live_snapshot and "99" in live_snapshot


def test_a_divergence_is_explained_not_just_printed(live_snapshot):
    assert "CPU" in live_snapshot, "the reason the missing layers cost time is not stated"


def test_no_divergence_means_no_noise(saved):
    """When requested == effective there is nothing to explain."""
    assert "requested" not in saved(dict(SNAPSHOT, requested=dict(SNAPSHOT["effective"])))


def test_the_executor_report_leads_with_the_runtime(live_snapshot):
    from eli.execution.executor_enhanced import _explain_cognition_runtime_report, _format_cognition_runtime
    out = _format_cognition_runtime(_explain_cognition_runtime_report())
    assert "12192" in out
    assert out.index("12192") < out.index("Cognition runtime:")


def test_an_inference_question_is_answered_with_the_numbers(live_snapshot):
    from eli.execution.executor_enhanced import _explain_cognition_runtime_report, _format_cognition_runtime
    args = {"diagnostic_focus": "inference_runtime", "question": "what is your context window?"}
    out = _format_cognition_runtime(_explain_cognition_runtime_report(args), args)
    assert "12192" in out and "Nemotron" in out


def test_a_missing_or_broken_snapshot_says_unknown(saved):
    assert "- context window (n_ctx): unknown" in rs.inference_runtime_lines(), "nothing loaded yet"
    rs.snapshot_path().write_text("{not json", encoding="utf-8")
    assert "- context window (n_ctx): unknown" in rs.inference_runtime_lines()


MOE_SNAPSHOT = dict(
    SNAPSHOT, n_gpu_layers=53, moe_expert_offload=True, moe_resident_gb=2.39, moe_experts_gb=21.54,
    requested={"n_ctx": 12192, "n_gpu_layers": 52, "n_threads": 10, "n_batch": 128},
    effective={"n_ctx": 12192, "n_gpu_layers": 53, "n_threads": 10, "n_batch": 128},
)


def test_moe_explanation_names_ram_and_cpu_not_the_rest_run_on_cpu(saved):
    out = saved(dict(MOE_SNAPSHOT))
    assert "the rest run on CPU" not in out, "there is no 'rest' — MoE raised the count, it did not reduce it"
    assert "mixture-of-experts" in out
    assert "21.54GB" in out and "system RAM" in out and "CPU" in out


def test_the_runtime_lines_say_why_the_load_is_what_it_is(saved):
    """The plan's notes are the causes: a context past the trained length, nothing fitting the free memory."""
    out = saved({**SNAPSHOT, "loaded": True, "moe_expert_offload": True, "moe_experts_in_ram_layers": 25,
                 "load_plan": {"notes": ["asked ctx=43000 is past the 4096 tokens the model was trained on: "
                                         "it loads at 4096"]}})
    assert "the expert weights of the first 25 layers" in out
    assert "asked ctx=43000 is past the 4096 tokens the model was trained on" in out


def test_a_window_rounded_up_is_not_called_reduced(saved):
    """Asked for 14000, llama.cpp gave 14080 and the report said "reduced to fit VRAM"."""
    out = saved({"model_name": "m.gguf", "provider": "gguf",
                 "requested": {"n_ctx": 14000}, "effective": {"n_ctx": 14080, "n_gpu_layers": 9}})
    assert "14080" in out and "rounded up" in out and "reduced" not in out


def test_the_model_in_the_snapshot_is_its_file_name_on_every_os(saved):
    saved({"model_path": "C:\\Models\\m.gguf", "loaded": True})
    assert rs.snapshot_model() == ("m.gguf", True)
    saved({"model_path": "unknown"})
    assert rs.snapshot_model() == ("", False)
