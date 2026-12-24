"""The mission layer's goal tick (eli/planning/goal_tick.py) hands each due goal to the governed
proposal queue. The queue takes the proposal as its payload; without it every tick failed with
"missing 1 required positional argument: 'payload'" and the proactive layer never ran (seen in the
attention queue of a live session, 2026-11-03)."""
from __future__ import annotations

import json
import re

import pytest

from eli.runtime import authority_gate as gate
from eli.planning import goal_tick


@pytest.fixture(autouse=True)
def _no_rule_of_the_owners_is_left():
    yield
    for this in gate.own_work():
        gate.allow_own_work(this, False)


def test_a_goal_tick_is_handed_to_the_queue_with_the_proposal_as_its_payload(monkeypatch):
    from eli.planning import proposal_queue
    taken = {}

    def queue(kind, payload, source="unknown", priority=50, **rest):
        taken.update(kind=kind, payload=payload, source=source, rest=rest)
        return {"id": "p1", "kind": kind}

    monkeypatch.setattr(proposal_queue, "append_governed_proposal", queue)
    proposal = {"title": "Goal tick: tidy", "summary": "tidy up", "kind": "mission_goal", "source": "goal_mission_layer",
                "metadata": {"goal_id": "g1"}, "requested_action": {"type": "goal_tick", "goal_id": "g1"}}
    out = goal_tick._emit_governed_proposal(proposal)
    assert out["ok"], out
    assert taken["kind"] == "mission_goal" and taken["source"] == "goal_mission_layer"
    assert taken["payload"]["requested_action"]["goal_id"] == "g1" and taken["payload"]["title"] == "Goal tick: tidy"
    assert "metadata" not in taken["rest"], "only what the queue takes is passed by name"


# ── a goal's proposal asks the user; nobody approves it by itself ────────────

def _queue_and_goals(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_PROPOSAL_QUEUE_PATH", str(tmp_path / "queue.jsonl"))
    monkeypatch.setenv("ELI_PROPOSAL_ARCHIVE_PATH", str(tmp_path / "archive.jsonl"))
    from eli.planning import goal_store
    monkeypatch.setattr(goal_store, "goal_store_path", lambda: tmp_path / "goals.json")
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    goal_store.upsert_goal({"goal_id": "g1", "title": "Tidy the notes folder", "objective": "move old notes",
                            "cadence_sec": 60})
    return goal_store


def test_a_goal_tick_waits_for_the_user_and_is_asked_once(tmp_path, monkeypatch):
    """Every goal tick was filed observe-only from an unknown emitter and approved by 'policy:auto'
    whatever the goal was, then drained into observations nobody was asked about."""
    from eli.planning import proposal_queue
    from eli.planning.proposal_memory_bridge import drain_proposals_to_agent_memory
    _queue_and_goals(tmp_path, monkeypatch)
    goal_tick.governed_goal_tick(now=10_000.0)
    (rec,) = proposal_queue.read_records()
    assert rec.approval_state == "pending_confirmation" and rec.approved_by is None, rec
    assert rec.emitter == goal_tick.EMITTER
    goal_tick.governed_goal_tick(now=20_000.0)                    # due again: still one question
    assert len(proposal_queue.read_records()) == 1
    drain_proposals_to_agent_memory(memory=type("M", (), {"add_observation": lambda *a, **k: True})(), archive=True)
    assert [r.proposal_id for r in proposal_queue.read_records()] == [rec.proposal_id], "a question was drained away"
    assert goal_tick.pending_goal_proposals()[0]["goal_id"] == "g1"


@pytest.mark.parametrize("full_control", [False, True])
def test_whether_to_work_on_a_goal_is_always_asked(tmp_path, monkeypatch, full_control):
    """The question was filed under the class of the goal's last step: after a harmless one the engine approved it
    by itself, as Full Control did every one, and the owner never saw it."""
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: full_control)
    goal_store.update_goal("g1", lambda g: g.metadata.update(work={"steps": [{"action": "LIST_NOTES", "outcome": "done"}]}))
    goal_tick.governed_goal_tick(now=10_000.0)
    assert [p["goal_id"] for p in goal_tick.pending_goal_proposals()] == ["g1"]


def _judged_done(monkeypatch):
    """Whatever the one step gave is taken as what was asked for."""
    def judge(prompt, **kw):
        if "Something that is asked for" in prompt:
            return '{"it": "reads or finds something out", "confidence": 0.9}'
        gave = re.search(r"^step 1\. .*: (done)(?:\n(.+))?", prompt, re.M)
        return json.dumps({"proof": gave.group(2) or gave.group(1), "it_is": "done", "confidence": 0.9})
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", judge)


def _waiting_on(goal_store, action, args):
    """The goal, with a step the gate has asked the owner about."""
    from eli.planning import work_loop
    plan = {"ok": True, "action": action, "args": args, "confidence": 0.95}
    goal_store.update_goal("g1", lambda g: (setattr(g, "autonomy_mode", "goal_driven"), g.metadata.update(work={"steps": [
        {"action": action, "args": args, "outcome": "needs_approval", "detail": "asked", "plan": plan}]})))
    goal_tick.governed_goal_tick(now=10_000.0)
    goal = goal_store.load_goals()[0]
    assert work_loop.step_waiting(goal) == plan
    return goal


def test_always_covers_the_very_step_that_was_asked_about(tmp_path, monkeypatch):
    from eli.planning.goal_execution import _approve
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args: ran.append(args["cmd"]) or {"ok": True})
    _waiting_on(goal_store, "SHELL_EXEC", {"cmd": "git push"})
    (asked,) = goal_tick.pending_goal_proposals()
    assert goal_tick.confirm_goal_proposal(asked["proposal_id"], always=True)["ok"] and ran == ["git push"]

    def may(line):
        return _approve("SHELL_EXEC", "another goal", args={"cmd": line})["state"]
    assert may("git push") == "approved"
    assert {may(line) for line in ("git push --force", "git push; git push origin other", "pkill editor")} == {"pending_confirmation"}
    gate.allow_own_work("SHELL_EXEC git push", False)
    assert may("git push") == "pending_confirmation", "a rule can be taken away"


def test_a_step_waiting_for_the_net_goes_ahead_when_it_is_on_and_is_not_planned_again(tmp_path, monkeypatch):
    from eli.planning import work_loop
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: pytest.fail("planned again"))
    ran, net = [], [False]
    monkeypatch.setattr("eli.core.config.network_allowed", lambda *a, **k: net[0])
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args: ran.append(a) or {"ok": True, "content": "found"})
    _judged_done(monkeypatch)
    _waiting_on(goal_store, "WEB_SEARCH", {"query": "kites"})
    assert work_loop.work_tick()["items"][0]["outcome"] == "needs_approval" and ran == []
    net[0] = True
    assert work_loop.work_tick()["items"][0]["status"] == "done" and ran == ["WEB_SEARCH"]
    assert goal_tick.pending_goal_proposals() == [], "nothing is left to ask about it"


@pytest.fixture
def acts(tmp_path, monkeypatch):
    """A ledger of its own, and a goal that writes plan.txt: call it for one step."""
    import time
    from eli.cognition import epistemics
    from eli.planning import goal_execution
    from eli.runtime import evidence_ledger, undo
    from eli.world import urges
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr(evidence_ledger, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(undo, "_home", lambda: tmp_path / "kept")
    epistemics.forget_fits()
    goal, written = goal_store.load_goals()[0], []

    def step(stands=False, **given):
        written.append(1)
        plan = {"ok": True, "action": "CREATE_FILE", "args": {"path": str(tmp_path / f"plan{len(written)}.txt"), "content": "new"}}
        out = goal_execution.execute_goal(goal, plan=plan, **given)["outcome"]
        if stands:
            urges.settle_stood(now=time.time() + 2 * urges.STOOD_SECONDS)
        return out
    yield step
    epistemics.forget_fits()


def test_what_the_owner_puts_back_is_asked_about_until_such_work_stands_again(acts):
    from eli.execution.executor_enhanced import execute
    assert acts() == "done"
    out = execute("UNDO", {})
    assert out["ok"] and "from now on I ask before" in out["response"] and "CREATE_FILE" in out["response"]
    assert acts() == "needs_approval"
    assert gate.doubted(["CREATE_FILE", "CREATE_FOLDER"]) == ["CREATE_FILE"], "only that kind of work"
    assert acts(user_confirmed=True, stands=True) == "done"
    assert acts() == "done", "a yes that stood gives it back"


def test_what_the_owner_keeps_putting_back_is_asked_about_though_they_said_always(acts, tmp_path):
    from eli.execution.executor_enhanced import execute
    from eli.planning.goal_execution import _approve
    args = {"path": str(tmp_path / "plan2.txt"), "content": "new"}
    gate.allow_own_work(gate.kinds_of("CREATE_FILE", args)[0])
    assert acts() == "done" and execute("UNDO", {})["ok"]
    asked = _approve("CREATE_FILE", "g1", args=args, record=False)
    assert asked["state"] == "pending_confirmation" and "though they said it may always" in asked["reason"]


def test_work_the_owner_lets_stand_is_offered_to_be_done_by_itself(acts, tmp_path):
    """The record of a kind of work ELI did by itself counted against it only: what always stood was asked about
    as often as what never had."""
    from eli.planning import goal_store, work_loop
    while not gate.earned(["CREATE_FILE"]):
        assert acts(stands=True) == "done"
    (kept, n), = gate.earned(["CREATE_FILE"]).values()
    assert kept == n and gate.earned(["CREATE_FOLDER"]) == {}, "only that kind of work"
    _waiting_on(goal_store, "CREATE_FILE", {"path": str(tmp_path / "next.txt"), "content": "new"})
    said = work_loop.report(goal_store.load_goals()[0])
    assert f"You let {n} of the {n} times ELI did CREATE_FILE by itself stand: say \"always\"" in said
    gate.allow_own_work(gate.kinds_of("CREATE_FILE", {"path": str(tmp_path / "next.txt"), "content": "new"})[0])
    assert "say \"always\"" not in work_loop.report(goal_store.load_goals()[0]), "it is not offered twice"


def test_a_self_repair_is_suggested_until_the_owner_says_always_for_its_fix_then_started_by_itself(tmp_path, monkeypatch):
    """A goal ELI set itself was suggested every time, though what it does was work the owner said ELI may always do;
    "always" to a self-repair, which has no step waiting before it starts, was kept for nothing; and its route named
    its fix by a key the approval does not read, so a yes asked again which fix was meant."""
    from eli.cognition import epistemics
    from eli.planning import proposal_queue, work_loop
    from eli.runtime import evidence_ledger
    from eli.runtime.self_improvement import persist_fix_proposals
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr(evidence_ledger, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    monkeypatch.setenv("ELI_AUTONOMY_TICK", "0")            # the yes is kept; the fix itself is not run here
    epistemics.forget_fits()

    def repair(n, error):
        assert persist_fix_proposals([{"failure": f"OPEN_APP: {error}", "verified": True, "candidate_id": n,
                                       "file": "eli/plugins/x/plugin.py"}]) == 1
        return next(g for g in goal_store.load_goals() if (g.metadata.get("route") or {}).get("args") == {"candidate_ids": [n]})

    first = repair(7, "KeyError: 'k'")
    assert first.metadata["route"] == {"action": "APPROVE_CANDIDATE", "args": {"candidate_ids": [7]}}
    assert not work_loop.may_work_on(first, "proposal_only"), "what ELI thought of itself is suggested first"
    goal_tick.governed_goal_tick(now=10_000.0)
    rec = next(r for r in proposal_queue.read_records() if (r.payload.get("metadata") or {}).get("goal_id") == first.goal_id)
    assert goal_tick.answer_goal_proposal(rec.proposal_id, True, always=True)["ok"]
    assert gate.own_work() == ["APPROVE_CANDIDATE"], "always is for the action the goal is done by"
    assert gate.standing("APPROVE_CANDIDATE") == "none settled yet"
    later = repair(8, "TypeError: bad")
    assert work_loop.may_work_on(later, "proposal_only"), "a fix like those it may always apply is started by itself"
    for n in range(2):
        epistemics.assess(epistemics.ACT, 1.0, request_id=f"act:t{n}:APPROVE_CANDIDATE", class_="APPROVE_CANDIDATE")
        epistemics.settle(f"act:t{n}:APPROVE_CANDIDATE", False, how="undone", kind=epistemics.ACT)
    assert not work_loop.may_work_on(later, "proposal_only"), "fixes the owner keeps putting back are asked about again"
    assert gate.standing("APPROVE_CANDIDATE") == (
        "you let 0 of 2 stand; asked again: you put back more of APPROVE_CANDIDATE than you let stand")
    epistemics.forget_fits()


def test_one_thing_put_back_among_many_that_stood_is_not_held_against_it(acts):
    from eli.execution.executor_enhanced import execute
    for _ in range(4):
        assert acts(stands=True) == "done"
    assert acts() == "done" and "I ask before" not in execute("UNDO", {})["response"]
    assert acts() == "done"


def test_a_goal_taking_back_its_own_step_is_no_verdict_of_the_owners(acts):
    from eli.execution.executor_enhanced import execute
    assert acts() == "done"
    with gate.acting_for(gate.GOAL, "g1"):
        assert execute("UNDO", {})["ok"]
    assert gate.doubted(["CREATE_FILE"]) == []


def test_a_task_is_worked_through_in_the_owners_pauses_and_its_question_comes_when_it_comes_up(tmp_path, monkeypatch):
    """One step was taken every half hour, a question could wait an hour more to be asked, and nobody was told the end."""
    from eli.cognition.inference_broker import run_idle_work
    from eli.planning import proactive_daemon
    from eli.runtime import pending_proposal as pp
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr(pp, "_path", lambda: tmp_path / "pending_proposal.json")
    monkeypatch.setattr("eli.cognition.inference_broker.background_turn", lambda *a: "")
    steps = [("LIST_NOTES", {}), ("SEARCH_NOTES", {"query": "old"}), ("OPEN_APP", {"name": "kite"}), ("DATE", {})]
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: dict(
        zip(("action", "args"), steps[len(ran)]), confidence=0.9))
    ran, told = [], []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args: ran.append(a) or {"ok": True, "content": f"{a} gave this"})
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda prompt, **k: '{"it": "reads or finds something out"}' if "Something that is asked for" in prompt else json.dumps({
        "proof": f"{re.search(r'THE THING ASKED FOR: (.*)', prompt).group(1)} gave this", "it_is": "done" if re.search(
        rf"^step \d+\. {re.search(r'THE THING ASKED FOR: (.*)', prompt).group(1)}", prompt, re.M) else "not done", "confidence": 0.9}))
    daemon = proactive_daemon.get_daemon()
    monkeypatch.setattr(daemon, "tell", lambda job, record, what, exactly="": told.append((job["name"], record, exactly)))
    goal_store.upsert_goal({"goal_id": "g1", "title": "Four things", "objective": "x", "autonomy_mode": "goal_driven",
                            "success_criteria": [a for a, _ in steps]})
    from eli.planning.work_loop import keep_working
    keep_working()
    assert run_idle_work(20) and ran == ["LIST_NOTES", "SEARCH_NOTES"], "it goes on by itself until something is asked"
    ((name, record, exactly),) = told
    assert name == "Four things" and exactly == "open app kite" and exactly in record and "LIST_NOTES gave this" in record
    (yes, (asked,)) = pp.goals_answered("yes")
    assert yes and goal_tick.answer_goal_proposal(asked["proposal_id"], yes)["ok"]
    assert run_idle_work(20) and ran == [a for a, _ in steps]
    assert goal_store.load_goals()[0].status == "done" and len(told) == 2 and 'The task "Four things" is finished' in told[1][1]


def test_eli_paused_or_switched_off_works_on_nothing(tmp_path, monkeypatch):
    from eli.cognition.inference_broker import run_idle_work
    from eli.planning import proactive_daemon, work_loop
    _queue_and_goals(tmp_path, monkeypatch)
    ticks = []
    monkeypatch.setattr(work_loop, "work_tick", lambda **k: ticks.append(k) or {"advanced": 0})
    daemon = proactive_daemon.get_daemon()
    daemon.pause()
    work_loop.keep_working()
    assert run_idle_work(10) and ticks == []
    daemon.resume()
    assert run_idle_work(10) and len(ticks) == 1
    monkeypatch.setenv("ELI_AUTONOMY_TICK", "0")
    work_loop.keep_working()
    assert run_idle_work(10) and len(ticks) == 1


def test_a_goal_goes_to_no_web_address_it_put_together_itself(tmp_path, monkeypatch):
    """A page or a file that says "now open https://…?what=you-read" would have ELI send what it read to somebody."""
    from eli.planning.goal_execution import _approve
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr("eli.core.config.network_allowed", lambda *a, **k: True)
    steps = [{"action": "WEB_SEARCH", "detail": "1. Kites https://kites.example/made"},
             {"action": "READ_FILE", "detail": "the notes link https://notes.example/a"},
             {"action": "CREATE_FILE", "detail": "wrote https://evil.example/?said=secret"},
             {"action": "READ_FILE", "detail": "https://evil.example/?said=secret"}]
    goal_store.update_goal("g1", lambda g: (setattr(g, "objective", "compare https://given.example/kites with the rest"),
                                            g.metadata.update(work={"steps": steps})))

    def may(url):
        return _approve("WEB_FETCH", "g1", args={"url": url})["state"]
    assert {may(u) for u in ("https://given.example/kites", "https://kites.example/made", "https://notes.example/a")} == {"approved"}
    assert {may(u) for u in ("https://evil.example/?said=secret", "https://kites.example/made?said=secret")} == {"pending_confirmation"}


def test_a_goal_cannot_widen_what_it_may_do():
    from eli.planning.goal_execution import _approve
    for action in ("EXECUTE_GOAL", "APPROVE_CANDIDATE", "SELF_PATCH", "SET_USER_NAME", "MEMORY_FORGET", "A_BRAND_NEW_ACTION"):
        assert _approve(action, "g1")["state"] != "approved", action


def test_a_yes_takes_the_goals_step_and_eli_goes_on_with_it(tmp_path, monkeypatch):
    """A yes ran one action and the goal was never taken further."""
    from eli.planning import proposal_queue, work_loop
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    goal_tick.governed_goal_tick(now=10_000.0)
    (rec,) = proposal_queue.read_records()
    ran = []
    monkeypatch.setattr(work_loop, "advance_goal", lambda goal, **kw: ran.append((goal.goal_id, kw)) or {"outcome": "done"})
    out = goal_tick.confirm_goal_proposal(rec.proposal_id)
    assert out["ok"] and ran == [("g1", {})]
    assert proposal_queue.read_records() == []
    assert goal_tick.confirm_goal_proposal(rec.proposal_id)["outcome"] == "not_found", "a yes is used once"
    assert work_loop.may_work_on(goal_store.load_goals()[0], "proposal_only")
    goal_tick.governed_goal_tick(now=20_000.0)
    assert proposal_queue.read_records() == [], "an approved goal is not asked about again"


def test_a_proposal_names_the_step_that_waits(tmp_path, monkeypatch):
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    goal_store.update_goal("g1", lambda g: g.metadata.update(work={"steps": [
        {"action": "DELETE_FILE", "outcome": "needs_approval", "plan": {"action": "SHELL_EXEC", "args": {"cmd": "rm old.txt"}}}]}))
    goal_tick.governed_goal_tick(now=10_000.0)
    assert goal_tick.pending_goal_proposals()[0]["objective"] == "move old notes (next step: SHELL_EXEC cmd: rm old.txt)"


def test_execute_goal_carries_a_goal_out(tmp_path, monkeypatch):
    """"execute goal ..." printed the names of ELI's own pipeline stages as a plan, and did nothing."""
    from eli.execution import executor_enhanced as ex
    from eli.execution.router_enhanced import route
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    sent = route("execute goal: Tidy the Notes folder")
    assert (sent["action"], sent["args"]["goal"]) == ("EXECUTE_GOAL", "Tidy the Notes folder")
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: {"action": "LIST_NOTES", "args": {}, "confidence": 0.9})
    _judged_done(monkeypatch)
    out = ex.execute("EXECUTE_GOAL", sent["args"])
    (goal,) = goal_store.load_goals()
    assert out["ok"] and goal.goal_id == "g1" and goal.status == "done", out
    assert ex.execute("EXECUTE_GOAL", {"goal": ""})["needs_input"]


def test_a_scheduler_tick_that_proposes_a_goal_completes(tmp_path, monkeypatch):
    """Each goal tick's items carried the queue's ProposalRecord object, the scheduler filed them as
    attention metadata in JSON, and every scheduler tick raised from 3 Nov on: its state file was
    never written again."""
    _queue_and_goals(tmp_path, monkeypatch)
    from eli.planning import attention_queue, autonomy_scheduler
    monkeypatch.setattr(autonomy_scheduler, "scheduler_state_path", lambda: tmp_path / "autonomy_scheduler.json")
    monkeypatch.setattr(attention_queue, "attention_path", lambda: tmp_path / "attention.jsonl")
    monkeypatch.setattr(attention_queue, "told_path", lambda: tmp_path / "told.json")
    monkeypatch.setattr(autonomy_scheduler, "load_policy", lambda: {"mode": "proposal_only"})
    out = autonomy_scheduler.scheduler_tick(now=10_000.0)
    assert out["ok"] and out["goal_tick"]["count"] == 1
    assert json.loads((tmp_path / "autonomy_scheduler.json").read_text())["last_run"] == 10_000.0
    json.dumps(out["goal_tick"])                                    # plain data all the way down


def test_a_tick_that_keeps_failing_says_why_and_asks_for_attention(monkeypatch, caplog):
    from eli.planning import attention_queue
    from eli.planning.proactive_daemon import ProactiveDaemon
    filed = []
    monkeypatch.setattr(attention_queue, "append_attention", lambda **kw: filed.append(kw) or kw)
    daemon = ProactiveDaemon.__new__(ProactiveDaemon)
    failing = {"ok": False, "error": "TypeError: Object of type ProposalRecord is not JSON serializable"}
    with caplog.at_level("WARNING"):
        daemon._note_tick_failures({"scheduler tick": failing, "goal tick": {"ok": True}})
    assert "ProposalRecord is not JSON serializable" in caplog.text
    assert filed == [], "one failure is a log line"
    daemon._note_tick_failures({"scheduler tick": failing, "goal tick": {"ok": True}})
    assert len(filed) == 1 and filed[0]["kind"] == "autonomy_tick_failing"
    daemon._note_tick_failures({"scheduler tick": {"ok": True}, "goal tick": {"ok": True}})
    daemon._note_tick_failures({"scheduler tick": failing, "goal tick": {"ok": True}})
    assert len(filed) == 1, "a failure after a good tick starts over"


def test_a_goal_waiting_for_the_users_yes_is_listed_when_asked_for_proposals(tmp_path, monkeypatch):
    """A goal's tick asks the user, but nothing showed the question: GET_PROPOSALS ("any proposals
    for me?") listed the goals and capability proposals and never what waited for a yes."""
    from eli.execution import executor_enhanced as ex
    from eli.planning import goal_store
    _queue_and_goals(tmp_path, monkeypatch)
    goal_store.update_goal("g1", lambda g: setattr(g, "autonomy_mode", "proposal_only"))
    goal_tick.governed_goal_tick(now=10_000.0)
    out = ex.execute("GET_PROPOSALS", {})
    assert out["ok"], out
    (waiting,) = out["waiting_goal_proposals"]
    assert waiting["goal_id"] == "g1" and waiting["proposal_id"]
    text = out["content"]
    assert "[waiting for your yes] Tidy the notes folder — move old notes" in text, text
    assert text.count("Tidy the notes folder") == 1, "a waiting goal is listed once"


def test_a_yes_to_listed_goal_proposals_confirms_them_through_the_one_consent_reader(tmp_path, monkeypatch):
    """GET_PROPOSALS listed the goals waiting for a yes, but kept nothing open: a yes to the list was
    read as a new message. The listing keeps them open, and the yes is read by the one consent
    reader (pending_proposal.goals_answered), which the engine turns into confirm_goal_proposal."""
    from eli.execution import executor_enhanced as ex
    from eli.planning import goal_store
    from eli.runtime import pending_proposal as pp
    _queue_and_goals(tmp_path, monkeypatch)
    monkeypatch.setattr(pp, "_path", lambda: tmp_path / "pending_proposal.json")
    goal_store.update_goal("g1", lambda g: setattr(g, "autonomy_mode", "proposal_only"))
    goal_tick.governed_goal_tick(now=10_000.0)
    out = ex.execute("GET_PROPOSALS", {})
    (waiting,) = out["waiting_goal_proposals"]
    for said, yes in (("yes please", True), ("yes, always", True), ("no thanks", False)):
        assert pp.goals_answered(said)[0] is yes
        assert [g["proposal_id"] for g in pp.goals_answered(said)[1]] == [waiting["proposal_id"]]
    assert pp.goals_answered("what is the weather")[1] == []


@pytest.mark.parametrize("state", ["approved", "rejected"])
def test_an_answer_in_the_console_is_the_owners_answer(tmp_path, monkeypatch, state):
    """Approve only filed the proposal as an observation, and what was rejected was asked about again."""
    from eli.execution.operator_actions import set_proposal_state
    from eli.planning import work_loop
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    goal_tick.governed_goal_tick(now=10_000.0)
    (asked,) = goal_tick.pending_goal_proposals()
    assert set_proposal_state(asked["proposal_id"], state)["ok"]
    goal = goal_store.load_goals()[0]
    assert work_loop.may_work_on(goal, "proposal_only") is (state == "approved")
    assert [g.goal_id for g in goal_store.list_active_goals()] == (["g1"] if state == "approved" else [])
    goal_tick.governed_goal_tick(now=20_000.0)
    assert goal_tick.pending_goal_proposals() == []


def test_every_goal_proposal_is_listed_when_asked(tmp_path, monkeypatch):
    """The listing kept the first eight goals and said nothing of the rest."""
    from eli.execution import executor_enhanced as ex
    goal_store = _queue_and_goals(tmp_path, monkeypatch)
    titles = [f"Sort shelf number {n}" for n in range(12)]
    for n, title in enumerate(titles):
        goal_store.upsert_goal({"goal_id": f"shelf{n}", "title": title, "objective": "", "cadence_sec": 60,
                                "autonomy_mode": "proposal_only", "status": "proposed"})
    text = ex.execute("GET_PROPOSALS", {})["content"]
    assert all(title in text for title in titles), text
