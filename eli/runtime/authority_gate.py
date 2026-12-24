"""The one place that decides whether an action may run, for whoever asks, and that records it.

Every action passes executor_enhanced._execute_impl, which asks `authorize()`; a step of SEQUENCE or
MULTI_COMMAND is asked on its own. Who is asking travels with the call (`acting_for`); a call no entry
point claimed is the owner's (a chat turn, a button, the voice).

  owner  the person at this ELI: any action. Each effector's own checks (the shell allowlist, netguard,
         paths) still apply.
  api    an account on ELI's web API (eli.runtime.api_users): as the owner; its endpoints check the role.
  mcp    another app through ELI's MCP server: the read-only actions, and those the owner granted by
         catalogue category or by name (`mcp_grants`). An action that only the owner's own words may ask
         for (the registry's `explicit`), or one in no category, is granted by name only.
  goal   ELI's own unattended work: what the owner said of it before (`own_work`), else approval_engine's
         class policy; a class it cannot name needs the user's yes.

Decisions go to the signed evidence ledger as "authority" events: every refusal, every decision for a
caller that is not the owner, and every owner action that changes something. The other authority
decisions (a plugin's capability, an MCP server let run without containment) go there through `record()`.

Callers of `check()` keep the contract engine.process() S02 relies on: a dict with an explicit boolean
"allowed"; a missing key is DENY.
"""
from __future__ import annotations

import json
import os
import queue
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, Iterable, Iterator, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

OWNER, API, MCP, GOAL = "owner", "api", "mcp", "goal"
CALLERS = (OWNER, API, MCP, GOAL)

_CALLER: ContextVar[Optional[Tuple[str, str, bool]]] = ContextVar("eli_authority_caller", default=None)
# A process that serves one kind of caller (the MCP server): its threads start without the context above.
_PROCESS_CALLER: Optional[Tuple[str, str, bool]] = None


@contextmanager
def acting_for(kind: str, who: str = "", *, confirmed: bool = False) -> Iterator[None]:
    """Actions run inside are `kind`'s (one of CALLERS); `who` names it in the record, `confirmed` is the
    user's yes to a goal's proposal."""
    token = _CALLER.set((kind, str(who or ""), bool(confirmed)))
    try:
        yield
    finally:
        _CALLER.reset(token)


@contextmanager
def serving_as(kind: str, who: str = "") -> Iterator[None]:
    """While inside, every action in this process is `kind`'s unless an entry point says otherwise: the MCP
    server's process, whose threads start without acting_for's context."""
    global _PROCESS_CALLER
    before, _PROCESS_CALLER = _PROCESS_CALLER, (kind, str(who or ""), False)
    try:
        yield
    finally:
        _PROCESS_CALLER = before


def caller() -> Tuple[str, str, bool]:
    return _CALLER.get() or _PROCESS_CALLER or (OWNER, "", False)


# ── the MCP grants ────────────────────────────────────────────────────────────

def _category(action: str) -> str:
    from eli.execution.effectors.registry import facets_of
    about = facets_of(action).get("about")
    return str(about[0]) if about else ""


def mcp_grants() -> Dict[str, list]:
    """What the owner granted MCP clients: {"categories": [...], "actions": [...]}. ELI_MCP_ALLOW_CONTROL=0
    takes every grant away in this process; nothing in the environment adds one."""
    env = os.environ.get("ELI_MCP_ALLOW_CONTROL")
    if env is not None and env.strip().lower() in {"0", "false", "no", "off"}:
        return {"categories": [], "actions": []}
    try:
        from eli.core.runtime_settings import load_settings
        raw = (load_settings() or {}).get("mcp_grants") or {}
    except Exception:
        log.debug("[AUTHORITY] could not read mcp_grants", exc_info=True)
        raw = {}
    return {"categories": sorted({str(c) for c in (raw.get("categories") or [])}),
            "actions": sorted({str(a).strip().upper() for a in (raw.get("actions") or []) if str(a).strip()})}


def mcp_grant_categories() -> Dict[str, list]:
    """Each catalogue category and the actions a grant of it gives MCP clients: not the read-only ones
    (always given) and not those only the owner's own words may ask for (granted by name)."""
    from eli.execution.effectors.registry import facets_of
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    out: Dict[str, list] = {}
    for action in sorted(set(SUPPORTED_ACTIONS)):
        held = facets_of(action)
        if held.get("about") and not held.get("open") and not held.get("explicit"):
            out.setdefault(str(held["about"][0]), []).append(action)
    return dict(sorted(out.items()))


def mcp_may(action: str) -> Tuple[bool, str]:
    from eli.execution.effectors.registry import Declared, facets_of
    name = str(action or "").strip().upper()
    if name in Declared("open"):
        return True, "a read-only action, open to MCP clients"
    grants = mcp_grants()
    if name in grants["actions"]:
        return True, "granted to MCP clients by name"
    category = _category(name)
    if category and category in grants["categories"] and not facets_of(name).get("explicit"):
        return True, f"granted to MCP clients with the '{category}' category"
    how = ("only by name: ELI takes it from the owner's own words" if facets_of(name).get("explicit")
           else f"with the '{category}' category or by name" if category else "by name")
    return False, (f"{name} is not granted to MCP clients; the owner grants it {how} under "
                   f"Extensions ▸ Settings ▸ What MCP clients may do")


# ── what the owner said of ELI's own work ─────────────────────────────────────

def kinds_of(action: str, args: Optional[Dict[str, Any]] = None) -> Tuple[str, list]:
    """(this very thing, the kinds it is of): "SHELL_EXEC git push" of ["SHELL_EXEC git"], "OPEN_APP app:editor"
    of ["OPEN_APP"]. The owner's "always" is for the one; what they put back counts against the other."""
    from eli.execution.shell_gate import _command_name, changes_nothing, read_line
    from eli.runtime.action_outcomes import SHELL_ACTIONS, target_class
    name = str(action or "").strip().upper()
    if name not in SHELL_ACTIONS:
        return f"{name} {target_class(name, args)}".strip(), [name]
    line = " ".join(str((args or {}).get("cmd") or (args or {}).get("command") or "").split())
    ran = (read_line(line) or ([], []))[0]
    return f"SHELL_EXEC {line}", sorted({f"SHELL_EXEC {_command_name(a[0])}" for a in ran if a and not changes_nothing(a)})


def own_work() -> list:
    """What the owner said ELI may always do by itself (kinds_of)."""
    from eli.core.runtime_settings import load_settings
    return [str(w) for w in ((load_settings() or {}).get("own_work") or [])]


def allow_own_work(this: str, always: bool = True) -> None:
    """Keep that the owner said so, or with `always` off that they no longer do."""
    from eli.core.runtime_settings import update_settings
    update_settings(own_work=[w for w in own_work() if w != this] + ([this] if always else []))


def standing(this: str) -> str:
    """How the owner treated ELI's own steps of the kinds `this` is of, in words: how many they let stand of those
    settled, and whether ELI asks again though they said "always" (doubted)."""
    from eli.cognition.epistemics import ACT, settled
    action, _, rest = str(this).partition(" ")
    kinds = kinds_of(action, {"cmd": rest})[1]
    ys = [int(r["y"]) for r in settled(ACT) if r["class"] in kinds]
    record = f"you let {sum(ys)} of {len(ys)} stand" if ys else "none settled yet"
    back = doubted(kinds)
    return record + (f"; asked again: you put back more of {' and '.join(back)} than you let stand" if back else "")


def doubted(kinds: Iterable[str]) -> list:
    """Those of these kinds of work the owner has put back more often than they let it stand."""
    from eli.cognition.epistemics import ACT, base_rate
    return [k for k in kinds if base_rate(ACT, class_=k)[0] < 0.5]


def earned(kinds: Iterable[str]) -> Dict[str, Tuple[int, int]]:
    """Those of these kinds of work the owner has let stand as often as a record with nothing put back, by the test
    every gate is judged by (epistemics.compare): {kind: (let stand, settled)}. ELI offers to do such a step by
    itself from then on; it is the owner's "always" that lets it."""
    from eli.cognition.epistemics import ACT, compare, settled
    rows = settled(ACT)
    out: Dict[str, Tuple[int, int]] = {}
    for kind in kinds:
        ys = [int(r["y"]) for r in rows if r["class"] == kind]
        if compare((sum(ys), len(ys)), (len(ys), len(ys))) is False:
            out[kind] = (sum(ys), len(ys))
    return out


def _address_it_made(args: Optional[Dict[str, Any]], goal_id: str) -> str:
    """A web address in `args` that ELI put together itself, "" when each was given to it or found: text in a page
    or a file could have it send what it read to somebody. Given: in the goal's own words. Found: in what a step
    gave, up to the first step that wrote something, and in what the web gave at any time."""
    from eli.execution.effectors.registry import facets_of
    from eli.execution.route_contracts import changes_something
    from eli.planning.goal_store import load_goals
    asked = re.findall(r"https?://[^\s\"'<>\\]+", json.dumps(args or {}, ensure_ascii=False))
    if not asked:
        return ""
    goal = next((g for g in load_goals() if g.goal_id == goal_id), None)
    known = [goal.title, goal.objective, *goal.success_criteria, *goal.constraints] if goal else []
    wrote = False
    for step in (((goal.metadata or {}).get("work") or {}).get("steps") or []) if goal else []:
        name = str(step.get("action") or "")
        web = facets_of(name).get("effect") == "external-network"
        wrote = wrote or (changes_something(name) and not web)
        if web or not wrote:
            known.append(str(step.get("detail") or ""))
    return next((a for a in asked if not any(a in text for text in known)), "")


# ── the decision ──────────────────────────────────────────────────────────────

def _goal_may(action: str, confirmed: bool, who: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    from eli.planning.goal_execution import classify_action
    from eli.planning.proposal_models import ProposalRecord
    from eli.runtime.approval_engine import evaluate_record
    this, kinds = kinds_of(action, args)
    known = {"action_class": classify_action(action, args), "needs_confirmation": False, "state": "approved"}
    if not confirmed:
        # what the owner keeps putting back is asked about again, though they said "always" for it
        back, always = doubted(kinds), this in own_work()
        if always and not back:
            return {**known, "allowed": True, "reason": "the owner said ELI may always do this"}
        why = (f"the owner put back more of what ELI did with {' and '.join(back)} than they let stand"
               + (", though they said it may always do this" if always else "") if back
               else "it goes to a web address ELI put together itself" if _address_it_made(args, who) else "")
        if why:
            return {**known, "allowed": False, "needs_confirmation": True, "state": "pending_confirmation", "reason": why}
    rec = evaluate_record(ProposalRecord(kind="goal_execution", payload={"action": action, "goal_id": who},
                                         source="autonomy_scheduler", action_class=known["action_class"],
                                         emitter="proactive", requested_by="goal_driven"),
                          user_confirmed=confirmed)
    return {"allowed": rec.approval_state == "approved",
            "needs_confirmation": bool(rec.requires_confirmation), "reason": rec.policy_reason,
            "action_class": rec.action_class, "state": rec.approval_state}


def authorize(action: str, args: Optional[Dict[str, Any]] = None, *, record: bool = True) -> Dict[str, Any]:
    """May `action` run for the current caller? {allowed, needs_confirmation, reason, caller, who}."""
    name = str(action or "").strip().upper()
    kind, who, confirmed = caller()
    out: Dict[str, Any] = {"ok": True, "action": name, "caller": kind, "who": who, "needs_confirmation": False}
    try:
        if kind in (OWNER, API):
            out.update(allowed=True, reason="the owner's request" if kind == OWNER else "an API account's request")
        elif kind == MCP:
            allowed, why = mcp_may(name)
            out.update(allowed=allowed, reason=why)
        elif kind == GOAL:
            out.update(_goal_may(name, confirmed, who, args))
        else:
            out.update(allowed=False, reason=f"'{kind}' is not a caller ELI knows, so nothing runs for it")
    except Exception as exc:
        log.warning(f"[AUTHORITY] could not decide {name} for {kind}: {exc}")
        out.update(allowed=False, reason=f"ELI could not decide whether {name} may run ({exc}), so it did not")
    if record and (not out["allowed"] or kind != OWNER or _changes_something(name)):
        _enqueue(kind, who, name, "allowed" if out["allowed"] else
                 ("needs_confirmation" if out["needs_confirmation"] else "refused"),
                 str(out.get("reason") or ""), {"args": _brief(args)})
    return out


def check(action: str, args: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """authorize() without a record: an entry point's early answer; _execute_impl records the decision."""
    return authorize(action, args, record=False)


def refusal(decision: Dict[str, Any]) -> Dict[str, Any]:
    """The action result for a refused decision."""
    msg = str(decision.get("reason") or "not allowed")
    return {"ok": False, "action": decision.get("action"), "error": msg, "content": msg, "response": msg,
            "blocked": True, "authority": {k: decision.get(k) for k in ("caller", "who", "needs_confirmation")}}


def _changes_something(action: str) -> bool:
    try:
        from eli.execution.route_contracts import changes_something
        return bool(changes_something(action))
    except Exception:
        return True


def _brief(args: Optional[Dict[str, Any]]) -> str:
    try:
        return repr(dict(args or {}))[:500]
    except Exception:
        return ""


# ── the record ────────────────────────────────────────────────────────────────

_queue: "queue.Queue[tuple]" = queue.Queue()
_writer: Optional[threading.Thread] = None
_writer_lock = threading.Lock()


def record(kind: str, action: str, outcome: str, reason: str, *, subject: str = "",
           payload: Optional[Dict[str, Any]] = None) -> None:
    """Write an authority decision made elsewhere (a plugin's capability, an MCP server's containment) to the
    same record as authorize()'s."""
    _enqueue(kind, subject, action, outcome, reason, payload or {})


def _enqueue(kind: str, who: str, action: str, outcome: str, reason: str, payload: Dict[str, Any]) -> None:
    global _writer
    _queue.put((kind, who, action, outcome, reason, payload))
    with _writer_lock:
        if _writer is None or not _writer.is_alive():
            _writer = threading.Thread(target=_write_forever, name="authority-record", daemon=True)
            _writer.start()


def _write_forever() -> None:
    from eli.runtime.evidence_ledger import record_event
    while True:
        kind, who, action, outcome, reason, payload = _queue.get()
        try:
            record_event("authority", source=f"authority_gate:{kind}", action=action, subject=who,
                         content=reason, outcome=outcome, payload=payload,
                         severity="info" if outcome == "allowed" else "warning", reusable=False)
        except Exception:
            log.warning(f"[AUTHORITY] could not record {outcome} {action} for {kind}", exc_info=True)
        finally:
            _queue.task_done()


def flush() -> None:
    """Wait until every decision so far is written."""
    if _writer is not None and _writer.is_alive():
        _queue.join()


def status() -> Dict[str, Any]:
    return {"ok": True, "module": "authority_gate", "mode": "enforcing", "callers": list(CALLERS),
            "caller": caller()[0], "mcp_grants": mcp_grants(),
            "also_enforced_by": ["approval_engine (goal)", "plugins.sandbox (plugin capabilities)",
                                 "subprocess_sandbox (MCP server containment)", "shell_gate", "netguard"]}


__all__ = ["acting_for", "serving_as", "caller", "authorize", "check", "refusal", "record", "flush", "status",
           "mcp_grants", "mcp_grant_categories", "mcp_may", "own_work", "allow_own_work", "standing", "doubted", "earned", "kinds_of", "OWNER", "API", "MCP", "GOAL", "CALLERS"]
