"""A model's trained context, the context free RAM holds, and the reply ceiling sized from the context that
loaded. What loads where is planned by eli/core/load_plan.py; the machine is read by
eli/core/hardware_profile.py."""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)


def detect_available_ram_gb() -> float:
    """Currently free RAM — the binding budget for CPU-only inference. 0.0 when it cannot be read."""
    from eli.core.hardware_profile import system_ram_gib
    return round(system_ram_gib()[1], 2)


_MIN_CTX = 4096
_RAM_FRACTION_FOR_CTX = 0.25


def _ctx_ceiling_for_ram(ram_gb: float, size_gb: float, train_ctx: int = 0,
                         model_path: Optional[str] = None) -> int:
    """Largest context this machine's RAM can hold for a model this size, from the loader's own KV
    arithmetic (hardware_profile._kv_cache_mb), capped by the model's trained window (0: unknown)."""
    try:
        from eli.core.hardware_profile import _kv_cache_mb, _layers_for_size, model_cost
        layers = _layers_for_size(float(size_gb))
        mb_per_token = _kv_cache_mb(1, layers, quant=False, cost=model_cost(model_path))
    except Exception:
        return _MIN_CTX
    if mb_per_token <= 0:
        return _MIN_CTX
    _model_mb = max(0.0, float(size_gb)) * 1024.0 * 1.08
    _runtime_mb = 512.0
    _net_mb = max(0.0, float(ram_gb) * 1024.0 - _model_mb - _runtime_mb)
    allowance_mb = _net_mb * _RAM_FRACTION_FOR_CTX
    ceiling = max(_MIN_CTX, int(allowance_mb / mb_per_token))
    train = int(train_ctx or 0)
    return min(ceiling, train) if train > 0 else ceiling


def cpu_ctx_ceiling_from_ram(model_gb: float, train_ctx: int = 0, model_path: Optional[str] = None) -> int:
    """Largest ctx this machine's available RAM can hold for this model."""
    return int(_ctx_ceiling_for_ram(detect_available_ram_gb(), float(model_gb), int(train_ctx or 0),
                                    model_path=model_path))


def _gguf_metadata_ctx(model_path: str) -> int:
    """The model's trained context (`<arch>.context_length`) from its GGUF header (gguf_sizes.model_facts, which
    reads and caches the header once); 0 when the header does not say."""
    from eli.core.gguf_sizes import model_facts
    return int(getattr(model_facts(model_path), "trained_ctx", 0) or 0)


def trained_ctx(model_path) -> int:
    """The context the model was trained on, as read: ELI_MODEL_TRAIN_CTX, else the model's own
    GGUF header. 0 when neither says: a limit nobody read is no limit (train_ctx_for_model below
    puts a stand-in figure in its place for the callers that need a number)."""
    forced = os.environ.get("ELI_MODEL_TRAIN_CTX", "").strip()
    if forced.isdigit() and int(forced) > 0:
        return int(forced)
    if not model_path:
        return 0
    try:
        return max(0, int(_gguf_metadata_ctx(str(model_path)) or 0))
    except Exception:
        log.debug("trained context unreadable for %s", model_path, exc_info=True)
        return 0


def train_ctx_for_model(model_path: str) -> int:
    """Return the model's native training context length.

    Order: ELI_MODEL_TRAIN_CTX env override → real GGUF metadata (authoritative) →
    conservative default when metadata is unreadable. No brand/filename table —
    redistributed GGUFs must not depend on marketing names in the path.
    """
    return trained_ctx(model_path) or 8192


def prompt_floor_tokens() -> int:
    """Tokens ELI's own prompt takes before any memory: the persona, plus room for the answer (the
    max_tokens setting when it is set). Measured from the persona in use, not assumed; 0 when the
    persona cannot be read. The smallest context worth loading for ELI: the load planner gives
    context way to experts on the GPUs down to here, and the window warns of a model trained on
    less."""
    try:
        from eli.kernel.stages.persona_text import _load_persona_text
        from eli.cognition.context_budget import chars_per_token
        persona = int(len(_load_persona_text() or "") / max(0.5, float(chars_per_token())))
    except Exception:
        log.debug("ELI's persona size unavailable", exc_info=True)
        return 0
    try:
        from eli.core.runtime_settings import load_settings
        answer = max(0, int((load_settings() or {}).get("max_tokens") or 0))
    except Exception:
        answer = 0
    return persona + answer


def resize_reply_to_effective_ctx(effective_ctx: int) -> Dict[str, Any]:
    """The reply ceiling for the context that ACTUALLY loaded (the loader's fit can differ from the tuner's n_ctx), saved
    after the load; one the user has set stays. Returns what was written, {} when nothing had to change."""
    ctx = int(effective_ctx or 0)
    if ctx <= 0:
        return {}
    try:
        from eli.cognition.gguf_inference import current_context_limit
        limit = int(current_context_limit() or 0)
        if 0 < limit < ctx:
            ctx = limit
    except Exception:
        log.debug("the loaded model's context limit is unknown; the reply follows the loaded context",
                  exc_info=True)

    from eli.core.mode_budgets import reply_ceiling, users_reply_ceiling
    from eli.core.runtime_settings import load_settings, save_settings

    settings = load_settings() or {}
    if users_reply_ceiling(settings):
        return {}
    wanted = {"max_tokens": reply_ceiling(ctx), "max_tokens_auto": reply_ceiling(ctx)}
    if any(settings.get(name) != value for name, value in wanted.items()):
        save_settings(wanted)
        return wanted
    return {}
