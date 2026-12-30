"""Regression: 'play X by Y on spotify' must open ONLY Spotify — never YouTube.

User report: requesting a Spotify song opened the search in BOTH YouTube and
Spotify and never actually played. Root cause was play_specific()'s Spotify
branch only returning when the dbus search reported success; on any failure it
fell through into the YouTube sections and opened a second platform.

These tests assert that an explicit Spotify target stays on Spotify in both the
success and the unreachable-Spotify paths.
"""
from __future__ import annotations

import shutil
import subprocess

from eli.execution.effectors import media as ex
from eli.integrations.media import cross_platform as cp


def _install_capture(monkeypatch, *, run_rc=0, run_stdout="Playing"):
    calls = {"popen": [], "run": []}

    class _P:
        pid = 1

    class _R:
        returncode = run_rc
        stdout = run_stdout
        stderr = ""

    def fake_popen(argv, *a, **k):
        calls["popen"].append(list(argv) if isinstance(argv, (list, tuple)) else [str(argv)])
        return _P()

    def fake_run(argv, *a, **k):
        calls["run"].append(list(argv) if isinstance(argv, (list, tuple)) else [str(argv)])
        return _R()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(ex.time, "sleep", lambda *_a, **_k: None)
    return calls


def _has_youtube(calls):
    blob = " ".join(" ".join(c) for c in calls["popen"] + calls["run"]).lower()
    return ("youtube" in blob) or ("ytsearch" in blob) or ("ytdl" in blob)


_ASKED = "night ferry by harbour lights"


def _on_spotify(only_programs, session_bus, running_program, track=None, **state):
    progs = only_programs(real=("playerctl", "dbus-send"), kept=("xdg-open",))
    player = None
    if track is not None:
        running_program("spotify")
        player = session_bus.player("spotify", "Spotify", **{"status": "Playing", "track": track, **state})
    return progs, player


def _opened_youtube(progs) -> bool:
    return any(w in " ".join(run).lower() for run in progs.ran() for w in ("youtube", "ytsearch", "ytdl"))


def test_spotify_target_plays_and_never_opens_youtube(only_programs, session_bus, running_program):
    """Status alone ("Playing") is also true of a stale track the request never touched: the live
    metadata is what confirms the right song is playing."""
    progs, player = _on_spotify(only_programs, session_bus, running_program,
                                {"title": "Night Ferry", "artist": "Harbour Lights", "album": "Tides"})
    res = ex.play_specific(_ASKED, "spotify")
    assert res["action"] == "PLAY_MEDIA" and res.get("played") is True, res
    assert not _opened_youtube(progs), "Spotify request must not open YouTube"
    assert res["track"]["source"] == "spotify" and res["track"]["confirmed"] is True
    assert res["track"].get("title") == "Night Ferry" and res["track"].get("artist") == "Harbour Lights"


def test_spotify_unreachable_reports_search_only_not_youtube(only_programs, session_bus, running_program):
    """No Spotify running and no player on the bus: an honest search-only answer, never YouTube."""
    progs, _ = _on_spotify(only_programs, session_bus, running_program)
    res = ex.play_specific(_ASKED, "spotify")
    assert res["action"] == "PLAY_MEDIA" and res.get("played") is not True
    assert res.get("search_only") is True and res.get("target") == "spotify"
    assert not _opened_youtube(progs)


def test_spotify_stale_track_resuming_is_not_reported_as_the_requested_song(only_programs, session_bus,
                                                                            running_program):
    """Spotify resumed a track queued earlier: playerctl says "Playing", but it is not the song asked
    for, and ELI said it was."""
    progs, player = _on_spotify(only_programs, session_bus, running_program,
                                {"title": "Paper Boats", "artist": "Ledger Kites", "album": "Shore"})
    res = ex.play_specific(_ASKED, "spotify")
    assert res["action"] == "PLAY_MEDIA"
    assert res.get("played") is not True, "must not claim success for an unrelated stale track"
    assert res.get("search_only") is True
    assert not _opened_youtube(progs), "must not fall through to YouTube either"
    searched = [asked[1] for asked in player.asked if isinstance(asked, tuple) and asked[0] == "OpenUri"]
    assert any(uri.startswith("spotify:search:") and "night ferry" in uri for uri in searched), player.asked
    assert "Pause" not in player.asked, "what the user had on before the search plays on"


_BEST_KNOWN = {"title": "Low Water", "artist": "Tamsin Vale", "album": "Shore"}
_FOR_THE_WORD_TRACK = {"title": "Track 10", "artist": "Ledger Kites", "album": "Mixtape"}


def _asks_for_the_third_harbour(only_programs, session_bus, running_program, finds):
    _, player = _on_spotify(only_programs, session_bus, running_program,
                            {"title": "Paper Boats", "artist": "Ledger Kites", "album": "Shore"}, status="Paused", finds=finds)
    return ex.play_specific("the third harbour by tamsin vale", "spotify"), player


def test_a_song_whose_number_is_written_otherwise_is_the_song_asked_for(only_programs, session_bus, running_program):
    """Asked for "the third …", Spotify started "The 3rd …" at once; it was turned down after three seconds."""
    res, player = _asks_for_the_third_harbour(only_programs, session_bus, running_program, {
        "the third harbour tamsin vale": {"title": "The 3rd Harbour", "artist": "Tamsin Vale", "album": "Shore"},
        "track": _FOR_THE_WORD_TRACK})
    assert res["played"] is True and player.track["title"] == "The 3rd Harbour" and player.status == "Playing"


def test_the_search_by_title_and_artist_reaches_spotify_whole(only_programs, session_bus, running_program):
    """Its colons were sent bare, so Spotify searched for "track" and played a song named "Track 10"."""
    res, player = _asks_for_the_third_harbour(only_programs, session_bus, running_program, {
        "the third harbour tamsin vale": _BEST_KNOWN, "track": _FOR_THE_WORD_TRACK,
        "track:the third harbour artist:tamsin vale": {"title": "The Third Harbour", "artist": "Tamsin Vale", "album": "Shore"}})
    assert res["played"] is True and player.track["title"] == "The Third Harbour"


def test_a_song_nobody_asked_for_is_not_left_playing(only_programs, session_bus, running_program):
    res, player = _asks_for_the_third_harbour(only_programs, session_bus, running_program, {
        "the third harbour tamsin vale": _BEST_KNOWN, "track:the third harbour artist:tamsin vale": _FOR_THE_WORD_TRACK})
    assert res["played"] is False and res["mismatch"] is True and player.status == "Paused"
    assert "Low Water" in res["response"] and "Track 10" in res["response"] and "paused" in res["response"]


def test_yt_mix_url_adds_radio_playlist():
    from eli.integrations.media.youtube_playback import yt_mix_url
    assert yt_mix_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == \
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDdQw4w9WgXcQ"
    assert yt_mix_url("https://www.youtube.com/watch?v=abc123XYZ_-&t=5").endswith("list=RDabc123XYZ_-")
    assert yt_mix_url(None) is None
    assert "list=RD" not in yt_mix_url("https://www.youtube.com/results?search_query=x")


def test_youtube_dot_com_uses_autoplay_mix_in_browser(monkeypatch):
    from eli.integrations.media import youtube_playback as yp
    opened = []
    monkeypatch.setattr(yp, "yt_resolve_watch_url", lambda q: "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    monkeypatch.setattr("eli.integrations.media.media_deps.yt_dlp_argv", lambda *a, **k: [])
    monkeypatch.setattr(ex, "_open_in_browser", lambda url: opened.append(url))
    monkeypatch.setattr(yp, "yt_autoplay_enabled", lambda: True)

    res = ex.play_specific("real night owl", "youtube website")

    assert res["action"] == "PLAY_MEDIA"
    assert opened, "browser was not opened"
    url = opened[0]
    assert "list=RD" in url
    assert "autoplay=1" in url
    assert "start_radio=1" in url


def test_spotify_playback_confirmed_rejects_unchanged_stale_track(monkeypatch):
    """Regression: the album/playlist search-tab fallbacks had the same bare
    `if _spotify_play():` false-positive the track fallback had — a stale,
    already-playing track reports identical "Playing" status whether or not
    anything new actually got selected. Used by both fallbacks now."""
    monkeypatch.setattr(ex, "_spotify_play", lambda: True)
    monkeypatch.setattr(ex, "_spotify_live_meta",
                         lambda *a, **k: ("▶ Playing", "Quiet Machine", "Harbour Streets"))
    before = ("Quiet Machine", "Harbour Streets")
    assert ex._spotify_playback_confirmed(before) is False


def test_spotify_playback_confirmed_accepts_a_real_change(monkeypatch):
    monkeypatch.setattr(ex, "_spotify_play", lambda: True)
    monkeypatch.setattr(ex, "_spotify_live_meta",
                         lambda *a, **k: ("▶ Playing", "Pink Floyd", "Breathe"))
    before = ("", "")
    assert ex._spotify_playback_confirmed(before) is True


def test_spotify_playback_confirmed_checks_hint_when_given(monkeypatch):
    """An album play must verify the live artist matches the requested album's
    artist, not just that *some* different track started."""
    monkeypatch.setattr(ex, "_spotify_play", lambda: True)
    monkeypatch.setattr(ex, "_spotify_live_meta",
                         lambda *a, **k: ("▶ Playing", "Some Other Artist", "Unrelated Track"))
    before = ("", "")
    assert ex._spotify_playback_confirmed(before, hint="pink floyd") is False


def test_spotify_playback_confirmed_false_when_play_itself_fails(monkeypatch):
    monkeypatch.setattr(ex, "_spotify_play", lambda: False)
    assert ex._spotify_playback_confirmed(("", "")) is False


def test_my_liked_songs_without_the_word_playlist_opens_liked_collection(monkeypatch):
    """Regression (live session): "play my liked songs in spotify" has no
    literal "playlist" in it, so playlist_name() extracted nothing and the
    liked-songs branch (gated behind a truthy extracted name) never ran —
    the phrase got typed verbatim into Spotify's track search, which then
    reported a false "Playing" success by resuming whatever track was
    already queued from before. Must open the real Liked Songs collection."""
    monkeypatch.setattr(shutil, "which",
                        lambda c: f"/usr/bin/{c}" if c in
                        {"xdg-open", "dbus-send", "playerctl"} else None)
    _install_capture(monkeypatch, run_rc=0, run_stdout="Playing")

    opened = []
    monkeypatch.setattr(ex, "_spotify_open_liked_songs", lambda: opened.append(1) or True)
    live_meta = iter([("", ""), ("Some Artist", "Some Track")])
    monkeypatch.setattr(ex, "_spotify_live_meta", lambda player="spotify": ("", *next(live_meta)))

    res = ex.play_specific("my liked songs", "spotify")

    assert opened == [1], "must open the real Liked Songs collection, not search for it"
    assert res.get("kind") == "liked_songs"
    assert res.get("played") is True


def test_my_liked_playlist_opens_liked_collection_not_a_named_playlist_search(monkeypatch):
    """Regression: "play my liked playlist on spotify" extracted playlist
    name "liked" (the generic "X playlist" pattern), but is_liked_songs()
    required "liked song(s)" and rejected bare "liked" — so it searched
    Spotify for a playlist literally named "liked" instead."""
    monkeypatch.setattr(shutil, "which",
                        lambda c: f"/usr/bin/{c}" if c in
                        {"xdg-open", "dbus-send", "playerctl"} else None)
    _install_capture(monkeypatch, run_rc=0, run_stdout="Playing")

    opened = []
    searched = []
    monkeypatch.setattr(ex, "_spotify_open_liked_songs", lambda: opened.append(1) or True)
    monkeypatch.setattr(ex, "_spotify_search", lambda q, prefer=None: searched.append(q) or True)
    live_meta = iter([("", ""), ("Some Artist", "Some Track")])
    monkeypatch.setattr(ex, "_spotify_live_meta", lambda player="spotify": ("", *next(live_meta)))

    res = ex.play_specific("my liked playlist", "spotify")

    assert opened == [1]
    assert searched == [], "must not fall through to a named-playlist search for 'liked'"
    assert res.get("kind") == "liked_songs"


def test_artist_album_name_phrasing_reaches_the_album_block_not_track_search(monkeypatch):
    """Regression (live session): "play veridians album salt and a stone" and
    "play the copper tides album ox" both fell through to the generic
    track-search fallback, typing the whole phrase verbatim and playing an
    unrelated top result — album_request() didn't recognise "ARTIST album
    ALBUMNAME" phrasing at all (fixed separately in spotify_intent). This
    confirms play_specific() actually routes through the album path now
    that the parser recognises it, rather than falling to track search."""
    monkeypatch.setattr(shutil, "which",
                        lambda c: f"/usr/bin/{c}" if c in
                        {"xdg-open", "dbus-send", "playerctl"} else None)
    _install_capture(monkeypatch, run_rc=0, run_stdout="Playing")

    searched, track_search_calls = [], []
    monkeypatch.setattr(cp, "spotify_search_autoplays", lambda: True)
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_play_top_search_result",
                        lambda q, timeout=10.0, launch=True, accept=None: searched.append(q) or False)
    monkeypatch.setattr(ex, "_spotify_search",
                         lambda q, prefer=None: track_search_calls.append((q, prefer)) or False)
    monkeypatch.setattr(ex, "_spotify_play_track",
                        lambda q, **k: (_ for _ in ()).throw(AssertionError("an album is not a track search")))

    out = ex.play_specific("the copper tides album ox", "spotify")

    assert out["kind"] == "album"
    assert searched == ["ox copper tide", "album:ox artist:copper tide"]
    assert not track_search_calls

    searched.clear()
    monkeypatch.setattr(cp, "spotify_search_autoplays", lambda: False)
    monkeypatch.setattr(ex, "_spotify_running", lambda: True)
    ex.play_specific("the copper tides album ox", "spotify")
    assert ("ox copper tide", "albums") in track_search_calls and not searched


def _nothing_plays(monkeypatch):
    """Every player ELI has is a failure if it is reached."""
    def _never(*a, **k):
        raise AssertionError("no other service may be used")
    monkeypatch.setattr(ex, "_play_on_spotify", _never)
    monkeypatch.setattr(ex, "_spotify_play_track", _never)
    monkeypatch.setattr("eli.integrations.media.youtube_playback.attempt_youtube_mpv", _never)
    monkeypatch.setattr(ex, "_open_in_browser", _never)


def test_play_on_an_unknown_site_opens_that_site_and_plays_nothing_else(monkeypatch):
    """"play X on <site>" with no player for the site played a Spotify track or a YouTube video and
    never mentioned the site."""
    _nothing_plays(monkeypatch)
    opened = []
    monkeypatch.setattr(ex, "_execute_impl",
                        lambda action, args: opened.append((action, args)) or {"ok": True, "action": action})
    out = ex.play_specific("the lighthouse keeper", "movy.xy")
    assert opened == [("OPEN_URL", {"url": "https://movy.xy/"})]
    assert out["played"] is False and "movy.xy" in out["response"]
    assert "the lighthouse keeper" in out["response"]


def test_a_files_name_is_not_opened_as_a_site(monkeypatch):
    """A step of a task said the file it was to write as the player, and ELI opened https://cost.txt/."""
    _nothing_plays(monkeypatch)
    import eli.runtime.site_address as sa
    monkeypatch.setattr(sa, "named", lambda name, **k: {"url": "https://looked.up/"})
    monkeypatch.setattr(ex, "_execute_impl", lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing to open")))
    out = ex.play_specific("run cost.py", "cost.txt")
    assert out["ok"] is False and out["error"] == "unknown_site" and "a file's name" in out["response"]



def test_play_on_a_site_with_no_known_address_says_so(monkeypatch):
    _nothing_plays(monkeypatch)
    import eli.runtime.site_address as sa
    monkeypatch.setattr(sa, "named", lambda name, **k: {"why": "network access is switched off"})
    monkeypatch.setattr(ex, "_execute_impl", lambda *a, **k: (_ for _ in ()).throw(AssertionError("nothing to open")))
    out = ex.play_specific("the lighthouse keeper", "movy")
    assert out["ok"] is False and out["error"] == "unknown_site"
    assert "network access is switched off" in out["response"]


def _record(monkeypatch, runs):
    import eli.runtime.action_outcomes as ao
    import time as _t
    now = _t.time()
    monkeypatch.setattr(ao, "_runs", lambda **k: [
        {"action": "PLAY_MEDIA", "worked": True, "ts": now - i, "args": args, "result": {"played": True}}
        for i, args in enumerate(runs)])


def test_a_bare_title_with_spotify_open_is_asked_about(monkeypatch):
    """Where a 'play X' went depended only on whether Spotify was running: a show's title played a
    song of that name."""
    _record(monkeypatch, [])
    monkeypatch.setattr(ex, "_spotify_running", lambda: True)
    _nothing_plays(monkeypatch)
    out = ex.play_specific("puffin cove", None)
    assert out["asks_user"] is True and out["played"] is False
    assert {c["command"] for c in out["choices"]} == {"play puffin cove on spotify", "play puffin cove on youtube"}
    assert out["awaiting"]["command"] == "play puffin cove on {answer}"


def test_a_show_never_goes_to_spotify(monkeypatch):
    _record(monkeypatch, [])
    monkeypatch.setattr(ex, "_spotify_running", lambda: True)
    _nothing_plays(monkeypatch)
    out = ex.play_specific("puffin cove season 2 episode 3", None)
    assert out["asks_user"] is True
    assert all("spotify" not in c["command"] for c in out["choices"])


def test_where_the_person_played_the_same_thing_is_where_it_goes(monkeypatch):
    _record(monkeypatch, [{"query": "puffin cove", "target": "youtube"}])
    monkeypatch.setattr(ex, "_spotify_running", lambda: True)
    from eli.integrations.media.spotify_intent import media_request
    assert ex._where_to_play(media_request("puffin cove")) == "youtube"
    _record(monkeypatch, [{"query": "silver lanterns by veridian", "target": "youtube"}])
    assert ex._where_to_play(media_request("harbour lights by copper tides")) == "youtube"
    _record(monkeypatch, [{"query": "north and south", "target": "youtube"}])
    assert ex._where_to_play(media_request("puffin cove")) is None


def test_songs_similar_to_a_song_start_from_that_song(monkeypatch):
    """'songs similar to X' was searched as the title of one track and could never be accepted."""
    asked = []

    def _track(q):
        asked.append(q)
        ex._MEDIA_STATE["title"] = "Veridian — Silver Lanterns"
        return {"ok": True, "action": "PLAY_MEDIA", "played": True, "content": "x", "response": "x"}

    monkeypatch.setattr(ex, "_spotify_play_track", _track)
    out = ex.play_specific("songs similar to silver lanterns", "spotify")
    assert asked == ["silver lanterns"]
    assert out["played"] is True and out["kind"] == "similar" and out["seed"] == "silver lanterns"


def test_a_style_is_played_as_a_playlist_not_a_title(monkeypatch):
    searched = []
    monkeypatch.setattr(ex, "_spotify_play_track",
                        lambda q: (_ for _ in ()).throw(AssertionError("a style is not a track title")))
    monkeypatch.setattr(ex, "_spotify_search", lambda q, prefer=None: searched.append((q, prefer)) or True)
    monkeypatch.setattr(ex, "_spotify_live_meta", lambda *a, **k: ("▶ Playing", "Quiet Machine", "Rain"))
    monkeypatch.setattr(ex, "_spotify_playback_confirmed", lambda before, hint="": True)
    monkeypatch.setattr(ex, "_spotify_clear_track_repeat", lambda: False)
    monkeypatch.setattr(ex.time, "sleep", lambda *_a, **_k: None)
    import time as _t
    monkeypatch.setattr(_t, "sleep", lambda *_a, **_k: None)
    out = ex.play_specific("some lo-fi", "spotify")
    assert searched == [("lo-fi", "playlists")]
    assert out["played"] is True and out["kind"] == "genre"


def test_an_album_asked_for_with_its_artist_reaches_the_album_and_not_a_track_search(monkeypatch):
    """'play the album T by A' never reached the album path, and a failed album fell into a track
    search of the raw words, 'album' included."""
    searched = []
    monkeypatch.setattr(cp, "spotify_search_autoplays", lambda: True)
    monkeypatch.setattr(cp, "spotify_launch_if_needed", lambda: True)
    monkeypatch.setattr(cp, "spotify_play_top_search_result",
                        lambda q, timeout=10.0, launch=True, accept=None: searched.append(q) or False)
    monkeypatch.setattr(ex, "_spotify_search", lambda q, prefer=None: False)
    monkeypatch.setattr(ex, "_spotify_running", lambda: True)
    monkeypatch.setattr(ex, "_spotify_play_track",
                        lambda q, **k: (_ for _ in ()).throw(AssertionError("an album is not a track search")))
    monkeypatch.setattr("eli.integrations.media.cross_platform.spotify_shuffle_state", lambda: None)
    monkeypatch.setattr("eli.integrations.media.cross_platform.spotify_live_track",
                        lambda player="spotify": {"status": "", "artist": "", "title": "", "album": ""})
    out = ex.play_specific("the album salt and a stone by veridian (the full album)", "spotify")
    assert searched == ["salt and a stone veridian", "album:salt and a stone artist:veridian"]
    assert out["ok"] is False and out["kind"] == "album"
