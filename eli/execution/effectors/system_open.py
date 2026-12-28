"""System-open effector — open settings panels, browser, file manager, media hub."""
from __future__ import annotations

from pathlib import Path
import os
import re
from typing import Any, Dict

from eli.utils.log import get_logger
from eli.execution.effectors._base import _open_in_browser
from eli.execution.effectors.system_helpers import (
    open_browser,
    open_file_system,
)

log = get_logger(__name__)


def open_settings_panel(action: str, role: str, what: str) -> Dict[str, Any]:
    """Open a settings panel ("settings", "sound settings", "power settings", ...) the way this OS
    does: ms-settings: on Windows, System Settings panes on macOS, the desktop's own panel on Linux."""
    from eli.utils.platform_compat import open_role
    opened = open_role(role)
    if opened:
        msg = f"Opened {what}."
        return {"ok": True, "action": action, "opened": opened, "content": msg, "response": msg}
    msg = f"No {what} app was found on this system."
    return {"ok": False, "action": action, "error": msg, "content": msg, "response": msg}


def _h_open_audio_settings(a, args):
    return open_settings_panel(a, "sound settings", "sound settings")


def search_address(words: str, site: str = "") -> str:
    """The address of a search for `words`, kept to `site` when one is said, with safe search as it is set (kp=1 is
    DuckDuckGo's strict setting): the one search page ELI opens."""
    import urllib.parse as _up
    try:
        from eli.plugins.web.plugin import _safe_search_enabled as _sse
        kp = "&kp=1" if _sse() else ""
    except Exception:
        kp = "&kp=1"
    said = f"{words} site:{site}" if site else str(words)
    return "https://duckduckgo.com/?q=" + _up.quote_plus(said.strip()) + kp


def site_searched(query: str):
    """(site, words) when a query names words to find on one web address ("otters on example.net", "example.net for
    otters"), else None: the whole query was searched for on the web, the address with it."""
    from urllib.parse import urlparse
    from eli.execution.portable_intent_contract import _address_among
    among = _address_among(str(query or "").strip())
    if among is None or not among[1]:
        return None
    address, words = among
    return urlparse(address if "://" in address else "https://" + address).netloc or address, words


def _h_open_browser(a, args):
    import re as _re2
    raw_q = (args.get("query") or args.get("url") or args.get("link") or "").lower()

    _yt_query = (args.get("query") or "").strip()
    if "youtube" in raw_q and _yt_query and "youtube.com" not in raw_q:
        try:
            from eli.integrations.media.youtube_playback import yt_browser_play_url
            yt_url = yt_browser_play_url(_yt_query)
            if _open_in_browser(yt_url):
                msg = f"Opened YouTube: {_yt_query}"
                return {"ok": True, "action": a, "content": msg, "response": msg}
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    from eli.execution.app_aliases import WEBSITE_ALIASES as _sites
    _asked = [w.strip() for w in _re2.split(r"\s*(?:,|&|\band\b)\s*", raw_q) if w.strip()]
    found_urls = [_sites[w] for w in _asked if w in _sites] if len(_asked) > 1 else []
    if len(found_urls) > 1 and len(found_urls) == len(_asked):
        return open_browser(found_urls[0], urls=found_urls)
    url = str(args.get("url") or args.get("link") or "")
    if not url or not url.startswith("http"):
        q = (args.get("query") or "").strip()
        site = site_searched(q) if q else None
        if site is not None:
            url = search_address(site[1], site[0])
            opened = open_browser(url)
            if isinstance(opened, dict) and opened.get("ok"):
                msg = f"Searched {site[0]} for “{site[1]}”: {url}"
                opened = {**opened, "content": msg, "response": msg}
            return opened
        url = search_address(q) if q else "https://duckduckgo.com"
    return open_browser(url)


def _h_open_system_settings(a, args):
    return open_settings_panel(a, "settings", "system settings")


def _h_open_power_settings(a, args):
    return open_settings_panel(a, "power settings", "power settings")


HOME_NAMES = frozenset(("home", "/home", "home directory", "home folder", "home dir", "my home", "my files", "files", "file",
                        "~", "~/", "file manager", "file explorer"))


def _h_open_file_system(a, args):
    try:
        raw_target = str(
            (args or {}).get("path")
            or (args or {}).get("target")
            or (args or {}).get("name")
            or ""
        ).strip()

        low_target = raw_target.lower()

        if low_target in {"trash", "/trash", "recycle bin", "bin"}:
            from eli.utils import platform_compat as _pc_trash
            if _pc_trash.WINDOWS:
                argv = ["explorer.exe", "shell:RecycleBinFolder"]
            elif _pc_trash.MACOS:
                argv = ["open", os.path.expanduser("~/.Trash")]
            else:
                argv = ["xdg-open", "trash:///"]
            if _pc_trash.hand_on(argv, 0.7):
                msg = "Opened the trash."
                return {"ok": True, "action": a, "content": msg, "response": msg}
            msg = f"Could not open the trash: {argv[0]} ended with an error."
            return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}

        if low_target in HOME_NAMES or not low_target:
            resolved = str(Path.home())
        else:
            cleaned = re.sub(r"\b(folder|directory|path)\b", "", raw_target, flags=re.I).strip()
            cleaned = cleaned.rstrip("/")

            candidates = []

            if raw_target.startswith("~/"):
                candidates.append(Path(raw_target).expanduser())

            if raw_target.startswith("/Desktop/") or raw_target.startswith("/desktop/"):
                suffix = raw_target.split("/", 2)[-1] if raw_target.count("/") >= 2 else ""
                candidates.append(Path.home() / "Desktop" / suffix)

            if raw_target.startswith("/Documents/") or raw_target.startswith("/documents/"):
                suffix = raw_target.split("/", 2)[-1] if raw_target.count("/") >= 2 else ""
                candidates.append(Path.home() / "Documents" / suffix)

            if raw_target.startswith("/"):
                candidates.append(Path(raw_target))

            if cleaned:
                candidates.append(Path.home() / cleaned)
                candidates.append(Path.home() / "Desktop" / cleaned)
                candidates.append(Path.home() / "Documents" / cleaned)

            resolved = ""
            seen = set()
            for cand in candidates:
                try:
                    p = cand.expanduser().resolve()
                except Exception:
                    p = cand.expanduser()
                sp = str(p)
                if sp in seen:
                    continue
                seen.add(sp)
                if p.exists():
                    resolved = sp
                    break

            if not resolved:
                msg = f"Could not open folder: {raw_target}"
                return {"ok": False, "action": a, "error": "path_not_found", "found": False, "content": msg, "response": msg}

        from eli.utils.platform_compat import open_file as _open_file
        if _open_file(resolved):
            msg = f"Opened {'folder: ' if os.path.isdir(resolved) else ''}{resolved}"
            return {"ok": True, "action": a, "content": msg, "response": msg}

        return {
            "ok": False,
            "action": a,
            "error": f"Nothing here opens {resolved}",
            "content": f"Could not open folder: {resolved}: nothing here opens it.",
            "response": f"Could not open folder: {resolved}: nothing here opens it.",
        }

    except Exception as e:
        return _raised(a, e)


def _h_open_media_hub(a, args):
    try:
        if (args or {}).get("open_settings"):
            try:
                from eli.execution.effectors.registry import get as _reg_get
                fn = _reg_get("OPEN_AUDIO_SETTINGS")
                if fn:
                    fn("OPEN_AUDIO_SETTINGS", {})
            except Exception:
                log.debug("suppressed exception", exc_info=True)

        from eli.system.portable_app_control import open_app as _open_app, resolve_app
        from eli.utils.platform_compat import known_user_dir, open_role
        if resolve_app("spotify").source != "unknown":
            r = _open_app("spotify")
            if r.get("ok"):
                msg = "Opened media: Spotify"
                return {"ok": True, "action": a, "content": msg, "response": msg}
        player = open_role("music")
        if player:
            msg = f"Opened media: {player}"
            return {"ok": True, "action": a, "content": msg, "response": msg}

        music_dir = known_user_dir("music") or os.path.expanduser("~/Music")
        return open_file_system(music_dir)
    except Exception as e:
        return _raised(a, e)


_APP_NAME_KEYS = ("name", "app", "app_name", "application", "target", "program")


def _h_open_app(a, args):
    """An app by the name said: the installed app of that name; else this OS's app for that role ("settings",
    "calculator", "files", ...); else the site of that name; else a program of that name; and when none of them
    is here, what installs it."""
    from eli.execution.app_aliases import WEBSITE_ALIASES, role_of
    from eli.system.portable_app_control import open_app, resolve_app
    from eli.utils.platform_compat import open_role, open_url
    args = args if isinstance(args, dict) else {}
    name = next((str(args[k]).strip() for k in _APP_NAME_KEYS if str(args.get(k) or "").strip()), "")
    if not name:
        msg = "No app name was given."
        return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}
    role = role_of(name)
    from eli.execution.effectors._base import _get_security_manager
    sm = _get_security_manager()
    if sm is not None and not sm.is_app_allowed(name, role):
        msg = f"{name} is not one of the apps ELI may open here (ELI_ALLOWED_APPS)."
        return {"ok": False, "action": a, "error": "security_blocked", "blocked": True, "content": msg, "response": msg}
    target = resolve_app(name)
    if target.source != "unknown":
        return open_app(name, target)
    opened = open_role(role)
    if opened:
        msg = f"Opened {name}."
        return {"ok": True, "action": a, "opened": opened, "content": msg, "response": msg}
    site = WEBSITE_ALIASES.get(role, "")
    if site.startswith(("http://", "https://")) and open_url(site):
        msg = f"Opened {name} in the browser."
        return {"ok": True, "action": a, "url": site, "content": msg, "response": msg}
    tried = open_app(name, target)
    if tried.get("ok") or tried.get("found") is not False:
        return tried
    from eli.runtime import grounded_remediation as gr
    diagnosis = gr.diagnose_app(name)
    return tried if diagnosis.get("ok", False) else gr.as_executor_result(gr.offer_for_result(diagnosis), ok=False)


def _h_app_status(a, args):
    """Whether the app named is running now, or which apps are when none is: read from the processes, never from the talk."""
    from eli.system.portable_app_control import app_state, apps_running
    name = next((str(args[k]).strip() for k in _APP_NAME_KEYS if str((args or {}).get(k) or "").strip()), "")
    if not name:
        up = apps_running()
        msg = ("This system doesn't let me see which apps are running." if up is None
               else "Running now: " + ", ".join(up) + "." if up else "None of the installed apps is running.")
        return {"ok": up is not None, "action": a, "running": up, "content": msg, "response": msg}
    seen = [app_state(said) for said in re.split(r"\s*(?:,|&|\band\b|\bor\b)\s*", name) if said]
    said = {True: "{} is running.", False: "{} isn't running.", None: "I can't tell from here whether {} is running."}
    msg = " ".join(said[s["running"]].format(s["name"]) if s["running"] is not False or s["installed"]
                   else f"Nothing called {s['name']} is installed or running here." for s in seen)
    return {"ok": True, "action": a, "apps": seen, "content": msg, "response": msg}


def _h_answer_repair(a, args):
    """The owner's yes or no to the repair ELI offered: the offer as it was made comes in `args`, or what they
    said to it ("install vlc") in `message`."""
    from eli.runtime import grounded_remediation as gr
    args = args if isinstance(args, dict) else {}
    said = (gr.answer_offer(args, yes=a == "CONFIRM_PENDING_REMEDIATION")
            or gr.try_handle_query(str(args.get("message") or args.get("query") or "")))
    if not said:
        msg = "There's no repair waiting on an answer."
        return {"ok": False, "action": a, "error": "nothing offered", "content": msg, "response": msg}
    return {**gr.as_executor_result(said, ok=not said.startswith("Could not")), "action": a, "content": said}


_EDITOR_WORDS = frozenset(("", "ide", "the ide", "editor", "the editor", "code editor", "built in ide",
                           "built-in ide", "gui ide", "eli ide", "internal ide", "ide tab", "the ide tab"))


def _h_open_ide(a, args):
    """A code editor: the one named, opened like any app; else this OS's first installed editor."""
    from eli.utils.platform_compat import open_role
    args = args if isinstance(args, dict) else {}
    name = next((str(args[k]).strip() for k in _APP_NAME_KEYS if str(args.get(k) or "").strip()), "")
    if name.lower() not in _EDITOR_WORDS:
        return _h_open_app(a, {**args, "name": name})
    opened = open_role("ide")
    if opened:
        msg = f"Opened {opened}."
        return {"ok": True, "action": a, "opened": opened, "content": msg, "response": msg}
    msg = "No code editor is installed here."
    return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg}


from eli.execution.effectors.registry import raised as _raised, register as _register

for _action, _fn in {
    "OPEN_APP": _h_open_app,
    "LAUNCH_APP": _h_open_app,
    "OPEN_APPLICATION": _h_open_app,
    "OPEN_IDE": _h_open_ide,
    "APP_STATUS": _h_app_status,
    "OPEN_AUDIO_SETTINGS": _h_open_audio_settings,
    "OPEN_BROWSER": _h_open_browser,
    "OPEN_SYSTEM_SETTINGS": _h_open_system_settings,
    "OPEN_POWER_SETTINGS": _h_open_power_settings,
    "OPEN_FILE_SYSTEM": _h_open_file_system,
    "OPEN_MEDIA_HUB": _h_open_media_hub,
    "CONFIRM_PENDING_REMEDIATION": _h_answer_repair,
    "CANCEL_PENDING_REMEDIATION": _h_answer_repair,
}.items():
    _register(_action, _fn)
