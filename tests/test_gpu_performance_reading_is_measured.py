"""The GPU report's "Performance reading" must describe THIS load, not loads in general.

From the 2.1.84 session, the report ended with three fixed strings printed no matter
what was measured:

    - The live runtime is constrained by available VRAM. On 8 GB GPU, large context
      and high GPU-layer counts can exceed it and force fallback.
    - If ELI booted with lower selected ctx/GPU-layer parameters than requested, the
      fallback is expected behavior, not a settings lie.
    - Higher free VRAM gives more room for GPU layers or batch size; …

The middle line hedges about a fallback that provably had not happened, while the
proof sat in the same payload: `requested` and `effective` were both present and
identical (10384/99/128/10), and the loader log showed attempt 1 of 12 selected
outright. A report whose whole job is telling the user the truth about their runtime
should not speculate about its own state.

Second defect, found while fixing the first: `live_runtime_brief()` already existed
to say this, and its clamp branch was DEAD. It read `snap.get("clamped", False)`, but
the publisher that actually runs in the shipped GUI — the [GGUF][EFFECTIVE] contract
in gguf_inference — writes `requested`/`effective` and no such flag. Only
eli/gui/app.py sets it, and that is not the writer on a normal launch. So however
hard the loader had squeezed the model in, the brief reported nothing.
"""
import csv
import json

import pytest

from eli.cognition.context_synthesiser import runtime_load_gap
import eli.execution.executor_enhanced as ex


# The live snapshot from that session, verbatim in shape: no "clamped", no "on_gpu".
AS_REQUESTED = {
    "provider": "gguf", "model_name": "Qwen_Qwen3-8B-Q4_K_M.gguf",
    "n_ctx": 10384, "n_gpu_layers": 99, "n_threads": 10, "n_batch": 128,
    "gpu_offload_supported": True, "load_mode": "GPU", "loaded": True,
    "runtime_contract": "requested_effective_split",
    "requested": {"n_ctx": 10384, "n_gpu_layers": 99, "n_threads": 10, "n_batch": 128},
    "effective": {"n_ctx": 10384, "n_gpu_layers": 99, "n_threads": 10, "n_batch": 128},
}
CLAMPED = dict(
    AS_REQUESTED, n_ctx=4096, n_gpu_layers=49,
    effective={"n_ctx": 4096, "n_gpu_layers": 49, "n_threads": 10, "n_batch": 128},
)

# name, total, used, free, util, temp, power, limit, driver — the reading from that run.
SMI_TIGHT = "NVIDIA GeForce RTX 2060 SUPER, 8192, 7493, 260, 11, 44, 24.58, 215.00, 595.84"
SMI_ROOMY = "NVIDIA GeForce RTX 2060 SUPER, 8192, 2048, 6144, 11, 44, 24.58, 215.00, 595.84"


# ── the comparison itself ───────────────────────────────────────────────────
def test_a_clean_load_is_reported_as_clean():
    gap = runtime_load_gap(AS_REQUESTED)
    assert gap["ok"] and gap["on_gpu"]
    assert gap["clamped"] is False
    assert gap["reduced"] == {}


def test_a_clamp_is_detected_without_any_flag():
    """The whole point: the shipped snapshot carries no 'clamped' key."""
    assert "clamped" not in CLAMPED
    gap = runtime_load_gap(CLAMPED)
    assert gap["clamped"] is True
    assert gap["reduced"]["n_ctx"] == {"requested": 10384, "effective": 4096}
    assert gap["reduced"]["n_gpu_layers"] == {"requested": 99, "effective": 49}


def test_every_layer_asked_and_none_loaded_is_a_clamp():
    """-1 is llama.cpp's every layer; a load that fell to the processor is the largest reduction."""
    snap = dict(AS_REQUESTED, requested=dict(AS_REQUESTED["requested"], n_gpu_layers=-1),
                effective=dict(AS_REQUESTED["effective"], n_gpu_layers=0))
    assert runtime_load_gap(snap)["reduced"]["n_gpu_layers"] == {"requested": -1, "effective": 0}


def test_an_explicit_flag_still_wins_when_a_writer_provides_one():
    """eli/gui/app.py does set it; that writer must not be second-guessed."""
    assert runtime_load_gap(dict(AS_REQUESTED, clamped=True))["clamped"] is True


def test_a_flat_legacy_snapshot_still_compares():
    flat = {"n_ctx": 4096, "requested_n_ctx": 10384, "n_gpu_layers": 99,
            "requested_n_gpu_layers": 99, "load_mode": "GPU"}
    assert runtime_load_gap(flat)["reduced"]["n_ctx"] == {"requested": 10384, "effective": 4096}


def test_an_empty_snapshot_claims_nothing():
    gap = runtime_load_gap({})
    assert gap["ok"] is False and gap["clamped"] is False and gap["reduced"] == {}


# ── the rendered report ─────────────────────────────────────────────────────
@pytest.fixture
def gpu_report(monkeypatch, tmp_path):
    def _run(snapshot, smi_row):
        (tmp_path / "runtime_snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")

        class _Paths:
            artifacts_dir = tmp_path
        monkeypatch.setattr(ex, "get_paths", lambda: _Paths())

        class _Proc:
            returncode = 0
            stdout = smi_row
            stderr = ""
        monkeypatch.setattr(ex.subprocess, "run", lambda *a, **k: _Proc())
        # The card is the one in the reading, on any machine and in any test order. These tests
        # passed only where the developer's own card had been detected first and was still in
        # the half-minute cache; after a test that left another machine there, or on a machine
        # with no NVIDIA card, the report said "No GPU detected".
        import eli.core.hardware_profile as hp
        name, total, _used, free = [x.strip() for x in smi_row.split(",")[:4]]
        card = hp.HardwareProfile(has_gpu=True, gpu_name=name, gpu_vendor="nvidia",
                                  total_vram_mb=int(total), free_vram_mb=int(free),
                                  vram_gb=int(free) / 1024.0)
        monkeypatch.setattr(hp, "detect_hardware", lambda **k: card)
        monkeypatch.setattr(hp.shutil, "which",
                            lambda prog, *a, **k: f"/usr/bin/{prog}" if prog == "nvidia-smi" else None)
        return ex._gpu_status_report()["content"]
    return _run


def test_the_boilerplate_is_gone(gpu_report):
    txt = gpu_report(AS_REQUESTED, SMI_TIGHT)
    assert "not a settings lie" not in txt
    assert "If ELI booted with lower" not in txt
    assert "can exceed it and force fallback" not in txt


def test_a_clean_load_says_so_plainly(gpu_report):
    txt = gpu_report(AS_REQUESTED, SMI_TIGHT)
    assert "Loaded exactly as requested" in txt
    assert "no fallback occurred" in txt
    assert "ctx=10384" in txt and "gpu_layers=99" in txt


def test_a_clamped_load_names_what_was_reduced(gpu_report):
    txt = gpu_report(CLAMPED, SMI_TIGHT)
    assert "Loaded BELOW request" in txt
    assert "n_ctx 10384 → 4096" in txt
    assert "n_gpu_layers 99 → 49" in txt
    assert "Loaded exactly as requested" not in txt


def test_headroom_is_read_from_the_measured_vram(gpu_report):
    """Read from measured VRAM, net of what llama.cpp still takes as it works. Its compute buffers
    are allocated with the model (measured 2026-10-19: the free figure after a load matched the plan
    within 16 MB on both cards), so what reads free is spare except that measured remainder."""
    tight = gpu_report(AS_REQUESTED, SMI_TIGHT)
    assert "260 MiB of 8192 MiB VRAM free" in tight and "Spare: 260 MiB" in tight
    roomy = gpu_report(AS_REQUESTED, SMI_ROOMY)
    assert "6144 MiB of 8192 MiB VRAM free" in roomy and "Spare: 6144 MiB" in roomy


def test_what_llamacpp_still_takes_is_named_not_hidden(gpu_report, monkeypatch):
    """The operator should be able to see WHY part of the free figure is not spare."""
    import eli.core.hardware_profile as hp
    monkeypatch.setattr(hp, "vram_reserve_mb", lambda **k: 60)
    txt = gpu_report(AS_REQUESTED, SMI_ROOMY)
    assert "60 MiB of it what llama.cpp was measured to add as it works" in txt
    assert "Spare: 6084 MiB" in txt


def test_on_two_cards_the_fullest_one_limits_the_context(gpu_report, monkeypatch):
    """Live on 3.0.186 the report said "Spare: 4413 MiB, room for about 44303 more tokens" from both cards' free
    memory added up, while the first card, holding half the layers, had a few hundred MiB: more context needs room
    on every card in its share of the layers. Why the load was reduced is the plan's to say, not a fixed cause."""
    import re
    import eli.core.hardware_profile as hp
    monkeypatch.setattr(hp, "vram_reserve_mb", lambda **k: 0)

    class _Cost:
        def kv_mb(self, n_ctx):
            return n_ctx * 0.1                       # 0.1 MiB a token, all cards together
    monkeypatch.setattr(hp, "model_cost", lambda *a, **k: _Cost())
    two = "\n".join(["NVIDIA GeForce RTX 2060 SUPER, 8192, 5959, 1825, 15, 38, 8.02, 215.00, 595.84",
                     "NVIDIA GeForce RTX 2060 SUPER, 8192, 2913, 4874, 0, 35, 36.47, 175.00, 595.84"])
    txt = gpu_report(dict(CLAMPED, model_path="/models/a.gguf", tensor_split=[25.0, 24.0]), two)
    assert "GPU 0 1825 MiB" in txt and "GPU 1 4874 MiB" in txt
    more = int(re.search(r"room for about (\d+) more tokens", txt).group(1))
    assert abs(more - 1825 / (0.1 * 25 / 49)) < 2, more          # the first card's room, not 6699 MiB's
    assert "not a settings error" not in txt and "its notes say why" in txt


def test_cpu_only_is_called_out(gpu_report):
    cpu = dict(AS_REQUESTED, load_mode="CPU", n_gpu_layers=0,
               effective={"n_ctx": 10384, "n_gpu_layers": 0, "n_threads": 10, "n_batch": 128})
    txt = gpu_report(cpu, SMI_TIGHT)
    assert "Running CPU-only" in txt


def test_the_measured_hardware_lines_are_untouched(gpu_report):
    """The fix must not disturb the part of the report that was already true."""
    txt = gpu_report(AS_REQUESTED, SMI_TIGHT)
    assert "NVIDIA GeForce RTX 2060 SUPER" in txt
    assert "7493 MiB used / 8192 MiB total" in txt
    assert "temperature: 44 C" in txt
    assert "driver: 595.84" in txt


# ── mixture-of-experts: raises gpu_layers above request, not below ──────────
# From a live session: NVIDIA-Nemotron-3-Nano-Omni-30B-A3B, requested 52 layers, effective 53
# (llama.cpp's "everything on the GPU" convention for expert offload). The old comparison only
# checked for effective < requested, so this fell into "Loaded exactly as requested" — wrong,
# 52 != 53 — and said nothing about the ~21.5GB of expert weights actually sitting in RAM.
MOE_RAISED = dict(
    AS_REQUESTED,
    model_name="NVIDIA-Nemotron-3-Nano-Omni-30B-A3B-Reasoning-UD-Q4_K_XL.gguf",
    n_gpu_layers=53, moe_expert_offload=True, moe_resident_gb=2.39, moe_experts_gb=21.54,
    requested={"n_ctx": 10384, "n_gpu_layers": 52, "n_threads": 10, "n_batch": 128},
    effective={"n_ctx": 10384, "n_gpu_layers": 53, "n_threads": 10, "n_batch": 128},
)


def test_moe_raise_is_not_reported_as_exactly_as_requested():
    gap = runtime_load_gap(MOE_RAISED)
    assert gap["reduced"] == {}
    assert gap["raised"] == {"n_gpu_layers": {"requested": 52, "effective": 53}}
    assert gap["moe_expert_offload"] is True


def test_moe_load_explains_gpu_ram_and_cpu(gpu_report):
    txt = gpu_report(MOE_RAISED, SMI_ROOMY)
    assert "Loaded exactly as requested" not in txt
    assert "mixture-of-experts offload" in txt
    assert "n_gpu_layers 52 → 53" in txt
    assert "expert weights" in txt and "21.54GB" in txt
    assert "system RAM" in txt and "CPU" in txt


def test_live_runtime_brief_explains_moe(monkeypatch, tmp_path):
    import eli.cognition.context_synthesiser as cs
    (tmp_path / "runtime_snapshot.json").write_text(json.dumps(MOE_RAISED), encoding="utf-8")
    monkeypatch.setattr(cs, "_runtime_snapshot", lambda: MOE_RAISED)
    brief = cs.live_runtime_brief()
    assert "mixture-of-experts offload" in brief
    assert "53" in brief and "21.54GB" in brief


# ── what the reading means: each card, idle or at work, and the model's split ────────────────────
def _two_cards(monkeypatch, *, during=None):
    from types import SimpleNamespace
    import eli.core.gguf_sizes as gs
    import eli.core.hardware_profile as hp
    from eli.cognition import inference_broker
    report = {
        "ok": True, "content": "GPU status:\n- name: GPU x2\n- GPU utilization: 1%\n- power: 48.00 W",
        "gpu": {"util_pct": 1, "devices": [
            {"index": 0, "name": "Card A", "util_pct": 1, "used_mb": 6000, "total_mb": 8192, "temp_c": 49, "power_w": 30},
            {"index": 1, "name": "Card B", "util_pct": 0, "used_mb": 6600, "total_mb": 8192, "temp_c": 45, "power_w": 18}]},
        "runtime_snapshot": {"model_path": "/models/m.gguf", "effective": {"n_gpu_layers": 37},
                             "tensor_split": [15.0, 22.0]},
    }
    monkeypatch.setattr(ex, "_gpu_status_report", lambda: report)
    monkeypatch.setattr(inference_broker, "_fg_inflight", 0)
    monkeypatch.setattr(gs, "weights", lambda path: SimpleNamespace(
        blocks=48, block_bytes=(2 ** 28,) * 48, expert_bytes=(0,) * 48, output_bytes=0,
        gpu_bytes=lambda n, experts_in_ram: min(n, 48) * 2 ** 28))
    if during is None:
        monkeypatch.delattr(hp, "gpu_use_during_last_generation", raising=False)
    else:
        monkeypatch.setattr(hp, "gpu_use_during_last_generation", lambda: during, raising=False)


def _gpu_status(question):
    from eli.execution.effectors.introspection import _h_gpu_status
    return _h_gpu_status("GPU_STATUS", {"question": question, "explain": True})


def test_the_reading_names_each_card_and_that_eli_was_idle(monkeypatch):
    """"1%" was the busiest of two cards, read while ELI generated nothing."""
    _two_cards(monkeypatch)
    out = _gpu_status("gpu status and temperature?")
    text = out["content"]
    assert "GPU 0 Card A: use 1%" in text and "GPU 1 Card B: use 0%" in text
    assert "not generating" in text
    assert "no reading of the cards was taken" in text
    assert "37 of its 48 layers on the GPUs, 11 on the CPU" in text
    assert "GPU 0 41%" in text and "GPU 1 59%" in text
    assert "explain_in_words" not in out          # a bare request for the reading is the reading


def test_what_the_cards_did_while_eli_generated_is_given_when_measured(monkeypatch):
    _two_cards(monkeypatch, during={"seconds": 40, "devices": [
        {"index": 0, "util_avg": 38, "util_max": 71, "samples": 80},
        {"index": 1, "util_avg": 52, "util_max": 90, "samples": 80}]})
    text = _gpu_status("gpu status")["content"]
    assert "During ELI's last generation (40 s, measured)" in text
    assert "GPU 1: average use 52%, peak 90%" in text


def test_a_question_about_the_reading_is_answered_in_words(monkeypatch):
    from eli.kernel.stages.fast_actions import _shown_as_is
    _two_cards(monkeypatch)
    out = _gpu_status("where do you keep getting 1% from, i am running you on 2 gpu's, no?")
    assert out["explain_in_words"] is True
    assert _shown_as_is("GPU_STATUS", "quick", out) is False
    assert _shown_as_is("GPU_STATUS", "quick", {"ok": True}) is True


def test_asking_for_gpu_status_reaches_the_reading_with_what_it_means(monkeypatch):
    """The executor answered GPU_STATUS itself, above its effector, so the per-card facts and the
    idle reading never reached the user however they asked."""
    _two_cards(monkeypatch)
    out = ex.execute("GPU_STATUS", {"question": "gpu status"})
    assert "gpu_use" in out, sorted(out)
    assert "GPU 1 Card B: use 0%" in out["content"] and "not generating" in out["content"]


def test_the_reading_says_why_the_model_is_placed_as_it_is(monkeypatch):
    """Asked why none of the layers were on its two cards, ELI said "2060 cards do not support more than one
    layer per GPU". The plan's own notes held the causes, and the reading now carries them."""
    from eli.execution import executor_enhanced as ex
    _two_cards(monkeypatch)
    report = ex._gpu_status_report()
    report["runtime_snapshot"].update(
        moe_expert_offload=True, moe_experts_in_ram_layers=25,
        load_plan={"notes": ["asked ctx=43000 is past the 4096 tokens the model was trained on: it loads at 4096",
                             "no GPU placement fits the memory free now"]})
    text = _gpu_status("why were none of the layers loaded on the cards?")["content"]
    assert "asked ctx=43000 is past the 4096 tokens the model was trained on" in text
    assert "no GPU placement fits the memory free now" in text


def test_asked_how_long_it_took_the_reading_carries_the_last_turns_timing(monkeypatch):
    from eli.cognition import self_claims
    _two_cards(monkeypatch)
    row = ("[today 23:50] “hello” -> CHAT (quick, 175 s): ok; retrieval took 248 ms; the model call: prompt of "
           "11,650 tokens, 11,650 tokens read in 116.4 s (100.1 tokens/s), 412 tokens written in 58.2 s "
           "(7.1 tokens/s), timed by llama.cpp")
    monkeypatch.setattr(self_claims, "turn_record_lines", lambda *a, **k: [row])
    text = _gpu_status("2 minutes for a response with 41 layers on gpu?")["content"]
    assert "The last turns, as the pipeline recorded them" in text and "retrieval took 248 ms" in text
    assert "The last turns" not in _gpu_status("gpu status and temperature?")["content"]
