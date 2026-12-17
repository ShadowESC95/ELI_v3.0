"""goal_driven must actually drive goals — and only within the existing gate.

Before this, `operator_policy` advertised four modes and the operator console let you
pick any of them, but the only branch on `goal_driven` in the whole codebase set a log
severity. These tests pin both halves of the fix: the mode now acts, and it cannot act
outside what `approval_engine` already permits.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

import pytest

from eli.cognition.inference_broker import run_idle_work
from eli.planning import goal_execution as ge


@dataclass
class _Goal:
    goal_id: str = "goal_test"
    title: str = "test goal"
    objective: str = "what is the date"
    risk: str = "low"
    tags: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Classification — the safety-critical part
# --------------------------------------------------------------------------

def test_unknown_actions_land_in_a_manual_tier():
    """An action nobody classified must never be auto-approved for being unrecognised."""
    from eli.runtime.approval_engine import AUTO_APPROVE
    assert ge.classify_action("SOME_BRAND_NEW_ACTION") not in AUTO_APPROVE
    assert ge.classify_action("") not in AUTO_APPROVE


def test_world_changing_actions_are_never_auto_approved():
    from eli.runtime.approval_engine import AUTO_APPROVE
    for action in ("COMPUTER_USE", "SHELL_EXEC", "RUN_CMD", "KEYBOARD", "MOUSE_CONTROL",
                   "SELF_UPGRADE", "CODE_PATCH", "DELETE_FILE", "MCP_CALL",
                   "SET_CLIPBOARD", "SMART_HOME_COMMAND"):
        assert ge.classify_action(action) not in AUTO_APPROVE, f"{action} must not auto-approve"


def test_reads_are_classified_as_observe_only():
    for action in ("DATE", "TIME", "BACKGROUND_JOBS_STATUS", "LIST_TASKS"):
        assert ge.classify_action(action) == "observe-only", action


def test_network_actions_are_classified_as_external_network():
    for action in ("WEB_SEARCH", "GET_WEATHER", "NEWS_FETCH"):
        assert ge.classify_action(action) == "external-network", action


def test_what_an_action_does_is_said_by_the_action_itself():
    """Each is declared once, in the catalogue, with a class the approval engine knows."""
    from eli.execution.effectors.registry import facet_values
    from eli.runtime.approval_engine import ACTION_CLASSES
    said = facet_values("effect")
    assert said and set(said.values()) <= ACTION_CLASSES, said
    assert {a: ge.classify_action(a) for a in said} == said
    for action, klass in {"WRITE_NOTE": "local-file-write", "CREATE_FILE": "local-file-write",
                          "SELF_PATCH": "self-modification", "AUTOPILOT_DEBUG": "self-modification"}.items():
        assert said[action] == klass, action


def test_substring_lookalikes_are_not_mistaken_for_reads():
    """Regression: a first draft matched substrings and auto-approved SET_TIMER
    ("TIME" inside it) and RESTORE_WINDOWS ("STORE_" inside it). Both change real
    state; neither may ever be auto-approved for looking like a query."""
    from eli.runtime.approval_engine import AUTO_APPROVE
    for action in ("SET_TIMER", "RESTORE_WINDOWS", "SET_VOLUME", "SKIP_YOUTUBE_AD"):
        assert ge.classify_action(action) not in AUTO_APPROVE, action


def test_every_supported_action_gets_a_valid_class():
    """Sweep the real action surface: every action classifies, and of those that change something only
    ELI's own memory and what can be put back are written without a yes."""
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    from eli.execution.route_contracts import changes_something
    from eli.runtime.approval_engine import AUTO_APPROVE, ACTION_CLASSES
    for action in SUPPORTED_ACTIONS:
        klass = ge.classify_action(action)
        assert klass in ACTION_CLASSES, f"{action} -> unknown class {klass}"
        if changes_something(action):
            assert klass not in AUTO_APPROVE - {"memory-write", "local-file-write"}, f"{action} auto-approves ({klass})"
    for action in ("MEMORY_FORGET", "SET_USER_NAME"):           # only from the owner's own words
        assert ge.classify_action(action) not in AUTO_APPROVE, action


def test_reading_a_file_needs_no_yes_and_a_shell_line_is_judged_as_in_the_chat():
    """READ_FILE, SUMMARIZE_FILE and `git status` all waited for the owner, so a task stopped at nearly every step."""
    for action in ("READ_FILE", "SUMMARIZE_FILE", "SEARCH_NOTES", "GOAL_PROGRESS"):
        assert ge.classify_action(action) == "observe-only", action
    said = {"git status": "observe-only", "mkdir notes": "local-file-write", "rm -r notes": "local-file-write", "git push": "shell-exec", "rm $FOUND": "shell-exec",
            "cat ~/.ssh/id_rsa": "shell-exec", "": "shell-exec"}
    for line, klass in said.items():
        assert ge.classify_action("SHELL_EXEC", {"cmd": line}) == klass, line


def test_the_web_follows_the_net_toggle(monkeypatch):
    """A web search was refused to every goal, the owner's yes included."""
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    monkeypatch.setattr("eli.core.config.network_allowed", lambda *a, **k: True)
    assert ge._approve("WEB_SEARCH", "g1")["state"] == "approved"
    monkeypatch.setattr("eli.core.config.network_allowed", lambda *a, **k: False)
    assert ge._approve("WEB_SEARCH", "g1")["state"] == "pending_confirmation"


# --------------------------------------------------------------------------
# Planning
# --------------------------------------------------------------------------

def test_a_goal_with_no_objective_is_not_actioned():
    out = ge.plan_goal(_Goal(objective="", title=""))
    assert out["ok"] is False


def test_an_objective_with_no_matching_capability_is_reported_not_invented(monkeypatch):
    monkeypatch.setattr("eli.cognition.llm_intent.next_step",
                        lambda *a, **k: {"action": "CHAT", "args": {}, "confidence": 0.9})
    out = ge.plan_goal(_Goal(objective="ponder the nature of being"))
    assert out["ok"] is False
    assert "no action of ELI's" in out["reason"]


def test_planning_uses_the_grammar_constrained_resolver(monkeypatch):
    seen = {}
    def fake(text, *a, **k):
        seen["text"] = text
        return {"action": "DATE", "args": {}, "confidence": 0.95}
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", fake)
    out = ge.plan_goal(_Goal(objective="tell me the date"))
    assert out["ok"] and out["action"] == "DATE"
    assert seen["text"] == "tell me the date"


@dataclass
class _OwnGoal:
    goal_id: str = "selfrepair_0123456789ab"
    title: str = "Self-repair (candidate fix): x"
    objective: str = ("A candidate fix for the recurring failure 'what do you mean?' is ready "
                      "(not a new version of the failing file: nothing to apply).")
    tags: List[str] = field(default_factory=lambda: ["self_improve", "candidate_fix"])
    metadata: Dict[str, Any] = field(default_factory=dict)


def test_elis_own_goals_are_routed_by_their_kind_never_by_the_resolver(monkeypatch):
    """At every launch the goals ELI set itself went through the user-intent resolver: a 3,000-token
    call each, and back came FIX_FILE with "Fix the bug that causes this failure: anomaly (claim): ..."
    for its description, AUTOPILOT_DEBUG built from something the owner had said, FIX_FILE
    {"file": "PLAY_MEDIA"}. ELI's own goals say what serves them; one that names nothing is a proposal
    for the owner; only the owner's own goals are read by the resolver."""
    asked = []
    monkeypatch.setattr("eli.cognition.llm_intent.next_step",
                        lambda text, *a, **k: asked.append(text) or {"action": "FIX_FILE", "args": {}, "confidence": 0.9})
    out = ge.plan_goal(_OwnGoal())
    assert out["ok"] is False and out["own_kind"] == "self_repair" and "proposal for the owner" in out["reason"]
    routed = ge.plan_goal(_OwnGoal(metadata={"route": {"action": "APPROVE_CANDIDATE", "args": {"candidate_id": 7}}}))
    assert routed["ok"] and routed["action"] == "APPROVE_CANDIDATE" and routed["args"] == {"candidate_id": 7}
    failure = ge.plan_goal(_OwnGoal(goal_id="auto_recurring_error_0123456789ab", tags=["autogenerated", "self_repair"],
                                    objective="Diagnose and fix the recurring failure I keep hitting: anomaly (claim): x",
                                    metadata={"route": {"action": "SELF_IMPROVE", "args": {"mode": "propose"}}}))
    assert failure["ok"] and failure["action"] == "SELF_IMPROVE" and failure["own_kind"] == "recurring_error"
    assert ge.plan_goal(_OwnGoal(goal_id="goal_x", tags=["repair", "lesson"]))["ok"] is False
    assert asked == [], "no goal of ELI's own reached the resolver"
    assert ge.plan_goal(_Goal(objective="tell me the date"))["action"] == "FIX_FILE" and asked == ["tell me the date"]


def test_a_goal_the_model_could_not_be_asked_about_now_is_deferred_not_unplannable(monkeypatch):
    from eli.cognition.llm_intent import DEFERRED
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: {
        "action": "CHAT", "args": {}, "confidence": 0.0, "meta": {"matched_by": DEFERRED, "why": "a turn is using the model"}})
    out = ge.plan_goal(_Goal(objective="tell me the date"))
    assert out["ok"] is False and out["deferred"] and "a turn is using the model" in out["reason"]
    assert ge.execute_goal(_Goal(objective="tell me the date"))["outcome"] == "deferred"


# --------------------------------------------------------------------------
# Execution gating
# --------------------------------------------------------------------------

def _plan(monkeypatch, action, confidence=0.95):
    monkeypatch.setattr("eli.cognition.llm_intent.next_step",
                        lambda *a, **k: {"action": action, "args": {}, "confidence": confidence})


def test_a_step_more_likely_misread_than_not_is_asked_about(monkeypatch):
    _plan(monkeypatch, "DATE", confidence=0.4)
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda *a, **k: ran.append(a))
    trace = ge.execute_goal(_Goal())
    assert trace["outcome"] == "needs_approval" and "not sure" in trace["detail"]
    assert trace["executed"] is False and ran == []


def test_how_sure_it_is_of_a_step_is_learned_from_how_such_readings_turned_out(tmp_path, monkeypatch):
    """A fixed 0.75 stood between a plan and the machine, whatever such plans had turned out to be."""
    from eli.cognition import epistemics
    from eli.runtime import evidence_ledger
    monkeypatch.setattr(evidence_ledger, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    epistemics.forget_fits()
    _plan(monkeypatch, "DATE", confidence=0.7)
    assert not ge.likely_misread(ge.plan_goal(_Goal()))
    for n in range(12):
        epistemics.assess(epistemics.ROUTE, 0.7, request_id=f"route:r{n}", class_="llm_intent", features={"stage_rank": 3})
        epistemics.settle(f"route:r{n}", False, kind=epistemics.ROUTE)
    assert ge.likely_misread(ge.plan_goal(_Goal()))
    epistemics.forget_fits()


def test_an_action_needing_approval_is_not_executed(monkeypatch):
    _plan(monkeypatch, "COMPUTER_USE")
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda *a, **k: ran.append(a))
    trace = ge.execute_goal(_Goal(objective="take over the screen"))
    assert trace["executed"] is False
    assert trace["outcome"] in ("needs_approval", "blocked")
    assert ran == [], "a gated action must never reach the executor"


def test_an_auto_approved_read_does_execute(monkeypatch):
    _plan(monkeypatch, "DATE")
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda a, args: {"ok": True, "content": "it is Tuesday"})
    trace = ge.execute_goal(_Goal())
    assert trace["executed"] is True and trace["outcome"] == "done"
    assert "Tuesday" in trace["detail"]


def test_a_failing_action_is_reported_as_failed_not_done(monkeypatch):
    _plan(monkeypatch, "DATE")
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda a, args: {"ok": False, "content": "clock unavailable"})
    trace = ge.execute_goal(_Goal())
    assert trace["outcome"] == "failed"
    assert "clock unavailable" in trace["detail"]


def test_a_step_that_changed_nothing_or_asked_back_is_not_done(monkeypatch):
    """"ok" alone was read: a step whose handler says it had no effect finished the goal."""
    _plan(monkeypatch, "DATE")
    for result in ({"ok": True, "effect": False, "content": "nothing was playing"},
                   {"ok": True, "needs_input": True, "content": "Which folder?"}):
        monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda a, args, r=result: dict(r))
        assert ge.execute_goal(_Goal())["outcome"] == "failed", result


def test_a_raising_action_is_caught_and_reported(monkeypatch):
    _plan(monkeypatch, "DATE")
    def boom(*a, **k):
        raise RuntimeError("kaboom")
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", boom)
    trace = ge.execute_goal(_Goal())
    assert trace["outcome"] == "error" and "kaboom" in trace["detail"]


def test_dry_run_never_executes(monkeypatch):
    _plan(monkeypatch, "DATE")
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda *a, **k: ran.append(a))
    trace = ge.execute_goal(_Goal(), dry_run=True)
    assert trace["outcome"] == "dry_run" and ran == []


def test_an_unavailable_approval_engine_refuses(monkeypatch):
    """A gate that cannot be consulted must refuse, not wave things through."""
    _plan(monkeypatch, "DATE")
    monkeypatch.setattr("eli.runtime.approval_engine.evaluate_record",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("gate down")))
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda *a, **k: ran.append(a))
    trace = ge.execute_goal(_Goal())
    assert trace["executed"] is False and ran == []


# --------------------------------------------------------------------------
# The mode itself
# --------------------------------------------------------------------------

def _scheduler(monkeypatch, tmp_path, mode):
    from eli.planning import autonomy_scheduler as sched, goal_store
    monkeypatch.setenv("ELI_PROPOSAL_QUEUE_PATH", str(tmp_path / "queue.jsonl"))
    monkeypatch.setattr(goal_store, "goal_store_path", lambda: tmp_path / "goals.json")
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    monkeypatch.setattr("eli.execution.operator_policy.load_policy", lambda: {"mode": mode})
    monkeypatch.setattr(sched, "load_policy", lambda: {"mode": mode})
    monkeypatch.setattr(sched, "load_scheduler_state", lambda: {})
    monkeypatch.setattr(sched, "save_scheduler_state", lambda s: s)
    monkeypatch.setattr(sched, "append_attention", lambda **k: None)
    monkeypatch.setattr(sched, "safe_proposal_summary", lambda: {})
    monkeypatch.setattr(sched, "safe_goal_summary", lambda: {})
    monkeypatch.setattr(sched, "_maybe_check_self_upgrade", lambda *a, **k: 0)
    monkeypatch.setattr(sched, "_maybe_check_lora_retrain", lambda *a, **k: 0)
    _plan(monkeypatch, "DATE")
    monkeypatch.setattr("eli.cognition.gguf_inference.chat_completion", lambda *a, **k: '{"proof": "it is Tuesday", "it_is": "done", "confidence": 0.9}')
    monkeypatch.setattr("eli.cognition.inference_broker.background_turn", lambda *a: "")
    ran = []
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda a, args: ran.append(a) or {"ok": True, "content": "it is Tuesday"})
    return sched, goal_store, ran


def test_by_default_a_goal_is_proposed_and_one_the_owner_approved_is_worked(monkeypatch, tmp_path):
    sched, goal_store, ran = _scheduler(monkeypatch, tmp_path, "proposal_only")
    goal_store.upsert_goal({"goal_id": "g1", "title": "asked", "objective": "what is the date"})
    out = sched.scheduler_tick()
    assert run_idle_work(10) and ran == [] and out["goal_tick"]["count"] == 1
    goal_store.upsert_goal({"goal_id": "g2", "title": "approved", "objective": "what is the date", "autonomy_mode": "goal_driven"})
    sched.scheduler_tick()
    assert run_idle_work(10) and ran == ["DATE"]
    assert {g.goal_id: g.status for g in goal_store.load_goals()} == {"g1": "active", "g2": "done"}


def test_goal_driven_mode_works_the_owners_goals_and_suggests_its_own(monkeypatch, tmp_path):
    """The tick asked about every due goal first, which marked it handled, and what should have run the due
    ones was given none."""
    sched, goal_store, ran = _scheduler(monkeypatch, tmp_path, "goal_driven")
    goal_store.upsert_goal({"goal_id": "g1", "title": "the owner's", "objective": "what is the date"})
    goal_store.upsert_goal({"goal_id": "auto_recurring_error_0123456789ab", "title": "ELI's own", "objective": "x",
                            "tags": ["autogenerated"], "metadata": {"route": {"action": "DATE"}}})
    out = sched.scheduler_tick()
    assert run_idle_work(10) and ran == ["DATE"]
    assert {g.title: g.status for g in goal_store.load_goals()} == {"the owner's": "done", "ELI's own": "active"}
    assert [i["title"] for i in out["goal_tick"]["items"]] == ["ELI's own"]


def test_observe_only_still_short_circuits(monkeypatch):
    from eli.planning import autonomy_scheduler as sched
    monkeypatch.setattr(sched, "load_policy", lambda: {"mode": "observe_only"})
    monkeypatch.setattr(sched, "load_scheduler_state", lambda: {})
    monkeypatch.setattr(sched, "save_scheduler_state", lambda s: s)
    out = sched.scheduler_tick()
    assert out["status"] == "observe_only" and "execution" not in out


def test_the_daemons_ticks_pass_on_what_ran_and_name_what_failed(monkeypatch):
    """The proactive daemon and the operator console call these on every tick: a tick that raised
    would end the daemon's loop. They were only checked to exist."""
    from eli.planning import autonomy_controller as ac
    from eli.planning import autonomy_scheduler, goal_tick, proposal_memory_bridge, proposal_queue
    from eli.runtime import code_monitor, self_model_refresh

    def _fails(*a, **k):
        raise RuntimeError("the goal store is locked")

    monkeypatch.setattr(goal_tick, "governed_goal_tick", lambda: {"ok": True, "ran": 1})
    monkeypatch.setattr(autonomy_scheduler, "scheduler_tick",
                        lambda: {"ok": True, "ticked": True})
    assert ac.safe_goal_tick() == {"ok": True, "ran": 1}
    assert ac.safe_scheduler_tick() == {"ok": True, "ticked": True}
    monkeypatch.setattr(goal_tick, "governed_goal_tick", _fails)
    monkeypatch.setattr(autonomy_scheduler, "scheduler_tick", _fails)
    for out, kind in ((ac.safe_goal_tick(), "safe_goal_tick"), (ac.safe_scheduler_tick(), "safe_scheduler_tick")):
        assert out == {"ok": False, "kind": kind, "error": "the goal store is locked"}

    # one step of the maintenance tick failing is named, and the others still run
    monkeypatch.setattr(code_monitor.CodeMonitor, "check", _fails)
    monkeypatch.setattr(self_model_refresh, "refresh_all_overlays_nonfatal", lambda reason="": {"ok": True})
    monkeypatch.setattr(proposal_queue, "summarize_by_state", lambda: {"pending": 1})
    monkeypatch.setattr(proposal_memory_bridge, "drain_proposals_to_agent_memory",
                        lambda max_items=64, archive=True: {"drained": 0})
    out = ac.safe_tick(reason="a test")
    assert out["ok"] is False and out["errors"] == ["code_monitor:the goal store is locked"]
    assert out["overlay_refresh"] == {"ok": True} and out["proposal_policy_summary"] == {"pending": 1}
    assert out["proposal_drain"] == {"drained": 0} and out["reason"] == "a test"


def test_a_line_the_shell_gate_refuses_is_not_put_to_the_owner(monkeypatch):
    """"echo 378 > total.txt" was asked about, agreed to, and then refused: commands may not write files. The planner is
    told, and takes the action that may."""
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    line = ["echo 378 > /x/total.txt"]
    monkeypatch.setattr("eli.cognition.llm_intent.next_step",
                        lambda *a, **k: {"action": "SHELL_EXEC", "args": {"cmd": line[0]}, "confidence": 0.9})
    out = ge.plan_goal(_Goal(objective="write the total"))
    assert not out["ok"] and "writes to /x/total.txt" in out["reason"]
    line[0] = "bash -c 'ls /x'"
    out = ge.plan_goal(_Goal(objective="write the total"))
    assert out["ok"] and out["args"]["cmd"] == "ls /x"
