"""Per-request state for CognitiveEngine, a process-wide singleton serving concurrent turns.

* ContextVars, for values that belong to ONE turn: identity, request id, reasoning mode, in-flight
  flags. CognitiveEngine.process() runs each turn inside its own contextvars.Context and resumes a
  streamed reply inside it for every chunk (the GUI reads results on another thread, and Starlette
  pulls each sync-stream chunk through anyio in a fresh copy of the request context).

* A session-keyed store, for values that must outlive the turn and be seen from other threads: the
  last request meta, the last and previous bus results, the last command action, the last reasoning
  modes. Keyed by session so concurrent sessions never share.

None in a ContextVar means "not set for this turn": callers with no request identity (the GUI,
background daemons) fall through to the engine's own per-instance defaults.
"""
from __future__ import annotations

from contextvars import ContextVar
from typing import Any, Optional

session_id_var: ContextVar[Optional[str]] = ContextVar("eli_session_id", default=None)
user_id_var: ContextVar[Optional[str]] = ContextVar("eli_user_id", default=None)
request_id_var: ContextVar[Optional[str]] = ContextVar("eli_request_id", default=None)
# The current turn's reasoning mode (per turn: a process-global value let one request switch another's <think> off).
reasoning_mode_var: ContextVar[Optional[str]] = ContextVar("eli_reasoning_mode", default=None)
# None = not set this turn, not False: False is a legitimate in-turn value.
in_followthrough_var: ContextVar[Optional[bool]] = ContextVar("eli_in_followthrough", default=None)
# Set while a turn carries out what the user agreed to ("yes please" to an offer ELI does by
# writing): {"said", "offer", "message", "done"}. The turn it is set for runs with the offered
# task as its message.
agreed_task_var: ContextVar[Optional[dict]] = ContextVar("eli_agreed_task", default=None)
orchestrator_active_var: ContextVar[Optional[bool]] = ContextVar("eli_orchestrator_active", default=None)
# The safety steering for this turn's reply (eli.core.crisis_guard); a sub-turn runs in a copy of its parent's context and is steered as it is.
crisis_steering_var: ContextVar[Optional[str]] = ContextVar("eli_crisis_steering", default=None)
in_orchestrator_var: ContextVar[Optional[bool]] = ContextVar("eli_in_orchestrator", default=None)
# What this turn actually did (trace, bus result, published meta), so process() writes the audit row from the turn's own data whichever exit it took; a nested call gets its own.
turn_facts_var: ContextVar[Optional[dict]] = ContextVar("eli_turn_facts", default=None)
# "typed" when the user typed this turn's message, "voice" when it was spoken, None when the
# caller did not say. Only speech can arrive as a fragment ("ply", "find your mo").
input_channel_var: ContextVar[Optional[str]] = ContextVar("eli_input_channel", default=None)


# The ids api/server.py gives a caller naming no user ("default", "anon", the RBAC loopback "operator"): the machine's owner, who reads the owner's own records.
OWNER_STANDIN_IDS = frozenset({"default", "anon", "operator"})


def turn_session() -> Optional[str]:
    """The conversation the turn going on belongs to: the caller's session, or, for a turn whose
    caller named none (the desktop window), the engine's own session (turn_facts "session_id"), as
    its turns are stored. None outside a turn. What a reader means by "this conversation" (the last
    reply, what was just said) is this; across conversations is the memory's own default."""
    sid = session_id_var.get()
    if sid:
        return sid
    facts = turn_facts_var.get()
    return (facts.get("session_id") or None) if isinstance(facts, dict) else None


def user_scope(user_id: Optional[str] = None) -> Optional[str]:
    """Whose own records (name, profile, user model, learned patterns, pinned facts) a turn reads and
    writes: `user_id` when given, else this turn's caller's. None means the machine's owner (no id,
    or an owner stand-in), whose records are the active user's. Outside a turn (the GUI's own
    thread, the daemons) that is always the owner."""
    raw = str(user_id if user_id is not None else (user_id_var.get() or "")).strip()
    return None if not raw or raw.lower() in OWNER_STANDIN_IDS else raw


def in_user_turn() -> bool:
    """True while the user's own message is being handled in this context (not an autonomous turn,
    not a background thread)."""
    facts = turn_facts_var.get()
    return facts is not None and not facts.get("autonomous")


def note_turn_fact(name: str, value: Any) -> None:
    facts = turn_facts_var.get()
    if facts is not None:
        facts[name] = value


# ── session-sticky state: outlives the turn or is read from another thread; keyed by CognitiveEngine._sticky_key (engine + session), bounded oldest-first ──
import threading as _threading
from collections import OrderedDict as _OrderedDict

_SESSION_STICKY_MAX = 500
_session_sticky_lock = _threading.Lock()
_session_sticky: "_OrderedDict[str, dict]" = _OrderedDict()


def get_session_sticky(session_id: Optional[str], field: str, default: Any = None) -> Any:
    if not session_id:
        return default
    with _session_sticky_lock:
        bucket = _session_sticky.get(session_id)
        return bucket.get(field, default) if bucket else default


def set_session_sticky(session_id: Optional[str], field: str, value: Any) -> None:
    if not session_id:
        return
    with _session_sticky_lock:
        bucket = _session_sticky.get(session_id)
        if bucket is None:
            bucket = {}
            _session_sticky[session_id] = bucket
        else:
            _session_sticky.move_to_end(session_id)
        bucket[field] = value
        while len(_session_sticky) > _SESSION_STICKY_MAX:
            _session_sticky.popitem(last=False)


# ── this conversation's own values, for parts of ELI with no engine in hand (keyed by facts["conversation"]), never a module global; nothing kept outside a turn ──

def conversation_value(field: str, default: Any = None) -> Any:
    facts = turn_facts_var.get() or {}
    return get_session_sticky(facts.get("conversation"), field, default)


def keep_for_conversation(field: str, value: Any) -> None:
    facts = turn_facts_var.get() or {}
    set_session_sticky(facts.get("conversation"), field, value)
