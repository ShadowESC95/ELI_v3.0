"""Containment for child processes (MCP servers), which netguard cannot reach.

On Linux, bubblewrap (unprivileged, as Flatpak uses):

  * Network: `--unshare-net` unless the server declared `network`.
  * Filesystem: read-only root and a tmpfs over `$HOME`; declared paths are bound back, read-only
    unless write was asked for.
  * Session: `/run/user/*` and the system bus are masked and their addresses removed from the
    environment (through the session bus a child could ask systemd to run something unsandboxed).
  * Process: `--unshare-pid`, `--die-with-parent`, `--new-session` (no TIOCSTI keystroke injection).
  * Privilege: `PR_SET_NO_NEW_PRIVS` on every POSIX launch, plus resource limits.

On macOS and Windows only the no-new-privs / rlimit layer applies, and `capabilities()` says so.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from eli.utils.log import get_logger

log = get_logger(__name__)


# No RLIMIT_NPROC (per-user: it broke bubblewrap's clone) or RLIMIT_AS (JITs reserve huge address space); these only cap runaways.
DEFAULT_RLIMITS = {
    "cpu_seconds": 3600,
    "open_files": 4096,
}


_PROBE_CACHE: Dict[str, bool] = {}


def _runs(argv: Sequence[str]) -> bool:
    """True when argv runs and exits 0. Cached per command: used to verify a sandbox mechanism
    actually works here, not just that its binary is on PATH."""
    key = "\0".join(argv)
    if key not in _PROBE_CACHE:
        try:
            r = subprocess.run(list(argv), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=15)
            _PROBE_CACHE[key] = r.returncode == 0
        except Exception:
            _PROBE_CACHE[key] = False
    return _PROBE_CACHE[key]


def _bwrap_contains(bwrap: str) -> bool:
    """bwrap is on PATH but needs user namespaces (or its setuid helper) to work; a container or a
    hardened host can forbid them. Probe once."""
    return _runs([bwrap, "--ro-bind", "/", "/", "--unshare-net", "--die-with-parent", "true"])


def _unshare_isolates_net(unshare: str) -> bool:
    """`unshare -n` needs CAP_SYS_ADMIN / unprivileged-userns; a CI runner refuses it with
    'Operation not permitted', and the child then dies before the server starts. Probe once."""
    return _runs([unshare, "-n", "--", "true"])


def capabilities() -> Dict[str, Any]:
    """What this machine can actually enforce. Never optimistic: a sandbox mechanism counts only when
    it has been probed to work here, not merely found on PATH (a runner that forbids namespaces has
    `unshare` installed but cannot create one)."""
    system = platform.system()
    bwrap = shutil.which("bwrap") if not (system == "Linux") else (
        shutil.which("bwrap") if (shutil.which("bwrap") and _bwrap_contains(shutil.which("bwrap"))) else None)
    unshare = shutil.which("unshare") if not (system == "Linux") else (
        shutil.which("unshare") if (shutil.which("unshare") and _unshare_isolates_net(shutil.which("unshare"))) else None)
    caps = {
        "platform": system,
        "bubblewrap": bool(bwrap),
        "bwrap_path": bwrap,
        "unshare": bool(unshare),
        "unshare_path": unshare,
        "network_isolation": False,
        "filesystem_isolation": False,
        "no_new_privs": os.name == "posix",
        "rlimits": os.name == "posix",
        "notes": [],
    }
    if system == "Linux":
        if bwrap:
            caps["network_isolation"] = True
            caps["filesystem_isolation"] = True
        elif unshare:
            caps["network_isolation"] = True
            caps["notes"].append(
                "bubblewrap is not installed, so only network isolation is available. "
                "Install bubblewrap (bwrap) for filesystem isolation too.")
        elif shutil.which("bwrap") or shutil.which("unshare"):
            caps["notes"].append(
                "A sandbox tool is installed but cannot create a namespace here (this host or "
                "container forbids unprivileged namespaces), so a child process cannot be contained. "
                "Run on a host that allows user namespaces, or install bubblewrap (bwrap) with its "
                "setuid helper.")
        else:
            caps["notes"].append(
                "Neither bubblewrap nor unshare is installed, so a child process "
                "cannot be contained. Install bubblewrap (bwrap).")
    else:
        caps["notes"].append(
            f"{system} has no unprivileged sandbox ELI can use. A child process runs "
            f"with your full account privileges and reaches the network freely.")
    return caps


def _make_preexec(new_session: bool, cpu_seconds: Optional[int] = None):
    """Applied in the child between fork and exec. POSIX only.

    `new_session` is False when bubblewrap does it (--new-session); `cpu_seconds` is the caller's CPU
    budget for the child (default: DEFAULT_RLIMITS's backstop).
    """
    import resource   # POSIX only; this module is imported on Windows too
    cpu_limit = int(cpu_seconds) if cpu_seconds else DEFAULT_RLIMITS["cpu_seconds"]
    def _warn(message: str) -> None:
        # Runs between fork and exec, where logging can deadlock: failures go out by a direct write.
        try:
            os.write(2, ("[SANDBOX:child] " + message + "\n").encode("utf-8", "replace"))
        except Exception:
            return

    def _preexec() -> None:
        try:
            import ctypes
            # PR_SET_NO_NEW_PRIVS = 38 — a setuid binary can no longer raise privilege.
            ctypes.CDLL("libc.so.6", use_errno=True).prctl(38, 1, 0, 0, 0)
        except Exception as exc:
            _warn(f"could not set no-new-privs: {exc!r}")
        for name, limit in (("RLIMIT_CPU", cpu_limit),
                            ("RLIMIT_NOFILE", DEFAULT_RLIMITS["open_files"])):
            try:
                which = getattr(resource, name)
                _soft, hard = resource.getrlimit(which)
                resource.setrlimit(which, (min(limit, hard) if hard > 0 else limit, hard))
            except Exception as exc:
                _warn(f"could not set {name}: {exc!r}")
        if new_session:
            try:
                os.setsid()
            except Exception as exc:
                _warn(f"could not start a new session: {exc!r}")
    return _preexec


def _session_dirs() -> List[str]:
    """Directories holding the user's session sockets: every per-user runtime directory and the
    system bus. Masked in the sandbox; only the ones that exist here."""
    out: List[str] = []
    for d in ("/run/user", os.environ.get("XDG_RUNTIME_DIR") or "", "/run/dbus", "/var/run/dbus"):
        if d and os.path.isdir(d):
            real = os.path.realpath(d)
            if real not in out and not any(real.startswith(o + os.sep) for o in out):
                out.append(real)
    return out


def _masked_roots() -> List[str]:
    home = os.path.expanduser("~")
    return [r for r in (home if home and home != "/" else "", "/tmp", *_session_dirs()) if r]


def _executable_paths(argv: Sequence[str]) -> List[str]:
    """Directories the child needs bound back after $HOME, /tmp and the session directories are masked:
    a venv interpreter, user-local runtimes (nvm's node, uv's tool dir), and ELI's own bundle."""
    out: List[str] = []
    home = os.path.expanduser("~")
    masked = _masked_roots()

    def add(path: Optional[str]) -> None:
        if not path:
            return
        try:
            real = os.path.realpath(path)
        except Exception:
            return
        if real in out or real in ("/", os.sep):
            return
        if any(real == m or real.startswith(m + os.sep) for m in masked):
            out.append(real)

    # An argument that is an existing path is something the child was told to use, so it stays visible.
    for arg in list(argv)[1:]:
        text = str(arg)
        if text.startswith("-") or os.sep not in text:
            continue
        candidate = os.path.expanduser(text)
        if os.path.exists(candidate):
            real = os.path.realpath(candidate)
            target = real if os.path.isdir(real) else os.path.dirname(real)
            if target and target not in out and target not in ("/", os.sep):
                out.append(target)

    exe = shutil.which(argv[0]) if argv else None
    if exe:
        add(os.path.dirname(os.path.realpath(exe)))
        # A venv: .../venv/bin/python -> bind the whole venv, not just bin.
        parent = os.path.dirname(os.path.dirname(os.path.realpath(exe)))
        if parent and os.path.isdir(os.path.join(parent, "lib")):
            add(parent)
    # The interpreter's prefix (sys.executable launches) and a frozen ELI's bundle.
    add(getattr(sys, "prefix", None))
    add(getattr(sys, "base_prefix", None))
    try:
        from eli.core.host_env import bundle_roots
        for root in bundle_roots():
            add(root)
    except Exception:
        log.debug("[SANDBOX] bundle roots unavailable", exc_info=True)
    # Common user-local runtime roots, bound only if they exist (--ro-bind-try).
    for candidate in (".nvm", ".local/share/uv", ".local/bin", ".npm", ".cache/uv",
                      ".bun", ".deno"):
        add(os.path.join(home, candidate))
    return out


def build_command(argv: Sequence[str], *, allow_network: bool = False,
                  read_paths: Optional[Sequence[str]] = None,
                  write_paths: Optional[Sequence[str]] = None,
                  cwd: Optional[str] = None) -> Dict[str, Any]:
    """Wrap `argv` in the strongest sandbox this machine supports.

    Returns {argv, applied, notes, contained}. `contained` is False when nothing
    could be applied — the caller must surface that rather than proceeding quietly.
    """
    argv = [str(a) for a in argv]
    applied: List[str] = []
    notes: List[str] = []
    caps = capabilities()

    if platform.system() != "Linux":
        notes.extend(caps["notes"])
        return {"argv": argv, "applied": applied, "notes": notes, "contained": False}

    bwrap = caps.get("bwrap_path")      # probed: present AND able to contain here
    if bwrap:
        cmd = [bwrap, "--die-with-parent", "--new-session", "--unshare-pid",
               "--unshare-uts", "--unshare-ipc", "--unshare-cgroup-try"]
        # A read-only root keeps arbitrary runtimes working; the sensitive parts are masked below.
        cmd += ["--ro-bind", "/", "/"]
        cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]

        # Mask the home directory (credentials); declared paths are bound back.
        home = os.path.expanduser("~")
        if home and home != "/":
            cmd += ["--tmpfs", home]
        # The session sockets: session and system bus, ssh/gpg agents, PipeWire, Wayland.
        for d in _session_dirs():
            cmd += ["--tmpfs", d]
            applied.append(f"session:masked:{d}")

        # Bind the program's own tree back read-only, or masking $HOME hides the thing being contained.
        for needed in _executable_paths(argv):
            cmd += ["--ro-bind-try", needed, needed]
            applied.append(f"runtime:{needed}")

        for path in (read_paths or []):
            p = str(Path(path).expanduser())
            if os.path.exists(p):
                cmd += ["--ro-bind", p, p]
                applied.append(f"read:{p}")
        for path in (write_paths or []):
            p = str(Path(path).expanduser())
            os.makedirs(p, exist_ok=True)
            cmd += ["--bind", p, p]
            applied.append(f"write:{p}")

        if allow_network:
            cmd += ["--share-net"]
            notes.append("This program declared the network capability, so it has "
                         "network access. ELI cannot see what it sends.")
        else:
            cmd += ["--unshare-net"]
            applied.append("network:isolated")

        if cwd:
            cmd += ["--chdir", str(cwd)]
        applied += ["fs:home-masked", "fs:root-readonly", "proc:pid-namespace",
                    "proc:die-with-parent", "proc:new-session"]
        return {"argv": cmd + ["--"] + argv, "applied": applied, "notes": notes,
                "contained": True}

    unshare = caps.get("unshare_path")  # probed: `unshare -n` actually works here
    if unshare and not allow_network:
        notes.append("bubblewrap is not installed; the network is isolated but the "
                     "filesystem is not. Install bubblewrap for full containment.")
        applied.append("network:isolated")
        return {"argv": [unshare, "-n", "--"] + argv, "applied": applied,
                "notes": notes, "contained": True}

    notes.extend(caps["notes"])
    return {"argv": argv, "applied": applied, "notes": notes, "contained": False}


# Names that carry a secret ELI holds; not the child's business.
_SECRET_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "PASSWD", "API_KEY", "APIKEY", "CREDENTIAL")
# Session addresses: with one a child reaches the bus, ssh/gpg agents, sound or display despite the masks.
SESSION_ENV = ("DBUS_SESSION_BUS_ADDRESS", "DBUS_SYSTEM_BUS_ADDRESS", "SSH_AUTH_SOCK", "SSH_AGENT_PID",
               "GPG_AGENT_INFO", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY",
               "PULSE_SERVER", "PIPEWIRE_REMOTE")


def scrub_env(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """A child's environment without ELI's secrets or the addresses of the user's session."""
    child_env = dict(env or os.environ)
    for key in list(child_env):
        upper = key.upper()
        if upper in SESSION_ENV or any(t in upper for t in _SECRET_MARKERS):
            child_env.pop(key, None)
    return child_env


def popen(argv: Sequence[str], *, allow_network: bool = False,
          read_paths: Optional[Sequence[str]] = None,
          write_paths: Optional[Sequence[str]] = None,
          env: Optional[Dict[str, str]] = None, cwd: Optional[str] = None,
          **kwargs) -> subprocess.Popen:
    """`subprocess.Popen` with the sandbox applied and the environment scrubbed."""
    plan = build_command(argv, allow_network=allow_network, read_paths=read_paths,
                         write_paths=write_paths, cwd=cwd)
    child_env = scrub_env(env)
    if not plan["contained"]:
        log.warning("[SANDBOX] launching %s WITHOUT containment: %s",
                    argv[0], "; ".join(plan["notes"]) or "no sandbox available")
    kwargs.setdefault("env", child_env)
    if os.name == "posix":
        kwargs.setdefault("preexec_fn", _make_preexec(not plan["contained"]))
    # bwrap sets its own cwd via --chdir; passing cwd too would fail if masked.
    if cwd and not plan["contained"]:
        kwargs.setdefault("cwd", cwd)
    return subprocess.Popen(plan["argv"], **kwargs)


def describe(allow_network: bool = False) -> str:
    """One paragraph for a consent screen, matching what will actually be applied."""
    caps = capabilities()
    if not caps["bubblewrap"] and not caps["unshare"]:
        return ("This program will run with your full account privileges and "
                "unrestricted network access — ELI has no sandbox available on this "
                "system.")
    parts = []
    if caps["network_isolation"]:
        parts.append("no network access at all" if not allow_network
                     else "network access (it asked for it)")
    if caps["filesystem_isolation"]:
        parts.append("a read-only filesystem with your home directory hidden")
    parts.append("no ability to gain privileges, and it cannot outlive ELI")
    return "It will run with " + ", ".join(parts) + "."


__all__ = ["capabilities", "build_command", "popen", "describe", "scrub_env", "SESSION_ENV",
           "DEFAULT_RLIMITS"]
