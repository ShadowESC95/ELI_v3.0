from __future__ import annotations

from typing import Any, Dict


def safe_tick(reason: str = "manual") -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "ok": True,
        "reason": reason,
        "body": "",
        "overlay_refresh": None,
        "proposal_drain": None,
        "proposal_policy_summary": None,
        "errors": [],
    }

    try:
        from eli.runtime.awareness_boot import look_over
        out["body"] = look_over()
    except Exception as exc:
        out["ok"] = False
        out["errors"].append(f"body:{exc}")

    try:
        from eli.runtime.self_model_refresh import refresh_all_overlays_nonfatal
        out["overlay_refresh"] = refresh_all_overlays_nonfatal(reason=reason)
        if not out["overlay_refresh"].get("ok", True):
            out["ok"] = False
    except Exception as exc:
        out["ok"] = False
        out["errors"].append(f"overlay_refresh:{exc}")

    try:
        from eli.planning.proposal_queue import summarize_by_state
        out["proposal_policy_summary"] = summarize_by_state()
    except Exception as exc:
        out["ok"] = False
        out["errors"].append(f"proposal_summary:{exc}")

    try:
        from eli.planning.proposal_memory_bridge import drain_proposals_to_agent_memory
        out["proposal_drain"] = drain_proposals_to_agent_memory(max_items=64, archive=True)
    except Exception as exc:
        out["ok"] = False
        out["errors"].append(f"proposal_drain:{exc}")

    return out


def safe_goal_tick():
    try:
        from eli.planning.goal_tick import governed_goal_tick
        return governed_goal_tick()
    except Exception as exc:
        return {"ok": False, "kind": "safe_goal_tick", "error": str(exc)}


def safe_scheduler_tick():
    try:
        from eli.planning.autonomy_scheduler import scheduler_tick
        return scheduler_tick()
    except Exception as exc:
        return {"ok": False, "kind": "safe_scheduler_tick", "error": str(exc)}
