"""MPRIS player-target resolution (regression, 2026-07-05).

The dashboard's now-playing widget passes the live MPRIS id (e.g. "firefox.instance_1_125")
to control a browser tab. `_target_terms` rewrote underscores to spaces, so the exact id
failed to match its OWN name → `resolve_player_target` returned None → every pause/play
silently no-op'd (the "Netflix/YouTube pause does nothing" bug). This locks in that an
exact id (any case) and an underscore-bearing partial both resolve.
"""
import pytest

import eli.integrations.mpris.playerctl_backend as mp

_PLAYERS = [
    {"player": "firefox.instance_1_125", "status": "playing", "title": "Netflix",
     "artist": "", "album": "", "url": "https://netflix.com", "identity": "Firefox",
     "desktop_entry": "firefox"},
    {"player": "spotify", "status": "paused", "title": "A Song",
     "artist": "Band", "album": "LP", "url": "", "identity": "Spotify", "desktop_entry": "spotify"},
]


def _patch(monkeypatch):
    monkeypatch.setattr(mp, "list_player_infos", lambda: [dict(p) for p in _PLAYERS])
    monkeypatch.setattr(mp, "list_players", lambda: [p["player"] for p in _PLAYERS])


def test_exact_browser_id_resolves(monkeypatch):
    _patch(monkeypatch)
    assert mp.resolve_player_target("firefox.instance_1_125", command="pause") == "firefox.instance_1_125"


def test_exact_id_is_case_insensitive(monkeypatch):
    _patch(monkeypatch)
    assert mp.resolve_player_target("FIREFOX.INSTANCE_1_125") == "firefox.instance_1_125"


def test_partial_id_with_underscores_resolves(monkeypatch):
    _patch(monkeypatch)
    assert mp.resolve_player_target("instance_1_125") == "firefox.instance_1_125"


def test_friendly_name_still_resolves(monkeypatch):
    _patch(monkeypatch)
    assert mp.resolve_player_target("spotify") == "spotify"
    assert mp.resolve_player_target("netflix", command="pause") == "firefox.instance_1_125"


def test_a_title_a_player_holds_is_resumed_and_one_it_does_not_is_talk(monkeypatch):
    """"resume dune!" with that film paused in the browser was left to the model's guess."""
    from eli.execution.router_enhanced import route
    _patch(monkeypatch)
    held = route("resume a song by band!")
    assert (held["action"], held["args"]["command"], held["args"]["target"]) == ("MEDIA_CONTROL", "play", "a song by band")
    assert route("resume the garden wall")["action"] == "CHAT"


def _spotify_and_the_browser(session_bus, song, film, title="S1 E4 – The Ghouls", artist="Fallout"):
    return (session_bus.player("spotify", "Spotify", status=song, track={"title": "The 3rd World", "artist": "Immortal Technique"}),
            session_bus.player("firefox.instance_1_517", "Mozilla Firefox", status=film, track={"title": title, "artist": artist}))


@pytest.mark.parametrize("said, song, film, after", [
    ("pause fallout", "Playing", "Playing", ("Playing", "Paused")),
    ("resume fallout", "Paused", "Paused", ("Paused", "Playing")),
    ("play fallout", "Paused", "Paused", ("Paused", "Playing")),
    ("pause the 3rd world", "Playing", "Playing", ("Paused", "Playing")),
    ("just resume the browser", "Paused", "Paused", ("Paused", "Playing")),
])
def test_what_is_named_is_what_is_paused_or_resumed(session_bus, said, song, film, after):
    """With a song and an episode both open, "pause fallout" paused the song, "resume fallout" played it, and "play
    fallout" asked whether to play it on Spotify or YouTube."""
    from eli.execution.executor_enhanced import execute
    from eli.execution.router_enhanced import route
    spotify, browser = _spotify_and_the_browser(session_bus, song, film)
    intent = route(said)
    said_back = execute(intent["action"], intent["args"])
    assert (spotify.status, browser.status) == after, said_back


def test_a_name_no_title_has_goes_to_the_browser_before_the_music(session_bus):
    from eli.execution.effectors.media import pause_media
    spotify, browser = _spotify_and_the_browser(session_bus, "Playing", "Playing", title="Netflix", artist="")
    pause_media("fallout")
    assert (spotify.status, browser.status) == ("Playing", "Paused")
    pause_media("fallout")
    assert spotify.status == "Paused", "the browser was paused already, so what still plays is"


def test_an_artist_asked_for_is_not_the_song_of_theirs_that_is_paused(session_bus):
    _spotify_and_the_browser(session_bus, "Paused", "Paused")
    assert mp.player_holding("immortal technique", "play", paused_title=True) is None
    assert mp.player_holding("fallout", "play", paused_title=True) == "firefox.instance_1_517"
