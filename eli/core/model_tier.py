"""How much the loaded model can use: one size for the budgets of a turn (cognition_tunables.py, mode_budgets.py).

A model's size is its parameters, as its own file says them; a file that does not say goes by its weight, as packed at about
four bits. The same model packed at eight bits is twice the file and no cleverer. The user may choose another size for the
budgets (Settings > Cognition, `model_size`; ELI_MODEL_TIER before it).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple, Optional


class Tier(NamedTuple):
    name: str
    from_billions: float
    from_gb: float   # that many parameters packed at about four bits
    scale: float     # what the count-based budgets are multiplied by
    says: str


TIERS = (Tier("tiny", 0.0, 0.0, 1.0, "up to 4B"), Tier("small", 4.5, 2.8, 1.0, "4B to 13B"),
         Tier("medium", 13.0, 8.0, 1.5, "13B to 33B"), Tier("large", 33.0, 20.0, 2.5, "33B to 92B"),
         Tier("frontier", 92.0, 55.0, 4.0, "over 92B"))
_BY_NAME = {tier.name: tier for tier in TIERS}

_CACHE: dict = {}


def _model_path() -> Optional[Path]:
    try:
        from eli.cognition.gguf_inference import get_model_path
        return get_model_path()
    except Exception:
        return None


def _file_gb(p: Optional[Path]) -> float:
    try:
        if p and Path(p).exists():
            return Path(p).stat().st_size / (1024.0 ** 3)
    except Exception:
        pass
    return 0.0


def measured_tier() -> str:
    """The size of the configured model; "small" when there is none to go by."""
    path = _model_path()
    if str(path or "") not in _CACHE:
        billions, gb = parameter_count() / 1e9, _file_gb(path)
        size = [t.name for t in TIERS if (billions >= t.from_billions if billions else gb >= t.from_gb)]
        if not billions and not gb:
            return "small"
        _CACHE[str(path or "")] = size[-1]
    return _CACHE[str(path or "")]


def detect_tier() -> str:
    """The size the budgets go by: ELI_MODEL_TIER, else the one the user chose, else the model's own."""
    from eli.core.config import get
    for chosen in (os.environ.get("ELI_MODEL_TIER"), get("model_size", "")):
        if str(chosen or "").strip().lower() in _BY_NAME:
            return str(chosen).strip().lower()
    return measured_tier()


def _label_count(label: str) -> int:
    """Parameters in a size label as GGUF files write it: "0.8B", "7B", "35B-A3B" (all of a mixture of
    experts, not its active share), "8x7B"; 0 when it says none."""
    import re
    scale = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}
    m = re.match(r"\s*(?:(\d+)x)?(\d+(?:\.\d+)?)\s*([KMBT])", str(label or ""), re.IGNORECASE)
    if not m:
        return 0
    return int(int(m.group(1) or 1) * float(m.group(2)) * scale[m.group(3).upper()])


def parameter_count(path: Optional[Path] = None) -> int:
    """The parameters in the file at `path`, from its header (general.parameter_count, else its size label); with no
    path, the configured model's, else the loaded model's metadata. 0 when none says."""
    metas = []
    try:
        from eli.core.gguf_sizes import header_meta
        p = path or _model_path()
        if p:
            metas.append(header_meta(p))
    except Exception:
        pass
    if path is None:
        try:
            from eli.cognition.gguf_inference import _gguf_model_metadata
            metas.append(_gguf_model_metadata())
        except Exception:
            pass
    for meta in metas:
        try:
            count = int(meta.get("general.parameter_count") or 0)
        except (TypeError, ValueError):
            count = 0
        count = count or _label_count(str(meta.get("general.size_label") or ""))
        if count > 0:
            return count
    return 0


def tier_scale(tier: Optional[str] = None) -> float:
    """What a size multiplies the count-based budgets by."""
    return _BY_NAME.get(tier or detect_tier(), _BY_NAME["small"]).scale


_speed_ema = 0.0
_SPEED_ALPHA = 0.4


def record_speed(tok_per_s: float) -> None:
    """Fold a measured decode speed (generated tokens / wall-clock seconds) into the EMA."""
    global _speed_ema
    try:
        v = float(tok_per_s)
        if v <= 0:
            return
        _speed_ema = v if _speed_ema <= 0 else (_SPEED_ALPHA * v + (1.0 - _SPEED_ALPHA) * _speed_ema)
    except Exception:
        pass


def measured_tok_s() -> float:
    """Current EMA of decode speed (tokens/sec); 0.0 until the first generation is measured."""
    return _speed_ema


def _slow_fast_thresholds() -> tuple:
    try:
        slow = float(os.environ.get("ELI_SLOW_TPS", "5"))
        fast = float(os.environ.get("ELI_FAST_TPS", "15"))
    except Exception:
        slow, fast = 5.0, 15.0
    return slow, max(fast, slow + 1.0)


def speed_passes(n: int) -> int:
    """Cap a per-mode pass count (samples / branches / depth) by MEASURED decode speed.
    Unmeasured or fast → unchanged (trust the size tier); very slow → 1; in between → scaled.
    Never affects output length. Overridable via ELI_SLOW_TPS / ELI_FAST_TPS."""
    try:
        n = int(n)
    except Exception:
        return n
    if n <= 1:
        return n
    tps = measured_tok_s()
    if tps <= 0:
        return n
    slow, fast = _slow_fast_thresholds()
    if tps >= fast:
        return n
    if tps <= slow:
        return 1
    frac = (tps - slow) / (fast - slow)
    return max(1, min(n, int(round(1 + frac * (n - 1)))))


__all__ = ["TIERS", "detect_tier", "measured_tier", "tier_scale", "parameter_count",
           "record_speed", "measured_tok_s", "speed_passes"]
