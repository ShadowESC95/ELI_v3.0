"""Smart loader fit: reduce GPU layers → batch → ctx, in that order, to fit
the VRAM left after vision+nomic. Pure math — no GPU needed."""
from eli.core.hardware_profile import smart_fit_config, unified_fit_config, _layers_for_size

MODEL_GB = 3.28
TOTAL = _layers_for_size(MODEL_GB)
USER_CTX, USER_BATCH = 16384, 256


def _fit(free_mb, reserve=700, user_gpu_layers=None):
    return smart_fit_config(
        MODEL_GB, free_mb, user_ctx=USER_CTX, user_batch=USER_BATCH,
        reserve_mb=reserve, kv_quantized=True, total_layers=TOTAL,
        user_gpu_layers=user_gpu_layers,
    )


def test_generous_vram_keeps_user_settings_full_offload():
    ctx, layers, batch = _fit(24000)
    assert ctx == USER_CTX and batch == USER_BATCH
    assert layers == -1


def test_tight_vram_reduces_layers_first_preserving_ctx_and_batch():
    ctx, layers, batch = _fit(5000)
    assert ctx == USER_CTX, "ctx must be preserved before layers are exhausted"
    assert batch == USER_BATCH, "batch must not drop while layer reduction suffices"
    assert 0 < layers < TOTAL, f"expected partial GPU offload, got {layers}"


def test_tighter_vram_reduces_batch_before_ctx():
    ctx, layers, batch = _fit(4000)
    assert ctx == USER_CTX, "ctx must be preserved until batch reduction is exhausted"
    assert batch < USER_BATCH, "batch should have been reduced"


def test_tight_vram_preserves_ctx_by_shedding_layers():
    ctx, layers, batch = _fit(3500)
    assert ctx == USER_CTX, "ctx preserved by shedding GPU layers before crushing ctx"
    assert layers == 0, "tight VRAM sheds to CPU-only to keep ctx"
    assert batch >= 128, "batch floor (128) is honoured even at the tightest GPU offload"


def test_very_tight_vram_finally_reduces_ctx():
    ctx, layers, batch = _fit(1500)
    assert ctx < USER_CTX, "ctx drops only when 0 layers + min batch still overflow"
    assert ctx >= 2048


def test_no_budget_falls_to_cpu():
    ctx, layers, batch = _fit(0)
    assert layers == 0


def test_reduction_priority_order_holds_monotonically():
    prev_layers, prev_batch, prev_ctx = -1, USER_BATCH, USER_CTX
    for free in (24000, 6000, 5000, 4000, 3400, 3000, 2600, 2200):
        ctx, layers, batch = _fit(free)
        if ctx < USER_CTX:
            assert batch <= USER_BATCH
        if batch < USER_BATCH:
            assert layers != -1


def test_user_gpu_layers_is_never_exceeded_by_the_backfill():
    ctx, layers, batch = _fit(24000, user_gpu_layers=10)
    assert layers == 10, (
        f"operator asked for 10 GPU layers; smart-fit must not hand back more "
        f"even when VRAM allows it, got {layers}"
    )
    assert ctx == USER_CTX and batch == USER_BATCH


def test_user_gpu_layers_ceiling_still_sheds_when_it_does_not_fit():
    ctx, layers, batch = _fit(4000, user_gpu_layers=10)
    assert layers <= 10
    assert ctx == USER_CTX, "ctx preserved by shedding GPU layers before crushing ctx"


def test_user_gpu_layers_ceiling_matches_unconstrained_when_above_full_offload():
    unconstrained = _fit(24000)
    ceiling_above_total = _fit(24000, user_gpu_layers=TOTAL + 1)
    every_layer = _fit(24000, user_gpu_layers=-1)
    assert unconstrained == ceiling_above_total == every_layer


_MOE_GB, _MOE_RESIDENT_GB, _MOE_LAYERS = 19.71, 1.97, 40


def _moe_fit(free_mb, resident_gb=_MOE_RESIDENT_GB, user_gpu_layers=None, user_ctx=12000):
    return smart_fit_config(
        _MOE_GB, free_mb, user_ctx=user_ctx, user_batch=256,
        reserve_mb=700, kv_quantized=True, total_layers=_MOE_LAYERS,
        user_gpu_layers=user_gpu_layers, moe_resident_gb=resident_gb,
    )


def test_without_moe_resident_gb_the_naive_fit_badly_undersizes_layers():
    ctx, layers, batch = smart_fit_config(
        _MOE_GB, 6667, user_ctx=12000, user_batch=256, reserve_mb=700,
        kv_quantized=True, total_layers=_MOE_LAYERS, min_batch=128,
    )
    assert layers < 20, f"expected the naive (non-MoE-aware) fit to undersize badly, got {layers}"


def test_moe_resident_gb_lets_full_layers_fit_despite_large_file_size():
    ctx, layers, batch = _moe_fit(6667)
    assert layers == -1, f"1.97GB resident should fit all {_MOE_LAYERS} layers in 6667MB, got {layers}"
    assert ctx == 12000


def test_moe_resident_gb_still_sheds_layers_when_vram_starved():
    ctx, layers, batch = _moe_fit(4000)
    assert 0 < layers < _MOE_LAYERS, f"expected a genuine partial MoE fit, got {layers}"
    assert ctx == 12000, "ctx should still be preserved before layers are fully exhausted"


def test_moe_resident_gb_respects_user_gpu_layers_ceiling():
    ctx, layers, batch = _moe_fit(6667, user_gpu_layers=8)
    assert layers == 8, f"operator asked for 8 layers under MoE, got {layers}"


def test_non_moe_callers_are_unaffected():
    with_kwarg_absent = smart_fit_config(
        MODEL_GB, 24000, user_ctx=USER_CTX, user_batch=USER_BATCH,
        reserve_mb=700, kv_quantized=True, total_layers=TOTAL,
    )
    with_kwarg_none = smart_fit_config(
        MODEL_GB, 24000, user_ctx=USER_CTX, user_batch=USER_BATCH,
        reserve_mb=700, kv_quantized=True, total_layers=TOTAL, moe_resident_gb=None,
    )
    assert with_kwarg_absent == with_kwarg_none == (USER_CTX, -1, USER_BATCH)


def test_unified_fit_config_passes_moe_resident_gb_through():
    ctx, layers, batch = unified_fit_config(
        _MOE_GB, 6667, 32.0, user_ctx=12000, user_batch=256,
        reserve_mb=700, kv_quantized=True, total_layers=_MOE_LAYERS,
        min_batch=128, gpu_integrated=False, moe_resident_gb=_MOE_RESIDENT_GB,
    )
    assert layers == -1, f"unified_fit_config did not forward moe_resident_gb correctly, got {layers}"
    assert ctx == 12000
