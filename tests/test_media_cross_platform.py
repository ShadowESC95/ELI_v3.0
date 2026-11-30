"""Cross-platform media backend tests (mocked OS primitives)."""
import pytest

from eli.integrations.media import cross_platform as cp


def test_is_process_running_linux_pgrep(monkeypatch):
    monkeypatch.setattr(cp.pc, "LINUX", True)
    monkeypatch.setattr(cp.pc, "MACOS", False)
    monkeypatch.setattr(cp.pc, "WINDOWS", False)
    monkeypatch.setattr(cp, "_run", lambda argv, **k: (True, "1234", ""))
    assert cp.is_process_running("spotify") is True


def test_spotify_open_uri_macos_uses_osascript(monkeypatch):
    monkeypatch.setattr(cp.pc, "LINUX", False)
    monkeypatch.setattr(cp.pc, "MACOS", True)
    monkeypatch.setattr(cp.pc, "WINDOWS", False)
    calls = []
    monkeypatch.setattr(cp, "_macos_osascript", lambda s: calls.append(s) or (True, ""))
    assert cp.spotify_open_uri("spotify:search:test") is True
    assert calls and "open location" in calls[0]


def test_mpv_apply_browser_autoplay():
    from eli.integrations.media.youtube_playback import yt_apply_browser_autoplay, yt_mix_url
    mix = yt_mix_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    url = yt_apply_browser_autoplay(mix)
    assert "autoplay=1" in url
    assert "start_radio=1" in url


def test_mpv_ipc_send_unix_socket(monkeypatch, tmp_path):
    sock = tmp_path / "mpv.sock"

    class _Sock:
        def __init__(self, *a, **k):
            self._buf = b""

        def settimeout(self, _t):
            return None

        def connect(self, _p):
            return None

        def sendall(self, data):
            self._buf = data

        def recv(self, _n):
            return b'{"data": 123.0}\n'

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(cp.os.path, "exists", lambda p: True)
    monkeypatch.setattr(cp, "_is_windows_pipe", lambda _p: False)
    import socket as _socket
    monkeypatch.setattr(_socket, "socket", lambda *a, **k: _Sock())

    out = cp.mpv_ipc_send(["get_property", "duration"], sock_path=str(sock), want_response=True)
    assert out == 123.0


def test_spotify_search_type_and_play_drives_real_search_box(monkeypatch):
    """The scrape-based resolvers return nothing against the real site (its
    search page is a JS shell with no server-rendered track data) — this is
    the real mechanism: type into Spotify's own search and play the top hit,
    using its documented Ctrl+L shortcut then Down+Enter. Reuses the existing,
    already Wayland/pyautogui-aware key_press/type_text in platform_compat
    rather than a second, Linux-only input layer."""
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp, "spotify_play", lambda: True)
    monkeypatch.setattr(cp, "track_query_matches_now_playing", lambda query, player="spotify": True)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)

    calls = []
    import eli.system.portable_app_control as pac
    import eli.utils.platform_compat as platc
    monkeypatch.setattr(pac, "focus_app", lambda name: calls.append(("focus", name)))
    monkeypatch.setattr(pac, "active_window_matches", lambda name: True)
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    monkeypatch.setattr(platc, "key_press", lambda keys: calls.append(("key", keys)) or True)
    monkeypatch.setattr(platc, "type_text", lambda text: calls.append(("type", text)) or True)

    assert cp.spotify_search_type_and_play("silver lanterns by veridian") is True
    assert ("key", "cmdorctrl+l") in calls
    assert ("type", "silver lanterns by veridian") in calls
    assert calls.index(("key", "cmdorctrl+l")) < calls.index(("type", "silver lanterns by veridian"))
    assert ("key", "Down") in calls
    assert ("key", "Return") in calls
    assert calls.index(("key", "Return")) > calls.index(("key", "Down"))


@pytest.mark.parametrize("host,keys", [("MACOS", ("command", "l")), ("WINDOWS", ("ctrl", "l"))])
def test_spotify_search_presses_the_search_shortcut_of_the_os(monkeypatch, host, keys):
    """Spotify's search box is Cmd+L on macOS. ELI sent "ctrl+l" to pyautogui's press(), which knows
    no key by that name, pressed nothing, and said it had: on Windows too the query was typed with
    no search box open."""
    import sys
    import types
    import eli.system.portable_app_control as pac
    for flag in ("LINUX", "MACOS", "WINDOWS", "ANDROID"):
        monkeypatch.setattr(cp.pc, flag, flag == host)
    pressed = []
    own = {"MACOS": {"command", "option", "ctrl", "shift"}, "WINDOWS": {"win", "ctrl", "alt", "shift"}}[host]
    monkeypatch.setitem(sys.modules, "pyautogui", types.SimpleNamespace(
        isValidKey=lambda k: k in own | {"l", "down", "return"},
        press=lambda k: pressed.append((k,)), hotkey=lambda *k: pressed.append(k),
        write=lambda text: pressed.append(("typed", text))))
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp, "spotify_play", lambda: True)
    monkeypatch.setattr(cp, "track_query_matches_now_playing", lambda query, player="spotify": True)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)
    monkeypatch.setattr(pac, "focus_app", lambda name: {"ok": True})
    monkeypatch.setattr(pac, "active_window_matches", lambda name: True)
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    assert cp.spotify_search_type_and_play("a quiet harbour song") is True
    assert pressed[:2] == [keys, ("typed", "a quiet harbour song")]


def test_spotify_search_type_and_play_false_when_search_shortcut_unavailable(monkeypatch):
    """No native input tool and no pyautogui means key_press itself returns
    False — the caller must bail rather than type into whatever has focus."""
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)
    import eli.system.portable_app_control as pac
    import eli.utils.platform_compat as platc
    monkeypatch.setattr(pac, "focus_app", lambda name: None)
    monkeypatch.setattr(pac, "active_window_matches", lambda name: True)
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    monkeypatch.setattr(platc, "key_press", lambda keys: False)
    assert cp.spotify_search_type_and_play("anything") is False


def test_spotify_search_type_and_play_refuses_to_type_without_confirmed_focus(monkeypatch):
    """Regression: focus_app() reporting success ("I raised the window") is not
    the same as Spotify actually having input focus. A prior build trusted it
    blindly and sent a real user's play request straight into ELI's own chat
    box instead of Spotify. No keystroke may be sent unless
    active_window_matches() independently confirms focus first."""
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)

    calls = []
    import eli.system.portable_app_control as pac
    import eli.utils.platform_compat as platc
    monkeypatch.setattr(pac, "focus_app", lambda name: {"ok": True})
    monkeypatch.setattr(pac, "active_window_matches", lambda name: False)
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    monkeypatch.setattr(platc, "key_press", lambda keys: calls.append(("key", keys)) or True)
    monkeypatch.setattr(platc, "type_text", lambda text: calls.append(("type", text)) or True)

    assert cp.spotify_search_type_and_play("lantern paradise by mirelo") is False
    assert calls == []


def test_spotify_search_type_and_play_aborts_if_focus_lost_before_typing(monkeypatch):
    """Focus can be confirmed right after focus_app() and still be gone a beat
    later (another window steals it). Re-checked right before type_text()."""
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)

    import itertools
    focus_checks = itertools.cycle([True, False])  # confirmed, then lost — every attempt
    typed = []
    import eli.system.portable_app_control as pac
    import eli.utils.platform_compat as platc
    monkeypatch.setattr(pac, "focus_app", lambda name: {"ok": True})
    monkeypatch.setattr(pac, "active_window_matches", lambda name: next(focus_checks))
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    monkeypatch.setattr(platc, "key_press", lambda keys: True)
    monkeypatch.setattr(platc, "type_text", lambda text: typed.append(text) or True)

    assert cp.spotify_search_type_and_play("lantern paradise by mirelo") is False
    assert typed == []


def test_spotify_search_type_and_play_false_when_launch_fails(monkeypatch):
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: False)
    assert cp.spotify_search_type_and_play("anything") is False


def test_spotify_search_type_and_play_does_not_claim_success_without_metadata_match(monkeypatch):
    """Regression (live session, 2026-10-01): "play orlo trouble on spotify"
    sent Ctrl+L, typed, Down, Enter with no refusal logged — but only opened
    the search page and played nothing. Spotify's search suggestions are a
    live, debounced network call; Down+Enter can fire before they populate
    and select nothing. spotify_play() still reports "Playing" (whatever was
    already queued resumes), so success must be gated on the live track
    actually matching the request, not just the transport status."""
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp, "spotify_play", lambda: True)
    monkeypatch.setattr(cp, "track_query_matches_now_playing", lambda query, player="spotify": False)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)

    import eli.system.portable_app_control as pac
    import eli.utils.platform_compat as platc
    monkeypatch.setattr(pac, "focus_app", lambda name: {"ok": True})
    monkeypatch.setattr(pac, "active_window_matches", lambda name: True)
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    monkeypatch.setattr(platc, "key_press", lambda keys: True)
    monkeypatch.setattr(platc, "type_text", lambda text: True)

    assert cp.spotify_search_type_and_play("orlo trouble") is False


def test_spotify_search_type_and_play_retries_once_then_succeeds(monkeypatch):
    """The first pass can lose the race against Spotify's search suggestions;
    a second full pass (re-focus, re-open search, re-type) gets a fresh shot
    rather than blindly re-pressing Down+Enter into an unknown UI state."""
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_wait_running", lambda timeout=8.0: True)
    monkeypatch.setattr(cp, "spotify_play", lambda: True)
    monkeypatch.setattr(cp.time, "sleep", lambda _s: None)

    match_results = iter([False, True])  # first attempt loses the race, second confirms
    monkeypatch.setattr(cp, "track_query_matches_now_playing",
                         lambda query, player="spotify": next(match_results))

    import eli.system.portable_app_control as pac
    import eli.utils.platform_compat as platc
    monkeypatch.setattr(pac, "focus_app", lambda name: {"ok": True})
    monkeypatch.setattr(pac, "active_window_matches", lambda name: True)
    monkeypatch.setattr(pac, "window_exists", lambda name: True)
    type_calls = []
    monkeypatch.setattr(platc, "key_press", lambda keys: True)
    monkeypatch.setattr(platc, "type_text", lambda text: type_calls.append(text) or True)

    assert cp.spotify_search_type_and_play("orlo trouble") is True
    assert type_calls == ["orlo trouble", "orlo trouble"], "must re-type on retry, not just re-press Enter"


def test_track_query_matches_now_playing_true_on_token_overlap(monkeypatch):
    monkeypatch.setattr(cp, "spotify_live_meta",
                         lambda player="spotify": ("▶ Playing", "Orlo", "Trouble"))
    assert cp.track_query_matches_now_playing("orlo trouble") is True
    assert cp.track_query_matches_now_playing("trouble by orlo") is True


def test_track_query_matches_now_playing_false_on_unrelated_track(monkeypatch):
    monkeypatch.setattr(cp, "spotify_live_meta",
                         lambda player="spotify": ("▶ Playing", "Quiet Machine", "Edge Of The Map"))
    assert cp.track_query_matches_now_playing("evil by orlo") is False


def test_track_query_matches_now_playing_false_when_nothing_live(monkeypatch):
    monkeypatch.setattr(cp, "spotify_live_meta", lambda player="spotify": ("", "", ""))
    assert cp.track_query_matches_now_playing("evil by orlo") is False


# ── Windows: Spotify is read through the OS media session, not playerctl ──────────────────────────
def _windows(monkeypatch):
    monkeypatch.setattr(cp.pc, "LINUX", False)
    monkeypatch.setattr(cp.pc, "MACOS", False)
    monkeypatch.setattr(cp.pc, "WINDOWS", True)
    monkeypatch.setattr(cp.shutil, "which", lambda tool: None)     # no playerctl on Windows


def test_windows_spotify_playback_is_confirmed_from_the_media_session(monkeypatch):
    """spotify_is_playing/spotify_live_meta asked playerctl only, which Windows has not got, so every
    'play X on Spotify' there ended in "couldn't confirm"."""
    from eli.integrations.media import system_session
    _windows(monkeypatch)
    monkeypatch.setattr(system_session, "info", lambda: {"player": "Spotify", "status": "playing",
                                                         "artist": "Veridian", "title": "Silver Lanterns"})
    assert cp.spotify_is_playing() is True
    assert cp.spotify_live_meta() == ("▶ Playing", "Veridian", "Silver Lanterns")


def test_windows_track_titles_keep_their_accents(monkeypatch):
    """The session's JSON came back through two different code pages: a title with an accent was
    another word, and one in another script was question marks."""
    import subprocess
    from eli.integrations.media import system_session
    from tests.test_cross_platform_apps import _windows_pipe
    monkeypatch.setattr(system_session.pc, "WINDOWS", True)
    monkeypatch.setattr(system_session.pc, "MACOS", False)
    monkeypatch.setattr(system_session.shutil, "which", lambda name: "powershell.exe")
    said = '{"player":"Spotify.exe","status":"Playing","artist":"Zoë Ångström","title":"Café ☕"}'
    monkeypatch.setattr(system_session.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(
        argv, 0, stdout=_windows_pipe(argv, k, said), stderr=""))
    now = system_session.info()
    assert now["title"] == "Café ☕" and now["artist"] == "Zoë Ångström"


def test_windows_another_apps_session_is_not_spotify(monkeypatch):
    from eli.integrations.media import system_session
    _windows(monkeypatch)
    monkeypatch.setattr(system_session, "info", lambda: {"player": "Firefox", "status": "playing",
                                                         "artist": "", "title": "A video"})
    assert cp.spotify_is_playing() is False
    assert cp.spotify_live_meta() == ("", "", "")


def test_windows_play_does_not_press_the_toggle_on_a_playing_spotify(monkeypatch):
    from eli.integrations.media import system_session
    from eli.integrations.mpris import playerctl_backend as pb
    _windows(monkeypatch)
    monkeypatch.setattr(system_session, "info", lambda: {"player": "Spotify", "status": "playing",
                                                         "artist": "a", "title": "b"})
    pressed = []
    monkeypatch.setattr(pb, "_windows_media_vk", lambda cmd: pressed.append(cmd) or {"ok": True})
    assert cp.spotify_play() is True
    assert pressed == []


# ── shuffle is off while one particular thing is started, then put back ──────────────────────────
def test_shuffle_is_held_off_and_put_back(monkeypatch):
    monkeypatch.setattr(cp.pc, "LINUX", True)
    monkeypatch.setattr(cp.pc, "MACOS", False)
    monkeypatch.setattr(cp.pc, "WINDOWS", False)
    monkeypatch.setattr(cp.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    state = {"shuffle": "On"}
    sent = []

    def run(argv, **k):
        if argv[:4] == ["playerctl", "-p", "spotify", "shuffle"]:
            if len(argv) == 5:
                sent.append(argv[4])
                state["shuffle"] = argv[4]
            return True, state["shuffle"], ""
        return True, "", ""

    monkeypatch.setattr(cp, "_run", run)
    with cp.spotify_shuffle_held_off() as held:
        assert held.was_on is True and state["shuffle"] == "Off"
    assert sent == ["Off", "On"] and state["shuffle"] == "On"
    state["shuffle"] = "Off"
    sent.clear()
    with cp.spotify_shuffle_held_off():
        pass
    assert sent == []


# ── an album is judged by its album ────────────────────────────────────────────────────────────────
def test_album_is_judged_by_the_playing_tracks_album():
    now = {"artist": "Veridian", "title": "Harbour", "album": "Salt and a Stone (Remastered)"}
    assert cp.album_matches("salt and a stone", "veridians", now) is True
    assert cp.album_matches("salt and a stone", "copper tides", now) is False
    assert cp.album_matches("north and south", "", now) is False


# ── shuffle says what the player reports, and "shuffle on/off" sets it ───────────────────────────────
def _linux_player(monkeypatch, shuffle, takes=True):
    monkeypatch.setattr(cp.pc, "LINUX", True)
    monkeypatch.setattr(cp.pc, "MACOS", False)
    monkeypatch.setattr(cp.pc, "WINDOWS", False)
    monkeypatch.setattr(cp.shutil, "which", lambda tool: f"/usr/bin/{tool}")
    state = {"shuffle": shuffle}
    sent = []

    def run(argv, **k):
        if argv[:4] == ["playerctl", "-p", "spotify", "shuffle"]:
            if len(argv) == 5:                     # setting prints nothing, as playerctl does
                sent.append(argv[4])
                if takes:
                    state["shuffle"] = {"On": "On", "Off": "Off"}.get(argv[4]) or (
                        "Off" if state["shuffle"] == "On" else "On")
                return True, "", ""
            return True, state["shuffle"], ""
        return True, "", ""

    monkeypatch.setattr(cp, "_run", run)
    return state, sent


def test_a_shuffle_toggle_says_the_state_the_player_reports_after(monkeypatch):
    """"Shuffle toggle — spotify" said nothing of whether shuffle was now on, and a reply claiming it
    was off had nothing to be held to."""
    state, sent = _linux_player(monkeypatch, "On")
    r = cp.spotify_shuffle("spotify")
    assert sent == ["Toggle"] and r["ok"] is True and r["shuffle"] is False
    assert r["content"] == "🔀 Shuffle off — spotify"


def test_shuffle_on_or_off_sets_it_and_a_change_not_taken_is_a_failure(monkeypatch):
    state, sent = _linux_player(monkeypatch, "On")
    assert cp.spotify_shuffle("spotify", "On")["shuffle"] is True and sent == ["On"], "on stays on, never toggled off"
    assert cp.spotify_shuffle("spotify", "off")["shuffle"] is False and state["shuffle"] == "Off"
    state, sent = _linux_player(monkeypatch, "On", takes=False)
    r = cp.spotify_shuffle("spotify", "Off")
    assert r["ok"] is False and r["shuffle"] is True and "still on" in r["content"]


def test_shuffle_on_where_the_os_session_only_toggles_toggles_only_when_it_differs(monkeypatch):
    from eli.integrations.media import system_session
    monkeypatch.setattr(cp.pc, "LINUX", False)
    monkeypatch.setattr(cp.pc, "MACOS", True)
    monkeypatch.setattr(cp.pc, "WINDOWS", False)
    toggled = []
    monkeypatch.setattr(system_session, "shuffle_state", lambda: {"player": "Spotify", "shuffle": True})
    monkeypatch.setattr(system_session, "toggle_shuffle",
                        lambda: toggled.append(1) or {"player": "Spotify", "shuffle": False})
    assert cp.spotify_shuffle(None, "on")["shuffle"] is True and toggled == []
    assert cp.spotify_shuffle(None, "off")["shuffle"] is False and toggled == [1]


def test_the_shuffle_action_passes_the_state_it_was_asked_for(monkeypatch):
    from eli.execution.effectors import media
    import eli.integrations.media.cross_platform as cross
    asked = []
    monkeypatch.setattr(media, "_resolve_media_target", lambda target, what: "spotify")
    monkeypatch.setattr(cross, "spotify_shuffle", lambda p, mode="Toggle": asked.append(mode) or {"ok": True})
    media._h_shuffle_media("SHUFFLE_MEDIA", {"state": "off"})
    media._h_shuffle_media("SHUFFLE_MEDIA", {})
    media._h_media_control("MEDIA_CONTROL", {"command": "shuffle", "state": True})
    assert asked == ["Off", "Toggle", "On"]


def test_a_transport_command_on_a_named_player_that_is_not_running_starts_it_first(monkeypatch):
    """"next on spotify" with Spotify closed went to whatever player was there, or to none. The named
    app is started (and its player waited for) before the command; a pause or stop has nothing to do
    and starts nothing; an app that cannot be started is said so."""
    from eli.execution.effectors import media
    import eli.system.portable_app_control as pac
    from eli.integrations.mpris import playerctl_backend as pb
    running, opened, sent = {"spotify": False}, [], []
    monkeypatch.setattr(pac, "_app_running", lambda needles, loose=True: running["spotify"])
    monkeypatch.setattr(pac, "open_app", lambda name: opened.append(name) or running.update(spotify=True) or {"ok": True})
    monkeypatch.setattr(pac, "wait_bound", lambda kind, key: 0.0)
    monkeypatch.setattr(pac, "_record_timing", lambda *a, **k: None)
    monkeypatch.setattr(pb, "_has", lambda tool: True)
    monkeypatch.setattr(pb, "list_players", lambda: ["spotify"] if running["spotify"] else [])
    monkeypatch.setattr(media, "next_media", lambda target=None: sent.append(("next", target)) or {"ok": True})
    monkeypatch.setattr(media, "pause_media", lambda target=None: sent.append(("pause", target)) or {"ok": True})
    media._h_media_control("MEDIA_CONTROL", {"command": "pause", "target": "spotify"})
    assert opened == [] and sent == [("pause", "spotify")], "a pause started the player"
    sent.clear()
    from eli.execution.effectors.registry import get as _effector
    _effector("NEXT_MEDIA")("NEXT_MEDIA", {"target": "spotify"})
    assert opened == ["spotify"] and sent == [("next", "spotify")]
    running["spotify"] = False
    monkeypatch.setattr(pac, "open_app", lambda name: {"ok": False, "content": "no such app here"})
    sent.clear()
    out = media._h_media_control("MEDIA_CONTROL", {"command": "next", "target": "spotify"})
    assert out["ok"] is False and out["cause"] == "missing_resource" and "no such app here" in out["content"]
    assert sent == []
