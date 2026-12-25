"""Durable per-step record for MULTI_COMMAND so a crash mid-sequence leaves a real trace,
and a resubmit of the same phrase doesn't re-run steps that already succeeded.

A resubmit picks a record up only when the user has said nothing since it began but the turn that
started it (and its reply): the same phrase sent after other talk is a new request, whatever the
clock says. The turn is stored after MULTI_COMMAND runs (memory_commit), so a crash leaves it
unstored, and the restart after one is a new conversation."""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

def _log_path() -> Path:
    override = os.environ.get("ELI_COMMAND_SEQUENCE_LOG", "").strip()
    if override:
        return Path(override).expanduser()
    from eli.core.paths import data_dir
    return data_dir() / "runtime" / "command_sequences.json"


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _load() -> List[Dict[str, Any]]:
    path = _log_path()
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    return raw if isinstance(raw, list) else []


def _resumable(r: Dict[str, Any], who: str) -> bool:
    """Unfinished, this user's, and of their turns, in any conversation, none stored since it began but the turn
    that started it and its reply."""
    from eli.memory import get_memory
    started = r.get("started_at")
    return (not r.get("completed") and r.get("user") == who and isinstance(started, (int, float))
            and len(get_memory().get_recent_conversation(limit=3, since=started) or []) <= 2)


def _prune(records: List[Dict[str, Any]], who: str) -> List[Dict[str, Any]]:
    """The records a resubmit could still pick up: this user's that cannot go; another user's wait for their next run."""
    return [r for r in records if (r.get("user") != who and not r.get("completed")) or _resumable(r, who)]


def _save(records: List[Dict[str, Any]]) -> None:
    from eli.core.secure_io import secure_write_text
    secure_write_text(_log_path(), json.dumps(records, indent=2))


def start_or_resume(raw: str, commands: List[str], now: Optional[float] = None) -> Dict[str, Any]:
    """Look up a record of the same normalized raw text a resubmit picks up (_resumable).
    Returns {sequence_id, resumed, done_ok} — done_ok maps index -> already-rendered
    part text for steps that succeeded last time and must not be re-run."""
    now = time.time() if now is None else float(now)
    key = _normalize(raw)
    from eli.memory.policy import owner_key
    who = owner_key()
    records = _prune(_load(), who)

    for r in records:
        if r.get("raw_key") == key and _resumable(r, who):
            done_ok = {int(i): s["text"] for i, s in (r.get("steps") or {}).items() if s.get("ok")}
            _save(records)
            return {"sequence_id": r["sequence_id"], "resumed": bool(done_ok), "done_ok": done_ok}

    sequence_id = f"cmdseq_{uuid.uuid4().hex[:12]}"
    records.insert(0, {
        "sequence_id": sequence_id, "raw_key": key, "raw": str(raw or ""),
        "commands": list(commands or []), "steps": {}, "started_at": now,
        "updated_at": now, "completed": False,
        "user": who,
    })
    _save(records)
    return {"sequence_id": sequence_id, "resumed": False, "done_ok": {}}


def mark_step(sequence_id: str, index: int, ok: bool, text: str, now: Optional[float] = None) -> None:
    now = time.time() if now is None else float(now)
    records = _load()
    for r in records:
        if r.get("sequence_id") == sequence_id:
            r.setdefault("steps", {})[str(index)] = {"ok": bool(ok), "text": str(text or "")}
            r["updated_at"] = now
            break
    _save(records)


def finish(sequence_id: str, all_ok: bool, now: Optional[float] = None) -> None:
    now = time.time() if now is None else float(now)
    records = _load()
    for r in records:
        if r.get("sequence_id") == sequence_id:
            r["completed"] = bool(all_ok)
            r["updated_at"] = now
            break
    _save(records)
