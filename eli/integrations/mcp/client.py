"""MCP client: ELI as a host that gains tools from configured MCP servers.

Servers run as local subprocesses spoken to over stdio with JSON-RPC 2.0. Config is
``config/mcp_servers.json`` in the usual shape:

    {"mcpServers": {"files": {"command": "mcp-server-filesystem", "args": ["/data"]}}}

stdio only (no sockets); servers start on first use and are reused; every failure returns its real reason.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

_CALL_TIMEOUT_S = 60.0


def _start_timeout() -> float:
    """How long a server gets to start and answer, read from settings on each start (eli.plugins.mcp owns it)."""
    try:
        from eli.plugins.mcp import start_timeout
        return start_timeout()
    except Exception:
        log.debug("mcp: could not read start timeout; using 20s", exc_info=True)
        return 20.0


_SESSIONS: Dict[str, "Session"] = {}
_LOCK = threading.RLock()


def config_path() -> Path:
    """The one config file both MCP halves read (eli.plugins.mcp.config_path, honouring ELI_MCP_CONFIG)."""
    try:
        from eli.plugins.mcp import config_path as _lifecycle_path
        return Path(_lifecycle_path())
    except Exception:
        from eli.core.paths import config_dir
        return Path(config_dir()) / "mcp_servers.json"


def load_config() -> Dict[str, Dict[str, Any]]:
    """Configured servers, or {} when unconfigured. Never raises — a malformed config
    must not take the assistant down with it."""
    p = config_path()
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        log.debug("mcp: config unreadable at %s", p, exc_info=True)
        return {}
    servers = raw.get("mcpServers") if isinstance(raw, dict) else None
    if not isinstance(servers, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for name, spec in servers.items():
        if isinstance(spec, dict) and spec.get("command"):
            out[str(name)] = spec
    return out


_TIMED_OUT = object()


class Session:
    """One MCP server process and the JSON-RPC conversation with it. Every wait is bounded: lines arrive on
    a reader thread, a write is watched, and a server that does not answer in time is stopped with
    everything it started (subprocess_sandbox.terminate_tree). The install probe (eli.plugins.mcp.probe)
    runs this same session."""

    def __init__(self, name: str, spec: Dict[str, Any], *, require_enabled: bool = True,
                 start_timeout: Optional[float] = None, launch_command: str = "") -> None:
        self.name = name
        self.spec = spec
        self._launch_command = launch_command     # the runtime check's resolved path; the spec keeps what was typed
        self.proc: Optional[subprocess.Popen] = None
        self.tools: List[Dict[str, Any]] = []
        self.error: str = ""
        self.stage: str = ""
        self.server_info: Dict[str, Any] = {}
        self.protocol: str = ""
        self.capabilities: Dict[str, Any] = {}
        self.sandbox: Dict[str, Any] = {}
        self._require_enabled = require_enabled
        self._start_timeout = start_timeout
        self._id = 0
        self._lock = threading.RLock()
        self._lines: "queue.Queue[Optional[str]]" = queue.Queue()
        self._stderr: "deque[str]" = deque(maxlen=20)

    def _pump(self, stream, sink) -> None:
        try:
            for line in iter(stream.readline, ""):
                sink(line)
        except (OSError, ValueError):
            log.debug("mcp[%s]: pipe closed", self.name, exc_info=True)
        finally:
            if sink == self._lines.put:
                sink(None)

    def said(self) -> str:
        """The last lines the server wrote to stderr, for a failure message."""
        return " ".join(s.strip() for s in self._stderr if s.strip())[-400:]

    def _send(self, payload: Dict[str, Any], timeout: float) -> None:
        proc = self.proc
        if proc is None or proc.stdin is None:
            raise OSError("not running")
        body = json.dumps(payload, ensure_ascii=False) + "\n"
        watchdog = threading.Timer(timeout, self.stop)      # a full pipe the server never reads blocks the write
        watchdog.daemon = True
        watchdog.start()
        try:
            proc.stdin.write(body)
            proc.stdin.flush()
        finally:
            watchdog.cancel()

    def _read(self, deadline: float):
        """The next JSON-RPC message, None when the server closed its output, _TIMED_OUT at the deadline."""
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return _TIMED_OUT
            try:
                line = self._lines.get(timeout=left)
            except queue.Empty:
                return _TIMED_OUT
            if line is None:
                return None
            line = line.strip()
            if not line:
                continue
            try:
                return json.loads(line)
            except ValueError:
                log.debug("mcp[%s]: non-JSON line ignored: %s", self.name, line[:200])

    def _request(self, method: str, params: Optional[Dict[str, Any]] = None,
                 timeout: Optional[float] = None) -> Dict[str, Any]:
        timeout = _CALL_TIMEOUT_S if timeout is None else timeout
        with self._lock:
            self._id += 1
            req_id = self._id
            deadline = time.monotonic() + timeout
            try:
                self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}, timeout)
            except (OSError, ValueError) as e:
                return {"error": {"message": f"{self.name} could not be written to ({e})"}}
            while True:
                msg = self._read(deadline)
                if msg is _TIMED_OUT:
                    self.stop()
                    return {"error": {"message": f"{self.name} did not answer {method} within {timeout:.0f}s, "
                                                 f"so it was stopped"}}
                if msg is None:
                    said = self.said()
                    return {"error": {"message": f"{self.name} stopped responding"
                                                 + (f": {said}" if said else "")}}
                if msg.get("id") == req_id:
                    return msg

    def start(self) -> bool:
        # Servers install disabled; the live path must honour that, as install_server() promises.
        if self._require_enabled and not bool(self.spec.get("enabled")):
            self.stage, self.error = "config", f"{self.name} is disabled — enable it before it can be used"
            return False

        command = self._launch_command or str(self.spec.get("command") or "")
        if not command:
            self.stage, self.error = "config", "no command configured"
            return False
        if not shutil.which(command) and not Path(command).is_file():
            self.stage, self.error = "runtime", f"'{command}' is not installed or not on PATH"
            return False

        argv = [command] + [str(a) for a in (self.spec.get("args") or [])]
        env = dict(os.environ)
        extra = self.spec.get("env")
        if isinstance(extra, dict):
            env.update({str(k): str(v) for k, v in extra.items()})

        cwd = str(Path(self.spec["cwd"]).expanduser()) if self.spec.get("cwd") else None
        allow_network = "network" in (self.spec.get("permissions") or [])
        read_paths = list(self.spec.get("read_paths") or [])
        write_paths = list(self.spec.get("write_paths") or [])
        if cwd:
            read_paths.append(cwd)

        from eli.plugins import mcp as lifecycle, subprocess_sandbox
        plan = subprocess_sandbox.build_command(argv, allow_network=allow_network, read_paths=read_paths,
                                                write_paths=write_paths, cwd=cwd)
        refused = lifecycle.containment_refusal(self.name, self.spec, plan)
        if refused:
            self.stage, self.error = "containment", refused
            return False
        try:
            self.proc = subprocess_sandbox.popen(
                argv, allow_network=allow_network, read_paths=read_paths,
                write_paths=write_paths, cwd=cwd,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True, env=env, bufsize=1)
        except Exception as e:
            self.stage, self.error = "launch", f"could not start: {e}"
            log.debug("mcp[%s]: launch failed", self.name, exc_info=True)
            return False
        self.sandbox = {k: v for k, v in (getattr(self.proc, "sandbox_plan", None) or plan).items()
                        if k in ("contained", "isolation", "applied", "notes")}
        for stream, sink in ((self.proc.stdout, self._lines.put), (self.proc.stderr, self._stderr.append)):
            threading.Thread(target=self._pump, args=(stream, sink), daemon=True,
                             name=f"mcp-{self.name}-read").start()

        wait = self._start_timeout if self._start_timeout is not None else _start_timeout()
        self.stage = "handshake"
        from eli.runtime.version_record import current_version
        init = self._request("initialize", {
            "protocolVersion": lifecycle.PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "ELI", "version": current_version() or "0"},
        }, timeout=wait)
        if init.get("error"):
            self.error = f"the server rejected the handshake: {init['error'].get('message') or init['error']}"
            self.stop()
            return False
        info = init.get("result") or {}
        self.server_info = info.get("serverInfo") or {}
        self.protocol = str(info.get("protocolVersion") or "")
        self.capabilities = info.get("capabilities") or {}

        try:
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"}, wait)
        except (OSError, ValueError):
            log.debug("mcp[%s]: initialized notification failed", self.name, exc_info=True)

        listed = self._request("tools/list", {}, timeout=wait)
        if listed.get("error"):
            self.error = str(listed["error"].get("message") or "tools/list failed")
            self.stop()
            return False
        self.tools = list((listed.get("result") or {}).get("tools") or [])
        self.stage, self.error = "ready", ""
        log.debug("mcp[%s]: connected with %d tool(s)", self.name, len(self.tools))
        return True

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        from eli.plugins.subprocess_sandbox import terminate_tree
        terminate_tree(proc)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if pipe:
                    pipe.close()
            except (OSError, ValueError):
                log.debug("mcp[%s]: pipe close failed", self.name, exc_info=True)

    def call(self, tool: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        reply = self._request("tools/call", {"name": tool, "arguments": arguments or {}})
        if reply.get("error"):
            return {"ok": False, "error": str(reply["error"].get("message") or "tool call failed")}
        result = reply.get("result") or {}
        # MCP returns content as a list of typed parts; flatten the text ones.
        parts = []
        for part in (result.get("content") or []):
            if isinstance(part, dict) and part.get("type") == "text":
                parts.append(str(part.get("text") or ""))
        text = "\n".join(p for p in parts if p).strip()
        if result.get("isError"):
            return {"ok": False, "error": text or "the tool reported an error"}
        return {"ok": True, "text": text, "raw": result}


def _session(name: str, spec: Dict[str, Any]) -> Session:
    with _LOCK:
        sess = _SESSIONS.get(name)
        if sess is not None and sess.alive():
            return sess
        sess = Session(name, spec)
        sess.start()
        _SESSIONS[name] = sess
        return sess


def status() -> Dict[str, Any]:
    """What is configured, what is connected, and what it offers — including the real
    reason for anything that is not working."""
    servers = load_config()
    out: List[Dict[str, Any]] = []
    for name, spec in servers.items():
        with _LOCK:
            live = _SESSIONS.get(name)
        out.append({
            "name": name,
            "command": str(spec.get("command") or ""),
            "connected": bool(live and live.alive() and not live.error),
            "tools": [t.get("name") for t in (live.tools if live else [])],
            "error": (live.error if live else ""),
        })
    return {"configured": len(servers), "servers": out, "config_path": str(config_path())}


def list_tools(refresh: bool = False) -> List[Dict[str, Any]]:
    """Every tool across every configured server, as
    ``{"server", "name", "qualified", "description", "schema"}``."""
    tools: List[Dict[str, Any]] = []
    for name, spec in load_config().items():
        if refresh:
            with _LOCK:
                old = _SESSIONS.pop(name, None)
            if old:
                old.stop()
        sess = _session(name, spec)
        if not sess.alive():
            continue
        for t in sess.tools:
            tname = str(t.get("name") or "")
            if not tname:
                continue
            tools.append({
                "server": name,
                "name": tname,
                "qualified": f"{name}.{tname}",
                "description": str(t.get("description") or ""),
                "schema": t.get("inputSchema") or {},
            })
    return tools


def call_tool(qualified: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Call ``server.tool`` (or a bare tool name when it is unambiguous)."""
    servers = load_config()
    if not servers:
        return {"ok": False, "error": "no MCP servers are configured",
                "hint": f"add them to {config_path()}"}

    server_name, _, tool_name = qualified.partition(".")
    if not tool_name:
        # Bare tool name — resolve it if exactly one server offers it.
        matches = [t for t in list_tools() if t["name"] == qualified]
        if not matches:
            return {"ok": False, "error": f"no configured MCP server offers a tool called '{qualified}'"}
        if len({m["server"] for m in matches}) > 1:
            names = ", ".join(sorted(m["qualified"] for m in matches))
            return {"ok": False, "error": f"'{qualified}' is ambiguous — use one of: {names}"}
        server_name, tool_name = matches[0]["server"], matches[0]["name"]

    spec = servers.get(server_name)
    if spec is None:
        return {"ok": False, "error": f"no MCP server named '{server_name}' is configured"}

    sess = _session(server_name, spec)
    if not sess.alive():
        return {"ok": False, "error": sess.error or f"{server_name} is not running"}
    return sess.call(tool_name, arguments or {})


def shutdown_all() -> None:
    with _LOCK:
        for sess in list(_SESSIONS.values()):
            sess.stop()
        _SESSIONS.clear()


# The servers ELI started are stopped when ELI exits, instead of being left to notice their stdin close.
atexit.register(shutdown_all)
