from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict


def store_paths() -> Dict[str, Path]:
    """Where the stores are, as the stores themselves resolve them (eli/core/paths with its ELI_USER_DB /
    ELI_MEMORY_DB / ELI_AGENT_DB overrides; the vector store's own path rule): the report read
    <data>/db/user.sqlite3 and <data>/vectors whatever the stores actually used."""
    from eli.core import paths as _paths
    from eli.memory.vector_store import _get_index_paths
    index, meta = _get_index_paths(create=False)
    return {"user_db": Path(_paths.user_db_path()), "agent_db": Path(_paths.agent_db_path()),
            "index": Path(index), "meta": Path(meta)}


def _quoted(table: str) -> str:
    return '"' + table.replace('"', '""') + '"'


def _whose_rows(cur: sqlite3.Cursor, table: str, tables: list, key: str) -> tuple | None:
    """(" WHERE ...", params) keeping a member's rows of `table` (key: policy.owner_key), "" for the owner, who is
    counted every row. A member's rows are those under their id, and the rows of a table that indexes theirs: an
    FTS table's by its rowid, a table's by its memory_id. None: the table keeps nothing of theirs."""
    if not key:
        return "", ()
    from eli.utils.sqlite_meta import table_columns
    cols = table_columns(cur, table)
    if "user_id" in cols:
        return " WHERE user_id = ?", (key,)
    base, link = (table[:-4], "rowid") if table.endswith("_fts") else ("memories", "memory_id")
    if link in ("rowid", *cols) and base in tables and "user_id" in table_columns(cur, base):
        return f" WHERE {link} IN (SELECT id FROM {_quoted(base)} WHERE user_id = ?)", (key,)
    return None


def _count_table(cur: sqlite3.Cursor, table: str, where: tuple = ("", ())) -> int | None:
    try:
        row = cur.execute(f"SELECT COUNT(*) FROM {_quoted(table)}{where[0]}", where[1]).fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return None


def _distinct_conversations(cur: sqlite3.Cursor, key: str = "") -> int | None:
    """How many conversations the turns belong to: the distinct sessions of conversation_turns (the legacy
    `conversations` table nothing writes any more was counted, so this was always 0); a member's, of theirs."""
    try:
        row = cur.execute("SELECT COUNT(DISTINCT session_id) FROM conversation_turns "
                          "WHERE COALESCE(session_id, '') <> ''" + (" AND user_id = ?" if key else ""),
                          (key,) if key else ()).fetchone()
        return int(row[0]) if row else 0
    except sqlite3.Error:
        return None


def inspect_sqlite(path: Path, key: str | None = None) -> Dict[str, Any]:
    """Every table of one database with its row count, and the conversations its turns belong to. A
    database that is not there, or a table that cannot be counted, is an error, never a 0. For a member
    only their own rows, and only the tables that hold any of theirs (_whose_rows). key: policy.owner_key,
    the asker's when not given; "" counts every row (ELI's own store)."""
    if key is None:
        from eli.memory.policy import owner_key
        key = owner_key()
    out: Dict[str, Any] = {
        "path": str(path),
        "exists": path.exists(),
        "tables": [],
        "counts": {},
        "conversations": None,
        "errors": [],
    }
    if not path.exists():
        out["errors"].append(f"missing: {path}")
        return out

    try:
        con = sqlite3.connect(str(path))
        cur = con.cursor()
        from eli.utils.sqlite_meta import table_names
        tables = table_names(cur)
        for table in tables:
            where = _whose_rows(cur, table, tables, key)
            if where is None:
                continue
            out["tables"].append(table)
            out["counts"][table] = _count_table(cur, table, where)
            if out["counts"][table] is None:
                out["errors"].append(f"{path.name}: {table} could not be counted")
        if "conversation_turns" in out["tables"]:
            out["conversations"] = _distinct_conversations(cur, key)
        con.close()
    except Exception as exc:
        out["errors"].append(type(exc).__name__ + ": " + str(exc))
    return out


def inspect_vector_store(key: str | None = None) -> Dict[str, Any]:
    """The vector index and its entries; for a member the entries that are theirs (key as inspect_sqlite's)."""
    if key is None:
        from eli.memory.policy import owner_key
        key = owner_key()
    where = store_paths()
    index_path = where["index"]
    meta_path = where["meta"]
    if not meta_path.exists():
        _legacy = meta_path.with_name("meta.pkl")
        if _legacy.exists():
            meta_path = _legacy
    out: Dict[str, Any] = {
        "index_path": str(index_path),
        "index_exists": index_path.exists(),
        "index_size": index_path.stat().st_size if index_path.exists() else 0,
        "faiss_ntotal": None,
        "faiss_d": None,
        "meta_path": str(meta_path),
        "meta_exists": meta_path.exists(),
        "meta_size": meta_path.stat().st_size if meta_path.exists() else 0,
        "meta_type": None,
        "meta_len": None,
        "errors": [],
    }

    if index_path.exists():
        try:
            import faiss  # type: ignore
            index = faiss.read_index(str(index_path))
            out["faiss_ntotal"] = None if key else int(getattr(index, "ntotal", -1))
            out["faiss_d"] = int(getattr(index, "d", -1))
        except Exception as exc:
            out["errors"].append("faiss: " + type(exc).__name__ + ": " + str(exc))

    if meta_path.exists():
        try:
            from eli.memory.vector_store import _load_meta
            meta, _migrating = _load_meta(str(where["meta"]))
            out["meta_type"] = type(meta).__name__
            if key:
                meta = [m for m in meta if isinstance(m, dict) and m.get("user_id") == key]
                out["faiss_ntotal"] = len(meta)
            out["meta_len"] = len(meta)
        except Exception as exc:
            out["errors"].append("meta: " + type(exc).__name__ + ": " + str(exc))

    return out


def memory_truth_report() -> Dict[str, Any]:
    """The one count of what memory holds (memories, turns, conversations, vectors), read from the
    stores where they are. Every status path formats these numbers rather than counting again. A member
    asking is counted their own (policy.owner_key); ELI's own store is ELI's, the same for everyone."""
    where = store_paths()
    user_db = where["user_db"]
    agent_db = where["agent_db"]
    user = inspect_sqlite(user_db)
    agent = inspect_sqlite(agent_db, "")
    vectors = inspect_vector_store()

    user_counts = user.get("counts", {}) if isinstance(user.get("counts"), dict) else {}
    agent_counts = agent.get("counts", {}) if isinstance(agent.get("counts"), dict) else {}

    summary = {
        "user_memories": int(user_counts.get("memories") or 0),
        "user_memory_fts": int(user_counts.get("memories_fts") or 0),
        "user_conversation_turns": int(user_counts.get("conversation_turns") or 0),
        "user_conversations": user.get("conversations"),
        "user_observations": int(user_counts.get("observations") or 0),
        "user_recall_log": int(user_counts.get("recall_log") or 0),
        "agent_memories": int(agent_counts.get("memories") or 0),
        "agent_observations": int(agent_counts.get("observations") or 0),
        "vector_ntotal": vectors.get("faiss_ntotal"),
        "vector_dim": vectors.get("faiss_d"),
        "vector_meta_len": vectors.get("meta_len"),
    }

    return {
        "summary": summary,
        "databases": {
            "user": user,
            "agent": agent,
        },
        "vectors": vectors,
    }


def memory_counts(report: Dict[str, Any] | None = None) -> tuple[str, Dict[str, int]]:
    """The user database's path and the counts a memory answer gives, from memory_truth_report: a table
    not made yet holds nothing, and the conversations are the sessions the turns belong to."""
    truth = report or memory_truth_report()
    user = truth["databases"]["user"]
    have = user.get("counts") or {}
    counts = {
        "long_term_memory_rows": int(have.get("memories") or 0),
        "memory_fts_rows": int(have.get("memories_fts") or 0),
        "faiss_vector_entries": int(truth["summary"].get("vector_ntotal") or 0),
        "conversation_turns": int(have.get("conversation_turns") or 0),
        "conversation_records": int(user.get("conversations") or 0),
        "learning_replay_rows": int(have.get("learning_replay") or 0),
        "observations": int(have.get("observations") or 0),
        "runtime_events": int(have.get("runtime_events") or 0),
        "user_patterns": int(have.get("user_patterns") or 0),
        "recall_log_rows": int(have.get("recall_log") or 0),
    }
    return str(user["path"]), counts


def format_memory_truth(report: Dict[str, Any] | None = None) -> str:
    """Human-readable memory summary for user-facing answers.

    Previously this returned a multi-hundred-line raw JSON `memory_truth_evidence`
    dump straight into chat. The full structured report is still available via
    memory_truth_report(); this returns prose. (Fix: issue #4 raw-JSON dump.)
    """
    report = report or memory_truth_report()
    s = report.get("summary", {}) if isinstance(report.get("summary"), dict) else {}
    dbs = report.get("databases", {})
    vectors = report.get("vectors", {})
    errors = []
    for block in (dbs.get("user", {}), dbs.get("agent", {}), vectors):
        errors.extend(block.get("errors", []) if isinstance(block, dict) else [])

    def _g(k):
        v = s.get(k)
        return v if v is not None else "?"

    lines = ["Memory system — grounded counts:"]
    lines.append(f"- long-term memories: {_g('user_memories')} (FTS index: {_g('user_memory_fts')})")
    lines.append(f"- conversation turns: {_g('user_conversation_turns')} across {_g('user_conversations')} conversations")
    lines.append(f"- observations: {_g('user_observations')}; recall-log rows: {_g('user_recall_log')}")
    lines.append(f"- FAISS vectors: {_g('vector_ntotal')} (dim {_g('vector_dim')}, meta {_g('vector_meta_len')})")
    lines.append(f"- agent-side: {_g('agent_memories')} memories, {_g('agent_observations')} observations")
    if errors:
        lines.append(f"- ⚠ {len(errors)} error(s): {errors[:3]}")
    else:
        lines.append("- status: all stores reachable, no errors.")
    return "\n".join(lines)
