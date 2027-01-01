from __future__ import annotations

import difflib
import math
import os
import re
import shlex
import subprocess
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional
from eli.utils import platform_compat as _pc
from eli.utils.programs import find_program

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


_TOOL_WAIT_S = 8.0


def _run(args: list[str], timeout: float = _TOOL_WAIT_S) -> subprocess.CompletedProcess:
    """Run a tool for `timeout` seconds at most; one still running then is ended and taken as
    failed, so the caller goes on to its fallback."""
    try:
        return subprocess.run(
            args,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        log.warning("%s did not finish within %g s and was ended", Path(str(args[0])).name, timeout)
        return subprocess.CompletedProcess(args, 1, stdout="", stderr=f"did not finish within {timeout:g} s")


def _osa_quote(name: str) -> str:
    """Escape a string for a double-quoted AppleScript literal. Every osascript call that puts an app name in
    a script goes through this: a `"` in the name would otherwise end the string and run what follows.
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
    for base in (os.environ.get("XDG_DATA_DIRS") or os.pathsep.join(("/usr/local/share", "/usr/share"))).split(os.pathsep):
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


_START_MENU = "windows start menu"


def _iter_windows_apps() -> Iterable[AppCandidate]:
    """The Start menu's apps. Listing them starts a PowerShell, which on a slow machine can take longer
    than the other tools' limit: it is given what wait_bound allows from its own times here."""
    import time as _time
    from eli.utils.platform_compat import powershell
    start = _time.monotonic()
    cp = powershell("Get-StartApps | ForEach-Object { $_.Name + '||' + $_.AppID }",
                    timeout=wait_bound("list", _START_MENU))
    if cp.returncode == 127:
        return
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
    pm = find_program("pm")
    if not pm:
        return
    cp = _run([pm, "list", "packages"])
    for line in cp.stdout.splitlines():
        if line.startswith("package:"):
            package = line.split(":", 1)[1].strip()
            label = package.rsplit(".", 1)[-1].replace("_", " ").replace("-", " ")
            yield AppCandidate(name=label, package=package, source="android-package")


_LISTED: list[AppCandidate] = []


def iter_installed_apps() -> list[AppCandidate]:
    global _LISTED
    listed = {"linux": _iter_linux_apps, "darwin": _iter_macos_apps, "windows": _iter_windows_apps, "android": _iter_android_apps}.get(_system())
    _LISTED = list(listed()) if listed else []
    return _LISTED


def installed_names() -> frozenset:
    """The names of the apps installed here, lower case. Where listing them starts another program (Windows, Android) only a
    list already read is asked: this is asked while a message is routed."""
    apps = iter_installed_apps() if _system() in ("linux", "darwin") else _LISTED
    return frozenset(app.name.lower() for app in apps if app.name.strip())


def installed_by_name(name: str) -> bool:
    """Whether an app installed here has this name, or one that starts with it ("blender" for "Blender 4.2")."""
    said = str(name or "").strip().lower()
    return bool(said) and any(n == said or n.startswith(f"{said} ") for n in installed_names())


def terminal_program(name: str) -> bool:
    """Whether a name is a program on this machine that no installed app starts: one for a terminal ("nvidia-smi"),
    which opened as an app shows nothing."""
    apps = iter_installed_apps() if "/" not in name and find_program(name) else []
    return bool(apps) and not any(name.lower() in {str(app.name).lower(), *(os.path.basename(str(c)).lower() for c in app.command or ())}
                                  for app in apps)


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

    starts = re.compile(r"(?<!\w)" + re.escape(q))
    contains = [app for app in apps if starts.search(app.name.lower())]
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


_NOT_THE_APP = frozenset({"desktop", "client", "application", "flatpak", "snap", "gnome", "freedesktop",
                          "github", "mozilla", "google", "microsoft", "apple"})


def _id_words(target: "AppCandidate", *, name_words: bool = False) -> list[str]:
    """The app's binary name and desktop-id parts (and its name's words with `name_words`), lower case,
    leaving out short words and maker or packaging words."""
    words: list[str] = []
    if target.command:
        words.append(os.path.basename(str(target.command[0])))
    if target.desktop_id:
        words += re.split(r"[._\-]+", Path(str(target.desktop_id)).stem)
    if name_words:
        words += re.split(r"\W+", str(target.name or ""))
    out: list[str] = []
    for w in words:
        w = w.strip().lower()
        if len(w) >= 4 and w not in _NOT_THE_APP and w not in _NOT_AN_APP and w not in out:
            out.append(w)
    return out


def _process_needles(target: "AppCandidate") -> list[str]:
    """Words a running copy of this app has in its command line."""
    return _id_words(target, name_words=True)


_NOT_AN_APP = frozenset({"gtk-launch", "xdg-open", "gio", "flatpak-spawn", "env", "sh", "bash", "playerctl",
                         "grep", "pgrep", "pkill", "dbus-send", "gdbus", "busctl", "xdotool", "wmctrl"})


def _app_running(needles: list[str], *, loose: bool = True) -> bool:
    """A process other than ELI whose command line names the app (loose), or whose name or program
    path does (strict). Before a launch the strict form decides whether the app was already up:
    "settings" is in gsd-xsettings. After it the loose form decides whether it stayed up, so an app
    run by an interpreter (java -jar app.jar) is not reported closed."""
    if not needles:
        return False
    for name, argv in _processes():
        if loose:
            if any(n in " ".join([name] + argv) for n in needles):
                return True
        elif not _program_parts(name, argv).isdisjoint(needles):
            return True
    return False


def _processes() -> Iterable[tuple]:
    """(name, command line) of every process but ELI's own and the helpers that only start or ask an app, lower case."""
    try:
        import psutil
    except ImportError:
        return
    me = os.getpid()
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        info = proc.info
        name = str(info.get("name") or "").lower()
        argv = [str(a).lower() for a in (info.get("cmdline") or [])]
        if info["pid"] != me and name not in _NOT_AN_APP and (argv or _system() != "linux"):
            yield name, argv


def _program_parts(name: str, argv: list) -> set:
    """What a process is called: its name and each part of its program's path, without .exe or .app."""
    parts = set(re.split(r"[\\/]+", argv[0] if argv else name)) | {name}
    return parts | {part[:-len(end)] for part in parts for end in (".exe", ".app") if part.endswith(end)}


def _called(target: "AppCandidate") -> set:
    """What a process of this app is called: its program, its id and the id's last word, its whole name. Linux keeps
    the first 15 letters of a script's name."""
    name, app_id = str(target.name or "").lower(), Path(str(target.desktop_id or "")).name.lower()
    last = next((w for w in reversed(re.split(r"[._\-]+", app_id)) if w and w not in _NOT_THE_APP), "")
    program = app_program(target).lower()
    words = {program, app_id, last if program.startswith(last) or last in name else "", name, re.sub(r"\s+", "", name), re.sub(r"\s+", "-", name)}
    words = {w for w in words if w and w not in _NOT_AN_APP}
    return words | {w[:15] for w in words if len(w) > 15}


def _is_up(target: "AppCandidate", processes: list, apps: list) -> Optional[bool]:
    """Whether a process here is this app's. One started by handing a file to another program (python3 its.py) is up when a
    command line holds that file. One whose program starts other apps too (a game's launcher, a part of an office suite) is
    up when a command line holds what only its own holds, or its name; None when only the program is seen."""
    files = {str(a).lower() for a in (target.command or [])[1:] if re.search(r"[\\/]", str(a)) and os.path.exists(str(a))}
    if files:
        return any(files & set(argv) for _name, argv in processes)
    words = _called(target)
    seen = [argv for name, argv in processes if words & _program_parts(name, argv)]
    if not seen:
        return False
    program = app_program(target).lower()
    shared = [a for a in apps if a.name != target.name and program and app_program(a).lower() == program]
    if not shared or program in re.split(r"\W+", str(target.name).lower()) and not (target.command or [])[1:]:
        return True
    own = {str(a).lower() for a in (target.command or [])[1:]} - {str(b).lower() for a in shared for b in (a.command or [])[1:]}
    if any(own & set(argv[1:]) for _name, argv in processes) or any(str(target.name).lower() in " ".join(argv) for _name, argv in processes):
        return True
    return None


def _apps_meant(name: str) -> list:
    """The installed apps a said name can mean: the one of that name, else those of that role ("the browser")."""
    from eli.execution.app_aliases import role_of
    from eli.utils.platform_compat import browsers_installed, installed_for_role
    role = role_of(name)
    programs = browsers_installed() if role == "browser" else installed_for_role(role)
    apps = iter_installed_apps()
    wanted = {os.path.basename(p.split()[0]).lower() for p in programs if p.split()} | {p.lower() for p in programs}
    wanted -= _NOT_AN_APP
    of_the_role = [a for a in apps if app_program(a).lower() in wanted]
    listed = {app_program(a).lower() for a in of_the_role}
    of_the_role += [AppCandidate(name=p, command=p.split()) for p in programs if p.split() and p.split()[0].lower() in wanted - listed]
    found = resolve_app(name)
    if found.source != "unknown" and (found.name.lower() == str(name).strip().lower() or not of_the_role):
        return [found]
    return of_the_role or [resolve_app(role)]


_ALWAYS_UP = frozenset({"explorer.exe", "finder"})
"""The programs that are the desktop itself: running whether or not a window of theirs is open."""


def app_state(name: str) -> dict:
    """Whether an app is running now, read from the processes: {name, running, installed}. `running` is None where that
    can't be told: the system hides other apps (Android), or only a program it shares with other apps is seen."""
    said = str(name or "").strip()
    if _system() == "android":
        return {"name": said, "running": None, "installed": bool(_apps_meant(said))}
    processes = list(_processes())
    if not processes:
        return {"name": said, "running": None, "installed": False}
    apps, listed = _apps_meant(said), list(_LISTED)
    state = {id(a): _is_up(a, processes, listed) for a in apps}
    if {app_program(a).lower() or a.name.lower() for a in apps} & _ALWAYS_UP:
        state = {id(a): None for a in apps}
    if _system() == "windows" and not any(state.values()):
        state.update({id(a): True for a in apps if _windows_window(a, said, "exists").returncode == 0})
    of_note = next((a for a in apps if state[id(a)]), next((a for a in apps if state[id(a)] is None), apps[0]))
    return {"name": of_note.name, "running": state[id(of_note)], "installed": of_note.source != "unknown" or bool(of_note.command)}


def apps_running() -> Optional[list]:
    """The names of the installed apps running now, one for each program, or None where they can't be seen."""
    processes = [] if _system() == "android" else list(_processes())
    if not processes:
        return None
    apps = iter_installed_apps()
    names: dict = {}
    for app in sorted(apps, key=lambda a: len(a.name)):
        if _is_up(app, processes, apps):
            names.setdefault((app_program(app).lower() or app.name, *(app.command or [])[1:]), app.name)
    return sorted(names.values(), key=str.lower)


_WAIT_FACTOR = 2.0
_FIRST_WAIT_S = 30.0
_KEEP_PER_APP = 20
_POLL_S = 0.25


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


def _lives(started) -> bool:
    """Whether the process ELI started is still running itself (a launcher that hands the app on ends)."""
    return hasattr(started, "poll") and started.poll() is None


def _ready_signal(target: "AppCandidate", needles: list[str], started=None) -> str:
    """What shows the app is up: "window" when a window of it, or of the process ELI started for it, is mapped, "media
    player" when it has its name on the session bus (MPRIS), "" when neither shows yet."""
    if window_exists(target.name):
        return "window"
    finder = find_program("xdotool") if _lives(started) else None
    if finder and _run([finder, "search", "--onlyvisible", "--pid", str(started.pid)]).stdout.strip():
        return "window"
    try:
        from eli.integrations.mpris.playerctl_backend import list_players
        players = [str(p).lower() for p in list_players()]
    except Exception:
        players = []
    if any(n in p for p in players for n in needles):
        return "media player"
    return ""


def _await_ready(target: "AppCandidate", needles: list[str], was_running: bool, *, sees_processes: bool = True, started=None) -> dict:
    """Wait for a launched app to be up, as long as wait_bound says for it: a launch that "worked"
    can still end at once, and one still starting is not ready for what comes next. The process `started` for it counts
    under whatever name it runs (a script run by an interpreter names itself and not the app). Where its processes are
    not told by name (`sees_processes` False: macOS, Windows), one never seen is not called closed."""
    import time as _time
    key = _timing_key(target)
    start = _time.monotonic()
    deadline = start + wait_bound("ready", key)
    seen = was_running
    running = lambda: _lives(started) or _app_running(needles)   # noqa: E731
    while True:
        signal = _ready_signal(target, needles, started)
        if signal:
            waited = _time.monotonic() - start
            if not was_running:
                _record_timing("ready", key, waited)
            return {"ok": True, "ready": True, "ready_by": signal, "ready_after_s": round(waited, 3)}
        if running():
            seen = True
        elif seen and not was_running:
            _time.sleep(1.0)
            if not running():
                return {"ok": False, "ready": False, "died": True}
        if _time.monotonic() >= deadline:
            break
        _time.sleep(_POLL_S)
    if sees_processes and not (seen or running()):
        return {"ok": False, "ready": False, "died": True}
    return {"ok": True, "ready": False}


def _launch(target: AppCandidate, file: str = "") -> tuple:
    """Start the app on this OS, with `file` opened in it: (whether it was started, as its process where ELI holds one, whether it is installed
    here, None when the OS does not say)."""
    sysname = _system()
    if sysname == "linux":
        found = bool(target.desktop_id or (target.command and find_program(target.command[0])) or find_program(target.name))
        launcher = find_program("gtk-launch")
        with_it = [file] if file else []
        started = launcher and target.desktop_id and _pc.detach([launcher, target.desktop_id, *with_it])
        if not started and target.command and find_program(target.command[0]):
            started = _pc.detach([*target.command, *with_it])
        exe = "" if started else find_program(target.name)
        return started or (exe and _pc.detach([exe, *with_it])) or False, found
    if sysname == "darwin":
        opener = find_program("open")
        return bool(opener and _pc.detach([opener, "-a", target.name, *([file] if file else [])])), None
    if sysname == "windows":
        from eli.utils.platform_compat import powershell
        cmd = ('Start-Process ("shell:AppsFolder\\" + $env:ELI_PS_APP)' if target.app_id
               else "Start-Process -FilePath $env:ELI_PS_APP")
        if file:
            cmd += " -ArgumentList ('\"' + $env:ELI_PS_FILE + '\"')"
        return powershell(cmd, timeout=_TOOL_WAIT_S, env={"ELI_PS_APP": target.app_id or target.name, "ELI_PS_FILE": file}).returncode == 0, None
    if sysname == "android":
        monkey = find_program("monkey")
        return bool(monkey and target.package and _run([monkey, "-p", target.package, "1"]).returncode == 0), None
    return False, None


def open_app(name: str, target: Optional[AppCandidate] = None, file: str = "") -> dict:
    """Open the installed app `name` resolves to (`target` when it is already resolved), with `file` in it, and say it is open once
    it is up: its window shows, or its player is on the session bus. On Android nothing here can see it come up."""
    target = target or resolve_app(name)
    if not target.name:
        return _result(False, "OPEN_APP", "No app name supplied.")
    sysname = _system()
    needles = _process_needles(target)
    was_running = _app_running(needles, loose=False)
    launched, found = _launch(target, file)
    if launched and sysname == "android":
        return _result(True, "OPEN_APP", f"Opened app: {target.name}", resolved=target.__dict__)
    if launched:
        up = _await_ready(target, needles, was_running, sees_processes=sysname == "linux", started=launched)
        if up.get("died"):
            return _result(False, "OPEN_APP", f"{target.name} started but closed straight away, so it isn't open.",
                           resolved=target.__dict__, ready=False)
        if up.get("ready"):
            return _result(True, "OPEN_APP", f"Opened app: {target.name}", resolved=target.__dict__,
                           **{k: up[k] for k in ("ready", "ready_by", "ready_after_s")})
        if sysname == "linux":
            where = " (on Wayland ELI cannot see a native window)" if display_server() == "wayland" else ""
            said = f"Started {target.name}; it is running but its window has not appeared yet{where}."
        else:
            said = f"Started {target.name}; its window has not appeared yet."
        return _result(True, "OPEN_APP", said, resolved=target.__dict__, ready=False)
    if found is False:
        return _result(False, "OPEN_APP", f"No app called {name} is installed here.", resolved=target.__dict__, found=False)
    return _result(False, "OPEN_APP", f"Could not open app: {name}", resolved=target.__dict__)



def app_program(target: AppCandidate) -> str:
    """The program an installed app's launcher runs, as its processes are named: gnome-control-center
    for Settings, spotify for the Spotify flatpak (its --command=), firefox for /snap/bin/firefox,
    SystemSettings-style package names for a Windows store app. "" when ELI does not know the app."""
    cmd = [str(c) for c in (target.command or []) if str(c).strip()]
    while cmd and (os.path.basename(cmd[0]) == "env" or "=" in cmd[0]):
        cmd = cmd[1:]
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
    if "!" in app_id:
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
        else:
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


def _ask_linux_app_to_close(target: AppCandidate, needles: list[str], said: str = "") -> tuple:
    """Ask the app to close as its own close button or Quit would, so it can ask about unsaved work: its window
    (window manager, or a Wayland compositor's tool; by its class, else a title showing the app's name or the word
    `said`), its GApplication quit action, or its MPRIS Quit. Returns (what was asked, the X window asked or ""),
    or ("", "") when nothing reached it."""
    for wid in _found_windows(target, said or target.name):
        if _run(["wmctrl", "-i", "-c", wid]).returncode == 0:
            return "its window", wid
    for tool in _wayland_window_tools():
        if tool == "wlrctl" and _run([tool, "toplevel", "close", target.name]).returncode == 0:
            return "its window", ""
        ids = _found_windows(target, said or target.name, tool) if tool == "kdotool" else []
        if ids and _run([tool, "windowclose", ids[0]]).returncode == 0:
            return "its window", ""
    if not _app_running(needles, loose=False):
        return "", ""
    app_id = Path(str(target.desktop_id or "")).name
    app_id = app_id[:-len(".desktop")] if app_id.endswith(".desktop") else app_id
    gapplication = find_program("gapplication")
    if gapplication and app_id.count(".") >= 2 and _run([gapplication, "action", app_id, "quit"]).returncode == 0:
        return "the app to quit", ""
    dbus_send = find_program("dbus-send")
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
                return "its media player to quit", ""
    return "", ""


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


def _closed_once_gone(target: AppCandidate, needles: list[str], how: str, *, pids: Optional[list] = None,
                      window: str = "", said: str = "") -> dict:
    """After the app was asked to close: Closed once its processes are gone, and the X `window` asked with them,
    within wait_bound for it; otherwise said as it is. It may be asking whether to save, so nothing else may end it
    then. `pids`: the processes that were asked (Windows), followed by id rather than found by name."""
    import time as _time
    procs = None
    if pids is not None:
        import psutil
        procs = []
        for pid in pids:
            try:
                procs.append(psutil.Process(pid))
            except psutil.NoSuchProcess:
                continue
    running = ((lambda: _app_running(needles, loose=False)) if procs is None
               else (lambda: bool(_still_running(procs))))

    def open_now() -> bool:
        return running() or bool(window and window in _found_windows(target, said or target.name))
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


_WINDOWS_USER32 = (
    "Add-Type -Namespace EliWin -Name User32 -MemberDefinition '"
    "[DllImport(\"user32.dll\")] public static extern bool ShowWindowAsync(IntPtr h, int show); "
    "[DllImport(\"user32.dll\")] public static extern bool IsIconic(IntPtr h); "
    "[DllImport(\"user32.dll\")] public static extern bool IsZoomed(IntPtr h); "
    "[DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h); "
    "[DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow(); "
    "[DllImport(\"user32.dll\")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);'; "
)
_WINDOWS_FOUND = (
    "$classes = @($env:ELI_PS_CLASSES -split \"`n\" | Where-Object { $_ }); "
    "$names = @($env:ELI_PS_NAMES -split \"`n\" | Where-Object { $_ }); "
    "$shown = @(Get-Process | Where-Object { $_.MainWindowHandle -ne 0 }); "
    "$found = @($shown | Where-Object { $n = $_.ProcessName.ToLower(); @($classes | Where-Object { $n.Contains($_) }).Count }); "
    "if (-not $found) { $found = @($shown | Where-Object { $t = $_.MainWindowTitle.ToLower(); "
    "@($names | Where-Object { $t.Contains($_) }).Count }) }; "
    "if (-not $found) { exit 2 }; $h = $found[0].MainWindowHandle; "
)
WINDOWS_WINDOW_ACTIONS = {
    "exists": "exit 0",
    "minimise": "[EliWin.User32]::ShowWindowAsync($h, 6) | Out-Null; "
                "while (-not [EliWin.User32]::IsIconic($h)) { Start-Sleep -Milliseconds 50 }",
    "maximise": "[EliWin.User32]::ShowWindowAsync($h, 3) | Out-Null; "
                "while (-not [EliWin.User32]::IsZoomed($h)) { Start-Sleep -Milliseconds 50 }",
    "focus": "if ([EliWin.User32]::IsIconic($h)) { [EliWin.User32]::ShowWindowAsync($h, 9) | Out-Null }; "
             "while ([EliWin.User32]::GetForegroundWindow() -ne $h) { "
             "[EliWin.User32]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 50 }",
    "close": "$asked = @($found | Where-Object { $_.CloseMainWindow() } | ForEach-Object { $_.Id }); "
             "if ($asked) { $asked } else { exit 2 }",
}


WINDOWS_FOREGROUND_PROGRAM = (_WINDOWS_USER32 + "$h = [EliWin.User32]::GetForegroundWindow(); $procId = 0; "
                              "[EliWin.User32]::GetWindowThreadProcessId($h, [ref]$procId) | Out-Null; "
                              "(Get-Process -Id $procId).ProcessName")
WINDOWS_MAXIMISE_FOREGROUND = (_WINDOWS_USER32 + "$h = [EliWin.User32]::GetForegroundWindow(); "
                               "if ($h -eq [IntPtr]::Zero) { exit 2 }; " + WINDOWS_WINDOW_ACTIONS["maximise"])


def windows_window_script(action: str) -> str:
    """The PowerShell for a window action on an app's windows. Public for the CI parse check."""
    return _WINDOWS_USER32 + _WINDOWS_FOUND + WINDOWS_WINDOW_ACTIONS[action]


def _windows_window(target: AppCandidate, name: str, action: str) -> subprocess.CompletedProcess:
    """A window action on Windows, on the app's windows found by process name, else by title."""
    from eli.utils.platform_compat import powershell
    names = {str(n).strip().lower() for n in (target.name, name) if str(n or "").strip()}
    classes = {k[:-len(".exe")] if k.endswith(".exe") else k for k in names | set(_id_words(target))}
    return powershell(windows_window_script(action), timeout=_TOOL_WAIT_S,
                      env={"ELI_PS_CLASSES": "\n".join(sorted(classes)), "ELI_PS_NAMES": "\n".join(sorted(names))})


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
        how, window = _ask_linux_app_to_close(target, needles, name)
        if how:
            return _closed_once_gone(target, needles, how, window=window, said=name)
        by_program = _close_by_program(target) if force else None
        if by_program is not None:
            return by_program
        if force:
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
        osascript = find_program("osascript")
        if osascript:
            app = _osa_quote(target.name)
            cp = _run([osascript, "-e", f'if application "{app}" is running then tell application "{app}" to quit',
                       "-e", f'return application "{app}" is running'])
            if cp.returncode == 0 and cp.stdout.strip().lower() == "false":
                return _result(True, "CLOSE_APP", f"Closed app: {target.name}", resolved=target.__dict__)

    if sysname == "windows":
        cp = _windows_window(target, name, "close")
        pids = [int(x) for x in cp.stdout.split() if x.isdigit()]
        if cp.returncode == 0 and pids:
            return _closed_once_gone(target, [], "its window", pids=pids)

    if sysname == "android":
        am = find_program("am")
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
    """Close the browser tab showing `site`: its window brought to the front by title and checked,
    then the browser's close-tab key; reported closed only once no window shows it. Never the
    browser's window or a signal to the browser. A tab that is not the one shown in its window
    cannot be reached by title, and is said so."""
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
        for tool in [t for t in ("xdotool", *_wayland_window_tools()) if find_program(t)]:
            if tool == "wlrctl":
                if _run([tool, "toplevel", "minimize", target.name]).returncode == 0:
                    return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)
                continue
            found = _found_windows(target, name, tool)
            if found and _run([tool, "windowminimize", found[0]]).returncode == 0:
                return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)

        if display_server() == "wayland":
            return _result(False, "MINIMIZE_APP", _wayland_window_advice(f"minimise {target.name}"),
                           resolved=target.__dict__, display_server="wayland")

    if sysname == "darwin":
        osascript = find_program("osascript")
        if osascript:
            script = f'tell application "System Events" to set miniaturized of windows of process "{_osa_quote(target.name)}" to true'
            cp = _run([osascript, "-e", script])
            if cp.returncode == 0:
                return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)

    if sysname == "windows" and _windows_window(target, name, "minimise").returncode == 0:
        return _result(True, "MINIMIZE_APP", f"Minimized app/window: {target.name}", resolved=target.__dict__)

    if sysname == "android":
        input_bin = find_program("input")
        if input_bin and _run([input_bin, "keyevent", "KEYCODE_HOME"]).returncode == 0:
            return _result(True, "MINIMIZE_APP", "Sent current Android app to background/home.", resolved=target.__dict__)

    return _result(False, "MINIMIZE_APP", f"Could not minimize app/window: {name}", resolved=target.__dict__)


def display_server() -> str:
    """"wayland", "x11", or "" when neither can be determined.

    wmctrl and xdotool speak X11: under Wayland they see only XWayland clients.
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


def _found_windows(target: AppCandidate, name: str, tool: str = "wmctrl") -> list[str]:
    """The app's windows, WM_CLASS matches before title ones (a media player's title is the track), as ids
    `tool` takes. WM_CLASS is matched against the names asked for and the app's binary and desktop id; the
    title against the names. wmctrl's listing when installed, else `tool`'s own search (xdotool, kdotool)."""
    names = {str(n).strip().lower() for n in (target.name, name) if str(n or "").strip()}
    classes = names | set(_id_words(target))
    wmctrl = find_program("wmctrl")
    listing = _run([wmctrl, "-lx"]) if wmctrl and tool in ("wmctrl", "xdotool") else None
    if listing is not None and listing.returncode == 0:
        by_class, by_title = [], []
        for line in listing.stdout.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 4:
                continue
            title = parts[4].lower() if len(parts) > 4 else ""
            if any(k in parts[2].lower() for k in classes):
                by_class.append(parts[0])
            elif any(k in title for k in names):
                by_title.append(parts[0])
        ids = by_class + by_title
        return [str(int(i, 16)) for i in ids] if tool == "xdotool" else ids
    if tool in ("xdotool", "kdotool") and find_program(tool):
        ids: list[str] = []
        for flag, keys in (("--class", classes), ("--name", names)):
            for key in sorted(keys):
                ids += [x.strip() for x in _run([tool, "search", "--onlyvisible", flag, re.escape(key)]).stdout.splitlines()
                        if x.strip()]
        return list(dict.fromkeys(ids))
    return []


def _wayland_window_tools() -> list[str]:
    """Compositor-specific window tools that do work under Wayland."""
    return [t for t in ("kdotool", "wlrctl") if find_program(t)]


def _wayland_window_advice(what: str) -> str:
    """Why a window action failed under Wayland, and what would make it work."""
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


BARE_WINDOW_TARGETS = frozenset({
    "", "it", "this", "that", "current", "active", "window", "screen",
    "current window", "this window", "that window", "active window",
    "the current window", "the active window", "the window",
    "current one", "this one",
})


def maximize_app(name: str) -> dict:
    """Maximise the named window on any platform. ok=False when no such window is open: the active window
    is never maximised instead.
    """
    target = resolve_app(name)
    sysname = _system()
    if not target.name:
        return _result(False, "MAXIMIZE_APP", "No app name supplied.")

    if sysname == "linux":
        for wid in _found_windows(target, name)[:1]:
            _run(["wmctrl", "-i", "-a", wid])
            if _run(["wmctrl", "-i", "-r", wid, "-b", "add,maximized_vert,maximized_horz"]).returncode == 0:
                return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

        for tool in [t for t in ("xdotool", *_wayland_window_tools()) if find_program(t)]:
            if tool == "wlrctl":
                if _run([tool, "toplevel", "maximize", target.name]).returncode == 0:
                    return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)
                continue
            ids = _found_windows(target, name, tool)
            if ids:
                _run([tool, "windowactivate", ids[0]])
                if _run([tool, "windowsize", ids[0], "100%", "100%"]).returncode == 0:
                    return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

        if display_server() == "wayland":
            return _result(False, "MAXIMIZE_APP",
                           _wayland_window_advice(f"maximise {target.name}"),
                           resolved=target.__dict__, display_server="wayland")

    if sysname == "darwin":
        osascript = find_program("osascript")
        if osascript:
            script = (
                f'tell application "System Events" to tell process "{_osa_quote(target.name)}" to '
                f'click (first button whose subrole is "AXZoomButton") of window 1'
            )
            cp = _run([osascript, "-e", script])
            if cp.returncode == 0:
                return _result(True, "MAXIMIZE_APP", f"Maximised app/window: {target.name}", resolved=target.__dict__)

    if sysname == "windows" and _windows_window(target, name, "maximise").returncode == 0:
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
    xdotool = find_program("xdotool")
    return bool(xdotool and _run([xdotool, "key", keys]).returncode == 0)

def _windows_shell(method: str) -> bool:
    """One of Windows' own window commands on the shell (Shell.Application): MinimizeAll,
    UndoMinimizeALL, TileVertically, TileHorizontally, CascadeWindows."""
    from eli.utils.platform_compat import powershell
    return powershell(f"(New-Object -ComObject Shell.Application).{method}()", timeout=_TOOL_WAIT_S).returncode == 0


def _windows_send_keys(keys: str) -> bool:
    from eli.utils.platform_compat import powershell
    return powershell("Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.SendKeys]::SendWait($env:ELI_PS_KEYS)",
                      timeout=_TOOL_WAIT_S, env={"ELI_PS_KEYS": keys}).returncode == 0


def _macos_keystroke(keys: str) -> bool:
    osascript = find_program("osascript")
    if not osascript:
        return False
    mapping = {
        "%{TAB}": 'tell application "System Events" to keystroke tab using {command down}',
        "%+{TAB}": 'tell application "System Events" to keystroke tab using {command down, shift down}',
        "^{Left}": 'tell application "System Events" to key code 123 using {control down}',
        "^{Right}": 'tell application "System Events" to key code 124 using {control down}',
        "^w": 'tell application "System Events" to keystroke "w" using {command down}',
    }
    numbered = re.fullmatch(r"\^(\d)", keys)
    script = f'tell application "System Events" to keystroke "{numbered.group(1)}" using {{control down}}' if numbered else mapping.get(keys)
    if not script:
        return False
    return _run([osascript, "-e", script]).returncode == 0


_MACOS_SCRIPTS = {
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
    osascript = find_program("osascript")
    return _run([osascript, "-e", _MACOS_SCRIPTS[name]]) if osascript else None


def focus_app(name: str) -> dict:
    target = resolve_app(name)
    if not target.name:
        return _result(False, "FOCUS_APP", "No app name supplied.")
    sysname = _system()
    if sysname == "linux":
        for wid in _found_windows(target, name)[:1]:
            if _run(["wmctrl", "-i", "-a", wid]).returncode == 0:
                return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
        ids = _found_windows(target, name, "xdotool") if find_program("xdotool") else []
        if ids and _run(["xdotool", "windowactivate", ids[0]]).returncode == 0:
            return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
    if sysname == "darwin":
        osascript = find_program("osascript")
        if osascript and _run([osascript, "-e", f'tell application "{_osa_quote(target.name)}" to activate']).returncode == 0:
            return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
    if sysname == "windows" and _windows_window(target, name, "focus").returncode == 0:
        return _result(True, "FOCUS_APP", f"Focused {target.name}.", resolved=target.__dict__)
    return _result(False, "FOCUS_APP", f"Could not focus {name}.", resolved=target.__dict__)


def _x11_active_window() -> Optional[tuple[str, str]]:
    """(WM_CLASS, title) of the window the window manager says has the focus, lower case, read from the X
    server: xdotool before 3.2021 has no getwindowclassname. None with no X display or window manager."""
    try:
        from Xlib import Xatom, display as _xdisplay
        x = _xdisplay.Display()
    except Exception:
        return None
    try:
        active = x.screen().root.get_full_property(x.intern_atom("_NET_ACTIVE_WINDOW"), Xatom.WINDOW)
        if not (active and len(active.value) and active.value[0]):
            return None
        win = x.create_resource_object("window", active.value[0])
        title = win.get_full_property(x.intern_atom("_NET_WM_NAME"), x.intern_atom("UTF8_STRING"))
        title = title.value.decode("utf-8", "replace") if title else (win.get_wm_name() or "")
        return " ".join(win.get_wm_class() or ()).lower(), str(title).lower()
    except Exception:
        return None
    finally:
        x.close()


def active_window_matches(name: str) -> bool:
    """Whether the window with the keyboard focus right now is `name`'s (WM_CLASS first, then title).
    focus_app() succeeding doesn't mean the focus moved: check this before sending keystrokes.
    """
    needle = str(name or "").strip().lower()
    if not needle:
        return False
    sysname = _system()
    if sysname == "linux":
        active = _x11_active_window()
        if active is not None:
            return needle in active[0] or needle in active[1]
        xdotool = find_program("xdotool")
        if xdotool:
            cp = _run([xdotool, "getactivewindow", "getwindowclassname"])
            if cp.returncode == 0 and needle in cp.stdout.strip().lower():
                return True
            cp = _run([xdotool, "getactivewindow", "getwindowname"])
            return cp.returncode == 0 and needle in cp.stdout.strip().lower()
        return False
    if sysname == "darwin":
        osascript = find_program("osascript")
        if osascript:
            cp = _run([osascript, "-e",
                       'tell application "System Events" to name of first '
                       'application process whose frontmost is true'])
            return cp.returncode == 0 and needle in cp.stdout.strip().lower()
        return False
    if sysname == "windows":
        from eli.utils.platform_compat import powershell
        cp = powershell(WINDOWS_FOREGROUND_PROGRAM, timeout=_TOOL_WAIT_S)
        return cp.returncode == 0 and needle in cp.stdout.strip().lower()
    return False


def window_exists(name: str) -> bool:
    """Whether a window of `name` is open (mapped, focused or not). A launched app's window can take a while
    to appear: poll this before focusing it.
    """
    target = resolve_app(name)
    needle = (target.name or str(name or "")).strip().lower()
    if not needle:
        return False
    sysname = _system()
    if sysname == "linux":
        return bool(_found_windows(target, str(name or ""), "xdotool"))
    if sysname == "darwin":
        osascript = find_program("osascript")
        if osascript:
            cp = _run([osascript, "-e",
                       f'tell application "System Events" to (exists process "{_osa_quote(target.name)}")'])
            return cp.returncode == 0 and cp.stdout.strip().lower() == "true"
        return False
    if sysname == "windows":
        return _windows_window(target, str(name or ""), "exists").returncode == 0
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
    if display_server() == "wayland" and not find_program("wmctrl"):
        return _result(False, "TILE_WINDOWS", _wayland_window_advice("tile the windows"), display_server="wayland")
    wmctrl = find_program("wmctrl")
    if not wmctrl:
        return _result(False, "TILE_WINDOWS", "wmctrl not installed; cannot tile windows.")
    try:
        listing = _run([wmctrl, "-l"])
        window_ids = [p[0] for p in (line.split() for line in (listing.stdout or "").splitlines()) if len(p) > 1 and p[1] != "-1"]
        count = len(window_ids)
        if count == 0:
            return _result(False, "TILE_WINDOWS", "No visible windows to tile.")
        area = re.search(r"^\S+\s+\*.*?WA:\s*(\d+),(\d+)\s+(\d+)x(\d+)", _run([wmctrl, "-d"]).stdout or "", re.M)
        if not area:
            return _result(False, "TILE_WINDOWS", "The window manager did not give the screen's size, so nothing was moved.")
        ax, ay, aw, ah = map(int, area.groups())
        cols = math.ceil(math.sqrt(count))
        rows = math.ceil(count / cols)
        cw, rh = aw // cols, ah // rows
        for i, wid in enumerate(window_ids):
            row, col = divmod(i, cols)
            x, y = ax + col * cw, ay + row * rh
            _run([wmctrl, "-i", "-r", wid, "-b", "remove,maximized_vert,maximized_horz"])
            _run([wmctrl, "-i", "-r", wid, "-e", f"0,{x},{y},{cw},{rh}"])
        msg = f"Tiled {count} window{'s' if count != 1 else ''} into a {cols}×{rows} grid."
        return _result(True, "TILE_WINDOWS", msg, count=count, grid=[cols, rows])
    except Exception as e:
        return _result(False, "TILE_WINDOWS", str(e))


def minimise_all() -> dict:
    sysname = _system()
    if sysname == "linux":
        wmctrl = find_program("wmctrl")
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
        wmctrl = find_program("wmctrl")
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
        wmctrl = find_program("wmctrl")
        if wmctrl and _run([wmctrl, "-r", ":ACTIVE:", "-b", "add,maximized_vert,maximized_horz"]).returncode == 0:
            return _result(True, "MAXIMISE_WINDOW", "Maximised current window.")
        if _xdotool_key("super+Up"):
            return _result(True, "MAXIMISE_WINDOW", "Triggered maximise shortcut.")
        return _result(False, "MAXIMISE_WINDOW", "wmctrl or xdotool required to maximise.")
    if sysname == "windows":
        from eli.utils.platform_compat import powershell
        if powershell(WINDOWS_MAXIMISE_FOREGROUND, timeout=_TOOL_WAIT_S).returncode == 0:
            return _result(True, "MAXIMISE_WINDOW", "Maximised current window.")
    if sysname == "darwin":
        cp = _macos_script("maximise_front")
        if cp is not None and cp.returncode == 0:
            return _result(True, "MAXIMISE_WINDOW", "Maximised current window.")
    return _linux_only("MAXIMISE_WINDOW", "Maximise the active window")


def _cycle_windows(action: str, xdotool_keys: str, send_keys: str, said: str, label: str) -> dict:
    sysname = _system()
    if sysname == "linux" and _xdotool_key(xdotool_keys):
        return _result(True, action, said)
    if sysname == "windows" and _windows_send_keys(send_keys):
        return _result(True, action, said)
    if sysname == "darwin" and _macos_keystroke(send_keys):
        return _result(True, action, said)
    return _linux_only(action, label)


def next_window() -> dict:
    return _cycle_windows("NEXT_WINDOW", "alt+Tab", "%{TAB}", "Switched to next window.", "Cycle windows")


def previous_window() -> dict:
    return _cycle_windows("PREVIOUS_WINDOW", "alt+shift+Tab", "%+{TAB}", "Switched to previous window.",
                          "Cycle windows backward")


def _go_to_workspace(number: int, sysname: str) -> dict:
    """The workspace with this number, counted from 1. Windows has no key for a numbered desktop."""
    if sysname == "linux" and (xdotool := find_program("xdotool")):
        there = _run([xdotool, "get_num_desktops"]).stdout.strip()
        if there.isdigit() and number > int(there):
            return _result(False, "SWITCH_WORKSPACE", f"There is no workspace {number}: there are {there}.")
        if _run([xdotool, "set_desktop", str(number - 1)]).returncode == 0 \
                and _run([xdotool, "get_desktop"]).stdout.strip() == str(number - 1):
            return _result(True, "SWITCH_WORKSPACE", f"Switched to workspace {number}.")
    if sysname == "darwin" and _macos_keystroke(f"^{number}"):
        return _result(True, "SWITCH_WORKSPACE", f"Asked for desktop {number} with Control+{number}; that shortcut has to be on in Mission Control's settings.")
    return _result(False, "SWITCH_WORKSPACE", f"I could not go straight to workspace {number} here; “next workspace” and “previous workspace” step through them.")


def switch_workspace(direction: str = "right", number: int = 0) -> dict:
    sysname = _system()
    if number:
        return _go_to_workspace(int(number), sysname)
    if sysname == "linux":
        key = "ctrl+alt+Right" if str(direction).lower() == "right" else "ctrl+alt+Left"
        if _xdotool_key(key):
            return _result(True, "SWITCH_WORKSPACE", f"Switched workspace {direction}.")
        return _result(False, "SWITCH_WORKSPACE", "xdotool required to switch workspaces.")
    if sysname == "windows":
        from eli.utils.platform_compat import windows_press_keys
        if windows_press_keys(0x11, 0x5B, 0x27 if str(direction).lower() == "right" else 0x25):
            return _result(True, "SWITCH_WORKSPACE", f"Switched virtual desktop {direction}.")
    if sysname == "darwin":
        arrow = "^{Right}" if str(direction).lower() == "right" else "^{Left}"
        if _macos_keystroke(arrow):
            return _result(True, "SWITCH_WORKSPACE", f"Switched workspace {direction}.")
    return _linux_only("SWITCH_WORKSPACE", "Switch workspace / virtual desktop")

