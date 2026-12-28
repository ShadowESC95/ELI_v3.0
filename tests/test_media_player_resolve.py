"""MPRIS player-target resolution (regression, 2026-07-05).

The dashboard's now-playing widget passes the live MPRIS id (e.g. "firefox.instance_1_125")
to control a browser tab. `_target_terms` rewrote underscores to spaces, so the exact id
failed to match its OWN name → `resolve_player_target` returned None → every pause/play
silently no-op'd (the "Netflix/YouTube pause does nothing" bug). This locks in that an
exact id (any case) and an underscore-bearing partial both resolve.
"""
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
