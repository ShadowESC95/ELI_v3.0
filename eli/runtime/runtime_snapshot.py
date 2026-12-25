"""The runtime snapshot: what the model in use was loaded with. The load writes it and every ELI process on the
machine (the window, the API, the tools) reads that one file."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from eli.utils.jsonio import read_json_dict


def snapshot_path() -> Path:
    from eli.core.paths import data_dir
    return data_dir() / "runtime_snapshot.json"


def saved_snapshot() -> Dict[str, Any]:
    """The snapshot the last load wrote, or {} when nothing was loaded yet or the file cannot be read."""
    return read_json_dict(snapshot_path())


def save_snapshot(payload: Dict[str, Any]) -> Path:
    """Write the snapshot whole: a reader in another process sees the last one or this one, never part of it."""
    from eli.core.secure_io import secure_write_text
    return secure_write_text(snapshot_path(), json.dumps(payload, indent=2, default=str), mode=0o644)


def update_snapshot(**fields: Any) -> Dict[str, Any]:
    """Set these fields of the saved snapshot and keep the rest."""
    snap = saved_snapshot()
    snap.update(fields)
    save_snapshot(snap)
    return snap
