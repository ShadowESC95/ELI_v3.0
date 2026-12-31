"""GGUF header metadata drives layer count — not filename or file-size guesses."""
from pathlib import Path

import pytest

from eli.cognition import model_load_diagnostics as mld
from eli.core.gguf_file import write
from eli.core.gguf_sizes import model_facts
from eli.core.hardware_profile import layers_for_model, smart_fit_config


def test_block_count_read_from_gguf_header(tmp_path):
    p = write(tmp_path / "future-moe.gguf", {
        "general.architecture": "gpt-oss", "gpt-oss.block_count": 24, "gpt-oss.context_length": 131072,
        "gpt-oss.expert_count": 32, "gpt-oss.expert_used_count": 4})
    facts = model_facts(p)
    assert facts.architecture == "gpt-oss"
    assert facts.blocks == 24
    assert facts.trained_ctx == 131072
    assert facts.experts == 32
    assert facts.experts_used == 4
    assert facts.is_moe is True
    assert mld.gguf_architecture(p) == "gpt-oss"


def test_layers_for_model_prefers_metadata_over_size_heuristic(tmp_path):
    p = write(tmp_path / "dense-21gb-but-24-blocks.gguf", {"general.architecture": "gpt-oss", "gpt-oss.block_count": 24})
    assert layers_for_model(str(p), 21.0) == 24


def test_smart_fit_uses_real_block_count_for_heavy_layers(tmp_path):
    p = write(tmp_path / "gpt-oss-fit.gguf", {"general.architecture": "gpt-oss", "gpt-oss.block_count": 24})
    size_gb = 20.7
    ctx_heur, layers_heur, _ = smart_fit_config(
        size_gb, 6610, user_ctx=10384, user_batch=128,
        reserve_mb=700, kv_quantized=True,
    )
    ctx_meta, layers_meta, _ = smart_fit_config(
        size_gb, 6610, user_ctx=10384, user_batch=128,
        reserve_mb=700, kv_quantized=True, model_path=str(p),
    )
    assert ctx_heur == ctx_meta
    assert layers_meta <= layers_heur, (
        "real 24-block count must not recommend MORE GPU layers than the 48-layer heuristic"
    )


@pytest.mark.skipif(
    not Path("models/gpt-oss-20b-eddy.Q6_K.gguf").is_file(),
    reason="local gpt-oss model not present",
)
def test_local_gpt_oss_block_count_when_present():
    p = Path("models/gpt-oss-20b-eddy.Q6_K.gguf").resolve()
    facts = model_facts(p)
    assert facts.architecture == "gpt-oss"
    assert facts.blocks == 24
    assert layers_for_model(str(p), p.stat().st_size / (1024 ** 3)) == 24


def test_gpt_oss_requires_modern_runtime():
    assert mld.architecture_requires_modern_runtime("gpt-oss") is True
    assert mld.architecture_requires_modern_runtime("gpt_oss") is True
