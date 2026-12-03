"""MCP server: ELI's own actions exposed to any MCP client.

Run it as::

    python -m eli.integrations.mcp.server

A caller gets the gated effector surface, not a free-text prompt into the assistant. Only the
read-only actions in ``_OPEN_ACTIONS`` (the clock, the machine's load, ELI's status) are open by
default; every other action, SEQUENCE and MULTI_COMMAND included, needs ``ELI_MCP_ALLOW_CONTROL=1``
or the saved setting.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List

from eli.execution.effectors.registry import Declared
from eli.utils.log import get_logger

log = get_logger(__name__)

_PROTOCOL_VERSION = "2024-11-05"

# Read-only actions any MCP client may call (declared open=True in effectors/registry.py); the rest need the control opt-in.
_OPEN_ACTIONS = Declared("open")


def _allow_control() -> bool:
    """Env first (``ELI_MCP_ALLOW_CONTROL=0`` still means no), then the saved setting, which also reaches a server another app launched."""
    env = os.environ.get("ELI_MCP_ALLOW_CONTROL")
    if env is not None and env != "":
        return env.strip().lower() in {"1", "true", "yes", "on"}
    try:
        from eli.core.runtime_settings import load_settings
        return bool((load_settings() or {}).get("mcp_expose_control", False))
    except Exception:
        log.debug("mcp.server: could not read mcp_expose_control", exc_info=True)
        return False


def _exposed_actions() -> List[str]:
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    except Exception:
        log.debug("mcp.server: action surface unavailable", exc_info=True)
        return []
    actions = sorted(set(SUPPORTED_ACTIONS))
    if _allow_control():
        return actions
    return [a for a in actions if a in _OPEN_ACTIONS]


def _describe(action: str) -> Dict[str, Any]:
    # What the catalogue says the action does.
    description = f"ELI action {action}"
    try:
        from eli.execution.effectors.registry import facets_of
        about = facets_of(action).get("about")
        if about and about[1]:
            description = str(about[1])
    except Exception:
        log.debug("mcp.server: catalogue lookup failed", exc_info=True)
    return {
        "name": action,
        "description": description,
        # Args are validated by each effector, so the schema stays open.
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": True},
    }


def _call(action: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    if action not in _exposed_actions():
        hint = ("" if _allow_control() else
                " (only ELI's read-only status actions are offered by default — turn the rest "
                "on under Extensions ▸ Settings, or set ELI_MCP_ALLOW_CONTROL=1)")
        return {"content": [{"type": "text", "text": f"'{action}' is not exposed{hint}"}],
                "isError": True}
    try:
        from eli.execution.executor_enhanced import execute
        result = execute(action, arguments or {}) or {}
    except Exception as e:
        log.debug("mcp.server: %s failed", action, exc_info=True)
        return {"content": [{"type": "text", "text": f"{action} failed: {e}"}], "isError": True}

    text = str(result.get("content") or result.get("response") or "").strip()
    if not text:
        text = json.dumps(result, ensure_ascii=False, default=str)[:4000]
    return {"content": [{"type": "text", "text": text}],
            "isError": not bool(result.get("ok", True))}


def handle(message: Dict[str, Any]) -> Dict[str, Any] | None:
    """Handle one JSON-RPC message. Returns None for notifications."""
    method = str(message.get("method") or "")
    msg_id = message.get("id")
    params = message.get("params") or {}

    if method == "initialize":
        from eli.runtime.version_record import current_version
        result = {
            "protocolVersion": _PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "ELI", "version": current_version() or "0"},
        }
    elif method == "tools/list":
        result = {"tools": [_describe(a) for a in _exposed_actions()]}
    elif method == "tools/call":
        result = _call(str(params.get("name") or ""), params.get("arguments") or {})
    elif method.startswith("notifications/"):
        return None
    elif method == "ping":
        result = {}
    else:
        if msg_id is None:
            return None
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": -32601, "message": f"unknown method '{method}'"}}

    if msg_id is None:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve(stdin=None, stdout=None) -> int:
    """Read JSON-RPC messages from stdin, write replies to stdout, until EOF."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except Exception:
            continue  # not our traffic; the transport is line-delimited JSON
        try:
            reply = handle(message)
        except Exception as e:
            log.debug("mcp.server: handler failed", exc_info=True)
            reply = {"jsonrpc": "2.0", "id": message.get("id"),
                     "error": {"code": -32603, "message": str(e)}}
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False, default=str) + "\n")
            stdout.flush()
    return 0


def connection_config(allow_control: bool = False) -> Dict[str, Any]:
    """The ``mcpServers`` entry another app needs to launch ELI as an MCP server.

    A frozen build (AppImage, portable, Windows/macOS bundle) is launched through its
    own executable with ``--mcp-server``; a source install through ``python -m``.
    """
    if getattr(sys, "frozen", False) or os.environ.get("APPIMAGE"):
        command = os.environ.get("APPIMAGE") or sys.executable
        args = ["--mcp-server"]
    else:
        command = sys.executable
        args = ["-m", "eli.integrations.mcp.server"]
    entry: Dict[str, Any] = {"command": command, "args": args}
    if allow_control:
        entry["env"] = {"ELI_MCP_ALLOW_CONTROL": "1"}
    return {"mcpServers": {"eli": entry}}


def main() -> int:
    """Process entry point. Stdout carries only protocol traffic: the protocol gets a duplicate of stdout and fd 1 points at stderr."""
    try:
        protocol_out = os.fdopen(os.dup(1), "w", buffering=1, encoding="utf-8")
        os.dup2(2, 1)
    except OSError:
        protocol_out = sys.stdout
    sys.stdout = sys.stderr
    # Licence-gated like every entry; never prompts (the protocol owns stdin), the reason goes to stderr.
    from eli.licensing.launch_gate import launch_allowed
    if not launch_allowed(allow_gui_prompt=False):
        return 1
    return serve(stdout=protocol_out)


if __name__ == "__main__":  # pragma: no cover - process entry point
    raise SystemExit(main())
