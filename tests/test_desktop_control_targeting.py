"""Behaviour locks for desktop control acting on the thing the user named.

Every case here is a defect observed in a live 2.3.15 session:

  * "maximise prime video" maximised the terminal. The router extracted
    window_name="prime video" correctly; the executor's MAXIMISE_WINDOW branch
    never read args at all and ran `wmctrl -r :ACTIVE:` unconditionally.
    MINIMISE_WINDOW, twelve lines above it, did read the name — the two halves
    of window control had drifted apart.
  * "open a browser on KITE" and "open browser KITE" were captured whole as app
    names and answered with "not installed on this machine — would you like me
    to download it?". OPEN_BROWSER has accepted a query all along; three
    separate matchers claimed the phrase first.
  * "click enter", "click enter button" and "move cursor right" moved nothing
    while the executor reported success for all three: unrecognised actions
    fell into an `else` that returned ok=True without touching the mouse,
    clicks required both x and y, relative movement was never implemented,
    and "enter" is a key that had arrived in the mouse-button slot.
"""
from pathlib import Path

import pytest

from eli.execution import router_enhanced as router
from eli.execution import executor_enhanced as ex
from eli.system import portable_app_control as pac
from eli.execution.router_enhanced import route


def _route(text: str) -> dict:
    out = router.route(text)
    assert isinstance(out, dict) and "action" in out, f"{text!r} -> {out!r}"
    return out


# ── a browser request is a browser request ─────────────────────────────────
@pytest.mark.parametrize("phrase,query", [
    ("open a browser on KITE", "kite"),
    ("open browser KITE", "kite"),
    ("open a web browser on quantum field theory", "quantum field theory"),
    ("open browser for quantum mechanics", "quantum mechanics"),
    ("open the browser and search KITE", "kite"),
])
def test_browser_with_a_subject_opens_a_search(phrase, query):
    out = _route(phrase)
    assert out["action"] == "OPEN_BROWSER", f"{phrase!r} -> {out['action']}"
    assert (out.get("args") or {}).get("query", "").lower() == query


@pytest.mark.parametrize("phrase", ["open browser", "open the browser", "open a browser"])
def test_bare_browser_opens_the_default_browser(phrase):
    out = _route(phrase)
    assert out["action"] == "OPEN_BROWSER", f"{phrase!r} -> {out['action']}"
    assert not (out.get("args") or {}).get("query")


@pytest.mark.parametrize("phrase", [
    "open a browser on KITE", "open browser KITE", "open browser",
    "open a web browser on quantum field theory",
])
def test_browser_requests_never_become_app_installs(phrase):
    """The observed failure was an offer to install a program called
    'a browser on kite'."""
    out = _route(phrase)
    assert out["action"] != "OPEN_APP", f"{phrase!r} still routes to OPEN_APP"


# ── things that must keep working ──────────────────────────────────────────
@pytest.mark.parametrize("phrase,action", [
    ("open firefox", "OPEN_APP"),
    ("open spotify", "OPEN_APP"),
    ("open a terminal", "OPEN_APP"),
    ("open camera", "OPEN_APP"),
    ("open steam", "OPEN_APP"),
    ("open downloads", "OPEN_FILE_SYSTEM"),
    ("open home folder", "OPEN_FILE_SYSTEM"),
    ("open the trash", "OPEN_FILE_SYSTEM"),
    ("open github.com", "OPEN_URL"),
])
def test_other_open_targets_are_unchanged(phrase, action):
    assert _route(phrase)["action"] == action, f"{phrase!r} regressed"


def test_named_browsers_still_launch_as_apps():
    """'open firefox' is an app launch; only the generic word is a surface."""
    out = _route("open firefox")
    assert out["action"] == "OPEN_APP"
    assert "firefox" in str(out.get("args"))


# ── window control, on a real window manager ───────────────────────────────
_MAXIMISED = {"_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ"}


def test_maximise_acts_on_the_named_window_only(x_desktop):
    notes = x_desktop.app_window("Quillpad Notes", "Quillpad")
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    res = ex.execute("MAXIMISE_WINDOW", {"window_name": "quillpad notes"})
    assert res.get("ok") is True, res
    assert x_desktop.until(lambda: _MAXIMISED <= x_desktop.state(notes))
    assert not x_desktop.state(other) & _MAXIMISED


@pytest.mark.parametrize("key", ["name", "target", "app", "window_name", "window"])
def test_maximise_reads_every_target_key_the_router_emits(x_desktop, key):
    notes = x_desktop.app_window("Quillpad Notes", "Quillpad")
    x_desktop.app_window("Ledgerly", "Ledgerly")
    ex.execute("MAXIMISE_WINDOW", {key: "quillpad"})
    assert x_desktop.until(lambda: _MAXIMISED <= x_desktop.state(notes)), f"args[{key!r}] ignored"


def test_a_named_window_that_is_not_open_maximises_nothing(x_desktop):
    """Acting on a different window than the one named is the defect itself."""
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    res = ex.execute("MAXIMISE_WINDOW", {"window_name": "quillpad notes"})
    assert res.get("ok") is False, res
    assert "quillpad notes" in str(res.get("content", "")).lower()
    assert not x_desktop.state(other) & _MAXIMISED


@pytest.mark.parametrize("bare", [{}, {"name": ""}, {"name": "current window"}, {"name": "it"}, {"name": "this"}])
def test_bare_maximise_means_the_active_window(x_desktop, bare):
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    notes = x_desktop.app_window("Quillpad Notes", "Quillpad")
    assert x_desktop.until(lambda: x_desktop.active() == notes.id)
    assert ex.execute("MAXIMISE_WINDOW", bare).get("ok") is True
    assert x_desktop.until(lambda: _MAXIMISED <= x_desktop.state(notes))
    assert not x_desktop.state(other) & _MAXIMISED


def test_a_window_is_found_by_class_or_title_not_by_the_machine_it_runs_on(x_desktop):
    import socket
    x_desktop.app_window("Quillpad Notes", "Quillpad")
    assert pac.window_exists("quillpad") and pac.window_exists("Quillpad Notes")
    assert not pac.window_exists("ledgerly")
    assert not pac.window_exists(socket.gethostname()), "every window matched the host name in wmctrl's listing"


def test_a_player_is_found_by_its_class_when_its_title_is_the_track(x_desktop):
    """Media players put the track in the title; WM_CLASS stays the app's."""
    player = x_desktop.app_window("Harbour Lights - Night Ferry", "Quillpad")
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    assert x_desktop.until(lambda: x_desktop.active() == other.id)
    assert pac.focus_app("quillpad")["ok"]
    assert x_desktop.until(lambda: x_desktop.active() == player.id)
    assert pac.active_window_matches("quillpad") and pac.active_window_matches("night ferry")
    assert not pac.active_window_matches("ledgerly")
    assert pac.focus_app("ledgerly notes app")["ok"] is False


def test_with_no_window_manager_a_window_is_still_found(x_display):
    x_display.app_window("Quillpad Notes", "Quillpad")
    assert pac.window_exists("quillpad") and not pac.window_exists("ledgerly")


def test_minimise_hides_the_named_window_only(x_desktop):
    notes = x_desktop.app_window("Quillpad Notes", "Quillpad")
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    assert pac.minimize_app("quillpad")["ok"]
    assert x_desktop.until(lambda: "_NET_WM_STATE_HIDDEN" in x_desktop.state(notes))
    assert "_NET_WM_STATE_HIDDEN" not in x_desktop.state(other)


def test_closing_asks_the_named_window_to_close(x_desktop):
    """Asked the way its own close button asks, so an app can offer to save first."""
    notes = x_desktop.app_window("Quillpad Notes", "Quillpad")
    x_desktop.app_window("Ledgerly", "Ledgerly")
    target = pac.resolve_app("quillpad")
    assert pac._ask_linux_app_to_close(target, pac._process_needles(target)) == "its window"
    got = []
    assert x_desktop.until(lambda: got.extend(x_desktop.presses()) or ("close", notes.id) in got)
    assert [e for e in got if e[0] == "close"] == [("close", notes.id)]


def test_tiling_puts_each_window_in_its_own_place_on_the_screen(x_desktop):
    windows = [x_desktop.app_window(f"Sheet {n}", f"Sheet{n}") for n in "ABC"]
    res = pac.tile_windows()
    assert res["ok"] and res["count"] == 3 and res["grid"] == [2, 2], res
    screen = x_desktop.x.screen()

    def placed():
        at = [x_desktop.position(w) for w in windows]
        return len(set(at)) == 3 and all(0 <= x < screen.width_in_pixels and 0 <= y < screen.height_in_pixels
                                         for x, y in at)
    assert x_desktop.until(placed)


# ── the mouse must not report work it did not do ───────────────────────────
@pytest.mark.parametrize("args", [
    {"action": "click", "button": "purple"},
    {"action": "levitate"},
    {"action": "move"},
    {"action": "move", "direction": "sideways"},
    {},
])
def test_impossible_mouse_requests_fail_honestly(args):
    res = ex.execute("MOUSE_CONTROL", args)
    assert res.get("ok") is False, f"{args!r} reported success without acting"
    assert str(res.get("content", "")).strip(), "failed silently with no explanation"


def _mouse(args):
    from eli.execution.effectors.input_control import _h_mouse_control
    return _h_mouse_control("MOUSE_CONTROL", args)


def test_key_in_the_button_slot_is_pressed_not_clicked(x_display):
    """'click enter' is a keystroke, not an unclickable button."""
    x_display.window()
    res = ex.execute("MOUSE_CONTROL", {"action": "click", "button": "enter"})
    assert res.get("ok") is True and res.get("rerouted_from") == "MOUSE_CONTROL"
    assert x_display.presses() == [("key", "Return")]


def test_the_pointer_goes_where_it_is_told(x_display):
    res = _mouse({"action": "move", "x": 300, "y": 200})
    assert res["ok"] and x_display.pointer() == (300, 200)
    res = _mouse({"action": "move", "direction": "left", "amount": 40})
    assert res["ok"] and x_display.pointer() == (260, 200) and "left by 40px" in res["content"]


def test_clicks_and_scrolls_reach_the_window_under_the_pointer(x_display):
    x_display.window()
    assert _mouse({"action": "click", "x": 100, "y": 120})["ok"] and x_display.pointer() == (100, 120)
    assert x_display.presses() == [("button", 1)]
    assert _mouse({"action": "click", "button": "right", "double": True})["ok"]
    assert x_display.presses() == [("button", 3), ("button", 3)]
    assert _mouse({"action": "scroll", "direction": "up", "amount": 2})["ok"]
    assert x_display.presses() == [("button", 4), ("button", 4)]
    assert _mouse({"action": "scroll", "direction": "down"})["ok"]
    assert x_display.presses() == [("button", 5)] * 3


@pytest.mark.parametrize("args", [{"action": "move", "direction": "right"}, {"action": "click"},
                                  {"action": "scroll", "direction": "up"}])
def test_a_mouse_action_nothing_could_do_is_not_reported_done(args):
    """The suite has no display and ydotool no daemon, so no tool can act here."""
    res = _mouse(args)
    assert res["ok"] is False and res["content"]


def test_every_pointer_command_is_one_the_installed_tool_takes(request):
    """xdotool's click has no --repeat-delay and ydotool 1.0 has no scroll: each failed every time."""
    import shutil
    import subprocess
    from eli.utils.platform_compat import pointer_commands
    checked = 0
    from eli.utils.platform_compat import old_ydotool
    for tool in ("xdotool", "ydotool"):
        if not shutil.which(tool) or (tool == "ydotool" and old_ydotool()):     # 0.1.x is never sent these
            continue
        if tool == "xdotool":
            request.getfixturevalue("x_display")       # xdotool opens a display before it prints its usage
        else:
            # ydotool lists its commands without a daemon, but shows a command's usage only once connected
            # to one, and none is in reach here: its usage texts are read from the program itself
            said = subprocess.run([tool], capture_output=True, text=True)
            listed = said.stdout + said.stderr
            built_in = Path(shutil.which(tool)).read_bytes().decode("latin-1")
        for action, kw in (("move", {"x": 5, "y": 6}), ("move", {"dx": -4}), ("click", {"double": True}),
                           ("click", {"x": 5, "y": 6, "button": "right"}), ("scroll", {"direction": "up"})):
            for cmd in pointer_commands(tool, action, **kw):
                if tool == "ydotool":
                    assert f"  {cmd[1]}\n" in listed, cmd
                    usage = built_in
                else:
                    said = subprocess.run([tool, cmd[1], "--help"], capture_output=True, text=True)
                    usage = said.stdout + said.stderr
                    assert "unrecognized" not in usage, cmd
                for option in (c for c in cmd[2:] if c.startswith("-") and c != "--" and not c.lstrip("-").isdigit()):
                    assert option in usage, (cmd, option)
                checked += 1
    if not checked:
        pytest.skip("neither xdotool nor ydotool is installed")


def test_ydotool_gets_its_button_codes_and_wheel():
    """ydotool 1.0: a click is 0x40 (down) | 0x80 (up) | the button; the wheel is a relative mousemove."""
    from eli.utils.platform_compat import pointer_commands
    assert pointer_commands("ydotool", "click") == [["ydotool", "click", "0xC0"]]
    assert pointer_commands("ydotool", "click", button="right", double=True) == [
        ["ydotool", "click", "--repeat", "2", "0xC1"]]
    assert pointer_commands("ydotool", "scroll", scroll=2) == [["ydotool", "mousemove", "--wheel", "--", "0", "-2"]]


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_with_no_pointer_tool_the_advice_fits_the_platform(platform):
    from eli.utils.platform_compat import no_pointer_tool_advice
    said = no_pointer_tool_advice(platform, "")
    assert "pip install pyautogui" in said and "apt install" not in said and "xdotool" not in said
    assert ("Accessibility" in said) == (platform == "darwin")


@pytest.mark.parametrize("phrase,direction,amount", [
    ("move cursor right", "right", 100),
    ("move the mouse left 50 pixels", "left", 50),
    ("nudge pointer down by 25 px", "down", 25),
    ("move mouse up 200", "up", 200),
])
def test_relative_mouse_movement_routes(phrase, direction, amount):
    out = _route(phrase)
    assert out["action"] == "MOUSE_CONTROL", f"{phrase!r} -> {out['action']}"
    args = out.get("args") or {}
    assert args.get("action") == "move"
    assert args.get("direction") == direction
    assert int(args.get("amount") or args.get("pixels") or 0) == amount


@pytest.mark.parametrize("phrase,query", [
    ("click the submit button", "submit"),
    ("click submit button", "submit"),
    ("press the cancel button", "cancel"),
    ("tap the ok button", "ok"),
])
def test_click_named_button_routes_to_screen_locate(phrase, query):
    out = _route(phrase)
    assert out["action"] == "SCREEN_LOCATE", f"{phrase!r} -> {out['action']}"
    args = out.get("args") or {}
    assert args.get("click") is True
    assert query in str(args.get("query") or "").lower()


def test_a_players_button_said_with_the_player_is_the_players_own_control():
    """"tap the play button on youtube": a player's button said with the player played a search for "button". With no
    player said it is the one on the screen, and the player's own when the screen has none: "press play" and "click
    play" resumed another tab while the page just opened had its own play button."""
    out = _route("tap the play button on youtube")
    assert out["action"] == "MEDIA_CONTROL" and out["args"]["command"] == "play" and out["args"]["target"] == "youtube"
    for said, query in (("click the play button", "play"), ("click play", "play"), ("press play", "play"),
                        ("press pause", "pause"), ("press next", "next"), ("click play on the page", "play")):
        assert _route(said)["args"] == {"query": query, "click": True, "or_player": True}, said


@pytest.mark.parametrize("phrase,query", [
    ("can you click the sign in button", "sign in"),    # "in button" is not where the sign is
    ("click on the Downloads link", "Downloads"),
    ("press continue", "continue"),
    ("click the X", "X"),
])
def test_what_a_click_names_is_looked_for_by_its_words(phrase, query):
    out = _route(phrase)
    assert out["action"] == "SCREEN_LOCATE" and out["args"] == {"query": query, "click": True}, f"{phrase!r} -> {out!r}"


@pytest.mark.parametrize("phrase,args", [
    ("click at 200 300", {"x": 200, "y": 300, "button": "left"}),
    ("click 300,400", {"x": 300, "y": 400, "button": "left"}),       # it looked for the text "300,400"
    ("left click at 10, 10", {"x": 10, "y": 10, "button": "left"}),
    ("click right", {"button": "right"}),
    ("right click here", {"button": "right"}),
])
def test_the_pointers_own_words_click_where_it_is_or_goes(phrase, args):
    out = _route(phrase)
    assert out["action"] == "MOUSE_CONTROL" and out["args"]["action"] == "click", f"{phrase!r} -> {out!r}"
    assert {k: out["args"].get(k) for k in args} == args


@pytest.mark.parametrize("phrase,key", [
    ("press alt f4", "alt+f4"), ("press ctrl c", "ctrl+c"), ("press control+shift+t", "ctrl+shift+t"),  # one key was pressed
    ("hit the enter key", "enter"), ("press the up arrow", "up"), ("press page down", "pagedown"), ("press the space bar", "space"),
])
def test_keys_are_pressed_by_their_names_and_held_together(phrase, key):
    out = _route(phrase)
    assert out["action"] == "KEYBOARD" and out["args"] == {"key": key}, f"{phrase!r} -> {out!r}"


@pytest.mark.parametrize("phrase", ["tap water is fine", "hit me with it", "click it"])
def test_a_sentence_or_a_pronoun_is_nothing_to_click(phrase):
    assert _route(phrase)["action"] not in ("SCREEN_LOCATE", "KEYBOARD", "MOUSE_CONTROL")


def test_click_at_cursor_routes_mouse_control():
    out = _route("click at cursor")
    assert out["action"] == "MOUSE_CONTROL"
    assert (out.get("args") or {}).get("action") == "click"


# ── Linux is two platforms: X11 and Wayland ────────────────────────────────
def test_display_server_is_detected():
    ds = pac.display_server()
    assert ds in {"wayland", "x11", ""}, ds


def test_wayland_failure_explains_itself():
    """wmctrl/xdotool see only XWayland windows, so under Wayland they fail
    silently. A bare 'Failed to maximise window' tells the user nothing."""
    advice = pac._wayland_window_advice("maximise Prime Video")
    low = advice.lower()
    assert "wayland" in low
    assert "kdotool" in low or "xwayland" in low
    assert "maximise prime video" in low


def test_wayland_capable_tools_are_attempted():
    src = Path("eli/system/portable_app_control.py").read_text(encoding="utf-8")
    block = src[src.index("def maximize_app"):]
    assert "_wayland_window_tools()" in block, "Wayland tools are never tried"


# "Opened app: X" only when X is running afterwards.
#
# Spotify started from the AppImage died on the bundle's libraries a moment after the launch,
# and ELI had already said "Opened app: Spotify": the launch call returning was taken as the app
# being open.
@pytest.fixture
def linux_spotify(monkeypatch, tmp_path):
    monkeypatch.setattr(pac, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(pac, "_system", lambda: "linux")
    monkeypatch.setattr(pac, "resolve_app", lambda q: pac.AppCandidate(
        name="Spotify", command=["spotify"], desktop_id="spotify.desktop", source="desktop"))
    monkeypatch.setattr(pac.shutil, "which", lambda c, *a, **k: f"/usr/bin/{c}")
    monkeypatch.setattr(pac, "_popen", lambda args: True)
    monkeypatch.setattr(pac, "_ready_signal", lambda target, needles: "")   # no window or player yet
    import time
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    return monkeypatch


def test_an_app_that_dies_at_once_is_not_reported_open(linux_spotify):
    clock = iter(range(1000))
    linux_spotify.setattr("time.monotonic", lambda: next(clock))
    linux_spotify.setattr(pac, "_app_running", lambda needles, loose=True: False)
    r = pac.open_app("spotify")
    assert r["ok"] is False and "closed straight away" in r["content"]


def test_an_app_that_stays_up_is_open(linux_spotify):
    # not up before the launch, up after it, and its window shows
    linux_spotify.setattr(pac, "_app_running", lambda needles, loose=True: loose and "spotify" in needles)
    linux_spotify.setattr(pac, "_ready_signal", lambda target, needles: "window")
    r = pac.open_app("spotify")
    assert r["ok"] is True and r["ready"] is True and r["ready_by"] == "window"


def test_an_app_is_ready_when_its_window_or_player_is_up_and_that_time_is_kept(linux_spotify):
    """'open spotify and play ...' asked a player that was not there yet: the launch returning was
    taken as the app being ready. It is ready when its window or its player name shows."""
    clock = iter(x * 0.5 for x in range(1000))
    linux_spotify.setattr("time.monotonic", lambda: next(clock))
    linux_spotify.setattr(pac, "_app_running", lambda needles, loose=True: loose)
    checks = iter(["", "", "", "media player"])
    linux_spotify.setattr(pac, "_ready_signal", lambda target, needles: next(checks))
    r = pac.open_app("spotify")
    assert r["ready"] is True and r["ready_by"] == "media player" and r["ready_after_s"] > 0
    assert pac._timings()["ready"]["spotify"] == [r["ready_after_s"]]


def test_the_wait_is_measured_from_the_apps_past_launches(linux_spotify):
    pac._record_timing("ready", "spotify", 4.0)
    pac._record_timing("ready", "spotify", 6.0)
    assert pac.wait_bound("ready", "spotify") == pac._WAIT_FACTOR * 6.0
    assert pac.wait_bound("ready", "an-app-never-timed") == pac._WAIT_FACTOR * 6.0   # this machine's slowest
    # running but never shown within that: said so, not "Opened"
    clock = iter(range(1000))
    linux_spotify.setattr("time.monotonic", lambda: next(clock))
    linux_spotify.setattr(pac, "_app_running", lambda needles, loose=True: loose)
    r = pac.open_app("spotify")
    assert r["ok"] is True and r["ready"] is False and "has not appeared yet" in r["content"]


def test_the_needles_name_the_app():
    target = pac.AppCandidate(name="LibreOffice Writer", command=["/usr/bin/libreoffice"],
                              desktop_id="libreoffice-writer.desktop")
    needles = pac._process_needles(target)
    assert "libreoffice" in needles and "writer" in needles


def test_only_the_program_counts_not_its_arguments(monkeypatch):
    import psutil

    class P:
        def __init__(self, pid, name, cmdline):
            self.info = {"pid": pid, "name": name, "cmdline": cmdline}

    procs = [P(10, "playerctl", ["playerctl", "-p", "spotify", "status"]),
             P(11, "grep", ["grep", "spotify"]),
             P(12, "gnome-shell", ["/usr/bin/gnome-shell"])]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(procs))
    assert not pac._app_running(["spotify"])
    procs.append(P(13, "spotify", ["/usr/share/spotify/spotify", "--uri=x"]))
    assert pac._app_running(["spotify"])


def test_before_a_launch_only_the_program_itself_counts(monkeypatch):
    import psutil

    class P:
        def __init__(self, pid, name, cmdline):
            self.info = {"pid": pid, "name": name, "cmdline": cmdline}

    procs = [P(10, "gsd-xsettings", ["/usr/libexec/gsd-xsettings"]),
             P(11, "java", ["/usr/bin/java", "-jar", "/opt/jdownloader/JDownloader.jar"])]
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(procs))
    assert not pac._app_running(["settings"], loose=False)
    assert pac._app_running(["jdownloader"])                 # stayed up, run by java
    procs.append(P(12, "soffice.bin", ["/usr/lib/libreoffice/program/soffice.bin", "--writer"]))
    assert pac._app_running(["libreoffice"], loose=False)


def test_a_vendor_name_is_not_the_app():
    target = pac.AppCandidate(name="Calculator", command=["gnome-calculator"],
                              desktop_id="org.gnome.Calculator.desktop")
    assert "gnome" not in pac._process_needles(target)


# "click compose" finds Compose on the screen and clicks it; "find the word compose" finds it.
#
# Live: "click compose" went to the model's guess, which picked dictation and replied
# "<click> compose </click>"; "find the word compose" searched the web for "word compose".
@pytest.mark.parametrize("said,query", [
    ("click compose", "compose"), ("click on compose", "compose"), ("tap send", "send"),
    ("click the inbox", "inbox"), ("click the submit button", "submit"),
])
def test_click_finds_and_clicks(said, query):
    r = route(said)
    assert r["action"] == "SCREEN_LOCATE" and r["args"]["query"] == query and r["args"].get("click") is True
    assert not r["args"].get("or_player"), "only a player's control goes to the player when the screen has none"


@pytest.mark.parametrize("said,query", [("find the word compose", "compose"),
                                        ("find the text sign in on the page", "sign in")])
def test_find_the_word_looks_on_the_screen(said, query):
    r = route(said)
    assert r["action"] == "SCREEN_LOCATE" and r["args"]["query"] == query and not r["args"].get("click")


@pytest.mark.parametrize("said,action", [("left click", "GAZE_CLICK"), ("pause", "PAUSE_MEDIA"),
                                         ("press enter", "KEYBOARD"), ("find cheap flights to rome", "OPEN_BROWSER")])
def test_mouse_media_keys_and_web_are_unchanged(said, action):
    assert route(said)["action"] == action


# ── closing: the app is asked, and "Closed" is said once it is gone ──────────────
@pytest.fixture
def gnome_text_editor(monkeypatch, tmp_path):
    """A native Wayland window, which wmctrl cannot see, of an app with its own quit action."""
    from eli.system import process_guard
    monkeypatch.setattr(pac, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(pac, "_system", lambda: "linux")
    monkeypatch.setattr(pac, "resolve_app", lambda q: pac.AppCandidate(
        name="Text Editor", command=["gnome-text-editor"], desktop_id="org.gnome.TextEditor.desktop",
        source="desktop"))
    monkeypatch.setattr(pac.shutil, "which", lambda c, *a, **k: f"/usr/bin/{c}" if c in ("wmctrl", "gapplication") else None)
    asked, signalled = [], []

    import subprocess

    def run(args, timeout=8.0):
        asked.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="", stderr="")   # wmctrl lists no window

    monkeypatch.setattr(pac, "_run", run)
    monkeypatch.setattr(process_guard, "safe_pkill", lambda *a, **k: signalled.append(a) or {"ok": True, "killed": 1})
    import time
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    return monkeypatch, asked, signalled


def test_a_plain_close_asks_the_app_and_never_signals_it(gnome_text_editor):
    """'close text editor' on GNOME Wayland ended the editor by SIGTERM, without its save prompt."""
    mp, asked, signalled = gnome_text_editor
    running = iter([True, True, False])          # running when asked, gone a moment later
    mp.setattr(pac, "_app_running", lambda needles, loose=True: next(running))
    r = pac.close_app("text editor")
    assert r["ok"] is True and r["content"] == "Closed Text Editor."
    assert ["/usr/bin/gapplication", "action", "org.gnome.TextEditor", "quit"] in asked
    assert signalled == []


def test_an_app_still_open_after_being_asked_is_said_so_and_left_alone(gnome_text_editor):
    mp, asked, signalled = gnome_text_editor
    clock = iter(range(1000))
    mp.setattr("time.monotonic", lambda: next(clock))
    mp.setattr(pac, "_app_running", lambda needles, loose=True: True)   # a save prompt is up
    r = pac.close_app("text editor")
    assert r["ok"] is False and r["asked_to_close"] and r["handled"] and "still open" in r["content"]
    assert signalled == []



def test_an_app_left_open_after_being_asked_is_not_then_signalled_by_the_executor(gnome_text_editor):
    """close_app said the editor was still open (a save prompt, maybe) and marked it handled, but the
    executor dropped every result that was not ok and went on to the effector, which signalled it."""
    import itertools
    mp, asked, signalled = gnome_text_editor
    clock = itertools.count()
    mp.setattr("time.monotonic", lambda: next(clock))
    mp.setattr(pac, "_app_running", lambda needles, loose=True: True)
    window_closes = []
    mp.setattr("eli.execution.effectors.window_control._run_ok", lambda argv, timeout=5: window_closes.append(argv) or False)
    r = ex.execute("CLOSE_APP", {"name": "text editor"})
    assert r["ok"] is False and r.get("handled") and "still open" in r["content"], r
    assert signalled == [] and window_closes == []


# ── Windows: a PowerShell that does not finish ───────────────────────────────────
@pytest.fixture
def slow_powershell(monkeypatch, tmp_path):
    """Windows, where every PowerShell runs past its limit; the limits it was given are kept."""
    import subprocess
    import types
    monkeypatch.setattr(pac, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(pac, "_system", lambda: "windows")
    monkeypatch.setattr(pac.shutil, "which", lambda c, *a, **k: "powershell.exe" if c == "powershell" else None)
    limits = []

    def run(args, timeout=None, **kwargs):
        limits.append(timeout)
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(pac, "subprocess", types.SimpleNamespace(
        run=run, PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired,
        CompletedProcess=subprocess.CompletedProcess))
    return limits


def test_a_powershell_past_its_limit_is_a_failure_not_an_exception(slow_powershell):
    """Get-StartApps ran past _run's 8 s and its TimeoutExpired ended open, close and focus, which
    never reached their fallbacks."""
    for act in (pac.open_app, pac.close_app, pac.focus_app):
        r = act("Notes")
        assert r["ok"] is False and r["resolved"]["name"] == "Notes"
    assert slow_powershell[0] == pac.wait_bound("list", pac._START_MENU) == pac._FIRST_WAIT_S


def test_the_start_menu_listing_is_given_twice_its_slowest_time_here(monkeypatch, tmp_path):
    import subprocess
    monkeypatch.setattr(pac, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(pac, "_system", lambda: "windows")
    monkeypatch.setattr(pac.shutil, "which", lambda c, *a, **k: "powershell.exe" if c == "powershell" else None)
    limits = []
    monkeypatch.setattr(pac, "_run", lambda args, timeout=8.0, **k: limits.append(timeout) or subprocess.CompletedProcess(
        args, 0, stdout="Notes||App.Notes\n", stderr=""))
    clock = iter([0.0, 12.0, 100.0, 101.0])
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    assert [a.app_id for a in pac.iter_installed_apps()] == ["App.Notes"]
    pac.iter_installed_apps()
    assert limits == [pac._FIRST_WAIT_S, pac._WAIT_FACTOR * 12.0]


# ── Windows: "Closed" once the windows asked to close are gone ───────────────────
@pytest.fixture
def windows_notes(monkeypatch, tmp_path):
    """Windows, where PowerShell asked the windows of processes 4100 and 4200 to close; each process
    runs for as many checks as `lives` gives it."""
    import subprocess
    import psutil
    import time
    monkeypatch.setattr(pac, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(pac, "_system", lambda: "windows")
    monkeypatch.setattr(pac, "resolve_app", lambda q: pac.AppCandidate(name="Notes"))
    monkeypatch.setattr(pac.shutil, "which", lambda c, *a, **k: "powershell.exe" if c == "powershell" else None)
    asked = {"stdout": "4100\r\n4200\r\n", "rc": 0}
    monkeypatch.setattr(pac, "_run", lambda args, timeout=8.0: subprocess.CompletedProcess(
        args, asked["rc"], stdout=asked["stdout"], stderr=""))
    lives = {4100: 1, 4200: 2}

    class Process:
        def __init__(self, pid):
            self.pid = pid

        def is_running(self):
            lives[self.pid] -= 1
            return lives[self.pid] >= 0

    monkeypatch.setattr(psutil, "Process", Process)
    monkeypatch.setattr(time, "sleep", lambda *_: None)
    return asked, lives


def test_windows_says_closed_once_the_windows_it_asked_are_gone(windows_notes):
    """Windows called CloseMainWindow on every process the word matched and said "Closed" at once,
    over a window asking whether to save and over processes that had no window to close."""
    r = pac.close_app("notes")
    assert r["ok"] is True and r["content"] == "Closed Notes." and r["closed"] == 2


def test_windows_says_a_window_still_open_after_it_was_asked(windows_notes, monkeypatch):
    asked, lives = windows_notes
    lives[4200] = 10 ** 6                        # a save prompt is up
    clock = iter(range(1000))
    monkeypatch.setattr("time.monotonic", lambda: next(clock))
    r = pac.close_app("notes")
    assert r["ok"] is False and r["asked_to_close"] and r["still_open"] == 1
    assert "1 of its 2 windows closed" in r["content"] and "force close Notes" in r["content"]


def test_windows_with_no_window_to_ask_needs_force_and_says_so(windows_notes, monkeypatch):
    asked, _ = windows_notes
    asked.update(stdout="", rc=2)
    monkeypatch.setattr(pac, "_app_running", lambda needles, loose=True: True)
    r = pac.close_app("notes")
    assert r["ok"] is False and r["needs_force"]


def test_windows_start_menu_names_keep_their_accents(monkeypatch, tmp_path):
    import subprocess
    import types
    from tests.test_cross_platform_apps import _windows_pipe
    monkeypatch.setattr(pac, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(pac, "_system", lambda: "windows")
    monkeypatch.setattr(pac.shutil, "which", lambda c, *a, **k: "powershell.exe" if c == "powershell" else None)
    monkeypatch.setattr(pac, "subprocess", types.SimpleNamespace(
        run=lambda argv, **k: subprocess.CompletedProcess(
            argv, 0, stdout=_windows_pipe(argv, k, "Lecteur de médias||Media.Player\nNotes ☕||App.Notes\n"), stderr=""),
        PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired, CompletedProcess=subprocess.CompletedProcess))
    assert [a.name for a in pac.iter_installed_apps()] == ["Lecteur de médias", "Notes ☕"]
