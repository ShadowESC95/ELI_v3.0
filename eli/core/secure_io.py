"""Race-free writing of files: whole or not at all, and never world-readable when the mode keeps them private
(the audit HMAC key, the API token store, settings that may hold broker passwords).

``secure_write_text`` writes to a temp file in the same directory, born ``0600`` by
``tempfile.mkstemp``, fsyncs, sets the intended mode, then ``os.replace``s it: the destination is
never world-readable, and readers see the old file or the whole new one. POSIX-first; on Windows
mode bits are advisory and mkstemp restricts via the user's default ACL.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Union

from eli.utils.log import get_logger

log = get_logger(__name__)

__all__ = ["secure_write_text", "secure_write_bytes"]


def _apply_private_acl(path: Path) -> None:
    """Best-effort owner-only ACL on Windows; POSIX mode already set on tmp."""
    if os.name != "nt":
        return
    user = os.environ.get("USERNAME") or os.environ.get("USER")
    if not user:
        return
    try:
        import subprocess

        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)"],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except Exception:
        log.debug("[SECURE_IO] Windows private ACL apply failed", exc_info=True)


def secure_write_bytes(path: Union[str, "os.PathLike[str]"], data: bytes,
                       *, mode: int = 0o600) -> Path:
    """Atomically write ``data`` to ``path`` such that the file is never
    world-readable at any instant. Returns the resolved destination Path."""
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(dest.parent), prefix="." + dest.name + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                log.debug("suppressed exception", exc_info=True)
        try:
            os.chmod(tmp, mode)
        except OSError:
            log.debug("suppressed exception", exc_info=True)
        os.replace(tmp, dest)
        if not mode & 0o077:
            _apply_private_acl(dest)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            log.debug("suppressed exception", exc_info=True)
        raise
    return dest


def secure_write_text(path: Union[str, "os.PathLike[str]"], text: str,
                      *, mode: int = 0o600, encoding: str = "utf-8") -> Path:
    """Text convenience wrapper around :func:`secure_write_bytes`."""
    return secure_write_bytes(path, text.encode(encoding), mode=mode)


def keep_aside(path: Union[str, "os.PathLike[str]"]) -> str:
    """A copy of a file that cannot be read, beside it, once per version of the file: where it is, "" when it could not be made."""
    path = Path(path)
    try:
        copy = path.with_name(f"{path.name}.unreadable-{int(path.stat().st_mtime)}")
        if not copy.exists():
            shutil.copy2(path, copy)
        return str(copy)
    except OSError:
        log.warning("%s could not be read, nor copied aside", path, exc_info=True)
        return ""
