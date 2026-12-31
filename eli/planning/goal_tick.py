from __future__ import annotations

import time
from typing import Any, Dict, List

from eli.planning.goal_store import due_goals, mark_goal_tick


def _goal_to_proposal(goal) -> Dict[str, Any]:
    from eli.planning.work_loop import step_waiting
    step = step_waiting(goal)
    given = ", ".join(f"{k}: {v}" for k, v in (step.get("args") or {}).items())
    return {
        "title": f"Goal tick: {goal.title}",
        "summary": goal.objective or goal.title,
        "rationale": (
            "Autonomy mission-layer due tick. "
            f"goal_id={goal.goal_id} priority={goal.priority} cadence_sec={goal.cadence_sec}"
        ),
        "risk": goal.risk,
        "source": "goal_mission_layer",
        "status": "pending_approval",
        "kind": "mission_goal",
        "metadata": {
            "goal_id": goal.goal_id,
            "goal_title": goal.title,
            "goal_tags": list(goal.tags),
            "constraints": list(goal.constraints),
            "success_criteria": list(goal.success_criteria),
            "autonomy_mode": goal.autonomy_mode,
        },
        "requested_action": {
            "type": "goal_tick",
            "goal_id": goal.goal_id,
            "title": goal.title,
            "objective": goal.objective + (f" (next step: {step['action']}{' ' + given if given else ''})" if step else ""),
        },
    }


EMITTER = "proactive"


def awaiting(goal_id: str) -> bool:
    """Whether a proposal for this goal already waits for the user: one question per goal."""
    try:
        from eli.planning import proposal_queue as pq
        return any(r.approval_state == pq.AWAITING_THE_USER and (r.payload.get("metadata") or {}).get("goal_id") == goal_id
                   for r in pq.read_records())
    except Exception:
        return False


def _emit_governed_proposal(proposal: Dict[str, Any]) -> Dict[str, Any]:
    """Put the proposal on the governed queue as its payload, under its own kind, source and emitter."""
    from eli.planning.proposal_queue import append_governed_proposal
    try:
        rec = append_governed_proposal(str(proposal["kind"]), dict(proposal),
                                       source=str(proposal.get("source") or "unknown"),
                                       emitter=str(proposal.get("emitter") or "unknown"))
    except Exception as exc:  # noqa: BLE001 - the failure is the answer, with its cause
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "proposal": proposal}
    return {"ok": True, "record": rec.to_dict(), "proposal": proposal}


def _is_for_the_user(goal, mode: str) -> bool:
    """Whether the next move on this goal is the user's: ELI may not work on it by itself, or its last step
    needs a yes."""
    from eli.planning.work_loop import may_work_on, step_waiting
    return not may_work_on(goal, mode) or bool(step_waiting(goal))


def ask(goal) -> Dict[str, Any]:
    """Put the goal's next move to the user, once: a question that already waits is not asked again."""
    if awaiting(goal.goal_id):
        return {"ok": True, "skipped": "a proposal for it already waits for the user"}
    return _emit_governed_proposal({**_goal_to_proposal(goal), "emitter": EMITTER})


def governed_goal_tick(now: float | None = None) -> Dict[str, Any]:
    """Ask the user about the due goals whose next move is theirs. The ones ELI may work on by itself are the
    work loop's: they were asked about all the same."""
    from eli.execution.operator_policy import load_policy
    now = time.time() if now is None else float(now)
    settle_over()
    mode = str(load_policy().get("mode") or "proposal_only")
    emitted: List[Dict[str, Any]] = []
    for goal in due_goals(now=now):
        if _is_for_the_user(goal, mode):
            emitted.append({"goal_id": goal.goal_id, "title": goal.title, "emit": ask(goal)})
            mark_goal_tick(goal.goal_id, when=now)
    return {
        "ok": True,
        "kind": "governed_goal_tick",
        "count": len(emitted),
        "items": emitted,
    }


def pending_goal_proposals() -> List[Dict[str, Any]]:
    """The goal proposals waiting for the user's yes: {"proposal_id", "goal_id", "title", "objective"},
    oldest first. For the surface that asks the user (GET_PROPOSALS)."""
    from eli.planning import proposal_queue as pq
    out = []
    for rec in pq.read_records():
        if rec.approval_state != pq.AWAITING_THE_USER or rec.kind != "mission_goal":
            continue
        meta = rec.payload.get("metadata") or {}
        asked = rec.payload.get("requested_action") or {}
        out.append({"proposal_id": rec.proposal_id, "goal_id": meta.get("goal_id"),
                    "title": asked.get("title") or meta.get("goal_title") or "",
                    "objective": asked.get("objective") or ""})
    return out


def settle_over() -> None:
    """The questions about goals that are over (done, stopped, retired, no longer kept) leave the queue. Only a goal the
    work loop itself ended was settled: 35 of the 36 questions waiting for one owner were about goals long over."""
    from eli.planning.goal_store import OPEN, load_goals
    open_now = {g.goal_id for g in load_goals() if g.status.lower() in OPEN}
    for goal_id in {str(p["goal_id"]) for p in pending_goal_proposals()} - open_now:
        settle(goal_id)


def settle(goal_id: str) -> None:
    """Nothing is asked about this goal any more: its questions leave the queue, and the attention they asked for ends."""
    from eli.planning.attention_queue import no_longer
    no_longer(f"goal:{goal_id}")
    from eli.planning import proposal_queue as pq
    for rec in pq.read_records():
        if rec.kind == "mission_goal" and (rec.payload.get("metadata") or {}).get("goal_id") == goal_id:
            pq.take_record(rec.proposal_id)


def answer_goal_proposal(proposal_id: str, yes: bool, *, always: bool = False) -> Dict[str, Any]:
    """The owner's answer to a goal's proposal, from any surface: it leaves the queue, and the answer is kept on the
    goal (work_loop.answer) for the work loop to act on. `always`: the step that waited is one ELI may take by itself
    from now on (authority_gate.own_work)."""
    from eli.planning import proposal_queue as pq
    from eli.planning.goal_store import load_goals, update_goal
    from eli.planning.work_loop import answer, keep_working, step_waiting
    rec = next((r for r in pq.read_records() if r.proposal_id == proposal_id), None)
    if rec is None or rec.approval_state != pq.AWAITING_THE_USER:
        return {"ok": False, "outcome": "not_found", "detail": "no goal proposal by that id is waiting"}
    pq.take_record(proposal_id)
    goal_id = (rec.payload.get("metadata") or {}).get("goal_id")
    goal = next((g for g in load_goals() if g.goal_id == goal_id), None)
    if goal is None:
        return {"ok": False, "outcome": "not_found", "detail": "the goal it was for is no longer kept"}
    step = step_waiting(goal)
    done_by = step or dict((goal.metadata or {}).get("route") or {})
    if yes and always and done_by.get("action"):
        from eli.runtime.authority_gate import allow_own_work, kinds_of
        allow_own_work(kinds_of(done_by["action"], done_by.get("args"))[0])
    update_goal(goal_id, lambda g: answer(g, yes))
    keep_working()
    return {"ok": True, "goal_id": goal_id, "outcome": "agreed" if yes else "turned down",
            "detail": "" if yes else "that step is not taken, and another way is looked for" if step else "it is put away"}


def confirm_goal_proposal(proposal_id: str, *, always: bool = False) -> Dict[str, Any]:
    """The owner said yes to a goal's proposal in the conversation: its next step is taken now
    (the approval engine still decides what a yes allows). Returns the step's trace, or why nothing ran."""
    from eli.planning.goal_store import load_goals
    from eli.planning.work_loop import advance_goal
    given = answer_goal_proposal(proposal_id, True, always=always)
    if not given["ok"]:
        return given
    trace = advance_goal(next(g for g in load_goals() if g.goal_id == given["goal_id"]))
    trace["ok"] = trace.get("outcome") == "done"
    return trace
