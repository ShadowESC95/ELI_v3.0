from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict


def _project_root() -> Path:
    from eli.core.paths import project_root
    return project_root()


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        pass
    return {}


_LOAD_LABELS = {"n_ctx": "context (n_ctx)", "n_gpu_layers": "GPU layers",
                "n_batch": "batch"}


def system_memory_line() -> str:
    """Total/available RAM and CPU threads, from the same probe the loader uses."""
    try:
        from eli.core.hardware_profile import detect_hardware
        hw = detect_hardware()
        if not getattr(hw, "ram_gb", 0):
            return ""
        return (f"ram_total_gb: {hw.ram_gb:.1f}, ram_available_gb: "
                f"{hw.available_ram_gb:.1f}, cpu_threads_total: {hw.cpu_threads}")
    except Exception:
        return ""


def runtime_load_facts(snapshot: Dict[str, Any] | None,
                       settings: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """The requested-vs-loaded comparison, computed once, for every runtime surface.

    Derived from the snapshot's own requested/effective blocks (the same `runtime_load_gap` GPU_STATUS
    uses); `consistent` is True only when there is nothing to report. The tuner's stored
    recommendation is surfaced too, labelled as a fallback suggestion, not what loads.
    """
    snapshot = dict(snapshot or {})
    settings = dict(settings or {})
    try:
        from eli.cognition.context_synthesiser import runtime_load_gap
        gap = runtime_load_gap(dict(snapshot)) if snapshot else {}
    except Exception:
        gap = {}
    reduced = dict(gap.get("reduced") or {})
    eff = dict(gap.get("effective") or {})

    _free_at_load = snapshot.get("vram_free_mb_at_load")
    _held = str(snapshot.get("vram_held_by_others") or "")
    _why = "reduced to fit this machine's free memory"
    if _free_at_load is not None:
        _why += f" ({int(_free_at_load)} MB of VRAM was free at load"
        _why += f"; other programs held {_held})" if _held else ")"

    differences: list[str] = []
    above: list[str] = []
    for key, label in _LOAD_LABELS.items():
        pair = reduced.get(key)
        if pair:
            differences.append(
                f"{label}: requested {pair['requested']}, loaded {pair['effective']} — {_why}")

    cfg_keys = {"n_ctx": "n_ctx", "n_gpu_layers": "n_gpu_layers", "n_batch": "batch_size"}
    for key, cfg_key in cfg_keys.items():
        if key in reduced:
            continue
        try:
            configured = int(settings.get(cfg_key) or 0)
            loaded = int(eff.get(key) or 0)
        except Exception:
            continue
        if configured > 0 and loaded > 0 and configured != loaded:
            (above if loaded > configured else differences).append(
                f"{_LOAD_LABELS[key]}: saved setting {configured}, loaded {loaded}")

    tuner: Dict[str, Any] = {}
    for key, cfg_key in (("n_ctx", "hw_profile_n_ctx"),
                         ("n_gpu_layers", "hw_profile_n_gpu_layers"),
                         ("n_batch", "hw_profile_batch_size")):
        value = settings.get(cfg_key)
        if value not in (None, "", 0):
            tuner[key] = value

    return {
        "clamped": bool(reduced),
        "reduced": reduced,
        "vram_free_mb_at_load": _free_at_load,
        "vram_held_by_others": _held,
        "differences": differences,
        "above_request": above,
        "consistent": not differences,
        "tuner_recommendation": tuner,
        "tuner_note": (
            "The tuner's numbers are a stored suggestion (fallback), not what loaded: "
            "the operator's own values are used when they fit, and the loader "
            "reduces only what does not."
        ) if tuner else "",
        "max_tokens_note": (
            "settings max_tokens is a ceiling derived from the loaded ctx, not a "
            "per-call limit: each generation fits its own budget from the prompt "
            "size and reasoning mode."
        ),
    }


def count_words(n: int) -> str:
    """A parameter count as the runtime facts write it, and the claim check reads it back."""
    n = int(n or 0)
    if n >= 10 ** 9:
        return f"{n / 10 ** 9:.2f} billion"
    if n >= 10 ** 6:
        return f"{n / 10 ** 6:.1f} million"
    return f"{n:,}"


def _layers_on_gpu(n_gpu_layers: int, blocks: int) -> int:
    """Transformer blocks on a GPU for llama.cpp's layer count (eli/core/load_plan.Plan.layers_on_gpu):
    a count above the block count is every block and the output head."""
    if n_gpu_layers < 0:
        return blocks
    return max(0, min(blocks, n_gpu_layers - (1 if n_gpu_layers > blocks else 0)))


def model_line(snapshot: Dict[str, Any]) -> str:
    """What the loaded model is, from its file's header and tensor table (eli/core/gguf_sizes)."""
    path = str((snapshot or {}).get("model_path") or "")
    if not path:
        return ""
    name = Path(path).name
    try:
        from eli.core.gguf_sizes import model_facts
        facts = model_facts(path)
    except Exception:
        facts = None
    if facts is None:
        return f"The model file: {name} (its header could not be read)."
    words = (f"The model file: {name}, {facts.architecture} architecture, {facts.blocks} transformer layers plus the "
             f"output head (llama.cpp counts {facts.blocks + 1}), {count_words(facts.parameters)} parameters in all "
             f"(counted from its tensor table)")
    if facts.experts and facts.experts_used:
        words += (f"; a mixture of experts: each token goes through {facts.experts_used} of its {facts.experts} "
                  f"experts per layer, so {count_words(facts.active_parameters)} parameters take part in each token")
    if facts.trained_ctx:
        words += f"; trained on a context of {facts.trained_ctx:,} tokens"
    return words + "."


def placement_line(snapshot: Dict[str, Any], weights: Any = None) -> str:
    """Where the loaded model's layers and weights are: on the GPUs, on the CPU, how they are split
    between the cards, and the expert weights the plan keeps in RAM (the first that many layers')."""
    snap = dict(snapshot or {})
    if weights is None:
        try:
            from eli.core.gguf_sizes import weights as _weights
            weights = _weights(snap.get("model_path")) if snap.get("model_path") else None
        except Exception:
            weights = None
    eff = dict(snap.get("effective") or {})
    n = eff.get("n_gpu_layers", snap.get("n_gpu_layers"))
    if weights is None or n is None:
        return ""
    n = int(n)
    blocks = int(weights.blocks)
    on = _layers_on_gpu(n, blocks)
    kept = snap.get("moe_experts_in_ram_layers")
    kept = int(kept) if kept else (blocks if snap.get("moe_expert_offload") else 0)
    gpu = weights.gpu_bytes(n, experts_in_ram=kept)
    total = sum(weights.block_bytes) + sum(weights.expert_bytes) + weights.output_bytes
    words = (f"The model: {on} of its {blocks} layers on the GPUs{' and its output head' if n > blocks or n < 0 else ''}, "
             f"{blocks - on} on the CPU; {gpu / 2 ** 30:.1f} GB of its {total / 2 ** 30:.1f} GB of weights on the GPUs")
    if kept and sum(weights.expert_bytes):
        held = sum(weights.expert_bytes[:min(kept, blocks)])
        words += (f"; the expert weights of its first {min(kept, blocks)} layers stay in system RAM "
                  f"({held / 2 ** 20:,.0f} MB), so those experts run on the CPU")
    words += "."
    split = snap.get("tensor_split")
    devices = {int(d.get("index", i)): d for i, d in enumerate((snap.get("load_plan") or {}).get("devices") or [])
               if isinstance(d, dict)}
    if isinstance(split, (list, tuple)) and len(split) > 1 and any(float(x or 0) for x in split):
        share = sum(float(x or 0) for x in split)
        words += (f" Split between the cards (tensor_split {list(split)}): "
                  + ", ".join(f"GPU {i} {float(x) / share:.0%}" for i, x in enumerate(split)) + " of the GPU layers.")
    elif on and len(devices) == 1:
        split = [n if n >= 0 else blocks + 1]
    for i, d in sorted(devices.items()):
        layers = int(float(split[i])) if isinstance(split, (list, tuple)) and i < len(split) else None
        body = [f"{layers} layers"] if layers is not None else []
        body.append(f"{int(d.get('planned_mb') or 0):,} MB planned of the {int(d.get('free_mb') or 0):,} MB free "
                    f"when the plan was made ({int(d.get('total_mb') or 0):,} MB on the card)")
        words += f" {(str(d.get('name') or 'GPU') + ' ' + str(d.get('description') or '')).strip()}: {', '.join(body)}."
    return words


def current_load_report() -> Dict[str, Any]:
    """The loader's report of the load in force (gguf_inference.get_effective_runtime_report), {} unread."""
    try:
        from eli.cognition.gguf_inference import get_effective_runtime_report
        return dict(get_effective_runtime_report() or {})
    except Exception:
        return {}


def load_record_lines(snapshot: Dict[str, Any] | None = None, *, placement: bool = True) -> list[str]:
    """What ELI's model and its load are, for a question about ELI's own speed, model, hardware or load,
    and for the claim check of the answer: the model file's own facts, where each part of it went, the
    context and why, what was asked and what loaded, and every note the load plan made. From the loader's
    report of the load in force (gguf_inference.get_effective_runtime_report); nothing here is guessed.
    `placement=False` leaves out where the layers are, for a surface that says it already (GPU_STATUS)."""
    snap = dict(snapshot) if snapshot is not None else current_load_report()
    if not snap.get("loaded", bool(snap.get("model_path"))):
        return ["No model is loaded now."] if snap else []
    lines = [x for x in (model_line(snap), placement_line(snap) if placement else "") if x]
    eff = dict(snap.get("effective") or {})
    req = dict(snap.get("requested") or {})
    ctx = int(eff.get("n_ctx") or snap.get("n_ctx") or 0)
    k, v = str(snap.get("cache_type_k") or "f16"), str(snap.get("cache_type_v") or snap.get("cache_type_k") or "f16")
    plan = dict(snap.get("load_plan") or {})
    if ctx:
        lines.append(f"Loaded with: context {ctx:,} tokens, batch {int(eff.get('n_batch') or snap.get('n_batch') or 0)}, "
                     f"{int(eff.get('n_threads') or snap.get('n_threads') or 0)} threads, KV cache {k}"
                     + (f"/{v}" if v != k else "") + f", flash attention {'on' if snap.get('flash_attn') else 'off'}"
                     + (f"; the plan was {'measured by llama.cpp' if plan.get('measured') else 'estimated from the file'}"
                        if plan else "") + ".")
    if req:
        gl = int(req.get("n_gpu_layers") if req.get("n_gpu_layers") is not None else -1)
        lines.append(f"Asked for: context {int(req.get('n_ctx') or 0):,}, GPU layers "
                     f"{'all' if gl < 0 else gl}, batch {int(req.get('n_batch') or 0)} (after the plan's checks; "
                     f"the loader's notes below say what it changed and why).")
    notes = [str(x).strip() for x in (plan.get("notes") or []) if str(x).strip()]
    if notes:
        lines.append("What the load plan noted: " + "; ".join(notes) + ".")
    held = str(snap.get("vram_held_by_others") or "")
    if held:
        lines.append(f"Other programs held GPU memory when it loaded: {held}.")
    return lines


def _safe_getattr(obj: Any, names: list[str]) -> Any:
    for name in names:
        try:
            val = getattr(obj, name, None)
            if val is not None:
                return val
        except Exception:
            continue
    return None


