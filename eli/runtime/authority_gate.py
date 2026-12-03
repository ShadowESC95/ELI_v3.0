"""
authority_gate: an intentional pass-through. Every check() returns allowed=True; action gating
is upstream in approval_engine and persistence_gate.

Caller contract (engine.process() S02 is fail-closed):
  * check() must return a dict with an explicit boolean "allowed"; a missing key is DENY.
  * To block, return {"allowed": False, "reason": "<why>"}; the reason is surfaced to the user.
  * If check() raises, the caller denies privileged/side-effecting actions and lets
    read-only/conversational actions degrade open.
"""
from __future__ import annotations

from typing import Any, Dict


def status() -> Dict[str, Any]:
    # A pass-through hook, not an enforcer: the real gates are approval_engine, persistence_gate and the shell allowlist.
    return {
        "ok": True,
        "module": "authority_gate",
        "mode": "delegating-stub",
        "enforced_by": ["approval_engine", "persistence_gate", "security.is_command_allowed"],
    }


def allow(action: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]:
    return {
        "ok": True,
        "allowed": True,
        "action": action,
        "args": args or {},
    }


def check(action: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]:
    return allow(action, args)


__all__ = ["status", "allow", "check"]
