"""How the user has been feeling: every read kept with what they said and what ELI did just before, and the
mood those reads add up to (eli/cognition/affect_state). Evidence only; the model words anything said of it.
ELI_EMOTION_MEMORY=0 or Settings ▸ Cognition ▸ Emotional awareness turns it off."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List

from eli.utils.log import get_logger

log = get_logger(__name__)

_NEGATIVE = {"sad", "angry", "irritated", "confused", "frustrated"}
_POSITIVE = {"happy", "joyful", "ecstatic", "comedic", "playful"}
STATE_AS_EMOTION = {"negative": "irritated", "positive": "happy"}


def enabled() -> bool:
    if os.environ.get("ELI_EMOTION_MEMORY", "1").strip().lower() in {"0", "false", "no", "off"}:
        return False
    try:
        from eli.core.cognition_tunables import get_tunable
        on = get_tunable("cog.emotion_enabled")
    except (ImportError, OSError, ValueError, TypeError):
        log.debug("emotional awareness setting unreadable", exc_info=True)
        on = None
    return bool(int(1 if on is None else on))


def valence_of(emotion: str) -> str:
    e = str(emotion or "").strip().lower()
    return "negative" if e in _NEGATIVE else "positive" if e in _POSITIVE else "neutral"


def _connect() -> sqlite3.Connection:
    from eli.core.paths import user_db_path
    path = Path(user_db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        from eli.core.sqlite_util import apply_pragmas
        apply_pragmas(conn, db_path=str(path))
    except (ImportError, sqlite3.Error):
        log.debug("emotion_timeline: pragma setup skipped", exc_info=True)
    return conn


_SCHEMA = """
CREATE TABLE IF NOT EXISTS emotion_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    user_id TEXT DEFAULT '',
    session_id TEXT DEFAULT '',
    detected TEXT NOT NULL,
    expressed TEXT DEFAULT '',
    valence TEXT DEFAULT 'neutral',
    confidence REAL DEFAULT 0.0,
    source TEXT DEFAULT '',
    arousal REAL,
    user_text TEXT DEFAULT '',
    eli_prior_action TEXT DEFAULT ''
)
"""


def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(_SCHEMA)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_emotion_events_ts ON emotion_events(ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_emotion_events_user_ts ON emotion_events(user_id, ts)")


_last_turn = ""


def _turn() -> str:
    try:
        from eli.kernel import request_context
        return str(request_context.request_id_var.get() or "")
    except (ImportError, LookupError, AttributeError):
        return ""


def record(detected: str, expressed: str = "", confidence: float = 0.0, source: str = "", *, user_text: str = "",
           user_id: str = "", session_id: str = "", arousal=None, eli_prior_action: str = "") -> bool:
    """Keep one read, neutral and unsure ones too (a record of only the upset turns makes everyone look upset);
    one per turn. True when a row was written."""
    global _last_turn
    detected = str(detected or "").strip().lower()
    turn = _turn()
    if not enabled() or not detected or (turn and turn == _last_turn):
        return False
    try:
        conn = _connect()
        try:
            _ensure(conn)
            conn.execute(
                "INSERT INTO emotion_events (ts, user_id, session_id, detected, expressed, valence, confidence, source, "
                "arousal, user_text, eli_prior_action) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (time.time(), str(user_id or ""), str(session_id or ""), detected, str(expressed or ""),
                 valence_of(detected), float(confidence or 0.0), str(source or ""),
                 float(arousal) if arousal is not None else None, str(user_text or "")[:500],
                 str(eli_prior_action or "")[:200]))
            conn.commit()
        finally:
            conn.close()
    except (sqlite3.Error, OSError, ValueError, TypeError):
        log.debug("emotion_timeline: record failed", exc_info=True)
        return False
    _last_turn = turn
    return True


def recent(limit: int = 40, user_id: str = "", session_id: str = "") -> List[Dict[str, Any]]:
    """The newest reads first, of one user and one conversation when named. Looking makes no store: the world's thread asks this from the first event,
    and an empty file it left stood where ELI's memory was about to be made."""
    from eli.core.paths import user_db_path
    if not enabled() or not Path(user_db_path()).exists():
        return []
    sql, params = "SELECT * FROM emotion_events WHERE 1=1", []
    for column, value in (("user_id", user_id), ("session_id", session_id)):
        if value:
            sql += f" AND {column} = ?"
            params.append(str(value))
    try:
        conn = _connect()
        try:
            _ensure(conn)
            return [dict(r) for r in conn.execute(sql + " ORDER BY ts DESC, id DESC LIMIT ?",
                                                   params + [int(limit)]).fetchall()]
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        log.debug("emotion_timeline: recent failed", exc_info=True)
        return []


def _raised_path() -> Path:
    from eli.core.paths import get_paths
    base = Path(get_paths().artifacts_dir) / "runtime"
    base.mkdir(parents=True, exist_ok=True)
    return base / "emotion_checkin.json"


def _raised() -> Dict[str, Any]:
    try:
        return dict(json.loads(_raised_path().read_text(encoding="utf-8")) or {})
    except (OSError, ValueError, TypeError):
        return {}


def note_checkin(assessment: Dict[str, Any]) -> None:
    """The mood in `assessment` was raised: it is not raised again until it changes."""
    try:
        _raised_path().write_text(json.dumps({"ts": time.time(), "state": assessment.get("state", ""),
                                              "since": assessment.get("since", 0.0)}), encoding="utf-8")
    except OSError:
        log.debug("emotion_timeline: raised mood not kept", exc_info=True)


def assess(user_id: str = "", session_id: str = "") -> Dict[str, Any]:
    """The mood the reads add up to and whether to raise it now: state (negative, positive, neutral), the chance
    it is meant, the reads it has held over, when it set in and what ELI had just done and the user said then,
    whether it lies beyond their own usual range, and should_checkin with its reason. A mood is raised once."""
    out: Dict[str, Any] = {"state": "", "dominant": "", "run_length": 0, "confidence": 0.0, "since": 0.0,
                           "transition": {}, "trigger_action": "", "trigger_text": "", "unusual": False,
                           "should_checkin": False, "reason": ""}
    if not enabled():
        return {**out, "reason": "disabled"}
    from eli.cognition.affect_state import HOW_MANY_READS, estimate
    rows = recent(limit=HOW_MANY_READS, user_id=user_id)
    if not rows:
        return {**out, "reason": "no reads"}
    affect = estimate(user_id, rows=rows)
    run = [r for r in rows if float(r.get("confidence") or 0.0) > 0.0][:affect.run_length]
    counts: Dict[str, int] = {}
    for r in run:
        counts[r["detected"]] = counts.get(r["detected"], 0) + 1
    out.update(state=affect.label or "neutral", affect=affect.as_dict(), confidence=round(affect.confidence, 3),
               run_length=affect.run_length, dominant=max(counts, key=counts.get) if counts else "",
               unusual=affect.unusual, since=float(run[-1]["ts"]) if run else 0.0)
    if affect.transition and run:
        out.update(transition=dict(affect.transition), trigger_action=str(run[-1]["eli_prior_action"] or ""),
                   trigger_text=str(run[-1]["user_text"] or "")[:200])
    raised = _raised()
    if out["state"] == "neutral":
        out["reason"] = f"valence {affect.valence:+.2f} ± {affect.var_valence ** 0.5:.2f}: no mood stands out"
    elif raised.get("state") == out["state"] and float(raised.get("since") or -1.0) == out["since"]:
        out["reason"] = "already raised"
    else:
        out["should_checkin"] = True
        out["reason"] = (f"{out['state']} across {affect.run_length} reads, valence {affect.valence:+.2f} "
                         f"± {affect.var_valence ** 0.5:.2f}")
    return out


def facts(assessment: Dict[str, Any]) -> List[str]:
    """What the assessment shows, as sentences about the user for the model to reason from."""
    a = assessment
    out = [f"They have read as {a['dominant'] or a['state']} across the last {a['run_length']} exchanges."]
    if a.get("unusual"):
        out.append("That is beyond their own usual range.")
    if a.get("transition"):
        out.append(f"The shift was {a['transition']['from']} → {a['transition']['to']}.")
    if a.get("trigger_action"):
        out.append(f"It turned right after you ran {a['trigger_action']}.")
    if a.get("trigger_text"):
        out.append(f"They said: \"{a['trigger_text']}\"")
    return out


def evidence_block(user_id: str = "", session_id: str = "") -> str:
    """The mood for the prompt when it is worth raising, noted as raised; empty otherwise."""
    a = assess(user_id=user_id, session_id=session_id)
    if not a.get("should_checkin"):
        return ""
    note_checkin(a)
    return ("[Emotional state — measured, not inferred from this message alone: " + " ".join(facts(a))
            + " If it fits naturally, acknowledge it in your own words and offer something useful — checking whether "
              "something you did landed badly if they seem negative, or building on it if they seem positive. Judge for "
              "yourself whether raising it helps right now; if it would interrupt or feel intrusive, say nothing about "
              "it and just answer. Never quote these numbers or mention that you measured anything.]")


def trend_line(user_id: str = "", limit: int = 6, session_id: str = "") -> str:
    """This conversation's reads, oldest first, when they are not all neutral."""
    if not session_id:
        try:
            from eli.kernel.request_context import turn_session
            session_id = turn_session() or ""
        except (ImportError, LookupError):
            session_id = ""
    rows = recent(limit=limit, user_id=user_id, session_id=session_id)
    seq = [str(r["detected"]) for r in reversed(rows)]
    if len(seq) < 2 or set(seq) == {"neutral"}:
        return ""
    return f"[Recent emotional read of the user, oldest→newest: {' → '.join(seq)}.]"
