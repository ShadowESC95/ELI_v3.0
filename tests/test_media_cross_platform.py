"""The media backend: Spotify, mpv and the OS media session."""
import os
import shutil
import subprocess
import time

import pytest

from eli.integrations.media import cross_platform as cp


def test_a_program_runs_by_its_own_name_not_by_a_command_line_that_mentions_it(running_program):
    running_program("quillpad")
    assert cp.is_process_running("quillpad") is True
    mention = subprocess.Popen(["sh", "-c", "sleep 600; : ledgerly"])
    try:
        assert cp.is_process_running("ledgerly") is False, "a command line naming it is not the program"
    finally:
        mention.kill()
        mention.wait()


def test_mpv_apply_browser_autoplay():
    from eli.integrations.media.youtube_playback import yt_apply_browser_autoplay, yt_mix_url
    mix = yt_mix_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    url = yt_apply_browser_autoplay(mix)
    assert "autoplay=1" in url
    assert "start_radio=1" in url


def test_mpv_takes_commands_and_answers_over_its_ipc_socket(tmp_path):
    """A real mpv, idle, with no audio or video out."""
    if not shutil.which("mpv"):
        pytest.skip("needs mpv")
    sock = tmp_path / "mpv.sock"
    mpv = subprocess.Popen(["mpv", "--idle=yes", "--no-terminal", "--no-config", "--vo=null", "--ao=null",
                            f"--input-ipc-server={sock}"], stdin=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 10
        while cp.mpv_ipc_send(["get_property", "idle-active"], sock_path=str(sock), want_response=True) is not True:
            assert time.monotonic() < end and mpv.poll() is None, "mpv did not open its socket"
            time.sleep(0.05)
        assert cp.mpv_ipc_send(["set_property", "volume", 37], sock_path=str(sock)) is True
        assert cp.mpv_ipc_send(["get_property", "volume"], sock_path=str(sock), want_response=True) == 37.0
        assert cp.mpv_ipc_send(["set_property", "no-such-property", 1], sock_path=str(sock)) is False
        assert cp.mpv_ipc_send(["get_property", "volume"], sock_path=str(tmp_path / "none.sock"),
                               want_response=True) is None
    finally:
        mpv.kill()
        mpv.wait()


# ── typing into Spotify's own search box: a real desktop, session bus and process ──
_FERRY = {"title": "Night Ferry", "artist": "Harbour Lights", "album": "Tides"}
_ASKED = "night ferry by harbour lights"


def _spotify(x_desktop, session_bus, running_program, track, *, window=True):
    """Spotify as ELI sees it: a program called spotify, its MPRIS player, and its window."""
    running_program("spotify")
    player = session_bus.player("spotify", "Spotify", status="Paused", track=track)
    return (x_desktop.app_window("Spotify Premium", "Spotify") if window else None), player


def _typed(events, win) -> str:
    """The key presses `win` got, as text: letters as typed, other keys as <Name>."""
    return "".join(k if len(k) == 1 else " " if k == "space" else f"<{k}>"
                   for wid, kind, k in events if kind == "key" and wid == win.id)


def test_the_query_is_typed_into_spotifys_search_and_the_track_is_checked(x_desktop, session_bus, running_program):
    spotify, player = _spotify(x_desktop, session_bus, running_program, _FERRY)
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    assert x_desktop.until(lambda: x_desktop.active() == other.id)
    assert cp.spotify_search_type_and_play(_ASKED) is True
    events = x_desktop.received()
    typed = _typed(events, spotify)
    assert typed.index("<Control_L>l") < typed.index(_ASKED) < typed.index("<Down>") < typed.index("<Return>")
    assert _typed(events, other) == ""
    assert "Play" in player.asked and player.status == "Playing"


def test_nothing_is_typed_while_spotify_has_no_window_to_focus(x_desktop, session_bus, running_program):
    """A build that trusted focus_app() typed a play request into ELI's own chat box."""
    _spotify(x_desktop, session_bus, running_program, _FERRY, window=False)
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    assert cp.spotify_search_type_and_play(_ASKED) is False
    assert _typed(x_desktop.received(), other) == ""


def test_typing_stops_when_another_window_takes_the_focus(x_desktop, session_bus, running_program):
    """Focus confirmed and then taken before the query is typed: re-checked, nothing typed."""
    import threading
    from Xlib import X, display
    spotify, _ = _spotify(x_desktop, session_bus, running_program, _FERRY)
    other = x_desktop.app_window("Ledgerly", "Ledgerly")
    watcher = display.Display(x_desktop.name)
    watcher.create_resource_object("window", spotify.id).change_attributes(event_mask=X.KeyPressMask)
    watcher.sync()

    def take_focus():      # another app raising itself the moment Spotify gets a key
        try:
            while True:
                if watcher.next_event().type == X.KeyPress:
                    subprocess.run(["wmctrl", "-i", "-a", hex(other.id)], env={**os.environ, "DISPLAY": x_desktop.name})
        except Exception:
            return
    threading.Thread(target=take_focus, daemon=True).start()
    try:
        assert cp.spotify_search_type_and_play(_ASKED) is False
        events = x_desktop.received()
        assert _ASKED not in _typed(events, spotify) and _typed(events, other) == ""
    finally:
        watcher.close()


def test_a_search_that_leaves_another_track_playing_is_retried_then_not_claimed(x_desktop, session_bus,
                                                                                 running_program):
    """Down+Enter can fire before the suggestions load; Play then resumes whatever was queued."""
    spotify, player = _spotify(x_desktop, session_bus, running_program,
                               {"title": "Paper Boats", "artist": "Ledger Kites", "album": "Shore"})
    assert cp.spotify_search_type_and_play(_ASKED) is False
    assert _typed(x_desktop.received(), spotify).count(_ASKED) == 2, "the retry types the query again"
    assert player.status == "Playing"


def test_the_playing_track_is_matched_against_what_was_asked_for(session_bus):
    player = session_bus.player("spotify", "Spotify", status="Playing", track=_FERRY)
    assert cp.track_query_matches_now_playing("night ferry harbour lights") is True
    assert cp.track_query_matches_now_playing("night ferry by harbour lights") is True
    assert cp.track_query_matches_now_playing("paper boats by ledger kites") is False
    player.track = {}
    assert cp.track_query_matches_now_playing("night ferry by harbour lights") is False


def test_with_no_player_on_the_bus_nothing_matches(session_bus):
    assert cp.track_query_matches_now_playing("night ferry by harbour lights") is False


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
def test_shuffle_is_held_off_and_put_back(session_bus):
    player = session_bus.player("spotify", "Spotify", status="Playing", track=_FERRY, shuffle=True)
    with cp.spotify_shuffle_held_off() as held:
        assert held.was_on is True and player.shuffle is False
    assert player.shuffle is True
    assert [a for a in player.asked if a[0] == "Shuffle"] == [("Shuffle", False), ("Shuffle", True)]
    player.shuffle, player.asked[:] = False, []
    with cp.spotify_shuffle_held_off():
        pass
    assert [a for a in player.asked if a[0] == "Shuffle"] == []


# ── an album is judged by its album ────────────────────────────────────────────────────────────────
def test_album_is_judged_by_the_playing_tracks_album():
    now = {"artist": "Veridian", "title": "Harbour", "album": "Salt and a Stone (Remastered)"}
    assert cp.album_matches("salt and a stone", "veridians", now) is True
    assert cp.album_matches("salt and a stone", "copper tides", now) is False
    assert cp.album_matches("north and south", "", now) is False


# ── shuffle says what the player reports, and "shuffle on/off" sets it ───────────────────────────────
def test_a_shuffle_toggle_says_the_state_the_player_reports_after(session_bus):
    """"Shuffle toggle — spotify" said nothing of whether shuffle was now on, and a reply claiming it
    was off had nothing to be held to."""
    player = session_bus.player("spotify", "Spotify", status="Playing", track=_FERRY, shuffle=True)
    r = cp.spotify_shuffle("spotify")
    assert r["ok"] is True and r["shuffle"] is False and player.shuffle is False
    assert r["content"] == "🔀 Shuffle off — spotify"


def test_shuffle_on_or_off_sets_it_and_a_change_not_taken_is_a_failure(session_bus):
    player = session_bus.player("spotify", "Spotify", status="Playing", track=_FERRY, shuffle=True)
    assert cp.spotify_shuffle("spotify", "On")["shuffle"] is True and player.shuffle is True, "on stays on"
    assert cp.spotify_shuffle("spotify", "off")["shuffle"] is False and player.shuffle is False
    stuck = session_bus.player("vlc", "VLC", status="Playing", track=_FERRY, shuffle=True, takes_shuffle=False)
    r = cp.spotify_shuffle("vlc", "Off")
    assert r["ok"] is False and r["shuffle"] is True and "still on" in r["content"] and stuck.shuffle is True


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


def test_the_shuffle_action_passes_the_state_it_was_asked_for(session_bus):
    from eli.execution.effectors import media
    player = session_bus.player("spotify", "Spotify", status="Playing", track=_FERRY, shuffle=True)
    media._h_shuffle_media("SHUFFLE_MEDIA", {"state": "off"})
    assert player.shuffle is False
    media._h_shuffle_media("SHUFFLE_MEDIA", {})
    assert player.shuffle is True
    media._h_media_control("MEDIA_CONTROL", {"command": "shuffle", "state": True})
    assert player.shuffle is True and player.asked[-1] == ("Shuffle", True)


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
