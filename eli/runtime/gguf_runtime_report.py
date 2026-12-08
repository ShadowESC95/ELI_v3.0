"""Portable GGUF / inference diagnostics — model-agnostic, path-agnostic.

Answers grounded questions about load compatibility, runtime version, and the
executor failure log without hardcoding user names, machine paths, or model IDs.
All DB paths come from ``eli.core.paths``; model checks read the GGUF header.
"""
from __future__ import annotations

import sqlite3
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)


def _ts_fmt(ts) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(ts or "")


def query_executor_failures(*, limit: int = 50) -> List[Dict[str, Any]]:
    """Open failures from agent.sqlite3 (executor post-dispatch), portable."""
    try:
        from eli.core.paths import agent_db_path
        db = Path(agent_db_path())
    except Exception:
        log.debug("agent_db_path unavailable", exc_info=True)
        return []
    if not db.is_file():
        return []
    limit = max(1, min(int(limit or 50), 200))
    try:
        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        try:
            if not con.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='failures'"
            ).fetchone():
                return []
            rows = con.execute(
                """
                SELECT id, ts, timestamp, command, error, source, status,
                       COALESCE(occurrence_count, 1) AS occurrence_count
                FROM failures
                WHERE COALESCE(status, 'open') NOT IN ('resolved', 'closed')
                ORDER BY COALESCE(timestamp, ts, id) DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            con.close()
    except Exception:
        log.debug("failure log query failed", exc_info=True)
        return []


def _categorize_failure(row: Dict[str, Any]) -> str:
    cmd = str(row.get("command") or "")
    err = str(row.get("error") or "")
    if cmd.startswith("PLAY_MEDIA"):
        return "PLAY_MEDIA (Spotify unreachable / bad query)"
    if "Unsupported executor action" in err:
        return "Unsupported executor action (router alias not implemented)"
    if cmd.startswith("ANALYZE_PDF"):
        return "ANALYZE_PDF (path parse / not a PDF)"
    if cmd.startswith("MOUSE_CONTROL"):
        return "MOUSE_CONTROL (invalid command)"
    if cmd.startswith("SMART_HOME") or cmd.strip() == "turn off light":
        return "SMART_HOME (no device configured)"
    if cmd.startswith("SHELL_EXEC"):
        return "SHELL_EXEC"
    if cmd.startswith("CHECK_JOB"):
        return "CHECK_JOB (missing job id)"
    if cmd.startswith("GENERATE_DOCUMENT") or "Document generation failed" in err:
        return "Document generation (GGUF unavailable or empty output)"
    if "GGUF" in err.upper():
        return "GGUF inference"
    return "Other executor failure"


def format_failure_log_report(*, limit: int = 50, last_only: bool = False) -> str:
    """Grounded executor-failure audit — NOT GGUF console empty-response events."""
    rows = query_executor_failures(limit=1 if last_only else limit)
    try:
        from eli.core.paths import agent_db_path
        db_path = str(agent_db_path())
    except Exception:
        db_path = "agent.sqlite3"

    if not rows:
        return (
            "Executor failure log (agent.sqlite3 → failures table):\n"
            f"- database: {db_path}\n"
            "- open failures: 0\n\n"
            "Note: this table records executor actions that returned ok=false "
            "(e.g. Spotify unreachable, unsupported action aliases). It does NOT "
            "store GGUF inference console lines such as 'empty response after retry' — "
            "those appear in the terminal log and in runtime_snapshot / load errors."
        )

    cats = Counter(_categorize_failure(r) for r in rows)
    lines = [
        "Executor failure log (agent.sqlite3 → failures table):",
        f"- database: {db_path}",
        f"- open failures shown: {len(rows)}",
        "",
        "Category summary:",
    ]
    for name, count in cats.most_common():
        lines.append(f"  • {count} × {name}")
    lines.append("")
    lines.append("Entries (newest first):")

    for i, r in enumerate(rows, 1):
        cmd = str(r.get("command") or "")[:72]
        err = str(r.get("error") or "").replace("\n", " ")[:140]
        when = _ts_fmt(r.get("timestamp") or r.get("ts"))
        occ = int(r.get("occurrence_count") or 1)
        occ_s = f" (×{occ})" if occ > 1 else ""
        lines.append(f"  {i}. [{when}] {cmd}")
        lines.append(f"     → {err}{occ_s}")

    lines.append("")
    lines.append(
        "These are distinct from GGUF load/inference errors. For model load "
        "compatibility and empty-response diagnosis, ask for a GGUF diagnostics report."
    )
    return "\n".join(lines)


def format_gguf_diagnostics_report(
    *,
    question: str = "",
    model_path: Optional[str] = None,
) -> str:
    """Live GGUF runtime, compatibility preflight, and last load error."""
    from eli.cognition.model_load_diagnostics import (
        MIN_MODERN_ARCH_VERSION,
        gguf_architecture,
        gpu_pack_is_too_old,
        installed_llama_version,
        installed_llama_version_tuple,
        preflight_gguf_model,
    )

    lines: List[str] = ["GGUF diagnostics (live, portable):"]

    ver = installed_llama_version()
    ver_t = installed_llama_version_tuple()
    lines.append(f"- llama-cpp-python: {ver}")
    if gpu_pack_is_too_old():
        lines.append(
            "- active runtime: downloaded GPU pack is older than the bundled runtime "
            f"(needs >={'.'.join(map(str, MIN_MODERN_ARCH_VERSION))} for Nemotron / hybrid SSM). "
            "Try ELI_DISABLE_GPU_PACK=1 for one run, or reinstall the GPU pack."
        )
    min_ver = ".".join(map(str, MIN_MODERN_ARCH_VERSION))
    if ver_t and ver_t < MIN_MODERN_ARCH_VERSION:
        lines.append(
            f"- runtime note: installed {ver} is below {min_ver}, and is not ELI's own build, which "
            "hybrid attention+SSM and Nemotron architectures need. From source it is installed with "
            "`python scripts/eli_env.py llama <ELI folder>` (built from packaging/llama_source.py; "
            "PyPI's llama-cpp-python is not it)."
        )

    # Loaded / configured model
    snap_model = ""
    load_err = ""
    try:
        from eli.runtime.deterministic_grounding_gate import _inference_runtime_lines
        lines.append("")
        lines.append(_inference_runtime_lines())
    except Exception:
        log.debug("inference runtime block unavailable", exc_info=True)

    try:
        from eli.cognition import gguf_inference as gi
        ov = gi.get_live_runtime_override() or gi.get_last_load_params() or {}
        if ov.get("model_path"):
            snap_model = str(ov.get("model_name") or ov.get("model_path"))
        load_err = str(getattr(gi, "_last_load_error", "") or "").strip()
    except Exception:
        log.debug("gguf_inference state unavailable", exc_info=True)

    # Optional explicit model path the user asked about
    check_paths: List[Path] = []
    if model_path:
        check_paths.append(Path(str(model_path)).expanduser())
    else:
        try:
            from eli.cognition.gguf_inference import get_model_path
            mp = get_model_path()
            if mp:
                check_paths.append(Path(str(mp)).expanduser())
        except Exception:
            log.debug("get_model_path unavailable", exc_info=True)
        try:
            from eli.core.runtime_settings import load_settings
            settings = load_settings() or {}
            for key in ("bundled_model_path", "custom_model_path", "model_path", "gguf_model_path"):
                raw = settings.get(key)
                if raw:
                    p = Path(str(raw)).expanduser()
                    if p not in check_paths:
                        check_paths.append(p)
        except Exception:
            log.debug("settings model paths unavailable", exc_info=True)

    if load_err:
        lines.extend(["", "Last GGUF load error on this session:", f"  {load_err[:800]}"])

    compat_blocks: List[str] = []
    for p in check_paths:
        if not p.is_file():
            continue
        arch = gguf_architecture(p) or "unknown"
        pre = preflight_gguf_model(p)
        block = [f"Model file: {p.name}", f"  architecture (from GGUF header): {arch}"]
        if pre:
            block.append(f"  preflight: WILL NOT LOAD on this runtime — {pre[:500]}")
        else:
            block.append("  preflight: architecture appears compatible with this runtime")
        compat_blocks.append("\n".join(block))

    if compat_blocks:
        lines.extend(["", "Model compatibility (header-based, not filename guesses):"])
        lines.extend(compat_blocks)

    lines.extend([
        "",
        "Common GGUF inference failures (console, not in failures table):",
        "  • 'unknown model architecture' — the file is newer than this ELI's llama.cpp; a newer ELI "
        "may run it (ELI's llama.cpp is its own build, not PyPI's)",
        "  • 'missing tensor … ssm_conv1d' — hybrid SSM model on old runtime or stale GPU pack",
        "  • 'Empty after cleaning' / 'empty response after retry' — thinking model burned "
        "the token budget inside a reasoning block, or generation was aborted during shutdown",
        "  • Slow replies with few output tokens — requested GPU layers exceed VRAM; effective "
        "layers run partly on CPU (see requested vs effective in inference runtime above)",
    ])

    q = (question or "").strip()
    if q:
        lines.extend(["", f"Question context: {q[:200]}"])
    return "\n".join(lines)


# ── every model file, checked: what it is, whether it opens, and when asked, whether it answers ─────────────
# Run on any machine, with any models: the folders are ELI's own (eli.core.model_folders), the load plan is
# the load planner's for the cards and memory this machine has, and the answers are judged by the same
# checks a reply in chat goes through (eli.cognition.reply_check).

_SYSTEM = "You are a helpful assistant. Answer briefly and directly."
# (what is asked, what the answer must contain); the last asks about the one before it, as ELI carries a
# conversation: the earlier turns folded into the prompt
_TURNS = (
    ("Hello! Say hello back in one short sentence.", None),
    ("What is 17 plus 25? Answer with the number only.", "42"),
    ("And that number doubled? Answer with the number only.", "84"),
)
# a reasoning model's markers left in what is shown
_MARKERS = ("<think>", "</think>", "<thought>", "</thought>", "<|channel|>", "<|start|>", "<|end|>",
            "<|im_end|>", "<|eot_id|>", "<end_of_turn>")


def model_files(folders: Optional[Iterable] = None) -> List[Path]:
    """Every GGUF in `folders` (ELI's model folders when none are given), each model once: a split model by
    its first part."""
    from eli.core.gguf_sizes import is_later_part
    if folders is None:
        from eli.core.model_folders import model_folders
        folders = model_folders()
    seen, out = set(), []
    for folder in folders:
        try:
            found = sorted(Path(str(folder)).expanduser().rglob("*.gguf"))
        except OSError:
            continue
        for p in found:
            key = str(p.resolve())
            if key in seen or is_later_part(p):
                continue
            seen.add(key)
            out.append(p)
    return out


def model_profile(path) -> Dict[str, Any]:
    """What one model file is and whether this ELI's llama.cpp opens it: read from the file, and asked of
    llama.cpp with nothing allocated (model_load_diagnostics.cannot_run). No weights are loaded."""
    from eli.cognition.model_identity import read_gguf_identity
    from eli.cognition.model_load_diagnostics import cannot_run, installed_llama_version, not_a_chat_model_message
    from eli.core import load_plan
    from eli.core.gguf_sizes import model_bytes, model_facts
    p = Path(str(path))
    who = read_gguf_identity(p)
    facts = model_facts(p)
    refused = not_a_chat_model_message(p) or cannot_run(p)
    return {
        "model": p.name, "path": str(p), "size_bytes": model_bytes(p),
        "architecture": who.get("architecture") or "", "family": who.get("family") or "",
        "kind": who.get("not_chat") or "chat model",
        "chat_template": bool(who.get("template")), "thinking": bool(who.get("thinking")),
        "trained_ctx": facts.trained_ctx if facts else 0,
        "parameters": facts.parameters if facts else 0,
        "active_parameters": facts.active_parameters if facts else 0,
        "runtime": f"llama-cpp-python {installed_llama_version() or 'unknown'}",
        # whether llama.cpp itself was asked: without a runtime to ask, "opens" is the file's word only
        "open_checked": bool(load_plan._runtime_ready()),
        "opens": not refused, "why_not": refused,
    }


def _free_memory() -> Dict[str, Any]:
    """Free memory as read now: each card's, by its index, and the RAM's."""
    try:
        from eli.core.hardware_profile import detect_hardware
        hw = detect_hardware(force=True)
        return {"gpus_free_mb": {str(g.get("index")): int(g.get("free_mb") or 0) for g in (hw.gpus or [])},
                "ram_free_mb": int(float(hw.available_ram_gb) * 1024)}
    except Exception:
        log.debug("free memory unreadable", exc_info=True)
        return {}


def _used(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    gpus = {k: before.get("gpus_free_mb", {}).get(k, 0) - v for k, v in after.get("gpus_free_mb", {}).items()}
    return {"gpus_mb": gpus, "ram_mb": int(before.get("ram_free_mb", 0)) - int(after.get("ram_free_mb", 0))}


def _ask(gi, asked: str, history: List[Dict[str, str]], max_tokens: int) -> Dict[str, Any]:
    """One turn through ELI's own call layer, streamed: the reply, how it came and how fast."""
    import time
    t0 = time.perf_counter()
    first, pieces, text = None, 0, ""
    for chunk in gi.generate(messages=history + [{"role": "user", "content": asked}], system=_SYSTEM,
                             max_tokens=max_tokens, temperature=0.2, stream=True):
        piece = str(chunk.get("response") or chunk.get("token") or "") if isinstance(chunk, dict) else str(chunk or "")
        if not piece:
            continue
        if first is None:
            first = time.perf_counter() - t0
        pieces += 1
        text += piece
    took = time.perf_counter() - t0
    try:
        tokens = len(gi._llm.tokenize(text.encode("utf-8"), add_bos=False)) if text else 0
    except Exception:
        tokens = 0
    writing = took - (first or 0.0)
    return {"asked": asked, "said": text.strip(), "pieces": pieces, "seconds": round(took, 2),
            "first_piece_s": round(first, 2) if first is not None else None, "tokens": tokens,
            "tokens_per_s": round(tokens / writing, 1) if tokens and writing > 0 else None}


def run_model(path, *, max_tokens: int = 2048) -> Dict[str, Any]:
    """Load one model as ELI would on this machine (the load planner decides where it goes), hold a short
    conversation with it through ELI's own call layer (its chat template, the Think button's setting, streamed)
    and let it go: what loaded where, how long each step took, what it used, and what was wrong."""
    import time
    from eli.cognition import gguf_inference as gi
    from eli.cognition import reply_check
    out = model_profile(path)
    out.update({"loaded": False, "turns": [], "problems": []})
    if not out["opens"]:
        out["problems"].append(out["why_not"])
        return out
    before = _free_memory()
    t0 = time.perf_counter()
    try:
        gi.load_model(force_reload=True, request=gi.load_request(path))
    except Exception as exc:
        out["problems"].append(f"load: {type(exc).__name__}: {exc}"[:800])
        return out
    finally:
        out["load_s"] = round(time.perf_counter() - t0, 2)
    out["loaded"] = True
    out["placement"] = {k: v for k, v in (gi.get_live_runtime_override() or {}).items()
                        if isinstance(v, (str, int, float, bool)) or v is None}
    out["memory_used"] = _used(before, _free_memory())
    history: List[Dict[str, str]] = []
    try:
        for n, (asked, expected) in enumerate(_TURNS, 1):
            try:
                turn = _ask(gi, asked, history, max_tokens)
            except Exception as exc:
                out["problems"].append(f"turn {n}: {type(exc).__name__}: {exc}"[:600])
                break
            out["turns"].append(turn)
            said = turn["said"]
            wrong = reply_check.problem(said, asked)
            if wrong:
                out["problems"].append(f"turn {n}: the reply was {wrong}: {said[:120]!r}")
            left = [m for m in _MARKERS if m in said]
            if left:
                out["problems"].append(f"turn {n}: the reply shows the model's markers {left}")
            if expected and expected not in said:
                out["problems"].append(f"turn {n}: asked for {expected}, said {said[:120]!r}")
            if turn["pieces"] <= 1 and len(said) > 40:
                out["problems"].append(f"turn {n}: the reply came in one piece, not streamed")
            history += [{"role": "user", "content": asked}, {"role": "assistant", "content": said}]
    finally:
        t1 = time.perf_counter()
        try:
            gi.unload_model()
        except Exception as exc:
            out["problems"].append(f"unload: {type(exc).__name__}: {exc}"[:300])
        out["unload_s"] = round(time.perf_counter() - t1, 2)
        out["memory_left"] = _used(before, _free_memory())
    out["works"] = out["loaded"] and not out["problems"]
    return out


def _main(argv: Optional[List[str]] = None) -> int:
    """python -m eli.runtime.gguf_runtime_report [--run] [--only NAME ...] [FOLDER ...]

    Every GGUF in the folders given (ELI's model folders when none are): what it is and whether this ELI's
    llama.cpp opens it, one JSON line each. --run loads each one that opens, holds a short conversation with
    it and lets it go before the next (it takes a while, and the cards and memory it uses)."""
    import argparse
    import json
    ap = argparse.ArgumentParser(prog="python -m eli.runtime.gguf_runtime_report")
    ap.add_argument("folders", nargs="*")
    ap.add_argument("--run", action="store_true", help="load each model that opens and talk with it")
    ap.add_argument("--only", action="append", default=[], help="only files whose name holds this (repeatable)")
    args = ap.parse_args(argv)
    files = model_files(args.folders or None)
    if args.only:
        files = [f for f in files if any(o.lower() in f.name.lower() for o in args.only)]
    for f in files:
        row = run_model(f) if args.run else model_profile(f)
        print(json.dumps(row, ensure_ascii=False, default=str), flush=True)
    return 0


__all__ = [
    "format_failure_log_report",
    "format_gguf_diagnostics_report",
    "model_files",
    "model_profile",
    "query_executor_failures",
    "run_model",
]


if __name__ == "__main__":
    raise SystemExit(_main())
