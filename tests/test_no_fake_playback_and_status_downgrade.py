"""Locks for two defects that made ELI state things that were not true.

1. PLAY_MEDIA on YouTube reported `played: True` the instant mpv was *spawned*, so a
   track that never started was announced as playing (and stderr went to DEVNULL, so
   the reason was unrecoverable afterwards).
2. NOW_PLAYING — a live-state read — was classified as a "soft informational" action
   and silently downgraded to CHAT whenever bus grounding was low. A state query has
   no memory grounding by nature, so the downgrade fired every time and handed the
   question to the model, which invented an answer instead of reporting the truth.
"""
import re
import subprocess

import pytest

from eli.execution.effectors import media as media_impl
from eli.kernel.engine import _is_soft_informational_action


def _manifest_actions() -> set[str]:
    from tests.claims import _helpers as H
    return {str(c["action"]).upper() for c in H.capabilities()}


def test_now_playing_is_never_downgraded():
    """The exact action from the live transcript where ELI confabulated."""
    assert _is_soft_informational_action("NOW_PLAYING") is False


@pytest.mark.parametrize("action", sorted(
    a for a in _manifest_actions()
    if re.search(r"(STATUS|_STATS|_USAGE)$", a) or a == "NOW_PLAYING"
))
def test_every_live_state_action_is_exempt(action):
    """Guards against the enumeration drifting again — this list is derived from the
    shipped manifest, so a newly added *_STATUS action is covered automatically."""
    assert _is_soft_informational_action(action) is False, (
        f"{action} reads live state; downgrading it to CHAT makes ELI guess "
        f"instead of reporting what is actually true."
    )


@pytest.mark.parametrize("action", ["REFRESH_USER_INFO", "SUMMARIZE", "EXPLAIN_TOPIC"])
def test_synthesised_actions_stay_downgradeable(action):
    """The downgrade must keep working for what it was built for."""
    assert _is_soft_informational_action(action) is True


@pytest.mark.parametrize("action", ["PLAY_MEDIA", "VOLUME", "OPEN_APP", "CHAT", "GET_TIME"])
def test_control_actions_stay_exempt(action):
    assert _is_soft_informational_action(action) is False


def _catalogue_controls():
    from eli.tools.registry.capabilities_doc import _C
    return sorted(a for a, entry in _C.items() if entry[0] in ("App & window control", "Input control", "Media"))


@pytest.mark.parametrize("action", _catalogue_controls())
def test_every_control_in_the_catalogue_goes_straight_to_the_executor(action):
    """Live: "maximise browser" ran, was then reclassed as chat for low grounding, and the user
    was shown nothing. MINIMISE_APP was on the direct list; MAXIMISE_WINDOW, FOCUS_APP and
    SWITCH_WORKSPACE had been left off it. The list is now read from the catalogue's grouping."""
    from eli.kernel.stages.fast_actions import _PHASE45_DIRECT_FAST_ACTIONS
    assert action in _PHASE45_DIRECT_FAST_ACTIONS
    assert _is_soft_informational_action(action) is False


def test_the_controls_left_off_the_old_list_are_among_them():
    assert {"MAXIMISE_WINDOW", "FOCUS_APP", "SWITCH_WORKSPACE", "MINIMISE_ALL", "NEXT_WINDOW"} <= set(_catalogue_controls())


class _FakeProc:
    """mpv stand-in. `rc=None` = still running; an int = exited with that code."""

    def __init__(self, rc):
        self._rc = rc
        self.pid = 4242

    def poll(self):
        return self._rc

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


@pytest.fixture
def _yt_env(monkeypatch, tmp_path):
    """Pin the YouTube branch: an mpv and a yt-dlp of the test's own first on PATH (it named the machine's, and a
    yt-dlp installed here is a Python script that the lookup runs, through the fake process below), no real
    network, no real browser."""
    import os
    from eli.integrations.media import youtube_playback as yp
    own = tmp_path / "bin"
    own.mkdir()
    for tool in ("mpv", "yt-dlp"):
        stand_in = own / (tool + (".cmd" if os.name == "nt" else ""))
        stand_in.write_text("@exit /b 0\n" if os.name == "nt" else "#!/bin/sh\nexit 0\n", encoding="utf-8")
        stand_in.chmod(0o755)
    monkeypatch.setenv("PATH", f"{own}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setattr(media_impl, "_mpv_quit", lambda: None)
    monkeypatch.setattr(media_impl, "_set_now_playing", lambda *a, **k: None)
    monkeypatch.setattr(media_impl, "_mpv_ipc", lambda *a, **k: None)
    opened: list[str] = []
    monkeypatch.setattr(media_impl, "_open_in_browser", lambda url: opened.append(url) or True)
    monkeypatch.setattr(yp, "yt_resolve_watch_url", lambda q: "https://youtu.be/stub")
    monkeypatch.setattr(yp, "yt_mix_url", lambda u: u)
    monkeypatch.setenv("ELI_YT_VERIFY_SECONDS", "0.3")
    from eli.core import netguard
    monkeypatch.setattr(netguard, "should_block_network", lambda: False)
    return opened


def test_dead_mpv_is_not_reported_as_playing(monkeypatch, _yt_env):
    """The core regression: mpv exits immediately, so nothing is playing."""
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProc(rc=2))

    result = media_impl.play_specific("some track", target="youtube")

    assert result.get("played") is not True
    assert "Playing" not in (result.get("response") or "")


def test_dead_mpv_falls_back_honestly(monkeypatch, _yt_env):
    """A failed spawn degrades to the browser and says so — no silent success."""
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProc(rc=2))

    result = media_impl.play_specific("some track", target="youtube")

    assert _yt_env, "should have fallen back to opening the browser"
    assert "direct playback failed" in (result.get("response") or "")
    assert result["track"] == {"source": "youtube", "query": result["track"]["query"], "confirmed": False}


def test_failure_message_stays_speakable(monkeypatch, _yt_env):
    """`response` is read aloud by TTS — raw mpv stderr must not leak into it."""
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProc(rc=2))

    response = media_impl.play_specific("some track", target="youtube").get("response") or ""

    for noise in ("ytdl_hook", "Traceback", "protocol handler", "compile-time"):
        assert noise not in response
    assert len(response) < 300


def test_confirmed_load_is_reported_as_playing(monkeypatch, _yt_env):
    """The happy path must still claim playback — the fix must not make ELI mute.

    "Confirmed" means mpv reported a duration, i.e. yt-dlp resolved the URL and the
    demuxer opened the stream. That, not mere liveness, is what licenses "Playing".
    """
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProc(rc=None))
    from eli.integrations.media import youtube_playback as yp
    monkeypatch.setattr(yp, "mpv_load_confirmed", lambda _sock: True)

    result = media_impl.play_specific("some track", target="youtube")

    assert result.get("played") is True
    assert "Playing" in (result.get("response") or "")
    assert result["track"]["source"] == "youtube" and result["track"]["confirmed"] is True
    assert result["track"]["query"], "the words YouTube was searched for"


def test_alive_but_unloaded_mpv_is_not_claimed_as_playing(monkeypatch, _yt_env):
    """The slow-failure gap: a yt-dlp resolve that is still grinding stays ALIVE for
    seconds before it exits. Liveness alone would report that as playing — the original
    defect in slower clothing. Nothing loaded means nothing is claimed."""
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: _FakeProc(rc=None))
    from eli.integrations.media import youtube_playback as yp
    monkeypatch.setattr(yp, "mpv_load_confirmed", lambda _sock: False)

    result = media_impl.play_specific("some track", target="youtube")

    assert result.get("played") is not True
    assert result.get("pending") is True
    assert result["track"]["confirmed"] is False, "a play still resolving is not heard to play"
    response = result.get("response") or ""
    assert "not confirmed" in response.lower() or "still resolving" in response.lower()


def test_mpv_stderr_is_not_discarded(monkeypatch, _yt_env):
    """DEVNULL on stderr is what made the original failure un-diagnosable."""
    captured = {}

    def _spy(argv, *a, **k):
        captured["stderr"] = k.get("stderr")
        return _FakeProc(rc=2)

    monkeypatch.setattr(subprocess, "Popen", _spy)
    media_impl.play_specific("some track", target="youtube")

    assert captured["stderr"] is not subprocess.DEVNULL
    assert hasattr(captured["stderr"], "write"), "stderr must go somewhere readable"
