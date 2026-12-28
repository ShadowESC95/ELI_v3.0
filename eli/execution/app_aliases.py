"""Speech-damage layer for app names, on top of the cross-platform resolver.

Spoken forms map to roles (and sites to addresses) here; ``eli.utils.platform_compat`` resolves a
role to whatever is installed on the host. What is local to this module is the speech-recognition
damage ("tundra bird", "calander", "virtual studio code"), the same on every OS. The parser, the
portable contract and the executor read app names through repaired_name, role_of and is_app_name;
the last two hold this table and the role names every OS shares (platform_compat.COMMON_APP_ALIASES).
"""
from __future__ import annotations

import re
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
    "image viewer": "photos",
    "music player": "music",
    "terminal app": "terminal",
    "gnome settings": "settings",
    "mozilla": "firefox",
    "chrome browser": "chrome",
    "chromium browser": "chromium",
    "firefox browser": "firefox",
}


KNOWN_APPS = frozenset((
    "spotify", "steam", "discord", "slack", "code", "vscode", "codium", "thunderbird", "paraview", "powerview", "rhythmbox", "vlc", "mpv", "totem",
    "gimp", "inkscape", "blender", "krita", "libreoffice", "onlyoffice", "wps", "zoom", "skype", "teams", "telegram", "signal", "element", "minecraft",
    "lutris", "heroic", "retroarch", "obs", "obs-studio", "audacity", "shotcut", "kdenlive", "openshot", "handbrake", "makemkv", "calibre", "evince",
    "okular", "qbittorrent", "transmission", "deluge", "filezilla", "thunar", "nautilus", "dolphin", "pcmanfm", "kitty", "alacritty", "konsole",
    "gnome-terminal", "xfce4-terminal", "terminator", "guake", "yakuake", "dropbox", "nextcloud", "owncloud", "syncthing", "kodi", "plex", "jellyfin",
    "emby", "stremio", "anki", "obsidian", "joplin", "typora", "marktext", "zotero", "mendeley", "pycharm", "intellij", "webstorm", "phpstorm",
    "android-studio", "eclipse", "netbeans", "sublime", "sublime-text", "atom", "emacs", "vim", "nvim", "neovim", "gitk", "gitg", "gitkraken",
    "github-desktop", "postman", "insomnia", "docker", "kubectl", "lens", "virtualbox", "vmware", "vagrant", "ansible", "terraform", "packer", "qgis",
    "grass", "rstudio", "jupyter", "jupyter-lab", "spyder", "matlab", "octave", "gnuplot", "fritzing", "kicad", "eagle", "freecad", "openscad",
    "solvespace", "celestia", "stellarium", "geogebra", "code-oss", "firefox", "chrome", "chromium", "terminal",
))


def _said(spoken) -> str:
    return " ".join(re.sub(r"^(?:the|my)\s+", "", str(spoken or "").strip().lower()).split())


def repaired_name(spoken: str) -> str:
    """A spoken app name with its speech damage undone ("tundra bird" is mail), else as said: the name an
    installed app is looked for by, so "notepad" stays Notepad and is not made the notes role."""
    return APP_ALIASES.get(_said(spoken)) or str(spoken or "").strip()


def role_of(spoken: str) -> str:
    """The role a spoken app name stands for, the key of this OS's app table: its speech damage undone,
    then the role every OS knows it by ("file manager" is files, "task manager" the system monitor)."""
    from eli.utils.platform_compat import COMMON_APP_ALIASES
    s = _said(repaired_name(spoken))
    return COMMON_APP_ALIASES.get(s, s)


def is_app_name(spoken: str) -> bool:
    """Whether a name is one ELI knows as an app: an alias in either table, a known app, or a role any OS's
    app table has ("settings", "sound settings", "terminal")."""
    from eli.utils.platform_compat import APP_CANDIDATES_BY_PLATFORM, COMMON_APP_ALIASES
    s = _said(spoken)
    return bool(s) and (s in APP_ALIASES or s in KNOWN_APPS or s in COMMON_APP_ALIASES
                        or any(s in roles for roles in APP_CANDIDATES_BY_PLATFORM.values()))
