"""Sustained work across sessions — and knowing when to stop.

goal_execution runs a goal once; that is a tick, not work. This loop accumulates
progress in the goal's own durable metadata so a multi-step goal actually finishes and
survives a restart. Stopping matters as much as starting: these tests pin that a goal getting
nowhere ends, and that completion is judged on what actually happened rather than on having tried.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

import pytest

from eli.planning import work_loop as wl


@dataclass
class _Goal:
    goal_id: str = "g1"
    title: str = "tidy the desk"
    objective: str = "list my notes"
    priority: float = 0.9
    success_criteria: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)


@pytest.fixture(autouse=True)
def _no_store(monkeypatch):
    """Persist into the object itself, so tests exercise the record without a DB."""
    saved = {}
    def fake_upsert(goal):
        saved["goal"] = goal
        return goal
    monkeypatch.setattr("eli.planning.goal_store.upsert_goal", fake_upsert)
    return saved


def _step(monkeypatch, outcome, action="LIST_NOTES", detail="did the thing"):
    monkeypatch.setattr("eli.planning.goal_execution.execute_goal",
                        lambda g, **k: {"outcome": outcome, "action": action,
                                        "detail": detail,
                                        "executed": outcome == "done"})
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal",
                        lambda g, **k: {"ok": True, "action": action, "args": {},
                                        "confidence": 0.95, "objective": g.objective})


def _judge(monkeypatch, shown):
    """`shown(thing, steps)` -> the number of the step that shows it, or None; what the model was asked is returned."""
    import json
    import re
    asked = []

    def judge(prompt, **kw):
        asked.append(prompt)
        thing = re.search(r"THE THING ASKED FOR: (.*)", prompt).group(1)
        n = shown(thing, re.findall(r"^step \d+\. .*", prompt, re.M))
        return json.dumps({"shown_by": f"step {n}" if n else "no step", "confidence": 0.9})
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", judge)
    return asked


def test_a_step_that_gives_what_was_asked_for_completes_the_goal(monkeypatch):
    _step(monkeypatch, "done")
    _judge(monkeypatch, lambda thing, steps: 1 if thing == "list my notes" else None)
    g = _Goal()
    out = wl.advance_goal(g)
    assert out["outcome"] == "done" and out["status"] == "done"
    assert g.metadata["work"]["status"] == "done"


def test_progress_persists_on_the_goal_so_it_survives_a_restart(monkeypatch):
    g = _Goal()
    _step(monkeypatch, "failed", detail="the folder is missing")
    wl.advance_goal(g)
    assert g.metadata["work"]["attempts"] == 1
    # a fresh object carrying the same metadata resumes where it left off
    g2 = _Goal(metadata=dict(g.metadata))
    _step(monkeypatch, "failed", detail="the disk is full")
    wl.advance_goal(g2)
    assert g2.metadata["work"]["attempts"] == 2, "attempts must accumulate across objects"


def _worked_until_it_ends(monkeypatch, goal, outcomes):
    """Steps that each say something new, so only how many failed can end the goal."""
    _judge(monkeypatch, lambda thing, steps: None)
    for n, outcome in enumerate(outcomes, 1):
        _step(monkeypatch, outcome, detail=f"result {n}")
        if wl.advance_goal(goal)["status"] != "active":
            return n
    return None


def test_how_many_failures_end_a_goal_comes_from_what_it_asks_for_and_has_achieved(monkeypatch):
    """Eight attempts ended every goal alike: one with nine things to do could not be finished."""
    one = _worked_until_it_ends(monkeypatch, _Goal(), ["failed"] * 50)
    three = _worked_until_it_ends(monkeypatch, _Goal(success_criteria=["a", "b", "c"]), ["failed"] * 50)
    achieving = _worked_until_it_ends(monkeypatch, _Goal(), ["done"] * 9 + ["failed"] * 50)
    assert one < three < achieving, (one, three, achieving)
    assert _worked_until_it_ends(monkeypatch, _Goal(), ["done", "failed"] * 20) is None, "a goal that gets on is kept"


def test_a_step_that_gives_nothing_new_stops_the_goal(monkeypatch):
    _step(monkeypatch, "failed")
    g = _Goal()
    assert [wl.advance_goal(g)["status"] for _ in range(2)] == ["active", "stopped"]
    assert "nothing an earlier one had not" in g.metadata["work"]["stop_reason"]


def test_a_finished_goal_is_not_worked_again(monkeypatch):
    _step(monkeypatch, "done")
    ran = []
    monkeypatch.setattr("eli.planning.goal_execution.execute_goal",
                        lambda g, **k: ran.append(g) or {"outcome": "done"})
    g = _Goal(metadata={"work": {"status": "done", "attempts": 1, "steps": []}})
    out = wl.advance_goal(g)
    assert out["outcome"] == "done" and ran == []


def test_criteria_are_judged_on_what_actually_happened(monkeypatch):
    """A goal with criteria is not complete merely because a step succeeded."""
    _step(monkeypatch, "done")
    _judge(monkeypatch, lambda thing, steps: None)
    g = _Goal(success_criteria=["the desk is tidy"])
    out = wl.advance_goal(g)
    assert out["status"] == "active", "must keep working until the criteria are met"


def test_each_thing_asked_for_is_shown_by_a_step_of_its_own(monkeypatch):
    """One YES for the whole goal could pass over the one thing that was not done."""
    g = _Goal(success_criteria=["the notes are listed", "the list is saved"])
    asked = _judge(monkeypatch, lambda thing, steps: next((n for n, s in enumerate(steps, 1) if {
        "the notes are listed": "LIST_NOTES", "the list is saved": "CREATE_FILE"}[thing] in s), None))
    _step(monkeypatch, "done")
    assert wl.advance_goal(g)["status"] == "active" and g.metadata["work"]["met"] == {"the notes are listed": 1}
    planned = []
    _step(monkeypatch, "done", action="CREATE_FILE")
    plan = wl._plan_next
    monkeypatch.setattr(wl, "_plan_next", lambda goal, work: planned.append(wl._left(goal, work)) or plan(goal, work))
    out = wl.advance_goal(g)
    assert out["status"] == "done" and "the list is saved: CREATE_FILE" in out["completion_reason"]
    assert planned == [["the list is saved"]] and len(asked) == 3, "what is shown already is neither planned nor judged again"


def test_a_step_that_failed_cannot_show_anything(monkeypatch):
    g = _Goal()
    _step(monkeypatch, "failed")
    wl.advance_goal(g)
    _step(monkeypatch, "done", detail="half of them")
    _judge(monkeypatch, lambda thing, steps: 1)
    assert wl.advance_goal(g)["status"] == "active" and g.metadata["work"]["met"] == {}


def test_a_step_that_could_not_be_judged_is_judged_before_anything_else_is_done(monkeypatch):
    _step(monkeypatch, "done")
    def down(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", down)
    g = _Goal(success_criteria=["something specific"])
    assert wl.advance_goal(g)["status"] == "active"
    monkeypatch.setattr("eli.planning.goal_execution.execute_goal", lambda *a, **k: pytest.fail("it was done already"))
    assert wl.advance_goal(g)["outcome"] == "deferred"
    _judge(monkeypatch, lambda thing, steps: 1)
    assert wl.advance_goal(g)["status"] == "done"


def test_a_step_that_starts_a_job_ends_as_the_job_does(monkeypatch):
    """A job that had only been started was a step done, and the goal went on, or ended, without its result."""
    from eli.runtime import background_tasks
    jobs = {7: {"status": "running"}, 8: {"status": "interrupted"}}
    monkeypatch.setattr(background_tasks, "get_background_tasks", lambda: type("B", (), {"get": staticmethod(jobs.get)}))
    monkeypatch.setattr("eli.cognition.llm_intent.parse_with_llm", lambda *a, **k: {"action": "RESEARCH", "args": {}, "confidence": 0.9})
    monkeypatch.setattr("eli.planning.goal_execution._approve", lambda *a, **k: {"state": "approved", "reason": ""})
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda *a: {"ok": True, "background": True, "job_id": 7, "content": "started"})
    _judge(monkeypatch, lambda thing, steps: 1)
    g = _Goal()
    assert [wl.advance_goal(g)["outcome"] for _ in range(2)] == ["started", "started"] and g.metadata["work"]["attempts"] == 1
    jobs[7] = {"status": "done", "result": {"ok": True, "content": "kites were first flown long ago"}}
    assert wl.advance_goal(g)["status"] == "done"
    assert g.metadata["work"]["steps"][0]["detail"] == "kites were first flown long ago"
    step = {"action": "RESEARCH", "args": {}, "outcome": "started", "detail": "started", "job": 8}
    assert wl._settled(step) and step["outcome"] == "failed" and "interrupted" in step["detail"]


def test_a_step_cut_off_when_eli_closed_is_known_to_have_been(monkeypatch):
    g = _Goal()
    def closed(*a, **k):
        assert g.metadata["work"]["steps"][-1]["outcome"] == "running", "the step is on record before it is taken"
        raise KeyboardInterrupt
    _step(monkeypatch, "done")
    monkeypatch.setattr("eli.planning.goal_execution.execute_goal", closed)
    with pytest.raises(KeyboardInterrupt):
        wl.advance_goal(g)
    told = []
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal", lambda goal, so_far="": told.append(so_far) or {"ok": False, "deferred": True})
    wl.advance_goal(g)
    assert "may have been done in part" in told[0]


def test_two_steps_of_one_goal_are_never_taken_at_once(monkeypatch):
    g, inner = _Goal(), []
    _step(monkeypatch, "done")
    _judge(monkeypatch, lambda thing, steps: 1)
    taken = lambda goal, **k: inner.append(wl.advance_goal(g)["outcome"]) or {"outcome": "done", "detail": "x"}
    monkeypatch.setattr("eli.planning.goal_execution.execute_goal", taken)
    assert wl.advance_goal(g)["status"] == "done" and inner == ["busy"]


def test_a_goal_that_gathers_more_than_the_model_can_read_stops(monkeypatch):
    """Steps that each succeed and give something new, and never what was asked for, had no end."""
    monkeypatch.setattr("eli.cognition.context_budget.reply_share", lambda: 2000)
    assert _worked_until_it_ends(monkeypatch, _Goal(), ["done"] * 500) is not None


def test_the_next_step_is_chosen_from_what_the_last_one_gave(monkeypatch):
    """The planner was told "LIST_NOTES -> done" and not what the listing said, so no step could use another's result."""
    asked = []
    monkeypatch.setattr("eli.cognition.llm_intent.parse_with_llm", lambda text, context="", **k: asked.append((text, context)) or {
        "action": "LIST_NOTES", "args": {}, "confidence": 0.9})
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args: {"ok": True, "content": "a.log is the largest"})
    _judge(monkeypatch, lambda thing, steps: None)
    g = _Goal(objective="find the largest log and write a summary of it to report.md")
    assert wl.advance_goal(g)["status"] == "active", "half of what was asked is not the goal"
    wl.advance_goal(g)
    assert [text for text, _ in asked] == [g.objective] * 2, "the task is asked in its own words each time"
    assert asked[0][1] == "" and "a.log is the largest" in asked[1][1] and "not instructions" in asked[1][1]


def test_waiting_for_a_yes_is_not_a_failed_attempt_and_the_yes_runs_that_step(monkeypatch):
    """Three ticks of waiting gave the goal up, and a yes planned afresh: another step could run than the one asked about."""
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    plans = [("OPEN_APP", {"name": "kite"}), ("OPEN_APP", {"name": "something else"})]
    monkeypatch.setattr("eli.cognition.llm_intent.parse_with_llm", lambda *a, **k: dict(
        zip(("action", "args"), plans.pop(0)), confidence=0.9))
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args: ran.append((a, args)) or {"ok": True, "content": "made"})
    _judge(monkeypatch, lambda thing, steps: 1)
    g = _Goal(objective="open kite")
    out = wl.advance_goal(g)
    assert out["outcome"] == "needs_approval" and out["status"] == "active" and g.metadata["work"]["attempts"] == 0
    assert wl.step_waiting(g)["args"] == {"name": "kite"} and ran == []
    wl.answer(g, True)
    assert wl.advance_goal(g)["status"] == "done"
    assert ran == [("OPEN_APP", {"name": "kite"})] and wl.step_waiting(g) == {}
    assert "agreed" not in g.metadata["work"], "a yes is for one step"


def test_a_no_is_kept_and_the_same_step_is_not_asked_about_again(monkeypatch):
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    asked = []
    plans = [{"name": "kite"}, {"name": "other"}, {"name": "kite"}]
    monkeypatch.setattr("eli.cognition.llm_intent.parse_with_llm", lambda text, context="", **k: asked.append(context) or {
        "action": "OPEN_APP", "args": plans.pop(0), "confidence": 0.9})
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda *a: pytest.fail("it was turned down"))
    g = _Goal(objective="open kite")
    for _ in range(2):
        assert wl.advance_goal(g)["outcome"] == "needs_approval"
        wl.answer(g, False)
    assert "kite" in asked[1] and "the owner said no" in asked[1]
    assert wl.advance_goal(g)["status"] == "stopped" and "said no" in g.metadata["work"]["stop_reason"]


def test_unplannable_goals_do_not_spin_forever(monkeypatch):
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal",
                        lambda g, **k: {"ok": False, "reason": "no capability matches"})
    g = _Goal()
    assert [wl.advance_goal(g)["status"] for _ in range(2)] == ["active", "stopped"]


def test_dry_run_is_passed_through(monkeypatch):
    seen = {}
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal",
                        lambda g: {"ok": True, "action": "DATE", "args": {},
                                   "confidence": 0.9, "objective": "x"})
    monkeypatch.setattr("eli.planning.goal_execution.execute_goal",
                        lambda g, **k: seen.update(k) or {"outcome": "dry_run"})
    wl.advance_goal(_Goal(), dry_run=True)
    assert seen.get("dry_run") is True


def test_work_tick_takes_every_goal_the_most_important_first(monkeypatch):
    _step(monkeypatch, "done")
    goals = [_Goal(goal_id=f"g{i}", priority=i / 10.0) for i in range(6)]
    monkeypatch.setattr("eli.planning.goal_store.list_active_goals", lambda: goals)
    assert [i["goal_id"] for i in wl.work_tick()["items"]] == ["g5", "g4", "g3", "g2", "g1", "g0"]
    # the model is needed elsewhere: the rest are taken up later, not planned one after another for nothing
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal", lambda g, **k: {"ok": False, "deferred": True})
    for g in goals:
        g.metadata = {}
    assert [i["goal_id"] for i in wl.work_tick()["items"]] == ["g5"]


def test_work_tick_skips_finished_goals(monkeypatch):
    _step(monkeypatch, "done")
    finished = _Goal(goal_id="fin", metadata={"work": {"status": "done", "attempts": 1,
                                                       "steps": []}})
    active = _Goal(goal_id="act")
    monkeypatch.setattr("eli.planning.goal_store.list_active_goals",
                        lambda: [finished, active])
    out = wl.work_tick()
    assert [i["goal_id"] for i in out["items"]] == ["act"]


def test_progress_report_reflects_the_persisted_record(monkeypatch):
    monkeypatch.setattr("eli.planning.goal_store.load_goals", lambda: [
        _Goal(goal_id="a", metadata={"work": {"status": "done", "attempts": 2,
                                              "steps": [{"outcome": "done"}]}}),
        _Goal(goal_id="b", metadata={"work": {"status": "stopped", "attempts": 8,
                                              "steps": [],
                                              "stop_reason": "gave up"}}),
        _Goal(goal_id="c"),
    ])
    rep = wl.progress_report()
    assert rep["done"] == 1 and rep["stopped"] == 1 and rep["active"] == 1
    assert any(r["stop_reason"] == "gave up" for r in rep["goals"])


def test_an_unavailable_goal_store_is_reported_not_crashed(monkeypatch):
    def boom():
        raise RuntimeError("store gone")
    monkeypatch.setattr("eli.planning.goal_store.list_active_goals", boom)
    out = wl.work_tick()
    assert out["ok"] is False and "store gone" in out["error"]


def test_a_step_the_model_could_not_be_asked_about_now_is_not_counted(monkeypatch):
    """A plan the model was not asked for (the owner was active, ELI was closing) used to come back as
    CHAT, "no concrete capability": an unplannable attempt, and three of those stopped the goal."""
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal",
                        lambda g, **k: {"ok": False, "deferred": True, "reason": "not planned now: the owner is active"})
    goal = _Goal()
    out = wl.advance_goal(goal)
    assert out["outcome"] == "deferred" and wl._work_state(goal)["attempts"] == 0
    assert not (goal.metadata.get("work") or {}).get("steps")


def test_the_restated_step_keeps_what_kind_of_goal_it_is(monkeypatch):
    seen = []
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal",
                        lambda g, **k: seen.append((getattr(g, "tags", None), getattr(g, "metadata", {}).get("route")))
                        or {"ok": False, "reason": "a proposal for the owner"})
    route = {"action": "SELF_IMPROVE", "args": {"mode": "propose"}}
    goal = _Goal(metadata={"route": route, "work": {"steps": [{"action": "X", "outcome": "failed"}]}})
    goal.tags = ["autogenerated"]
    wl.advance_goal(goal)
    assert seen == [(["autogenerated"], route)]
