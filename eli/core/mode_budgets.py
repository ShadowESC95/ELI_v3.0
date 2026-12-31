"""The numbers each reasoning mode works with: ELI's own for the model and context in use, and over them the user's own from
Settings > Reasoning. Only the user's are kept in the settings (KEY). ELI's were kept there too, and written again after every
model load, which took the user's with them."""
from __future__ import annotations

from typing import Any, Dict, Optional

KEY = "mode_presets_own"
Numbers = Dict[str, Dict[str, Any]]


def reply_ceiling(n_ctx: int) -> int:
    """The most tokens one reply may have: half the context. A ceiling only: each call sizes its own from its prompt."""
    return max(1, int(n_ctx) // 2)


def _elis_reply_ceiling(settings: Dict[str, Any]) -> int:
    """The reply length ELI wrote last (up to 3.0.202 it kept only the context it was for), else the shipped one."""
    from eli.core.runtime_settings import DEFAULTS
    ctx = int(settings.get("mode_presets_ctx") or 0)
    return int(settings.get("max_tokens_auto") or 0) or (reply_ceiling(ctx) if ctx else DEFAULTS["max_tokens"])


def users_reply_ceiling(settings: Dict[str, Any]) -> int:
    """The reply length the user has set, in the window, on a phone or at the first run; 0 when it is ELI's own."""
    now = int(settings.get("max_tokens") or 0)
    return now if now > 0 and now != _elis_reply_ceiling(settings) else 0


def reply_setting(chosen: int, settings: Dict[str, Any]) -> Dict[str, int]:
    """What to save for the reply length `chosen`, 0 for ELI's own."""
    return {"max_tokens": int(chosen)} if chosen else dict.fromkeys(("max_tokens", "max_tokens_auto"), _elis_reply_ceiling(settings))


def elis_own(n_ctx: int, max_tokens: int, temperature: float) -> Numbers:
    """ELI's numbers: how many answers a mode compares follows the model's size and the context; how long each stage may be
    follows the size too, under `max_tokens`; the modes that check themselves are drawn more carefully than Quick."""
    from eli.core.model_tier import tier_scale
    scale, most = tier_scale(), int(max_tokens) if int(max_tokens or 0) > 0 else reply_ceiling(n_ctx)
    tries = 3 if n_ctx >= 8192 else 2

    def tokens(base: int) -> int:
        return min(most, round(base * scale))

    def cooler(by: float, least: float) -> float:
        return round(max(least, float(temperature) - by), 2)

    return {
        "quick": {"max_tokens": most, "temperature": float(temperature), "top_p": 0.90, "passes": 1},
        "chain_of_thought": {"max_tokens": most, "temperature": cooler(0.2, 0.3), "top_p": 0.85, "passes": 1},
        "self_consistency": {"samples": max(2, min(7, round(tries * scale))),
                             "max_tokens_per_sample": tokens(2048), "max_tokens_final": tokens(3072),
                             "temperature": max(0.6, float(temperature)), "top_p": 0.85, "passes": 1},
        "tree_of_thoughts": {"branches": max(2, min(6, round(tries * scale))),
                             "depth": 1 + sum(scale >= size for size in (1.5, 2.5, 4.0)),
                             "max_tokens_propose": tokens(1024), "max_tokens_develop": tokens(3072),
                             "temperature_propose": 0.6, "temperature_develop": cooler(0.3, 0.3), "top_p": 0.80, "passes": 1},
        "constitutional_ai": {"max_tokens": most, "max_tokens_generate": tokens(3072), "max_tokens_critique": tokens(1024),
                              "max_tokens_revise": most, "temperature": cooler(0.4, 0.2), "top_p": 0.85, "passes": 1},
    }


def _settings(settings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if settings is not None:
        return settings
    from eli.core import runtime_settings
    return runtime_settings.load_settings() or {}


def for_now(settings: Optional[Dict[str, Any]] = None, n_ctx: int = 0) -> Numbers:
    """ELI's numbers for these settings and the context in use."""
    s = _settings(settings)
    return elis_own(int(n_ctx or 0) or int(s.get("n_ctx") or 0) or 4096, int(s.get("max_tokens") or 0),
                    float(s.get("temperature") or 0.7))


def in_effect(settings: Optional[Dict[str, Any]] = None, n_ctx: int = 0) -> Numbers:
    """What each mode works with now: ELI's numbers, and the user's own in their place."""
    s = _settings(settings)
    own = s.get(KEY) or {}
    return {mode: {**numbers, **{k: v for k, v in (own.get(mode) or {}).items() if k in numbers}}
            for mode, numbers in for_now(s, n_ctx).items()}


def keep(chosen: Numbers, n_ctx: int = 0) -> Numbers:
    """Keep what the user chose, where it is not ELI's own number: the rest goes on following the model and the context."""
    elis = for_now(None, n_ctx)
    own = {mode: {k: v for k, v in numbers.items() if k in elis.get(mode, {}) and v != elis[mode][k]}
           for mode, numbers in chosen.items()}
    own = {mode: numbers for mode, numbers in own.items() if numbers}
    from eli.core.runtime_settings import save_settings
    save_settings({KEY: own})
    return own
