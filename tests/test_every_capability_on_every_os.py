"""Every capability that touches the OS works on Windows, macOS and Linux.

Two halves. On Linux, tests/os_simulation.py runs each OS-facing action through ELI's real dispatch as
if on Windows and on macOS and records every program it would start (nothing is started). On the
Windows and macOS CI runners, the scripts ELI builds for that OS are compiled or parsed for real.

What this caught: macOS "show desktop" sent ⌘D (Finder duplicates the selected files),
"maximise" sent ⌘↑ (Finder: up a folder), "next window" ⌥Tab, and the media fallback "key code 16" (the
Y key); Windows "show desktop" sent SendKeys "#d" and "switch desktop" Ctrl+→; sound, power and mail
opened Linux programs everywhere; RUN_CMD could not run dir/echo on Windows; links ignored the
default browser on every OS.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# ── simulated Windows and macOS (run on Linux) ──────────────────────────────


def _simulate(os_name: str, tmp: Path) -> dict:
    out = tmp / f"{os_name}.json"
    sb = tmp / f"sb-{os_name}"
    runtime_dir = sb / "home" / "run"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    # XDG runtime dirs are required to be private to the user.  Native desktop
    # libraries may reject or mis-handle a world-readable synthetic runtime dir.
    runtime_dir.chmod(0o700)

    # Deliberately hermetic environment: the simulator must never inherit the
    # developer's display/session bus or launch anything on the real desktop.
    env = {
        "HOME": str(sb / "home"),
        "XDG_RUNTIME_DIR": str(runtime_dir),
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "ELI_OFFLINE": "1",
        "ELI_TEST_MODE": "1",
        "ELI_FORCE_CPU": "1",
        "QT_QPA_PLATFORM": "offscreen",
        "QT_ACCESSIBILITY": "0",
        "NO_AT_BRIDGE": "1",
        "GTK_MODULES": "",
        "GTK3_MODULES": "",
        "GTK4_MODULES": "",
        "ELI_DATA_DIR": str(sb / "data"),
        "ELI_CONFIG_DIR": str(sb / "config"),
        "ELI_ARTIFACTS_DIR": str(sb / "artifacts"),
        "ELI_USER_DB": str(sb / "data" / "user.sqlite3"),
        "ELI_MEMORY_DB": str(sb / "data" / "memory.sqlite3"),
        "ELI_AGENT_DB": str(sb / "data" / "agent.sqlite3"),
    }

    simulator = [
        sys.executable,
        str(ROOT / "tests" / "os_simulation.py"),
        str(ROOT),
        os_name,
        str(out),
    ]

    # tests/conftest.py intentionally gives the pytest process a dead D-Bus
    # address so tests cannot touch the real desktop.  Some native GTK/AT-SPI
    # libraries abort (SIGABRT) rather than degrade when there is no session bus
    # at all.  Give the simulator an isolated private D-Bus instead.  This keeps
    # the real desktop unreachable while allowing native libraries to initialise.
    dbus_run = shutil.which("dbus-run-session")
    cmd = [dbus_run, "--", *simulator] if dbus_run else simulator

    cp = subprocess.run(
        cmd,
        env=env,
        check=False,
        timeout=600,
        capture_output=True,
        text=True,
        cwd=str(sb),
    )

    if cp.returncode != 0:
        raise RuntimeError(
            f"{os_name} simulator exited {cp.returncode}\n"
            f"cwd: {sb}\n"
            f"command: {' '.join(cmd)}\n"
            f"--- stdout ---\n{cp.stdout}\n"
            f"--- stderr ---\n{cp.stderr}"
        )

    if not out.is_file():
        raise RuntimeError(
            f"{os_name} simulator exited 0 but did not create {out}\n"
            f"--- stdout ---\n{cp.stdout}\n"
            f"--- stderr ---\n{cp.stderr}"
        )

    rows = json.loads(out.read_text(encoding="utf-8"))
    return {(r["action"], json.dumps(r["args"], sort_keys=True)): r for r in rows}


@pytest.fixture(scope="module")
def simulated(tmp_path_factory):
    if not sys.platform.startswith("linux"):
        pytest.skip("the OS simulation runs on the Linux runner")
    tmp = tmp_path_factory.mktemp("os_simulation")
    return {name: _simulate(name, tmp) for name in ("windows", "macos")}


def _calls(sim: dict, action: str, **args) -> str:
    return "\n".join(sim[(action, json.dumps(args, sort_keys=True))]["calls"])


def test_no_linux_program_is_started_on_windows_or_macos(simulated):
    for os_name, rows in simulated.items():
        bad = {f"{r['action']} {r['args']}": r["linux_only"] for r in rows.values() if r["linux_only"]}
        assert not bad, f"{os_name} would start Linux programs: {bad}"


def test_macos_window_commands_are_macos_own(simulated):
    mac = simulated["macos"]
    every = "\n".join("\n".join(r["calls"]) for r in mac.values())
    for wrong in ('keystroke "d" using {command down}', "key code 126 using {command down}",
                  "using {option down}", "key code 16", "key code 17", "key code 18"):
        assert wrong not in every, wrong
    assert "keystroke tab using {command down}" in _calls(mac, "NEXT_WINDOW")
    assert "AXZoomButton" in _calls(mac, "MAXIMISE_WINDOW")
    assert "set visible of" in _calls(mac, "MINIMISE_ALL")
    assert "AXMinimized" in _calls(mac, "RESTORE_WINDOWS")
    assert "bounds of window of desktop" in _calls(mac, "TILE_WINDOWS")
    assert "-l JavaScript" in _calls(mac, "PAUSE_MEDIA")  # a real media key when no player app runs


def test_windows_window_commands_are_windows_own(simulated):
    win = simulated["windows"]
    assert "MinimizeAll()" in _calls(win, "MINIMISE_ALL")
    assert "UndoMinimizeALL()" in _calls(win, "RESTORE_WINDOWS")
    assert "TileVertically()" in _calls(win, "TILE_WINDOWS")
    assert "@(17,91,39)" in _calls(win, "SWITCH_WORKSPACE", direction="right")  # Ctrl+Win+→
    every = "\n".join("\n".join(r["calls"]) for r in win.values())
    assert "SendWait('#d')" not in every and "SendWait('^{Right}')" not in every


def test_settings_mail_and_links_use_the_os_own_handlers(simulated):
    win, mac = simulated["windows"], simulated["macos"]
    assert "ms-settings:sound" in _calls(win, "OPEN_AUDIO_SETTINGS")
    assert "ms-settings:powersleep" in _calls(win, "OPEN_POWER_SETTINGS")
    assert "x-apple.systempreferences:com.apple.preference.sound" in _calls(mac, "OPEN_AUDIO_SETTINGS")
    assert "x-apple.systempreferences:com.apple.preference.battery" in _calls(mac, "OPEN_POWER_SETTINGS")
    assert "mail.google.com" not in _calls(win, "OPEN_COMMUNICATION_HUB") + _calls(mac, "OPEN_COMMUNICATION_HUB")
    assert _calls(win, "OPEN_URL", url="https://example.org").splitlines()[0] == "https://example.org"
    assert _calls(mac, "OPEN_BROWSER", url="https://example.org").splitlines()[0] == "open https://example.org"


def test_windows_runs_cmd_builtins_inside_cmd(simulated):
    win = simulated["windows"]
    assert _calls(win, "RUN_CMD", cmd="echo hi").splitlines()[0] == "cmd.exe /d /s /c echo hi"
    assert _calls(simulated["macos"], "SHELL_EXEC", cmd="echo hi").splitlines()[0] == "/bin/sh -c echo hi"


# ── closing an app by the program ELI opened ────────────────────────────────


def test_the_program_of_an_app_on_every_os():
    from eli.system.portable_app_control import AppCandidate, app_program
    assert app_program(AppCandidate("Settings", command=["gnome-control-center"])) == "gnome-control-center"
    assert app_program(AppCandidate("Spotify", command=["/usr/bin/flatpak", "run", "--branch=stable",
                                                        "--command=spotify", "com.spotify.Client", "@@u"])) == "spotify"
    assert app_program(AppCandidate("Firefox", command=["/snap/bin/firefox"])) == "firefox"
    assert app_program(AppCandidate("Editor", command=["env", "GDK_BACKEND=x11", "gedit"])) == "gedit"
    assert app_program(AppCandidate("VS Code", app_id=r"C:\Users\x\AppData\Local\Programs\Microsoft VS Code\Code.exe")) == "Code.exe"
    assert app_program(AppCandidate("Calculator", app_id="Microsoft.WindowsCalculator_8wekyb3d8bbwe!App")) == "Microsoft.WindowsCalculator"
    assert app_program(AppCandidate("Spotify", command=["open", "-a", "Spotify"])) == ""


@pytest.mark.skipif(not shutil.which("grep"), reason="needs grep -E, as pgrep reads the pattern")
def test_closing_settings_never_matches_gsd_xsettings():
    """"close settings" was refused live: pkill by the word "settings" also matched gsd-xsettings."""
    from eli.system.portable_app_control import _posix_program_pattern
    pattern = _posix_program_pattern("gnome-control-center")
    lines = ["/usr/bin/gnome-control-center", "gnome-control-center --overview",
             "/usr/libexec/gsd-xsettings", "/usr/libexec/gnome-control-center-search-provider",
             "playerctl -p gnome-control-center"]
    hit = subprocess.run(["grep", "-E", pattern], input="\n".join(lines), capture_output=True, text=True).stdout.split("\n")
    assert [h for h in hit if h] == lines[:2]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Linux close")
def test_closing_an_app_with_no_window_needs_force_and_then_ends_its_program(only_programs, running_program):
    """With no window or quit command to ask, a plain close used to end the app by a signal, which
    skips its "save your changes?". That is a forced close now, by the program it runs."""
    from eli.system import portable_app_control as pac
    only_programs(real=("pgrep", "kill"))          # no window tool, nothing else of this machine
    app = running_program("quillpad")
    r = pac.close_app("quillpad")
    assert not r["ok"] and r["needs_force"] and r["handled"] and app.poll() is None, r
    r = pac.close_app("quillpad", force=True)
    assert r["ok"], r
    assert app.wait(timeout=10) is not None


# ── the real Windows and macOS (their CI runners) ───────────────────────────


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("osacompile"), reason="macOS only")
def test_every_macos_script_compiles(tmp_path):
    from eli.integrations.media import system_session
    from eli.system import portable_app_control as pac
    from eli.utils import platform_compat as pc
    scripts = [("AppleScript", s) for s in pac._MACOS_SCRIPTS.values()]
    quoted_note = pc._applescript_text('a "quoted" note')
    scripts.append(("AppleScript", f'display notification "{quoted_note}" with title "ELI"'))
    scripts += [("JavaScript", system_session.macos_media_key_script(k)) for k in ("play-pause", "next", "previous")]
    for i, (lang, script) in enumerate(scripts):
        cp = subprocess.run(["osacompile", "-l", lang, "-o", str(tmp_path / f"s{i}.scpt"), "-e", script],
                            capture_output=True, text=True)
        assert cp.returncode == 0, (script, cp.stderr)


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@windows_only
def test_every_windows_script_parses_and_the_media_session_answers():
    from eli.integrations.media import system_session
    from eli.system import portable_app_control as pac
    from eli.utils import platform_compat as pc
    scripts = [system_session.windows_script(w) for w in system_session._WIN_BODY]
    scripts += [pc.WINDOWS_TOAST_SCRIPT, pc.windows_keys_script(0x11, 0x5B, 0x27),
                pac.WINDOWS_FOREGROUND_PROGRAM, pac.WINDOWS_MAXIMISE_FOREGROUND]
    scripts += [pac.windows_window_script(action) for action in pac.WINDOWS_WINDOW_ACTIONS]
    check = ("$e = $null; $null = [System.Management.Automation.Language.Parser]::ParseInput($env:ELI_PS_CHECKED, "
             "[ref]$null, [ref]$e); if ($e) { $e | ForEach-Object { $_.Message }; exit 1 }")
    for script in scripts:
        cp = pc.powershell(check, timeout=120, env={"ELI_PS_CHECKED": script})
        assert cp.returncode == 0, (script[:200], cp.stdout, cp.stderr)
    # the WinRT media session loads and answers on a real Windows (nothing is playing on a runner)
    now = system_session.info()
    assert now is None or isinstance(now, dict)
    assert re.match(r"^(ms-settings:|code\.cmd)", pc.WINDOWS_APP_CANDIDATES["sound settings"][0])


@windows_only
def test_powershell_output_and_values_reach_eli_as_they_are():
    """PowerShell wrote in the console's code page and ELI read another (accents and emoji changed), and
    names were pasted into scripts, so a $ or a quote in one was run as code."""
    from eli.utils import platform_compat as pc
    value = "Lecteur de médias ☕ $HOME `n 'single' \"double\""
    cp = pc.powershell("'Café déjà vu ☕'; $env:ELI_PS_SAID", timeout=120, env={"ELI_PS_SAID": value})
    assert cp.returncode == 0 and cp.stdout.splitlines() == ["Café déjà vu ☕", value], (cp.stdout, cp.stderr)
    exe = pc.powershell("(Get-Process -Id $PID).Path", timeout=120, winrt=True).stdout.strip()
    assert exe.lower().endswith("powershell.exe"), "WinRT needs Windows PowerShell"
    slow = pc.powershell("Start-Sleep -Seconds 600", timeout=5)
    assert slow.returncode == 1 and "did not finish" in slow.stderr
    assert pc.copy_to_clipboard("Café déjà vu ☕") is True and pc.get_clipboard() == "Café déjà vu ☕"


@windows_only
def test_bluetooth_on_windows_takes_the_address_as_a_value_and_says_what_windows_said():
    from eli.runtime import bt_platform as bp
    rc, out = bp._powershell("$env:ELI_BT_ADDR", values={"addr": "AABBCCDDEEFF"}, winrt=True)
    assert rc == 0 and out.strip() == "AABBCCDDEEFF"
    ok, said = bp.windows_bt_action("AA:BB:CC:DD:EE:FF", "pair")     # no such device near a runner
    assert ok is False and said


@pytest.fixture
def windows_program():
    """Start a real Windows program; all are ended after the test."""
    started = []

    def start(*argv):
        started.append(subprocess.Popen(list(argv)))
        return started[-1]
    yield start
    for proc in started:
        proc.kill()
        proc.wait()


def _until(check, seconds=60.0):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.25)
    return bool(check())


def _window_state(program: str) -> dict:
    """What Windows says of `program`'s window: minimised, maximised, in front."""
    from eli.system import portable_app_control as pac
    from eli.utils import platform_compat as pc
    cp = pc.powershell(pac._WINDOWS_USER32 + "$h = @(Get-Process -Name $env:ELI_PS_PROGRAM | Where-Object { "
                       "$_.MainWindowHandle -ne 0 })[0].MainWindowHandle; '{0} {1} {2}' -f [EliWin.User32]::IsIconic($h), "
                       "[EliWin.User32]::IsZoomed($h), ([EliWin.User32]::GetForegroundWindow() -eq $h)",
                       timeout=120, env={"ELI_PS_PROGRAM": program})
    minimised, maximised, front = (cp.stdout.split() + ["", "", ""])[:3]
    return {"minimised": minimised == "True", "maximised": maximised == "True", "in front": front == "True"}


@windows_only
def test_window_actions_on_windows_are_done_on_a_real_window(windows_program):
    """Each action said done when it was sent: ShowWindowAsync returns whether the window was visible, and
    Windows often refuses SetForegroundWindow."""
    from eli.system import portable_app_control as pac
    windows_program("notepad.exe")
    assert _until(lambda: pac.window_exists("notepad"))
    assert pac.minimize_app("notepad")["ok"] and _window_state("notepad")["minimised"]
    assert pac.maximize_app("notepad")["ok"] and _window_state("notepad")["maximised"]
    assert pac.focus_app("notepad")["ok"] and _window_state("notepad")["in front"]
    assert pac.active_window_matches("notepad")
    r = pac.close_app("notepad")
    assert r["ok"] is True, r
    assert not pac.window_exists("notepad")


_STUBBORN = ("Add-Type -AssemblyName System.Windows.Forms; $f = New-Object System.Windows.Forms.Form; "
             "$f.Text = 'Quillpad draft'; $f.add_FormClosing({ $_.Cancel = $true }); [void]$f.ShowDialog()")


@windows_only
def test_a_window_on_windows_that_stays_open_is_said_to_and_a_program_with_none_needs_force(windows_program):
    """Windows said "Closed" as soon as it had asked, over a window asking whether to save; and a program
    with no window was asked nothing and needs a forced close."""
    from eli.system import portable_app_control as pac
    windows_program("powershell", "-NoProfile", "-Command", _STUBBORN)      # found by its title
    assert _until(lambda: pac.window_exists("quillpad"))
    r = pac.close_app("quillpad")
    assert r["ok"] is False and r["asked_to_close"] and r["still_open"] == 1, r
    assert pac.window_exists("quillpad")
    windows_program("ping", "-n", "600", "127.0.0.1")
    r = pac.close_app("ping")
    assert r["ok"] is False and r.get("needs_force"), r


@windows_only
def test_the_start_menu_is_listed_and_its_time_kept():
    from eli.system import portable_app_control as pac
    apps = pac.iter_installed_apps()
    assert any(a.app_id for a in apps), "Get-StartApps listed nothing"
    taken = pac._timings()["list"][pac._START_MENU]
    assert taken and pac.wait_bound("list", pac._START_MENU) == pac._WAIT_FACTOR * max(taken)
