from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from eli.core.paths import data_dir as _artifacts_dir

_SEVERITY_SCORE = {
    "critical": 100,
    "high": 75,
    "medium": 50,
    "low": 25,
    "info": 10,
}

def attention_path() -> Path:
    return _artifacts_dir() / "runtime" / "attention_queue.jsonl"

def told_path() -> Path:
    return _artifacts_dir() / "runtime" / "attention_told.json"

from eli.utils.jsonio import read_jsonl_dicts as _read_jsonl

def _load_told() -> Dict[str, str]:
    """What was last said about each thing that is said once (append_attention's `about`)."""
    p = told_path()
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}

def _save_told(data: Dict[str, str]) -> None:
    p = told_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

def no_longer(of: str, but: Iterable[str] = ()) -> None:
    """What was said about `of`, and about the things named under it ("of:..."), is not so any more, except for `but`:
    when it is so again it is said again."""
    told, still = _load_told(), set(but)
    kept = {k: v for k, v in told.items() if k in still or not (k == of or k.startswith(of + ":"))}
    if kept != told:
        _save_told(kept)

def _severity_score(severity: str) -> int:
    return _SEVERITY_SCORE.get(str(severity or "medium").lower(), 50)

def _rank_item(rec: Dict[str, Any], now: float | None = None) -> float:
    now = time.time() if now is None else float(now)
    sev = _severity_score(str(rec.get("severity") or "medium"))
    ts = float(rec.get("ts") or now)
    freshness = max(0.0, 3600.0 - min(3600.0, now - ts)) / 3600.0
    freshness_score = freshness * 20.0
    state = str(rec.get("state") or "pending")
    state_bonus = 0.0
    if state == "pending_confirmation":
        state_bonus = 20.0
    elif state == "blocked":
        state_bonus = 25.0
    elif state == "pending":
        state_bonus = 10.0
    return float(sev) + freshness_score + state_bonus

def append_attention(
    kind: str,
    title: str,
    state: str = "pending",
    severity: str = "medium",
    source: str = "autonomy_scheduler",
    metadata: Optional[Dict[str, Any]] = None,
    about: str = "",
    news: str = "",
) -> Dict[str, Any]:
    """File something for the owner's attention. What is `about` something is said once: not again until its `news`
    (the title when not given) is another, or it stopped being so in between (no_longer)."""
    now = time.time()
    if about:
        told, news = _load_told(), str(news or title)
        if told.get(about) == news:
            return {"ok": True, "suppressed": True, "about": about}

    rec = {
        "attention_id": f"attn_{uuid.uuid4().hex[:12]}",
        "ts": now,
        "kind": str(kind or "attention"),
        "title": str(title or "attention").strip(),
        "state": str(state or "pending"),
        "severity": str(severity or "medium"),
        "source": str(source or "autonomy_scheduler"),
        "metadata": dict(metadata or {}),
        "about": about,
    }
    rec["rank_score"] = _rank_item(rec, now=now)

    p = attention_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True, default=str) + "\n")

    if about:
        _save_told({**told, about: news})

    rec["ok"] = True
    rec["suppressed"] = False
    return rec

def standing() -> list:
    """What still asks for the owner's attention, oldest first: of what is said once, the latest word on each thing that
    is still so (no_longer). Items were only ever added, so hundreds about goals long over stood beside the one that was not."""
    told, items, latest = _load_told(), _read_jsonl(attention_path()), {}
    for n, rec in enumerate(items):
        goal = (rec.get("metadata") or {}).get("goal_id")
        about = rec.get("about") or (f"goal:{goal}" if goal and rec.get("kind") == "goal_tick" else
                                     rec["kind"] if rec.get("kind") in ("approval_needed", "blocked_proposal") else f"item:{n}")
        if about.startswith("item:") or about in told:
            latest[about] = n
    return [items[n] for n in sorted(latest.values())]


def recent_attention(limit: int = 25, ranked: bool = True) -> Dict[str, Any]:
    items = standing()
    if ranked:
        items = sorted(items, key=lambda r: _rank_item(r), reverse=True)
    else:
        items = items[-max(1, int(limit)) :]
        items.reverse()
    items = items[: max(1, int(limit))]
    return {"ok": True, "count": len(items), "items": items, "path": str(attention_path())}

def summarize_attention() -> Dict[str, Any]:
    states: Dict[str, int] = {}
    severities: Dict[str, int] = {}
    for rec in standing():
        state = str(rec.get("state") or "unknown")
        sev = str(rec.get("severity") or "unknown")
        states[state] = states.get(state, 0) + 1
        severities[sev] = severities.get(sev, 0) + 1
    return {
        "ok": True,
        "path": str(attention_path()),
        "states": states,
        "severities": severities,
        "needs_attention_now": states.get("blocked", 0) + states.get("pending_confirmation", 0),
    }

def top_attention(limit: int = 10) -> Dict[str, Any]:
    return recent_attention(limit=limit, ranked=True)
