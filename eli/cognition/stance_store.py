"""Persistence for beliefs — ELI's own positions, and the record of revisions.

`eli.cognition.belief` decides; this remembers.

**Stances.** What ELI holds, as distinct from what it knows about the user, kept beyond the session
that formed it, so ELI can reopen a subject and never contradict itself unknowingly.

**Revisions.** An append-only record of what was superseded and why. `_supersede_single_valued`
deletes the row it replaces (so its consumers need no 'superseded' filter); recording the revision
separately lets ELI still say what it held before and when it was corrected.
"""
from __future__ import annotations

import re
import sqlite3
import time
from typing import Any, Dict, List, Optional

from eli.cognition.belief import Belief
from eli.utils.log import get_logger
from eli.utils.sqlite_meta import table_exists

log = get_logger(__name__)


def ensure_tables(cur: sqlite3.Cursor) -> None:
    """Create the belief tables and add the columns weighting needs.

    `user_patterns` has no corroboration column, so until now there was nothing
    to weigh a claim WITH — every row looked equally supported regardless of
    whether it had been said once or twenty times. The ALTERs are additive and
    each is tried separately, so an older database upgrades in place and a
    column that already exists is not an error.
    """
    cur.execute("""
        CREATE TABLE IF NOT EXISTS eli_stances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            position TEXT NOT NULL,
            provenance TEXT DEFAULT 'inferred',
            corroboration INTEGER DEFAULT 1,
            confidence REAL DEFAULT 0.8,
            first_held REAL,
            last_held REAL,
            superseded_by TEXT,
            revised_at REAL,
            revision_reason TEXT
        )""")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_stances_topic ON eli_stances(lower(topic))")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS belief_revisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT,
            topic TEXT,
            old_value TEXT,
            new_value TEXT,
            reason TEXT,
            standing_weight REAL,
            challenger_weight REAL,
            ts REAL,
            user_id TEXT
        )""")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_revisions_topic ON belief_revisions(lower(topic))")
    if table_exists(cur, "user_patterns"):
        from eli.memory.memory import ensure_user_patterns
        ensure_user_patterns(cur)
    for stmt in (
        "ALTER TABLE eli_stances ADD COLUMN claim_id INTEGER",
        "ALTER TABLE eli_stances ADD COLUMN valence INTEGER",
        "ALTER TABLE belief_revisions ADD COLUMN user_id TEXT",
    ):
        try:
            cur.execute(stmt)
        except Exception:
            pass
    try:
        cur.execute("ALTER TABLE eli_stances ADD COLUMN judged REAL")
    except Exception:
        pass
    _ensure_words(cur)


def _link_stance_to_claim(cur: sqlite3.Cursor, topic_n: str, position: str,
                         provenance: str, now: float) -> None:
    """Give the CURRENT row for this topic a real entry in the bitemporal
    claims spine (eli.memory.claims) — one fact, one revision history, one
    provenance graph, extended from user facts to ELI's own stances. Topic
    and position are already relation/value-shaped, so this is a direct
    claims.record(), not text re-extraction.

    Best-effort: must never break the stance write it rides alongside.
    """
    try:
        from eli.memory import claims as _claims
        claim_id = _claims.record(
            cur, topic_n, position, subject=_claims.SUBJECT_ELI, single_valued=True, origin=provenance, now=now)
        if claim_id is not None:
            cur.execute(
                "UPDATE eli_stances SET claim_id = ? "
                " WHERE lower(topic) = ? AND superseded_by IS NULL",
                (claim_id, topic_n),
            )
    except Exception:
        log.debug("could not link stance to a claim", exc_info=True)


def _norm(topic: str) -> str:
    return re.sub(r"\s+", " ", str(topic or "").strip().lower())[:200]


TOPIC_MATCH = 0.6

POSITION_MATCH = 0.75


def _same_position(a: str, b: str) -> bool:
    """Whether two statements are the same position, allowing for rewording."""
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return True
    neg = re.compile(r"\b(?:not|never|no|cannot|can't|don't|isn't|aren't)\b")
    if bool(neg.search(na)) != bool(neg.search(nb)):
        return False
    return _overlap(na, nb) >= POSITION_MATCH


def _overlap(a: str, b: str) -> float:
    """Containment, not Jaccard: a short follow-up ('alive, own decisions')
    revisits a long opening turn, and Jaccard would score that pairing low for
    no reason other than length."""
    sa, sb = set(a.split()), set(b.split())
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / min(len(sa), len(sb))


def _ensure_words(cur: sqlite3.Cursor) -> None:
    """The index of the words of every topic held, so finding a topic reads only the topics that share
    a word with it. Made with the stance tables (ensure_tables) and when a stance is looked up, and filled
    once from the stances held before it existed."""
    cur.execute("CREATE TABLE IF NOT EXISTS eli_stance_words (word TEXT NOT NULL, topic TEXT NOT NULL, "
                "PRIMARY KEY (word, topic))")
    if cur.execute("SELECT 1 FROM eli_stance_words LIMIT 1").fetchone():
        return
    for (topic,) in cur.execute("SELECT DISTINCT lower(topic) FROM eli_stances").fetchall():
        _index_topic(cur, topic)


def _index_topic(cur: sqlite3.Cursor, topic: str) -> None:
    t = _norm(topic)
    cur.executemany("INSERT OR IGNORE INTO eli_stance_words (word, topic) VALUES (?, ?)",
                    [(w, t) for w in set(t.split()) if w])


def _find_topic(cur: sqlite3.Cursor, topic: str) -> Optional[str]:
    """The stored topic key this one is about, if any: among the held topics that share a word with
    it (the word index), the one sharing the most."""
    t = _norm(topic)
    if not t:
        return None
    _ensure_words(cur)
    words = sorted(set(t.split()))
    rows = cur.execute(
        "SELECT DISTINCT w.topic FROM eli_stance_words w WHERE w.word IN (%s) AND EXISTS ("
        "SELECT 1 FROM eli_stances s WHERE lower(s.topic) = w.topic AND s.superseded_by IS NULL)"
        % ",".join("?" * len(words)), words).fetchall()
    best, score = None, 0.0
    for (candidate,) in rows:
        o = _overlap(t, candidate or "")
        if o > score:
            best, score = candidate, o
    return best if score >= TOPIC_MATCH else None


def get_stance(cur: sqlite3.Cursor, topic: str, *, judged: bool = False) -> Optional[Belief]:
    """The position ELI currently holds on a topic, if any; with `judged`, not one its model found is no position
    (set_valence None)."""
    key = _find_topic(cur, topic) or _norm(topic)
    row = cur.execute(
        "SELECT position, provenance, corroboration, confidence, first_held, last_held, superseded_by, revised_at, "
        "revision_reason FROM eli_stances WHERE lower(topic) = ? AND superseded_by IS NULL"
        + (f" AND NOT ({NOT_A_POSITION})" if judged else "") + " ORDER BY COALESCE(last_held, 0) DESC LIMIT 1",
        (key,),
    ).fetchone()
    if not row:
        return None
    now = time.time()
    return Belief(
        statement=row[0], provenance=row[1] or "inferred",
        corroboration=int(row[2] or 1), confidence=float(row[3] or 0.8),
        first_seen=float(row[4] or now), last_seen=float(row[5] or now),
        superseded_by=row[6], revised_at=row[7], revision_reason=row[8] or "",
    )


def record_stance(cur: sqlite3.Cursor, topic: str, position: str,
                  provenance: str = "inferred", now: Optional[float] = None) -> bool:
    """Hold a position, or reinforce it if it is the one already held.

    Arguing the same line again strengthens it — which is what makes a stance
    defended over an hour weigh more than one asserted once in passing.
    """
    topic_n, position = _norm(topic), str(position or "").strip()
    if not topic_n or not position:
        return False
    now = float(now or time.time())
    topic_n = _find_topic(cur, topic_n) or topic_n
    existing = cur.execute(
        "SELECT id, position, corroboration FROM eli_stances "
        " WHERE lower(topic) = ? AND superseded_by IS NULL LIMIT 1",
        (topic_n,),
    ).fetchone()
    if existing and _same_position(str(existing[1]), position):
        cur.execute(
            "UPDATE eli_stances SET corroboration = ?, last_held = ?, "
            "       confidence = MIN(1.0, COALESCE(confidence, 0.8) + 0.03) "
            " WHERE id = ?",
            (int(existing[2] or 1) + 1, now, existing[0]),
        )
        _link_stance_to_claim(cur, topic_n, position, provenance, now)
        return True
    if existing:
        return False
    cur.execute(
        "INSERT INTO eli_stances (topic, position, provenance, corroboration, "
        "                         confidence, first_held, last_held) "
        "VALUES (?, ?, ?, 1, 0.8, ?, ?)",
        (topic_n, position, provenance, now, now),
    )
    _index_topic(cur, topic_n)
    _link_stance_to_claim(cur, topic_n, position, provenance, now)
    return True


def revise_stance(cur: sqlite3.Cursor, topic: str, new_position: str,
                  reason: str = "", now: Optional[float] = None, provenance: str = "user_explicit") -> bool:
    """Change position, keeping the old one and why it was abandoned. `provenance` is how the new
    position came about: the user's correction (the default), or ELI's own argued change ("observed")."""
    topic_n = _norm(topic)
    now = float(now or time.time())
    topic_n = _find_topic(cur, topic_n) or topic_n
    row = cur.execute(
        "SELECT id, position FROM eli_stances "
        " WHERE lower(topic) = ? AND superseded_by IS NULL LIMIT 1",
        (topic_n,),
    ).fetchone()
    if row:
        cur.execute(
            "UPDATE eli_stances SET superseded_by = ?, revised_at = ?, "
            "       revision_reason = ? WHERE id = ?",
            (new_position, now, reason or "Outweighed by better evidence.", row[0]),
        )
        record_revision(cur, "stance", topic_n, row[1], new_position, reason, now=now)
    cur.execute(
        "INSERT INTO eli_stances (topic, position, provenance, corroboration, "
        "                         confidence, first_held, last_held) "
        "VALUES (?, ?, ?, 1, 0.8, ?, ?)",
        (topic_n, str(new_position).strip(), provenance, now, now),
    )
    _index_topic(cur, topic_n)
    _link_stance_to_claim(cur, topic_n, str(new_position).strip(), provenance, now)
    return True


def stance_history(cur: sqlite3.Cursor, topic: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Every position ELI has held on a topic, newest first."""
    rows = cur.execute(
        "SELECT position, first_held, last_held, superseded_by, revised_at, "
        "       revision_reason FROM eli_stances "
        " WHERE lower(topic) = ? ORDER BY COALESCE(first_held, 0) DESC LIMIT ?",
        (_norm(topic), int(limit)),
    ).fetchall()
    return [{
        "position": r[0], "first_held": r[1], "last_held": r[2],
        "superseded_by": r[3], "revised_at": r[4], "revision_reason": r[5] or "",
        "current": r[3] is None,
    } for r in rows]


VALENCES = (-1, 0, 1)
NOT_A_POSITION = "judged IS NOT NULL AND valence IS NULL"


def listed(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    """Every position ELI has held, newest first: id, topic, position, how it came (provenance), how
    often it was argued (corroboration), confidence, first and last held, its valence and when its model
    judged it (None until then), and, for one given up, what replaced it, when and why. The revisions of
    each topic are revisions_for's."""
    ensure_tables(cur)
    rows = cur.execute(
        "SELECT id, topic, position, provenance, corroboration, confidence, first_held, last_held, "
        "       superseded_by, revised_at, revision_reason, valence, judged FROM eli_stances "
        " ORDER BY COALESCE(last_held, first_held, 0) DESC, id DESC").fetchall()
    names = ("id", "topic", "position", "provenance", "corroboration", "confidence", "first_held", "last_held",
             "superseded_by", "revised_at", "revision_reason", "valence", "judged")
    return [dict(zip(names, r), current=r[8] is None) for r in rows]


def set_valence(cur: sqlite3.Cursor, stance_id: int, valence: Optional[int]) -> bool:
    """ELI's model judged a held position a liking (1), a disliking (-1) or neither (0), or found it is no position
    at all (None: it reports what ELI did, can or cannot do, or sees), which keeps the row and hides it from replies,
    the persona and the books. False for any other valence or a stance that is not there."""
    if valence is not None and valence not in VALENCES:
        return False
    ensure_tables(cur)
    cur.execute("UPDATE eli_stances SET valence = ?, judged = ? WHERE id = ?",
                (None if valence is None else int(valence), time.time(), int(stance_id)))
    return cur.rowcount > 0


def activation(row: Dict[str, Any], now: Optional[float] = None) -> float:
    """How readily a held position comes to mind: the ACT-R base-level activation of its arguings, as many as
    its corroboration, from first_held to last_held (eli/memory/policy.base_activation)."""
    from eli.memory.policy import DAY, base_activation
    now = float(now or time.time())
    first = float(row.get("first_held") or now)
    last = float(row.get("last_held") or first)
    return base_activation(int(row.get("corroboration") or 1), (now - first) / DAY, [(now - last) / DAY])


def compact_revisions(cur: sqlite3.Cursor) -> int:
    """Drop repeats of an identical revision, keeping the first. Returns rows removed."""
    ensure_tables(cur)
    cur.execute("DELETE FROM belief_revisions WHERE id NOT IN "
                "(SELECT MIN(id) FROM belief_revisions GROUP BY kind, topic, old_value, new_value, COALESCE(user_id, ''))")
    return cur.rowcount


def record_revision(cur: sqlite3.Cursor, kind: str, topic: str, old_value: str,
                    new_value: str, reason: str = "",
                    standing_weight: float = 0.0, challenger_weight: float = 0.0,
                    now: Optional[float] = None, user_id: str = "") -> None:
    """Append what changed, for whose fact it was (`user_id`, the profile's owner key: '' for the owner and for
    ELI's own stances). A revision already on record (same person, topic, old and new value) is not repeated."""
    who = str(user_id or "")
    try:
        if cur.execute(
            "SELECT 1 FROM belief_revisions WHERE kind = ? AND topic = ? AND old_value = ? AND new_value = ? "
            "AND COALESCE(user_id, '') = ? LIMIT 1",
            (kind, _norm(topic), str(old_value or "")[:900], str(new_value or "")[:900], who),
        ).fetchone():
            return
        cur.execute(
            "INSERT INTO belief_revisions (kind, topic, old_value, new_value, "
            "  reason, standing_weight, challenger_weight, ts, user_id) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (kind, _norm(topic), str(old_value or "")[:900], str(new_value or "")[:900],
             str(reason or "")[:500], float(standing_weight), float(challenger_weight),
             float(now or time.time()), who or None),
        )
    except Exception:
        log.debug("could not record belief revision", exc_info=True)


def revisions_for(cur: sqlite3.Cursor, topic: str, limit: int = 10, user_id: str = "") -> List[Dict[str, Any]]:
    """The revisions on `topic` of one person's facts (`user_id`, as record_revision keeps it), the newest first."""
    rows = cur.execute(
        "SELECT kind, old_value, new_value, reason, ts FROM belief_revisions "
        " WHERE lower(topic) = ? AND COALESCE(user_id, '') = ? ORDER BY COALESCE(ts, 0) DESC LIMIT ?",
        (_norm(topic), str(user_id or ""), int(limit)),
    ).fetchall()
    return [{"kind": r[0], "old": r[1], "new": r[2], "reason": r[3], "ts": r[4]}
            for r in rows]


__all__ = [
    "NOT_A_POSITION", "VALENCES", "activation", "ensure_tables", "get_stance", "listed", "record_stance", "revise_stance", "set_valence",
    "stance_history", "record_revision", "revisions_for",
]
