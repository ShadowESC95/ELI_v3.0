"""
Cross-platform compatibility layer for ELI.
All platform-specific operations should go through this module.

Usage:
    from eli.utils.platform_compat import platform

    platform.open_url("https://example.com")
    platform.open_file("/path/to/file")
    platform.notify("Title", "Message")
    platform.copy_to_clipboard("text")
    volume = platform.get_volume()
    platform.set_volume(75)
"""

import os
import re
import sys
import shutil
import subprocess
import threading
import logging
import functools
import ctypes
import ctypes.util
from pathlib import Path
from eli.plugins.sandbox import entry_point

log = logging.getLogger(__name__)

RAW_PLATFORM = sys.platform.lower()


def _detect_android() -> bool:
    """Best-effort Android/Termux detection (CPython in Termux often reports sys.platform as "linux")."""
    if RAW_PLATFORM.startswith("android"):
        return True
    if hasattr(sys, "getandroidapilevel"):
        return True
    if os.environ.get("ANDROID_ROOT") or os.environ.get("ANDROID_DATA"):
        return True
    prefix = os.environ.get("PREFIX", "")
    return "com.termux" in prefix


ANDROID = _detect_android()
LINUX = RAW_PLATFORM.startswith("linux") and not ANDROID
MACOS = RAW_PLATFORM == "darwin"
WINDOWS = RAW_PLATFORM in {"win32", "cygwin", "msys"}
FREEBSD = RAW_PLATFORM.startswith("freebsd")
OPENBSD = RAW_PLATFORM.startswith("openbsd")
NETBSD = RAW_PLATFORM.startswith("netbsd")
BSD = FREEBSD or OPENBSD or NETBSD
UNIX = (LINUX or MACOS or ANDROID or BSD) and not WINDOWS
POSIX = os.name == "posix"

PLATFORM_CANONICAL = {
    "win": "windows",
    "win32": "windows",
    "win64": "windows",
    "windows": "windows",
    "nt": "windows",
    "cygwin": "windows",
    "msys": "windows",
    "mingw": "windows",
    "mac": "macos",
    "macos": "macos",
    "macosx": "macos",
    "mac os": "macos",
    "mac os x": "macos",
    "osx": "macos",
    "darwin": "macos",
    "linux": "linux",
    "linux2": "linux",
    "gnu/linux": "linux",
    "ubuntu": "linux",
    "debian": "linux",
    "fedora": "linux",
    "arch": "linux",
    "android": "android",
    "termux": "android",
    "bionic": "android",
    "freebsd": "bsd",
    "openbsd": "bsd",
    "netbsd": "bsd",
    "bsd": "bsd",
    "unix": "unix",
    "posix": "posix",
}

COMMON_APP_ALIASES = {
    "browser": "browser",
    "web browser": "browser",
    "mail": "mail",
    "email": "mail",
    "e-mail": "mail",
    "files": "files",
    "file manager": "files",
    "finder": "files",
    "explorer": "files",
    "terminal": "terminal",
    "term": "terminal",
    "shell": "terminal",
    "settings": "settings",
    "system settings": "settings",
    "calculator": "calculator",
    "calc": "calculator",
    "calendar": "calendar",
    "notes": "notes",
    "notepad": "notes",
    "text editor": "editor",
    "editor": "editor",
    "camera": "camera",
    "photos": "photos",
    "pictures": "photos",
    "music": "music",
    "system monitor": "system monitor",
    "task manager": "system monitor",
    "activity monitor": "system monitor",
    "screenshot": "screenshot",
    "disks": "disks",
    "disk usage": "disk usage",
}

# Terminal emulators as (executable, flags before the command); every entry must take the command as argv.
TERMINAL_CANDIDATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("x-terminal-emulator", ("-e",)),      # Debian/Ubuntu alternatives symlink
    ("gnome-terminal", ("--",)),
    ("kgx", ("-e",)),                      # GNOME Console
    ("konsole", ("-e",)),
    ("xfce4-terminal", ("-x",)),           # -x = execute the rest of the argv
    ("tilix", ("-e",)),
    ("terminator", ("-x",)),
    ("alacritty", ("-e",)),
    ("ghostty", ("-e",)),
    ("kitty", ()),                         # takes a bare argv
    ("foot", ()),                          # takes a bare argv
    ("wezterm", ("start", "--")),
    ("urxvt", ("-e",)),
    ("rxvt", ("-e",)),
    ("st", ("-e",)),
    ("xterm", ("-e",)),
)

# Each role is a candidate list resolved against PATH at call time; the first entry is the fallback label.
LINUX_APP_CANDIDATES: dict[str, tuple[str, ...]] = {
    "browser": ("xdg-open",),
    "mail": ("thunderbird", "evolution", "kmail", "geary"),
    "files": ("xdg-open",),
    "terminal": tuple(name for name, _flags in TERMINAL_CANDIDATES),
    "settings": ("gnome-control-center", "systemsettings", "systemsettings5",
                 "xfce4-settings-manager", "cinnamon-settings", "mate-control-center"),
    "calculator": ("gnome-calculator", "kcalc", "galculator", "qalculate-gtk",
                   "mate-calc", "xcalc"),
    "calendar": ("gnome-calendar", "korganizer", "evolution"),
    "notes": ("gnome-text-editor", "gedit", "kate", "kwrite", "mousepad", "xed", "pluma"),
    "editor": ("gnome-text-editor", "gedit", "kate", "kwrite", "mousepad", "xed",
               "pluma", "code", "codium", "nano", "vim"),
    "camera": ("snapshot", "cheese", "kamoso", "guvcview"),
    "photos": ("loupe", "eog", "gwenview", "ristretto", "shotwell", "feh"),
    "music": ("rhythmbox", "elisa", "audacious", "clementine", "strawberry", "vlc"),
    # Arch names: chromium, google-chrome-stable, code-oss (the repo build of VS Code).
    "chrome": ("google-chrome", "google-chrome-stable", "chrome"),
    "google chrome": ("google-chrome", "google-chrome-stable", "chrome"),
    "chromium": ("chromium", "chromium-browser"),
    "firefox": ("firefox", "firefox-esr"),
    "vscode": ("code", "code-oss", "codium"),
    "vs code": ("code", "code-oss", "codium"),
    "visual studio code": ("code", "code-oss", "codium"),
    "codium": ("codium", "vscodium"),
    "sublime": ("subl", "sublime_text"),
    "sublime text": ("subl", "sublime_text"),
    "system monitor": ("gnome-system-monitor", "ksysguard", "plasma-systemmonitor",
                       "xfce4-taskmanager", "mate-system-monitor", "htop"),
    "screenshot": ("gnome-screenshot", "spectacle", "xfce4-screenshooter",
                   "flameshot", "mate-screenshot"),
    "disks": ("gnome-disks", "partitionmanager", "gparted"),
    "disk usage": ("baobab", "filelight", "qdirstat"),
    "ide": ("code", "codium", "code-oss", "cursor", "subl", "kate", "gnome-builder", "gnome-text-editor",
            "gedit"),
    # Settings panels: a candidate with arguments runs as written (open_role)
    "sound settings": ("gnome-control-center sound", "systemsettings kcm_pulseaudio",
                       "systemsettings5 kcm_pulseaudio", "pavucontrol", "mate-volume-control", "xfce4-mixer"),
    "power settings": ("gnome-control-center power", "systemsettings kcm_powerdevilprofilesconfig",
                       "systemsettings5 kcm_powerdevilprofilesconfig", "xfce4-power-manager-settings",
                       "mate-power-preferences"),
    "network settings": ("gnome-control-center network", "systemsettings kcm_networkmanagement",
                         "systemsettings5 kcm_networkmanagement", "nm-connection-editor"),
    "display settings": ("gnome-control-center display", "systemsettings kcm_kscreen",
                         "systemsettings5 kcm_kscreen", "xfce4-display-settings", "arandr"),
    "bluetooth settings": ("gnome-control-center bluetooth", "systemsettings kcm_bluetooth",
                           "systemsettings5 kcm_bluetooth", "blueman-manager"),
}

# macOS .app names change between releases (System Settings/Preferences, Music/iTunes); candidates cover both.
MACOS_APP_CANDIDATES: dict[str, tuple[str, ...]] = {
    "browser": ("Safari", "Google Chrome", "Firefox", "Arc", "Brave Browser"),
    "mail": ("Mail", "Microsoft Outlook", "Spark", "Thunderbird"),
    "files": ("Finder",),
    "terminal": ("Terminal", "iTerm", "Warp", "Ghostty", "WezTerm", "Alacritty", "kitty"),
    "settings": ("System Settings", "System Preferences"),
    "calculator": ("Calculator",),
    "calendar": ("Calendar", "iCal"),
    "notes": ("Notes",),
    "editor": ("TextEdit", "Visual Studio Code", "Sublime Text", "BBEdit"),
    "camera": ("Photo Booth",),
    "photos": ("Photos", "Preview"),
    "music": ("Music", "iTunes", "Spotify"),
    "chrome": ("Google Chrome",),
    "google chrome": ("Google Chrome",),
    "chromium": ("Chromium",),
    "firefox": ("Firefox", "Firefox Developer Edition"),
    "vscode": ("Visual Studio Code", "VSCodium"),
    "vs code": ("Visual Studio Code", "VSCodium"),
    "visual studio code": ("Visual Studio Code", "VSCodium"),
    "codium": ("VSCodium",),
    "sublime": ("Sublime Text",),
    "sublime text": ("Sublime Text",),
    "system monitor": ("Activity Monitor",),
    "screenshot": ("Screenshot", "Grab"),
    "disks": ("Disk Utility",),
    "disk usage": ("Disk Utility",),
    "ide": ("Visual Studio Code", "VSCodium", "Cursor", "Sublime Text", "Xcode", "BBEdit", "TextEdit"),
    # Settings panels by their pane ids, which every macOS from 11 on opens in System Settings/Preferences
    "sound settings": ("x-apple.systempreferences:com.apple.preference.sound",),
    "power settings": ("x-apple.systempreferences:com.apple.preference.battery",),
    "network settings": ("x-apple.systempreferences:com.apple.preference.network",),
    "display settings": ("x-apple.systempreferences:com.apple.preference.displays",),
    "bluetooth settings": ("x-apple.systempreferences:com.apple.preferences.Bluetooth",),
}

# wt.exe is absent on stock Windows 10; entries ending in ":" are URI handlers (os.startfile), never probed with which().
WINDOWS_APP_CANDIDATES: dict[str, tuple[str, ...]] = {
    "browser": ("msedge.exe", "chrome.exe", "firefox.exe"),
    "mail": ("outlook.exe", "olk.exe", "ms-mail:"),
    "files": ("explorer.exe",),
    "terminal": ("wt.exe", "pwsh.exe", "powershell.exe", "cmd.exe"),
    "powershell": ("pwsh.exe", "powershell.exe"),
    "cmd": ("cmd.exe",),
    "settings": ("ms-settings:",),
    "calculator": ("calc.exe",),
    "calendar": ("outlookcal:",),
    "notes": ("notepad.exe",),
    "editor": ("notepad.exe", "code.cmd"),
    "camera": ("microsoft.windows.camera:",),
    "photos": ("ms-photos:",),
    "music": ("mswindowsmusic:",),
    "edge": ("msedge.exe",),
    "chrome": ("chrome.exe",),
    "google chrome": ("chrome.exe",),
    "chromium": ("chrome.exe",),
    "firefox": ("firefox.exe",),
    "vscode": ("code.cmd", "code.exe"),
    "vs code": ("code.cmd", "code.exe"),
    "visual studio code": ("code.cmd", "code.exe"),
    "codium": ("codium.cmd", "VSCodium.exe"),
    "sublime": ("subl.exe", "sublime_text.exe"),
    "sublime text": ("subl.exe", "sublime_text.exe"),
    "system monitor": ("taskmgr.exe", "perfmon.exe"),
    "screenshot": ("SnippingTool.exe", "ms-screenclip:"),
    "disks": ("diskmgmt.msc",),
    "disk usage": ("cleanmgr.exe",),
    "ide": ("code.cmd", "codium.cmd", "cursor.cmd", "subl.exe", "sublime_text.exe", "notepad++.exe",
            "devenv.exe", "notepad.exe"),
    "sound settings": ("ms-settings:sound",),
    "power settings": ("ms-settings:powersleep",),
    "network settings": ("ms-settings:network",),
    "display settings": ("ms-settings:display",),
    "bluetooth settings": ("ms-settings:bluetooth",),
}

ANDROID_APP_CANDIDATES: dict[str, tuple[str, ...]] = {
    "browser": ("com.android.chrome", "org.mozilla.firefox"),
    "chrome": ("com.android.chrome",),
    "firefox": ("org.mozilla.firefox",),
    "files": ("com.google.android.documentsui", "com.android.documentsui"),
    "terminal": ("com.termux",),
    "settings": ("com.android.settings",),
    "calculator": ("com.google.android.calculator", "com.android.calculator2"),
    "calendar": ("com.google.android.calendar",),
    "notes": ("com.google.android.keep",),
    "camera": ("com.android.camera", "com.android.camera2"),
    "photos": ("com.google.android.apps.photos",),
    "music": ("com.google.android.music", "com.spotify.music"),
    "termux": ("com.termux",),
}

BSD_APP_CANDIDATES: dict[str, tuple[str, ...]] = {
    "browser": ("xdg-open",),
    "files": ("xdg-open",),
    "terminal": tuple(name for name, _flags in TERMINAL_CANDIDATES),
    "settings": ("xfce4-settings-manager", "systemsettings"),
    "calculator": ("xcalc", "galculator", "kcalc"),
    "editor": ("nano", "vi", "vim", "mousepad", "gedit"),
}

APP_CANDIDATES_BY_PLATFORM: dict[str, dict[str, tuple[str, ...]]] = {
    "linux": LINUX_APP_CANDIDATES,
    "macos": MACOS_APP_CANDIDATES,
    "windows": WINDOWS_APP_CANDIDATES,
    "android": ANDROID_APP_CANDIDATES,
    "bsd": BSD_APP_CANDIDATES,
}

# Canonical (first-choice) name per role, per platform; app_aliases() resolves the full list on the host.
APP_ALIASES_BY_PLATFORM = {
    platform: {role: names[0] for role, names in table.items()}
    for platform, table in APP_CANDIDATES_BY_PLATFORM.items()
}


def hard_exit(code: int = 0) -> None:
    """End this process now, without destructors or atexit handlers (the caller runs and flushes what it needs
    first). On Windows os._exit is ExitProcess, which ends every other thread and then runs each DLL's detach
    routine, and one that waits on a lock or a worker a killed thread held never returns: the window's close
    could hang there, and a test's child sat in it after printing its result until its parent gave up.
    TerminateProcess ends the process without them."""
    if sys.platform == "win32":
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.TerminateProcess.argtypes = (ctypes.c_void_p, ctypes.c_uint)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), code & 0xFFFFFFFF)
    os._exit(code)


def normalize_platform(name: str | None = None) -> str:
    """Normalize OS names and aliases to a stable canonical platform string."""
    if name is None:
        if ANDROID:
            return "android"
        if WINDOWS:
            return "windows"
        if MACOS:
            return "macos"
        if LINUX:
            return "linux"
        if BSD:
            return "bsd"
        if UNIX:
            return "unix"
        return "unknown"
    key = " ".join(str(name).strip().lower().replace("_", " ").replace("-", " ").split())
    return PLATFORM_CANONICAL.get(key, key or "unknown")


_MACOS_APP_DIRS = (
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    "/System/Library/CoreServices",
    "/System/Library/CoreServices/Applications",
)


def _macos_app_exists(name: str) -> bool:
    """macOS apps are .app bundles, not PATH entries — which() never finds them."""
    if shutil.which(name):  # CLI-installed terminals (kitty, alacritty) still count
        return True
    dirs = (*_MACOS_APP_DIRS, str(Path.home() / "Applications"))
    return any((Path(d) / f"{name}.app").exists() for d in dirs)


def _is_uri(name: str) -> bool:
    """A URI the OS opens by its handler ("ms-settings:sound", "x-apple.systempreferences:..."), not a
    program. A Windows path ("C:\\Tools\\x.exe") is not one."""
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9+.\-]+:", str(name or ""))) and not re.match(r"^[A-Za-z]:[\\/]", str(name))


def app_exists(name: str, platform_name: str | None = None) -> bool:
    """Is ``name`` launchable on this platform? Each OS needs a different test. A candidate that is a
    URI exists wherever its OS has handlers for it; one with arguments is judged by its program."""
    if not name:
        return False
    platform = normalize_platform(platform_name)
    if platform == "macos":
        return _is_uri(name) or _macos_app_exists(name)
    if platform == "windows":
        # "ms-settings:" / "shell:..." are protocol handlers, not files on PATH.
        if name.endswith(":") or name.startswith(("ms-", "shell:")):
            return True
        base = name[:-4] if name.lower().endswith(".exe") else name
        return bool(shutil.which(name) or shutil.which(base))
    if platform == "android":
        # Package ids can't be probed without a live `pm`; treat as available.
        return True
    return bool(shutil.which(name.split()[0]))


def first_available(*candidates: str, platform_name: str | None = None) -> str | None:
    """Return the first candidate that exists on this platform, else None."""
    for candidate in candidates:
        if candidate and app_exists(candidate, platform_name):
            return candidate
    return None


def open_role(role: str, *paths: str) -> str | None:
    """Open the first installed app for `role` on this OS (APP_CANDIDATES_BY_PLATFORM: "mail", "music",
    "ide", "sound settings", ...), with `paths` when given (a file for an editor). Returns the candidate
    opened, or None when nothing for the role is installed. A URI candidate goes to the OS's handler;
    one with arguments ("gnome-control-center sound") runs as written; a macOS app opens with open -a."""
    table = APP_CANDIDATES_BY_PLATFORM.get(normalize_platform(), {})
    for cand in table.get(str(role or "").strip().lower(), ()):
        if not app_exists(cand):
            continue
        if _is_uri(cand):
            if not paths and open_app_uri(cand):
                return cand
            continue
        if MACOS:
            argv = ["open", "-a", cand, *paths]
        else:
            parts = [cand] if WINDOWS else cand.split()
            argv = [shutil.which(parts[0]) or parts[0], *parts[1:], *paths]
        try:
            subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             **({} if WINDOWS else {"start_new_session": True}))
            return cand
        except Exception:
            log.debug("could not open %s for %s", cand, role, exc_info=True)
    return None


def terminal_argv(argv: list[str]) -> list[str] | None:
    """Wrap ``argv`` so it runs in a visible terminal window on any OS; None when no terminal is found."""
    if WINDOWS:
        if shutil.which("wt.exe"):
            return ["wt.exe", *argv]
        for shell, flag in (("pwsh.exe", "-Command"), ("powershell.exe", "-Command")):
            if shutil.which(shell):
                return [shell, "-NoExit", flag, subprocess.list2cmdline(argv)]
        if shutil.which("cmd.exe"):
            return ["cmd.exe", "/k", subprocess.list2cmdline(argv)]
        return None
    if MACOS:
        # Terminal.app takes a file, not an argv: macOS callers use terminal_script_argv().
        term = first_available(*MACOS_APP_CANDIDATES["terminal"])
        if term and shutil.which(term):  # CLI terminals accept a bare argv
            return [term, *argv]
        return None
    for name, flags in TERMINAL_CANDIDATES:
        if shutil.which(name):
            return [name, *flags, *argv]
    return None


def terminal_script_argv(script_path: str | Path) -> list[str] | None:
    """Run a shell script in a visible terminal window on any OS (Terminal.app only takes a file)."""
    script_path = str(script_path)
    if MACOS:
        term = first_available(*MACOS_APP_CANDIDATES["terminal"]) or "Terminal"
        return ["open", "-a", term, script_path]
    if WINDOWS:
        return terminal_argv([script_path])
    return terminal_argv(["bash", script_path])


def app_aliases(name: str | None = None) -> dict[str, str]:
    """App aliases for the current or requested platform: each role resolves to the first installed
    candidate on the host; another platform's table comes back unresolved."""
    platform = normalize_platform(name)
    aliases = dict(COMMON_APP_ALIASES)
    table = APP_CANDIDATES_BY_PLATFORM.get(platform, {})
    if table and platform == normalize_platform():
        aliases.update({role: (first_available(*names) or names[0])
                        for role, names in table.items()})
    else:
        aliases.update(APP_ALIASES_BY_PLATFORM.get(platform, {}))
    return aliases


def normalize_app_name(name: str, platform_name: str | None = None) -> str:
    """Normalize a spoken app name to a platform-appropriate launcher name."""
    raw = " ".join(str(name or "").strip().lower().split())
    if not raw:
        return ""
    return app_aliases(platform_name).get(raw, raw)


# Well-known per-user folders: the one source for "is this phrase a location or an app name?".
USER_DIR_NAMES = ("home", "desktop", "downloads", "documents", "music", "pictures", "videos")

# XDG keys are irregular (DOWNLOAD is singular, DOCUMENTS is plural), so they
# are spelled out rather than derived from the spoken name.
_XDG_KEYS = {
    "desktop": "DESKTOP",
    "downloads": "DOWNLOAD",
    "documents": "DOCUMENTS",
    "music": "MUSIC",
    "pictures": "PICTURES",
    "videos": "VIDEOS",
}


def _xdg_user_dir(key: str) -> str:
    """Localised XDG path for e.g. 'DOWNLOAD' (a French one is ~/Téléchargements), or "" when unset/not Linux."""
    if WINDOWS or MACOS:
        return ""
    env = os.environ.get(f"XDG_{key}_DIR")
    if env:
        return os.path.expandvars(env).replace("$HOME", str(Path.home()))
    try:
        cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "user-dirs.dirs"
        if not cfg.is_file():
            return ""
        for line in cfg.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line.startswith(f"XDG_{key}_DIR"):
                continue
            _, _, val = line.partition("=")
            val = val.strip().strip('"').strip("'")
            if val:
                return val.replace("$HOME", str(Path.home()))
    except Exception:
        log.debug("XDG user-dirs lookup failed", exc_info=True)
    return ""


# Windows known folders (KNOWNFOLDERID): Desktop moves once OneDrive backs it up or the user moves it.
_WINDOWS_FOLDER_IDS = {
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}


def _windows_user_dir(name: str) -> str:
    """The folder Windows has on record for `name` (SHGetKnownFolderPath, through the lookup the
    licensing SDK already has), or "" off Windows, or when Windows has none."""
    if not WINDOWS or name not in _WINDOWS_FOLDER_IDS:
        return ""
    try:
        from eli.licensing._sdk.machine import _windows_known_folder
    except ImportError:
        log.warning("Windows' known-folder lookup could not be loaded", exc_info=True)
        return ""
    found = _windows_known_folder(_WINDOWS_FOLDER_IDS[name])
    return str(found) if found else ""


def user_dirs() -> dict:
    """Map of well-known folder name -> absolute path for THIS machine."""
    home = Path.home()
    out = {"home": "~"}
    for name in USER_DIR_NAMES:
        if name == "home":
            continue
        xdg = _xdg_user_dir(_XDG_KEYS[name])
        out[name] = xdg or _windows_user_dir(name) or str(home / name.capitalize())
    return out


def known_user_dir(name: str) -> str:
    """Absolute path when *name* denotes a well-known user folder, else "".

    Tolerates the words people put around it ("the downloads folder", "download
    directory") and singular/plural. Returns "" for anything else, so callers
    can use it to DECIDE whether a phrase is a location at all.
    """
    low = " ".join(str(name or "").strip().lower().split())
    low = low.removeprefix("the ").removeprefix("my ").removeprefix("a ").removeprefix("an ")
    for word in (" folder", " directory", " dir"):
        if low.endswith(word):
            low = low[: -len(word)].strip()
    low = low.strip("/. ")
    if not low:
        return ""
    if low in {"home", "~"}:
        return "~"
    dirs = user_dirs()
    for canonical in USER_DIR_NAMES:
        singular = canonical[:-1] if canonical.endswith("s") else canonical
        if low in {canonical, singular}:
            return dirs.get(canonical, "")
    return ""


def _executable_paths(name: str) -> list[str]:
    """Resolve an executable — PATH first, then common install locations."""
    found: list[str] = []
    w = shutil.which(name)
    if w:
        found.append(w)
    if LINUX and not ANDROID:
        extras = {
            "chromium": ("/snap/bin/chromium", "/usr/bin/chromium", "/usr/bin/chromium-browser"),
            "chromium-browser": ("/usr/bin/chromium-browser", "/snap/bin/chromium"),
            "firefox": ("/snap/bin/firefox", "/usr/bin/firefox", "/usr/lib/firefox/firefox"),
            "google-chrome": ("/usr/bin/google-chrome", "/usr/bin/google-chrome-stable"),
            "google-chrome-stable": ("/usr/bin/google-chrome-stable",),
        }.get(name, ())
        for path in extras:
            if path not in found and os.path.isfile(path) and os.access(path, os.X_OK):
                found.append(path)
    return found


def _browser_override_argv(url: str) -> list[str] | None:
    """Build argv from ELI_BROWSER (all OSes). Returns None if unset/invalid."""
    override = (os.environ.get("ELI_BROWSER") or "").strip()
    if not override:
        return None
    parts = override.split()
    exe = _executable_paths(parts[0])
    if not exe:
        exe = [parts[0]] if os.path.isfile(parts[0]) else []
    if not exe:
        return None
    return [exe[0], *parts[1:], url]


# Links open in the default browser (ELI_BROWSER overrides it); the lists are only the fallback when the OS has no handler.

def _macos_open_url(url: str) -> bool:
    override = _browser_override_argv(url)
    if override:
        try:
            subprocess.Popen(override, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            log.debug("suppressed browser override exception", exc_info=True)
    try:
        if subprocess.run(["open", url], capture_output=True, timeout=10).returncode == 0:
            return True
    except Exception:
        log.debug("open could not hand the URL to the default browser", exc_info=True)
    for app in MACOS_APP_CANDIDATES.get("browser", ()):
        if not _macos_app_exists(app):
            continue
        try:
            subprocess.Popen(
                ["open", "-a", app, url],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            continue
    log.warning("Failed to open URL on macOS: no browser")
    return False


def _windows_open_url(url: str) -> bool:
    override = _browser_override_argv(url)
    if override:
        try:
            subprocess.Popen(override, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            log.debug("suppressed browser override exception", exc_info=True)
    try:
        os.startfile(url)  # the default browser
        return True
    except Exception:
        log.debug("no default handler for the URL", exc_info=True)
    for browser, flag in (
        ("chrome", "--new-tab"),
        ("msedge", "--new-tab"),
        ("firefox", "-new-tab"),
        ("brave", "--new-tab"),
    ):
        for exe in _executable_paths(browser):
            try:
                subprocess.Popen(
                    [exe, flag, url],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                return True
            except Exception:
                continue
    return False


_APP_URI_PREFIXES = (
    "spotify:", "netflix:", "nflx:", "vlc:", "steam:", "mailto:", "tel:",
)


def _is_app_handled_uri(url: str) -> bool:
    """True when the URI should go to a native app handler, not a browser tab."""
    u = str(url or "").strip().lower()
    if not u:
        return False
    if any(u.startswith(p) for p in _APP_URI_PREFIXES):
        return True
    if "open.spotify.com" in u:
        return True
    # Custom schemes (not http/https/file) → OS default handler.
    if "://" in u and not u.startswith(("http://", "https://", "file://")):
        return True
    return False


def open_app_uri(uri: str) -> bool:
    """Open a URI via the OS default handler (xdg-open/gio/open), not a browser tab."""
    u = str(uri or "").strip()
    if not u:
        return False

    if LINUX and not ANDROID:
        for argv in ([["xdg-open", u]] if shutil.which("xdg-open") else []):
            try:
                subprocess.Popen(
                    argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except Exception:
                log.debug("suppressed open_app_uri exception", exc_info=True)
        for argv in ([["gio", "open", u]] if shutil.which("gio") else []):
            try:
                subprocess.Popen(
                    argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except Exception:
                log.debug("suppressed open_app_uri exception", exc_info=True)
        return False

    if ANDROID and shutil.which("termux-open-url"):
        try:
            subprocess.Popen(
                ["termux-open-url", u],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as e:
            log.warning("Failed to open app URI via termux-open-url: %s", e)
            return False

    if MACOS:
        try:
            subprocess.Popen(["open", u], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception as e:
            log.warning("Failed to open app URI on macOS: %s", e)
            return False

    if WINDOWS:
        try:
            os.startfile(u)
            return True
        except Exception as e:
            log.warning("Failed to open app URI on Windows: %s", e)
            return False

    return False


def open_url(url: str) -> bool:
    """Open a URL in the default browser. Cross-platform."""
    u = str(url or "").strip()
    if not u:
        return False

    if _is_app_handled_uri(u):
        return open_app_uri(u)

    if LINUX and not ANDROID:
        if _linux_open_url(u):
            return True

    if ANDROID and shutil.which("termux-open-url"):
        try:
            subprocess.Popen(
                ["termux-open-url", u],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as e:
            log.warning("Failed to open URL via termux-open-url: %s", e)
            return False

    if MACOS:
        return _macos_open_url(u)

    if WINDOWS:
        if _windows_open_url(u):
            return True

    import webbrowser
    try:
        return bool(webbrowser.open(u))
    except Exception as e:
        log.warning("Failed to open URL: %s", e)
        return False


def _linux_open_url(url: str) -> bool:
    """Open a URL on Linux in the user's default browser (xdg-open / gio), ELI_BROWSER first when set.
    Browsers are tried by name only when there is no default handler: ``firefox -new-tab`` remotes to
    a live instance rather than tripping its 'already running' dialog."""
    override = (os.environ.get("ELI_BROWSER") or "").strip()
    if override:
        parts = override.split()
        for exe in _executable_paths(parts[0]):
            argv = [exe, *parts[1:], url]
            if _linux_try_browser(argv):
                return True
        if os.path.isfile(parts[0]):
            argv = [parts[0], *parts[1:], url]
            if _linux_try_browser(argv):
                return True

    argv_list: list[list[str]] = []
    # the default browser first
    if shutil.which("xdg-open"):
        argv_list.append(["xdg-open", url])
    if shutil.which("gio"):
        argv_list.append(["gio", "open", url])
    for name in (
        "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
        "brave-browser", "microsoft-edge", "opera", "vivaldi",
    ):
        for exe in _executable_paths(name):
            argv_list.append([exe, "--new-tab", url])
    for exe in _executable_paths("firefox"):
        argv_list.append([exe, "-new-tab", url])

    for argv in argv_list:
        if _linux_try_browser(argv):
            return True
    return False


def _linux_try_browser(argv: list[str]) -> bool:
    if not argv or not argv[0]:
        return False
    base = os.path.basename(argv[0])
    timeout = 4.0 if base == "firefox" else 8.0
    try:
        r = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout, check=False,
        )
        err = f"{r.stderr or ''}{r.stdout or ''}".lower()
        if "already running" in err and "not responding" in err:
            return False
        if r.returncode == 0:
            return True
        if base in {"xdg-open", "gio"}:
            return True
    except subprocess.TimeoutExpired:
        # Only treat a timeout as success for detached launchers, not Firefox.
        if base in {"xdg-open", "gio", "google-chrome", "chromium", "chromium-browser",
                    "brave-browser", "microsoft-edge", "opera", "vivaldi"}:
            return True
    except Exception:
        log.debug("suppressed browser launch exception", exc_info=True)
    return False


def open_file(path: str | Path) -> bool:
    """Open a file with the system default application."""
    path = str(path)
    try:
        if ANDROID and shutil.which("termux-open"):
            subprocess.Popen(["termux-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif WINDOWS:
            os.startfile(path)
        elif MACOS:
            subprocess.Popen(["open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return False
        return True
    except Exception as e:
        log.warning(f"Failed to open file {path}: {e}")
        return False


def open_app(app_name: str) -> bool:
    """Open an application using the current OS launcher conventions."""
    app = normalize_app_name(app_name)
    if not app:
        return False
    try:
        if ANDROID:
            if shutil.which("monkey"):
                subprocess.Popen(["monkey", "-p", app, "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            if shutil.which("am"):
                subprocess.Popen(
                    ["am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", app],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return True
            return False
        if WINDOWS:
            if app.endswith(":") or app.startswith(("ms-", "shell:")):
                os.startfile(app)
                return True
            exe = shutil.which(app) or shutil.which(f"{app}.exe")
            subprocess.Popen([exe or app], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if MACOS:
            subprocess.Popen(["open", "-a", app], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        executable = shutil.which(app)
        if executable:
            subprocess.Popen([executable], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        if app == "xdg-open":
            return open_file(Path.home())
    except Exception as e:
        log.warning(f"Failed to open app {app_name!r}: {e}")
    return False


def _applescript_text(text: str) -> str:
    """`text` as an AppleScript string literal's contents."""
    return str(text or "").replace("\\", "\\\\").replace('"', '\\"')


# Windows toast under PowerShell's own app id (an unregistered id shows nothing on Windows 10); text comes in the environment.
WINDOWS_TOAST_SCRIPT = (
    "$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]\n"
    "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
    "[Windows.UI.Notifications.ToastTemplateType]::ToastText02)\n"
    "$t = $x.GetElementsByTagName('text')\n"
    "$null = $t.Item(0).AppendChild($x.CreateTextNode($env:ELI_NOTE_TITLE))\n"
    "$null = $t.Item(1).AppendChild($x.CreateTextNode($env:ELI_NOTE_TEXT))\n"
    "$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'\n"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show("
    "[Windows.UI.Notifications.ToastNotification]::new($x))"
)


@entry_point("notifications", "show a notification")
def notify(title: str, message: str) -> bool:
    """Show a desktop notification, on every OS: notify-send or the D-Bus notification service on
    Linux, Notification Center on macOS, plyer or a PowerShell toast on Windows."""
    try:
        if ANDROID:
            if shutil.which("termux-notification"):
                subprocess.run(
                    ["termux-notification", "--title", title, "--content", message],
                    timeout=5, capture_output=True
                )
                return True
        elif LINUX:
            if shutil.which("notify-send"):
                subprocess.run(
                    ["notify-send", title, message],
                    timeout=5, capture_output=True
                )
                return True
            if shutil.which("gdbus"):
                return subprocess.run(
                    ["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                     "--object-path", "/org/freedesktop/Notifications",
                     "--method", "org.freedesktop.Notifications.Notify",
                     "ELI", "0", "", str(title), str(message), "[]", "{}", "8000"],
                    timeout=5, capture_output=True).returncode == 0
        elif MACOS:
            subprocess.run(
                ["osascript", "-e",
                 f'display notification "{_applescript_text(message)}" with title "{_applescript_text(title)}"'],
                timeout=5, capture_output=True
            )
            return True
        elif WINDOWS:
            try:
                from plyer import notification
                notification.notify(title=title, message=message, timeout=5)
                return True
            except Exception:
                log.debug("plyer could not notify, using a PowerShell toast", exc_info=True)
            return powershell(WINDOWS_TOAST_SCRIPT, timeout=15, winrt=True,
                              env={"ELI_NOTE_TITLE": str(title), "ELI_NOTE_TEXT": str(message)}).returncode == 0
        return False
    except Exception as e:
        log.warning(f"Notification failed: {e}")
        return False


# PowerShell pipes in the console code page; this prefix makes it write UTF-8 for callers decoding with encoding="utf-8".
POWERSHELL_UTF8 = "[Console]::OutputEncoding = [Text.UTF8Encoding]::new(); "
# What powershell(stdin=...) sent, read from the raw stream as UTF-8 rather than in the console code page.
POWERSHELL_STDIN = "[IO.StreamReader]::new([Console]::OpenStandardInput(), [Text.UTF8Encoding]::new()).ReadToEnd()"


def powershell(script: str, *, timeout: float | None, winrt: bool = False,
               env: dict[str, str] | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run a PowerShell script and return what it wrote, read as UTF-8 (accented names came back in the
    console's code page). Windows PowerShell first: PowerShell 7 has no WinRT bridge, so a `winrt` script
    gets only Windows PowerShell. `env`: values the script reads as $env:NAME, never pasted into its source
    (a path with a $ or a quote in it was run as code). `stdin`: text sent as UTF-8, read by the script with
    POWERSHELL_STDIN, for values of any length. Return code 127 with no PowerShell, 1 when it ran past
    `timeout` seconds."""
    exe = shutil.which("powershell") or (None if winrt else shutil.which("pwsh"))
    argv = [exe or "powershell", "-NoProfile", "-NonInteractive", "-Command", POWERSHELL_UTF8 + script]
    if not exe:
        return subprocess.CompletedProcess(argv, 127, "", "Windows PowerShell not found" if winrt else "PowerShell not found")
    try:
        return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                              env=dict(os.environ, **env) if env else None, input=stdin, check=False)
    except subprocess.TimeoutExpired:
        log.warning("PowerShell did not finish within %g s and was ended", timeout)
        return subprocess.CompletedProcess(argv, 1, "", f"did not finish within {timeout:g} s")
    except OSError as e:
        return subprocess.CompletedProcess(argv, 1, "", str(e))


@entry_point("clipboard", "write the clipboard")
def copy_to_clipboard(text: str) -> bool:
    """Copy text to system clipboard."""
    try:
        if ANDROID:
            if shutil.which("termux-clipboard-set"):
                p = subprocess.Popen(["termux-clipboard-set"], stdin=subprocess.PIPE, text=True)
                p.communicate(text)
                return p.returncode == 0
        elif LINUX:
            if shutil.which("wl-copy"):
                p = subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE, text=True)
                p.communicate(text)
                return p.returncode == 0
            elif shutil.which("xclip"):
                p = subprocess.Popen(
                    ["xclip", "-selection", "clipboard"],
                    stdin=subprocess.PIPE, text=True
                )
                p.communicate(text)
                return p.returncode == 0
            elif shutil.which("xsel"):
                p = subprocess.Popen(
                    ["xsel", "--clipboard", "--input"],
                    stdin=subprocess.PIPE, text=True
                )
                p.communicate(text)
                return p.returncode == 0
        elif MACOS:
            p = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE, text=True)
            p.communicate(text)
            return p.returncode == 0
        elif WINDOWS:
            # clip.exe reads UTF-16 only after a byte-order mark, and keeps the mark in what it copies.
            return powershell(f"Set-Clipboard -Value ({POWERSHELL_STDIN})", timeout=None, stdin=str(text)).returncode == 0
        return False
    except Exception as e:
        log.warning(f"Clipboard copy failed: {e}")
        return False


@entry_point("clipboard", "read the clipboard")
def get_clipboard() -> str:
    """Get text from system clipboard."""
    try:
        if ANDROID:
            if shutil.which("termux-clipboard-get"):
                return subprocess.check_output(
                    ["termux-clipboard-get"],
                    text=True, stderr=subprocess.DEVNULL
                ).strip()
        elif LINUX:
            if shutil.which("wl-paste"):
                return subprocess.check_output(
                    ["wl-paste", "--no-newline"],
                    text=True, stderr=subprocess.DEVNULL
                ).strip()
            elif shutil.which("xclip"):
                return subprocess.check_output(
                    ["xclip", "-selection", "clipboard", "-o"],
                    text=True, stderr=subprocess.DEVNULL
                ).strip()
            elif shutil.which("xsel"):
                return subprocess.check_output(
                    ["xsel", "--clipboard", "--output"],
                    text=True
                ).strip()
        elif MACOS:
            return subprocess.check_output(["pbpaste"], text=True).strip()
        elif WINDOWS:
            read = powershell("Get-Clipboard -Raw", timeout=None)
            return read.stdout.strip() if read.returncode == 0 else ""
    except Exception as e:
        log.warning(f"Clipboard read failed: {e}")
    return ""


def _linux_get_volume() -> int | None:
    import re
    if shutil.which("wpctl"):
        try:
            out = subprocess.check_output(
                ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                text=True, stderr=subprocess.DEVNULL,
            )
            # "Volume: 0.65" is a factor (1.0 is 100%), also above 1.0.
            m = re.search(r"(\d+(?:\.\d+)?)", out)
            if m:
                return int(round(float(m.group(1)) * 100))
        except Exception:
            log.debug("wpctl get-volume failed", exc_info=True)
    if shutil.which("pactl"):
        try:
            out = subprocess.check_output(
                ["pactl", "get-sink-volume", "@DEFAULT_SINK@"],
                text=True, stderr=subprocess.DEVNULL,
            )
            m = re.search(r"(\d+)%", out)
            return int(m.group(1)) if m else None
        except Exception:
            log.debug("pactl get-sink-volume failed", exc_info=True)
    if shutil.which("amixer"):
        try:
            out = subprocess.check_output(
                ["amixer", "get", "Master"],
                text=True, stderr=subprocess.DEVNULL,
            )
            m = re.search(r"(\d+)%", out)
            return int(m.group(1)) if m else None
        except Exception:
            log.debug("amixer get Master failed", exc_info=True)
    return None


def _linux_set_volume(level: int) -> bool:
    level = max(0, min(100, int(level)))
    if shutil.which("wpctl"):
        try:
            subprocess.run(
                ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level}%"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("wpctl set-volume failed", exc_info=True)
    if shutil.which("pactl"):
        try:
            subprocess.run(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{level}%"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("pactl set-sink-volume failed", exc_info=True)
    if shutil.which("amixer"):
        try:
            subprocess.run(
                ["amixer", "sset", "Master", f"{level}%"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("amixer sset failed", exc_info=True)
    return False


def _linux_adjust_volume(delta: int) -> bool:
    sign = "+" if delta > 0 else "-"
    mag = abs(int(delta))
    if shutil.which("wpctl"):
        try:
            subprocess.run(
                ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{mag}%{sign}"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("wpctl adjust-volume failed", exc_info=True)
    if shutil.which("pactl"):
        try:
            subprocess.run(
                ["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{sign}{mag}%"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("pactl adjust-volume failed", exc_info=True)
    if shutil.which("amixer"):
        try:
            subprocess.run(
                ["amixer", "sset", "Master", f"{mag}%{sign}"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("amixer adjust failed", exc_info=True)
    return False


def _linux_set_muted(muted: bool) -> bool:
    flag = "1" if muted else "0"
    if shutil.which("wpctl"):
        try:
            subprocess.run(
                ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", flag],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("wpctl set-mute failed", exc_info=True)
    if shutil.which("pactl"):
        try:
            subprocess.run(
                ["pactl", "set-sink-mute", "@DEFAULT_SINK@", flag],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("pactl set-sink-mute failed", exc_info=True)
    if shutil.which("amixer"):
        try:
            subprocess.run(
                ["amixer", "sset", "Master", "mute" if muted else "unmute"],
                check=True, capture_output=True,
            )
            return True
        except Exception:
            log.debug("amixer mute failed", exc_info=True)
    return False


def get_volume() -> int | None:
    """Get current system volume (0-100). Returns None if unavailable."""
    try:
        if ANDROID:
            return None
        if LINUX:
            return _linux_get_volume()
        elif MACOS:
            out = subprocess.check_output(
                ["osascript", "-e", "output volume of (get volume settings)"],
                text=True
            )
            return int(out.strip())
        elif WINDOWS:
            return _windows_get_volume()
    except Exception as e:
        log.debug(f"Volume query failed: {e}")
    return None


def set_volume(level: int) -> bool:
    """Set system volume (0-100)."""
    level = max(0, min(100, level))
    try:
        if ANDROID:
            return False
        if LINUX:
            return _linux_set_volume(level)
        elif MACOS:
            subprocess.run(
                ["osascript", "-e", f"set volume output volume {level}"],
                check=True, capture_output=True
            )
            return True
        elif WINDOWS:
            return _windows_set_volume(level)
    except Exception as e:
        log.warning(f"Set volume failed: {e}")
    return False


def adjust_volume(delta: int) -> bool:
    """Adjust system volume by delta (e.g., +10, -5)."""
    try:
        if ANDROID:
            return False
        if LINUX:
            return _linux_adjust_volume(delta)
        elif MACOS:
            current = get_volume()
            if current is not None:
                return set_volume(current + delta)
        elif WINDOWS:
            current = get_volume()
            if current is not None:
                return set_volume(current + delta)
            # Windows' audio API not reached (volume_problem says why): the keyboard's volume keys, 2% a press
            key = VK["volume_up"] if delta > 0 else VK["volume_down"]
            return windows_press_keys(key, times=max(1, abs(int(delta)) // 2))
    except Exception as e:
        log.warning(f"Adjust volume failed: {e}")
    return False


# Why Windows' volume was last unreachable ("" once it is), and whether a package is missing.
_WINDOWS_AUDIO_PROBLEM = {"reason": "", "missing": False}
_COM_THREADS = threading.local()


def _windows_audio_failed(reason: str, *, missing: bool = False) -> None:
    _WINDOWS_AUDIO_PROBLEM.update(reason=reason, missing=missing)
    log.debug("Windows volume: %s", reason)


def volume_problem() -> dict:
    """{"reason", "install"}: why the system volume could not be reached, as last found ("" when it
    could), and the command that installs what is missing (None when nothing is). Windows only."""
    if not WINDOWS:
        return {"reason": "", "install": None}
    missing = bool(_WINDOWS_AUDIO_PROBLEM["missing"])
    return {"reason": str(_WINDOWS_AUDIO_PROBLEM["reason"]),
            "install": "pip install pycaw comtypes" if missing else None}


def _windows_com_ready() -> None:
    """COM, started once on the calling thread. comtypes starts it on the thread that imports it
    only, and the wake-word listener lowers the output from a thread of its own."""
    if getattr(_COM_THREADS, "ready", False):
        return
    import comtypes
    try:
        comtypes.CoInitialize()
    except OSError:
        # RPC_E_CHANGED_MODE: this thread is in COM's multithreaded apartment already, which serves as well
        log.debug("COM was started on this thread in the other mode", exc_info=True)
    _COM_THREADS.ready = True


def _windows_volume_interface():
    """Windows' default output device's IAudioEndpointVolume through pycaw, or None with the reason
    kept for volume_problem(). pycaw's GetSpeakers() hands back an AudioDevice, whose EndpointVolume
    is the interface (the pinned release); older releases handed back the IMMDevice to activate."""
    if not WINDOWS:
        return None
    try:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    except ImportError as e:
        _windows_audio_failed(f"the Windows audio packages pycaw and comtypes are not installed ({e})",
                              missing=True)
        return None
    try:
        _windows_com_ready()
        speakers = AudioUtilities.GetSpeakers()
        if speakers is None:
            _windows_audio_failed("Windows reports no default output device")
            return None
        if isinstance(getattr(type(speakers), "EndpointVolume", None), property):
            volume = speakers.EndpointVolume
        else:
            from comtypes import CLSCTX_ALL
            volume = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(
                IAudioEndpointVolume)
    except Exception as e:
        _windows_audio_failed(f"Windows' default output device could not be opened ({type(e).__name__}: {e})")
        return None
    _WINDOWS_AUDIO_PROBLEM.update(reason="", missing=False)
    return volume


def windows_output_devices() -> list[dict] | None:
    """Windows' active sound outputs (render endpoints, never a microphone), each {"endpoint" (the id
    Windows knows it by), "name" (what Settings shows), "is_default"}, the default being Windows'
    default render endpoint; None when pycaw cannot list them, with the reason for volume_problem()."""
    if not WINDOWS:
        return None
    try:
        from pycaw.pycaw import DEVICE_STATE, AudioUtilities, EDataFlow
    except ImportError as e:
        _windows_audio_failed(f"the Windows audio packages pycaw and comtypes are not installed ({e})",
                              missing=True)
        return None
    try:
        _windows_com_ready()
        speakers = AudioUtilities.GetSpeakers()
        default = (getattr(speakers, "id", None) or speakers.GetId()) if speakers is not None else ""
        devices = AudioUtilities.GetAllDevices(EDataFlow.eRender.value, DEVICE_STATE.ACTIVE.value)
        return [{"endpoint": d.id, "name": str(d.FriendlyName or d.id), "is_default": d.id == default}
                for d in devices if d is not None]
    except Exception as e:
        _windows_audio_failed(f"Windows' sound outputs could not be listed ({type(e).__name__}: {e})")
        return None


def _windows_get_volume() -> int | None:
    volume = _windows_volume_interface()
    if volume is None:
        return None
    try:
        return int(round(float(volume.GetMasterVolumeLevelScalar()) * 100))
    except Exception as e:
        _windows_audio_failed(f"Windows' output device did not give its level ({type(e).__name__}: {e})")
        return None


def _windows_set_volume(level: int) -> bool:
    volume = _windows_volume_interface()
    if volume is None:
        # Windows' audio API not reached: volume keys all the way down, then up to the level.
        lvl = max(0, min(100, int(level)))
        return windows_press_keys(VK["volume_down"], times=50) and (
            lvl < 2 or windows_press_keys(VK["volume_up"], times=lvl // 2))
    try:
        volume.SetMasterVolumeLevelScalar(max(0, min(100, int(level))) / 100.0, None)
        return True
    except Exception as e:
        _windows_audio_failed(f"Windows' output device refused the level ({type(e).__name__}: {e})")
        return False


def set_muted(muted: bool) -> bool:
    """Set system mute state where the platform exposes a reliable local API."""
    try:
        if ANDROID:
            return False
        if LINUX:
            return _linux_set_muted(muted)
        elif MACOS:
            subprocess.run(
                ["osascript", "-e", f"set volume output muted {'true' if muted else 'false'}"],
                check=True, capture_output=True
            )
            return True
        elif WINDOWS:
            volume = _windows_volume_interface()
            if volume is not None:
                try:
                    volume.SetMute(1 if muted else 0, None)
                except Exception as e:
                    _windows_audio_failed(f"Windows' output device refused the mute ({type(e).__name__}: {e})")
                    return False
                return True
    except Exception as e:
        log.warning(f"Mute control failed: {e}")
    return False


@entry_point("audio_playback", "play a sound")
def play_sound(path: str | Path) -> bool:
    """Play an audio file. Best-effort cross-platform."""
    path = str(path)
    try:
        if ANDROID:
            if shutil.which("termux-media-player"):
                subprocess.Popen(
                    ["termux-media-player", "play", path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                return True
        elif LINUX:
            if shutil.which("paplay"):
                subprocess.Popen(
                    ["paplay", path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                return True
            elif shutil.which("aplay"):
                subprocess.Popen(
                    ["aplay", path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                return True
        elif MACOS:
            subprocess.Popen(
                ["afplay", path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True
        elif WINDOWS:
            import winsound
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
    except Exception as e:
        log.warning(f"Play sound failed: {e}")
    return False


@entry_point("audio_playback", "play a sound")
def play_alarm_sound() -> bool:
    """Play the bundled timer/alarm sound cross-platform."""
    from eli.core.paths import bundled_asset_path

    path = bundled_asset_path("sounds", "alarm.wav")
    if path:
        return play_wav_blocking(path, post_play_tail=0.0) or play_sound(path)

    # Dev/fresh clone before `tools/gen_alarm_wav.py` — synthetic beep, no OS paths.
    import io
    import math
    import struct
    import tempfile
    import wave

    sr = 22050
    duration = 0.35
    freq = 880.0
    samples = [
        int(32767 * 0.4 * math.sin(2 * math.pi * freq * i / sr))
        for i in range(int(sr * duration))
    ]
    buf = io.BytesIO()
    with wave.open(buf, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"".join(struct.pack("<h", s) for s in samples))
    try:
        with tempfile.NamedTemporaryFile(prefix="eli_alarm_", suffix=".wav", delete=False) as f:
            f.write(buf.getvalue())
            tmp = f.name
        return play_wav_blocking(tmp, post_play_tail=0.0)
    except Exception:
        log.debug("synthetic alarm playback failed", exc_info=True)
        return False


def _socket_at(path: str) -> bool:
    import stat
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def sound_server() -> str:
    """The desktop sound server that owns the sound cards ("pipewire", "pulseaudio", "windows",
    "macos"), or "" when none runs. On Linux it is the socket a client would connect to; whenever
    this is not "", playback must go through the server (a raw ALSA device it holds refuses to open)."""
    if WINDOWS:
        return "windows"
    if MACOS:
        return "macos"
    if not LINUX:
        return ""
    runtime = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    remote = os.environ.get("PIPEWIRE_REMOTE", "").strip()
    if remote:
        if _socket_at(remote if os.path.isabs(remote) else os.path.join(runtime, remote)):
            return "pipewire"
    elif runtime and _socket_at(os.path.join(runtime, "pipewire-0")):
        return "pipewire"
    pulse = os.environ.get("PULSE_SERVER", "").strip()
    if pulse:
        if not pulse.startswith(("unix:", "/")):
            return "pulseaudio"                        # a network server: it is there or the session is broken
        if _socket_at(pulse[len("unix:"):] if pulse.startswith("unix:") else pulse):
            return "pulseaudio"
    elif runtime and _socket_at(os.path.join(runtime, "pulse", "native")):
        return "pulseaudio"
    return ""


def wav_player_candidates() -> list[str]:
    """Blocking WAV player executables for this platform, in preference order: on Linux with a
    sound server, its own player first (pw-play for PipeWire, paplay for PulseAudio and PipeWire's
    Pulse layer), then aplay, whose ALSA "default" the server's plugin routes."""
    found: list[str] = []
    if ANDROID:
        p = shutil.which("termux-media-player")
        if p:
            found.append(p)
        return found
    if WINDOWS:
        for name in ("powershell", "pwsh"):
            p = shutil.which(name)
            if p:
                found.append(p)
                break
        return found
    if MACOS:
        p = shutil.which("afplay")
        if p:
            found.append(p)
        return found
    server = sound_server()
    order = {"pipewire": ("pw-play", "paplay", "aplay"),
             "pulseaudio": ("paplay", "aplay")}.get(server, ("aplay", "paplay"))
    for name in order:
        p = shutil.which(name)
        if p:
            found.append(p)
    return found


def _wav_player_cmd(player: str, path: Path) -> list[str]:
    """Build a blocking play command for a discovered player binary."""
    name = Path(player).name.lower()
    if name == "aplay":
        return [player, "-q", str(path)]
    if name in ("powershell", "pwsh", "powershell.exe", "pwsh.exe"):
        safe = str(path).replace("'", "''")
        return [
            player,
            "-NoProfile",
            "-Command",
            f"(New-Object Media.SoundPlayer '{safe}').PlaySync()",
        ]
    if name == "termux-media-player":
        return [player, "play", str(path)]
    return [player, str(path)]


@entry_point("audio_playback", "play a sound")
def play_wav_blocking(path: str | Path, *, post_play_tail: float | None = None) -> bool:
    """Play a WAV file and block until playback completes (TTS needs ordered, synchronous playback)."""
    return bool(play_wav_with_player(path, post_play_tail=post_play_tail))


# How soon a stop reaches a playing player: one frame of video.
_PLAYER_STOP_CHECK_S = 1.0 / 30.0


def _wav_seconds(wav: Path) -> float:
    import wave
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() / float(w.getframerate() or 1)


@entry_point("audio_playback", "play a sound")
def play_wav_with_player(path: str | Path, *, post_play_tail: float | None = None, stop=None) -> str:
    """play_wav_blocking, saying what played it: the player's name ("pw-play", "winsound", ...),
    or "" when nothing could. `stop` (a threading.Event) cuts it short when it is set: the player is
    ended at once, so a stopped reply does not play the rest of the sentence it was in."""
    import time

    wav = Path(path).expanduser()
    try:
        if not wav.is_file() or wav.stat().st_size < 100:
            return ""
    except OSError:
        return ""

    if post_play_tail is None:
        try:
            post_play_tail = float(os.environ.get("ELI_TTS_POST_PLAY_TAIL_SEC", "0.35"))
        except ValueError:
            post_play_tail = 0.35

    if stop is not None and stop.is_set():
        return ""

    if WINDOWS:
        try:
            import winsound

            if stop is None:
                winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_SYNC)
            else:
                # played asynchronously so it can be stopped: waited for as long as it lasts
                winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_ASYNC)
                if stop.wait(_wav_seconds(wav)):
                    winsound.PlaySound(None, 0)
                    return "winsound"
            if post_play_tail > 0:
                time.sleep(post_play_tail)
            return "winsound"
        except Exception:
            log.debug("winsound blocking playback failed", exc_info=True)

    for player in wav_player_candidates():
        try:
            limit = max(30, int(wav.stat().st_size / 8000) + 10)
            proc = subprocess.Popen(_wav_player_cmd(player, wav), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, text=True)
            deadline = time.monotonic() + limit
            stopped = False
            while True:
                try:
                    proc.wait(timeout=_PLAYER_STOP_CHECK_S if stop is not None else max(0.0, deadline - time.monotonic()))
                    break
                except subprocess.TimeoutExpired:
                    if stop is not None and stop.is_set():
                        stopped = True
                    elif time.monotonic() < deadline:
                        continue
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
            err = proc.stderr.read() if proc.stderr else ""
            if proc.stderr:
                proc.stderr.close()
            if stopped:
                log.debug("WAV player %s stopped mid-sentence", player)
                return Path(player).name
            if proc.returncode == 0:
                if post_play_tail > 0:
                    time.sleep(post_play_tail)
                return Path(player).name
            log.debug("WAV player %s exited %s: %s", player, proc.returncode, (err or "")[-300:])
        except Exception:
            log.debug("WAV player %s failed", player, exc_info=True)
    return ""


def user_pictures_dir() -> Path:
    """Cross-platform user pictures directory."""
    if ANDROID:
        sdcard = Path("/sdcard/Pictures")
        return sdcard if sdcard.exists() else Path.home() / "Pictures"
    if WINDOWS:
        return Path(_windows_user_dir("pictures") or Path(os.environ.get("USERPROFILE", Path.home())) / "Pictures")
    elif MACOS:
        return Path.home() / "Pictures"
    else:
        return Path.home() / "Pictures"


# X11 key names for the keys people actually ask for by word. xdotool and
# ydotool take X keysyms, not the lowercase words pyautogui accepts.
_XKEY_MAP = {
    "enter": "Return", "return": "Return", "tab": "Tab", "space": "space",
    "backspace": "BackSpace", "delete": "Delete", "del": "Delete",
    "escape": "Escape", "esc": "Escape", "insert": "Insert",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "home": "Home", "end": "End", "pageup": "Page_Up", "pagedown": "Page_Down",
    "ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
    "super": "super", "win": "super", "cmd": "super", "command": "super",
    "capslock": "Caps_Lock", "printscreen": "Print", "menu": "Menu",
    "cmdorctrl": "ctrl",
}

# Command on macOS, Ctrl elsewhere: callers say "cmdorctrl+l" and key_press presses the platform's own.
PRIMARY_MODIFIER = "cmdorctrl"

# pyautogui's names (pyautogui.KEY_NAMES) for words it does not take as they are: the X keysyms
# callers also send, and the menu key. The modifiers, which differ by OS, are in _pyautogui_key.
_PYAUTOGUI_ALIASES = {"control": "ctrl", "page_up": "pageup", "page_down": "pagedown",
                      "caps_lock": "capslock", "menu": "apps"}


def _xkey(key: str) -> str:
    k = str(key or "").strip()
    return _XKEY_MAP.get(k.lower(), k)


def _pyautogui_key(key: str, *, in_combo: bool = False, macos: bool = MACOS) -> str:
    """pyautogui's name for one key, on macOS or not. In a combination a letter is the key, not the
    capital it types (shift is named when it is meant)."""
    k = str(key or "").strip()
    low = k.lower()
    if low == PRIMARY_MODIFIER:
        return "command" if macos else "ctrl"
    if low in ("super", "win", "windows", "cmd", "command", "meta"):
        return "command" if macos else "win"
    if low == "option":
        return "option" if macos else "alt"
    return _PYAUTOGUI_ALIASES.get(low, low if (len(k) > 1 or in_combo) else k)


def _combo_parts(key: str) -> list[str]:
    """The keys of "ctrl+shift+tab" (or of one key, "Return"); "+" itself is a key ("ctrl++")."""
    return [p.strip() for p in re.split(r"(?<=[^+])\+", str(key or "").strip())]


def key_combo(key: str, *, macos: bool = MACOS) -> list[str]:
    """The keys of `key` as pyautogui names them on this OS ("cmdorctrl+w" is ["command", "w"] on macOS)."""
    parts = _combo_parts(key)
    return [_pyautogui_key(p, in_combo=len(parts) > 1, macos=macos) for p in parts]


def native_input_tools() -> list:
    """The native input tools installed here, in the order to try them. Linux only: ydotool (uinput,
    reaches native Wayland windows) first in a Wayland session, xdotool (X11) first otherwise. As
    subprocesses they leak no display handles."""
    if not LINUX:
        return []
    from eli.system.portable_app_control import display_server   # the one rule for the session type
    order = ("ydotool", "xdotool") if display_server() == "wayland" else ("xdotool", "ydotool")
    return [tool for tool in order if shutil.which(tool) and (tool != "ydotool" or not old_ydotool())]


@functools.lru_cache(maxsize=1)
def old_ydotool() -> bool:
    """Whether the ydotool installed is 0.1.x (Ubuntu 24.04, Debian 12): ELI sends ydotool 1.0's commands
    (key codes, button masks, the wheel), which 0.1.x does not take. 0.1.x still lists its recorder."""
    path = shutil.which("ydotool")
    if not path:
        return False
    try:
        listed = subprocess.run([path], capture_output=True, text=True, timeout=8)
    except Exception:
        return False
    return "recorder" in (listed.stdout + listed.stderr).split()


def input_tool_available() -> bool:
    """Whether anything here can press keys or drive the pointer."""
    if native_input_tools():
        return True
    try:
        import pyautogui  # type: ignore
    except Exception:
        return False
    return pyautogui is not None


# xdotool's modifier names as keysyms, for the keyboard map
_MODIFIER_KEYSYMS = {"ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "super": "Super_L", "meta": "Meta_L"}


def _keyboard_layout() -> dict:
    """This system's keyboard layout (model, layout, variant) as XKB names: XKB_DEFAULT_* when set, else
    what localectl reports, else the library's own defaults."""
    names = {k: os.environ.get(f"XKB_DEFAULT_{k.upper()}", "") for k in ("model", "layout", "variant")}
    if not names["layout"] and shutil.which("localectl"):
        try:
            out = subprocess.run(["localectl", "status"], capture_output=True, text=True, timeout=5).stdout
        except Exception:
            out = ""
        for line in out.splitlines():
            key, _, value = line.strip().partition(":")
            field = {"X11 Model": "model", "X11 Layout": "layout", "X11 Variant": "variant"}.get(key.strip())
            if field and value.strip() and value.strip() != "n/a":
                names[field] = names[field] or value.strip()
    return names


@functools.lru_cache(maxsize=1)
def _xkb():
    """libxkbcommon with the calls used here declared, or None where it is not installed."""
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("xkbcommon") or "libxkbcommon.so.0")
    except OSError:
        return None
    lib.xkb_context_new.restype = ctypes.c_void_p
    lib.xkb_context_new.argtypes = [ctypes.c_int]
    lib.xkb_context_unref.argtypes = [ctypes.c_void_p]
    lib.xkb_keymap_new_from_names.restype = ctypes.c_void_p
    lib.xkb_keymap_new_from_names.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XkbRuleNames), ctypes.c_int]
    lib.xkb_keymap_unref.argtypes = [ctypes.c_void_p]
    for fn in ("xkb_keymap_min_keycode", "xkb_keymap_max_keycode"):
        getattr(lib, fn).restype = ctypes.c_uint32
        getattr(lib, fn).argtypes = [ctypes.c_void_p]
    lib.xkb_keymap_key_get_syms_by_level.restype = ctypes.c_int
    lib.xkb_keymap_key_get_syms_by_level.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                                     ctypes.c_uint32, ctypes.POINTER(ctypes.POINTER(ctypes.c_uint32))]
    lib.xkb_keysym_from_name.restype = ctypes.c_uint32
    lib.xkb_keysym_from_name.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lib.xkb_utf32_to_keysym.restype = ctypes.c_uint32
    lib.xkb_utf32_to_keysym.argtypes = [ctypes.c_uint32]
    lib.xkb_keysym_get_name.restype = ctypes.c_int
    lib.xkb_keysym_get_name.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t]
    return lib


class _XkbRuleNames(ctypes.Structure):
    _fields_ = [(f, ctypes.c_char_p) for f in ("rules", "model", "layout", "variant", "options")]


@functools.lru_cache(maxsize=1)
def _keysym_codes() -> dict:
    """{keysym: (kernel key code, shift level)} from this system's keyboard map; {} without libxkbcommon."""
    lib, codes = _xkb(), {}
    ctx = lib.xkb_context_new(0) if lib else None
    if not ctx:
        return codes
    layout = _keyboard_layout()
    names = _XkbRuleNames(None, *(layout[k].encode() or None for k in ("model", "layout", "variant")), None)
    keymap = lib.xkb_keymap_new_from_names(ctx, ctypes.byref(names), 0)
    try:
        if keymap:
            syms = ctypes.POINTER(ctypes.c_uint32)()
            # X keycodes are the kernel's plus 8 (the evdev rules every XKB map uses)
            for xkb_code in range(lib.xkb_keymap_min_keycode(keymap), lib.xkb_keymap_max_keycode(keymap) + 1):
                for level in (0, 1):
                    for i in range(lib.xkb_keymap_key_get_syms_by_level(keymap, xkb_code, 0, level, ctypes.byref(syms))):
                        codes.setdefault(syms[i], (xkb_code - 8, level))
    finally:
        if keymap:
            lib.xkb_keymap_unref(keymap)
        lib.xkb_context_unref(ctx)
    return codes


def _keysym(name: str) -> int:
    lib = _xkb()
    return (lib.xkb_keysym_from_name(name.encode(), 0) or lib.xkb_keysym_from_name(name.encode(), 1)) if lib else 0


def combo_keysyms(parts: list) -> list:
    """The keysym names of a key or combination ("ctrl++" is Control_L, plus). In a combination a letter
    is its key ("ctrl+L" is ctrl+l); alone, a capital is the capital."""
    names = []
    for part in parts:
        name = _xkey(part)
        name = _MODIFIER_KEYSYMS.get(name.lower(), name)
        if len(name) == 1 and len(parts) > 1:
            name = name.lower()
        lib = _xkb()
        if len(name) == 1 and not name.isalnum() and lib:
            buf = ctypes.create_string_buffer(64)        # xkbcommon: 64 bytes hold any keysym name
            sym = lib.xkb_utf32_to_keysym(ord(name))
            if sym and lib.xkb_keysym_get_name(sym, buf, len(buf)) > 0:
                name = buf.value.decode()
        names.append(name)
    return names


def _unknown_keys(names: list) -> bool:
    """Whether a key named is no key at all: xdotool and ydotool both exit 0 on one and press nothing."""
    return _xkb() is not None and any(not _keysym(n) for n in names)


def kernel_key_events(names: list) -> "list[str] | None":
    """ydotool's key events for keysyms (combo_keysyms): each key down in order, then up in reverse, as
    kernel key codes from this system's keyboard map; a key on the shifted level is pressed with shift.
    None when a key is not on the map."""
    codes = _keysym_codes()
    shift = codes.get(_keysym("Shift_L"))
    pressed = []
    for name in names:
        found = codes.get(_keysym(name)) if name else None
        if not found:
            return None
        code, level = found
        if level and shift and shift[0] not in pressed:
            pressed.append(shift[0])
        pressed.append(code)
    return [f"{c}:1" for c in pressed] + [f"{c}:0" for c in reversed(pressed)]


def pointer_commands(tool: str, action: str, *, x=None, y=None, dx: int = 0, dy: int = 0, button: str = "left",
                     double: bool = False, scroll: int = 3, direction: str = "down") -> list:
    """The commands, run in order, that do one pointer action (move, click, scroll) with xdotool or ydotool."""
    ydo = tool == "ydotool"
    to = None
    if x is not None and y is not None:
        to = ([tool, "mousemove", "-a", "--", str(int(x)), str(int(y))] if ydo
              else [tool, "mousemove", str(int(x)), str(int(y))])
    if action == "move":
        if to:
            return [to]
        return [[tool, "mousemove", "--", str(dx), str(dy)] if ydo
                else [tool, "mousemove_relative", "--", str(dx), str(dy)]]
    if action == "click":
        if ydo:
            # ydotool click: 0x40 down + 0x80 up on button left 0, right 1, middle 2
            click = [tool, "click", *(["--repeat", "2"] if double else []),
                     {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}[button]]
        else:
            click = [tool, "click", "--clearmodifiers", *(["--repeat", "2"] if double else []),
                     {"left": "1", "middle": "2", "right": "3"}[button]]
        return ([to] if to else []) + [click]
    if ydo:
        # the wheel is a relative mousemove; positive is up
        return [[tool, "mousemove", "--wheel", "--", "0", str(scroll if direction == "up" else -scroll)]]
    # xdotool's wheel is buttons 4 (up) and 5 (down)
    return [[tool, "click", "--clearmodifiers", "--repeat", str(scroll), "4" if direction == "up" else "5"]]


@entry_point("os_control", "drive the pointer")
def pointer(action: str, *, x=None, y=None, dx: int = 0, dy: int = 0, button: str = "left", double: bool = False,
            scroll: int = 3, direction: str = "down") -> bool:
    """Move, click or scroll the pointer: native tools first (Linux), pyautogui after. True only when one acted."""
    for tool in native_input_tools():
        if all(_run_native(cmd) for cmd in pointer_commands(tool, action, x=x, y=y, dx=dx, dy=dy, button=button,
                                                            double=double, scroll=scroll, direction=direction)):
            return True
    try:
        import pyautogui  # type: ignore
    except Exception:
        return False
    try:
        at = (int(x), int(y)) if x is not None and y is not None else None
        if action == "move":
            pyautogui.moveTo(*at) if at else pyautogui.moveRel(dx, dy)
        elif action == "click":
            if at:
                pyautogui.moveTo(*at)
            pyautogui.click(button=button, clicks=2 if double else 1)
        else:
            pyautogui.scroll(scroll if direction == "up" else -scroll)
        return True
    except Exception:
        log.debug("pyautogui pointer action failed", exc_info=True)
        return False


def no_pointer_tool_advice(platform: str, display: str) -> str:
    """What to install when nothing here can drive the pointer, for the platform it is said on."""
    if platform.startswith("win"):
        return "No pointer-control backend is available. Install one with `pip install pyautogui`."
    if platform == "darwin":
        return ("No pointer-control backend is available. Install one with `pip install pyautogui`, then allow "
                "ELI under System Settings ▸ Privacy & Security ▸ Accessibility; macOS blocks synthetic input "
                "until that is granted.")
    if display == "wayland":
        need = ("the ydotool installed is 0.1.x, whose commands ELI does not use: install ydotool 1.0 or newer"
                if old_ydotool() else "install ydotool")
        return ("No pointer-control backend is available for this Wayland session. xdotool and pyautogui drive "
                f"X11 only and cannot reach native Wayland windows; {need} (and run ydotoold with access "
                "to /dev/uinput), or log in on X11.")
    return ("No pointer-control backend is available. Install one: `pip install pyautogui`, or your "
            "distribution's xdotool package (X11) / ydotool (Wayland).")


def _run_native(args: list) -> bool:
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=8,
                              check=False).returncode == 0
    except Exception:
        log.debug("native input tool failed: %s", args, exc_info=True)
        return False


# Virtual-key codes for windows_press_keys
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "tab": 0x09, "left": 0x25, "up": 0x26,
      "right": 0x27, "down": 0x28, "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
      "media_next": 0xB0, "media_previous": 0xB1, "media_stop": 0xB2, "media_play_pause": 0xB3}


def windows_keys_script(*vks: int, times: int = 1) -> str:
    """The PowerShell that presses the virtual keys together, `times` times (windows_press_keys)."""
    codes = ",".join(str(int(v)) for v in vks)
    return (
        "Add-Type @'\n"
        "using System;\nusing System.Runtime.InteropServices;\n"
        "public class EliKeys {\n"
        "  [DllImport(\"user32.dll\")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);\n"
        "  public static void Press(byte[] vks) {\n"
        "    foreach (byte vk in vks) keybd_event(vk, 0, 1, UIntPtr.Zero);\n"
        "    for (int i = vks.Length - 1; i >= 0; i--) keybd_event(vks[i], 0, 3, UIntPtr.Zero);\n"
        "  }\n}\n'@; "
        f"for ($i = 0; $i -lt {max(1, int(times))}; $i++) {{ [EliKeys]::Press([byte[]]@({codes})) }}"
    )


@entry_point("os_control", "press keys")
def windows_press_keys(*vks: int, times: int = 1) -> bool:
    """Windows: press the virtual keys together (held in order, released in reverse), `times` times,
    as the keyboard would. For what SendKeys cannot send: the Windows key, media and volume keys."""
    if not WINDOWS or not vks:
        return False
    return powershell(windows_keys_script(*vks, times=times), timeout=15).returncode == 0


@entry_point("os_control", "press a key")
def key_press(key: str) -> bool:
    """Press one key, or a combination ("ctrl+l", "cmdorctrl+w": PRIMARY_MODIFIER). Native tools
    first on Linux (pyautogui leaks Xlib handles and cannot type under Wayland), pyautogui elsewhere;
    False when this OS has no key by a name given (pyautogui silently presses nothing for one)."""
    k = str(key or "").strip()
    parts = _combo_parts(k)
    if not k or not all(parts):
        return False

    names = combo_keysyms(parts)
    for tool in (native_input_tools() if not _unknown_keys(names) else ()):
        if tool == "ydotool":
            # ydotool takes kernel key codes; a name it cannot read is only a delay, and it exits 0
            events = kernel_key_events(names)
            if events and _run_native([tool, "key", *events]):
                return True
        elif _run_native([tool, "key", "--clearmodifiers", "+".join(names)]):
            return True

    try:
        import pyautogui  # type: ignore
    except Exception as e:
        log.debug(f"pyautogui unavailable for a key press: {e}")
        return False
    names = key_combo(k)
    unknown = [n for n in names if not pyautogui.isValidKey(n)]
    if unknown:
        log.warning("No key named %s on this system: %r not pressed", ", ".join(map(repr, unknown)), k)
        return False
    try:
        if len(names) == 1:
            pyautogui.press(names[0])
        else:
            pyautogui.hotkey(*names)
        return True
    except Exception as e:
        log.debug(f"pyautogui key press failed: {e}")
    return False


@entry_point("os_control", "type text")
def type_text(text: str) -> bool:
    """Type a string. Native tools first on Linux, pyautogui elsewhere."""
    s = str(text or "")
    if not s:
        return False

    for tool in native_input_tools():
        if _run_native([tool, "type", "--", s] if tool == "ydotool"
                       else [tool, "type", "--clearmodifiers", "--delay", "12", "--", s]):
            return True

    try:
        import pyautogui  # type: ignore

        pyautogui.write(s)
        return True
    except Exception as e:
        log.debug(f"pyautogui type failed: {e}")
    return False

def is_android() -> bool:
    """Return True if running on Android or Termux."""
    return ANDROID

# ── System libraries that cannot be bundled (libGL is the GPU driver's): name the package that installs a missing one ──
_APT_ODD = {
    "libglib-2.0.so.0": "libglib2.0-0", "libgobject-2.0.so.0": "libglib2.0-0", "libgio-2.0.so.0": "libglib2.0-0",
    "libgmodule-2.0.so.0": "libglib2.0-0", "libgthread-2.0.so.0": "libglib2.0-0",
    "libbrotlidec.so.1": "libbrotli1", "libbrotlicommon.so.1": "libbrotli1", "libbrotlienc.so.1": "libbrotli1",
    "libharfbuzz.so.0": "libharfbuzz0b", "libatk-1.0.so.0": "libatk1.0-0", "libgdk-3.so.0": "libgtk-3-0",
    "libwayland-egl.so.1": "libwayland-egl1", "libcairo-gobject.so.2": "libcairo-gobject2",
}
_PACMAN = (  # library name starts with -> package
    ("libGL.so", "libglvnd"), ("libEGL.so", "libglvnd"), ("libGLX.so", "libglvnd"), ("libOpenGL.so", "libglvnd"),
    ("libglib-2.0", "glib2"), ("libgobject-2.0", "glib2"), ("libgio-2.0", "glib2"), ("libgmodule-2.0", "glib2"),
    ("libgthread-2.0", "glib2"), ("libxcb-cursor", "xcb-util-cursor"), ("libxcb-icccm", "xcb-util-wm"),
    ("libxcb-image", "xcb-util-image"), ("libxcb-keysyms", "xcb-util-keysyms"),
    ("libxcb-render-util", "xcb-util-renderutil"), ("libxcb-util", "xcb-util"), ("libxcb", "libxcb"),
    ("libxkbcommon-x11", "libxkbcommon-x11"), ("libxkbcommon", "libxkbcommon"), ("libX11", "libx11"),
    ("libfontconfig", "fontconfig"), ("libfreetype", "freetype2"), ("libdbus-1", "dbus"),
    ("libwayland-", "wayland"), ("libbrotli", "brotli"), ("libgssapi_krb5", "krb5"), ("libgtk-3", "gtk3"),
    ("libgdk-3", "gtk3"), ("libpango", "pango"), ("libcairo", "cairo"), ("libharfbuzz", "harfbuzz"),
    ("libportaudio", "portaudio"), ("libsndfile", "libsndfile"), ("libasound", "alsa-lib"),
)
_MISSING_LIBRARY = r"(lib[\w.+-]+?\.so(?:\.\d+)*)(?=: cannot open shared object file| => not found)"


def _debian_package(library: str) -> str | None:
    """Debian's name for the package holding a library, checked against apt's own list."""
    name = _APT_ODD.get(library)
    if not name:
        stem, _, version = library.partition(".so")
        stem = stem.lower().replace("_", "-")
        name = stem + ("-" if stem[-1:].isdigit() else "") + version.lstrip(".").split(".")[0]
    if shutil.which("apt-cache"):
        try:
            if subprocess.run(["apt-cache", "show", name], capture_output=True, timeout=30).returncode != 0:
                return None
        except (OSError, subprocess.SubprocessError):
            return None
    return name


def install_command(libraries) -> tuple[str | None, list[str]]:
    """(the command that installs these libraries on this system, the ones it does not cover)."""
    wanted: list[str] = []
    unknown: list[str] = []

    def add(package: str | None, library: str) -> None:
        if not package:
            unknown.append(library)
        elif package not in wanted:
            wanted.append(package)

    libraries = list(dict.fromkeys(libraries))
    if shutil.which("apt-get"):
        command = "sudo apt-get install -y"
        for library in libraries:
            add(_debian_package(library), library)
    elif shutil.which("dnf") or shutil.which("zypper"):
        command = "sudo dnf install -y" if shutil.which("dnf") else "sudo zypper install"
        wanted = ["'%s()(64bit)'" % library for library in libraries]
    elif shutil.which("pacman"):
        command = "sudo pacman -S --needed"
        for library in libraries:
            add(next((package for start, package in _PACMAN if library.startswith(start)), None), library)
    elif shutil.which("apk"):
        command = "sudo apk add"
        wanted = ["so:" + library for library in libraries]
    else:
        return None, libraries
    return (command + " " + " ".join(wanted)) if wanted else None, unknown


def explain_missing_libraries(libraries) -> str | None:
    """A sentence naming the missing system libraries and the command that installs them."""
    libraries = list(dict.fromkeys(libraries))
    if not libraries:
        return None
    command, unknown = install_command(libraries)
    one = len(libraries) == 1
    say = ("This system has no %s, %s ELI needs and cannot carry itself."
           % (", ".join(libraries), "a system library" if one else "system libraries"))
    if command:
        say += " Install %s with:  %s" % ("it" if one else "them", command)
    if unknown or not command:
        rest = unknown or libraries
        say += (" For %s, install" % ", ".join(rest) if command else " Install") + \
               " the package that provides %s with your system's package manager." % ("it" if len(rest) == 1 else "them")
    return say


def missing_library_hint(error: object) -> str | None:
    """For an import that failed on a system library ("libGL.so.1: cannot open shared object
    file"), the sentence above. None for anything else."""
    import re
    found = re.search(_MISSING_LIBRARY, str(error))
    return explain_missing_libraries([found.group(1)]) if found else None


def missing_qt_libraries() -> list[str]:
    """Every system library the installed Qt asks for and this system does not have. An import
    stops at the first one; this lists them all, so they are installed in one go."""
    import re
    if not LINUX or not shutil.which("ldd"):
        return []
    try:
        import importlib.util
        spec = importlib.util.find_spec("PySide6")
        home = Path(list(spec.submodule_search_locations)[0]) if spec and spec.submodule_search_locations else None
    except Exception:
        home = None
    if home is None:
        return []
    files = [home / "Qt" / "lib" / name for name in ("libQt6Core.so.6", "libQt6Gui.so.6", "libQt6Widgets.so.6",
                                                    "libQt6DBus.so.6", "libQt6XcbQpa.so.6")]
    files += [home / "Qt" / "plugins" / "platforms" / "libqxcb.so"]
    if os.environ.get("WAYLAND_DISPLAY"):
        files += [home / "Qt" / "lib" / "libQt6WaylandClient.so.6"]
    missing: list[str] = []
    for path in files:
        if not path.exists():
            continue
        try:
            out = subprocess.run(["ldd", str(path)], capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for library in re.findall(_MISSING_LIBRARY, out):
            if library not in missing and not library.startswith("libQt6"):
                missing.append(library)
    return missing


def window_cannot_start(error: object) -> str:
    """Why the window's toolkit did not load, in one sentence, with what to do."""
    if isinstance(error, ModuleNotFoundError) and getattr(error, "name", "") == "PySide6":
        return "Its toolkit (PySide6) is not installed. Run the installer again."
    return (explain_missing_libraries(missing_qt_libraries()) or missing_library_hint(error)
            or f"PySide6 is installed but did not load: {error}")


def musl_libc_hint() -> str | None:
    """Return an actionable hint on musl/Alpine, else None."""
    if not LINUX:
        return None
    for candidate in (
        Path("/lib/ld-musl-x86_64.so.1"),
        Path("/lib/ld-musl-aarch64.so.1"),
        Path("/lib/ld-musl.so.1"),
    ):
        if candidate.exists():
            return (
                "musl/Alpine libc detected — the glibc-linked AppImage needs gcompat, "
                "or run ELI from source in a glibc Python 3.11 environment."
            )
    return None

