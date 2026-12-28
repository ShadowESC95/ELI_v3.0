"""Phase 45 direct-fast-path: the actions whose executor result IS the answer.

Deterministic OS / media / control / status actions must never wait for the
AgentBus, memory retrieval, persona synthesis, or GGUF — their executor payload is
authoritative and gets returned verbatim. This module owns the action sets and the
helpers that force a direct result.
"""
from __future__ import annotations
import logging

from eli.execution.effectors.registry import Declared as _Declared


_PHASE45_DIRECT_FAST_ACTIONS = {
    'AMBIENT_VISION',
    'ANALYZE_IMAGE',
    'ASK_CLARIFY',
    'BACKGROUND_JOBS',
    'CHECK_JOB',
    'CANCEL_PENDING_REMEDIATION',
    'CLOSE_APP',
    'CONFIRM_PENDING_REMEDIATION',
    'CANCEL_TASK',
    'COMPUTER_USE',
    'LIST_TASKS',
    'RESCHEDULE_TASK',
    'MEMORY_FORGET',
    'MEMORY_STORE',
    'CREATE_FILE',
    'DATE',
    'EXPLAIN_LAST_FAILURE',
    'KEYBOARD',
    'LIST_EVENTS',
    'MEDIA_CONTROL',
    'MINIMISE_APP',
    'MINIMISE_WINDOW',
    'MINIMIZE_APP',
    'MINIMIZE_WINDOW',
    'HIDE_APP',
    'MOUSE_CONTROL',
    'MUTE',
    'NEXT_MEDIA',
    'NOOP',
    'NOW_PLAYING',
    'OPEN_APP',
    'OPEN_BROWSER',
    'OPEN_FILE_SYSTEM',
    'OPEN_URL',
    'PAUSE_MEDIA',
    'PLAY_MEDIA',
    'PREVIOUS_MEDIA',
    'REPEAT_MEDIA',
    'SCREEN_LOCATE',
    'SCREEN_READ_ANALYZE',
    'SHELL_EXEC',
    'SHUFFLE_MEDIA',
    'SPEAK',
    'STOP_MEDIA',
    'TIME',
    'TIMESTAMP_DIAG',
    'UNMUTE',
    'VOLUME'
}

_CONTROL_CATEGORIES = ("App & window control", "Input control", "Media")


def _catalogue_controls() -> set:
    try:
        from eli.tools.registry.capabilities_doc import _C
        return {str(name).upper() for name, entry in _C.items() if entry[0] in _CONTROL_CATEGORIES}
    except Exception:
        logging.getLogger(__name__).debug("catalogue controls not read", exc_info=True)
        return set()


_PHASE45_DIRECT_FAST_ACTIONS = frozenset(_PHASE45_DIRECT_FAST_ACTIONS | _catalogue_controls())

_PHASE45_SILENT_FAST_ACTIONS = frozenset({'NOOP'})


def runs_with_no_model(action, args=None) -> bool:
    """Whether what the executor returns is the whole answer. Several commands are when each of them is."""
    name = str(action or "").strip().upper()
    if name != "MULTI_COMMAND":
        return name in _PHASE45_DIRECT_FAST_ACTIONS
    from eli.execution.router_enhanced import route
    commands = [str(c) for c in ((args or {}).get("commands") or []) if str(c or "").strip()]
    return bool(commands) and all(
        str((route(c) or {}).get("action") or "").upper() in _PHASE45_DIRECT_FAST_ACTIONS for c in commands)


_DIRECT_FINAL_ACTIONS = _Declared("direct")


_DIRECT_RESULT_ACTIONS = _Declared("shown", "quick", "always", "raw")


_ALWAYS_AS_IS = _Declared("shown", "always")


_TOLD_IN_WORDS = _Declared("shown", "raw")


def told_in_words(action, result=None, said=None) -> bool:
    """Whether the model words an action's result in every reasoning mode: one of ELI's diagnostics of
    itself (shown "raw"), or a result that says it is evidence for a question asked about it
    (`explain_in_words`), unless what was said asks for the raw data, logs or dump."""
    from eli.runtime.control_contracts import asks_for_raw
    if asks_for_raw(said):
        return False
    return str(action or "").upper() in _TOLD_IN_WORDS or bool(isinstance(result, dict) and result.get("explain_in_words"))


def _shown_as_is(action, reasoning_mode=None, result=None, said=None) -> bool:
    """Whether an action's own result is the reply, with no model call to reword it (told_in_words says
    when the model words it in every mode)."""
    act = str(action or "").upper()
    if told_in_words(act, result, said):
        return False
    if act in _ALWAYS_AS_IS or act in _TOLD_IN_WORDS:
        return True
    if act not in _DIRECT_RESULT_ACTIONS:
        return False
    try:
        from eli.cognition.reasoning_modes import canonical_mode
        return canonical_mode(reasoning_mode) == "quick"
    except Exception:
        return not reasoning_mode or str(reasoning_mode).lower() == "quick"


_LIVE_STATE_ACTION_SUFFIXES = ("_STATUS", "_STATS", "_USAGE")
_LIVE_STATE_ACTIONS = frozenset({
    "NOW_PLAYING",
})


def _is_live_state_action(a: str) -> bool:
    """True when the action answers by reading real live state. Never downgradeable."""
    return a in _LIVE_STATE_ACTIONS or a.endswith(_LIVE_STATE_ACTION_SUFFIXES)


def _held_to_requested_format(user_input: str, reply: str, trace: object) -> str:
    """"YES or NO only", "YYYY-MM-DD only" and the like, when the reply already holds that answer."""
    from eli.cognition.explicit_output_contract import enforce_explicit_output_contract
    held, kind = enforce_explicit_output_contract(user_input, reply)
    if kind and held != reply and isinstance(trace, dict):
        trace["explicit_output_contract"] = {"kind": kind, "changed": True}
    return held if kind else reply


def _told_to_do_it(text) -> bool:
    """Grounding says how well memory backs an answer. An instruction has nothing to be backed by
    until it has run: "do the pdfs!!!" was read rightly as the folder analysis and then turned into
    chat for want of evidence, and the model wrote "Processing the remaining 29 PDFs now"."""
    try:
        from eli.runtime.command_splitter import tells_eli_to_do
        return bool(tells_eli_to_do(text))
    except Exception:
        logging.getLogger(__name__).debug("suppressed exception", exc_info=True)
        return False


def _is_soft_informational_action(action) -> bool:
    """True when `action` is a synthesised informational action (the only kind safe to silently
    re-route to CHAT on low grounding). False for CHAT itself and for every control / OS / media /
    status / report / deterministic action — those carry their own grounded payload and must never
    be downgraded. Reuses the module-level direct-final + phase45 + control-contract sets, plus the
    live-state naming convention above."""
    a = str(action or "").upper().strip()
    if not a or a == "CHAT":
        return False
    if a in _DIRECT_FINAL_ACTIONS or a in _PHASE45_DIRECT_FAST_ACTIONS:
        return False
    if _is_live_state_action(a):
        return False
    try:
        from eli.runtime.control_contracts import CONTROL_ACTIONS as _CC
        if a in {str(x).upper() for x in (_CC or set())}:
            return False
    except Exception:
        logging.getLogger(__name__).debug("suppressed exception", exc_info=True)
    return True


def _phase45_action_name(action) -> str:
    return str(action or "").strip().upper()


def _phase45_result_text(result, action=None) -> str:
    if not isinstance(result, dict):
        return str(result or "").strip()
    return str(
        result.get("response")
        or result.get("content")
        or result.get("message")
        or result.get("error")
        or ""
    ).strip()


def _phase45_force_direct_result(action, result):
    a = _phase45_action_name(action)
    if not isinstance(result, dict):
        result = {"ok": True, "action": a, "content": str(result or ""), "response": str(result or "")}
    else:
        result = dict(result)

    ok = bool(result.get("ok", True))
    text = _phase45_result_text(result, a)

    if a in _PHASE45_SILENT_FAST_ACTIONS and ok:
        text = ""

    result["action"] = result.get("action") or a
    result["content"] = text
    result["response"] = text
    result.setdefault("meta", {})
    if isinstance(result["meta"], dict):
        result["meta"].update({
            "response_mode": "direct_tool_result",
            "bypassed_agent_bus": True,
            "bypassed_memory": True,
            "bypassed_gguf": True,
            "phase45_fastpath": True,
        })
    return result
