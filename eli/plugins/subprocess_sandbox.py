"""Containment for child processes (MCP servers), which netguard cannot reach.

On Linux, bubblewrap (unprivileged, as Flatpak uses):

  * Network: `--unshare-net` unless the server declared `network`.
  * Filesystem: read-only root and a tmpfs over `$HOME`; declared paths are bound back, read-only
    unless write was asked for.
  * Session: `/run/user/*` and the system bus are masked and their addresses removed from the
    environment (through the session bus a child could ask systemd to run something unsandboxed).
  * Process: `--unshare-pid`, `--die-with-parent`, `--new-session` (no TIOCSTI keystroke injection).
  * Privilege: `PR_SET_NO_NEW_PRIVS` on every POSIX launch, plus resource limits.

On macOS, Seatbelt (`sandbox-exec`, as Bazel and Chromium use): no IP network unless declared, `$HOME`
unreadable except the runtime and declared paths, writes only to declared paths and a private temp
directory, no AppleEvents and no clipboard.

On Windows nothing contains the child; it runs in a job object so it and everything it starts end with
ELI or when stopped (`terminate_tree`). A plan says how much it isolates (`isolation`: full, network,
none); an MCP server below full runs only under an exception the user confirmed for it (eli.plugins.mcp).
"""
from __future__ import annotations

import itertools
import os
import platform
import shutil
import signal
import subprocess
import sys
import weakref
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from eli.utils.log import get_logger

log = get_logger(__name__)


# No RLIMIT_NPROC (per-user: broke bubblewrap) or RLIMIT_AS (JITs); these only cap runaways.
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


_SEATBELT = "/usr/bin/sandbox-exec"
_TEMP_IDS = itertools.count(1)


def _seatbelt_contains() -> bool:
    """sandbox-exec is deprecated but present on every macOS; probe that it still applies a profile here."""
    return os.path.isfile(_SEATBELT) and _runs([_SEATBELT, "-p", "(version 1)(allow default)", "/usr/bin/true"])


def capabilities() -> Dict[str, Any]:
    """What this machine can actually enforce. Never optimistic: a sandbox mechanism counts only when
    it has been probed to work here, not merely found on PATH (a runner that forbids namespaces has
    `unshare` installed but cannot create one)."""
    system = platform.system()
    bwrap = shutil.which("bwrap") if not (system == "Linux") else (
        shutil.which("bwrap") if (shutil.which("bwrap") and _bwrap_contains(shutil.which("bwrap"))) else None)
    unshare = shutil.which("unshare") if not (system == "Linux") else (
        shutil.which("unshare") if (shutil.which("unshare") and _unshare_isolates_net(shutil.which("unshare"))) else None)
    seatbelt = _SEATBELT if system == "Darwin" and _seatbelt_contains() else None
    caps = {
        "platform": system,
        "bubblewrap": bool(bwrap),
        "bwrap_path": bwrap,
        "unshare": bool(unshare),
        "unshare_path": unshare,
        "seatbelt": bool(seatbelt),
        "seatbelt_path": seatbelt,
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
    elif seatbelt:
        caps["network_isolation"] = True
        caps["filesystem_isolation"] = True
    elif system == "Darwin":
        caps["notes"].append(
            "macOS's sandbox-exec could not apply a profile here, so a child process runs with your full "
            "account privileges and reaches the network freely.")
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

    Returns {argv, applied, notes, contained, isolation, env}. `isolation` is "full" (network and
    filesystem), "network" (network only) or "none"; `contained` is False only for "none". `env` holds
    variables the launch must set (popen applies them).
    """
    argv = [str(a) for a in argv]
    applied: List[str] = []
    notes: List[str] = []
    caps = capabilities()

    if caps.get("seatbelt_path"):
        from eli.core.paths import temp_path
        temp = str(temp_path(f"sandbox-{os.getpid()}-{next(_TEMP_IDS)}"))  # popen makes it
        profile = _seatbelt_profile(argv, allow_network, read_paths or [], write_paths or [], temp)
        applied += ["fs:home-unreadable", "fs:writes-declared-only", "apple-events:denied", "clipboard:denied"]
        if allow_network:
            notes.append("This program declared the network capability, so it has network access. ELI cannot "
                         "see what it sends.")
        else:
            applied.append("network:isolated")
        return {"argv": [caps["seatbelt_path"], "-p", profile] + argv, "applied": applied, "notes": notes,
                "contained": True, "isolation": "full", "env": {"TMPDIR": temp}, "temp": temp}

    if platform.system() != "Linux":
        notes.extend(caps["notes"])
        return {"argv": argv, "applied": applied, "notes": notes, "contained": False, "isolation": "none",
                "env": {}}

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
                "contained": True, "isolation": "full", "env": {}}

    unshare = caps.get("unshare_path")  # probed: `unshare -n` actually works here
    if unshare and not allow_network:
        notes.append("bubblewrap is not installed; the network is isolated but the "
                     "filesystem is not. Install bubblewrap for full containment.")
        applied.append("network:isolated")
        return {"argv": [unshare, "-n", "--"] + argv, "applied": applied,
                "notes": notes, "contained": True, "isolation": "network", "env": {}}

    notes.extend(caps["notes"])
    return {"argv": argv, "applied": applied, "notes": notes, "contained": False, "isolation": "none", "env": {}}


def _sbpl(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _seatbelt_profile(argv: Sequence[str], allow_network: bool, read_paths: Sequence[str],
                      write_paths: Sequence[str], temp: str) -> str:
    """A Seatbelt profile (later rules win): everything allowed, then the user's files, the network, writes,
    AppleEvents and the clipboard taken away, and what the child needs given back."""
    home = os.path.realpath(os.path.expanduser("~"))
    rules = ["(version 1)", "(allow default)"]
    if not allow_network:
        rules += ["(deny network-outbound (remote ip))", "(deny network-inbound (local ip))",
                  "(deny network-bind (local ip))"]
    readable = [p for p in _executable_paths(argv)] + [str(Path(p).expanduser()) for p in (*read_paths, *write_paths)]
    if home and home != "/":
        rules.append(f"(deny file-read* (subpath {_sbpl(home)}))")
        rules += [f"(allow file-read* (subpath {_sbpl(os.path.realpath(p))}))" for p in readable]
    rules.append('(deny file-write* (subpath "/"))')
    writable = [os.path.realpath(temp)] + [os.path.realpath(str(Path(p).expanduser())) for p in write_paths]
    rules += [f"(allow file-write* (subpath {_sbpl(p)}))" for p in writable]
    rules += ['(allow file-write* (literal "/dev/null") (literal "/dev/zero") (subpath "/dev/fd") '
              '(regex #"^/dev/tty") (literal "/dev/dtracehelper"))',
              "(deny appleevent-send)",
              '(deny mach-lookup (global-name "com.apple.pasteboard.1"))']
    return "\n".join(rules)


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
    child_env.update(plan.get("env") or {})
    if not plan["contained"]:
        log.warning("[SANDBOX] launching %s WITHOUT containment: %s",
                    argv[0], "; ".join(plan["notes"]) or "no sandbox available")
    kwargs.setdefault("env", child_env)
    bwrap = plan["argv"][:1] == [capabilities().get("bwrap_path")]
    if os.name == "posix":
        # bubblewrap starts its own session (--new-session); any other child leads a process group of its own.
        kwargs.setdefault("preexec_fn", _make_preexec(not bwrap))
    # bwrap sets its own cwd via --chdir; passing cwd too would fail if masked.
    if cwd and not bwrap:
        kwargs.setdefault("cwd", cwd)
    if plan.get("temp"):
        os.makedirs(plan["temp"], mode=0o700, exist_ok=True)
    proc = subprocess.Popen(plan["argv"], **kwargs)
    proc.sandbox_plan = plan  # type: ignore[attr-defined]
    if plan.get("temp"):
        weakref.finalize(proc, shutil.rmtree, plan["temp"], True)
    if os.name == "nt":
        proc.job = _windows_job(proc)  # type: ignore[attr-defined]
    return proc


def _windows_job(proc: subprocess.Popen):
    """A job object that ends the child and everything it starts when it is closed (stop, or ELI exiting:
    an npx server's node outlived TerminateProcess on npx). None where it cannot be made."""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wintypes.HANDLE
        k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)

        class _Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class _Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount",
                                                       "OtherOperationCount", "ReadTransferCount",
                                                       "WriteTransferCount", "OtherTransferCount")]

        class _Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _Io), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        job = k32.CreateJobObjectW(None, None)
        if not job:
            raise OSError(ctypes.get_last_error(), "CreateJobObjectW")
        info = _Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise OSError(ctypes.get_last_error(), "SetInformationJobObject")
        if not k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):  # type: ignore[attr-defined]
            raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject")
        return job
    except (OSError, AttributeError, ValueError) as exc:
        log.warning("[SANDBOX] %s runs outside a job object (%s): stopping it may leave what it started running",
                    proc.args[0] if isinstance(proc.args, list) else proc.args, exc)
        return None


def terminate_tree(proc: Optional[subprocess.Popen], timeout: float = 5.0) -> None:
    """Stop a child and everything it started: its job object on Windows, its process group elsewhere
    (bubblewrap's own children die with it)."""
    if proc is None:
        return
    job = getattr(proc, "job", None)
    try:
        if job:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.TerminateJobObject(job, 1)
            k32.CloseHandle(job)
            proc.job = None  # type: ignore[attr-defined]
        elif os.name == "posix" and proc.poll() is None:
            try:
                own_group = os.getpgid(proc.pid) == proc.pid and proc.pid != os.getpgrp()
            except OSError:
                own_group = False
            if own_group:
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
        else:
            proc.terminate()
        proc.wait(timeout=timeout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        try:
            if os.name == "posix" and proc.poll() is None and os.getpgid(proc.pid) == proc.pid:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
            proc.wait(timeout=timeout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            log.warning("[SANDBOX] could not stop %s (pid %s)", proc.args, proc.pid)


def describe(allow_network: bool = False) -> str:
    """One paragraph for a consent screen, matching what will actually be applied."""
    caps = capabilities()
    if not caps["network_isolation"] and not caps["filesystem_isolation"]:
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
           "DEFAULT_RLIMITS", "terminate_tree"]
