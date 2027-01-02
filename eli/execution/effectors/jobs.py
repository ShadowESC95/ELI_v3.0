"""Jobs effector — CHECK_JOB, BACKGROUND_JOBS (background task status)."""
from __future__ import annotations



from eli.utils.log import get_logger

log = get_logger(__name__)


def _duration(seconds) -> str:
    s = int(round(float(seconds or 0)))
    if s < 90:
        return f"{s} s"
    if s < 5400:
        return f"{round(s / 60)} min"
    return f"{s // 3600} h {round(s % 3600 / 60)} min"


def _h_check_job(a, args):
    import re as _re_jb
    from eli.runtime.background_tasks import get_background_tasks as _get_bt
    _bt = _get_bt()
    if a == "BACKGROUND_JOBS":
        jobs = _bt.list(limit=15)
        if not jobs:
            msg = "No background jobs."
        else:
            from eli.runtime.background_tasks import work_lines
            msg = "Background jobs:\n" + "\n".join(f"  {ln}" for ln in work_lines())
        return {"ok": True, "action": a, "jobs": jobs, "content": msg, "response": msg}
    _jid = args.get("job_id") or args.get("id")
    if _jid is None:
        _m = _re_jb.search(r"\b(\d+)\b", str(args.get("text") or args.get("query") or args.get("description") or ""))
        _jid = _m.group(1) if _m else None
    _named_job = _jid is not None
    if _jid is None:
        _jobs = _bt.list(limit=1, status="running") or _bt.list(limit=1)
        _jid = _jobs[0]["id"] if _jobs else None
    if _jid is None:
        msg = "No background jobs."
        return {"ok": False, "action": a, "content": msg, "response": msg}
    t = _bt.get(int(_jid))
    if not t:
        msg = f"No background job #{_jid}."
        return {"ok": False, "action": a, "content": msg, "response": msg}
    _told = bool(args.get("notify")) and _bt.tell_when_done(int(_jid))
    if t["status"] == "done":
        r = t.get("result") or {}
        extra = ""
        if isinstance(r, dict) and r.get("script_path"):
            extra = f" → {r.get('script_path')}"
            if r.get("solved"):
                extra += f" (verified, score {r.get('score')})"
        msg = f"Job #{_jid} ({t['name']}) done in {_duration(t['elapsed_s'])}{extra}."
        _job_content = ""
        if isinstance(r, dict):
            _job_content = str(r.get("content") or r.get("response") or "").strip()
        _job_content = _job_content or " ".join(
            x for x in (t.get("note"), (t.get("meta") or {}).get("document_path")) if x)
        _result_asked = _named_job or _re_jb.search(
            r"\b(?:results?|summary|analysis|show|read|output)\b", str(args.get("text") or ""), _re_jb.I)
        if not _result_asked:
            msg = "Nothing is running. " + msg + (f" {_job_content.splitlines()[0]}" if _job_content else "")
        elif _job_content and _job_content not in (msg,):
            msg += "\n\n" + _job_content
    elif t["status"] == "failed":
        msg = f"Job #{_jid} ({t['name']}) failed: {(t.get('error') or '')}"
    elif t["status"] == "interrupted":
        msg = (f"Job #{_jid} ({t['name']}) was cut off when ELI closed, after {_duration(t['elapsed_s'])}. "
               "Say “do them again” to start it over.")
    elif t["status"] == "scheduled":
        import time as _time_jb
        msg = f"Job #{_jid} ({t['name']}) is scheduled" + (
            _time_jb.strftime(" for %A %H:%M.", _time_jb.localtime(float(t["scheduled_for"])))
            if t.get("scheduled_for") else ".")
    else:
        msg = f"Job #{_jid} ({t['name']}) is {t['status']}, {_duration(t['elapsed_s'])} in."
        _p = t.get("progress") or {}
        if _p.get("total"):
            msg += f" {str(_p.get('stage') or 'working').capitalize()}: {_p.get('done', 0)} of {_p['total']}"
            msg += (f", about {_duration(t['eta_s'])} left for that at the rate so far." if t.get("eta_s")
                    else ".")
    if _told:
        msg += " You'll be told when it ends."
    return {"ok": True, "action": a, "job": t, "content": msg, "response": msg, "will_tell": _told}


from eli.execution.effectors.registry import raised as _raised, register as _register

for _action, _fn in {
    "CHECK_JOB": _h_check_job,
    "BACKGROUND_JOBS": _h_check_job,
}.items():
    _register(_action, _fn)


def _h_goal_progress(a, args):
    """What ELI is working on, finished, or gave up on — from the persisted record."""
    try:
        from eli.planning.goal_store import goal_named
        from eli.planning.work_loop import progress_report, report
        rep = progress_report()
    except Exception as e:
        msg = f"Couldn't read goal progress: {e}"
        return _raised(a, e, msg)

    if not rep.get("ok"):
        msg = f"Couldn't read goal progress: {rep.get('error', 'unknown')}"
        return {"ok": False, "action": a, "content": msg, "response": msg}

    goals = rep["goals"]
    body = "\n".join([report(goal_named(g["goal_id"])) for g in goals if g["status"] == "active" and g["enabled"]]
                     + [f"{end}: " + ", ".join(titles) + "." for end, titles in (
                         (end, [g["title"] for g in goals if g["status"] == was]) for end, was in (("Finished", "done"), ("Given up", "stopped")))
                        if titles]) or "I have no tasks on the books, so there's nothing in progress."
    return {"ok": True, "action": a, "content": body, "response": body, **rep}


from eli.execution.effectors.registry import register as _register_goal_progress
_register_goal_progress("GOAL_PROGRESS", _h_goal_progress)


def _h_execute_goal(a, args):
    """Carry out a goal on the owner's word: the stored one it names, else a new one in their words. The first step is
    taken now, and with it every one after that their words ask for outright; ELI goes on with the rest by itself
    (planning/work_loop)."""
    from eli.planning.goal_models import GoalSpec
    from eli.planning.goal_store import goal_named, list_active_goals, load_goals, upsert_goal
    from eli.planning.work_loop import advance_goal, answer, asked_by_the_owner, asked_outright, keep_working, report
    from eli.runtime import authority_gate as gate
    from eli.runtime.command_splitter import sentences
    words = str((args or {}).get("goal") or "").strip()
    if not words:
        msg = "Which goal?"
        return {"ok": True, "action": a, "needs_input": True, "content": msg, "response": msg,
                "awaiting": {"command": "execute the goal {answer}", "action": a, "needs": "goal"}}
    goal = goal_named(words, list_active_goals()) or GoalSpec(title=sentences(words)[0], objective=words)
    if gate.caller()[0] == gate.OWNER:
        asked_by_the_owner(goal)
    answer(goal, True)
    out = advance_goal(upsert_goal(goal))
    while out.get("outcome") == "done" and out.get("status") == "active" and asked_outright(goal.goal_id):
        out = advance_goal(goal)
    keep_working()
    msg = report(next(g for g in load_goals() if g.goal_id == goal.goal_id))
    return {"ok": out.get("outcome") in ("done", "started", "deferred", "needs_approval"), "action": a, "goal": out,
            "content": msg, "response": msg}


_register_goal_progress("EXECUTE_GOAL", _h_execute_goal)
