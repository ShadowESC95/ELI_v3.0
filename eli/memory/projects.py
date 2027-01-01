"""The person's projects and the work in them: one list, kept in ELI's own memory database.

A project is one the person made in ELI (Labs: Workspaces and Notebook), or one named by work an add-on told ELI of
(eli/bundles/shared_memory, its `project`). What belongs to one (add-on work, tasks, memories) is read where it is kept,
never copied. `work_hits` is the search over all of it for a question, in the form memories are ranked in
(eli/memory/retrieval.py).
"""
from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import replace
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

_LISTS = ("paths", "commands")
_WORDS = ("description", "notes", "memory_tag")
_BROUGHT_OVER = "projects_from_labs"


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS projects (name TEXT NOT NULL, user_id TEXT NOT NULL DEFAULT '', "
                 "description TEXT DEFAULT '', notes TEXT DEFAULT '', paths TEXT DEFAULT '[]', commands TEXT DEFAULT '[]', "
                 "memory_tag TEXT DEFAULT '', last_state TEXT DEFAULT '{}', created_at REAL, updated_at REAL, "
                 "PRIMARY KEY (name, user_id))")


def tag_of(name: str) -> str:
    return f"project.{str(name).strip().lower().replace(' ', '_')}"


def _connect(db_path: Any = None) -> sqlite3.Connection:
    from eli.core.paths import user_db_path
    path = Path(db_path or user_db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    ensure_schema(conn)
    return conn


def _who(user_id: Optional[str]) -> str:
    from eli.memory.policy import owner_key
    return owner_key(user_id)


def _write(conn: sqlite3.Connection, who: str, name: str, fields: Dict[str, Any]) -> None:
    now = time.time()
    conn.execute("INSERT OR IGNORE INTO projects (name, user_id, memory_tag, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                 (name, who, tag_of(name), now, now))
    given = {k: str(fields[k] or "") for k in _WORDS if k in fields}
    given.update({k: json.dumps([str(x) for x in fields[k] or []]) for k in _LISTS if k in fields})
    if "last_state" in fields:
        given["last_state"] = json.dumps(fields["last_state"] or {})
    if given:
        conn.execute(f"UPDATE projects SET {', '.join(f'{k} = ?' for k in given)}, updated_at = ? WHERE name = ? AND user_id = ?",
                     (*given.values(), now, name, who))


def _bring_over(conn: sqlite3.Connection) -> None:
    """The two lists Labs kept in files of their own, once. The files stay for an older ELI."""
    conn.execute("CREATE TABLE IF NOT EXISTS memory_meta (key TEXT PRIMARY KEY, value TEXT, updated_at REAL)")
    if conn.execute("SELECT 1 FROM memory_meta WHERE key = ?", (_BROUGHT_OVER,)).fetchone():
        return
    from eli.core.paths import adopt_legacy_file, data_dir
    from eli.utils.jsonio import read_json_dict
    labs = data_dir() / "labs"
    for name, kept in read_json_dict(adopt_legacy_file(labs / "labs_workspaces.json", "~/.eli/labs_workspaces.json")).items():
        if str(name).strip() and isinstance(kept, dict):
            _write(conn, "", str(name).strip(), kept)
    for name, notes in read_json_dict(adopt_legacy_file(labs / "labs_notebook.json", "~/.eli/labs_notebook.json")).items():
        name = str(name).strip()
        if not name:
            continue
        had = conn.execute("SELECT notes FROM projects WHERE name = ? AND user_id = ''", (name,)).fetchone()
        both = [t for t in ((had["notes"] if had else ""), str(notes or "")) if t.strip()]
        _write(conn, "", name, {"notes": "\n\n".join(dict.fromkeys(both))})
    conn.execute("INSERT INTO memory_meta (key, value, updated_at) VALUES (?, '1', ?)", (_BROUGHT_OVER, time.time()))


def kept(*, user_id: Optional[str] = None, db_path: Any = None) -> Dict[str, Dict[str, Any]]:
    """The projects made in ELI, by name."""
    with closing(_connect(db_path)) as conn, conn:
        _bring_over(conn)
        out = {}
        for r in conn.execute("SELECT * FROM projects WHERE user_id = ? ORDER BY name COLLATE NOCASE", (_who(user_id),)):
            row = dict(r)
            row.update({k: json.loads(row[k] or "[]") for k in _LISTS}, last_state=json.loads(row["last_state"] or "{}"))
            out[row["name"]] = row
        return out


def keep(name: str, *, user_id: Optional[str] = None, db_path: Any = None, **fields: Any) -> None:
    """Make a project, or change what is given of one."""
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("a project needs a name")
    with closing(_connect(db_path)) as conn, conn:
        _bring_over(conn)
        _write(conn, _who(user_id), name, fields)


def drop(name: str, *, user_id: Optional[str] = None, db_path: Any = None) -> bool:
    """Take a project off the list. Its files, memories and tasks stay."""
    with closing(_connect(db_path)) as conn, conn:
        _bring_over(conn)
        return conn.execute("DELETE FROM projects WHERE name = ? AND user_id = ?", (name, _who(user_id))).rowcount > 0


def _add_on_work() -> List[Dict[str, Any]]:
    """What the add-ons told of work done in them. One that shares no work (ELI Legal) is not read here."""
    from eli.bundles import shared_memory
    return [r for bundle, (_title, may) in shared_memory.POLICY.items() if "work" in may
            for r in shared_memory.records(bundle, limit=1000)]


def _project_of(record: Dict[str, Any]) -> str:
    return " ".join(str(record["refs"].get("project") or "").split())


def every(*, user_id: Optional[str] = None, db_path: Any = None,
          work: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    """Every project, each with the add-on work done in it (`work`, newest first); one only an add-on names is
    there too, with that add-on's name as `from`."""
    out = {name: dict(p, work=[]) for name, p in kept(user_id=user_id, db_path=db_path).items()}
    if _who(user_id):
        return out
    by_name = {name.casefold(): name for name in out}
    for record in _add_on_work() if work is None else work:
        said = _project_of(record)
        if not said:
            continue
        name = by_name.setdefault(said.casefold(), said)
        out.setdefault(name, {"name": name, "from": record["bundle_name"], "description": "", "notes": "", "paths": [],
                              "commands": [], "work": []})["work"].append(record)
    return out


def _day(when: float) -> str:
    return time.strftime("%d %B %Y", time.localtime(when)).lstrip("0")


def _said_of_work(record: Dict[str, Any]) -> str:
    where = f" for the project {_project_of(record)}" if _project_of(record) else ""
    return f"{record['bundle_name']}, {_day(record['at'])}{where}: {record['title']}" + (f". {record['text']}" if record["text"] else "")


def _said_of_project(p: Dict[str, Any]) -> str:
    bits = [str(p.get("description") or "").strip(), str(p.get("notes") or "").strip()]
    if p["paths"]:
        bits.append("files: " + ", ".join(p["paths"]))
    if p["work"]:
        bits.append(f"{len(p['work'])} {'piece' if len(p['work']) == 1 else 'pieces'} of work in {', '.join(sorted({r['bundle_name'] for r in p['work']}))}, the last "
                    f"{p['work'][0]['title']} ({_day(p['work'][0]['at'])})")
    return f"Project {p['name']}" + (": " + ". ".join(b.rstrip(".") for b in bits if b) if any(bits) else "")


def _fits(asked: set, text: str, name: str, question: bool) -> bool:
    """Whether something is about what was said: the message names it, or it holds half of a question (more of anything else:
    "write a poem about spring" is not about a spring poster)."""
    from eli.cognition.reranker import held_share
    from eli.cognition.scoring import tokenize
    named = set(tokenize(name))
    shares = [held_share(asked, tokenize(text))] + ([held_share(named, asked)] if len(named) > 1 else [])
    return any(s > 0.5 or question and s == 0.5 for s in shares) or bool(named) and named <= asked


def work_hits(query: str, *, user_id: Optional[str] = None, limit: int = 8, db_path: Any = None) -> List[Dict[str, Any]]:
    """The projects, add-on work and tasks a question is about. A member of the house is shown only their own projects."""
    from eli.cognition.scoring import tokenize
    from eli.memory import policy
    from eli.memory.salience import is_question
    asked, question = set(tokenize(query)), is_question(query)
    if not asked:
        return []
    found = []
    work = [] if _who(user_id) else _add_on_work()
    for p in every(user_id=user_id, db_path=db_path, work=work).values():
        when = max([float(p.get("updated_at") or 0.0), *(r["at"] for r in p["work"])])
        found.append((f"project:{p['name']}", "project", p["name"], _said_of_project(p), when))
    found += [(f"{r['bundle']}:{r['id']}", r["bundle_name"], r["title"], _said_of_work(r), r["at"]) for r in work]
    if not _who(user_id):
        from eli.planning.goal_store import load_goals, task_brief_for, tasks_in_mind
        shown = {g.goal_id for g in tasks_in_mind()}
        for g in load_goals():
            if "task" in g.tags and g.goal_id not in shown:
                over = g.status == "done"
                # finished, its steps and questions are behind it: "done: first coat" beside it read as one coat of two
                told = replace(g, metadata={k: v for k, v in g.metadata.items() if k not in ("steps_done", "open_questions")}) if over else g
                said = task_brief_for(told).strip()
                if g.status != "active":
                    said = said.replace("Unfinished task:", f"{'Finished' if over else g.status.capitalize()} task, {_day(g.updated_at)}:", 1)
                found.append((f"task:{g.goal_id}", "task", g.title, said, g.updated_at))
    now = time.time()
    hits = []
    for id_, kind, name, text, when in found:
        if not _fits(asked, text, name, question):
            continue
        age = max(0.0, (now - when) / policy.DAY)
        hits.append({"id": id_, "text": text, "content": text, "source": kind, "kind": "work", "timestamp": when, "event_ts": when,
                     "accessibility": policy.retrievable([policy.base_activation(1, age, [age])])[0],
                     "origin": policy.ORIGIN_TOOL, "verification_status": "verified"})
    from eli.cognition.reranker import relevance
    return sorted(hits, key=lambda h: relevance(h, asked), reverse=True)[:max(0, int(limit))]


__all__ = ["drop", "ensure_schema", "every", "keep", "kept", "tag_of", "work_hits"]
