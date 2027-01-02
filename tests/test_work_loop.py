"""Sustained work across sessions — and knowing when to stop.

goal_execution runs a goal once; that is a tick, not work. This loop accumulates
progress in the goal's own durable metadata so a multi-step goal actually finishes and
survives a restart. Stopping matters as much as starting: these tests pin that a goal getting
nowhere ends, and that completion is judged on what actually happened rather than on having tried.
"""
from __future__ import annotations

from functools import partial

import pytest

from eli.planning import work_loop as wl
from eli.planning.goal_models import GoalSpec
import shutil


_Goal = partial(GoalSpec, goal_id="g1", title="tidy the desk", objective="list my notes", priority=0.9)


@pytest.fixture(autouse=True)
def _no_store(monkeypatch, own_stores):
    """Persist into the object itself, so tests exercise the record without a DB; what is told stays out of the
    window's queue, which the tests after these read."""
    monkeypatch.setattr(wl, "_tell", lambda *a, **k: None)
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
        if "Something that is asked for" in prompt:
            return json.dumps({"it": wl._FINDS, "confidence": 0.9})
        asked.append(prompt)
        thing = re.search(r"THE THING ASKED FOR: (.*)", prompt).group(1)
        n = shown(thing, re.findall(r"^step \d+\. .*", prompt, re.M))
        gave = re.search(rf"^step {n}\. .*: (done)(?:\n(?!step )(.+))?", prompt, re.M) if n else None
        return json.dumps({"proof": gave and (gave.group(2) or gave.group(1)), "it_is": wl._DONE if n else wl._NOT_DONE, "confidence": 0.9})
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
    assert [wl.advance_goal(g)["status"] for _ in range(3)] == ["active", "active", "stopped"]
    assert g.metadata["work"]["stop_reason"] == "did the thing", "why it failed is what the owner is told"
    _step(monkeypatch, "done")
    _judge(monkeypatch, lambda thing, steps: None)
    g = _Goal()
    assert "stopped" in [wl.advance_goal(g)["status"] for _ in range(10)], "a step that only repeats itself is no progress"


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
    assert out["status"] == "done" and "the list is saved: create file" in out["completion_reason"]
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
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: {"action": "RESEARCH", "args": {}, "confidence": 0.9})
    monkeypatch.setattr("eli.planning.goal_execution._approve", lambda *a, **k: {"state": "approved", "reason": ""})
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda *a: {"ok": True, "background": True, "job_id": 7, "content": "started"})
    _judge(monkeypatch, lambda thing, steps: 1)
    g = _Goal()
    assert [wl.advance_goal(g)["outcome"] for _ in range(2)] == ["started", "started"] and g.metadata["work"]["attempts"] == 1
    jobs[7] = {"status": "done", "result": {"ok": True, "content": "kites were first flown long ago"}}
    assert wl.advance_goal(g)["status"] == "done"
    assert g.metadata["work"]["steps"][0]["detail"] == "kites were first flown long ago"
    step = {"at": 0, "action": "RESEARCH", "args": {}, "outcome": "started", "detail": "started", "job": 8}
    assert wl._settled(g, step) and step["outcome"] == "failed" and "interrupted" in step["detail"]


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
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal", lambda goal, so_far="", **k: told.append(so_far) or {"ok": False, "deferred": True})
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
    without = []
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda text, context="", cannot=(), *a, **k: without.append(set(cannot)) or
                        asked.append((text, context)) or {"action": "LIST_NOTES", "args": {}, "confidence": 0.9})
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args: {"ok": True, "content": "a.log is the largest"})
    _judge(monkeypatch, lambda thing, steps: None)
    g = _Goal(objective="find the largest log and write a summary of it to report.md")
    assert wl.advance_goal(g)["status"] == "active", "half of what was asked is not the goal"
    wl.advance_goal(g)
    assert {text for text, _ in asked} == {"find the largest log"}, "one thing at a time, in the owner's words"
    assert all(g.objective in context for _, context in asked)
    assert "No step has been taken" in asked[0][1] and "a.log is the largest" in asked[1][1] and "not instructions" in asked[1][1]
    assert len(asked) == 4 and asked[2][1].count("a.log is the largest") == 2, "about to do the same again, it is told so and asked once more"
    assert asked[3][1] == asked[2][1] and "LIST_NOTES" in without[3] - without[2], "told and still at it, it is asked for anything else"


def test_told_of_one_step_it_would_repeat_it_does_not_go_back_to_another(monkeypatch):
    """Two actions that could make nothing of a file took turns on it, each repeat told by itself, until the task was given up."""
    path = {"path": "/x/messages.txt"}
    says = [{"action": "ANALYZE_CSV", "args": path}, {"action": "ANALYZE_IMAGE", "args": path}, {"action": "WORK_OUT", "args": {"question": "who"}}]
    asked = []
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal", lambda goal, so_far="", **k: asked.append(so_far) or {
        "ok": True, "objective": "x", **says[len(asked) - 1]})
    work = {"met": {}, "things": ["say who is upset"], "steps": [
        {"action": "ANALYZE_IMAGE", "args": path, "outcome": "failed", "detail": "I could not see anything in it."},
        {"action": "ANALYZE_CSV", "args": path, "outcome": "done", "detail": "three rows"}]}
    assert wl._plan_next(_Goal(objective="say who is upset"), work)["action"] == "WORK_OUT"
    assert len(asked) == 3 and "three rows" in asked[1].split("DONE ALREADY")[1]
    assert "DONE ALREADY" in asked[2] and "I could not see anything" in asked[2].split("TRIED ALREADY")[1]


def test_waiting_for_a_yes_is_not_a_failed_attempt_and_the_yes_runs_that_step(monkeypatch):
    """Three ticks of waiting gave the goal up, and a yes planned afresh: another step could run than the one asked about."""
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    plans = [("OPEN_APP", {"name": "kite"}), ("OPEN_APP", {"name": "something else"})]
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: dict(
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
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda text, context="", *a, **k: asked.append(context) or {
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
                        lambda g, **k: {"ok": True, "action": "DATE", "args": {},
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


def test_a_step_counts_only_for_what_it_can_have_done(tmp_path, monkeypatch):
    """Asked for a file, the planner wrote a note with the task's own words in it, and "Wrote note to ..." was taken
    for the file; reading a program was taken for repairing it and for running it, and a debugger that found nothing to
    change for the repair."""
    import json
    wanted, kind, quoted = tmp_path / "phone.txt", [wl._MAKES], [""]
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **kw: json.dumps(
        {"it": kind[0], "confidence": 0.9} if "Something that is asked for" in prompt else
        {"proof": quoted[0], "it_is": wl._DONE, "confidence": 0.9}))

    def met(objective, proof, action="WRITE_NOTE", changed=True, cmd=""):
        quoted[0] = proof
        work = {"steps": [{"action": action, "args": {"cmd": cmd} if cmd else {"text": objective}, "outcome": "done", "detail": "Wrote it.",
                           "changed": [str(wanted)] if changed else []}], "met": {}}
        assert wl._judge(_Goal(objective=objective), work)
        return bool(work["met"])
    assert not met(f"write the number to {wanted}", "Wrote it."), "nothing is there"
    wanted.write_text("12")
    assert met(f"write the number to {wanted}", "12")
    assert not met(f"write the number to {wanted}", f"write the number to {wanted}"), "what it was told is not what it gave"
    assert not met(f"write the number to {wanted}", "12", action="READ_FILE", changed=False), "reading changes nothing"
    assert not met(f"write the number to {wanted}", "12", action="AUTOPILOT_DEBUG", changed=False), "it could have, and did not"
    kind[0] = wl._FINDS
    assert met(f"read {wanted}", "12", action="READ_FILE", changed=False)
    kind[0] = wl._RUNS
    assert met(f"run {wanted}", "Wrote it.", action="SHELL_EXEC", changed=False, cmd=str(wanted))
    assert met(f"run {wanted}", "Wrote it.", action="SHELL_EXEC", changed=False, cmd=f"nice -n 5 python3 {wanted}")
    assert not met(f"run {wanted}", "Wrote it.", action="SHELL_EXEC", changed=False, cmd=f"chmod +x {wanted}"), \
        "a line that names the program and runs another"
    assert not met(f"run {wanted}", "12", action="READ_FILE", changed=False), "reading a program does not run it"
    kind[0] = wl._REMOVES
    wanted.unlink()
    assert met(f"delete {wanted}", "", action="RUN_CMD"), "what is gone leaves no words to quote"
    assert not met(f"delete {wanted}", "", action="RUN_CMD", changed=False), "a command that removed nothing"


def test_eli_is_told_which_files_of_a_folder_it_has_not_opened(tmp_path):
    """Which boat came in second was worked out from one of two logs."""
    logs = {name: tmp_path / name for name in ("harbour.txt", "pier.txt")}
    for path in logs.values():
        path.write_text("The Wren came in.")
    asked = f"from the logs in {tmp_path}, work out which boat came in second"
    read = [{"action": "READ_FILE", "args": {"path": str(path)}, "outcome": "done"} for path in logs.values()]
    there = lambda *steps: wl._there_now(_Goal(objective=asked), asked, {"steps": list(steps)})
    assert "opened" not in there(), "nothing has been opened, and it is all listed"
    assert there(read[0]).endswith("No step has opened these of them yet: pier.txt")
    assert there(read[0], {**read[1], "outcome": "failed"}).endswith("yet: pier.txt"), "trying is not opening"
    assert "opened" not in there(*read)
    left = wl._there_now(_Goal(objective=asked), f"write its name to {tmp_path / 'second.txt'}", {"steps": read[:1]})
    assert "second.txt: not there" in left and left.endswith("yet: pier.txt"), "also when only the writing is left"


def test_one_file_of_two_moved_is_seen_where_it_is_judged(tmp_path, monkeypatch):
    """The check was shown the new folder and not that a file which should have been moved was still in the old one."""
    (tmp_path / "rowan").mkdir()
    (tmp_path / "rowan" / "path.txt").write_text("the rowan gate")
    (tmp_path / "shed.txt").write_text("the rowan gate sticks")
    things, shown = [f"find the files in {tmp_path} that mention the rowan gate", f"move them into a new folder {tmp_path / 'rowan'}"], []
    work = {"things": things, "met": {things[0]: 1}, "steps": [
        {"action": "READ_FILE", "args": {"path": f"{tmp_path}/shed.txt"}, "outcome": "done", "detail": "the rowan gate sticks"},
        {"action": "MOVE_FILE", "args": {"path": f"{tmp_path}/path.txt"}, "outcome": "done", "detail": "Moved path.txt", "changed": ["x"]}]}
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **kw: shown.append(prompt) or '{"proof": "", "it_is": "not done"}')
    goal = _Goal(objective=" and ".join(things), metadata={"work": work})
    assert wl._judge(goal, work) and things[1] not in work["met"]
    now = shown[0].split("WHAT IS THERE NOW")[1]
    assert "rowan: a folder with 1 files: path.txt" in now and "rowan/path.txt, shed.txt" in now
    assert f"THE THING ASKED FOR: {things[0]} and {things[1]}\n" in shown[0], "asked of \"them\" alone, one file moved was all of it"
    work["steps"].insert(1, {"action": "WORK_OUT", "args": {"question": "which"}, "outcome": "done", "detail": "path.txt and shed.txt"})
    shown.clear()
    assert wl._judge(goal, work) and things[1] not in work["met"] and not shown, "it can be counted, so the model is not asked"


def test_a_report_eli_saved_is_not_the_move(tmp_path):
    """"Finished" with nothing moved: the step that saved a report of the files had changed something."""
    thing = f"move them into {tmp_path / 'gate'}"
    report = {"action": "ANALYZE_PDF_FOLDER", "args": {}, "outcome": "done", "changed": ["/x/report.docx"], "made": ["/x/report.docx"]}
    move = {"action": "MOVE_FILE", "args": {}, "outcome": "done", "changed": ["/x/a.txt", "/x/gate/a.txt"], "made": ["/x/gate/a.txt"]}
    able = lambda *steps: wl._can_have_done(thing, _Goal(objective=thing), {"steps": list(steps), "kinds": {thing: wl._REMOVES}})
    assert able(report) == [] and able(report, move) == [2]


def test_of_the_files_worked_out_the_ones_left_alone_are_said(tmp_path):
    for name in ("path.txt", "shed.txt", "pond.txt"):
        (tmp_path / name).write_text("x")
    goal = _Goal(objective=f"find the files in {tmp_path} that mention the gate and move them into {tmp_path / 'gate'}")
    found = {"action": "WORK_OUT", "args": {"question": "which"}, "outcome": "done", "detail": "path.txt and shed.txt"}
    moved = lambda name: {"action": "MOVE_FILE", "args": {"path": f"{tmp_path}/{name}"}, "outcome": "done", "changed": ["x"]}
    said = lambda *steps: wl._still_untouched(goal, list(steps))
    assert said(found) == "", "nothing was begun"
    assert said(found, moved("path.txt")).endswith("no step has done anything yet to: shed.txt")
    assert wl._there_now(goal, "move them", {"steps": [found, moved("path.txt")]}).endswith("yet to: shed.txt")
    assert said(found, moved("path.txt"), moved("shed.txt")) == "" == said(moved("path.txt"))
    written = {"action": "CREATE_FILE", "args": {"path": f"{tmp_path}/total.txt", "content": "3"}, "outcome": "done", "changed": ["x"]}
    assert said(found, written) == "", "a file made from them is nothing done to one of them"
    told = {**found, "detail": "path.txt and shed.txt, not pond.txt"}
    assert said(told, moved("path.txt")) == "", "only an answer that is the names and nothing else says which they are"


def test_what_only_tells_how_things_are_is_not_a_thing_to_do(monkeypatch):
    """"The codes follow one rule. Work it out." waited for a step that did the first sentence."""
    import re
    tells = ("the codes in codes.txt follow one rule", "The shed has 15 crates", "the padlock number is 4530", "keep that in mind")
    asked_of = []
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **kw: asked_of.append(prompt) or '{"it_is": "%s"}' % (
        wl._GOES_ON if re.search(r'A piece of a task: "(.*)"', prompt).group(1).startswith(tells) else wl._OWN_THING))

    def things(objective):
        work = {}
        assert wl._divide(_Goal(objective=objective), work)
        return work["things"]

    assert things("the codes in codes.txt follow one rule. Work it out and write the code of the shed to west.txt") == [
        "the codes in codes.txt follow one rule. Work it out", "write the code of the shed to west.txt"]
    assert things("Write its code to west.txt. The shed has 15 crates.") == ["Write its code to west.txt. The shed has 15 crates."]
    assert things("Mend the gate. Paint it.") == ["Mend the gate.", "Paint it."]
    assert things("the padlock number is 4530, keep that in mind. Now copy a.txt to b.txt") == [
        "the padlock number is 4530, keep that in mind.", "Now copy a.txt to b.txt"], "ELI's own reader knows it is told to keep that, whatever the model says"
    assert things("The shed has 15 crates.") == ["The shed has 15 crates."]
    asked_of.clear()
    assert things("from the logs in ~/kite, work out which boat came in second and write only its name to b.txt") == [
        "from the logs in ~/kite, work out which boat came in second", "write only its name to b.txt"] and not asked_of, "no model is needed"


def test_the_names_in_a_list_and_what_not_to_do_are_no_steps_whatever_the_model_says(monkeypatch):
    """A task of ten sentences became twenty "things to do", "the traces" and "with backups" among them, after 24 questions to the model."""
    asked_of = []
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **kw: asked_of.append(prompt) or '{"it_is": "%s"}' % wl._OWN_THING)
    work = {}
    assert wl._divide(_Goal(objective="Go through your history, the traces, the lookup and the code. You twice lit the lamp. "
                            "Report your findings, the risks and how you would check it. Do not change the program until I agree, "
                            "with a backup and a way back. Show me a plan"), work)
    assert work["things"] == ["Go through your history, the traces, the lookup and the code.",
                              "You twice lit the lamp. Report your findings, the risks and how you would check it.",
                              "Do not change the program until I agree, with a backup and a way back. Show me a plan"]
    assert len(asked_of) == 2, asked_of


def test_an_empty_file_is_said_to_be_empty(tmp_path):
    """A telephone number that was nowhere was "written" as an empty file, and the task called finished."""
    from eli.execution.executor_enhanced import execute
    out = tmp_path / "phone.txt"
    asked = f"write the telephone number of Maple Works to {out}"
    wrote = execute("CREATE_FILE", {"path": str(out), "content": ""})
    assert wrote["ok"] and wrote["response"].endswith("There is nothing in it.")
    assert wl._there_now(_Goal(objective=asked), asked).endswith("a file with nothing in it")
    out.write_text("331 204")
    assert wl._there_now(_Goal(objective=asked), asked).endswith("a file: 331 204")


def test_what_was_found_out_on_the_way_shows_in_what_was_made_of_it(tmp_path, monkeypatch):
    """A code worked out and written to its file was given up: no step had said that the rule was found."""
    import json
    import re
    out = tmp_path / "west.txt"
    out.write_text("W30")
    things = ["work out the rule", f"write the code of the West shed to {out}"]
    kinds, asked, second = dict(zip(things, (wl._FINDS, wl._MAKES))), [], [wl._DONE]

    def says(prompt, **kw):
        if "Something that is asked for" in prompt:
            return json.dumps({"it": kinds[re.search(r'asked for: "(.*)"', prompt).group(1)]})
        thing, since = re.search(r"THE THING ASKED FOR: (.*)\n(Since then .*)?", prompt).groups()
        asked.append((thing, bool(since)))
        done = thing == things[1] or since and second[0] == wl._DONE
        return json.dumps({"proof": "W30" if done else "", "it_is": wl._DONE if done else wl._NOT_DONE})

    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", says)
    thought = {"action": "WORK_OUT", "args": {"question": "the rule"}, "outcome": "done", "detail": "W30", "changed": []}
    wrote = {"action": "CREATE_FILE", "args": {"path": str(out)}, "outcome": "done", "detail": "Read back: W30", "changed": [str(out)]}

    def met(*steps):
        asked.clear()
        work = {"steps": list(steps), "met": {}, "things": things}
        assert wl._judge(_Goal(objective=" and ".join(things), metadata={"work": work}), work)
        return work["met"]

    assert met(thought) == {} and asked == [(things[0], False)], "nothing has been made of it yet"
    assert met(thought, wrote) == {things[0]: 1, things[1]: 2}
    assert asked == [(things[0], False), (things[1], False), (things[0], True)], "it is asked again, not taken for done"
    second[0] = wl._NOT_DONE
    assert met(thought, wrote) == {}, "the model still says it was not found out"
    second[0] = wl._DONE
    assert met(wrote) == {}, "written without a step that found anything out"
    assert met(wrote, thought) == {}, "written before it was found out"


def test_what_one_sentence_asks_for_is_done_in_its_order(tmp_path, monkeypatch):
    """One run of the program it was told to repair was taken for running it, repairing it and running it again, by a
    model that called each of them done."""
    import json
    import re
    prog = tmp_path / "cost.py"
    prog.write_text("print(5 * '3')")
    things = [f"run {prog}", "repair it so that it prints 15", "run it again"]
    kinds, asked = dict(zip(things, (wl._RUNS, wl._MAKES, wl._RUNS))), []
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **kw: json.dumps(
        {"it": kinds[re.search(r'asked for: "(.*)"', prompt).group(1)]} if "Something that is asked for" in prompt else
        asked.append(re.search(r"THE THING ASKED FOR: (.*)", prompt).group(1)) or {"proof": "ran", "it_is": wl._DONE}))
    run = {"action": "SHELL_EXEC", "args": {"cmd": f"python {prog}"}, "outcome": "done", "detail": "ran", "changed": []}
    work = {"steps": [dict(run)], "met": {}, "things": things}
    goal = _Goal(objective=", ".join(things), metadata={"work": work})
    assert wl._judge(goal, work) and work["met"] == {things[0]: 1}
    assert asked == things[:2], "what comes after the repair waits for it"
    work["steps"].append(dict(run))
    assert wl._judge(goal, work) and work["met"] == {things[0]: 1}, "running it twice repairs nothing"
    work["steps"].append({"action": "FIX_FILE", "args": {"path": str(prog)}, "outcome": "done", "detail": "fixed", "changed": [str(prog)]})
    assert wl._judge(goal, work) and work["met"] == {things[0]: 1, things[1]: 3}, "the runs before the repair are not the run after it"
    work["steps"].append({**run, "args": {"cmd": f"chmod +x {prog}"}})
    assert wl._judge(goal, work) and things[2] not in work["met"], "run again: the program named first, not a line naming it"
    work["steps"].append(dict(run))
    assert wl._judge(goal, work) and work["met"] == {things[0]: 1, things[1]: 3, things[2]: 5}
    criteria = _Goal(objective="tidy up", success_criteria=["the notes are listed", "the list is saved"])
    kinds.update(dict.fromkeys(criteria.success_criteria, wl._FINDS))
    work = {"steps": [dict(run)], "met": {}}
    assert wl._judge(criteria, work) and work["met"] == dict.fromkeys(criteria.success_criteria, 1), "criteria have no order"
    found = [f"find the code in the files in {tmp_path}", f"write only that code to {tmp_path / 'code.txt'}"]
    kinds.update(zip(found, (wl._FINDS, wl._MAKES)))
    (tmp_path / "code.txt").write_text("4359")
    steps = [{"action": "LIST_DIR", "args": {"path": str(tmp_path)}, "outcome": "done", "detail": "cost.py, code.txt", "changed": []},
             {"action": "READ_FILE", "args": {"path": str(prog)}, "outcome": "done", "detail": "the code is 4359", "changed": []},
             {"action": "CREATE_FILE", "args": {"path": str(tmp_path / "code.txt")}, "outcome": "done",
              "detail": "Created it. Read back: 4359", "changed": [str(tmp_path / "code.txt")]}]
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **kw: json.dumps(
        {"it": kinds[re.search(r'asked for: "(.*)"', prompt).group(1)]} if "Something that is asked for" in prompt else
        {"proof": "4359", "it_is": wl._DONE}))
    work = {"steps": steps, "met": {}, "things": found}
    assert wl._judge(_Goal(objective=" and ".join(found), metadata={"work": work}), work) and work["met"] == {found[0]: 2, found[1]: 3}, \
        "the write read back what was found: it did not find it, and the write is still the step after the finding"
    reads = f"find the code in {prog}"
    kinds[reads] = wl._FINDS
    thought = {"action": "WORK_OUT", "args": {"question": "which code"}, "outcome": "done", "detail": "4359", "changed": []}
    shown = lambda **more: wl._can_have_done(reads, _Goal(objective=reads), {"steps": [{**thought, **more}], "kinds": dict(kinds)})
    assert shown() == [] and shown(saw=[str(prog)]) == [1], "one that thought was at the file it was shown"
    out = str(tmp_path / "cost.txt")
    writes = {**run, "changed": [out]}
    for proof, gave in (("cost.txt: cost: 15", "ran"), ("cost: 15", "ran and wrote cost: 15")):
        steps = [dict(writes), {"action": "FIX_FILE", "args": {"path": str(prog)}, "outcome": "done", "detail": "fixed",
                                "changed": [str(prog)]}, {**writes, "detail": gave}]
        monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, _p=proof, **kw: json.dumps(
            {"it": kinds[re.search(r'asked for: "(.*)"', prompt).group(1)]} if "Something that is asked for" in prompt else
            {"proof": _p if "repair" in prompt.split("THE THING ASKED FOR:")[1] else "ran", "it_is": wl._DONE}))
        monkeypatch.setattr(wl, "_bears", lambda *a: True)
        work = {"steps": steps, "met": {}, "things": things}
        assert wl._judge(_Goal(objective=", ".join(things), metadata={"work": work}), work) and \
            work["met"] == {things[0]: 1, things[1]: 2, things[2]: 3}, "the run that showed the repair was left to the repair"
    work = {"steps": [dict(writes), {**writes, "args": {"cmd": f"cat {prog}"}, "changed": []}, dict(writes)], "met": {}, "things": things}
    assert wl._judge(_Goal(objective=", ".join(things), metadata={"work": work}), work) and work["met"] == {things[0]: 1, things[1]: 3}, \
        "with no repair before it, one run is not both the repair and the run again"


def test_what_a_step_changed_is_read_from_the_record_and_the_disk(tmp_path, monkeypatch):
    """What a program ELI ran wrote is not in the record of changes; the same written again changes nothing."""
    import time
    out = tmp_path / "cost.txt"
    goal = _Goal(objective=f"run {tmp_path / 'cost.py'} and write the cost to {out}")
    record = []
    monkeypatch.setattr("eli.runtime.undo.entries", lambda: record)
    step = {"at": time.time(), "before": wl._state_of(goal)}
    out.write_text("cost: 15")
    assert wl._changed(goal, step) == [str(out)] and "before" not in step
    step = {"at": time.time(), "before": wl._state_of(goal)}
    out.write_text("cost: 15")
    assert wl._changed(goal, step) == [], "the same written again"
    record += [{"goal": "g1", "ended": time.time_ns(), "changes": [{"path": "/x/kept"}]},
               {"goal": "g2", "ended": time.time_ns(), "changes": [{"path": "/x/another goal's"}]},
               {"goal": "g1", "ended": 0, "changes": [{"path": "/x/before the step"}]}]
    assert wl._changed(goal, {"at": time.time() - 1}) == ["/x/kept"]


def test_a_task_is_read_once_as_the_things_it_asks_for(tmp_path, monkeypatch):
    """"run it, mend it so that it adds up, and run it again" was two things, as "mend" is no verb a command starts with:
    running it counted for mending it. A list of names stays in one piece."""
    asked = []
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **k: asked.append(prompt) or (
        '{"it_is": "%s"}' % (wl._OWN_THING if 'A piece of a task: "mend it so that it adds up"' in prompt else wl._GOES_ON)))

    def things(objective):
        goal, work = _Goal(objective=objective), {"steps": [], "met": {}}
        assert wl._divide(goal, work) and wl._divide(goal, work), "read once"
        return wl._asked_for(goal)
    assert things("run sum.py, mend it so that it adds up, and run it again") == ["run sum.py", "mend it so that it adds up", "run it again"]
    assert things("read a.txt, b.txt and c.txt and write the total to d.txt") == ["read a.txt, b.txt and c.txt", "write the total to d.txt"]
    asked.clear()
    assert things("list my notes") == ["list my notes"] and not asked
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda *a, **k: "")
    assert not wl._divide(_Goal(objective="run it, mend it"), {"steps": [], "met": {}}), "not asked now is no answer"


def test_a_file_named_without_its_folder_is_looked_at_where_the_task_is(tmp_path):
    (tmp_path / "cost.txt").write_text("cost: 5555")
    goal = _Goal(objective=f"run {tmp_path}/cost.py and write the price to cost.txt")
    assert "cost: 5555" in wl._there_now(goal, "write the price to cost.txt.") and wl._there_now(goal, "run it again") == ""


def test_a_number_nobody_gave_is_worked_out_or_not_written(monkeypatch):
    """25, 306 and 47 were added up as 288 and written down, and a telephone number that was nowhere was made up."""
    import json
    work = {"steps": [{"action": "READ_FILE", "args": {}, "outcome": "done", "detail": f"{n} crates"} for n in (25, 306, 47)], "met": {}}
    said, asked = {}, []
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **k: asked.append(prompt) or json.dumps(said))

    def writing(text, action="CREATE_FILE", **source):
        said.clear()
        said.update(source)
        return wl._founded(_Goal(objective="write the total"), work, {"ok": True, "action": action, "args": {"content": text}})
    assert writing("378", sum="25 + 306 + 47", where_from="worked out")["ok"]
    wrong = writing("288", sum="25 + 306 + 47", where_from="worked out")
    assert not wrong["ok"] and "= 378" in wrong["reason"] and "288" not in wrong["reason"], "the next step is told the right one only"
    assert writing("126", sum="(25 + 306 + 47) / 3", where_from="worked out")["ok"], "how many there are is no fact to look up"
    assert not writing("288", sum="25 + 263", where_from="worked out")["ok"], "a number made up to fit"
    assert not writing("555 0199", sum="", where_from="not known")["ok"]
    assert writing("width 640", sum="", where_from="left to ELI")["ok"]
    asked.clear()
    assert writing("306 and 47")["ok"] and writing("555", action="READ_FILE")["ok"] and not asked, "nothing to ask about"


def test_eli_does_its_sums_itself(monkeypatch):
    """The planner decided to "calculate the total", found nothing that calculates, and set a timer of that name."""
    from eli.execution.executor_enhanced import execute
    assert execute("CALCULATE", {"sum": "25 + 306 + 47"})["content"] == "25 + 306 + 47 = 378"
    assert execute("CALCULATE", {"sum": "1234567 × 2"})["content"].endswith("= 2469134")
    assert execute("CALCULATE", {"sum": "0.1+0.2"})["content"].endswith("= 0.3")
    for harder, comes_to in {"2^10": "1024", "144 ** 0.5": "12", "3 ** 40": "12157665459056928801", "2 ** -1": "0.5", "sqrt(144)": "12",
                             "15% of 80": "12", "5!": "120", "sin(30°)": "0.5", "sin(pi)": "0", "ln(e)": "1", "ħ * 2": "2.109143634e-34"}.items():
        assert execute("CALCULATE", {"sum": harder})["content"].endswith(f"= {comes_to}"), harder
    for no_sum in ("9**9**9", "factorial(99999999)", "1e300 * 1e300", "(-8) ** 0.5", "0 ** -1", "144", "-7", "__import__('os')", "1/0", "the total"):
        assert execute("CALCULATE", {"sum": no_sum})["ok"] is False
    asked = execute("CALCULATE", {})
    assert asked["ok"] is False and asked["content"] == "Which sum? Give it to me in figures.", "an empty sum is asked for"
    from eli.execution.router_enhanced import route
    answer = route("144 / 12")
    assert (answer["action"], answer["args"], answer["meta"]["matched_by"]) == (
        "CALCULATE", {"sum": "144 / 12"}, "pending_proposal.answer"), "the answer is the sum asked for"
    for said, meant in {"what is 17.5 * 240 + 12?": "17.5 * 240 + 12", "1,200 x 3": "1200 * 3", "work out (25 + 306) / 2": "(25 + 306) / 2",
                        "what is 2^10?": "2**10", "what's 15% of 80?": "15 / 100 * 80", "what is sqrt(144)?": "sqrt(144)"}.items():
        sent = route(said)
        assert (sent["action"], sent["args"].get("sum")) == ("CALCULATE", meant)
    for said in ("what is 2026-10-12", "24/7", "what is 1920x1080", "what is 5", "call 555-0199", "what is 2 + 2 in base 3", "part 3 of 5"):
        assert route(said)["action"] != "CALCULATE", said
    work = {"steps": [{"action": "READ_FILE", "args": {}, "outcome": "done", "detail": "25 and 306"}], "met": {}}
    plan = lambda of: {"ok": True, "action": "CALCULATE", "args": {"sum": of}}
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda *a, **k: pytest.fail("nothing to ask"))
    assert wl._founded(_Goal(), work, plan("25 + 306"))["ok"] and not wl._founded(_Goal(), work, plan("25 + 360"))["ok"]


def test_how_sure_eli_is_of_a_step_is_learned_from_its_own_steps(tmp_path, monkeypatch):
    """The chance of a step was the one learned from people's messages, and what became of the step was never kept."""
    from eli.cognition import epistemics
    from eli.planning import goal_execution
    from eli.runtime import evidence_ledger
    monkeypatch.setattr(evidence_ledger, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    epistemics.forget_fits()
    step = lambda n, outcome, sure=0.9: {"at": n, "action": "READ_FILE", "args": {"path": f"/x/{n}"}, "outcome": outcome, "detail": "", "sure": sure}
    known = lambda: {r["request_id"].split(":")[-1]: r["y"] for r in epistemics.settled(epistemics.STEP)}

    def ended(**work):
        for s in work["steps"]:
            goal_execution.step_taken(_Goal().goal_id, s)
        wl._learn_from(_Goal(), work)
    lent = goal_execution._chance("READ_FILE", 0.9)
    ended(status="stopped", stop_reason="no way on", met={"the first": 1},
          steps=[step(1, "done"), step(2, "done"), step(3, "failed"), step(4, "blocked"), step(5, "refused"), step(6, "done", None)])
    assert known() == {"1": 1.0, "3": 0.0, "5": 0.0}, "what a task given up did not need, and what policy held, say nothing"
    ended(status="done", met={"it": 8}, steps=[step(7, "done"), step(8, "done"), step(9, "unplannable")])
    assert {k: known()[k] for k in "789"} == {"7": 1.0, "8": 1.0, "9": 0.0}, "every step of a finished task helped, the refused repeat did not"
    ended(status="stopped", stop_reason="no way on", met={}, steps=[step(n, "failed") for n in range(10, 22)])
    assert goal_execution._chance("READ_FILE", 0.9) < min(lent, 0.5)
    assert epistemics.calibrate(epistemics.ROUTE, 0.9, class_="llm_intent").n == 0, "it reads its owner no worse for it"
    epistemics.forget_fits()


def test_what_several_steps_gave_can_show_one_thing():
    work = {"steps": [{"action": "READ_FILE", "args": {"path": f"/x/{n}"}, "outcome": "done", "detail": f"{n} crates"} for n in (25, 306)]}
    assert wl._bears("step 1. READ_FILE (path: /x/25): done\n25 crates\n306 crates", work, "")
    assert wl._bears("READ_FILE (path: .../306): done", work, ""), "that it was read shows that it was read"
    work["steps"].append({"action": "CREATE_FILE", "args": {"content": "331"}, "outcome": "done", "detail": "Created it. Read back: 331"})
    assert wl._bears("331", work, ""), "told to write it, and it is there"
    assert not wl._bears("READ_FILE (path: /x/47): done", work, "") and not wl._bears("", work, "") and not wl._bears("25 crates\n99 crates", work, "")


def test_the_planner_is_told_when_it_would_do_the_same_again():
    """Reading the same file twice ended the task: the planner never heard that it had read it."""
    plan = {"ok": True, "action": "READ_FILE", "args": {"path": "/x/a"}}
    read = {**plan, "outcome": "done", "detail": "a"}
    again = wl._new({"steps": [read]}, plan)
    assert not again["ok"] and "step 1 did exactly this" in again["reason"]
    assert wl._new({"steps": [read, {"action": "FIX_FILE", "args": {}, "outcome": "done"}]}, plan)["ok"], "it may read otherwise now"
    failed = {**read, "outcome": "failed", "detail": "That is not a table."}
    other = {"action": "ANALYZE_IMAGE", "args": {"path": "/x/a"}, "outcome": "failed", "detail": "That is not a picture."}
    assert wl._new({"steps": [failed, other]}, plan)["again"] == 1, "two that can't read a file took turns on it"
    assert wl._new({"steps": [failed, {"action": "FIX_FILE", "args": {}, "outcome": "done"}]}, plan)["ok"], "it may read otherwise now"
    assert wl._new({"steps": [{**failed, "detail": "The request timed out."}]}, plan)["ok"], "that may pass"


def test_what_is_to_be_in_a_file_is_not_put_somewhere_else(tmp_path):
    """The name was to go into second.txt, and went into ELI's notes."""
    thing = f"write only its name to {tmp_path}/second.txt"
    goal, work = _Goal(objective=thing), {"steps": []}
    cannot = wl._cannot_be_next(goal, work, thing)
    assert {"WRITE_NOTE", "NEW_NOTE", "MEMORY_STORE", "GENERATE_DOCUMENT"} <= cannot
    assert not cannot & {"CREATE_FILE", "COPY_FILE", "MOVE_FILE", "SHELL_EXEC", "UNDO", "WORK_OUT"}
    (tmp_path / "second.txt").write_text("Pike")
    assert "WRITE_NOTE" not in wl._cannot_be_next(goal, work, thing) and "WRITE_NOTE" not in wl._cannot_be_next(goal, work, "note it down")


def test_making_a_file_the_task_names_does_not_wait_on_how_undecided_the_model_was(tmp_path):
    """The right last step of a task, its answer into the file it was told, waited for the owner at "a 13% chance"."""
    from eli.planning.goal_execution import likely_misread
    (tmp_path / "log.txt").write_text("x")
    goal = _Goal(objective=f"work the code out from {tmp_path}/log.txt and write it to {tmp_path}/west.txt")
    step = lambda action, **args: wl._as_told(goal, {"ok": True, "action": action, "args": args, "chance": 0.13})
    assert not likely_misread(step("CREATE_FILE", path=f"{tmp_path}/west.txt", content="W30"))
    for held in (step("CREATE_FILE", path=f"{tmp_path}/log.txt", content="W30"), step("CREATE_FILE", path=f"{tmp_path}/other.txt", content="W30"),
                 step("DELETE_FILE", path=f"{tmp_path}/log.txt"), step("MOVE_FILE", path=f"{tmp_path}/log.txt", to=f"{tmp_path}/west.txt"),
                 step("WRITE_NOTE", text="W30")):
        assert likely_misread(held), held
    assert not likely_misread(step("WORK_OUT", question="which code")) and not likely_misread(step("READ_FILE", path=f"{tmp_path}/log.txt"))


def test_what_was_thought_out_is_a_step_with_everything_known_before_it(tmp_path, monkeypatch):
    """Which boat came in second was in the steps, and no action could say so: a model filed the question in the calendar."""
    (tmp_path / "log.txt").write_text("The Pike came in after the Otter.")
    goal = _Goal(objective=f"say which boat came in second, from {tmp_path}/log.txt")
    goal.metadata = {"work": {"status": "active", "attempts": 1, "judged": 1, "met": {}, "things": [goal.objective], "steps": [
        {"action": "READ_FILE", "args": {"path": f"{tmp_path}/log.txt"}, "outcome": "done", "detail": "The Pike came in after the Otter."}]}}
    asked = []
    monkeypatch.setattr("eli.planning.goal_execution.plan_goal", lambda g, **k: {
        "ok": True, "action": "WORK_OUT", "args": {"question": "which came in second"}, "confidence": 0.95, "objective": g.objective})
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **k: asked.append(prompt) or (
        "Pike" if "THE WORKING" in prompt else "The Otter came first, so the second is the Pike."))
    monkeypatch.setattr(wl, "_judge", lambda *a: True)
    wl.advance_goal(goal)
    step = goal.metadata["work"]["steps"][-1]
    assert (step["action"], step["outcome"], step["detail"]) == ("WORK_OUT", "done", "Pike"), "the answer without its working"
    from eli.execution.executor_enhanced import execute
    for held, given in (('{"answer": "the Pike", "known_is": "enough"}', "the Pike"), ('{"answer": "', None),
                        ('{"answer": "the pier log", "known_is": "not enough"}', "What is known is not enough: the pier log")):
        monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, _h=held, **k: _h if "THE WORKING" in prompt else "Otter, Pike.")
        came_to = execute("WORK_OUT", {"question": "which came in second"})
        assert came_to["ok"] is bool(given) and came_to["response"].startswith(given or "The model gave no answer to it.")
    assert step["args"] == {"question": "which came in second"}, "what was known is in the steps already"
    assert step["saw"] == [str(tmp_path / "log.txt")], "and it was shown the file"
    assert "The Pike came in after the Otter." in asked[0] and goal.objective in asked[0]
    work, once_more = goal.metadata["work"], {"ok": True, "action": "WORK_OUT", "args": {"question": "is it really the Pike"}}
    assert wl._new(work, once_more)["again"] == 2, "nothing has come in since"
    work["steps"].append({"action": "READ_FILE", "args": {}, "outcome": "done", "detail": "x"})
    assert wl._new(work, once_more)["ok"]
    work["steps"].append({"action": "WORK_OUT", "args": {}, "outcome": "done", "detail": "it opened at 1874"})
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda *a, **k: '{"sum": "", "where_from": "not known"}')
    assert not wl._founded(goal, work, {"ok": True, "action": "CREATE_FILE", "args": {"content": "1874"}})["ok"], "thinking of a number does not make it known"


def test_before_it_gives_up_another_action_is_looked_for():
    """The sum was known and the file was there to write, and the task ended on the same note written again and again."""
    again = {"action": "WRITE_NOTE", "args": {"text": "378"}, "outcome": "unplannable", "detail": "step 6 did exactly this"}
    work = {"steps": [again], "met": {}}
    goal = _Goal()
    work["steps"].append(dict(again))
    assert wl._tried_twice(work["steps"]) == "WRITE_NOTE" and not wl._no_way_on(goal, work)
    work["steps"].append({**again, "action": "LIST_DIR", "args": {}})
    assert wl._no_way_on(goal, work), "the other way led nowhere either"
    nothing = {"action": "CHAT", "args": {}, "outcome": "unplannable", "detail": "no action of ELI's brings it further"}
    assert wl._no_way_on(goal, {"steps": [nothing, dict(nothing)], "met": {}})


def test_a_shell_inside_the_shell_is_taken_off():
    from eli.execution.effectors.shell import plain_line
    assert plain_line("/bin/bash -c 'find /x -name \"*.tmp\"'") == 'find /x -name "*.tmp"'
    for same in ("ls -la", "bash script.sh", "bash -c 'ls' && rm x", "echo 'open"):
        assert plain_line(same) == same


def test_a_folder_where_the_program_goes_is_told_to_be_given_to_one(tmp_path):
    """The model left "find" out of `find <folder> -name '*.tmp' -delete`; told to put the program that runs files of its
    kind in front, it put bash in front of the folder."""
    from eli.execution.effectors.shell import _A_FOLDER, _NO_PROGRAM, _not_started
    (tmp_path / "notes").mkdir()
    (tmp_path / "plan.txt").write_text("not a program")
    assert _not_started(f"{tmp_path} -name '*.tmp' -exec rm {{}} \\;", "/") == _A_FOLDER
    assert _not_started(f"/bin/bash {tmp_path} -name '*.tmp'", "/") == _A_FOLDER, "the script bash was given"
    assert _not_started(["notes", "-l"], str(tmp_path)) == _A_FOLDER
    assert _not_started(str(tmp_path / "plan.txt"), "/") == _NO_PROGRAM


def test_a_file_the_system_will_not_start_is_told_what_runs_it(monkeypatch, tmp_path):
    """Told only to put "the program that runs files of its kind" in front of cost.py, the model made it executable, the
    shell read the Python as shell commands (status 2), and the task was given up."""
    from eli.execution.effectors.shell import _NO_PROGRAM, _READ_AS_SHELL, _not_started, _read_as_shell
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}" if name == "python3" else None)
    cost, tool, plan = tmp_path / "cost.py", tmp_path / "tool.txt", tmp_path / "fix.sh"
    cost.write_text("price = 57\n")
    tool.write_text("#!/usr/bin/env ruby\nputs 1\n")
    plan.write_text("echo hi\n")
    assert _not_started(str(cost), "/") == f"{_NO_PROGRAM} For {cost} that is: python3 {cost}"
    assert _not_started(["./tool.txt"], str(tmp_path)) == f"{_NO_PROGRAM} For ./tool.txt that is: ruby ./tool.txt"
    assert _read_as_shell(str(cost), "/") == f"{_READ_AS_SHELL} For {cost} that is: python3 {cost}"
    for read_right in (f"python3 {cost}", str(tool), str(plan)):
        assert _read_as_shell(read_right, "/") == "", read_right


def test_several_steps_can_do_one_thing_between_them(monkeypatch, tmp_path):
    """Three files were asked for and read one by one; asked which step showed it, the model said none, and read on."""
    import json
    files = [tmp_path / f"{n}.txt" for n in (25, 306, 47)]
    for f in files:
        f.write_text(f"{f.stem} crates")
    steps = [{"action": "READ_FILE", "args": {"path": str(f)}, "outcome": "done", "detail": f"{f.stem} crates"} for f in files]
    asked = f"read 25.txt, 306.txt and 47.txt in {tmp_path}"
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **k: json.dumps(
        {"it": wl._FINDS} if "Something that is asked for" in prompt else {"proof": "25 crates", "it_is": wl._DONE}))
    work = {"steps": steps[:1], "met": {}}
    assert wl._judge(_Goal(objective=asked), work) and work["met"] == {}, "one of three is not the three"
    work = {"steps": steps, "met": {}}
    assert wl._judge(_Goal(objective=asked), work) and work["met"] == {asked: 1}
    by_command = [{"action": "SHELL_EXEC", "args": {"cmd": f"cat {tmp_path}/*.txt"}, "outcome": "done", "detail": "25 crates\n306 crates\n47 crates"}]
    work = {"steps": by_command, "met": {}}
    assert wl._judge(_Goal(objective=asked), work) and work["met"] == {asked: 1}, "what they hold was given"


def test_a_file_nobody_named_is_not_opened(tmp_path):
    """Told to look into its own history, ELI opened a log it had made up the name of, and the next one the same way."""
    from eli.cognition.llm_intent import _made_up_file, _opens_a_file
    (tmp_path / "gate.txt").write_text("rowan")
    opens = lambda path, known="look into your history": _made_up_file({"action": "READ_FILE", "args": {"path": str(path)}}, known)
    assert opens("/var/logs/history.log") == "/var/logs/history.log"
    assert opens(tmp_path / "gate.txt") == "", "it is there"
    assert opens(tmp_path / "shed.txt", "read shed.txt and tell me its code") == "", "the person named it, and hears that it is not there"
    assert _made_up_file({"action": "CREATE_FILE", "args": {"path": str(tmp_path / "new.txt")}}, "") == "", "a file that is made is not there yet"
    assert _opens_a_file("READ_FILE") and not _opens_a_file("EXPLAIN_FAILURE_LOG")
