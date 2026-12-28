from __future__ import annotations

from pathlib import Path
from typing import Any, Dict
import json
import logging
import os
import time

from eli.core.paths import get_paths

log = logging.getLogger(__name__)
_SESSION_PID = os.getpid()


def trace_path() -> Path:
    override = os.environ.get("ELI_LAST_TRACE_PATH")
    p = Path(override).expanduser().resolve() if override else (
        Path(get_paths().artifacts_dir) / "runtime" / "last_trace.json"
    )
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def save_last_trace(payload: Dict[str, Any]) -> Path:
    data = dict(payload or {})
    data["saved_at"] = time.time()
    data["session_pid"] = _SESSION_PID
    p = trace_path()
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p


def load_last_trace(*, any_session: bool = False) -> Dict[str, Any]:
    """The last response trace THIS run recorded, or {} if there isn't one.

    A trace from an earlier run is treated as absent, not as an answer. Reporting
    it was worse than saying nothing: request ids restart at req-000001 every
    session, so a stale payload is indistinguishable from a live one by id, and
    it was served with full confidence as "your last response".

    `any_session=True` returns it regardless — for diagnostics that genuinely
    want the last trace on disk rather than the last one in this conversation.
    """
    p = trace_path()
    if not p.exists():
        return {}
    try:
        data = dict(json.loads(p.read_text(encoding="utf-8")) or {})
    except Exception:
        return {}
    if any_session:
        return data
    if data.get("session_pid") != _SESSION_PID:
        return {}
    return data


def plan_summary(plan: Any) -> str:
    """One readable line for a plan: its type, action, mode, class, agents and number of stages."""
    if not plan:
        return "none"
    if isinstance(plan, str):
        return plan[:200]
    if not isinstance(plan, dict):
        return str(plan)[:200]

    bits = []
    ptype = plan.get("type") or plan.get("plan_type")
    if ptype:
        bits.append(str(ptype))
    if plan.get("primary_action"):
        bits.append(f"-> {plan['primary_action']}")
    if plan.get("reasoning_mode"):
        bits.append(f"mode={plan['reasoning_mode']}")
    if plan.get("query_class"):
        bits.append(f"class={plan['query_class']}")
    agents = plan.get("agents_used")
    if isinstance(agents, (list, tuple)) and agents:
        bits.append(f"agents={','.join(str(a) for a in agents)}")
    stages = plan.get("stage_order")
    if isinstance(stages, (list, tuple)) and stages:
        bits.append(f"stages={len(stages)}")
    return " ".join(bits)[:300] if bits else "none"


def sureness(trace: Dict[str, Any]) -> str:
    """How sure the reply was, in words, from the trace: its chance of being right and the settled replies that
    chance rests on (eli/cognition/epistemics); for an action, how often it has worked here."""
    p = trace.get("probability")
    if isinstance(p, (int, float)):
        n = int((trace.get("calibration") or {}).get("n") or 0)
        return f"a {float(p):.0%} chance of being right" + (
            f", from {n} settled replies" if n else ", an even chance until you say of a reply whether it was right")
    c = trace.get("confidence")
    return f"an action that has worked {float(c):.0%} of the time here" if isinstance(c, (int, float)) else ""


def how_sure(trace: Dict[str, Any]) -> str:
    """The answer to "how sure are you about that?": what is on record for the last reply, never a fresh guess."""
    if not trace:
        return "I have no reply on record before this one, so there is nothing to say how sure I was of."
    sure = sureness(trace)
    if not sure:
        return "No chance was recorded for my last reply."
    return f"My last reply was {'given ' if trace.get('probability') is not None else ''}{sure}."


def trace_header_line(trace: Dict[str, Any]) -> str:
    """One plain line ahead of the trace, made from the trace's own fields."""
    if not trace:
        return ""
    action = str(trace.get("route_action") or trace.get("action") or "").strip()
    if not action:
        return ""
    sure = sureness(trace)
    agents = trace.get("agents_used") or trace.get("agents") or []
    n_agents = len(agents) if isinstance(agents, (list, tuple)) else 0
    bits = [f"That was a {action} reply"]
    if sure:
        bits.append(sure)
    if n_agents:
        bits.append(f"{n_agents} agent{'s' if n_agents != 1 else ''}")
    if trace.get("grounded"):
        bits.append("grounded")
    return " — ".join([bits[0], ", ".join(bits[1:])]) + "." if len(bits) > 1 else bits[0] + "."


def trace_text(trace: Dict[str, Any]) -> str:
    """The trace as lines: what was said and to what, the route, how sure, the agents, the plan and the evidence."""
    if not trace:
        return "Previous-response trace evidence:\n- trace_available: false"

    agents = trace.get("agents_used") or trace.get("agents") or []

    grounding = trace.get("grounding_confidence")

    head: list[str] = []
    _said = str(trace.get("response_text") or "").strip()
    if _said:
        _ell = "…" if trace.get("response_truncated") else ""
        head.append("Last message I sent:")
        head.append(f'  "{_said}{_ell}"')
        _asked = str(trace.get("user_input") or "").strip()
        if _asked:
            head.append(f'  (in reply to: "{_asked}")')
        head.append("")

    return "\n".join(head + [
        "Previous-response trace evidence:",
        f"- request_id: {trace.get('request_id') or ''}",
        f"- route_action: {trace.get('route_action') or trace.get('intent') or trace.get('action') or ''}",
        f"- result_action: {trace.get('result_action') or trace.get('action') or ''}",
        f"- sureness: {sureness(trace) or 'n/a'}",
        f"- agents_confidence: {_figure(trace.get('aggregated_confidence'))}",
        f"- grounding_confidence: "
        f"{format(grounding, '.2f') if isinstance(grounding, (int, float)) else (grounding if grounding is not None else 'n/a')}",
        f"- agents_used: {', '.join(map(str, agents)) if agents else 'none recorded'}",
        f"- plan: {plan_summary(trace.get('plan') or trace.get('orchestrator_plan'))}",
        f"- evidence_used: {trace.get('evidence_used')}",
        f"- grounded: {trace.get('grounded')}",
    ])


def _figure(value: Any) -> str:
    return format(float(value), ".2f") if isinstance(value, (int, float)) else "n/a"


def runtime_telemetry_text(limit: int = 8) -> str:
    """The recent agent dispatches and runtime events from the log tables, newest first; "" when none are logged."""
    lines: list[str] = []
    try:
        from eli.cognition.agent_bus import recent_dispatches
        rows = recent_dispatches(limit=limit)
        if rows:
            lines.append(f"Recent agent-dispatch telemetry ({len(rows)} cycles, newest first):")
            for r in rows:
                agents = ", ".join(r.get("agents_used") or []) or "none"
                conf = r.get("confidence")
                conf_s = f"{conf:.2f}" if isinstance(conf, (int, float)) else "n/a"
                ms = r.get("elapsed_ms")
                ms_s = f"{ms:.0f}ms" if isinstance(ms, (int, float)) else "n/a"
                lines.append(
                    f"- action={r.get('action')} agents=[{agents}] "
                    f"confidence={conf_s} elapsed={ms_s} ok={r.get('ok')}"
                )
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    try:
        from eli.runtime.evidence_ledger import recent_events
        evs = recent_events(limit=limit, mine=True)
        if evs:
            lines.append("")
            lines.append(f"Recent runtime_events ({len(evs)}, newest first):")
            for e in evs:
                conf = e.get("confidence")
                conf_s = f" confidence={conf:.2f}" if isinstance(conf, (int, float)) else ""
                lines.append(
                    f"- [{e.get('event_type') or '?'}] action={e.get('action') or ''} "
                    f"source={e.get('source') or ''} outcome={e.get('outcome') or ''}"
                    f"{conf_s} request_id={e.get('request_id') or ''}"
                )
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    return "\n".join(lines).strip()
