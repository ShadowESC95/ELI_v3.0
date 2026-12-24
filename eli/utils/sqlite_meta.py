"""What a SQLite store holds: its tables and a table's columns, for code that reads ELI's databases whatever
schema version made them. Each takes a connection or a cursor."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Iterable, Optional


def _name(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def table_exists(con, name: str) -> bool:
    """`name` is a table or a view."""
    try:
        return con.execute("SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name=?",
                           (str(name),)).fetchone() is not None
    except sqlite3.Error:
        return False


def table_names(con) -> list[str]:
    try:
        return [str(r[0]) for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    except sqlite3.Error:
        return []


def table_columns(con, table: str) -> list[str]:
    """The table's columns in order; none where there is no such table."""
    try:
        return [str(r[1]) for r in con.execute(f"PRAGMA table_info({_name(table)})")]
    except sqlite3.Error:
        return []


def coalesce_expr(cols: Iterable[str], names: list[str], fallback: str = "''") -> str:
    """COALESCE over those of `names` the table has, then `fallback`; `fallback` alone where it has none."""
    present = [n for n in names if n in cols]
    return "COALESCE(" + ", ".join(present + [fallback]) + ")" if present else fallback


def open_existing(db: Path) -> Optional[sqlite3.Connection]:
    """A connection to `db` giving rows by column name, or None where there is no such file: reading never makes one."""
    if not Path(db).exists():
        return None
    try:
        con = sqlite3.connect(str(db))
    except sqlite3.Error:
        return None
    con.row_factory = sqlite3.Row
    return con


def time_column_expr(cols: Iterable[str]) -> str:
    """A row's time from whichever time column the table has, else its id, else 0."""
    return coalesce_expr(cols, ["created_at", "timestamp", "ts", "id"], "0")
