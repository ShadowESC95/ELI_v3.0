"""What ELI knows of its own body: its code, down to each function and what it uses (source.py), and the machine it lives on,
down to each part, program and service (machine.py). Both are kept in body.sqlite3, looked at again as they change, so ELI can
say what is new or gone in either and since when."""
from __future__ import annotations

import sqlite3
import time
from typing import List

from eli.utils.log import get_logger

log = get_logger(__name__)


def connect() -> sqlite3.Connection:
    from eli.core.paths import db_dir
    db_dir().mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_dir() / "body.sqlite3"), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, mtime INTEGER, hash TEXT, since REAL, lines INTEGER, about TEXT);
        CREATE TABLE IF NOT EXISTS parts(path TEXT, name TEXT, line INTEGER, end INTEGER, about TEXT, PRIMARY KEY(path, name));
        CREATE INDEX IF NOT EXISTS parts_name ON parts(name);
        CREATE TABLE IF NOT EXISTS links(path TEXT, part TEXT, to_path TEXT, to_part TEXT,
            PRIMARY KEY(path, part, to_path, to_part)) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS links_to ON links(to_path, to_part);
        CREATE TABLE IF NOT EXISTS texts(hash TEXT PRIMARY KEY, source BLOB);
        CREATE TABLE IF NOT EXISTS releases(version TEXT, seen REAL, path TEXT, hash TEXT, PRIMARY KEY(version, path));
        CREATE TABLE IF NOT EXISTS things(kind TEXT, name TEXT, detail TEXT, first_seen REAL, last_seen REAL, gone REAL,
            PRIMARY KEY(kind, name));
        CREATE TABLE IF NOT EXISTS looks(kinds TEXT PRIMARY KEY, at REAL);
    """)
    return con


def woke() -> float:
    """When ELI last looked itself over, 0.0 when it never did; asked as it starts, that is when it was last awake."""
    with connect() as con:
        return (con.execute("SELECT at FROM looks WHERE kinds='body'").fetchone() or [0.0])[0]


def look() -> str:
    """Look over the code and the machine; what is new or gone in either since the last look, in words ("" when nothing is)."""
    from eli.body import machine, source
    before = woke()
    source.Source().look()
    machine.look()
    with connect() as con:
        con.execute("INSERT OR REPLACE INTO looks VALUES('body', ?)", (time.time(),))
    return news(before)


def news(since: float) -> str:
    """What has changed in ELI's body since then, in a line: files of its code, parts of the machine, programs. A system upgrade
    can change hundreds at once: each kind has an equal part of a reply's share, and the rest are counted."""
    from collections import Counter

    from eli.body import machine, source
    from eli.cognition.context_budget import reply_share
    if not since:
        return ""
    room = reply_share() // len(machine.KINDS)

    def some(names: List[str]) -> str:
        shown = len(names)
        while room and shown > 1 and len(", ".join(names[:shown])) > room:
            shown -= 1
        return ", ".join(names[:shown]) + (f" and {len(names) - shown} more" if shown < len(names) else "")
    said: List[str] = []
    with connect() as con:
        files = [r[0] for r in con.execute("SELECT path FROM files WHERE since > ?", (since,))]
    if files:
        where = Counter(source.region(f) for f in files).most_common()
        said.append(f"my code: {len(files)} file{'s' if len(files) != 1 else ''} changed ({', '.join(f'{at} {n}' for at, n in where)})")
    for how, things in zip(("new on this machine", "gone from this machine"), machine.since(since)):
        by: dict = {}
        for t in things:
            if t.kind not in machine.RUNNING:
                by.setdefault(t.kind, []).append(t.name)
        if by:
            said.append(f"{how}: " + "; ".join(f"{kind} {some(names)}" for kind, names in by.items()))
    return ". ".join(said)
