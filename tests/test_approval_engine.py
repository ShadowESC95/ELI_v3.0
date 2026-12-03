"""Approval engine — the emitter/action-class gate that decides what an autonomous
emitter may even propose — and the authority gate that applies it with every other caller's rule:
the one place an action is allowed or refused, recorded in the signed ledger.
"""
from __future__ import annotations

from eli.runtime import approval_engine as ae


def test_normalize_action_class():
    assert ae.normalize_action_class("shell-exec") == "shell-exec"
    assert ae.normalize_action_class("SHELL-EXEC") == "shell-exec"
    assert ae.normalize_action_class("nonsense") == ae.UNKNOWN_CLASS
    assert ae.normalize_action_class("") == ae.UNKNOWN_CLASS


def test_normalize_emitter():
    assert ae.normalize_emitter("proactive") == "proactive"
    assert ae.normalize_emitter("who-dis") == "unknown"


def test_safe_class_allowed():
    assert ae.can_emitter_propose("autonomy_controller", "memory-write")[0] is True


def test_autonomy_cannot_run_shell():
    # The guardrail: the autonomy controller may only observe / write memory.
    ok, reason = ae.can_emitter_propose("autonomy_controller", "shell-exec")
    assert ok is False and "may not" in reason


def test_unknown_emitter_locked_to_observe():
    assert ae.can_emitter_propose("mystery", "shell-exec")[0] is False
    assert ae.can_emitter_propose("mystery", "observe-only")[0] is True


def test_remediation_may_run_shell():
    assert ae.can_emitter_propose("grounded_remediation", "shell-exec")[0] is True


def test_every_class_is_auto_or_needs_the_users_yes(monkeypatch):
    """evaluate_record has no third path: a class is auto-approved or waits for confirmation."""
    from eli.planning.proposal_models import ProposalRecord

    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    assert ae.AUTO_APPROVE | ae.MANUAL_APPROVE == ae.ACTION_CLASSES
    assert not (ae.AUTO_APPROVE & ae.MANUAL_APPROVE)
    for cls in sorted(ae.MANUAL_APPROVE):
        emitter = next(e for e, allowed in ae.EMITTER_POLICY.items() if cls in allowed)
        base = {"emitter": emitter, "action_class": cls}
        waiting = ae.evaluate_record(ProposalRecord.from_dict(dict(base)))
        assert (waiting.approval_state, waiting.requires_confirmation) == ("pending_confirmation", True)
        agreed = ae.evaluate_record(ProposalRecord.from_dict(dict(base)), user_confirmed=True)
        assert (agreed.approval_state, agreed.requires_confirmation) == ("approved", False)


def test_an_unclassified_action_waits_for_the_user_even_under_full_control(monkeypatch):
    """A class ELI could not name, or none at all, became observe-only and was approved by itself."""
    from eli.planning.proposal_models import ProposalRecord
    from eli.planning.proposal_queue import append_governed_proposal  # noqa: F401  (its default is unclassified too)

    for full in (False, True):
        monkeypatch.setattr("eli.core.full_control.is_full_control", lambda full=full: full)
        for given in ("format-the-disk", "", None):
            rec = ae.evaluate_record(ProposalRecord.from_dict({"emitter": "proactive", "action_class": given}))
            assert (rec.approval_state, rec.requires_confirmation) == ("pending_confirmation", True), (full, given)
            assert rec.action_class == ae.UNKNOWN_CLASS and "cannot classify" in rec.policy_reason
        yes = ae.evaluate_record(ProposalRecord(kind="k", payload={}, emitter="proactive"), user_confirmed=True)
        assert yes.approval_state == "approved" and "unclassified" in yes.policy_reason


# ── the authority gate: one decision for every caller, recorded ──

def test_a_caller_eli_does_not_know_is_refused_and_a_failing_rule_refuses():
    from eli.runtime import authority_gate as gate
    with gate.acting_for("stranger"):
        assert gate.check("DATE")["allowed"] is False
    assert gate.check("DATE")["allowed"] is True and gate.caller()[0] == gate.OWNER


def test_goal_work_follows_the_class_policy_and_the_users_yes(monkeypatch):
    from eli.runtime import authority_gate as gate
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    with gate.acting_for(gate.GOAL, "g1"):
        assert gate.check("DATE")["allowed"] is True                      # it only reads
        waiting = gate.check("RUN_CMD")
    assert waiting["allowed"] is False and waiting["needs_confirmation"] is True
    with gate.acting_for(gate.GOAL, "g1", confirmed=True):
        assert gate.check("RUN_CMD")["allowed"] is True
    monkeypatch.setattr("eli.runtime.approval_engine.evaluate_record",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("policy down")))
    with gate.acting_for(gate.GOAL, "g1", confirmed=True):
        down = gate.check("DATE")
    assert down["allowed"] is False and "policy down" in down["reason"]


def test_the_executor_refuses_what_the_caller_may_not_run(monkeypatch):
    """Authority was checked in places (the MCP server's list, the goal planner, computer use) but not where
    actions run: every action and every step now passes the gate in the executor."""
    from eli.execution.effectors import registry
    from eli.execution.executor_enhanced import execute
    from eli.runtime import authority_gate as gate
    ran = []
    monkeypatch.setitem(registry._HANDLERS, "TEST_MARK", lambda a, args: ran.append(a) or {"ok": True})
    monkeypatch.setattr(gate, "mcp_grants", lambda: {"categories": [], "actions": []})
    with gate.acting_for(gate.MCP, "some client"):
        out = execute("TEST_MARK", {})
    assert ran == [] and out["ok"] is False and out["blocked"] is True and "not granted" in out["content"]
    assert execute("TEST_MARK", {})["ok"] is True and ran == ["TEST_MARK"], "the owner's own call runs"


def test_refusals_and_other_callers_are_recorded_but_not_the_owners_reads(monkeypatch):
    from eli.runtime import authority_gate as gate, evidence_ledger
    monkeypatch.setattr(gate, "mcp_grants", lambda: {"categories": [], "actions": []})
    with gate.acting_for(gate.MCP, "recorder-test"):
        gate.authorize("RUN_CMD", {"cmd": "id"})
    gate.authorize("DATE")
    gate.flush()
    rows = [r for r in evidence_ledger.recent_events(event_type="authority", limit=200)]
    mine = [r for r in rows if r["subject"] == "recorder-test"]
    assert mine and mine[0]["action"] == "RUN_CMD" and mine[0]["outcome"] == "refused"
    assert "'cmd': 'id'" in str(mine[0]["payload"])
    assert not [r for r in rows if r["action"] == "DATE" and r["source"] == "authority_gate:owner"]

