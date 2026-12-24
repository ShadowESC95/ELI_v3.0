"""The media programs: yt-dlp (a Python package in ELI's own environment, or a program), mpv and the rest
(the system's, offered by grounded_remediation when an action finds one missing)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from eli.utils.log import get_logger
from eli.utils.programs import find_program, program_dirs

log = get_logger(__name__)


def yt_dlp_for_mpv() -> str:
    """An executable mpv can run as yt-dlp. mpv takes the first yt-dlp on PATH, working or not, so
    it is told which one: a working binary, or a small launcher for the yt-dlp package ELI carries
    (`<python or ELI> -m yt_dlp`; the frozen app accepts -m)."""
    found = find_program("yt-dlp") or ""
    if found or os.name == "nt" or not yt_dlp_module_available():
        return found
    try:
        from eli.core.paths import data_dir
        shim = Path(data_dir()) / "runtime" / "bin" / "yt-dlp"
        body = f'#!/bin/sh\nexec "{sys.executable}" -m yt_dlp "$@"\n'
        if not shim.is_file() or shim.read_text(encoding="utf-8") != body:
            shim.parent.mkdir(parents=True, exist_ok=True)
            shim.write_text(body, encoding="utf-8")
            shim.chmod(0o755)
        return str(shim)
    except Exception:
        log.debug("yt-dlp launcher for mpv unavailable", exc_info=True)
        return ""


def yt_dlp_module_available() -> bool:
    try:
        import yt_dlp  # noqa: F401
        return True
    except ImportError:
        return False


def yt_dlp_argv() -> list[str]:
    """Argv to invoke yt-dlp (binary or `python -m yt_dlp`)."""
    path = find_program("yt-dlp")
    if path:
        return [path]
    if yt_dlp_module_available():
        return [sys.executable, "-m", "yt_dlp"]
    return []


def yt_dlp_available() -> bool:
    return bool(yt_dlp_argv())


def mpv_available() -> bool:
    return bool(find_program("mpv"))


def youtube_mpv_ready() -> bool:
    return mpv_available() and yt_dlp_available()


def missing_youtube_tools() -> list[str]:
    missing: list[str] = []
    if not mpv_available():
        missing.append("mpv")
    if not yt_dlp_available():
        missing.append("yt-dlp")
    return missing


def path_env_for_subprocess() -> dict[str, str]:
    """Copy of os.environ with venv/AppImage bin dirs prepended for child processes."""
    env = dict(os.environ)
    prefix: list[str] = []
    for d in program_dirs():
        if d not in prefix:
            prefix.append(d)
    if prefix:
        env["PATH"] = os.pathsep.join(prefix + [env.get("PATH", "")])
    yt = find_program("yt-dlp")
    if yt:
        env.setdefault("YTDLP_PATH", yt)
    return env


def pip_install_yt_dlp_command() -> str:
    return f"{sys.executable} -m pip install -U yt-dlp"


def normalize_media_tool_name(name: str) -> str:
    raw = str(name or "").strip().lower()
    aliases = {
        "ytdlp": "yt-dlp",
        "yt_dlp": "yt-dlp",
        "youtube-dl": "yt-dlp",
        "tesseract-ocr": "tesseract",
    }
    return aliases.get(raw, raw)


def media_tool_installed(name: str) -> bool:
    tool = normalize_media_tool_name(name)
    if tool == "yt-dlp":
        return yt_dlp_available()
    return bool(find_program(tool))
