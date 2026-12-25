"""Introspection effector: runtime/status/audit report dispatch.

The report/format helpers stay in the executor and are reached through a lazy import of it. What a
GPU reading means is system_intel's (gpu_use_facts).
"""
from __future__ import annotations

import json
import re

from eli.utils.log import get_logger

log = get_logger(__name__)


def _ex():
    from eli.execution import executor_enhanced as _e
    return _e


def _h_image_status(a, args):
    try:
        from eli.runtime.evidence_ledger import status_evidence
        query = ""
        if isinstance(args, dict):
            query = str(args.get("query") or args.get("message") or args.get("text") or "")
        rep = status_evidence(query or "image status")
        txt = "Image/status evidence packet:\n" + json.dumps(rep, indent=2, ensure_ascii=False, default=str)
        return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}
    except Exception as _e:
        msg = f"Image/status evidence failed: {_e!r}"
        return {'ok': False, 'action': a, 'error': repr(_e), 'content': msg, 'response': msg}


def _h_runtime_audit(a, args):
    e = _ex(); rep = e._runtime_audit_report(); txt = e._format_runtime_audit(rep)
    return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_import_audit(a, args):
    e = _ex(); rep = e._import_audit_report(); txt = e._format_import_audit(rep)
    return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_diagnose_wrappers(a, args):
    e = _ex(); rep = e._diagnose_executor_wrappers(); txt = e._format_executor_wrappers(rep)
    return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_resolve_runtime_paths(a, args):
    e = _ex(); rep = e._resolve_runtime_paths_report(); txt = e._format_runtime_paths(rep)
    return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_explain_all_reasoning_modes(a, args):
    e = _ex(); rep = e._explain_all_reasoning_modes_report(); txt = e._format_all_reasoning_modes(rep)
    return {'ok': bool(rep.get('ok', True)), 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_explain_memory_runtime(a, args):
    e = _ex(); rep = e._explain_memory_runtime_report(); txt = e._format_memory_runtime(rep)
    return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_explain_cognition_runtime(a, args):
    _args = args if isinstance(args, dict) else {}
    e = _ex(); rep = e._explain_cognition_runtime_report(_args); txt = e._format_cognition_runtime(rep, _args)
    return {'ok': bool(rep.get('ok', True)), 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_runtime_status(a, args):
    e = _ex(); rep = e._runtime_status_report(); txt = e._format_runtime_status(rep)
    ok = bool(rep.get('ok', True))
    return {'ok': ok, 'action': a, 'report': rep, 'content': txt, 'response': txt, 'grounded': ok,
            'evidence_used': ok, 'evidence_source': 'runtime_status_live_runtime_telemetry'}


_READING_WORDS = frozenset(("show", "check", "give", "tell", "me", "my", "your", "the", "and", "of", "on", "in",
                            "what", "what's", "whats", "is", "are", "current", "now", "please", "status", "stats",
                            "usage", "use", "gpus", "gpu's", "card", "cards", "temp", "how", "hot", "report",
                            "gpu", "vram", "memory", "temperature", "power", "utilisation", "utilization",
                            "driver", "free", "used", "nvidia"))


def _asks_about_the_reading(question: str, report_text: str) -> bool:
    """Whether the message asks something of the GPU reading, not for the reading alone."""
    labels = {w for line in str(report_text or "").splitlines() for w in
              re.findall(r"[a-z0-9']+", line.split(":", 1)[0].lower())}
    said = re.findall(r"[a-z0-9']+", str(question or "").lower())
    return any(w not in labels and w not in _READING_WORDS for w in said)


def _h_gpu_status(a, args):
    """GPU status: the reading, each card on its own, whether ELI was generating when it was read and
    what the cards did while it last generated, and how the model is split between cards and CPU
    (system_intel.gpu_use_facts). Asked something about the reading, the result says it is to be
    answered in words from these facts (explain_in_words), not shown as the dump."""
    e = _ex(); rep = e._gpu_status_report()
    from eli.execution.effectors.system_intel import gpu_use_facts
    use = gpu_use_facts(rep)
    text = str(rep.get('content') or '')
    if use["lines"]:
        text = (text + "\n\nGPU use:\n" + "\n".join(use["lines"])).strip()
    question = str((args or {}).get("question") or (args or {}).get("query") or "") if isinstance(args, dict) else ""
    explain = bool(question) and _asks_about_the_reading(question, rep.get('content') or '')
    from eli.cognition.self_claims import speed_record
    timed = speed_record(question) if question else ""
    if timed:
        text = f"{text}\n\n{timed}"
    out = {'ok': bool(rep.get('ok', False)), 'action': a, 'report': rep, 'gpu_use': use,
           'content': text, 'response': text}
    if explain:
        out['explain_in_words'] = True
        out['question'] = question
    return out


def _h_memory_status(a, args):
    """What ELI's memory holds, by the part asked (`memory_scope`): how sound it is, what kinds of things are in
    it, how many, what it worked on lately; with none asked, the whole status and the database's tables."""
    args = args if isinstance(args, dict) else {}
    scope = str(args.get("memory_scope") or "").strip().lower()
    e = _ex()
    if scope == "health":
        from eli.memory.memory_truth import format_memory_truth, memory_truth_report
        txt = format_memory_truth(memory_truth_report())
        return {'ok': True, 'action': a, 'evidence_source': 'memory_truth', 'content': txt, 'response': txt}
    if scope == "contents":
        from eli.cognition.grounded_status import format_memory_inventory
        txt = format_memory_inventory()
        return {'ok': True, 'action': a, 'evidence_source': 'memory_inventory', 'content': txt, 'response': txt}
    if scope == "count_only":
        return e._eli_memory_count_evidence()
    if scope == "recent_processing":
        rep = e._eli_recent_mem_v2_clean_report(e._eli_recent_memory_processing_report(str(args.get("question") or "")))
        txt = e._eli_recent_mem_v2_content(rep)
        return {'ok': bool(rep.get('ok')), 'action': a, 'evidence_source': 'recent_memory_processing_sqlite_clean_v2',
                'report': rep, 'content': txt, 'response': txt}
    rep = e._memory_status_report(); txt = e._format_memory_status(rep)
    try:
        txt += '\n\n' + e._get_db_schema_evidence()
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    return {'ok': bool(rep.get('ok', True)), 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_cognition_status(a, args):
    e = _ex(); rep = e._cognition_status_report(); txt = e._format_cognition_status(rep)
    return {'ok': bool(rep.get('ok', True)), 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_gui_runtime_audit(a, args):
    _q = ""
    if isinstance(args, dict):
        _q = str(args.get("question") or args.get("message") or args.get("text") or "")
    e = _ex(); rep = e._gui_runtime_audit_report(_q); txt = e._format_gui_runtime_audit(rep)
    return {'ok': True, 'action': a, 'report': rep, 'content': txt, 'response': txt}


def _h_orchestration_status(a, args):
    try:
        from eli.cognition.agent_bus import orchestration_snapshot
        snap = orchestration_snapshot()
        lines = [
            f"Agent orchestration ({snap.get('engine')}): "
            f"{snap.get('count')} agents, critical path {snap.get('critical_path')} layer(s).",
            "Execution layers (each runs in parallel):",
        ]
        for i, layer in enumerate(snap.get("execution_layers") or []):
            lines.append(f"  layer {i}: {', '.join(layer)}")
        if snap.get("dependencies"):
            lines.append("Dependencies: " + "; ".join(
                f"{k}←{','.join(v)}" for k, v in snap["dependencies"].items()))
        last = snap.get("last_run")
        if last:
            lines.append(f"Last run: ok={last.get('ok')} "
                         f"{last.get('seconds')}s, failed={last.get('failed')}, "
                         f"skipped={last.get('skipped')}")
        msg = "\n".join(lines)
        return {"ok": True, "action": a, "content": msg, "response": msg,
                "evidence_source": "agent_orchestrator", "result": snap}
    except Exception as e:
        msg = f"ORCHESTRATION_STATUS failed: {e}"
        return {"ok": False, "action": a, "error": str(e), "content": msg, "response": msg}


def _h_eli_identity_audit(a, args):
    try:
        from eli.runtime.eli_identity_audit import (
            build_eli_identity_audit,
            format_eli_identity_audit,
        )

        report = build_eli_identity_audit(str(args.get("question") or args.get("query") or ""))
        text = format_eli_identity_audit(report)
        return {
            "ok": bool(report.get("ok", True)),
            "action": a,
            "report": report,
            "content": text,
            "response": text,
            "evidence_source": "eli_identity_audit_local_verified_matrix_v1",
        }
    except Exception as e:
        msg = f"ELI identity audit failed: {type(e).__name__}: {e}"
        return {"ok": False, "action": a, "error": str(e), "content": msg, "response": msg}


def _h_codebase_graph(a, args):
    """ELI answers questions about its OWN architecture from the live import graph of
    its source (codebase_graph.py) — grounded in what the code actually imports, never
    hand-drawn. The user's phrasing resolves component names against the real graph."""
    try:
        from eli.runtime import codebase_graph as _cg
        question = str((args or {}).get("question") or (args or {}).get("text") or "").strip()
        msg = _cg.explain(question)
        return {"ok": True, "action": a, "content": msg, "response": msg,
                "evidence_source": "codebase_graph",
                "result": {"graph": _cg.build_graph(), "question": question}}
    except Exception as e:
        msg = f"CODEBASE_GRAPH failed: {type(e).__name__}: {e}"
        return {"ok": False, "action": a, "error": str(e), "content": msg, "response": msg}


def _h_autopilot_debug(a, args):
    """Turn a pasted traceback / pytest failure into a grounded plan — root cause,
    affected files, suspect commits (git), rollback plan, patch plan (relevance-filtered
    code_examiner scan), validation commands. Assembles existing parts; invents nothing."""
    try:
        from eli.runtime import autopilot_debugger as _dbg
        _a = args or {}
        error_text = str(_a.get("error_text") or _a.get("text")
                         or _a.get("traceback") or _a.get("query") or "")
        targets = _a.get("targets") or _a.get("files") or []
        if isinstance(targets, str):
            targets = [t.strip() for t in targets.split(",") if t.strip()]
        apply = bool(_a.get("apply") or _a.get("fix"))
        verify = bool(_a.get("verify") or _a.get("reproduce"))
        if apply or verify:
            trace = _dbg.resolve(error_text=error_text, targets=list(targets), apply=apply)
            msg = _dbg.format_resolution(trace)
            return {"ok": True, "action": a, "content": msg, "response": msg,
                    "evidence_source": "autopilot_debugger", "result": trace}
        verdict = _dbg.diagnose(error_text=error_text, targets=list(targets),
                                run_tests=bool(_a.get("run_tests")))
        msg = _dbg.format_report(verdict)
        return {"ok": True, "action": a, "content": msg, "response": msg,
                "evidence_source": "autopilot_debugger", "result": verdict}
    except Exception as e:
        msg = f"AUTOPILOT_DEBUG failed: {type(e).__name__}: {e}"
        return {"ok": False, "action": a, "error": str(e), "content": msg, "response": msg}


def _h_explain_gguf_diagnostics(a, args):
    from eli.runtime.gguf_runtime_report import format_gguf_diagnostics_report
    _a = args if isinstance(args, dict) else {}
    txt = format_gguf_diagnostics_report(question=str(_a.get("question") or _a.get("message") or ""),
                                         model_path=_a.get("model_path"))
    return {'ok': True, 'action': a, 'content': txt, 'response': txt, 'grounded': True}


def _h_explain_failure_log(a, args):
    """What has worked and what has not, by action and target, with the causes and what worked instead
    (runtime/action_outcomes): ELI's own record of its abilities, in words, ahead of the raw failure log.
    Asked what works (scope "outcomes"), that is the answer; asked for the log, it comes first."""
    from eli.runtime.gguf_runtime_report import format_failure_log_report
    _a = args if isinstance(args, dict) else {}
    try:
        from eli.runtime.action_outcomes import report as _outcomes_report
        told = _outcomes_report()["words"]
    except Exception:
        log.debug("action outcomes unavailable", exc_info=True)
        told = ""
    if str(_a.get("scope") or "") == "outcomes":
        txt = told or "No action has run here lately, so there is nothing to say about what works."
        return {'ok': True, 'action': a, 'content': txt, 'response': txt, 'grounded': True}
    txt = format_failure_log_report(limit=int(_a.get("limit") or 50), last_only=False)
    if told:
        txt = told + "\n\n" + txt
    return {'ok': True, 'action': a, 'content': txt, 'response': txt, 'grounded': True}


def _h_explain_last_failure(a, args):
    """The grounded failure record (runtime/grounded_remediation), which also offers its repair, else
    the newest entry of the failure log."""
    from eli.runtime.gguf_runtime_report import format_failure_log_report
    _a = args if isinstance(args, dict) else {}
    try:
        from eli.runtime import grounded_remediation as _gr
        said = _gr.explain_last_failure(str(_a.get("subject") or _a.get("query") or "") or None)
        if said and "no grounded failure record" not in said.lower():
            return _gr.as_executor_result(said, ok=True)
    except Exception:
        log.debug("grounded_remediation explain_last_failure unavailable", exc_info=True)
    txt = format_failure_log_report(limit=10, last_only=True)
    return {'ok': True, 'action': a, 'content': txt, 'response': txt, 'grounded': True}


def _h_reasoning_mode_status(a, args):
    """The reasoning mode this turn runs in, and what it does."""
    from eli.runtime.reasoning_status import current_reasoning_mode_text
    msg = current_reasoning_mode_text()
    return {"ok": True, "action": a, "content": msg, "response": msg}


def _h_routing_fault_explain(a, args):
    """Why a message was sent where it was, from the routing trace."""
    from eli.runtime.personal_memory_deep_response import build_routing_fault_explanation
    msg = build_routing_fault_explanation(str((args or {}).get("question") or ""))
    return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "routing_trace"}


def _h_name_source_audit(a, args):
    """Where each name ELI holds for the user came from."""
    from eli.runtime.user_visible_response_surface import format_name_source_audit
    msg = format_name_source_audit(str((args or {}).get("question") or ""))
    return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "local_identity_sources"}


def _h_explain_last_response(a, args):
    """Why the last reply was what it was: its trace (what was said and to what, the route, how sure ELI was, the
    agents and the plan), then the recent dispatch and event telemetry."""
    from eli.runtime.last_trace import load_last_trace, runtime_telemetry_text, trace_header_line, trace_text
    trace = load_last_trace()
    telemetry = runtime_telemetry_text()
    msg = "\n\n".join(p for p in (trace_header_line(trace), trace_text(trace), telemetry) if p)
    return {"ok": bool(trace) or bool(telemetry), "action": a, "content": msg, "response": msg, "report": trace,
            "evidence_source": "last_trace+telemetry"}


from eli.execution.effectors.registry import register as _register

for _action, _fn in {
    "IMAGE_STATUS": _h_image_status,
    "RUNTIME_AUDIT": _h_runtime_audit,
    "IMPORT_AUDIT": _h_import_audit,
    "DIAGNOSE_WRAPPERS": _h_diagnose_wrappers,
    "RESOLVE_RUNTIME_PATHS": _h_resolve_runtime_paths,
    "EXPLAIN_ALL_REASONING_MODES": _h_explain_all_reasoning_modes,
    "EXPLAIN_MEMORY_RUNTIME": _h_explain_memory_runtime,
    "EXPLAIN_COGNITION_RUNTIME": _h_explain_cognition_runtime,
    "RUNTIME_STATUS": _h_runtime_status,
    "GPU_STATUS": _h_gpu_status,
    "MEMORY_STATUS": _h_memory_status,
    "COGNITION_STATUS": _h_cognition_status,
    "EXPLAIN_GGUF_DIAGNOSTICS": _h_explain_gguf_diagnostics,
    "EXPLAIN_FAILURE_LOG": _h_explain_failure_log,
    "EXPLAIN_LAST_FAILURE": _h_explain_last_failure,
}.items():
    _register(_action, _fn)

_register("GUI_RUNTIME_AUDIT", _h_gui_runtime_audit)
_register("REASONING_MODE_STATUS", _h_reasoning_mode_status)
_register("ROUTING_FAULT_EXPLAIN", _h_routing_fault_explain)
_register("NAME_SOURCE_AUDIT", _h_name_source_audit)
_register("EXPLAIN_LAST_RESPONSE", _h_explain_last_response)

_register("ORCHESTRATION_STATUS", _h_orchestration_status)
_register("ELI_IDENTITY_AUDIT", _h_eli_identity_audit)
_register("CODEBASE_GRAPH", _h_codebase_graph)
_register("AUTOPILOT_DEBUG", _h_autopilot_debug)
