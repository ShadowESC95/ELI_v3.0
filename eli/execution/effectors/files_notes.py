"""Files effector: file open/read and safe screenshot (notes live in notes.py)."""
from __future__ import annotations

from pathlib import Path

from eli.memory.document_index import file_meant
from eli.utils.log import get_logger
log = get_logger(__name__)


def _eli_safe_read_file(args=None):
    _args = args or {}
    path = str(_args.get("path") or "").strip()
    if not path:
        return {"ok": False, "action": "READ_FILE", "content": "Missing file path."}
    p = Path(file_meant(path, _args.get("said")))
    if not p.exists():
        return {"ok": False, "action": "READ_FILE", "content": f"File not found: {p}"}
    if p.is_dir():
        try:
            _entries = sorted(
                (f"{x.name}/" if x.is_dir() else x.name) for x in p.iterdir())
            _listing = (f"Contents of {p} ({len(_entries)} items):\n" + "\n".join(_entries))
            return {"ok": True, "action": "LIST_DIR", "path": str(p),
                    "content": _listing, "response": _listing}
        except Exception as _ld_err:
            return {"ok": False, "action": "READ_FILE",
                    "content": f"Could not read directory {p}: {_ld_err}"}
    from eli.execution.effectors._base import _read_document_text
    doc = _read_document_text(p)
    if doc is not None:
        if not doc.get("ok"):
            return {"ok": False, "action": "READ_FILE", "content": doc.get("content", "Could not read file.")}
        return {"ok": True, "action": "READ_FILE", "path": str(p), "content": doc.get("content", "")}
    data = None
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            data = p.read_text(encoding=enc)
            break
        except Exception:
            log.debug("suppressed exception", exc_info=True)
    if data is None:
        try:
            data = p.read_bytes().decode("utf-8", errors="replace")
        except Exception as e:
            return {"ok": False, "action": "READ_FILE", "content": f"Could not read file: {e}"}
    return {
        "ok": True,
        "action": "READ_FILE",
        "path": str(p),
        "content": data,
    }


__all__ = ['_eli_safe_read_file']


def _h_read_file(a, args):
    return _eli_safe_read_file(args)


from eli.execution.effectors.registry import register as _register

_register("READ_FILE", _h_read_file)
