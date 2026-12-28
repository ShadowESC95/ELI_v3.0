"""
Media runtime control for ELI.

Owns the streaming services ELI knows by name: what each is called, its search address, and playing or
searching on it in its app or, when asked for the site, the browser. Playback and transport are the media
effector's (eli/execution/effectors/media.py); opening an app is portable_app_control.open_app's.

This module deliberately does not own STT, wake words, routing, or GUI logic.
"""


from typing import Any

from eli.utils.log import get_logger

log = get_logger(__name__)


def _str(x: Any) -> str:
    return str(x or "").strip()


def _lower(x: Any) -> str:
    return _str(x).lower()


_STREAMING_CANONICAL_URLS: dict[str, str] = {
    "netflix": "https://www.netflix.com/search?q={q}",
    "primevideo": "https://www.primevideo.com/search/?phrase={q}",
    "disneyplus": "https://www.disneyplus.com/search?q={q}",
    "hulu": "https://www.hulu.com/search?q={q}",
    "max": "https://play.max.com/search?q={q}",
    "paramountplus": "https://www.paramountplus.com/search/{q}/",
    "peacock": "https://www.peacocktv.com/search?q={q}",
    "appletv": "https://tv.apple.com/search?term={q}",
    "plex": "https://app.plex.tv/desktop/#!/search?query={q}",
    "crunchyroll": "https://www.crunchyroll.com/search?q={q}",
    "discoveryplus": "https://www.discoveryplus.com/search?q={q}",
    "tubi": "https://tubitv.com/search/{q}",
    "pluto": "https://pluto.tv/search/details/{q}",
    "twitch": "https://www.twitch.tv/search?term={q}",
    "soundcloud": "https://soundcloud.com/search?q={q}",
    "applemusic": "https://music.apple.com/us/search?term={q}",
    "tidal": "https://listen.tidal.com/search?q={q}",
    "deezer": "https://www.deezer.com/search/{q}",
    "amazonmusic": "https://music.amazon.com/search/{q}",
}

_STREAMING_DISPLAY_NAMES: dict[str, str] = {
    "netflix": "Netflix",
    "primevideo": "Prime Video",
    "disneyplus": "Disney+",
    "hulu": "Hulu",
    "max": "Max",
    "paramountplus": "Paramount+",
    "peacock": "Peacock",
    "appletv": "Apple TV",
    "plex": "Plex",
    "crunchyroll": "Crunchyroll",
    "discoveryplus": "Discovery+",
    "tubi": "Tubi",
    "pluto": "Pluto TV",
    "twitch": "Twitch",
    "soundcloud": "SoundCloud",
    "applemusic": "Apple Music",
    "tidal": "Tidal",
    "deezer": "Deezer",
    "amazonmusic": "Amazon Music",
}

_STREAMING_ALIASES: dict[str, str] = {
    "netflix": "netflix",
    "net flix": "netflix",
    "prime": "primevideo",
    "prime video": "primevideo",
    "primevideo": "primevideo",
    "amazon": "primevideo",
    "amazon prime": "primevideo",
    "disney": "disneyplus",
    "disney+": "disneyplus",
    "disney plus": "disneyplus",
    "disneyplus": "disneyplus",
    "hulu": "hulu",
    "hbo": "max",
    "hbo max": "max",
    "hbomax": "max",
    "max": "max",
    "paramount": "paramountplus",
    "paramount+": "paramountplus",
    "paramount plus": "paramountplus",
    "paramountplus": "paramountplus",
    "peacock": "peacock",
    "peacock tv": "peacock",
    "apple tv": "appletv",
    "apple tv+": "appletv",
    "appletv": "appletv",
    "plex": "plex",
    "crunchyroll": "crunchyroll",
    "discovery": "discoveryplus",
    "discovery+": "discoveryplus",
    "discovery plus": "discoveryplus",
    "discoveryplus": "discoveryplus",
    "tubi": "tubi",
    "tubi tv": "tubi",
    "pluto": "pluto",
    "pluto tv": "pluto",
    "twitch": "twitch",
    "soundcloud": "soundcloud",
    "sound cloud": "soundcloud",
    "apple music": "applemusic",
    "applemusic": "applemusic",
    "tidal": "tidal",
    "deezer": "deezer",
    "amazon music": "amazonmusic",
    "amazonmusic": "amazonmusic",
}

STREAMING_PLATFORMS: dict[str, str] = {}
for _canon, _url in _STREAMING_CANONICAL_URLS.items():
    STREAMING_PLATFORMS[_canon] = _url
for _alias, _canon in _STREAMING_ALIASES.items():
    STREAMING_PLATFORMS[_alias] = _STREAMING_CANONICAL_URLS[_canon]


def normalize_streaming_target(raw: str) -> str:
    """Map a spoken/platform target to a canonical streaming id, or '' if unknown."""
    import re as _re
    t = _re.sub(r"\s+", " ", _lower(raw)).strip()
    t = _re.sub(r"(?:\s+com|\.com)\s*$", "", t).strip()
    if not t:
        return ""
    if t in _STREAMING_CANONICAL_URLS:
        return t
    return _STREAMING_ALIASES.get(t, "")


_PLAYERS: dict[str, str] = {
    "spotify": "spotify", "spotifyify": "spotify", "spot ify": "spotify", "youtube": "youtube", "you tube": "youtube", "yt": "youtube",
    "vlc": "vlc", "mpv": "mpv", "tv": "mpv", "and tv": "mpv", "television": "mpv", "rhythmbox": "rhythmbox", "audacious": "audacious",
    "browser": "browser", "web browser": "browser", "chrome": "chrome", "chromium": "chromium", "firefox": "firefox",
}
_ALSO_WORDS = frozenset(("prime", "disney", "max", "discovery", "amazon", "pluto", "twitch", "peacock", "paramount", "tidal", "plex", "tv",
                         "television", "chrome", "browser", "web browser"))


def player_named(raw: str) -> str:
    """The player or service a phrase is the name of, or one letter off it ("spotfy"); "" when it names none ELI knows."""
    from eli.runtime.command_splitter import _one_edit_apart
    name = " ".join(_lower(raw).split())
    known = normalize_streaming_target(name) or _PLAYERS.get(name, "")
    if known or len(name) < 5:
        return known
    near = next((n for n in (*_PLAYERS, *_STREAMING_ALIASES) if len(n) > 5 and n not in _ALSO_WORDS and _one_edit_apart(name, n)), "")
    return normalize_streaming_target(near) or _PLAYERS.get(near, "")


def also_a_word(raw: str) -> bool:
    """Whether a player's name is an ordinary word too: "play mad max" names no player."""
    return " ".join(_lower(raw).split()) in _ALSO_WORDS


def is_streaming_platform(raw: str) -> bool:
    return bool(normalize_streaming_target(raw))


def _streaming_display_name(canon: str) -> str:
    return _STREAMING_DISPLAY_NAMES.get(canon, canon.replace("plus", "+").title())


def open_streaming_app(canon: str) -> bool:
    """Open the service's own app where one is installed, as any app is opened. Never a browser tab."""
    key = normalize_streaming_target(canon) or _lower(canon)
    if not key:
        return False
    from eli.system.portable_app_control import open_app
    return bool(open_app(_streaming_display_name(key)).get("ok"))


def _play_on_streaming_browser(target: str, query: str) -> str:
    """Open a streaming platform search in the default browser (.com / explicit web)."""
    import urllib.parse
    import re as _re

    canon = normalize_streaming_target(target)
    tpl = _STREAMING_CANONICAL_URLS.get(canon)
    if not tpl:
        return ""
    label = _streaming_display_name(canon)
    if query:
        url = tpl.format(q=urllib.parse.quote(query))
        msg = f"Opened {label} in your browser and searched for '{query}'."
    else:
        url = _re.split(r"/search|/#!", tpl)[0] or tpl
        msg = f"Opened {label} in your browser."
    from eli.utils import platform_compat as _pc
    return msg if _pc.open_url(url) else f"Couldn't open {label}."


def _play_on_streaming(target: str, query: str, *, browser: bool = False) -> str:
    """Play/search on a streaming platform.

    Default: native installed app (never a browser tab).
    browser=True: only when the user said *.com / website / 'search for …'.
    """
    import urllib.parse

    if browser:
        return _play_on_streaming_browser(target, query)

    canon = normalize_streaming_target(target)
    tpl = _STREAMING_CANONICAL_URLS.get(canon)
    if not canon or not tpl:
        return ""
    label = _streaming_display_name(canon)

    opened = open_streaming_app(canon)
    if query:
        url = tpl.format(q=urllib.parse.quote(query))
        try:
            from eli.utils import platform_compat as _pc
            if _pc.open_app_uri(url):
                return (
                    f"Opened {label} and searched for '{query}'. "
                    f"Pick it from the results to play."
                )
        except Exception:
            log.debug("suppressed streaming in-app search", exc_info=True)
        if opened:
            return (
                f"Opened {label}. Search for '{query}' in the app to play."
            )
        return (
            f"Couldn't open the {label} app — install it, or say "
            f"'play {query} on {canon}.com' to search in your browser."
        )

    if opened:
        return f"Opened {label}."
    return (
        f"Couldn't open the {label} app — install it, or say "
        f"'open {canon}.com' to use the website."
    )


