"""
ELI's persona: the base (eli/cognition/persona.txt) and what ELI has come to like, dislike and hold
(the overlay, persona.auto.txt, rewritten by eli/cognition/persona_updater from its judged stances).
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping, Optional

_PERSONA_DIR = Path(__file__).resolve().parent
_PERSONA_FILE = Path(
    os.environ.get("ELI_PERSONA_FILE", str(_PERSONA_DIR / "persona.txt"))
).expanduser().resolve()


def _default_persona_auto_file() -> Path:
    from eli.core.paths import persona_auto_path
    return persona_auto_path()


_LOCAL = ((re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b"), "<LOCAL_EMAIL>"),
          (re.compile(r"(?<![A-Za-z0-9_])/(?:home|Users|mnt)/\S+"), "<LOCAL_PATH>"),
          (re.compile(r"\b[A-Za-z]:\\\S+"), "<LOCAL_PATH>"))


_cached_persona: Optional[str] = None
_cached_signature: Optional[tuple] = None


def base_path() -> Path:
    return _PERSONA_FILE


def auto_path() -> Path:
    """The overlay, resolved when it is used (paths.persona_auto_path, ELI_PERSONA_AUTO_PATH). It was a
    module constant fixed at import, under a second variable of its own, so a store set aside after
    this module was first imported (a test's, a module run without the suite conftest) was not seen."""
    return Path(_default_persona_auto_file()).expanduser().resolve()


def _fallback_persona() -> str:
    from eli.core.config import DEFAULT_PERSONA
    return DEFAULT_PERSONA


def _file_signature(path: Path) -> tuple:
    try:
        st = path.stat()
        return (True, int(st.st_mtime_ns), int(st.st_size))
    except FileNotFoundError:
        return (False, -1, -1)


def _read_raw(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""
    except Exception:
        return ""


def read_base_persona() -> str:
    return _read_raw(_PERSONA_FILE).strip()


def read_auto_persona() -> str:
    return _read_raw(auto_path()).strip()


def _compose_persona() -> str:
    return "\n\n".join(p for p in (read_base_persona(), read_auto_persona()) if p) or _fallback_persona()


def get_persona() -> str:
    global _cached_persona, _cached_signature
    sig = (_file_signature(_PERSONA_FILE), _file_signature(auto_path()))
    if _cached_persona is None or _cached_signature != sig:
        _cached_persona = _compose_persona()
        _cached_signature = sig
    return _cached_persona or _fallback_persona()


def reload() -> str:
    global _cached_persona, _cached_signature
    _cached_persona = None
    _cached_signature = None
    return get_persona()


def write_auto_persona(text: str) -> bool:
    """Write the overlay, addresses and home paths masked; True when it changed."""
    clean = (text or "").strip()
    for pattern, mask in _LOCAL:
        clean = pattern.sub(mask, clean)
    clean = clean + "\n" if clean else ""
    if _read_raw(auto_path()) == clean:
        return False
    auto_path().parent.mkdir(parents=True, exist_ok=True)
    auto_path().write_text(clean, encoding="utf-8")
    reload()
    return True


def update_auto_sections(sections: Mapping[str, Any]) -> bool:
    """Write the overlay from {heading: line or lines}, headings with nothing under them left out; True when it
    changed."""
    out = []
    for title, value in sections.items():
        items = [str(i).strip() for i in ([value] if isinstance(value, str) else value or ()) if str(i).strip()]
        if str(title).strip() and items:
            out += [f"## {str(title).strip()}", *(f"- {i}" for i in items), ""]
    return write_auto_persona("\n".join(out))


__all__ = [
    "base_path",
    "auto_path",
    "read_base_persona",
    "read_auto_persona",
    "get_persona",
    "reload",
    "write_auto_persona",
    "update_auto_sections",
]
