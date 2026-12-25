"""The runtime snapshot: what the model in use was loaded with. The load writes it and every ELI process on the
machine (the window, the API, the tools) reads that one file."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Tuple

from eli.utils.jsonio import read_json_dict
from eli.utils.log import get_logger

log = get_logger(__name__)


def snapshot_path() -> Path:
    from eli.core.paths import data_dir
    return data_dir() / "runtime_snapshot.json"


def saved_snapshot() -> Dict[str, Any]:
    """The snapshot the last load wrote, or {} when nothing was loaded yet or the file cannot be read."""
    return read_json_dict(snapshot_path())


def save_snapshot(payload: Dict[str, Any]) -> Path:
    """Write the snapshot whole: a reader in another process sees the last one or this one, never part of it."""
    from eli.core.secure_io import secure_write_text
    return secure_write_text(snapshot_path(), json.dumps(payload, indent=2, default=str), mode=0o644)


def update_snapshot(**fields: Any) -> Dict[str, Any]:
    """Set these fields of the saved snapshot and keep the rest."""
    snap = saved_snapshot()
    snap.update(fields)
    save_snapshot(snap)
    return snap


def snapshot_model() -> Tuple[str, bool]:
    """The file name of the model the snapshot holds ("" for none) and whether it says that model is loaded."""
    snap = saved_snapshot()
    model = str(snap.get("model_name") or snap.get("model_path") or "").strip()
    if model.lower() == "unknown":
        model = ""
    return model.replace("\\", "/").rsplit("/", 1)[-1], bool(snap.get("loaded"))


def inference_runtime_lines() -> str:
    """The live inference parameters, as plain lines of evidence.

    Requested and effective are both reported: they diverge, and the difference is the answer to
    most questions in this area.
    """
    snap = saved_snapshot()
    req = snap.get("requested") or {}
    eff = snap.get("effective") or {}

    def pick(key, fallback_top=True):
        for src in (eff, snap if fallback_top else {}):
            if src.get(key) not in (None, ""):
                return src.get(key)
        return "unknown"

    lines = ["Inference runtime (live, from the loaded model):"]
    model = snap.get("model_name") or snap.get("model_path") or "unknown"
    lines.append(f"- model: {model}")
    lines.append(f"- provider: {snap.get('provider', 'unknown')}")
    lines.append(f"- context window (n_ctx): {pick('n_ctx')}")
    if req.get("n_ctx") not in (None, "") and req.get("n_ctx") != eff.get("n_ctx"):
        try:
            _r, _e = int(req.get("n_ctx")), int(eff.get("n_ctx"))
        except (TypeError, ValueError):
            _r = _e = 0
        if _e > _r > 0:
            lines.append(f"  (requested {_r}, rounded up by llama.cpp to a whole number of its blocks)")
        elif 0 < _e < _r:
            lines.append(f"  (requested {_r}, reduced to fit memory)")
        else:
            lines.append(f"  (requested {req.get('n_ctx')})")
    lines.append(f"- GPU layers offloaded: {pick('n_gpu_layers')}")
    _moe = bool(snap.get("moe_expert_offload"))
    _kept = snap.get("moe_experts_in_ram_layers")
    if _moe:
        _experts_gb = snap.get("moe_experts_gb")
        _resident_gb = snap.get("moe_resident_gb")
        lines.append(
            "  (mixture-of-experts: every layer's attention/shared weights are on the GPU"
            + (f" (~{_resident_gb}GB VRAM)" if _resident_gb is not None else "")
            + (f"; the expert weights of the first {_kept} layers" if _kept else "; the expert weights")
            + (f" (~{_experts_gb}GB)" if _experts_gb is not None else "")
            + " stay in system RAM and are processed by the CPU during generation — "
              "that is the dominant cost of a slower reply, not a layer count)"
        )
    elif req.get("n_gpu_layers") not in (None, "") and req.get("n_gpu_layers") != eff.get("n_gpu_layers"):
        lines.append(f"  (requested {req.get('n_gpu_layers')} — the rest run on CPU, which is the "
                     f"dominant cost of a slow reply)")
    lines.append(f"- batch: {pick('n_batch')}   threads: {pick('n_threads')}")
    lines.append(f"- load mode: {snap.get('load_mode', 'unknown')}")
    try:
        from eli.runtime.truth_report import load_record_lines
        lines += [f"- {x}" for x in load_record_lines(snap) if snap]
    except Exception:
        log.debug("load facts unavailable for the runtime lines", exc_info=True)
    return "\n".join(lines)
