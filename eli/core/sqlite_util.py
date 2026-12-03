"""Shared SQLite pragmas — WAL with a portable-safe fallback.

WAL needs shared memory and POSIX byte-range locks that NTFS/exFAT/FAT, network mounts and some
FUSE/overlay setups lack: there it fails with ``SQLITE_READONLY`` on a writable file.
``apply_pragmas`` falls back to DELETE, so ELI works everywhere. Import-light on purpose: many
DB modules use it.
"""
from __future__ import annotations

import logging
import sqlite3

log = logging.getLogger(__name__)

# Filesystems already downgraded, so the warning fires once, not on every connection.
_wal_unsupported: set[str] = set()
# Databases already proven writable in WAL. The proof takes the write lock: once per
# database, not per connection.
_wal_proven: set[str] = set()


def _is_busy(exc: BaseException) -> bool:
    """Another connection holds the lock. That says nothing about the filesystem."""
    code = getattr(exc, "sqlite_errorcode", None)          # Python 3.11+
    if code is not None:
        return (code & 0xFF) in (5, 6)                     # SQLITE_BUSY, SQLITE_LOCKED
    text = str(exc).lower()
    return "locked" in text or "busy" in text


def apply_pragmas(conn: sqlite3.Connection, *, db_path: str | None = None,
                  synchronous: str = "NORMAL", cache_size: int | None = None) -> str:
    """Set journal mode (WAL, or DELETE where WAL is unsupported) + tuning pragmas.

    Returns the journal mode actually in effect ("wal" or "delete"). Never raises
    on a filesystem that rejects WAL — that is the whole point.
    """
    # synchronous first: it applies in any journal mode, and NORMAL keeps the WAL write-probe's COMMIT fsync-free.
    if synchronous:
        try:
            conn.execute(f"PRAGMA synchronous={synchronous};")
        except sqlite3.OperationalError:
            log.debug("could not set synchronous=%s", synchronous, exc_info=True)

    mode = "delete"
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        # PRAGMA journal_mode reports the mode now in effect; a WAL-hostile
        # filesystem may leave it unchanged ('delete') rather than raise.
        row = conn.execute("PRAGMA journal_mode;").fetchone()
        got = (row[0] if row else "").lower()
        if got != "wal":
            raise sqlite3.OperationalError(f"journal_mode stayed '{got or 'unknown'}', not wal")
        mode = "wal"
        # Prove a write actually works in WAL on this fs: on NTFS/exFAT/network
        # mounts the failure surfaces on the FIRST write, not on the pragma.
        if db_path is None or db_path not in _wal_proven:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("COMMIT;")
            if db_path is not None:
                _wal_proven.add(db_path)
    except sqlite3.OperationalError as exc:
        if conn.in_transaction:
            try:
                conn.execute("ROLLBACK;")
            except sqlite3.OperationalError:
                log.debug("rollback after failed WAL probe did nothing", exc_info=True)
        if _is_busy(exc):
            # Another connection is writing. Not a filesystem problem: leave the journal mode.
            mode = _current_mode(conn) or mode
            log.debug("[SQLITE] %s is busy; journal mode left as it is (%s)", db_path or "<unknown>", mode)
        else:
            _fallback_to_delete(conn, db_path, exc)
            mode = "delete"

    if cache_size is not None:
        try:
            conn.execute(f"PRAGMA cache_size={cache_size};")
        except sqlite3.OperationalError:
            log.debug("could not set cache_size=%s", cache_size, exc_info=True)
    return mode


def _current_mode(conn: sqlite3.Connection) -> str:
    try:
        row = conn.execute("PRAGMA journal_mode;").fetchone()
        return str(row[0]).lower() if row and row[0] else ""
    except sqlite3.OperationalError:
        return ""


def _fallback_to_delete(conn: sqlite3.Connection, db_path: str | None,
                        exc: Exception) -> None:
    """Switch a WAL-hostile connection to rollback-journal mode."""
    key = db_path or "<unknown>"
    if key not in _wal_unsupported:
        _wal_unsupported.add(key)
        log.warning(
            "[SQLITE] WAL journal unavailable for %s (%s) — this filesystem "
            "(e.g. NTFS/exFAT/FAT or a network mount) does not support it; "
            "falling back to DELETE journal. ELI works normally, just without "
            "WAL's extra concurrency.", key, exc,
        )
    try:
        conn.execute("PRAGMA journal_mode=DELETE;")
    except sqlite3.OperationalError:
        # Even DELETE refused: a read-only medium, left for the caller (init_data.store_blocker()) to report.
        log.debug("could not set journal_mode=DELETE either for %s", key, exc_info=True)


def database_file(conn) -> str:
    """The file a connection (or cursor) is open on; "" for an in-memory database or one that cannot say."""
    try:
        row = conn.execute("PRAGMA database_list").fetchone()
        return str(row[2] or "") if row else ""
    except sqlite3.Error:
        return ""


def write_beside(conn, other_file, fn) -> None:
    """Run `fn` (a write to `other_file` on a connection of its own) without waiting on `conn`'s write.
    When both are the same file, `conn` may hold its write lock until its caller commits, and a second
    connection's write would wait out its timeout behind it and fail; then `fn` runs on a thread of its
    own, which writes as soon as `conn`'s caller commits. Otherwise at once, here."""
    from pathlib import Path
    mine = database_file(conn) if conn is not None else ""
    try:
        same = bool(mine) and Path(mine).resolve() == Path(str(other_file)).resolve()
    except (OSError, ValueError, TypeError):
        same = False
    if not same:
        fn()
        return
    import threading

    def _run() -> None:
        try:
            fn()
        except (sqlite3.Error, OSError, ValueError, TypeError, ImportError, AttributeError, KeyError) as failure:
            log.warning("[SQLITE] a write beside %s failed: %s", mine, failure)
    threading.Thread(target=_run, name="eli-write-beside", daemon=True).start()
