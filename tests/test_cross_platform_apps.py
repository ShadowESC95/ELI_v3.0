"""Behaviour lock: ELI resolves apps/terminals on EVERY OS, not just Ubuntu/GNOME.

Every role used to be a single hardcoded name per platform, which silently
assumed one distro and one OS release:

* Linux  — `x-terminal-emulator` is a Debian alternatives symlink and the
  gnome-*/gedit/eog names are GNOME-only; none exist on a stock Arch/KDE box.
* macOS  — "System Settings" is Ventura (13)+; Monterey and older have
  "System Preferences", and `open -a "System Settings"` fails there. Bundles are
  also not on PATH, so shutil.which() is the wrong existence test entirely.
* Windows— `wt.exe` ships with 11 but not with a stock 10.

`shutil.which(...) -> None -> return False` made those failures silent, so the
lock is: each role resolves to something actually installed on the host.
"""

import sys

import pytest

from eli.utils import platform_compat as pc
import shutil


sh_programs = pytest.mark.skipif(sys.platform == "win32", reason="POSIX stand-in programs")


def _only(*known):
    return lambda name: f"/usr/bin/{name}" if name in known else None


def test_linux_terminals_cover_non_debian_desktops():
    names = pc.LINUX_APP_CANDIDATES["terminal"]
    for arch_common in ("alacritty", "kitty", "foot", "konsole", "xterm"):
        assert arch_common in names, f"{arch_common} missing — breaks Arch/minimal WM"
    assert len(names) > 1, "a single terminal name is a Debian assumption"


def test_linux_roles_are_not_gnome_only():
    for role, gnome_only in (("calculator", "gnome-calculator"),
                             ("settings", "gnome-control-center"),
                             ("photos", "eog"),
                             ("music", "rhythmbox")):
        names = pc.LINUX_APP_CANDIDATES[role]
        assert len(names) > 1 and names != (gnome_only,), f"{role} is GNOME-only"


def test_arch_package_names_are_known():
    """Arch names differ from Debian's for the same app."""
    assert "code-oss" in pc.LINUX_APP_CANDIDATES["vscode"]
    assert "chromium" in pc.LINUX_APP_CANDIDATES["chromium"]
    assert "google-chrome-stable" in pc.LINUX_APP_CANDIDATES["chrome"]


def test_linux_resolves_to_an_installed_terminal(as_host, monkeypatch):
    """A KDE/Arch box with only konsole must still resolve a terminal."""
    as_host("linux")
    monkeypatch.setattr(shutil, "which", _only("konsole"))
    assert pc.installed_for_role("terminal") == ["konsole"]


def test_linux_terminal_argv_uses_the_installed_terminal(as_host, monkeypatch):
    as_host("linux")
    monkeypatch.setattr(shutil, "which", _only("foot"))
    assert pc.terminal_argv(["bash", "-lc", "echo hi"]) == ["foot", "bash", "-lc", "echo hi"]


def test_linux_terminal_argv_is_none_when_nothing_installed(as_host, monkeypatch):
    as_host("linux")
    monkeypatch.setattr(shutil, "which", lambda n: None)
    assert pc.terminal_argv(["bash"]) is None


def test_macos_settings_falls_back_on_older_releases(as_host, monkeypatch):
    """Monterey and older: `open -a "System Settings"` fails; use Preferences."""
    as_host("macos")
    monkeypatch.setattr(pc, "_macos_app_exists", lambda n: n == "System Preferences")
    assert pc.installed_for_role("settings") == ["System Preferences"]


def test_macos_settings_prefers_modern_name_when_present(as_host, monkeypatch):
    as_host("macos")
    monkeypatch.setattr(pc, "_macos_app_exists", lambda n: n == "System Settings")
    assert pc.installed_for_role("settings") == ["System Settings"]


def test_macos_music_falls_back_to_itunes(as_host, monkeypatch):
    as_host("macos")
    monkeypatch.setattr(pc, "_macos_app_exists", lambda n: n == "iTunes")
    assert pc.installed_for_role("music") == ["iTunes"]


def test_macos_apps_are_not_probed_on_path(monkeypatch):
    """which("Safari") is always None — a PATH probe would call every app missing."""
    monkeypatch.setattr(shutil, "which", lambda n: None)
    monkeypatch.setattr(pc, "_macos_app_exists", lambda n: n == "Safari")
    assert pc.app_exists("Safari", "macos") is True
    assert pc.app_exists("Nonexistent App", "macos") is False


def test_macos_terminal_covers_third_party():
    assert "iTerm" in pc.MACOS_APP_CANDIDATES["terminal"]


def test_windows_terminal_falls_back_without_windows_terminal(as_host, monkeypatch):
    as_host("windows")
    monkeypatch.setattr(pc, "find_program", _only("powershell.exe"))
    assert pc.installed_for_role("terminal") == ["powershell.exe"]


def test_windows_terminal_prefers_wt_when_present(as_host, monkeypatch):
    as_host("windows")
    monkeypatch.setattr(shutil, "which", _only("wt.exe", "powershell.exe"))
    assert pc.installed_for_role("terminal")[0] == "wt.exe"


def test_windows_uri_handlers_need_no_path_entry():
    """ms-settings: is a protocol handler — which() would call it missing."""
    assert pc.app_exists("ms-settings:", "windows") is True
    assert pc.app_exists("ms-photos:", "windows") is True


def test_windows_exe_resolves_with_or_without_suffix(monkeypatch):
    monkeypatch.setattr(shutil, "which", _only("code"))
    assert pc.app_exists("code.exe", "windows") is True


def test_windows_terminal_argv_falls_back_to_cmd(as_host, monkeypatch):
    as_host("windows")
    monkeypatch.setattr(pc, "find_program", _only("cmd.exe"))
    argv = pc.terminal_argv(["echo", "hi"])
    assert argv and argv[0] == "cmd.exe"


@pytest.mark.parametrize("platform", ["linux", "macos", "windows", "android", "bsd"])
def test_every_platform_has_candidates_for_each_role(platform):
    table = pc.APP_CANDIDATES_BY_PLATFORM[platform]
    assert table, f"{platform} has no app candidates"
    for role, names in table.items():
        assert isinstance(names, tuple) and names, f"{platform}.{role} empty"


def test_known_aliases_still_resolve():
    from eli.execution.app_aliases import role_of
    assert pc.ANDROID_APP_CANDIDATES["terminal"][0] == "com.termux"
    assert pc.WINDOWS_APP_CANDIDATES[role_of("vs code")][0] == "code.cmd"
    assert pc.normalize_platform("arch") == "linux"
    assert pc.normalize_platform("manjaro") == "manjaro"


def test_first_available_returns_none_when_nothing_exists(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda n: None)
    assert pc.first_available("nope-a", "nope-b", platform_name="linux") is None


def test_windows_user_folders_are_where_windows_has_them(as_host, monkeypatch):
    """%USERPROFILE%\\Desktop, \\Documents and \\Pictures were assumed; once OneDrive backs them up,
    or the user moves them, they are elsewhere, and ELI saved and looked in folders not in use."""
    from pathlib import Path
    from eli.licensing._sdk import machine
    as_host("windows")
    moved = {"{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}": r"D:\Cloud\Desktop",
             "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}": r"D:\Cloud\Documents",
             "{33E28130-4E1E-4676-835A-98395C3BC3BB}": r"D:\Cloud\Pictures"}
    monkeypatch.setattr(machine, "_windows_known_folder", lambda guid: Path(moved[guid]) if guid in moved else None)
    dirs = pc.user_dirs()
    assert (dirs["desktop"], dirs["documents"], dirs["pictures"]) == tuple(str(Path(p)) for p in moved.values())
    assert dirs["music"] == str(Path.home() / "Music"), "a folder Windows has no record of is the usual one"
    assert pc.user_pictures_dir() == Path(r"D:\Cloud\Pictures")
    assert pc.known_user_dir("my documents folder") == str(Path(r"D:\Cloud\Documents"))


def test_linux_user_folders_still_come_from_xdg(as_host, monkeypatch):
    as_host("linux")
    monkeypatch.setenv("XDG_DESKTOP_DIR", "/srv/someone/Bureau")
    assert pc.user_dirs()["desktop"] == "/srv/someone/Bureau"


@sh_programs
def test_a_browser_or_editor_is_looked_for_the_way_this_os_keeps_them(as_host, monkeypatch, tmp_path):
    """The diagnosis of a page or an editor that would not open looked for Linux programs and offered apt whatever
    the OS, so on Windows ELI said nothing was installed and offered a Linux install."""
    from eli.runtime import grounded_remediation as gr
    from eli.utils import programs
    as_host("windows")
    monkeypatch.setattr(programs, "program_dirs", lambda: [])   # PATH below is this PC's: a Mac has a Firefox of its own,
    monkeypatch.setattr(programs, "_app_bundle", lambda tool: None)   # in Homebrew's folder and as an app
    for name in ("msedge.exe", "notepad.exe", "winget"):
        tool = tmp_path / name
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    browser, editor = gr.diagnose_browser("https://example.org"), gr.diagnose_ide_generic()
    assert browser["ok"] and "msedge.exe" in " ".join(browser["evidence"]), browser
    assert editor["ok"] and "notepad.exe" in " ".join(editor["evidence"]), editor
    (tmp_path / "msedge.exe").unlink()
    missing = gr.diagnose_browser()
    assert not missing["ok"] and [o["source"] for o in missing["repair_options"]] == ["winget"], missing
    assert "Mozilla.Firefox" in missing["repair_options"][0]["command"]


def test_the_router_finds_a_folder_where_the_machine_keeps_it_now(as_host, monkeypatch, tmp_path):
    """The router read the folders once, when it was imported, and in place of a failure used English names under
    the home folder: a folder moved, or named in another language, afterwards was looked for where it was not."""
    from eli.execution.router_enhanced import route
    as_host("linux")
    music = tmp_path.resolve() / "Musik"
    monkeypatch.setenv("XDG_MUSIC_DIR", str(music))
    assert route("list the files in my music folder")["args"]["path"] == str(music)
    assert route("list the files in music/live")["args"]["path"] == str(music / "live")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only: its known folders")
def test_windows_has_its_desktop_on_record():
    from pathlib import Path
    found = pc._windows_user_dir("desktop")
    assert found and Path(found).is_dir(), found


def test_only_the_apps_named_in_eli_allowed_apps_are_opened(tmp_path, monkeypatch):
    """ELI_ALLOWED_APPS was read and never checked: whoever set it to keep ELI to a few apps got every app opened."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_ALLOWED_APPS", "calculator, text editor")
    from eli.core.full_control import set_full_control
    from eli.execution.effectors._base import _get_security_manager
    from eli.execution.executor_enhanced import execute
    from eli.runtime import pending_proposal
    refused = execute("OPEN_APP", {"name": "kstars"})
    assert refused["ok"] is False and refused.get("blocked") and "ELI_ALLOWED_APPS" in refused["content"], refused
    assert pending_proposal.get_pending_proposal() is None, "an app ELI may not open was offered for install"
    sm = _get_security_manager()
    assert sm.is_app_allowed("Text  Editor") and sm.is_app_allowed("calc", "calculator")
    assert not sm.is_app_allowed("kstars", "kstars")
    set_full_control(True)
    assert sm.is_app_allowed("kstars")
    set_full_control(False)
    monkeypatch.delenv("ELI_ALLOWED_APPS")
    assert _get_security_manager().is_app_allowed("kstars"), "with no list every app may be opened"


@sh_programs
@pytest.mark.launches_apps
def test_an_app_said_by_the_name_every_os_shares_opens_this_os_app_for_it(tmp_path, monkeypatch, as_host, only_programs):
    """"open task manager" on a Linux desktop: no installed app has that name, and the role it stands for was looked up
    as "task manager", which no OS's app table has, so the system monitor that is installed stayed shut and an install
    was offered."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    as_host("linux")
    progs = only_programs(kept=("gnome-system-monitor",))
    from eli.execution.executor_enhanced import execute
    out = execute("OPEN_APP", {"name": "task manager"})
    for child in list(pc._DETACHED):
        child.wait(timeout=60)
    assert out["ok"] and out.get("opened") == "gnome-system-monitor", out
    assert [r[0] for r in progs.ran()] == ["gnome-system-monitor"]


def _program(progs, name: str, body: str) -> None:
    """A stand-in `name` on the only_programs PATH that runs `body` (sh)."""
    path = progs.bin / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@sh_programs
@pytest.mark.launches_apps
@pytest.mark.parametrize("does, is_open, said", [("exec sleep 600", True, "it is running"), ("exit 1", False, "closed straight away")])
def test_a_program_that_is_no_listed_app_opens_by_its_name(own_stores, as_host, only_programs, does, is_open, said):
    as_host("linux")
    progs = only_programs(real=("sleep",))
    _program(progs, "seedling-planner", does)
    from eli.execution.executor_enhanced import execute
    out = execute("OPEN_APP", {"name": "seedling-planner"})
    for child in list(pc._DETACHED):
        child.kill()
        child.wait(timeout=60)
    assert out["ok"] is is_open and said in out["content"], out


@pytest.mark.parametrize("host, expected", [("linux", True), ("bsd", True), ("macos", False),
                                            ("windows", False), ("android", False)])
def test_a_bsd_desktop_is_the_freedesktop_one_linux_is(as_host, host, expected):
    """Notifications, the clipboard, xdg-open, MPRIS, menu entries and the sound server were Linux's alone: a
    FreeBSD desktop, which has the same programs, got none of them."""
    as_host(host)
    assert pc.freedesktop() is expected


@sh_programs
def test_a_notification_that_notify_send_cannot_show_goes_over_d_bus(as_host, only_programs):
    """notify-send with no notification daemon failed and the notification was said to be shown."""
    as_host("bsd")
    progs = only_programs(kept=("gdbus",))
    _program(progs, "notify-send", "exit 1")
    assert pc.notify("Seedlings", "Water the seedlings") is True
    assert [r[0] for r in progs.ran()] == ["gdbus"]


@sh_programs
@pytest.mark.parametrize("session, first", [("x11", "xclip"), ("wayland", "wl-copy")])
def test_the_clipboard_goes_on_to_the_next_program_when_one_fails(as_host, only_programs, monkeypatch, session, first):
    """The first clipboard program installed was the only one tried: wl-copy in an X11 session failed and
    xclip, installed beside it, was never run."""
    as_host("linux")
    for name in ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", session)
    progs = only_programs(kept=("xsel",))
    _program(progs, "wl-copy", "exit 1")
    _program(progs, "xclip", "exit 1")
    assert [argv[0] for argv in pc.clipboard_tools(write=True)][0] == first
    assert pc.copy_to_clipboard("the greenhouse code") is True
    assert [r[0] for r in progs.ran()] == ["xsel"]


def test_a_desktop_with_no_clipboard_program_is_told_which_one_to_install(as_host, only_programs, monkeypatch):
    from eli.perception import os_controller as oc
    as_host("linux")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    only_programs()
    r = oc.set_clipboard("the greenhouse code")
    assert r["ok"] is False and r["reason"] == "missing_tools"
    assert r["missing_tools"] == ["wl-copy"] and r["packages"] == {"wl-copy": "wl-clipboard"}


@sh_programs
def test_a_volume_reader_with_no_figure_goes_on_to_the_next(as_host, only_programs):
    """pactl that printed no volume ended the reading, and amixer was never asked."""
    as_host("linux")
    progs = only_programs()
    _program(progs, "pactl", "echo 'Connection failure: Connection refused'")
    _program(progs, "amixer", "echo \"  Front Left: Playback 41 [64%] [on]\"")
    assert pc.get_volume() == 64


@sh_programs
def test_mute_is_turned_over_by_whichever_volume_program_is_here(as_host, only_programs, tmp_path):
    """It asked pactl alone: with PipeWire's wpctl, on Windows and on a Mac it was "unavailable"."""
    from eli.integrations.mpris import playerctl_backend as pb
    as_host("linux")
    asked = tmp_path / "asked"
    progs = only_programs()
    _program(progs, "wpctl", f'echo "$@" >> "{asked}"')
    assert pb.toggle_mute()["ok"] is True
    assert asked.read_text().split() == ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"]


@sh_programs
def test_no_volume_program_names_the_one_to_install(as_host, only_programs):
    """"volume up" said no program was available and offered nothing; one that is there and refuses is not called missing."""
    from eli.execution.effectors.system_helpers import volume_fallback
    as_host("linux")
    progs = only_programs()
    for asked in ("up", "mute", "get"):
        out = volume_fallback(asked)
        assert out["ok"] is False and out["missing_tools"] == ["pactl"] and out["packages"] == {"pactl": "pulseaudio-utils"}
    _program(progs, "wpctl", "exit 1")
    out = volume_fallback("up")
    assert out["ok"] is False and "missing_tools" not in out


@sh_programs
def test_a_desktop_under_its_own_name_gets_the_icons_and_one_turned_off_does_not(monkeypatch, tmp_path, as_host):
    from eli.runtime import desktop_launchers as dl
    as_host("linux")
    home = tmp_path / "home"
    (home / "Bureau").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DESKTOP_DIR", "$HOME/Bureau")
    assert home / "Bureau" in dl._desktop_search_dirs()
    monkeypatch.setenv("XDG_DESKTOP_DIR", "$HOME/")
    assert [d for d in dl._desktop_search_dirs() if d.resolve() == home.resolve()] == []


def test_an_app_a_store_installed_is_found_where_the_system_says(monkeypatch, tmp_path, as_host):
    """Only two folders were looked in, so an app from Flatpak or Snap had no menu entry as far as ELI knew."""
    from eli.runtime.grounded_remediation import _desktop_hits
    as_host("linux")
    entry = tmp_path / "flatpak" / "applications" / "org.Harbour.Chart.desktop"
    entry.parent.mkdir(parents=True)
    entry.write_text("[Desktop Entry]\nName=Chart\n")
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "flatpak"))
    assert _desktop_hits("chart") == [str(entry)]


@pytest.fixture
def harbour(tmp_path, monkeypatch):
    """Two installed apps started by one program and one with a program of its own, and that program running or not."""
    import os
    import subprocess
    if not sys.platform.startswith("linux"):
        pytest.skip("the apps are set up the way a freedesktop desktop lists them")
    apps, programs = tmp_path / "share" / "applications", tmp_path / "bin"
    apps.mkdir(parents=True), programs.mkdir()
    for program in ("zz-harbour", "zzsuite"):
        (programs / program).write_text("#!/bin/sh\nread wait\n")
        (programs / program).chmod(0o755)
    for name, run in (("Zz Harbour", "zz-harbour"), ("Zzsuite Letters", "zzsuite --letters"), ("Zzsuite Sums", "zzsuite --sums")):
        (apps / f"{name.lower().replace(' ', '-')}.desktop").write_text(f"[Desktop Entry]\nName={name}\nExec={programs / run}\n")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "share"))
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")
    started = []

    def start(program):
        started.append(subprocess.Popen([str(programs / program)], stdin=subprocess.PIPE))
        return started[-1]
    yield start
    for process in started:
        process.stdin.close()
        process.wait()


def test_whether_an_app_is_open_is_read_from_what_runs(harbour):
    """"Is it open or closed at this moment?" was answered from the talk, wrongly, four times running."""
    from eli.execution.executor_enhanced import execute
    from eli.execution.router_enhanced import route
    from eli.execution.routing.apps import apps_line
    from eli.system.portable_app_control import app_state, apps_running
    asked = route("is Zz Harbour open or closed at this moment?")
    assert (asked["action"], asked["args"]) == ("APP_STATUS", {"name": "Zz Harbour"})
    assert app_state("zz harbour") == {"name": "Zz Harbour", "running": False, "installed": True}
    assert execute("APP_STATUS", {"name": "zz harbour"})["response"] == "Zz Harbour isn't running."
    process = harbour("zz-harbour")
    assert app_state("Zz Harbour")["running"] and "Zz Harbour" in apps_running()
    assert execute("APP_STATUS", {"name": "zz harbour"})["response"] == "Zz Harbour is running."
    assert "Zz Harbour is running" in apps_line("NO! Zz Harbour is CLOSED!!!")
    process.stdin.close(), process.wait()
    assert not app_state("Zz Harbour")["running"] and "Zz Harbour" not in apps_running()


def test_an_app_that_shares_its_program_is_not_said_to_run_on_the_strength_of_it(harbour):
    from eli.system.portable_app_control import app_state
    harbour("zzsuite")
    assert app_state("Zzsuite Letters")["running"] is None and app_state("Zzsuite Sums")["running"] is None


@pytest.mark.parametrize("said, action", [
    ("what apps are running", "APP_STATUS"), ("can you check if firefox is running", "APP_STATUS"),
    ("did firefox close?", "APP_STATUS"), ("are firefox and steam open?", "APP_STATUS"),
    ("is the door open", "CHAT"), ("is the shop open now?", "CHAT"), ("is my file open", "CHAT"), ("is chrome up to date", "CHAT"),
    ("is the test still running", "CHAT"), ("is the case closed", "CHAT"), ("launch the app", "CHAT"),
])
def test_only_a_question_about_an_app_asks_what_runs(said, action):
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == action
