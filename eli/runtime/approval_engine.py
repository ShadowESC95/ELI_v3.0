from __future__ import annotations

from typing import Dict, List, Tuple

from eli.planning.proposal_models import ProposalRecord

ACTION_CLASSES = {
    "observe-only",
    "memory-write",
    "local-file-write",
    "shell-exec",
    "self-modification",
    "external-network",
}

EMITTER_POLICY: Dict[str, List[str]] = {
    "awareness": ["observe-only", "memory-write", "local-file-write"],
    "proactive": ["observe-only", "memory-write", "local-file-write", "shell-exec", "self-modification",
                  "external-network"],
    "reflection": ["observe-only", "memory-write", "local-file-write", "self-modification"],
    "self_improvement": ["observe-only", "memory-write", "local-file-write", "self-modification"],
    "autonomy_controller": ["observe-only", "memory-write"],
    "grounded_remediation": ["local-file-write", "shell-exec", "external-network"],
    "router": ["observe-only", "memory-write"],
    "executor": ["observe-only", "memory-write"],
    "unknown": ["observe-only"],
}

# What ELI writes on disk is kept first and can be put back (eli/runtime/undo.py), so it is not asked about.
AUTO_APPROVE = {"observe-only", "memory-write", "local-file-write"}
MANUAL_APPROVE = {"shell-exec", "self-modification", "external-network"}
# A class ELI cannot name: it cannot say what the action would do, so only the user's yes runs it.
UNKNOWN_CLASS = "unknown"


def normalize_action_class(value: str) -> str:
    """The class as ELI knows it, else UNKNOWN_CLASS: a class it cannot name was taken for observe-only and
    auto-approved."""
    v = (value or "").strip().lower()
    return v if v in ACTION_CLASSES else UNKNOWN_CLASS


def normalize_emitter(value: str) -> str:
    v = (value or "").strip()
    return v if v in EMITTER_POLICY else "unknown"


def can_emitter_propose(emitter: str, action_class: str) -> Tuple[bool, str]:
    emitter = normalize_emitter(emitter)
    action_class = normalize_action_class(action_class)
    allowed = EMITTER_POLICY.get(emitter, EMITTER_POLICY["unknown"])
    if action_class in allowed:
        return True, f"{emitter} may emit {action_class}"
    return False, f"{emitter} may not emit {action_class}"


def evaluate_record(record: ProposalRecord, user_confirmed: bool = False, approver: str = "user") -> ProposalRecord:
    given = str(record.action_class or "").strip()
    record.action_class = normalize_action_class(record.action_class)
    record.emitter = normalize_emitter(record.emitter)

    # Whether ELI works on a goal at all is asked, whatever the goal's steps would do.
    if record.kind == "mission_goal" and not user_confirmed:
        record.approval_state = "pending_confirmation"
        record.requires_confirmation = True
        record.policy_reason = "whether ELI works on this goal is the user's to say"
        return record

    # Unclassified: the user's yes, whatever else is on (Full Control lifts the barriers for classes ELI knows).
    if record.action_class == UNKNOWN_CLASS:
        named = f" '{given}'" if given else ""
        if user_confirmed:
            record.approval_state = "approved"
            record.requires_confirmation = False
            record.approved_by = approver
            record.policy_reason = f"manually approved: unclassified action{named}"
        else:
            record.approval_state = "pending_confirmation"
            record.requires_confirmation = True
            record.policy_reason = f"manual approval required: ELI cannot classify this action{named}"
        return record

    # ELI Full Control lifts the approval barrier — every proposal is auto-approved.
    try:
        from eli.core.full_control import is_full_control
        if is_full_control():
            record.approval_state = "approved"
            record.requires_confirmation = False
            record.approved_by = "policy:full_control"
            record.policy_reason = "ELI Full Control enabled — approval barriers lifted"
            return record
    except Exception:
        pass

    ok, reason = can_emitter_propose(record.emitter, record.action_class)
    if not ok:
        record.approval_state = "blocked"
        record.requires_confirmation = False
        record.policy_reason = reason
        return record

    if record.action_class in AUTO_APPROVE:
        record.approval_state = "approved"
        record.requires_confirmation = False
        record.approved_by = "policy:auto"
        record.policy_reason = f"auto-approved: {record.action_class}"
        return record

    # Looking something up on the web is settled by the owner's net toggle: on, it is not asked about again.
    if record.action_class == "external-network":
        from eli.core.config import network_allowed
        if network_allowed():
            record.approval_state = "approved"
            record.requires_confirmation = False
            record.approved_by = "policy:net_toggle"
            record.policy_reason = "approved: the net toggle is on"
            return record

    # Every class not auto-approved needs the user's yes (MANUAL_APPROVE is the rest of ACTION_CLASSES).
    if user_confirmed:
        record.approval_state = "approved"
        record.requires_confirmation = False
        record.approved_by = approver
        record.policy_reason = f"manually approved: {record.action_class}"
        return record

    record.approval_state = "pending_confirmation"
    record.requires_confirmation = True
    record.policy_reason = f"manual approval required: {record.action_class}"
    return record
