"""What ELI's other applications share with ELI: one database for each, beside ELI's own memory.

ELI VR shares by being ELI's body (eli/world/embodiment): where the person is and what happened
there. The other bundles are applications of their own (ELI Creation Station, ELI Legal, ELI
CAx, the ones to come). Each runs without ELI v3; when ELI v3 is on the machine, a bundle may give
ELI what ELI should know of the work done in it, so ELI knows it on every surface ("what did I
make yesterday?", "what is Northwind's brand voice?"). Nothing here is needed for a bundle to work.

    <ELI data>/bundles/<bundle id>/shared.sqlite3      one database for each bundle

A bundle's records are its own: listed, read and forgotten by bundle, never written into ELI's
own memory databases or another bundle's. ELI reads them for recall (the period log,
eli/memory/unified_retrieval) and, while the person talks to ELI from inside a bundle or about it,
for the prompt (context_block).

What each bundle may share is fixed here, by category, each with how long it is kept:

- **ELI Creation Station**: ``work`` (what was made, and the projects it was made for: two years)
  and ``preferences`` (a brand kit, a voice: until replaced or forgotten).
- **ELI Legal**: ``preferences`` only, the practitioner's own way of working, never matter, client
  or case data. ELI Legal stands on its own: its records stay in its own encrypted stores, kept
  for their legal periods (GDPR Art. 5(1)(b) purpose limitation and 5(1)(c) minimisation; the
  EU AI Act's Annex III 8(a) logs and ISO/IEC 42001's records stay with the system they record).
  A legal preference carries no paths and no references, and only the ones ELI Legal itself
  offers, with the person's consent.
- **ELI CAx**: ``work`` only: a study solved, with its headline results (pressure drop, flow,
  whether it converged) and the project and run it came from: two years. Never the model, its
  files or their paths.
- Any other bundle: nothing, until it is named here.

The person can forget any record, or all of a bundle's (forget), at any time.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional

DAY = 86400.0
TITLE_MAX = 200
TEXT_MAX = 2000

POLICY: Dict[str, tuple] = {
    "creation": ("ELI Creation Station", {"work": 730, "preferences": None}),
    "legal": ("ELI Legal", {"preferences": None}),
    "cax": ("ELI CAx", {"work": 730}),
}
REFERENCES = {"creation", "cax"}
SESSIONS = {"creation-station-": "creation", "eli-cax-": "cax"}

_lock = threading.Lock()


class Refused(PermissionError):
    """What a bundle may not share, and why."""


def folder() -> Path:
    from eli.core.paths import data_dir

    return data_dir() / "bundles"


def allowed(bundle: str) -> Dict[str, Optional[int]]:
    """The categories a bundle may share, each with the days it is kept (None: until replaced)."""
    return dict(POLICY.get(_id(bundle), ("", {}))[1])


def name_of(bundle: str) -> str:
    return POLICY.get(_id(bundle), (bundle,))[0]


def _id(bundle: str) -> str:
    return str(bundle or "").strip().lower()


def _db(bundle: str) -> sqlite3.Connection:
    where = folder() / _id(bundle)
    where.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(where, 0o700)
    except OSError:
        pass
    path = where / "shared.sqlite3"
    con = sqlite3.connect(str(path), timeout=10)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(
        "CREATE TABLE IF NOT EXISTS records (id INTEGER PRIMARY KEY, at REAL NOT NULL, category TEXT NOT NULL, "
        "kind TEXT NOT NULL, key TEXT, title TEXT NOT NULL, text TEXT NOT NULL, refs TEXT NOT NULL DEFAULT '{}', "
        "expires REAL)")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS records_key ON records(key) WHERE key IS NOT NULL")
    con.execute("CREATE INDEX IF NOT EXISTS records_at ON records(at)")
    con.execute("DELETE FROM records WHERE expires IS NOT NULL AND expires < ?", (time.time(),))
    return con


def share(bundle: str, category: str, title: str, text: str = "", *, kind: str = "event",
          refs: Optional[Dict[str, Any]] = None, key: Optional[str] = None, at: Optional[float] = None) -> int:
    """Keep one record of what ``bundle`` shares. With ``key`` it replaces the record with that key
    (a brand kit kept up to date); without, it is one more event. ``at``: when it was done, for what was made while ELI
    was closed; told twice, it is kept once. Returns the record's id."""
    bundle, category = _id(bundle), str(category or "").strip().lower()
    policy = allowed(bundle)
    if not policy:
        raise Refused(f"{bundle or 'that application'} shares nothing with ELI")
    if category not in policy:
        raise Refused(f"{name_of(bundle)} may share only {', '.join(policy)} with ELI, not {category!r}")
    refs = dict(refs or {})
    if refs and bundle not in REFERENCES:
        raise Refused(f"{name_of(bundle)} shares no references (paths, ids) with ELI")
    title = " ".join(str(title or "").split())[:TITLE_MAX]
    if not title:
        raise ValueError("a record needs a title")
    text = str(text or "").strip()[:TEXT_MAX]
    when = min(float(at), time.time()) if at is not None else time.time()
    days = policy[category]
    expires = when + days * DAY if days else None
    with _lock, closing(_db(bundle)) as con, con:
        if key:
            con.execute("DELETE FROM records WHERE key = ?", (str(key)[:120],))
        elif at is not None:
            known = con.execute("SELECT id FROM records WHERE at = ? AND title = ? AND text = ? AND key IS NULL",
                                (when, title, text)).fetchone()
            if known:
                return int(known[0])
        cur = con.execute(
            "INSERT INTO records (at, category, kind, key, title, text, refs, expires) VALUES (?,?,?,?,?,?,?,?)",
            (when, category, str(kind or "event")[:40], str(key)[:120] if key else None, title, text,
             json.dumps(refs, ensure_ascii=False)[:4000], expires))
        return int(cur.lastrowid or 0)


def _row(bundle: str, r: sqlite3.Row) -> Dict[str, Any]:
    try:
        refs = json.loads(r["refs"] or "{}")
    except ValueError:
        refs = {}
    return {"id": r["id"], "bundle": bundle, "bundle_name": name_of(bundle), "at": r["at"], "category": r["category"],
            "kind": r["kind"], "key": r["key"], "title": r["title"], "text": r["text"], "refs": refs,
            "expires": r["expires"]}


def records(bundle: str, *, since: float = 0.0, until: Optional[float] = None, category: str = "",
            limit: int = 200) -> List[Dict[str, Any]]:
    """A bundle's records, newest first."""
    bundle = _id(bundle)
    if bundle not in POLICY or not (folder() / bundle / "shared.sqlite3").is_file():
        return []
    sql = "SELECT * FROM records WHERE at >= ? AND at <= ?"
    args: list = [float(since), float(until if until is not None else time.time() + DAY)]
    if category:
        sql += " AND category = ?"
        args.append(category)
    sql += " ORDER BY at DESC LIMIT ?"
    args.append(max(1, min(int(limit), 1000)))
    with _lock, closing(_db(bundle)) as con:
        return [_row(bundle, r) for r in con.execute(sql, args)]


def between(since: float, until: float) -> List[Dict[str, Any]]:
    """Every bundle's events in a period, oldest first (for the period log)."""
    found: List[Dict[str, Any]] = []
    for bundle in POLICY:
        found += [r for r in records(bundle, since=since, until=until, limit=500) if not r["key"]]
    return sorted(found, key=lambda r: r["at"])


def forget(bundle: str, record_id: Optional[int] = None) -> int:
    """Forget one record, or everything a bundle shared. Returns how many records went."""
    bundle = _id(bundle)
    path = folder() / bundle / "shared.sqlite3"
    if bundle not in POLICY or not path.is_file():
        return 0
    with _lock, closing(_db(bundle)) as con, con:
        if record_id is not None:
            return con.execute("DELETE FROM records WHERE id = ?", (int(record_id),)).rowcount
        gone = con.execute("SELECT COUNT(*) FROM records").fetchone()[0]
        con.execute("DELETE FROM records")
    with _lock, closing(sqlite3.connect(str(path))) as con:
        con.execute("VACUUM")
    return int(gone)


def bundle_of_session(session_id: Any) -> str:
    session = str(session_id or "")
    return next((b for prefix, b in SESSIONS.items() if session.startswith(prefix)), "")


def context_block(user_input: str = "", session_id: Any = None, *, max_chars: int = 900) -> str:
    """For the prompt: what a bundle keeps and last made, while the person talks to ELI from inside
    that bundle or names it. "" otherwise (and always for a bundle that shared nothing)."""
    said = str(user_input or "").lower()
    wanted = [b for b in POLICY if b == bundle_of_session(session_id) or name_of(b).lower() in said
              or name_of(b).lower().replace("eli ", "") in said]
    blocks = []
    for bundle in wanted:
        kept = [r for r in records(bundle, limit=60) if r["key"]][:6]
        made = [r for r in records(bundle, category="work", limit=40) if not r["key"]][:6]
        if not kept and not made:
            continue
        lines = [f"  {r['title']}: {r['text'][:160]}" if r["text"] else f"  {r['title']}" for r in kept]
        if made:
            lines.append("  Made lately: " + "; ".join(
                f"{time.strftime('%a %d %b', time.localtime(r['at']))} {r['title']}" for r in made))
        blocks.append(f"[FROM {name_of(bundle).upper()}: what the person keeps and made there; shared by it with "
                      f"their consent]\n" + "\n".join(lines))
    text = "\n".join(blocks)
    return text[:max_chars]
