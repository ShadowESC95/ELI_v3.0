"""What ELI put forward and the user has not answered yet, from every part of it that asks: habits it could do, steps of
the tasks it works through, fixes for its own code. One list and one answer for each surface that shows them."""
from __future__ import annotations

from typing import Any, Dict, List

from eli.utils.log import get_logger

log = get_logger(__name__)


def waiting() -> List[Dict[str, Any]]:
    """Each as {"kind": "habit" | "task" | "fix", "id", "title", "detail", "answers"}: the answers it takes, of "yes",
    "always" (a step ELI may take by itself from now on) and "no". The oldest of each kind first."""
    out: List[Dict[str, Any]] = []
    for read in (habits, tasks, fixes):
        try:
            out += read()
        except Exception:
            log.warning("what waits for an answer was not all read (%s)", read.__name__, exc_info=True)
    return out


def habits() -> List[Dict[str, Any]]:
    from eli.cognition import thoughts
    from eli.memory import get_memory
    from eli.planning.routines import about
    asked = {t["ref"] for t in thoughts.recent(-1, kinds=["offer"], open_only=True)}
    return [{"kind": "habit", "id": r["id"], "title": r["command"], "detail": about(r), "answers": ("yes", "no")}
            for r in get_memory().get_habit_rules(enabled_only=False) if not r["enabled"] and f"habit:{r['id']}" in asked]


def tasks() -> List[Dict[str, Any]]:
    from eli.planning.work_loop import progress_report
    return [{"kind": "task", "id": row["proposal_id"], "title": row["title"], "detail": row["waiting"] or row["state"],
             "answers": ("yes", "always", "no") if row["waiting"] else ("yes", "no")}
            for row in reversed(progress_report().get("goals") or []) if row["proposal_id"]]


def fixes() -> List[Dict[str, Any]]:
    from eli.runtime.self_improvement import candidate_lines, get_self_improvement
    return [{"kind": "fix", "id": c["id"], "title": f"Change {c['file']}: {c['description'] or 'a fix for a failure'}",
             "detail": "\n".join(candidate_lines([c])[1:]), "answers": ("yes", "no")}
            for c in reversed(get_self_improvement().waiting_candidates())]


def answer(kind: str, which: Any, said: str) -> str:
    """Give the user's answer ("yes", "always", "no") to one of them, and say what came of it."""
    from eli.execution.executor_enhanced import execute
    if kind == "task":
        from eli.planning.goal_tick import answer_goal_proposal
        got = answer_goal_proposal(str(which), said != "no", always=said == "always")
        return str(got.get("detail") or ("I'll go on with it." if got.get("ok") else ""))
    if kind == "habit":
        got = execute("DECLINE_HABIT" if said == "no" else "CONFIRM_HABIT", {"rule_id": int(which)})
    else:
        got = execute("APPROVE_CANDIDATE", {"candidate_ids": [int(which)], "decision": "decline" if said == "no" else "approve"})
    return str(got.get("content") or got.get("error") or "")
