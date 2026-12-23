"""Desktop input and app-launch must not leak, and must work off X11.

Three defects from the live session logs, all in the same family -- a
convenience library used on a path where a subprocess is both safer and more
capable:

  * `platform.key_press()` and `type_text()` tried pyautogui FIRST on every
    platform with no native fallback in the function at all. On Linux that
    routes every keystroke through Xlib, which leaked a display socket and two
    file handles per call (the `Xlib/xauth.py ResourceWarning: unclosed file`
    entries), and under Wayland pyautogui cannot inject input at all, so there
    was no working path. MOUSE_CONTROL was already fixed to prefer native
    tools; this is the other half of the same feature.
  * `_popen()` discarded the Popen handle while the child was still running:
    "ResourceWarning: subprocess <pid> is still running" on every app launch.
    Worse than the warning, nothing ever reaped the child, so finished
    launches accumulated as zombies.
"""
import subprocess
import sys
from pathlib import Path

import pytest

from eli.utils import platform_compat as pc
from eli.system import portable_app_control as pac


# ── keyboard: native tools first on Linux, in the session's order ───────────
def test_keys_and_combinations_reach_the_window_in_focus(x_display):
    x_display.window()
    before = set(sys.modules)
    assert pc.key_press("Return") and pc.key_press("cmdorctrl+shift+tab") and pc.key_press("ctrl++")
    assert x_display.presses() == [("key", "Return"), ("key", "Control_L"), ("key", "Shift_L"), ("key", "Tab"),
                                   ("key", "Control_L"), ("key", "Shift_L"), ("key", "equal")]
    assert not {m for m in set(sys.modules) - before if m.startswith("pyautogui")}, \
        "pyautogui (Xlib handles that leak) was used where xdotool could press it"


def test_typed_text_reaches_the_window(x_display):
    x_display.window()
    assert pc.type_text("-hi")          # a leading dash is text, not an option to the tool
    assert [k for _kind, k in x_display.presses()] == ["minus", "h", "i"]


def test_a_key_that_is_no_key_is_not_reported_pressed(x_display):
    """xdotool and ydotool both exit 0 on a key name they do not know, having pressed nothing."""
    x_display.window()
    assert pc.key_press("ctrl+nosuchkey") is False and pc.key_press("nosuchkey") is False
    assert x_display.presses() == []


def test_with_no_native_tool_pyautogui_presses_the_combination_together(x_display, monkeypatch, tmp_path):
    """pyautogui.press("ctrl+l") presses nothing, and every shortcut once did nothing where it was used."""
    x_display.window()
    monkeypatch.setenv("PATH", str(tmp_path))       # no xdotool or ydotool to be found
    assert pc.native_input_tools() == []
    assert pc.key_press("ctrl+l") is True
    assert x_display.presses() == [("key", "Control_L"), ("key", "l")]
    assert pc.key_press("ctrl+nosuchkey") is False and x_display.presses() == []


def test_the_input_tools_follow_the_one_session_rule(monkeypatch):
    """The input tool had its own rule (WAYLAND_DISPLAY first), so an X11 session that also carried
    WAYLAND_DISPLAY typed through ydotool while the window tools and the clipboard used X11."""
    import shutil
    if not (shutil.which("xdotool") and shutil.which("ydotool")) or pc.old_ydotool():
        pytest.skip("needs xdotool and a ydotool of 1.0 or newer installed")
    for env, first in (({"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, "xdotool"),
                       ({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"}, "ydotool"),
                       ({"WAYLAND_DISPLAY": "wayland-0"}, "ydotool"),
                       ({"DISPLAY": ":0"}, "xdotool"), ({}, "xdotool")):
        for name in ("XDG_SESSION_TYPE", "WAYLAND_DISPLAY", "DISPLAY"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        assert pc.native_input_tools()[0] == first, env
        assert (pac.display_server() == "wayland") == (first == "ydotool"), env


def test_ydotool_is_given_kernel_key_codes_from_the_keyboard_map(monkeypatch):
    """ydotool 1.0 takes <code>:<1|0>; a key name it reads as a delay, and exits 0 having pressed nothing."""
    monkeypatch.setenv("XKB_DEFAULT_LAYOUT", "us")
    pc._keysym_codes.cache_clear()
    try:
        names = pc.combo_keysyms(pc._combo_parts("ctrl+L"))
        assert names == ["Control_L", "l"]
        # KEY_LEFTCTRL 29, KEY_L 38, KEY_LEFTSHIFT 42, KEY_ENTER 28 (linux/input-event-codes.h)
        assert pc.kernel_key_events(names) == ["29:1", "38:1", "38:0", "29:0"]
        assert pc.kernel_key_events(pc.combo_keysyms(["L"])) == ["42:1", "38:1", "38:0", "42:0"]
        assert pc.kernel_key_events(pc.combo_keysyms(["enter"])) == ["28:1", "28:0"]
        assert pc.kernel_key_events(["nosuchkey"]) is None
    finally:
        pc._keysym_codes.cache_clear()


def test_a_ydotool_too_old_for_elis_commands_is_left_out():
    """Ubuntu 24.04 and Debian 12 ship ydotool 0.1.8, which takes none of the 1.0 commands ELI sends
    (key codes, button masks, the wheel): it is not used, and the advice says which version is needed."""
    import shutil
    import subprocess
    if not shutil.which("ydotool"):
        pytest.skip("needs ydotool installed")
    said = subprocess.run(["ydotool"], capture_output=True, text=True, timeout=8)
    old = "recorder" in (said.stdout + said.stderr).split()     # the tool's own command list
    assert ("ydotool" in pc.native_input_tools()) is not old
    assert ("1.0 or newer" in pc.no_pointer_tool_advice("linux", "wayland")) is old


@pytest.mark.parametrize("key,mac,other", [
    ("ctrl+l", ["ctrl", "l"], ["ctrl", "l"]),
    ("Control+Shift+Tab", ["ctrl", "shift", "tab"], ["ctrl", "shift", "tab"]),
    ("ctrl++", ["ctrl", "+"], ["ctrl", "+"]),
    ("cmdorctrl+w", ["command", "w"], ["ctrl", "w"]),
    ("super+d", ["command", "d"], ["win", "d"]),
    ("Return", ["return"], ["return"]),
])
def test_pyautogui_gets_the_platforms_own_key_names(key, mac, other):
    assert pc.key_combo(key, macos=True) == mac and pc.key_combo(key, macos=False) == other


@pytest.mark.parametrize("word,keysym", [
    ("enter", "Return"), ("escape", "Escape"), ("pageup", "Page_Up"),
    ("backspace", "BackSpace"), ("space", "space"), ("a", "a"),
])
def test_key_words_map_to_x_keysyms(word, keysym):
    """xdotool/ydotool take keysyms, not the lowercase words pyautogui accepts."""
    assert pc._xkey(word) == keysym


def test_empty_key_is_rejected():
    assert pc.key_press("") is False
    assert pc.type_text("") is False


# ── app launch: no warning, no zombies ─────────────────────────────────────
@pytest.mark.launches_apps
def test_launched_children_are_tracked_and_reaped():
    before = pac._reap_launched()
    assert pac._popen(["true"]) is True
    # The handle is retained while the child lives, which is what makes the
    # warning legitimate to silence rather than suppressed.
    assert len(pac._LAUNCHED) >= 1
    import time
    for _ in range(40):
        if pac._reap_launched() <= before:
            break
        time.sleep(0.05)
    assert pac._reap_launched() <= before, "finished child was never reaped"


def test_popen_emits_no_resource_warning():
    """The live log showed this on every OPEN_APP."""
    proc = subprocess.run(
        [sys.executable, "-W", "error::ResourceWarning", "-c",
         "import gc, time\n"
         "from eli.system.portable_app_control import _popen, _reap_launched\n"
         "[_popen(['true']) for _ in range(4)]\n"
         "gc.collect(); time.sleep(0.4); gc.collect()\n"
         "_reap_launched()\n"
         "print('ok')\n"],
        cwd=str(Path(__file__).resolve().parents[1]),
        capture_output=True, timeout=180,
    )
    err = proc.stderr.decode("utf-8", "replace")
    assert "ResourceWarning" not in err, err[-400:]
    assert proc.returncode == 0, err[-400:]


def test_tracking_list_is_bounded():
    """A pathological loop must not grow the handle list without limit."""
    assert pac._MAX_TRACKED_LAUNCHES <= 256
    for _ in range(pac._MAX_TRACKED_LAUNCHES + 20):
        pac._LAUNCHED.append(type("P", (), {"poll": lambda self: None})())
    pac._reap_launched()
    assert len(pac._LAUNCHED) <= pac._MAX_TRACKED_LAUNCHES
    pac._LAUNCHED.clear()
