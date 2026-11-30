"""Self-maintenance effector — proactive-daemon control.

Lifted from executor_enhanced.py (v3 modularisation). Persona-lock + self_test defer to a
later slice (they need the shared _load_state/_save_state/_sha256_file helpers).

The daemon runs in ELI's own process (eli.planning.proactive_daemon: the window and the engine start
it as a thread), on every OS and in the packaged app alike. "Start proactive mode" started
`python -m eli.proactive.proactive_daemon` instead: no such module exists (it is
eli.planning.proactive_daemon, whose __main__ is a one-off test run, not the daemon), so the child
ended at once and its PID was kept, and "stop proactive mode" signalled that PID, which on Windows
ends whatever program has been given the number since.
"""
from __future__ import annotations

from typing import Any, Dict
from eli.utils.log import get_logger
log = get_logger(__name__)


def _said(st: Dict[str, Any]) -> str:
    if st.get("running"):
        return "Proactive daemon is RUNNING."
    return "Proactive daemon is PAUSED." if st.get("paused") else "Proactive daemon is STOPPED."


def proactive_status() -> Dict[str, Any]:
    from eli.planning.proactive_daemon import daemon_status
    st = daemon_status()
    msg = _said(st)
    return {"ok": True, "action": "PROACTIVE_STATUS", "pid": st.get("pid") or None, "running": st["running"],
            "detected_via": st.get("detected_via"), "content": msg, "response": msg}


def proactive_start() -> Dict[str, Any]:
    from eli.planning.proactive_daemon import daemon_status, start_daemon
    try:
        start_daemon()
    except Exception as e:
        log.warning("[PROACTIVE] the daemon did not start", exc_info=True)
        msg = f"The proactive daemon did not start: {e}"
        return {"ok": False, "action": "PROACTIVE_START", "error": repr(e), "content": msg, "response": msg}
    st = daemon_status()
    msg = "Proactive daemon started." if st["running"] else f"The proactive daemon did not start. {_said(st)}"
    return {"ok": bool(st["running"]), "action": "PROACTIVE_START", "running": st["running"],
            "detected_via": st.get("detected_via"), "content": msg, "response": msg}


def proactive_stop() -> Dict[str, Any]:
    from eli.planning.proactive_daemon import stop_daemon
    st = stop_daemon()
    if st["running"]:
        msg = f"The proactive daemon is still running. {_said(st)}"
    elif st["stopped"]:
        msg = "Proactive daemon stopped."
    else:
        msg = "Proactive daemon was not running."
    return {"ok": not st["running"], "action": "PROACTIVE_STOP", "running": st["running"],
            "stopped": st["stopped"], "content": msg, "response": msg}

__all__ = ['proactive_status', 'proactive_start', 'proactive_stop']


# ── dispatch handlers (v3 registry) ──
from eli.execution.effectors.registry import register as _register


def _h_proactive_status(a, args):
    try:
        st = proactive_status()
        return {"ok": True, "action": a, **st}
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


def _h_proactive_start(a, args):
    try:
        return {**proactive_start(), "action": a}
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


def _h_proactive_stop(a, args):
    try:
        return {**proactive_stop(), "action": a}
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


_register("PROACTIVE_STATUS", _h_proactive_status)
_register("PROACTIVE_START", _h_proactive_start)
_register("PROACTIVE_STOP", _h_proactive_stop)
