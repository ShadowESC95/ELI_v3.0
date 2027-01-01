"""What ELI knows, for the person to see, put right and take away: one list over every store, each read and changed through the
module that keeps it. Nothing is copied here."""
from __future__ import annotations

import time
from contextlib import closing
from typing import Any, Callable, Dict, List

from eli.utils.log import get_logger

log = get_logger(__name__)

Item = Dict[str, Any]


def _memory() -> Any:
    from eli.memory import get_memory
    return get_memory()


def _day(when: Any) -> str:
    return time.strftime("%d %B %Y", time.localtime(float(when))).lstrip("0") if when else ""


def _conn(mem: Any) -> Any:
    return closing(mem._get_connection())


def _facts() -> List[Item]:
    from eli.memory import claims
    from eli.memory.policy import owner_key
    subject = claims.user_subject(owner_key())
    with _conn(_memory()) as conn:
        standing = claims.current(conn, subject) + [c for c in claims.valid_during(conn, 0, time.time() + 1, subject)
                                                    if c["status"] == "disputed"]
    return [{"id": c["id"], "title": f"{str(c['relation']).replace('_', ' ')}: {c['value']}", "value": c["value"],
             "detail": f"{claims.basis(c)}; learned {_day(c['recorded_at'])}" + ("; something said since goes against it"
                                                                                 if c["contested"] or c["status"] == "disputed" else ""),
             "when": c["recorded_at"], "can": ("correct", "forget"), "_claim": c} for c in standing]


def _memories() -> List[Item]:
    from eli.memory.policy import ORIGIN_ELI, ORIGIN_USER, rows_of
    from eli.utils.sqlite_meta import table_columns
    with _conn(_memory()) as conn:
        whose = rows_of(table_columns(conn, "memories"))
        if whose is None:
            return []
        rows = conn.execute(f"SELECT id, COALESCE(text, content, ''), COALESCE(timestamp, ts, 0), origin FROM memories "
                            f"WHERE {whose[0]} AND origin IN (?, ?) ORDER BY 3 DESC",
                            (*whose[1], ORIGIN_USER, ORIGIN_ELI)).fetchall()
    return [{"id": r[0], "title": str(r[1]), "value": str(r[1]), "when": r[2], "can": ("correct", "forget"),
             "detail": f"{'you said so' if r[3] == ORIGIN_USER else 'ELI worked it out'}, {_day(r[2])}"} for r in rows]


def _projects() -> List[Item]:
    from eli.memory.projects import every
    return [{"id": p["name"], "title": p["name"], "value": p["description"], "when": p.get("updated_at") or p["work"][0]["at"],
             "detail": "; ".join(b for b in (p["description"], f"{len(p['work'])} from add-ons" if p["work"] else "",
                                             ", ".join(p["paths"])) if b),
             "can": () if "from" in p else ("correct", "forget")} for p in every().values()]


def _add_ons() -> List[Item]:
    from eli.bundles import shared_memory
    from eli.memory.policy import owner_key
    if owner_key():
        return []
    return [{"id": (r["bundle"], r["id"]), "title": r["title"], "value": r["title"], "when": r["at"], "can": ("forget",),
             "detail": "; ".join(b for b in (f"{r['bundle_name']}, {_day(r['at'])}", r["text"]) if b)}
            for bundle in shared_memory.POLICY for r in shared_memory.records(bundle, limit=1000)]


def _tasks() -> List[Item]:
    from eli.memory.policy import owner_key
    from eli.planning.goal_store import load_goals
    if owner_key():
        return []
    return [{"id": g.goal_id, "title": g.title, "value": g.title, "when": g.updated_at, "can": ("correct", "forget"),
             "detail": "; ".join(b for b in (g.status, _day(g.updated_at), g.objective if g.objective != g.title else "") if b)}
            for g in load_goals() if "task" in g.tags]


def _documents() -> List[Item]:
    from eli.memory.document_index import get_document_index
    from eli.memory.policy import owner_key
    index = get_document_index()
    return [{"id": d["id"], "title": d["title"], "value": d["title"], "when": d["added_at"], "can": ("forget",),
             "detail": f"{d['path']} ({d['passages']} passages)"} for d in (index.documents(owner_key()) if index else [])]


def _machine() -> List[Item]:
    from eli.body import connect
    from eli.memory.policy import owner_key
    if owner_key():
        return []
    with connect() as con:
        rows = con.execute("SELECT kind, name, detail, first_seen FROM things WHERE gone IS NULL ORDER BY kind, name COLLATE NOCASE").fetchall()
    return [{"id": (r[0], r[1]), "title": r[1], "value": r[1], "detail": "; ".join(b for b in (r[0], r[2]) if b), "when": r[3],
             "can": ()} for r in rows]


STORES: Dict[str, tuple] = {
    "facts": ("About you", _facts), "memories": ("Memories", _memories), "projects": ("Projects", _projects),
    "add-ons": ("From the add-ons", _add_ons), "tasks": ("Tasks", _tasks), "documents": ("Documents it has read", _documents),
    "machine": ("This computer", _machine)}


def listing(store: str, words: str = "") -> List[Item]:
    """What a store holds, newest first; with `words`, what has every one of them in it."""
    wanted = str(words or "").casefold().split()
    read: Callable[[], List[Item]] = STORES[store][1]
    found = [dict(item, store=store) for item in read()
             if all(w in f"{item['title']} {item['detail']}".casefold() for w in wanted)]
    return found if store == "machine" else sorted(found, key=lambda i: float(i["when"] or 0), reverse=True)


def forget(item: Item) -> str:
    """Take it out of ELI, with what was made from it. Returns what was done, in words."""
    store, id_ = item["store"], item["id"]
    if "forget" not in item["can"]:
        raise ValueError("ELI reads this from where it is; it cannot be taken out here")
    if store == "facts":
        from eli.memory import claims
        mem, source = _memory(), item["_claim"].get("source_memory_id")
        if source:
            mem.forget([source])
        with _conn(mem) as conn, conn:
            claims.erase_claims(conn, "id = ?", (id_,))
        mem._drop_turn_cache()
    elif store == "memories":
        _memory().forget([id_])
    elif store == "projects":
        from eli.memory.projects import drop
        drop(id_)
        return f"{item['title']} is off the list. Its files, memories and tasks are still there."
    elif store == "add-ons":
        from eli.bundles import shared_memory
        shared_memory.forget(*id_)
        return f"ELI has forgotten it. {shared_memory.name_of(id_[0])} still has its own."
    elif store == "tasks":
        from eli.planning.goal_store import editing
        with editing() as goals:
            goals[:] = [g for g in goals if g.goal_id != id_]
    elif store == "documents":
        from eli.memory.document_index import get_document_index
        from eli.memory.policy import owner_key
        get_document_index().remove([id_], user_id=owner_key())
        return "ELI no longer has what it read in it. The file itself is untouched."
    return "ELI has forgotten it."


def correct(item: Item, value: str) -> str:
    """Put it right in the person's own words, which ELI holds above anything it worked out."""
    store, id_, value = item["store"], item["id"], str(value or "").strip()
    if "correct" not in item["can"]:
        raise ValueError("ELI reads this from where it is; it cannot be changed here")
    if not value and store != "projects":
        raise ValueError("nothing was written")
    if value == item["value"]:
        return ""
    if store == "facts":
        from eli.memory import claims
        mem, c = _memory(), item["_claim"]
        with _conn(mem) as conn, conn:
            claims.erase_claims(conn, "id = ?", (id_,))
            claims.record(conn, c["relation"], value, subject=c["subject"], single_valued=False, origin="user_explicit")
        if c.get("source_memory_id"):
            mem.record_recall_outcome([c["source_memory_id"]], helped=False)
        mem._drop_turn_cache()
    elif store == "memories":
        mem = _memory()
        said = {"source": "user_explicit", "tags": ["user_confirmed"]}
        same = mem.store_memory(value, **said).get("id") == id_   # nearly the same words are kept as the same memory
        mem.forget([id_], include_turns=False)
        if same:
            mem.store_memory(value, **said)
    elif store == "projects":
        from eli.memory.projects import keep
        keep(id_, description=value)
    elif store == "tasks":
        from eli.planning.goal_store import editing
        with editing() as goals:
            for g in goals:
                if g.goal_id == id_:
                    g.title, g.updated_at = value, time.time()
    return "ELI has it as you wrote it."


__all__ = ["STORES", "correct", "forget", "listing"]
