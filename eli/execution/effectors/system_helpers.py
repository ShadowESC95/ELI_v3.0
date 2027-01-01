"""Cross-platform system helpers shared by executor and effectors.

Leaf module: no imports from executor_enhanced, to avoid circular dependencies.
"""
from __future__ import annotations

import os
import sys
from typing import Any, Dict

from eli.execution.effectors.registry import raised as _raised
from eli.utils.log import get_logger

log = get_logger(__name__)


def open_file_system(path: str = "~") -> Dict[str, Any]:
    try:
        from eli.utils.platform_compat import open_file
        target = os.path.expanduser(path)
        if open_file(target):
            msg = f"Opened folder: {target}"
            return {"ok": True, "action": "OPEN_FILE_SYSTEM", "path": target,
                    "content": msg, "response": msg}
        msg = f"Could not open folder: {target}"
        return {"ok": False, "action": "OPEN_FILE_SYSTEM", "path": target, "content": msg, "response": msg,
                **({} if os.path.exists(target) else {"found": False})}
    except Exception as e:
        msg = "Failed to open file system."
        return _raised("OPEN_FILE_SYSTEM", e, msg)


def open_browser(url: str = "https://duckduckgo.com", urls: list | None = None) -> Dict[str, Any]:
    try:
        from eli.utils.platform_compat import open_url
        targets = [str(u) for u in (urls or []) if str(u).strip()]
        if not targets:
            targets = [str(url)]
        opened = 0
        for target in targets:
            if open_url(target):
                opened += 1
        if opened == 0:
            msg = (
                "Couldn't open the browser — it may be hung or missing. "
                "On Linux set ELI_BROWSER=chromium or close Firefox and try again."
            )
            return {"ok": False, "action": "OPEN_BROWSER", "content": msg, "response": msg}
        if len(targets) == 1:
            msg = f"Opened browser: {targets[0]}"
            return {"ok": True, "action": "OPEN_BROWSER", "url": targets[0],
                    "content": msg, "response": msg}
        msg = f"Opened {opened} browser tab(s)."
        return {"ok": True, "action": "OPEN_BROWSER", "urls": targets,
                "content": msg, "response": msg}
    except Exception as e:
        msg = f"Failed to open browser: {e}"
        return _raised("OPEN_BROWSER", e, msg)


def _volume_done(said: str, asked: int | None = None) -> Dict[str, Any]:
    """A volume change that went through, with the level read back after it: the reply and the turn's
    record hold the real figure. Asked "current volume?" later, the model had only "Volume down" to
    go on and said 50% for a level of 45%."""
    try:
        from eli.utils.platform_compat import get_volume
        level = get_volume()
    except Exception:
        log.debug("volume not read back", exc_info=True)
        level = None
    msg = said if level is None or (asked is not None and int(level) == int(asked)) else f"{said} — now {int(level)}%"
    out = {"ok": True, "action": "VOLUME", "content": msg, "response": msg}
    if level is not None:
        out["level"] = int(level)
    return out


def _end_listening_hold() -> None:
    """While ELI listens after its wake word it holds the output low and puts the level back after the
    command (perception.audio_stt). A volume command, or a question about the level, is about the level
    in force once that hold ends, so the hold is ended first. Nothing is held unless the listener is loaded."""
    listener = sys.modules.get("eli.perception.audio_stt")
    end = getattr(listener, "release_output_duck", None)
    if callable(end):
        try:
            end()
        except Exception:
            log.debug("listening hold not ended", exc_info=True)


def _volume_stepped(word: str, was: int, wanted: int) -> Dict[str, Any]:
    """A step up or down from the level found, with both levels in the reply: a level changed elsewhere
    since the last command shows as that ("up from 65%" after "87%"), not as up going down."""
    from eli.utils.platform_compat import get_volume
    now = get_volume()
    if now is None:
        msg = f"Volume {word}"
        return {"ok": True, "action": "VOLUME", "content": msg, "response": msg}
    if now == was and wanted != was:
        msg = f"Volume is still at {now}%: the change to {wanted}% did not take."
        return {"ok": False, "action": "VOLUME", "level": now, "error": "volume_unchanged",
                "content": msg, "response": msg}
    msg = f"Volume is already at {now}%." if now == was else f"Volume {word} from {was}% to {now}%"
    return {"ok": True, "action": "VOLUME", "level": int(now), "was": int(was), "content": msg, "response": msg}


def volume_fallback(direction: str, delta: int = 10, level: int | None = None) -> Dict[str, Any]:
    """Volume on every OS, through platform_compat. A level said is set, held to 0-100 ("volume to 40", which has no direction);
    no direction and no level is a question: the level is read. A step is made from the level found to a level
    set (up stops at full and never lowers a level above it; down stops at 0), so up and down are what they say
    whichever tool is used."""
    direction = (direction or "").strip().lower()
    if direction in ("", "set"):
        direction = "get" if level is None else "set"
    if direction == "set":
        level = max(0, min(100, int(level)))
    _end_listening_hold()
    try:
        from eli.utils.platform_compat import adjust_volume, get_volume, set_volume, set_muted
        if direction == "set" and level is not None:
            if set_volume(int(level)):
                return _volume_done(f"Volume set to {int(level)}%", int(level))
        if direction in ("up", "raise", "down", "lower"):
            up = direction in ("up", "raise")
            was = get_volume()
            if level is not None and (was is None or (int(level) > was) is up):   # "down" and 20: to 20, unless it is there already
                return volume_fallback("set", level=level)
            delta = delta if level is None else int(level)
            if was is not None:
                wanted = min(was + int(delta), max(was, 100)) if up else max(0, was - int(delta))
                if wanted == was or set_volume(wanted):
                    return _volume_stepped("up" if up else "down", was, wanted)
            elif adjust_volume(int(delta) if up else -int(delta)):
                return _volume_done("Volume up" if up else "Volume down")
        if direction == "mute":
            if set_muted(True):
                return _volume_done("Muted")
        if direction == "unmute":
            if set_muted(False):
                return _volume_done("Unmuted")
        if direction == "get":
            vol = get_volume()
            if vol is not None:
                msg = f"Volume is {int(vol)}%"
                return {"ok": True, "action": "VOLUME", "level": int(vol), "content": msg, "response": msg}
            from eli.utils.platform_compat import volume_failed
            return {**volume_failed("I couldn't read the volume"), "action": "VOLUME", "error": "volume_unreadable"}
    except Exception as e:
        return _raised("VOLUME", e)

    from eli.utils.platform_compat import volume_failed
    return {**volume_failed("The volume was not changed"), "action": "VOLUME"}
