"""Speech-damage layer for app names, on top of the cross-platform resolver.

Spoken forms map to roles (and sites to addresses) here, in the one alias table the router, the
portable contract and the executor share; ``eli.utils.platform_compat`` resolves a role to whatever
is installed on the host. What is local to this module is the speech-recognition damage ("tundra
bird", "calander", "virtual studio code"), the same on every OS.
"""
from __future__ import annotations

from typing import Dict

WEBSITE_ALIASES: Dict[str, str] = {
    "youtube": "https://youtube.com",
    "google": "https://google.com",
    "facebook": "https://facebook.com",
    "twitter": "https://twitter.com",
    "x": "https://x.com",
    "instagram": "https://instagram.com",
    "linkedin": "https://linkedin.com",
    "reddit": "https://reddit.com",
    "github": "https://github.com",
    "stackoverflow": "https://stackoverflow.com",
    "wikipedia": "https://wikipedia.org",
    "amazon": "https://amazon.com",
    "ebay": "https://ebay.com",
    "netflix": "https://netflix.com",
    "hulu": "https://hulu.com",
    "twitch": "https://twitch.tv",
    "gmail": "https://mail.google.com",
    "outlook": "https://outlook.live.com",
    "yahoo": "https://mail.yahoo.com",
    "maps": "https://maps.google.com",
    "news": "https://news.google.com",
    "weather": "https://weather.com",
    "prime": "https://www.primevideo.com",
    "disney": "https://www.disneyplus.com",
}

APP_ALIASES: Dict[str, str] = {
    "thunderbirds": "mail",
    "thunder birds": "mail",
    "tundra bird": "mail",
    "tundrabird": "mail",
    "thunderbird": "mail",
    "calender": "calendar",
    "calander": "calendar",
    "calandar": "calendar",
    "virtual studio code": "vscode",
    "codes": "vscode",

    "vs code": "vscode",
    "visual studio code": "vscode",
    "code-oss": "vscode",
    "text editor": "editor",
    "image viewer": "photos",
    "music player": "music",
    "system monitor": "system monitor",
    "disk usage": "disk usage",
    "terminal app": "terminal",
    "system settings": "settings",
    "gnome settings": "settings",
    "mozilla": "firefox",
    "chrome browser": "chrome",
    "chromium browser": "chromium",
    "firefox browser": "firefox",
}


def normalize_app(spoken: str, *, platform_name: str | None = None) -> str:
    """Resolve a spoken/misheard app name to a launcher name for the host OS.

    Applies the speech-damage aliases above, then platform_compat resolves it against what is installed.
    Pass ``platform_name`` to resolve for another OS (that platform's canonical names, unprobed).
    Unknown names pass through unchanged: this is not an allow-list.
    """
    s = " ".join((spoken or "").strip().lower().split())
    if not s:
        return ""
    role = APP_ALIASES.get(s, s)
    try:
        from eli.utils.platform_compat import normalize_app_name
        return normalize_app_name(role, platform_name)
    except Exception:
        return role
