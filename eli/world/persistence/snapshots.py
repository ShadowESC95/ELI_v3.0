from __future__ import annotations
import shutil
from pathlib import Path
from time import time
from typing import Optional
from eli.world.persistence.storage import state_file, world_dir


def snapshot_dir() -> Path:
    """Absolute snapshot directory — see journal.journal_path() for why."""
    return world_dir() / "snapshots"

def create_snapshot(label: str = "snapshot") -> Optional[Path]:
    SNAPSHOT_DIR = snapshot_dir()
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    state = state_file()
    if not state.exists():
        return None
    safe_label = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:80]
    out = SNAPSHOT_DIR / f"{int(time())}_{safe_label}.json"
    shutil.copy2(state, out)
    return out
