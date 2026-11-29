"""Every runtime-status surface must state when what loaded differs from what was
requested (layers 7 asked, 6 loaded), from one shared rule, runtime_load_facts()."""
from __future__ import annotations

import json

from eli.runtime.truth_report import format_runtime_truth, runtime_load_facts

# The exact shape the GUI's snapshot writer produces since 2.4.55: requested and
# effective are separate blocks, and there is no top-level "clamped" flag.
CLAMPED_SNAPSHOT = {
    "provider": "gguf",
    "model_name": "Qwen3.6-35B-A3B-Q4_K_M.gguf",
    "model_path": "/models/Qwen3.6-35B-A3B-Q4_K_M.gguf",
    "n_ctx": 12200, "n_gpu_layers": 6, "n_threads": 10, "n_batch": 512,
    "loaded": True, "load_mode": "GPU",
    "requested": {"n_ctx": 12200, "n_gpu_layers": 7, "n_threads": 10, "n_batch": 512},
    "effective": {"n_ctx": 12200, "n_gpu_layers": 6, "n_threads": 10, "n_batch": 512},
}
CLEAN_SNAPSHOT = {
    **CLAMPED_SNAPSHOT,
    "n_gpu_layers": 7,
    "effective": {"n_ctx": 12200, "n_gpu_layers": 7, "n_threads": 10, "n_batch": 512},
}
SETTINGS = {
    "n_ctx": 12200, "n_gpu_layers": 7, "batch_size": 512, "max_tokens": 6100,
    "temperature": 0.7, "use_mmap": True, "use_mlock": True, "n_threads": 10,
    "hw_profile_n_ctx": 10240, "hw_profile_n_gpu_layers": 7,
    "hw_profile_batch_size": 256,
}


# ── the shared rule ─────────────────────────────────────────────────────────

def test_a_reduced_load_is_reported_as_a_difference():
    facts = runtime_load_facts(CLAMPED_SNAPSHOT, SETTINGS)
    assert facts["consistent"] is False
    assert facts["clamped"] is True
    assert any("GPU layers: requested 7, loaded 6" in d for d in facts["differences"])


def test_only_the_parameters_that_actually_differ_are_listed():
    facts = runtime_load_facts(CLAMPED_SNAPSHOT, SETTINGS)
    joined = " ".join(facts["differences"])
    assert "context" not in joined and "batch" not in joined


def test_an_untouched_load_is_consistent():
    facts = runtime_load_facts(CLEAN_SNAPSHOT, SETTINGS)
    assert facts["consistent"] is True
    assert facts["differences"] == []
    assert facts["clamped"] is False


def test_the_tuner_suggestion_is_shown_but_never_counts_as_an_inconsistency():
    """The tuner's numbers legitimately differ from a load that used the
    operator's own values -- that is by design, and must not read as a fault."""
    facts = runtime_load_facts(CLEAN_SNAPSHOT, SETTINGS)
    assert facts["tuner_recommendation"] == {
        "n_ctx": 10240, "n_gpu_layers": 7, "n_batch": 256}
    assert facts["consistent"] is True
    assert "not what loaded" in facts["tuner_note"]


def test_a_snapshot_from_before_the_requested_split_still_surfaces_a_saved_mismatch():
    """A writer that predates the requested/effective split collapses both onto
    what loaded; the saved setting is then the only record of what was wanted."""
    flat = {"n_ctx": 4096, "n_gpu_layers": 7, "n_batch": 512,
            "requested": {"n_ctx": 4096, "n_gpu_layers": 7, "n_batch": 512},
            "effective": {"n_ctx": 4096, "n_gpu_layers": 7, "n_batch": 512}}
    facts = runtime_load_facts(flat, {"n_ctx": 12200, "n_gpu_layers": 7, "batch_size": 512})
    assert any("saved setting 12200, loaded 4096" in d for d in facts["differences"])


def test_a_context_rounded_up_is_not_reported_as_below_the_request():
    """llama.cpp pads n_ctx: 16000 saved loads as 16128. Live, that was listed as
    "loaded_below_request: context (n_ctx): saved setting 16000, loaded 16128"."""
    snap = {"n_ctx": 16128, "n_gpu_layers": 26, "n_batch": 192,
            "requested": {"n_ctx": 16000, "n_gpu_layers": 26, "n_batch": 192},
            "effective": {"n_ctx": 16128, "n_gpu_layers": 26, "n_batch": 192}}
    facts = runtime_load_facts(snap, {"n_ctx": 16000, "n_gpu_layers": 26, "batch_size": 192})
    assert facts["differences"] == [] and facts["consistent"] is True
    assert any("saved setting 16000, loaded 16128" in d for d in facts["above_request"])
    from eli.contracts import runtime_status as rs
    import eli.execution.executor_enhanced as ex
    cfg = {"n_ctx": 16000, "n_gpu_layers": 26, "batch_size": 192}
    for text in (rs.build_content(rs.build_live_evidence(runtime_snapshot=snap, settings=cfg),
                                  requested_mode="quick", surface="test"),
                 ex._format_runtime_status({"settings": cfg, "runtime": snap})):
        assert "loaded_above_request: context (n_ctx): saved setting 16000, loaded 16128" in text
        assert "loaded_below_request" not in text and "requested_vs_loaded: match" not in text


def test_no_data_does_not_raise_and_claims_nothing_is_wrong():
    for snap, cfg in ((None, None), ({}, {}), ({}, SETTINGS)):
        facts = runtime_load_facts(snap, cfg)
        assert facts["differences"] == [] and facts["clamped"] is False


# ── each surface ────────────────────────────────────────────────────────────

def _report():
    return {"runtime_snapshot": CLAMPED_SNAPSHOT, "settings": SETTINGS,
            "gguf": {}, "gpu": {}, "git": {}, "import_health": {}, "platform": {}}


def test_truth_report_carries_the_comparison_and_a_real_clamped_flag():
    payload = json.loads(format_runtime_truth(_report()))
    assert payload["effective"]["clamped"] is True, (
        "the snapshot never sets `clamped`; it must be derived, not read")
    assert payload["load_facts"]["differences"]


def test_the_compact_user_visible_card_states_the_difference():
    from eli.runtime.user_visible_response_surface import coerce_user_visible
    text = coerce_user_visible(format_runtime_truth(_report()))
    assert "Loaded differently from what was requested" in text
    assert "GPU layers: requested 7, loaded 6" in text
    assert "Tuner suggestion" in text and "not what loaded" in text


def test_the_compact_card_says_so_when_nothing_differs():
    from eli.runtime.user_visible_response_surface import coerce_user_visible
    rep = _report()
    rep["runtime_snapshot"] = CLEAN_SNAPSHOT
    text = coerce_user_visible(format_runtime_truth(rep))
    assert "Requested and loaded values match." in text
    assert "Loaded differently" not in text


def test_the_executor_runtime_status_states_the_difference():
    import eli.execution.executor_enhanced as ex
    text = ex._format_runtime_status({"settings": SETTINGS, "runtime": CLAMPED_SNAPSHOT})
    assert "loaded_below_request: GPU layers: requested 7, loaded 6" in text
    assert "- max_tokens: 6100" in text, "the required max_tokens field must survive"
    assert "not a per-call limit" in text


def _has_every_required_field(text):
    """Each field the evidence check counts (grounded_control's one list) is a labelled line."""
    from eli.contracts.grounded_control import RUNTIME_STATUS_REQUIRED_TERMS
    low = text.lower()
    return all(f"{term}:" in low for term in RUNTIME_STATUS_REQUIRED_TERMS)


def test_the_engine_contract_states_the_difference_and_keeps_its_required_fields():
    from eli.contracts import runtime_status as rs
    ev = rs.build_live_evidence(runtime_snapshot=CLAMPED_SNAPSHOT, settings=SETTINGS)
    text = rs.build_content(ev, requested_mode="quick", surface="test")
    assert "loaded_below_request: GPU layers: requested 7, loaded 6" in text
    assert "NOT what loaded" in text
    assert _has_every_required_field(text), "adding the comparison must not drop a required field"
    assert "not a per-call limit" in text


def test_the_engine_contract_still_builds_without_any_comparison_data():
    from eli.contracts import runtime_status as rs
    ev = rs.build_live_evidence(runtime_snapshot={}, settings={})
    text = rs.build_content(ev, requested_mode="quick", surface="test")
    assert _has_every_required_field(text)


def test_the_engine_contract_reads_settings_and_snapshot_through_their_one_reader(monkeypatch):
    """It read settings.json from three guessed folders, so a settings-file override and the
    loader's own artifacts folder were not seen and the fields said "unknown"; it also called
    every provider a GGUF one."""
    from eli.contracts import runtime_status as rs
    import eli.core.runtime_settings as settings_owner
    import eli.runtime.live_introspection as snapshot_owner
    monkeypatch.setattr(settings_owner, "load_settings",
                        lambda *a, **k: {"provider": "ollama", "max_tokens": 777, "temperature": 0.3})
    monkeypatch.setattr(snapshot_owner, "runtime_snapshot", lambda: {"n_ctx": 4321, "n_batch": 64})
    ev = rs.build_live_evidence()
    assert (ev.provider, ev.max_tokens, ev.context_size, ev.batch_size) == ("ollama", 777, 4321, 64)
    assert "gguf" not in ev.role.lower()


# ── the load in words, for a question about ELI's own model and load ───────

# A model that went to the processor: the plan was made while the cards' memory was held, and the
# context asked for was past what the model was trained on. Asked why, ELI said "2060 cards do not
# support more than one layer per GPU"; the plan's own notes held the causes.
CPU_PLAN_SNAPSHOT = {
    "loaded": True, "model_path": "/models/storyteller-q8.gguf",
    "effective": {"n_ctx": 4096, "n_gpu_layers": 0, "n_threads": 8, "n_batch": 512},
    "requested": {"n_ctx": 4096, "n_gpu_layers": 0, "n_batch": 512},
    "cache_type_k": "q8_0", "flash_attn": True, "tensor_split": None, "moe_experts_in_ram_layers": None,
    "load_plan": {"measured": False, "notes": [
        "asked ctx=43000 is past the 4096 tokens the model was trained on: it loads at 4096",
        "no GPU placement fits the memory free now",
        "on the processor: ctx=4096 batch=512 for 19.6 GB of free RAM"],
        "devices": [{"index": 0, "name": "CUDA0", "description": "Card A", "free_mb": 512, "total_mb": 8192,
                     "planned_mb": 0}]},
    "vram_held_by_others": "",
}


def _model_file(monkeypatch, *, blocks=30, experts=0, used=0, expert_mb=0):
    from eli.core import gguf_sizes
    facts = gguf_sizes.ModelFacts(architecture="llama", blocks=blocks, parameters=7_240_000_000,
                                  expert_parameters=0, experts=experts, experts_used=used, trained_ctx=4096)
    weights = gguf_sizes.Weights(blocks, (200 * 2 ** 20,) * blocks, (expert_mb * 2 ** 20,) * blocks,
                                 300 * 2 ** 20, 300 * 2 ** 20)
    monkeypatch.setattr(gguf_sizes, "model_facts", lambda path: facts)
    monkeypatch.setattr(gguf_sizes, "weights", lambda path: weights)


def test_the_load_is_said_with_its_causes_from_the_plan(monkeypatch):
    from eli.runtime.truth_report import load_record_lines
    _model_file(monkeypatch)
    text = "\n".join(load_record_lines(CPU_PLAN_SNAPSHOT))
    assert "30 transformer layers plus the output head (llama.cpp counts 31), 7.24 billion parameters" in text
    assert "trained on a context of 4,096 tokens" in text
    assert "0 of its 30 layers on the GPUs, 30 on the CPU" in text
    assert "0 MB planned of the 512 MB free when the plan was made (8,192 MB on the card)" in text
    assert "asked ctx=43000 is past the 4096 tokens the model was trained on" in text
    assert "no GPU placement fits the memory free now" in text
    assert "context 4,096 tokens, batch 512, 8 threads, KV cache q8_0" in text


def test_the_experts_kept_in_ram_are_said_by_layer_and_size(monkeypatch):
    from eli.runtime.truth_report import load_record_lines
    _model_file(monkeypatch, blocks=40, experts=256, used=8, expert_mb=470)
    snap = {**CPU_PLAN_SNAPSHOT, "effective": {"n_ctx": 60000, "n_gpu_layers": 41, "n_threads": 8, "n_batch": 256},
            "tensor_split": [20.0, 21.0], "moe_experts_in_ram_layers": 25,
            "load_plan": {"measured": True, "notes": ["2 configurations simulated by llama.cpp"], "devices": [
                {"index": 0, "name": "CUDA0", "description": "Card A", "free_mb": 6206, "total_mb": 8192, "planned_mb": 4337},
                {"index": 1, "name": "CUDA1", "description": "Card B", "free_mb": 7595, "total_mb": 8192, "planned_mb": 6846}]}}
    text = "\n".join(load_record_lines(snap))
    assert "40 of its 40 layers on the GPUs and its output head, 0 on the CPU" in text
    assert f"the expert weights of its first 25 layers stay in system RAM ({25 * 470:,} MB)" in text
    assert "CUDA0 Card A: 20 layers, 4,337 MB planned of the 6,206 MB free" in text
    assert "CUDA1 Card B: 21 layers" in text
    assert "each token goes through 8 of its 256 experts" in text


def test_nothing_loaded_is_said_so():
    from eli.runtime.truth_report import load_record_lines
    assert load_record_lines({"loaded": False, "model_path": ""}) == ["No model is loaded now."]
    assert load_record_lines({}) == []
