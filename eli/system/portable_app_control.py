from __future__ import annotations

import difflib
import os
import re
import shlex
import shutil
import subprocess
import threading
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

log = logging.getLogger(__name__)


@dataclass
class AppCandidate:
    name: str
    command: Optional[list[str]] = None
    desktop_id: Optional[str] = None
    package: Optional[str] = None
    app_id: Optional[str] = None
    source: str = "unknown"


def _system() -> str:
    from eli.utils import platform_compat as _pc

    if _pc.ANDROID:
        return "android"
    if _pc.WINDOWS:
        return "windows"
    if _pc.MACOS:
        return "darwin"
    return "linux"


def _run(args: list[str], timeout: float = 8.0, *, encoding: Optional[str] = None) -> subprocess.CompletedProcess:
    """Run a tool, waiting `timeout` seconds at most. One still running then (a cold PowerShell on a
    slow machine) is ended and taken as failed, in the log, so what asked goes on to its fallback:
    the TimeoutExpired went up through open, close and focus and ended them. `encoding`: what the
    tool writes, when it is not this system's own (a PowerShell made to write UTF-8)."""
    try:
        return subprocess.run(
            args,
            text=True,
            encoding=encoding,
            errors="replace" if encoding else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        log.warning("%s did not finish within %g s and was ended", Path(str(args[0])).name, timeout)
        # 1: the generic failure status, as bt_platform._sh gives for a tool that could not be run
        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"did not finish within {timeout:g} s")


# Launched children we deliberately don't wait for. Dropping the Popen object while its child
# is alive gave "ResourceWarning: subprocess <pid> is still running" on every app launch and left
# the finished child unreaped as a zombie because nobody called wait(). Holding the handle until
# the process exits fixes both.
_LAUNCHED: list = []
_LAUNCH_LOCK = threading.Lock()
# An app launcher is a handful of processes; this cap only bounds a pathological
# loop, and reaping runs first so a normal session never approaches it.
_MAX_TRACKED_LAUNCHES = 64


def _reap_launched() -> int:
    """Drop handles whose child has exited, reaping the zombie in the process.

    poll() collects the exit status, which is the call that lets the kernel
    release the process-table entry. Returns how many are still running.
    """
    with _LAUNCH_LOCK:
        alive = []
        for proc in _LAUNCHED:
            try:
                if proc.poll() is None:
                    alive.append(proc)
            except Exception:
                continue          # handle already invalid; drop it
        _LAUNCHED[:] = alive
        if len(_LAUNCHED) > _MAX_TRACKED_LAUNCHES:
            # Keep the newest; the oldest are long-lived apps (a browser, an
            # editor) that will be reaped when they exit or when ELI does.
            del _LAUNCHED[:-_MAX_TRACKED_LAUNCHES]
        return len(_LAUNCHED)


def _popen(args: list[str]) -> bool:
    try:
        _reap_launched()
        proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        with _LAUNCH_LOCK:
            _LAUNCHED.append(proc)
        return True
    except Exception:
        log.debug("app launch failed: %s", args, exc_info=True)
        return False


def _osa_quote(name: str) -> str:
    """Escape a string for safe embedding inside a double-quoted AppleScript literal.

    `name` here is ultimately `resolve_app()`'s output — a known installed app's
    name, or (when nothing matches) the caller's raw query string verbatim. An LLM-
    routed voice/text command can put arbitrary text in that query; every osascript
    call in this file that interpolates it must go through this first, or a crafted
    name containing a `"` can break out of the string and run arbitrary AppleScript
    (including `do shell script`, i.e. the user's own shell) — command injection, not
    a theoretical concern once the app name is attacker- or prompt-injection-influenced.
    """
    return str(name or "").replace("\\", "\\\\").replace('"', '\\"')


def _result(ok: bool, action: str, text: str, **extra) -> dict:
    out = {"ok": bool(ok), "action": action, "content": text, "response": text}
    if not ok:
        out["error"] = text
    out.update(extra)
    return out


def _clean_exec_field(exec_line: str) -> list[str]:
    cleaned = re.sub(r"\s+%[A-Za-z]", "", exec_line or "").strip()
    if not cleaned:
        return []
    try:
        return shlex.split(cleaned)
    except Exception:
        return cleaned.split()


def _linux_desktop_dirs() -> list[Path]:
    dirs = [Path.home() / ".local/share/applications"]
    for base in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":"):
        if base:
            dirs.append(Path(base) / "applications")
    return dirs


def _iter_linux_apps() -> Iterable[AppCandidate]:
    seen = set()
    for directory in _linux_desktop_dirs():
        if not directory.exists():
            continue
        for path in directory.glob("*.desktop"):
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue

            name = None
            exec_line = None
            hidden = False
            no_display = False

            for line in text.splitlines():
                if line.startswith("Name=") and name is None:
                    name = line.split("=", 1)[1].strip()
                elif line.startswith("Exec=") and exec_line is None:
                    exec_line = line.split("=", 1)[1].strip()
                elif line.startswith("Hidden="):
                    hidden = line.split("=", 1)[1].strip().lower() == "true"
                elif line.startswith("NoDisplay="):
                    no_display = line.split("=", 1)[1].strip().lower() == "true"

            if not name or hidden or no_display:
                continue

            key = name.lower()
            if key in seen:
                continue
            seen.add(key)

            yield AppCandidate(
                name=name,
                command=_clean_exec_field(exec_line or ""),
                desktop_id=path.stem,
                source="linux-desktop",
            )


def _iter_macos_apps() -> Iterable[AppCandidate]:
    for root in (Path("/Applications"), Path.home() / "Applications"):
        if not root.exists():
            continue
        for path in root.glob("*.app"):
            yield AppCandidate(name=path.stem, command=["open", "-a", path.stem], source="macos-app")


_START_MENU = "windows start menu"     # its listing's key in the measured times (wait_bound)


def _iter_windows_apps() -> Iterable[AppCandidate]:
    """The Start menu's apps. Listing them starts a PowerShell, which on a slow machine can take longer
    than the other tools' limit: it is given what wait_bound allows from its own times here."""
    import time as _time
    powershell = shutil.which("powershell") or shutil.which("pwsh")
    if not powershell:
        return
    start = _time.monotonic()
    from eli.utils.platform_compat import POWERSHELL_UTF8
    cp = _run([powershell, "-NoProfile", "-Command",
               POWERSHELL_UTF8 + "Get-StartApps | ForEach-Object { $_.Name + '||' + $_.AppID }"],
              timeout=wait_bound("list", _START_MENU), encoding="utf-8")
    if cp.returncode != 0:
        log.debug("The Start menu's apps were not listed: %s", (cp.stderr or "").strip()[:200])
        return
    _record_timing("list", _START_MENU, _time.monotonic() - start)
    for line in cp.stdout.splitlines():
        if "||" not in line:
            continue
        name, app_id = line.split("||", 1)
        name = name.strip()
        app_id = app_id.strip()
        if name:
            yield AppCandidate(name=name, app_id=app_id, source="windows-startapps")


def _iter_android_apps() -> Iterable[AppCandidate]:
    pm = shutil.which("pm")
    if not pm:
        return
    cp = _run([pm, "list", "packages"])
    for line in cp.stdout.splitlines():
        if line.startswith("package:"):
            package = line.split(":", 1)[1].strip()
            label = package.rsplit(".", 1)[-1].replace("_", " ").replace("-", " ")
            yield AppCandidate(name=label, package=package, source="android-package")


def iter_installed_apps() -> list[AppCandidate]:
    sysname = _system()
    if sysname == "linux":
        return list(_iter_linux_apps())
    if sysname == "darwin":
        return list(_iter_macos_apps())
    if sysname == "windows":
        return list(_iter_windows_apps())
    if sysname == "android":
        return list(_iter_android_apps())
    return []


def resolve_app(query: str) -> AppCandidate:
    raw = str(query or "").strip()
    if not raw:
        return AppCandidate(name="")
    apps = iter_installed_apps()
    if not apps:
        return AppCandidate(name=raw)

    q = raw.lower()
    for app in apps:
        if app.name.lower() == q:
            return app

    contains = [app for app in apps if q in app.name.lower()]
    if contains:
        contains.sort(key=lambda app: len(app.name))
        return contains[0]

    names = [app.name for app in apps]
    close = difflib.get_close_matches(raw, names, n=1, cutoff=0.72)
    if close:
        for app in apps:
            if app.name == close[0]:
                return app

    return AppCandidate(name=raw)


# Desktop-id and name parts that say who made an app or how it is packaged, not which app it is:
# "gnome" from org.gnome.Calculator would find gnome-shell running.
_NOT_THE_APP = frozenset({"desktop", "client", "application", "flatpak", "snap", "gnome", "freedesktop",
                          "github", "mozilla", "google", "microsoft", "apple"})


def _process_needles(target: "AppCandidate") -> list[str]:
    """Words a running copy of this app has in its command line: the binary's name, the desktop
    id's parts, the app name's longer words."""
    words: list[str] = []
    if target.command:
        words.append(os.path.basename(str(target.command[0])))
    if target.desktop_id:
        words += re.split(r"[._\-]+", Path(str(target.desktop_id)).stem)
    words += re.split(r"\W+", str(target.name or ""))
    out: list[str] = []
    for w in words:
        w = w.strip().lower()
        if len(w) >= 4 and w not in _NOT_THE_APP and w not in out:
            out.append(w)
    return out


# Launchers, and tools that name an app in their arguments without being it ("playerctl -p spotify").
_NOT_AN_APP = frozenset({"gtk-launch", "xdg-open", "gio", "flatpak-spawn", "env", "sh", "bash", "playerctl",
                         "grep", "pgrep", "pkill", "dbus-send", "gdbus", "busctl", "xdotool", "wmctrl"})


def _app_running(needles: list[str], *, loose: bool = True) -> bool:
    """A process other than ELI whose command line names the app (loose), or whose name or program
    path does (strict). Before a launch the strict form decides whether the app was already up:
    "settings" is in gsd-xsettings. After it the loose form decides whether it stayed up, so an app
    run by an interpreter (java -jar app.jar) is not reported closed."""
    if not needles:
        return False
    try:
        import psutil
    except Exception:
        return False
    me = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            info = proc.info
            name = str(info.get("name") or "").lower()
            if info["pid"] == me or name in _NOT_AN_APP:
                continue
            argv = [str(a).lower() for a in (info.get("cmdline") or [])]
            if loose:
                found = any(n in " ".join([name] + argv) for n in needles)
            else:
                parts = set(re.split(r"[\\/]+", argv[0] if argv else name)) | {name}
                found = any(n in parts for n in needles)
            if found:
                return True
        except Exception:
            continue
    return False


# ── how long an app takes here ───────────────────────────────────────────────────
# How long each app took on this machine to come up after a launch (its window, or its media-player
# name on the session bus) and to be gone after it was asked to close, kept per app, so a wait is
# measured from what this app has done here rather than a hand-set sleep.
_WAIT_FACTOR = 2.0       # a wait allows twice the slowest time measured: room for a cold start
_FIRST_WAIT_S = 30.0     # the bound for the first launch or close ever timed here, until one is measured
_KEEP_PER_APP = 20       # measurements kept per app and kind: enough to hold its slow ones, and bounded
_POLL_S = 0.25           # how often a wait looks again


def _timings_file() -> Path:
    from eli.core.paths import data_dir
    return Path(data_dir()) / "runtime" / "app_timings.json"


def _timings() -> dict:
    try:
        import json
        data = json.loads(_timings_file().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _record_timing(kind: str, app: str, seconds: float) -> None:
    import json
    data = _timings()
    kept = [float(x) for x in (data.get(kind) or {}).get(app, []) if isinstance(x, (int, float))]
    data.setdefault(kind, {})[app] = (kept + [round(float(seconds), 3)])[-_KEEP_PER_APP:]
    try:
        path = _timings_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError:
        log.debug("app timing not kept", exc_info=True)


def wait_bound(kind: str, app: str) -> float:
    """How long to wait for `app` to come up ("ready") or go ("close"): _WAIT_FACTOR times the
    slowest this app has taken here, else the slowest of any app here, else _FIRST_WAIT_S."""
    measured = _timings().get(kind) or {}
    own = [float(x) for x in measured.get(app, [])]
    every = [float(x) for runs in measured.values() for x in runs]
    slowest = max(own or every or [0.0])
    return _WAIT_FACTOR * slowest if slowest > 0 else _FIRST_WAIT_S


def _timing_key(target: "AppCandidate") -> str:
    return (app_program(target) or str(target.name or "")).strip().lower()


def _ready_signal(target: "AppCandidate", needles: list[str]) -> str:
    """What shows the app is up: "window" when a window of it is mapped, "media player" when it has
    its name on the session bus (MPRIS), "" when neither shows yet."""
    if window_exists(target.name):
        return "window"
    try:
        from eli.integrations.mpris.playerctl_backend import list_players
        players = [str(p).lower() for p in list_players()]
    except Exception:
        players = []
    if any(n in p for p in players for n in needles):
        return "media player"
    return ""


def _await_ready(target: "AppCandidate", needles: list[str], was_running: bool) -> dict:
    """Wait for a launched app to be up, as long as wait_bound says for it. A launch that "worked"
    can still end at once (Spotify from the AppImage died on the bundle's libraries while ELI said
    "Opened app: Spotify"), and one that is still starting is not ready for what comes next ("open
    spotify and play ..." asked a player that was not there yet)."""
    import time as _time
    key = _timing_key(target)
    start = _time.monotonic()
    deadline = start + wait_bound("ready", key)
    seen = was_running
    while True:
        signal = _ready_signal(target, needles)
        if signal:
            waited = _time.monotonic() - start
            if not was_running:
                _record_timing("ready", key, waited)
            return {"ok": True, "ready": True, "ready_by": signal, "ready_after_s": round(waited, 3)}
        if _app_running(needles):
            seen = True
        elif seen and not was_running:
            _time.sleep(1.0)        # a launcher handing over to the app is gone a moment, not for good
            if not _app_running(needles):
                return {"ok": False, "ready": False, "died": True}
        if _time.monotonic() >= deadline:
            break
        _time.sleep(_POLL_S)
    if not (seen or _app_running(needles)):
        return {"ok": False, "ready": False, "died": True}
    return {"ok": True, "ready": False}


def open_app(name: str) -> dict:
    target = resolve_app(name)
    sysname = _system()
    if not target.name:
        return _result(False, "OPEN_APP", "No app name supplied.")

    if sysname == "linux":
        needles = _process_needles(target)
        was_running = _app_running(needles, loose=False)
        launched = False
        launcher = shutil.which("gtk-launch")
        if launcher and target.desktop_id and _popen([launcher, target.desktop_id]):
            launched = True
        elif target.command and shutil.which(target.command[0]) and _popen(target.command):
            launched = True
        else:
            exe = shutil.which(target.name)
            launched = bool(exe and _popen([exe]))
        if launched:
            up = _await_ready(target, needles, was_running)
            if up.get("died"):
                return _result(False, "OPEN_APP",
                               f"{target.name} started but closed straight away, so it isn't open.",
                               resolved=target.__dict__, ready=False)
            if up.get("ready"):
                return _result(True, "OPEN_APP", f"Opened app: {target.name}", resolved=target.__dict__,
                               **{k: up[k] for k in ("ready", "ready_by", "ready_after_s")})
            where = (" (on Wayland ELI cannot see a native window)" if display_server() == "wayland" else "")
            return _result(True, "OPEN_APP",
                           f"Started {target.name}; it is running but its window has not appeared yet{where}.",
                           resolved=target.__dict__, ready=False)

    if sysname == "darwin":
        opener = shutil.which("open")
        if opener and _popen([opener, "-a", target.name]):
            return _result(True, "OPEN_APP", f"Opened app: {target.name}", resolved=target.__dict__)

    if sysname == "windows":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if powershell:
            if target.app_id:
                cmd = f'Start-Process "shell:AppsFolder\\{target.app_id}"'
            else:
                safe = target.name.replace("'", "''")
                cmd = f"Start-Process -FilePath '{safe}'"
            cp = _run([powershell, "-NoProfile", "-Command", cmd])
            if cp.returncode == 0:
                return _result(True, "OPEN_APP", f"Opened app: {target.name}", resolved=target.__dict__)

    if sysname == "android":
        monkey = shutil.which("monkey")
        if monkey and target.package:
            cp = _run([monkey, "-p", target.package, "1"])
            if cp.returncode == 0:
                return _result(True, "OPEN_APP", f"Opened app: {target.name}", resolved=target.__dict__)

    return _result(False, "OPEN_APP", f"Could not open app: {name}", resolved=target.__dict__)


def app_program(target: AppCandidate) -> str:
    """The program an installed app's launcher runs, as its processes are named: gnome-control-center
    for Settings, spotify for the Spotify flatpak (its --command=), firefox for /snap/bin/firefox,
    SystemSettings-style package names for a Windows store app. "" when ELI does not know the app."""
    cmd = [str(c) for c in (target.command or []) if str(c).strip()]
    while cmd and (os.path.basename(cmd[0]) == "env" or "=" in cmd[0]):
        cmd = cmd[1:]  # env VAR=x program ...
    if cmd:
        exe = os.path.basename(cmd[0])
        if exe == "flatpak":
            for arg in cmd:
                if arg.startswith("--command="):
                    return os.path.basename(arg.split("=", 1)[1])
            ids = [a for a in cmd[1:] if not a.startswith("-") and a.count(".") >= 2]
            return ids[0].rsplit(".", 1)[-1].lower() if ids else ""
        if exe in ("open", "gtk-launch", "xdg-open", "sh", "bash"):
            return ""
        return exe
    app_id = str(target.app_id or "")
    if app_id.lower().endswith(".exe"):
        return re.split(r"[\\/]", app_id)[-1]
    if "!" in app_id:  # a store app: Package.Name_publisher!App -> its install folder's name
        return app_id.split("!", 1)[0].split("_", 1)[0]
    return ""


def _posix_program_pattern(program: str) -> str:
    """pgrep -f pattern for a process whose program is `program` (path or not), and nothing that merely
    mentions it: "settings" matched gsd-xsettings, and its own launcher matched "playerctl -p spotify".
    POSIX classes, so GNU and BSD pgrep read it the same."""
    esc = re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", program)
    return rf"^([^[:space:]]*/)?{esc}([[:space:]]|$)"


def _close_by_program(target: AppCandidate) -> Optional[dict]:
    """End the app by a signal to the program its launcher runs, verified by the process guard and
    reported done only once its processes are gone. Only for a forced close: a signal skips the
    app's own "save your changes?". None when the program is unknown or nothing of it is running."""
    program = app_program(target)
    if not program:
        return None
    from eli.system.process_guard import safe_pkill
    sysname = _system()
    if sysname == "windows":
        if program.lower().endswith(".exe"):
            res = safe_pkill(program, full_cmdline=False)
        else:  # a store app's package name is in its install path
            res = safe_pkill(program, full_cmdline=True)
    elif sysname in ("linux", "darwin"):
        res = safe_pkill(_posix_program_pattern(program), full_cmdline=True)
    else:
        return None
    if res.get("ok"):
        return _result(True, "CLOSE_APP", f"Force-closed {target.name} ({res.get('killed')} process(es) of {program}).",
                       resolved=target.__dict__, kill_plan=res.get("plan"))
    if "no ordinary application matches" in str(res.get("reason") or "") or not (res.get("plan") or {}).get("pids"):
        return None
    return _result(False, "CLOSE_APP", f"Could not close {target.name}: {res.get('reason')}",
                   resolved=target.__dict__, kill_plan=res.get("plan"))


def _ask_linux_app_to_close(target: AppCandidate, needles: list[str]) -> str:
    """Ask the app itself to close, the way its own close button or Quit would, so it can ask about
    unsaved work: its window through the window manager (X11/XWayland), a Wayland compositor's tool,
    the app's own quit action (GApplication, which native GNOME apps on Wayland have), or its media
    player's Quit (MPRIS). What was asked, or "" when no way reached it."""
    q = target.name.lower()
    wmctrl = shutil.which("wmctrl")
    if wmctrl:
        for line in _run([wmctrl, "-lx"]).stdout.splitlines():
            if q in line.lower() and _run([wmctrl, "-i", "-c", line.split(None, 1)[0]]).returncode == 0:
                return "its window"
    for tool in _wayland_window_tools():
        if tool == "wlrctl" and _run([tool, "toplevel", "close", target.name]).returncode == 0:
            return "its window"
        if tool == "kdotool":
            ids = [x.strip() for x in _run([tool, "search", "--class", target.name]).stdout.splitlines() if x.strip()]
            if ids and _run([tool, "windowclose", ids[0]]).returncode == 0:
                return "its window"
    # Only an app that is running: asking a D-Bus-activatable app that is not would start it.
    if not _app_running(needles, loose=False):
        return ""
    app_id = Path(str(target.desktop_id or "")).name
    app_id = app_id[:-len(".desktop")] if app_id.endswith(".desktop") else app_id
    gapplication = shutil.which("gapplication")
    if gapplication and app_id.count(".") >= 2 and _run([gapplication, "action", app_id, "quit"]).returncode == 0:
        return "the app to quit"
    dbus_send = shutil.which("dbus-send")
    if dbus_send:
        try:
            from eli.integrations.mpris.playerctl_backend import list_players
            players = [str(p) for p in list_players()]
        except Exception:
            players = []
        for player in players:
            if any(n in player.lower() for n in needles) and _run(
                    [dbus_send, "--session", "--type=method_call", f"--dest=org.mpris.MediaPlayer2.{player}",
                     "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Quit"]).returncode == 0:
                return "its media player to quit"
    return ""


def _still_running(procs: list) -> list:
    """The processes of `procs` (psutil.Process) still running: the same process, not a new one that
    was given its id since (is_running compares the start time too)."""
    out = []
    for p in procs:
        try:
            if p.is_running():
                out.append(p)
        except Exception:
            log.debug("process %s not checked", getattr(p, "pid", "?"), exc_info=True)
    return out


def _closed_once_gone(target: AppCandidate, needles: list[str], how: str, *, pids: Optional[list] = None) -> dict:
    """After the app was asked to close: Closed once its processes are gone, within wait_bound for
    it; otherwise said as it is. It may be asking whether to save, so nothing else may end it then.
    `pids`: the processes that were asked (Windows), followed by id rather than found by name."""
    import time as _time
    procs = None
    if pids is not None:
        import psutil
        procs = []
        for pid in pids:
            try:
                procs.append(psutil.Process(pid))
            except psutil.NoSuchProcess:
                continue                    # gone already
    open_now = ((lambda: _app_running(needles, loose=False)) if procs is None
                else (lambda: bool(_still_running(procs))))
    key = _timing_key(target)
    start = _time.monotonic()
    deadline = start + wait_bound("close", key)
    while open_now():
        if _time.monotonic() >= deadline:
            left = len(_still_running(procs)) if procs is not None else None
            part = (f" {len(pids) - left} of its {len(pids)} windows closed, and" if left is not None
                    and left < len(pids) else "")
            return _result(False, "CLOSE_APP",
                           f"Asked {target.name} to close ({how});{part} it is still open, and may be asking "
                           f"whether to save. Say 'force close {target.name}' to end it anyway.",
                           resolved=target.__dict__, asked_to_close=True, handled=True,
                           **({"still_open": left} if left is not None else {}))
        _time.sleep(_POLL_S)
    _record_timing("close", key, _time.monotonic() - start)
    return _result(True, "CLOSE_APP", f"Closed {target.name}.", resolved=target.__dict__,
                   **({"closed": len(pids)} if pids is not None else {}))


def windows_close_script(name: str) -> str:
    """PowerShell that asks each window whose title or program names `name` to close, as its close
    button would (CloseMainWindow: the app may ask "save your changes?"), and writes the process ids
    of those that took the message; exit 2 when none did. Public for the CI parse check."""
    safe = str(name).replace("'", "''")
    return ("$q='" + safe + "'; $asked = Get-Process | Where-Object { $_.MainWindowTitle -like \"*$q*\" "
            "-or $_.ProcessName -like \"*$q*\" } | Where-Object { $_.CloseMainWindow() } | "
            "ForEach-Object { $_.Id }; if ($asked) { $asked } else { exit 2 }")


def close_app(name: str, force: bool = False) -> dict:
    """Close an app: ask it to close (its window, its own quit), and report it closed once its
    processes are gone. Ending it by a signal skips the app's own "save your changes?", so that is
    done only with `force`. On every OS; the word the user said is the last resort, in the executor."""
    target = resolve_app(name)
    sysname = _system()
    if not target.name:
        return _result(False, "CLOSE_APP", "No app name supplied.")

    if sysname == "linux":
        needles = _process_needles(target)
        how = _ask_linux_app_to_close(target, needles)
        if how:
            return _closed_once_gone(target, needles, how)
        by_program = _close_by_program(target) if force else None
        if by_program is not None:
            return by_program
        if force:
            # `pkill -f` matches every process's full command line as a regex, so a short target signals
            # unrelated infrastructure (a "file" target matches `dbus-daemon --session ... --nopidfile` and
            # ends the login session). The guard dry-runs the pattern and signals only processes verified as
            # ordinary apps. The old code also treated pkill's "nothing matched" status as success, so a
            # no-op reported a force-close that never happened.
            from eli.system.process_guard import safe_pkill

            res = safe_pkill(target.name, full_cmdline=True)
            if res.get("ok"):
                return _result(True, "CLOSE_APP",
                               f"Force-closed {target.name} ({res.get('killed')} process(es)).",
                               resolved=target.__dict__, kill_plan=res.get("plan"))
            return _result(False, "CLOSE_APP",
                           f"Did not force-close {target.name}: {res.get('reason')}",
                           resolved=target.__dict__, kill_plan=res.get("plan"))

    if sysname == "darwin":
        osascript = shutil.which("osascript")
        if osascript:
            # "is running" first: telling an app that is not running anything starts it
            app = _osa_quote(target.name)
            cp = _run([osascript, "-e", f'if application "{app}" is running then tell application "{app}" to quit',
                       "-e", f'return application "{app}" is running'])
            if cp.returncode == 0 and cp.stdout.strip().lower() == "false":
                return _result(True, "CLOSE_APP", f"Closed app: {target.name}", resolved=target.__dict__)

    if sysname == "windows":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if powershell:
            cp = _run([powershell, "-NoProfile", "-Command", windows_close_script(target.name)])
            pids = [int(x) for x in cp.stdout.split() if x.isdigit()]
            if cp.returncode == 0 and pids:
                return _closed_once_gone(target, [], "its window", pids=pids)

    if sysname == "android":
        am = shutil.which("am")
        if am and target.package:
            cp = _run([am, "force-stop", target.package])
            if cp.returncode == 0:
                return _result(True, "CLOSE_APP", f"Closed app: {target.name}", resolved=target.__dict__)

    if force:
        by_program = _close_by_program(target)
        if by_program is not None:
            return by_program
    elif sysname in ("linux", "darwin", "windows") and (_app_running(_process_needles(target), loose=False)
                                                         or _program_running(target)):
        return needs_force(target.name, resolved=target.__dict__)
    return _result(False, "CLOSE_APP", f"Could not close app/window: {name}", resolved=target.__dict__)


def _close_front_tab() -> bool:
    """The browser's own close-tab key, sent to the window in front (Ctrl+W, Cmd+W on macOS)."""
    sysname = _system()
    if sysname == "linux":
        return _xdotool_key("ctrl+w")
    if sysname == "windows":
        return _windows_send_keys("^w")
    if sysname == "darwin":
        return _macos_keystroke("^w")
    return False


def close_tab(site: str) -> dict:
    """Close the browser tab showing `site`: its window brought to the front (by the title, which a
    browser sets to the tab shown), checked to be in front, then the browser's own close-tab key, and
    reported closed only once no window shows it. Never the browser's window or a signal to the
    browser: a site is a tab, and closing the window or ending the process took every other tab with
    it. A tab that is not the one shown in its window cannot be reached by title, and is said so."""
    site = str(site or "").strip()
    if not site:
        return _result(False, "CLOSE_APP", "No site named to close.")
    focus_app(site)
    if not active_window_matches(site):
        return _result(False, "CLOSE_APP",
                       f"{site} is a browser tab, and no browser window showing it could be brought to the "
                       f"front, so nothing was closed. Bring its tab to the front and ask again.",
                       site=site, tab=True, handled=True)
    if not _close_front_tab():
        return _result(False, "CLOSE_APP", f"Could not send the browser its close-tab key for {site}.",
                       site=site, tab=True, handled=True)
    import time as _time
    deadline = _time.monotonic() + wait_bound("close", f"tab:{site.lower()}")
    start = _time.monotonic()
    while active_window_matches(site):
        if _time.monotonic() >= deadline:
            return _result(False, "CLOSE_APP",
                           f"Sent the browser its close-tab key, but a window still shows {site}.",
                           site=site, tab=True, handled=True)
        _time.sleep(_POLL_S)
    _record_timing("close", f"tab:{site.lower()}", _time.monotonic() - start)
    return _result(True, "CLOSE_APP", f"Closed the {site} tab.", site=site, tab=True)


def needs_force(name: str, **extra) -> dict:
    """The answer for an app that is running where only a signal would end it: nothing is signalled,
    because a signal skips the app's own "save your changes?". The user can say to force it."""
    return _result(False, "CLOSE_APP",
                   f"{name} is running, but no window or quit command of it could be reached here, "
                   f"and ending it by a signal could lose unsaved work. Say 'force close {name}' "
                   f"to end it anyway.", needs_force=True, handled=True, **extra)


def _program_running(target: AppCandidate) -> bool:
    """Whether the program the app's launcher runs has a process (the dry run of a close, no signal)."""
    program = app_program(target)
    if not program:
        return False
    try:
        from eli.system.process_guard import check_kill_pattern
        return bool(check_kill_pattern(_posix_program_pattern(program), full_cmdline=True).pids)
    except Exception:
        return False


def minimize_app(name: str) -> dict:
    target = resolve_app(name)
    sysname = _system()
    if not target.name:
        return _result(False, "MINIMIZE_APP", "No app name supplied.")

    if sysname == "linux":
        # Found by class as well as title: Spotify's title is the song playing, so a title search
        # for "spotify" found nothing. Minimised through the window manager (xdotool iconifies it):
        # wmctrl's "hidden" state is not one a program may set, and GNOME ignores it.
        ids: list = []
        wmctrl = shutil.which("wmctrl")
        if wmctrl:
            q = target.name.lower()
            ids = [line.split(None, 1)[0] for line in _run([wmctrl, "-lx"]).stdout.splitlines() if q in line.lower()]
        for tool in [t for t in ("xdotool", *_wayland_window_tools()) if shutil.which(t)]:
            if tool == "wlrctl":
                if _run([tool, "toplevel", "minimize", target.name]).returncode == 0:
                    return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)
                continue
            found = [str(int(i, 16)) for i in ids] if tool == "xdotool" else []
            for flag in ("--class", "--name"):
                if found:
                    break
                found = [x.strip() for x in _run([tool, "search", "--onlyvisible", flag, target.name]).stdout.splitlines()
                         if x.strip()]
            if found and _run([tool, "windowminimize", found[0]]).returncode == 0:
                return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)

        if display_server() == "wayland":
            return _result(False, "MINIMIZE_APP", _wayland_window_advice(f"minimise {target.name}"),
                           resolved=target.__dict__, display_server="wayland")

    if sysname == "darwin":
        osascript = shutil.which("osascript")
        if osascript:
            script = f'tell application "System Events" to set miniaturized of windows of process "{_osa_quote(target.name)}" to true'
            cp = _run([osascript, "-e", script])
            if cp.returncode == 0:
                return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)

    if sysname == "windows":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if powershell:
            safe = target.name.replace("'", "''")
            cmd = (
                "$sig='[DllImport(\"user32.dll\")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);'; "
                "Add-Type -MemberDefinition $sig -Name Win32ShowWindowAsync -Namespace Win32; "
                "$q='" + safe + "'; "
                "$p=Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and ($_.MainWindowTitle -like \"*$q*\" -or $_.ProcessName -like \"*$q*\") } | Select-Object -First 1; "
                "if($p){ [Win32.Win32ShowWindowAsync]::ShowWindowAsync($p.MainWindowHandle, 6) | Out-Null; exit 0 } else { exit 2 }"
            )
            cp = _run([powershell, "-NoProfile", "-Command", cmd])
            if cp.returncode == 0:
                return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)

    if sysname == "android":
        input_bin = shutil.which("input")
        if input_bin and _run([input_bin, "keyevent", "KEYCODE_HOME"]).returncode == 0:
            return _result(True, "MINIMIZE_APP", "Sent current Android app to background/home.", resolved=target.__dict__)

    return _result(False, "MINIMIZE_APP", f"Could not minimize app/window: {name}", resolved=target.__dict__)


def display_server() -> str:
    """"wayland", "x11", or "" when neither can be determined.

    Window control on Linux is not one problem but two. wmctrl and xdotool
    speak the X11 protocol: under Wayland they see only XWayland clients, so a
    native Wayland window is invisible to them and every command silently does
    nothing. Reporting that honestly is worth more than a generic failure.
    """
    if _system() != "linux":
        return ""
    sess = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    if sess in {"wayland", "x11"}:
        return sess
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return ""


def _wayland_window_tools() -> list[str]:
    """Compositor-specific window tools that do work under Wayland."""
    return [t for t in ("kdotool", "wlrctl") if shutil.which(t)]


def _wayland_window_advice(what: str) -> str:
    """Explain the limitation instead of returning a bare failure."""
    tools = _wayland_window_tools()
    if tools:
        return (f"Could not {what} — this is a Wayland session and neither "
                f"{'/'.join(tools)} nor XWayland could reach that window.")
    if "gnome" in (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower():
        return (f"Could not {what}: on GNOME with Wayland, another program can only reach windows that "
                f"run through XWayland, and this one is a native Wayland window. GNOME offers no way for "
                f"a program to control it; logging in on GNOME on Xorg gives ELI full window control.")
    return (
        f"Could not {what}: this is a Wayland session, where wmctrl and xdotool "
        f"can only see XWayland windows, not native Wayland ones. Wayland has no "
        f"general window-control protocol by design. On KDE, installing kdotool "
        f"gives ELI window control; on wlroots compositors, wlrctl does. "
        f"Logging in on X11 restores full window control everywhere."
    )


# Phrases that mean "the window I am looking at", not a window called "it". Shared so the executor
# branch and the dispatch middleware can't disagree about what counts as a named target (they once
# did, giving "maximise" two notions of a bare request).
BARE_WINDOW_TARGETS = frozenset({
    "", "it", "this", "that", "current", "active", "window", "screen",
    "current window", "this window", "that window", "active window",
    "the current window", "the active window", "the window",
    "current one", "this one",
})


def maximize_app(name: str) -> dict:
    """Maximise a *named* window, on every platform.

    This exists because the executor's MAXIMISE_WINDOW branch had no target
    handling at all: it ran `wmctrl -r :ACTIVE: -b add,maximized_*`
    unconditionally, so "maximise prime video" maximised whatever window
    happened to be focused — the router extracted the window name correctly
    and the executor discarded it. Mirrors minimize_app so the two halves of
    window control behave the same way.

    Returns ok=False when the named window cannot be found. Callers must NOT
    fall back to the active window: silently acting on a different window than
    the one the user named is the defect this function was written to remove.
    """
    target = resolve_app(name)
    sysname = _system()
    if not target.name:
        return _result(False, "MAXIMIZE_APP", "No app name supplied.")

    if sysname == "linux":
        wmctrl = shutil.which("wmctrl")
        if wmctrl:
            cp = _run([wmctrl, "-lx"])
            q = target.name.lower()
            for line in cp.stdout.splitlines():
                if q in line.lower():
                    win_id = line.split(None, 1)[0]
                    # Raise it before resizing — maximising a window that stays
                    # behind another one looks like nothing happened.
                    _run([wmctrl, "-i", "-a", win_id])
                    rc = _run([wmctrl, "-i", "-r", win_id, "-b",
                               "add,maximized_vert,maximized_horz"]).returncode
                    if rc == 0:
                        return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

        # kdotool mirrors xdotool's CLI but drives KWin, so it reaches native
        # Wayland windows on KDE. Try whichever of the two is present.
        for tool in [t for t in ("xdotool", *_wayland_window_tools()) if shutil.which(t)]:
            if tool == "wlrctl":
                if _run([tool, "toplevel", "maximize", target.name]).returncode == 0:
                    return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)
                continue
            cp = _run([tool, "search", "--name", target.name])
            ids = [x.strip() for x in cp.stdout.splitlines() if x.strip()]
            if ids:
                _run([tool, "windowactivate", ids[0]])
                if _run([tool, "windowsize", ids[0], "100%", "100%"]).returncode == 0:
                    return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

        if display_server() == "wayland":
            return _result(False, "MAXIMIZE_APP",
                           _wayland_window_advice(f"maximise {target.name}"),
                           resolved=target.__dict__, display_server="wayland")

    if sysname == "darwin":
        osascript = shutil.which("osascript")
        if osascript:
            script = (
                f'tell application "System Events" to tell process "{_osa_quote(target.name)}" to '
                f'click (first button whose subrole is "AXZoomButton") of window 1'
            )
            cp = _run([osascript, "-e", script])
            if cp.returncode == 0:
                return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

    if sysname == "windows":
        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if powershell:
            safe = target.name.replace("'", "''")
            cmd = (
                "$sig='[DllImport(\"user32.dll\")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);'; "
                "Add-Type -MemberDefinition $sig -Name Win32ShowWindowMax -Namespace Win32; "
                "$q='" + safe + "'; "
                "$p=Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and ($_.MainWindowTitle -like \"*$q*\" -or $_.ProcessName -like \"*$q*\") } | Select-Object -First 1; "
                # 3 = SW_MAXIMIZE (minimize_app uses 6 = SW_MINIMIZE)
                "if($p){ [Win32.Win32ShowWindowMax]::ShowWindowAsync($p.MainWindowHandle, 3) | Out-Null; exit 0 } else { exit 2 }"
            )
            cp = _run([powershell, "-NoProfile", "-Command", cmd])
            if cp.returncode == 0:
                return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

    if sysname == "android":
        return _result(False, "MAXIMIZE_APP", "Android apps are always full-screen; nothing to maximise.",
                       resolved=target.__dict__)

    return _result(False, "MAXIMIZE_APP", f"Could not find a window for: {name}", resolved=target.__dict__)


def _linux_only(action: str, detail: str) -> dict:
    return _result(
        False,
        action,
        f"{detail} (Linux desktop window tools required on this platform).",
        platform=_system(),
    )


def _xdotool_key(keys: str) -> bool:
    xdotool = shutil.which("xdotool")
    return bool(xdotool and _run([xdotool, "key", keys]).returncode == 0)

def _windows_shell(method: str) -> bool:
    """One of Windows' own window commands on the shell (Shell.Application): MinimizeAll,
    UndoMinimizeALL, TileVertically, TileHorizontally, CascadeWindows."""
    ps = shutil.which("powershell") or shutil.which("pwsh")
    return bool(ps and _run([ps, "-NoProfile", "-Command",
                             f"(New-Object -ComObject Shell.Application).{method}()"]).returncode == 0)


def _windows_send_keys(keys: str) -> bool:
    ps = shutil.which("powershell") or shutil.which("pwsh")
    if not ps:
        return False
    safe = keys.replace("'", "''")
    cmd = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        f"[System.Windows.Forms.SendKeys]::SendWait('{safe}')"
    )
    return _run([ps, "-NoProfile", "-Command", cmd]).returncode == 0


def _macos_keystroke(keys: str) -> bool:
    osascript = shutil.which("osascript")
    if not osascript:
        return False
    # macOS's own keys: ⌘Tab switches apps, ⌃←/⌃→ switch Spaces. Previously this sent ⌥Tab for the
    # next window, ⌘↑ to maximise (Finder: up a folder) and ⌘D to show the desktop (Finder: duplicate
    # the selected files); those two are now done without keys (_macos_script).
    mapping = {
        "%{TAB}": 'tell application "System Events" to keystroke tab using {command down}',
        "%+{TAB}": 'tell application "System Events" to keystroke tab using {command down, shift down}',
        "^{Left}": 'tell application "System Events" to key code 123 using {control down}',
        "^{Right}": 'tell application "System Events" to key code 124 using {control down}',
        "^w": 'tell application "System Events" to keystroke "w" using {command down}',   # close the tab
    }
    script = mapping.get(keys)
    if not script:
        return False
    return _run([osascript, "-e", script]).returncode == 0


# Window commands macOS has no key for, done through System Events (Accessibility permission)
_MACOS_SCRIPTS = {
    # show the desktop: hide every app
    "minimise_all": 'tell application "System Events" to set visible of (every process whose visible is true '
                    'and background only is false) to false',
    "restore": ('tell application "System Events"\n'
                ' set visible of (every process whose background only is false) to true\n'
                ' repeat with p in (every process whose background only is false)\n'
                '  try\n   set value of attribute "AXMinimized" of every window of p to false\n  end try\n'
                ' end repeat\nend tell'),
    "maximise_front": ('tell application "System Events" to tell (first process whose frontmost is true) to '
                       'click (first button whose subrole is "AXZoomButton") of window 1'),
    "tile": ('tell application "Finder" to set b to bounds of window of desktop\n'
             'set sw to item 3 of b\nset sh to (item 4 of b) - 25\n'
             'tell application "System Events"\n set wins to {}\n'
             ' repeat with p in (every process whose visible is true and background only is false)\n'
             '  try\n   if (count of windows of p) > 0 then set end of wins to window 1 of p\n  end try\n'
             ' end repeat\n set n to count of wins\n if n = 0 then return 0\n'
             ' set cols to 2\n if n > 4 then set cols to 3\n if n = 1 then set cols to 1\n'
             ' set rows to (n + cols - 1) div cols\n set cw to sw div cols\n set rh to sh div rows\n'
             ' repeat with i from 1 to n\n  set w to item i of wins\n'
             '  set r to (i - 1) div cols\n  set c to (i - 1) mod cols\n'
             '  try\n   set position of w to {c * cw, 25 + r * rh}\n   set size of w to {cw, rh}\n  end try\n'
             ' end repeat\n return n\nend tell'),
}


def _macos_script(name: str) -> subprocess.CompletedProcess | None:
    osascript = shutil.which("osascript")
    return _run([osascript, "-e", _MACOS_SCRIPTS[name]]) if osascript else None


def focus_app(name: str) -> dict:
    target = resolve_app(name)
    if not target.name:
        return _result(False, "FOCUS_APP", "No app name supplied.")
    sysname = _system()
    if sysname == "linux":
        wmctrl = shutil.which("wmctrl")
        if wmctrl:
            # -x matches WM_CLASS, which stays e.g. "Spotify" for the life of the
            # process — plain `wmctrl -a` matches window TITLE, which media
            # players like Spotify rewrite to the loaded track ("Artist - Song")
            # the moment anything plays, breaking title-based lookup from then on.
            if _run([wmctrl, "-x", "-a", target.name]).returncode == 0:
                return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
            if _run([wmctrl, "-a", target.name]).returncode == 0:
                return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
        xdotool = shutil.which("xdotool")
        if xdotool:
            cp = _run([xdotool, "search", "--class", target.name])
            ids = [x.strip() for x in cp.stdout.splitlines() if x.strip()]
            if not ids:
                cp = _run([xdotool, "search", "--name", target.name])
                ids = [x.strip() for x in cp.stdout.splitlines() if x.strip()]
            if ids and _run([xdotool, "windowactivate", ids[0]]).returncode == 0:
                return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
    if sysname == "darwin":
        osascript = shutil.which("osascript")
        if osascript and _run([osascript, "-e", f'tell application "{_osa_quote(target.name)}" to activate']).returncode == 0:
            return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
    if sysname == "windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            safe = target.name.replace("'", "''")
            cmd = (
                "$sig='[DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr hWnd);'; "
                "Add-Type -MemberDefinition $sig -Name Win32FG -Namespace Win32; "
                f"$q='{safe}'; "
                "$p=Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and ($_.MainWindowTitle -like \"*$q*\" -or $_.ProcessName -like \"*$q*\") } | Select-Object -First 1; "
                "if($p){ [Win32.Win32FG]::SetForegroundWindow($p.MainWindowHandle) | Out-Null; exit 0 } else { exit 2 }"
            )
            if _run([ps, "-NoProfile", "-Command", cmd]).returncode == 0:
                return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
    return _result(False, "FOCUS_APP", f"Could not focus {name}.", resolved=target.__dict__)


def active_window_matches(name: str) -> bool:
    """Confirm the window that actually has input focus right now names `name`.

    focus_app()'s own return value only means the OS call to raise/activate a
    window reported success — on some window managers that still doesn't mean
    the window ended up with real input focus. Anything that is about to send
    keystrokes blindly (typing a search query, a key combo) must verify this
    first and refuse to type otherwise — the alternative is keystrokes landing
    in whatever window the user was last using, invisibly, not a visible error.
    """
    needle = str(name or "").strip().lower()
    if not needle:
        return False
    sysname = _system()
    if sysname == "linux":
        xdotool = shutil.which("xdotool")
        if xdotool:
            # WM_CLASS first — it stays e.g. "Spotify" for the app's whole
            # lifetime. Window TITLE is a weaker fallback: media players rewrite
            # it to the loaded track ("Artist - Song") once anything plays, so
            # title-only matching false-negatives on exactly the apps (media
            # players) this check exists to verify.
            cp = _run([xdotool, "getactivewindow", "getwindowclassname"])
            if cp.returncode == 0 and needle in cp.stdout.strip().lower():
                return True
            cp = _run([xdotool, "getactivewindow", "getwindowname"])
            return cp.returncode == 0 and needle in cp.stdout.strip().lower()
        return False
    if sysname == "darwin":
        osascript = shutil.which("osascript")
        if osascript:
            cp = _run([osascript, "-e",
                       'tell application "System Events" to name of first '
                       'application process whose frontmost is true'])
            return cp.returncode == 0 and needle in cp.stdout.strip().lower()
        return False
    if sysname == "windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            cmd = (
                "Add-Type @'\nusing System;\nusing System.Runtime.InteropServices;\n"
                "public class W32F { [DllImport(\"user32.dll\")] public static extern "
                "IntPtr GetForegroundWindow(); [DllImport(\"user32.dll\")] public static "
                "extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid); }\n'@; "
                "$h=[W32F]::GetForegroundWindow(); $procId=0; "
                "[W32F]::GetWindowThreadProcessId($h, [ref]$procId) | Out-Null; "
                "(Get-Process -Id $procId).ProcessName"
            )
            cp = _run([ps, "-NoProfile", "-Command", cmd])
            return cp.returncode == 0 and needle in cp.stdout.strip().lower()
        return False
    return False


def window_exists(name: str) -> bool:
    """True when a window matching `name` exists at all — not necessarily
    focused, just mapped. A launched process can run for several seconds
    (Electron apps especially) before its window actually appears; calling
    focus_app()/active_window_matches() during that gap finds nothing to
    focus and looks identical to the app having failed to launch at all.
    Poll this first so "give it a moment" waits for the right thing.
    """
    target = resolve_app(name)
    needle = (target.name or str(name or "")).strip().lower()
    if not needle:
        return False
    sysname = _system()
    if sysname == "linux":
        xdotool = shutil.which("xdotool")
        if xdotool:
            cp = _run([xdotool, "search", "--class", needle])
            if any(x.strip() for x in cp.stdout.splitlines()):
                return True
            cp = _run([xdotool, "search", "--name", needle])
            return any(x.strip() for x in cp.stdout.splitlines())
        wmctrl = shutil.which("wmctrl")
        if wmctrl:
            cp = _run([wmctrl, "-l"])
            return needle in cp.stdout.lower()
        return False
    if sysname == "darwin":
        osascript = shutil.which("osascript")
        if osascript:
            cp = _run([osascript, "-e",
                       f'tell application "System Events" to (exists process "{_osa_quote(target.name)}")'])
            return cp.returncode == 0 and cp.stdout.strip().lower() == "true"
        return False
    if sysname == "windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            safe = needle.replace("'", "''")
            cmd = (
                f"$q='{safe}'; (Get-Process | Where-Object {{ $_.MainWindowHandle -ne 0 -and "
                "($_.MainWindowTitle -like \"*$q*\" -or $_.ProcessName -like \"*$q*\") } | "
                "Measure-Object).Count -gt 0"
            )
            cp = _run([ps, "-NoProfile", "-Command", cmd])
            return cp.returncode == 0 and cp.stdout.strip().lower() == "true"
        return False
    return False


def tile_windows() -> dict:
    sysname = _system()
    if sysname == "windows":
        if _windows_shell("TileVertically"):
            return _result(True, "TILE_WINDOWS", "Tiled the open windows side by side.")
        return _result(False, "TILE_WINDOWS", "Windows did not tile the open windows.")
    if sysname == "darwin":
        cp = _macos_script("tile")
        if cp is not None and cp.returncode == 0:
            n = int(cp.stdout.strip() or 0) if cp.stdout.strip().isdigit() else 0
            if n:
                return _result(True, "TILE_WINDOWS", f"Tiled {n} window{'s' if n != 1 else ''}.", count=n)
            return _result(False, "TILE_WINDOWS", "No visible windows to tile.")
        return _result(False, "TILE_WINDOWS", "macOS did not let ELI move the windows: allow ELI under "
                       "System Settings → Privacy & Security → Accessibility.")
    if sysname != "linux":
        return _linux_only("TILE_WINDOWS", "Window tiling")
    if display_server() == "wayland" and not shutil.which("wmctrl"):
        return _result(False, "TILE_WINDOWS", _wayland_window_advice("tile the windows"), display_server="wayland")
    wmctrl = shutil.which("wmctrl")
    if not wmctrl:
        return _result(False, "TILE_WINDOWS", "wmctrl not installed; cannot tile windows.")
    try:
        listing = _run([wmctrl, "-l"])
        window_ids = [line.split()[0] for line in (listing.stdout or "").splitlines() if line.strip()]
        count = len(window_ids)
        if count == 0:
            return _result(False, "TILE_WINDOWS", "No visible windows to tile.")
        geom = ""
        xdpy = shutil.which("xdpyinfo")
        if xdpy:
            geom = _run([xdpy]).stdout
        m = re.search(r"dimensions:\s*(\d+)x(\d+)", geom or "")
        sw, sh = (int(m.group(1)), int(m.group(2))) if m else (1920, 1080)
        cols = 2 if count <= 4 else 3
        rows = (count + cols - 1) // cols
        cw, rh = sw // cols, sh // rows
        for i, wid in enumerate(window_ids):
            row, col = divmod(i, cols)
            x, y = col * cw, row * rh
            _run([wmctrl, "-i", "-r", wid, "-b", "remove,maximized_vert,maximized_horz"])
            _run([wmctrl, "-i", "-r", wid, "-e", f"0,{x},{y},{cw},{rh}"])
        msg = f"Tiled {count} window{'s' if count != 1 else ''} into a {cols}×{rows} grid."
        return _result(True, "TILE_WINDOWS", msg, count=count, grid=[cols, rows])
    except Exception as e:
        return _result(False, "TILE_WINDOWS", str(e))


def minimise_all() -> dict:
    sysname = _system()
    if sysname == "linux":
        wmctrl = shutil.which("wmctrl")
        if wmctrl and _run([wmctrl, "-k", "on"]).returncode == 0:
            return _result(True, "MINIMISE_ALL", "Showed desktop.")
        if _xdotool_key("super+d"):
            return _result(True, "MINIMISE_ALL", "Triggered show-desktop shortcut.")
        return _result(False, "MINIMISE_ALL", "wmctrl or xdotool required to minimise all windows.")
    if sysname == "windows" and _windows_shell("MinimizeAll"):
        return _result(True, "MINIMISE_ALL", "Showed desktop.")
    if sysname == "darwin":
        cp = _macos_script("minimise_all")
        if cp is not None and cp.returncode == 0:
            return _result(True, "MINIMISE_ALL", "Showed desktop.")
    return _linux_only("MINIMISE_ALL", "Show desktop / minimise all")


def restore_windows() -> dict:
    sysname = _system()
    if sysname == "linux":
        wmctrl = shutil.which("wmctrl")
        if wmctrl and _run([wmctrl, "-k", "off"]).returncode == 0:
            return _result(True, "RESTORE_WINDOWS", "Restored windows.")
        return _result(False, "RESTORE_WINDOWS", "wmctrl required to restore windows.")
    if sysname == "windows" and _windows_shell("UndoMinimizeALL"):
        return _result(True, "RESTORE_WINDOWS", "Restored windows.")
    if sysname == "darwin":
        cp = _macos_script("restore")
        if cp is not None and cp.returncode == 0:
            return _result(True, "RESTORE_WINDOWS", "Restored windows.")
    return _linux_only("RESTORE_WINDOWS", "Restore minimised windows")


def maximise_active_window() -> dict:
    sysname = _system()
    if sysname == "linux":
        wmctrl = shutil.which("wmctrl")
        if wmctrl and _run([wmctrl, "-r", ":ACTIVE:", "-b", "add,maximized_vert,maximized_horz"]).returncode == 0:
            return _result(True, "MAXIMISE_WINDOW", "Maximised current window.")
        if _xdotool_key("super+Up"):
            return _result(True, "MAXIMISE_WINDOW", "Triggered maximise shortcut.")
        return _result(False, "MAXIMISE_WINDOW", "wmctrl or xdotool required to maximise.")
    if sysname == "windows":
        ps = shutil.which("powershell") or shutil.which("pwsh")
        if ps:
            cmd = (
                "$sig='[DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow(); "
                "[DllImport(\"user32.dll\")] public static extern bool ShowWindowAsync(IntPtr hWnd, int nCmdShow);'; "
                "Add-Type -MemberDefinition $sig -Name Win32Max -Namespace Win32; "
                "$h=[Win32.Win32Max]::GetForegroundWindow(); "
                "if($h -ne [IntPtr]::Zero){ [Win32.Win32Max]::ShowWindowAsync($h, 3) | Out-Null; exit 0 } else { exit 2 }"
            )
            if _run([ps, "-NoProfile", "-Command", cmd]).returncode == 0:
                return _result(True, "MAXIMISE_WINDOW", "Maximised current window.")
    if sysname == "darwin":
        cp = _macos_script("maximise_front")
        if cp is not None and cp.returncode == 0:
            return _result(True, "MAXIMISE_WINDOW", "Maximised current window.")
    return _linux_only("MAXIMISE_WINDOW", "Maximise the active window")


def next_window() -> dict:
    sysname = _system()
    if sysname == "linux" and _xdotool_key("alt+Tab"):
        return _result(True, "NEXT_WINDOW", "Switched to next window.")
    if sysname == "windows" and _windows_send_keys("%{TAB}"):
        return _result(True, "NEXT_WINDOW", "Switched to next window.")
    if sysname == "darwin" and _macos_keystroke("%{TAB}"):
        return _result(True, "NEXT_WINDOW", "Switched to next window.")
    return _linux_only("NEXT_WINDOW", "Cycle windows")


def previous_window() -> dict:
    sysname = _system()
    if sysname == "linux" and _xdotool_key("alt+shift+Tab"):
        return _result(True, "PREVIOUS_WINDOW", "Switched to previous window.")
    if sysname == "windows" and _windows_send_keys("%+{TAB}"):
        return _result(True, "PREVIOUS_WINDOW", "Switched to previous window.")
    if sysname == "darwin" and _macos_keystroke("%+{TAB}"):
        return _result(True, "PREVIOUS_WINDOW", "Switched to previous window.")
    return _linux_only("PREVIOUS_WINDOW", "Cycle windows backward")


def switch_workspace(direction: str = "right") -> dict:
    sysname = _system()
    if sysname == "linux":
        key = "ctrl+alt+Right" if str(direction).lower() == "right" else "ctrl+alt+Left"
        if _xdotool_key(key):
            return _result(True, "SWITCH_WORKSPACE", f"Switched workspace {direction}.")
        return _result(False, "SWITCH_WORKSPACE", "xdotool required to switch workspaces.")
    if sysname == "windows":
        # Ctrl+Win+→ / ←; SendKeys has no Windows key, and Ctrl+→ alone moved the text cursor a word
        from eli.utils.platform_compat import windows_press_keys
        if windows_press_keys(0x11, 0x5B, 0x27 if str(direction).lower() == "right" else 0x25):
            return _result(True, "SWITCH_WORKSPACE", f"Switched virtual desktop {direction}.")
    if sysname == "darwin":
        arrow = "^{Right}" if str(direction).lower() == "right" else "^{Left}"
        if _macos_keystroke(arrow):
            return _result(True, "SWITCH_WORKSPACE", f"Switched workspace {direction}.")
    return _linux_only("SWITCH_WORKSPACE", "Switch workspace / virtual desktop")

