"""
MPRIS2 / playerctl media control backend for ELI.

Supports:
  - Spotify (desktop app)       — via playerctl, stop→pause workaround
  - VLC, MPV                    — full stop/play/pause/next/prev
  - Browser-based players       — Firefox/Chromium via MPRIS2 extension
  - System volume and mute      — platform_compat, on every system

Player priority (auto-select):
  configured/default player → active player → first available player

Requirements:
  - playerctl
"""
from __future__ import annotations

import os
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

from eli.utils import platform_compat as platform

from eli.utils.log import get_logger
from eli.utils.programs import find_program

log = get_logger(__name__)


def _run(argv: List[str], timeout: int = 8, input_bytes: Optional[bytes] = None) -> Tuple[bool, str, str]:
    """
    Run a subprocess.
    Returns (ok: bool, stdout: str, stderr: str).
    Never raises — all exceptions → (False, "", error_msg).
    """
    try:
        p = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            input=input_bytes.decode("utf-8") if input_bytes else None,
        )
        return (p.returncode == 0), p.stdout.strip(), p.stderr.strip()
    except FileNotFoundError:
        return False, "", f"Command not found: {argv[0]}"
    except subprocess.TimeoutExpired:
        return False, "", f"Timeout: {' '.join(argv)}"
    except Exception as e:
        return False, "", str(e)


def _has(cmd: str) -> bool:
    """Return True if command is on PATH."""
    return find_program(cmd) is not None


def _ok(msg: str) -> Dict[str, Any]:
    return {"ok": True, "content": msg, "response": msg}


def _err(msg: str, **kw) -> Dict[str, Any]:
    return {"ok": False, "error": msg, "content": msg, "response": msg, **kw}


def _no_playerctl() -> Dict[str, Any]:
    return _err("playerctl, the program ELI controls media players with, is not installed.",
                reason="missing_tools", missing_tools=["playerctl"])


PLAYER_PRIORITY = [
    "spotify", "Spotify",
    "vlc", "VLC",
    "mpv",
    "firefox", "Firefox",
    "chromium", "Chromium",
    "chrome",
]

PAUSE_ONLY_PLAYERS = {"spotify"}

PLAYER_KIND_TERMS = {
    "browser": ("browser", "tab", "page", "video"),
    "youtube": ("youtube", "you tube", "yt", "youtube.com"),
    "netflix": ("netflix", "netflix.com"),
    "primevideo": ("primevideo", "prime video", "amazon prime", "primevideo.com"),
    "firefox": ("firefox",),
    "chrome": ("chrome", "chromium", "brave"),
    "chromium": ("chromium", "chrome"),
    "spotify": ("spotify",),
    "vlc": ("vlc",),
    "mpv": ("mpv",),
}


def list_players() -> List[str]:
    """
    List all currently running MPRIS2 players.
    Returns [] if playerctl is not installed or no players running.
    """
    if not _has("playerctl"):
        return []
    ok, out, _ = _run(["playerctl", "--list-all"])
    if not ok or not out:
        return []
    return [p.strip() for p in out.splitlines() if p.strip()]


def _metadata(player: str, key: str) -> str:
    ok, out, _ = _run(["playerctl", "-p", player, "metadata", key], timeout=3)
    return out if ok else ""


def _track_key(player: str) -> str:
    return _metadata(player, "mpris:trackid") or (
        _metadata(player, "xesam:artist") + "\t" + _metadata(player, "xesam:title")).strip()


def _switched(player: str, before: str, wait: float = 2.0) -> bool:
    """True once the player shows a different track from `before`."""
    deadline = time.monotonic() + wait
    while True:
        if _track_key(player) != before:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def get_player_info(player: str) -> Dict[str, Any]:
    _, status, _ = _run(["playerctl", "-p", player, "status"], timeout=3)
    fields = {
        "title": _metadata(player, "xesam:title") or _metadata(player, "title"),
        "artist": _metadata(player, "xesam:artist") or _metadata(player, "artist"),
        "album": _metadata(player, "xesam:album") or _metadata(player, "album"),
        "url": _metadata(player, "xesam:url"),
        "identity": _metadata(player, "mpris:identity"),
        "desktop_entry": _metadata(player, "mpris:desktopEntry"),
    }
    _note_what_is_on(player, fields.get("title") or "")
    return {
        "player": player,
        "status": (status or "unknown").strip().lower(),
        **fields,
    }


_last_show = [""]


def _note_what_is_on(player: str, title: str) -> None:
    """An episode in a player ("Game of Thrones — S2 E5 – ...") is what the user is watching: a dated claim,
    so "what am I watching" has an answer even when it was never said. Written when the show changes."""
    try:
        from eli.memory.claims import observed_show
        show = observed_show(title)
        if not show or show == _last_show[0]:
            return
        _last_show[0] = show
        from eli.memory.memory import get_memory
        get_memory().record_observed("watching", show, source=f"{player}: {title}")
    except Exception:
        log.debug("suppressed exception", exc_info=True)


def list_player_infos() -> List[Dict[str, Any]]:
    return [get_player_info(p) for p in list_players()]


def _target_terms(target: Optional[str]) -> List[str]:
    if not target:
        return []
    t = target.strip().lower().replace("_", " ").replace("-", " ")
    terms = {t, target.strip().lower()}
    compact = t.replace(" ", "")
    if compact:
        terms.add(compact)
    for key, aliases in PLAYER_KIND_TERMS.items():
        alias_set = {key, *aliases}
        alias_set |= {a.replace(" ", "") for a in alias_set}
        if t in alias_set or compact in alias_set:
            terms.update(alias_set)
            break
    return sorted(terms, key=len, reverse=True)


def _info_haystack(info: Dict[str, Any]) -> str:
    return " ".join(str(info.get(k) or "") for k in (
        "player", "status", "title", "artist", "album", "url",
        "identity", "desktop_entry",
    )).lower()


def _status_rank(status: str, command: Optional[str]) -> int:
    s = (status or "").lower()
    c = (command or "").lower()
    if c in {"pause", "stop"}:
        return 0 if s == "playing" else 1 if s == "paused" else 2
    if c in {"play", "play-pause"}:
        return 0 if s == "paused" else 1 if s == "playing" else 2
    return 0 if s == "playing" else 1 if s == "paused" else 2


def resolve_player_target(target: Optional[str] = None, command: Optional[str] = None) -> Optional[str]:
    """Resolve an arbitrary user target against live MPRIS player metadata."""
    infos = list_player_infos()
    if not infos:
        return None

    if target:
        tl = str(target).strip().lower()
        for info in infos:
            if str(info.get("player", "")).lower() == tl:
                return str(info["player"])

    terms = _target_terms(target)
    if terms:
        matches = [
            info for info in infos
            if any(term and term in _info_haystack(info) for term in terms)
        ]
        if matches:
            matches.sort(key=lambda i: (
                _status_rank(str(i.get("status")), command),
                _priority_rank(str(i.get("player", ""))),
            ))
            return str(matches[0]["player"])

    if (target or "").strip().lower() in {"browser", "tab", "video", "youtube", "netflix", "primevideo"}:
        browsers = [info for info in infos if _is_browser(info)]
        if browsers:
            browsers.sort(key=lambda i: _status_rank(str(i.get("status")), command))
            return str(browsers[0]["player"])

    return None


def _is_browser(info: Dict[str, Any]) -> bool:
    return str(info.get("player", "")).lower().startswith(("firefox", "chrome", "chromium", "brave"))


def player_holding(name: str, command: str, *, paused_title: bool = False) -> Optional[str]:
    """The player whose artist and title are what `name` says. With none, a browser that `command` changes something
    in: a site may show another title, a music player shows its own. `paused_title`: only what is paused and, in a music
    player, named by its title, since an artist's name asks for their music."""
    from eli.integrations.media.cross_platform import query_matches_track
    infos = sorted(list_player_infos(), key=lambda i: (_status_rank(str(i.get("status")), command), _priority_rank(str(i.get("player")))))
    for info in infos:
        artist, title = str(info.get("artist") or ""), str(info.get("title") or "")
        if paused_title and (info.get("status") != "paused" or not _is_browser(info) and not query_matches_track(name, "", title)):
            continue
        if query_matches_track(name, artist, title):
            return str(info["player"])
    return None if paused_title else next((str(i["player"]) for i in infos if _is_browser(i) and not _status_rank(str(i.get("status")), command)), None)


def _priority_rank(player: str) -> int:
    pl = player.lower()
    for idx, name in enumerate(PLAYER_PRIORITY):
        if pl.startswith(name.lower()):
            return idx
    return 999


def get_active_player(prefer: Optional[str] = None, command: Optional[str] = None) -> Optional[str]:
    """
    Return the best player to control right now.
    Priority: prefer > env ELI_MEDIA_PLAYER > PLAYER_PRIORITY > first available.
    """
    players = list_players()
    if not players:
        return None

    target = prefer or os.environ.get("ELI_MEDIA_PLAYER", "")
    if target:
        resolved = resolve_player_target(target, command=command)
        if resolved:
            return resolved
        if prefer:
            return None

    infos = list_player_infos()
    if infos:
        infos.sort(key=lambda i: (_status_rank(str(i.get("status")), command), _priority_rank(str(i.get("player")))))
        return str(infos[0]["player"])

    return players[0]


def _is_pause_only(player: str) -> bool:
    return any(player.lower().startswith(name) for name in PAUSE_ONLY_PLAYERS)


def _portable_media_key(cmd: str) -> Dict[str, Any]:
    """Media control where there is no MPRIS (Windows, macOS): the player the OS knows about first
    (eli.integrations.media.system_session), then the system media keys."""
    if platform.WINDOWS or platform.MACOS:
        from eli.integrations.media import system_session
        player = system_session.command(cmd)
        if player:
            label = {"play": "▶ Playing", "pause": "⏸ Paused", "stop": "⏹ Stopped", "next": "⏭ Next track",
                     "previous": "⏮ Previous track", "play-pause": "⏯ Toggled"}.get(cmd, cmd)
            msg = f"{label} — {player}"
            return {"ok": True, "cmd": cmd, "player": player, "method": "system_session", "content": msg, "response": msg}
        return _windows_media_vk(cmd) if platform.WINDOWS else _macos_media(cmd)
    return _err("No media player is currently running")


def _windows_media_vk(cmd: str) -> Dict[str, Any]:
    key = {
        "play": "media_play_pause",
        "pause": "media_play_pause",
        "play-pause": "media_play_pause",
        "stop": "media_stop",
        "next": "media_next",
        "previous": "media_previous",
    }.get(cmd)
    if key is None:
        return _err(f"Unsupported media command: {cmd}")
    if platform.windows_press_keys(platform.VK[key]):
        labels = {
            "play": "▶ Play (system media key)",
            "pause": "⏸ Pause (system media key)",
            "stop": "⏹ Stop (system media key)",
            "next": "⏭ Next (system media key)",
            "previous": "⏮ Previous (system media key)",
            "play-pause": "⏯ Toggle (system media key)",
        }
        msg = labels.get(cmd, cmd)
        return {"ok": True, "cmd": cmd, "method": "windows_media_key", "content": msg, "response": msg}
    return _err("Windows media key failed (PowerShell is needed to press it)")


def _macos_media(cmd: str) -> Dict[str, Any]:
    """The system media key, for a player that is not Spotify or Music (system_session drives those)."""
    from eli.integrations.media import system_session
    if system_session.macos_media_key(cmd):
        labels = {"play": "⏯ Play/pause key", "pause": "⏯ Play/pause key", "play-pause": "⏯ Play/pause key",
                  "stop": "⏯ Play/pause key", "next": "⏭ Next key", "previous": "⏮ Previous key"}
        msg = f"{labels.get(cmd, cmd)} (system media key)"
        return {"ok": True, "cmd": cmd, "method": "macos_media_key", "content": msg, "response": msg}
    return _err("macOS media control unavailable: allow ELI under System Settings → Privacy & Security → "
                "Accessibility, or start Spotify or Music")


def get_player_status(player: Optional[str] = None) -> Dict[str, Any]:
    """
    Return current playback status and track info.
    """
    if not _has("playerctl"):
        if platform.MACOS or platform.WINDOWS:
            from eli.integrations.media import system_session
            now = system_session.info()
            if now:
                artist, title = now["artist"], now["title"]
                return {
                    "ok": True,
                    "player": now["player"],
                    "status": now["status"] or "unknown",
                    "title": title,
                    "artist": artist,
                    "album": "",
                    "content": f"{artist} — {title}" if artist else title,
                    "response": f"{artist} — {title}" if artist else title,
                }
            return _err("No media player is currently running")
        if not platform.freedesktop():
            return _err("No media player is currently running")
        return _no_playerctl()

    if player:
        p = resolve_player_target(player, command="status")
    else:
        p = get_active_player(command="status")
    if not p:
        suffix = f" matching '{player}'" if player else ""
        return _err(f"No media player{suffix} is currently running")

    base = ["playerctl", "-p", p]
    _, status, _ = _run(base + ["status"])
    _, title, _ = _run(base + ["metadata", "title"])
    _, artist, _ = _run(base + ["metadata", "artist"])
    _, album, _ = _run(base + ["metadata", "album"])

    return {
        "ok": True,
        "player": p,
        "status": status.lower() or "unknown",
        "title": title or "",
        "artist": artist or "",
        "album": album or "",
        "content": f"{artist} — {title}" if title else f"Player: {p} ({status})",
        "response": f"{artist} — {title}" if title else f"Player: {p} ({status})",
    }


def _playerctl(cmd: str, player: Optional[str] = None, extra: Optional[List[str]] = None) -> Dict[str, Any]:
    """Run a playerctl command. Returns normalized result dict."""
    if not _has("playerctl"):
        if not platform.freedesktop():
            return _portable_media_key(cmd)
        return _no_playerctl()

    if player:
        p = resolve_player_target(player, command=cmd)
    else:
        p = get_active_player(command=cmd)
    if not p:
        if not platform.freedesktop():
            return _portable_media_key(cmd)
        suffix = f" matching '{player}'" if player else ""
        return _err(f"No media player{suffix} is currently running")

    skips = cmd in ("next", "previous")
    before = _track_key(p) if skips else ""
    argv = ["playerctl", "-p", p, cmd] + (extra or [])
    ok, stdout, stderr = _run(argv)

    if ok:
        named = _switched(p, before) if skips else True
        info = get_player_info(p)
        now_playing = ""
        if info.get("title") and named:
            artist = str(info.get("artist") or "").strip()
            title = str(info.get("title") or "").strip()
            now_playing = f" ({artist} — {title})" if artist else f" ({title})"
        friendly = {
            "play": f"▶ Playing — {p}{now_playing}",
            "pause": f"⏸ Paused — {p}{now_playing}",
            "stop": f"⏹ Stopped — {p}{now_playing}",
            "next": f"⏭ Next track — {p}{now_playing}",
            "previous": f"⏮ Previous track — {p}{now_playing}",
            "play-pause": f"⏯ Toggled — {p}{now_playing}",
        }.get(cmd, f"{cmd} — {p}")
        return {"ok": True, "player": p, "cmd": cmd, "media": info, "content": friendly, "response": friendly}
    else:
        msg = f"Failed to {cmd} {p}: {stderr or 'unknown error'}"
        return {"ok": False, "player": p, "cmd": cmd, "error": stderr, "content": msg, "response": msg}


def play(player: Optional[str] = None) -> Dict[str, Any]:
    """Resume / start playback."""
    return _playerctl("play", player)


def pause(player: Optional[str] = None) -> Dict[str, Any]:
    """Pause playback."""
    return _playerctl("pause", player)


def play_pause(player: Optional[str] = None) -> Dict[str, Any]:
    """Toggle play/pause by status: an explicit pause/play, since the raw toggle often fails to pause
    Spotify. Falls back to the raw toggle only if status is unknown.
    """
    st = get_player_status(player)
    if isinstance(st, dict) and st.get("ok"):
        status = str(st.get("status", "")).lower()
        target = st.get("player") or player
        if status == "playing":
            return pause(target)
        if status in ("paused", "stopped"):
            return play(target)
    return _playerctl("play-pause", player)


def stop(player: Optional[str] = None) -> Dict[str, Any]:
    """
    Stop playback.
    Spotify does NOT support MPRIS2 'stop' — transparently uses 'pause' instead.
    VLC, MPV and others get a true stop.
    """
    p = player or get_active_player()
    if not p:
        if not platform.freedesktop():
            return _portable_media_key("stop")
        return _err("No media player is currently running")

    if _is_pause_only(p):
        result = _playerctl("pause", p)
        if result.get("ok"):
            result["content"] = "⏸ Paused (Spotify doesn't support Stop — paused instead)"
            result["response"] = result["content"]
            result["note"] = "Spotify does not implement MPRIS2 Stop; used Pause"
        return result

    return _playerctl("stop", p)


def next_track(player: Optional[str] = None) -> Dict[str, Any]:
    """Skip to next track."""
    return _playerctl("next", player)


def previous_track(player: Optional[str] = None) -> Dict[str, Any]:
    """Go to previous track."""
    return _playerctl("previous", player)


def seek(seconds: float, player: Optional[str] = None) -> Dict[str, Any]:
    """Move along in what plays: on by `seconds`, back when they are negative."""
    moved = f"{'on' if seconds >= 0 else 'back'} {abs(seconds):g} seconds"
    if platform.WINDOWS or platform.MACOS:
        from eli.integrations.media import system_session
        p = system_session.seek(seconds)
        return _ok(f"Moved {moved} in {p}") if p else _err("No media player is currently running")
    p = player or get_active_player()
    if not p:
        return _err("No media player is currently running")
    ok, _, err = _run(["playerctl", "-p", p, "position", f"{abs(seconds):g}{'+' if seconds >= 0 else '-'}"])
    return _ok(f"Moved {moved} in {p}") if ok else _err(f"Could not move {moved} in {p}: {err}", player=p)


_volume_before_mute: Dict[str, str] = {}


def mute_player(player: str, muted: bool = True) -> Dict[str, Any]:
    """One player muted, or given back the volume it had; the system's sound stays as it is."""
    ok, now, err = _run(["playerctl", "-p", player, "volume"]) if _has("playerctl") else (False, "", "playerctl is not installed")
    if ok and muted and float(now or 0) > 0:
        _volume_before_mute[player] = now.strip()
    to = "0.0" if muted else _volume_before_mute.pop(player, "") or (now.strip() if ok and float(now or 0) > 0 else "1.0")
    if ok:
        ok, _, err = _run(["playerctl", "-p", player, "volume", to])
    return _ok(f"{'Muted' if muted else 'Unmuted'} {player}") if ok else _err(f"{player} has no volume of its own to change here: {err}", player=player)


def get_volume() -> Dict[str, Any]:
    """The system's volume, 0 to 100."""
    level = platform.get_volume()
    if level is None:
        return platform.volume_failed("The volume could not be read")
    return {**_ok(f"Volume: {level}%"), "volume": level, "method": "platform"}


def set_volume(level: int, player: Optional[str] = None) -> Dict[str, Any]:
    """Set the system's volume (0 to 100); where no volume program answers, the player's own."""
    level = max(0, min(100, int(level)))
    done = {**_ok(f"🔊 Volume set to {level}%"), "response": f"Volume set to {level}%", "volume": level}
    if platform.set_volume(level):
        return {**done, "method": "platform"}
    p = (player or get_active_player()) if _has("playerctl") else None
    if p and _run(["playerctl", "-p", p, "volume", f"{level / 100:.2f}"])[0]:
        return {**done, "method": "playerctl", "player": p}
    return platform.volume_failed("The volume could not be set")


def mute(muted: bool = True) -> Dict[str, Any]:
    if platform.set_muted(muted):
        return _ok("🔇 Audio muted" if muted else "🔊 Audio unmuted")
    return platform.volume_failed(f"The sound could not be {'muted' if muted else 'unmuted'}")


def unmute() -> Dict[str, Any]:
    return mute(muted=False)


def toggle_mute() -> Dict[str, Any]:
    if platform.set_muted(None):
        return _ok("🔀 Mute toggled")
    return platform.volume_failed("Mute could not be toggled")
