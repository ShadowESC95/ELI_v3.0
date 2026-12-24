"""Model-readiness: tier detection, GGUF embedded-template routing, and tier/ctx
auto-scaling of cognition budgets. Behaviour-preserving for the current model."""
from __future__ import annotations
from unittest.mock import patch
import eli.core.model_tier as MT
import eli.cognition.gguf_inference as GI
from eli.core.cognition_tunables import snapshot


def test_tier_defaults_small_and_scale_one():
    assert MT.detect_tier() == "small"
    assert MT.tier_scale() == 1.0


def test_tier_from_env_override(monkeypatch):
    monkeypatch.setenv("ELI_MODEL_TIER", "large")
    assert MT.detect_tier() == "large"
    assert MT.tier_scale() == 2.5


def test_format_prompt_routes_by_family():
    from pathlib import Path
    # Filename last-resort (no template/arch) → chatml for openhermes-style name
    with patch.object(GI, "get_model_path", return_value=Path("openhermes-2.5-mistral-7b.Q3_K_M.gguf")), \
         patch.object(GI, "_gguf_model_metadata", return_value={}):
        assert GI._format_prompt("SYS", "hi").startswith("<|im_start|>")
    # Embedded/arch family OVERRIDES the filename (model-agnostic)
    with patch.object(GI, "get_model_path", return_value=Path("some-future-model.gguf")), \
         patch.object(GI, "_resolve_family_for_loaded", return_value="llama"):
        assert "<|start_header_id|>" in GI._format_prompt("SYS", "hi")
    with patch.object(GI, "get_model_path", return_value=Path("x.gguf")), \
         patch.object(GI, "_resolve_family_for_loaded", return_value="gemma"):
        assert "<start_of_turn>" in GI._format_prompt("SYS", "hi")


def test_gather_autoscale_small_unchanged():
    base = snapshot()
    assert base["cog.mem_semantic_shown"] == 30  # small tier → defaults unchanged


def test_gather_autoscale_large_scales_and_clamps():
    with patch("eli.core.model_tier.tier_scale", return_value=2.5):
        big = snapshot()
    assert big["cog.mem_semantic_shown"] == 75      # 30 * 2.5
    assert big["cog.rerank_top_k"] == 60            # 24 * 2.5
    assert big["cog.kg_entities"] == 20             # 8 * 2.5
    assert big["cog.mem_semantic_recall"] <= 200    # clamped to max


def test_gather_autoscale_off_respects_fixed(monkeypatch):
    import eli.core.config as C
    C.set("cog.gather_auto_scale", 0)
    try:
        with patch("eli.core.model_tier.tier_scale", return_value=2.5):
            s = snapshot()
        assert s["cog.mem_semantic_shown"] == 30  # auto off → unchanged
    finally:
        C.delete("cog.gather_auto_scale")


def test_a_models_parameters_are_read_from_its_own_file_however_it_states_them(tmp_path):
    """A file that said only "7B" read as 0 parameters (int("7B") failed), so the world composer judged the model by
    its file size instead; a mixture of experts counts all its experts."""
    import pytest
    from tests.test_any_gguf import _gguf
    stated = {"count.gguf": ({"general.parameter_count": 3_210_000_000}, 3_210_000_000),
              "label.gguf": ({"general.size_label": "7B"}, 7_000_000_000),
              "fraction.gguf": ({"general.size_label": "0.8B"}, 800_000_000),
              "experts.gguf": ({"general.size_label": "35B-A3B"}, 35_000_000_000),
              "mixture.gguf": ({"general.size_label": "8x7B"}, 56_000_000_000),
              "silent.gguf": ({"general.name": "no size given"}, 0)}
    for name, (meta, count) in stated.items():
        path = _gguf(tmp_path / name, {"general.architecture": "llama", **meta})
        assert MT.parameter_count(path) == pytest.approx(count, rel=1e-6), name
