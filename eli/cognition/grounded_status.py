from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional


try:
    from eli.core.paths import canonical_root
    PROJECT_ROOT = canonical_root(Path(__file__).resolve().parents[2])
except Exception:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _db_paths() -> List[Path]:
    try:
        from eli.core.paths import user_db_path, agent_db_path
        return [Path(user_db_path()), Path(agent_db_path())]
    except Exception:
        return [
            PROJECT_ROOT / "artifacts" / "db" / "user.sqlite3",
            PROJECT_ROOT / "artifacts" / "db" / "agent.sqlite3",
        ]


def _connect(db: Path) -> Optional[sqlite3.Connection]:
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(str(db))
        con.row_factory = sqlite3.Row
        return con
    except Exception:
        return None


def _tables(con: sqlite3.Connection) -> List[str]:
    try:
        rows = con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
        return [str(r[0]) for r in rows]
    except Exception:
        return []


def _columns(con: sqlite3.Connection, table: str) -> List[str]:
    try:
        return [str(r[1]) for r in con.execute(f"PRAGMA table_info({table})").fetchall()]
    except Exception:
        return []


def _best_text_column(con: sqlite3.Connection, table: str) -> Optional[str]:
    """
    Choose the best populated text-bearing column for a table.

    Important: some ELI tables contain multiple text-like columns where
    `content` exists but is empty while `text` or `value` carries the real data.
    Do not choose by name alone.
    """
    cols = _columns(con, table)

    preferred = (
        "text",
        "value",
        "content",
        "memory",
        "memory_text",
        "summary",
        "body",
        "message",
        "observation",
        "note",
        "description",
        "data",
        "payload",
    )

    candidates = [c for c in preferred if c in cols]

    # Add any declared TEXT-ish columns not already included.
    try:
        info = con.execute(f"PRAGMA table_info({table})").fetchall()
        for r in info:
            col_name = str(r[1])
            col_type = str(r[2] or "").upper()
            if col_name in candidates:
                continue
            if col_name.lower() in {"id", "rowid", "created_at", "updated_at", "timestamp", "ts"}:
                continue
            if "TEXT" in col_type or "CHAR" in col_type or "CLOB" in col_type:
                candidates.append(col_name)
    except Exception:
        pass

    best_col: Optional[str] = None
    best_score = -1

    for col in candidates:
        try:
            row = con.execute(
                f"""
                SELECT
                    COUNT(*) AS n,
                    COALESCE(AVG(length(trim(cast({col} AS text)))), 0) AS avg_len
                FROM {table}
                WHERE {col} IS NOT NULL
                  AND length(trim(cast({col} AS text))) > 0
                """
            ).fetchone()

            n = int(row[0] or 0)
            avg_len = float(row[1] or 0.0)

            # Prefer populated columns with meaningful text length.
            score = n * max(avg_len, 1.0)

            if score > best_score:
                best_score = score
                best_col = col
        except Exception:
            continue

    return best_col


def _count_table(con: sqlite3.Connection, table: str) -> int:
    try:
        return int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    except Exception:
        return 0


def _memory_counts() -> Dict[str, Any]:
    out: Dict[str, Any] = {"databases": [], "total_rows": 0}

    for db in _db_paths():
        db_info: Dict[str, Any] = {
            "path": str(db),
            "exists": db.exists(),
            "tables": {},
        }

        con = _connect(db)
        if con is None:
            out["databases"].append(db_info)
            continue

        try:
            for table in _tables(con):
                count = _count_table(con, table)
                db_info["tables"][table] = count

                if table in {"memories", "conversation_turns", "observations", "habits", "improvements"}:
                    out["total_rows"] += count
        finally:
            con.close()

        out["databases"].append(db_info)

    return out


def format_memory_inventory(limit: int = 16) -> str:
    """
    Structured memory inventory.

    Redistributable rule:
    - Do not hardcode user facts.
    - Do not pretend recent chat turns are long-term memory.
    - Separate actual memory rows from volatile conversation history.
    """
    counts = _memory_counts()

    # Rows that hold no memory: bad name extractions, ELI's own startup and reflection lines, questions put to
    # ELI and ELI's own statements of how many memories it has.
    noise = (
        "the user's name is the",
        "your name is the",
        "i don't remember your name",
        "traditional file-based persona",
        "--- eli persona ---",
        "i'm an artificial intelligence",
        "i am an artificial intelligence",
        "proactive daemon started",
        "reflection (24h): conversation volume",
        "reflection (0h):",
        "recent issues:",
        "session context:",
    )

    def clean(txt: str) -> str:
        return " ".join(str(txt or "").split())

    def is_noise(txt: str) -> bool:
        low = clean(txt).lower()
        return ((not low) or any(x in low for x in noise) or low.endswith("?")
                or bool(re.search(r"\b\d[\d,]*\s+memories\b", low)))

    user_db = _db_paths()[0]

    def collect_samples(table: str, max_rows: int) -> list[str]:
        db = user_db
        con = _connect(db)
        if con is None:
            return []

        out: list[str] = []
        try:
            if table not in _tables(con):
                return []

            col = _best_text_column(con, table)
            if not col:
                return []

            q = f"""
            SELECT {col} AS txt
            FROM {table}
            WHERE {col} IS NOT NULL
              AND length(trim(cast({col} AS text))) > 0
            ORDER BY rowid DESC
            LIMIT ?
            """

            # Pull deep enough to skip auto-noise.
            for r in con.execute(q, (max_rows * 80,)).fetchall():
                txt = clean(r["txt"])
                if is_noise(txt):
                    continue
                out.append(txt[:300])
                if len(out) >= max_rows:
                    break
        finally:
            con.close()

        return out

    def table_distribution(table: str, column: str, max_rows: int = 12) -> list[str]:
        db = user_db
        con = _connect(db)
        if con is None:
            return []

        out: list[str] = []
        try:
            if table not in _tables(con):
                return []
            if column not in _columns(con, table):
                return []

            q = f"""
            SELECT COALESCE(NULLIF(trim(cast({column} AS text)), ''), '<empty>') AS item,
                   COUNT(*) AS n
            FROM {table}
            GROUP BY item
            ORDER BY n DESC
            LIMIT ?
            """

            for r in con.execute(q, (max_rows,)).fetchall():
                out.append(f"- {r['item']}: {r['n']}")
        finally:
            con.close()

        return out

    memory_samples = collect_samples("memories", limit)
    observation_samples = collect_samples("observations", min(6, limit))
    conversation_samples = collect_samples("conversation_turns", min(6, limit))

    lines = [
        "Grounded memory inventory:",
        f"- counted_memory_rows: {counts.get('total_rows', 0)}",
        "",
        "Databases:",
    ]

    for db in counts["databases"]:
        lines.append(f"- {db['path']} exists={db['exists']}")
        interesting = {
            k: v for k, v in db.get("tables", {}).items()
            if k in {"memories", "conversation_turns", "observations", "habits", "improvements", "recall_log"}
        }
        for k, v in interesting.items():
            suffix = " [not counted as memory]" if k == "recall_log" else ""
            lines.append(f"  - {k}: {v}{suffix}")

    lines.append("")
    lines.append("Memory table distribution:")
    kind_dist = table_distribution("memories", "kind")
    source_dist = table_distribution("memories", "source")

    if kind_dist:
        lines.append("- kind:")
        lines.extend(f"  {x}" for x in kind_dist)

    if source_dist:
        lines.append("- source:")
        lines.extend(f"  {x}" for x in source_dist)

    lines.append("")
    lines.append("Long-term memory samples:")

    if memory_samples:
        for item in memory_samples:
            lines.append(f"- user.sqlite3:memories: {item}")
    else:
        lines.append("- No non-noise long-term memory samples found.")

    lines.append("")
    lines.append("Observation samples:")

    if observation_samples:
        for item in observation_samples:
            lines.append(f"- user.sqlite3:observations: {item}")
    else:
        lines.append("- No non-noise observation samples found.")

    lines.append("")
    lines.append("Recent conversation samples:")
    if conversation_samples:
        for item in conversation_samples:
            lines.append(f"- user.sqlite3:conversation_turns: {item}")
    else:
        lines.append("- No non-noise conversation samples found.")

    return "\n".join(lines).strip()
