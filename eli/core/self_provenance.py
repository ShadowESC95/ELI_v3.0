"""Is this row ELI's own bookkeeping, or evidence about the user?

The one place that owns the vocabulary of ELI's own record-keeping and answers in whatever form the
caller needs: a Python predicate for rows, a SQL fragment for queries. Call sites keep no private
copies (`tests/test_self_provenance_is_the_choke_point.py`); a new kind of generated record is added
HERE, once.

Not one flat set: a memory has kind/source/tags and an observation category/text, and the exclusions
differ (`eli_world` autonomy notes stay recallable as memories, `world_autonomy` observations are not
reflection material).
"""
from __future__ import annotations

from typing import Any, Iterable, List, Tuple

# ── memories ───────────────────────────────────────────────────────────────
# Kinds that are ELI's own output rather than something learned about the user.
MEMORY_KINDS: frozenset = frozenset({
    "assistant_insight", "episodic", "reflection",
})

# Sources that only ever write generated records (`eli_reflection` covers both reflection writers); `eli_world` is left out: autonomy notes describe things that happened.
MEMORY_SOURCES: frozenset = frozenset({
    "awareness", "eli_reflection", "orchestrator",
})

# Tag substrings, for rows that are reflections by their tags while carrying a generic kind.
MEMORY_TAG_MARKERS: Tuple[str, ...] = (
    "reflection", "assistant_insight", "session_summary",
)

# A recalled memory longer than this is a transcript blob, not a fact.
MEMORY_MAX_CHARS = 1500

# Rows skipped when counting words in bulk: every auto-generated row, news and briefings included.
AUTO_TAG_MARKERS: Tuple[str, ...] = (
    "auto", "insight", "reflection", "proactive", "news", "briefing",
)

# Observation categories written by ELI's own loops.
OBSERVATION_CATEGORIES: frozenset = frozenset({
    "proactive_pattern_tick", "runtime", "world_autonomy", "system",
})

# Openings that identify a bookkeeping row whatever it is filed under.
OBSERVATION_TEXT_PREFIXES: Tuple[str, ...] = (
    "proactive daemon started", "proactive daemon stopped", "pattern_summary",
    "persona auto-overlay cleaned", "[world_suggestion]", "[auto] world awareness",
    "daemon initialized", "habit scheduler started", "self-improvement loop started",
)

# ── event labels ───────────────────────────────────────────────────────────
# Internal/meta actions are ELI's own plumbing, never a pattern worth reporting.
META_ACTIONS: frozenset = frozenset({
    "CHAT", "NOOP", "CHECK_JOB", "BACKGROUND_JOBS", "HABIT_RUN",
    "MORNING_REPORT", "DATE", "TIME", "SELF_REPORT", "RUNTIME_AUDIT",
    "GUI_RUNTIME_AUDIT", "MEMORY_STATUS", "MEMORY_RECALL", "SELF_ANALYZE",
})


def _text_of(row: Any, *keys: str) -> str:
    row = row or {}
    for k in keys:
        v = row.get(k) if isinstance(row, dict) else getattr(row, k, None)
        if v:
            return str(v).strip()
    return ""


def _field(row: Any, key: str) -> str:
    row = row or {}
    v = row.get(key) if isinstance(row, dict) else getattr(row, key, None)
    return str(v or "").strip().lower()


def is_bookkeeping_observation(row: Any) -> bool:
    """True when an observation row is ELI's own record-keeping.

    Used by anything that treats observations as material to reason FROM.
    """
    if _field(row, "category") in OBSERVATION_CATEGORIES:
        return True
    if _field(row, "source") in OBSERVATION_CATEGORIES:
        return True
    low = _text_of(row, "observation", "content", "text", "details").lower()
    if any(low.startswith(p) for p in OBSERVATION_TEXT_PREFIXES):
        return True
    # A serialised pattern tick is machine bookkeeping however it is filed.
    if low.startswith("{") and '"patterns"' in low:
        return True
    return False


def observation_text(row: Any) -> str:
    """The row's text, or '' when it is ELI's own bookkeeping."""
    if is_bookkeeping_observation(row):
        return ""
    return _text_of(row, "observation", "content", "text", "details")


def is_bookkeeping_memory(row: Any) -> bool:
    """True when a memory row is ELI's own generated record.

    The Python mirror of `memory_exclusion_sql` — for readers that already hold
    rows rather than building a query.
    """
    if _field(row, "kind") in MEMORY_KINDS:
        return True
    if _field(row, "source") in MEMORY_SOURCES:
        return True
    tags = _field(row, "tags")
    if any(m in tags for m in MEMORY_TAG_MARKERS):
        return True
    return False


def has_auto_tag(tags: Any) -> bool:
    """True for any auto-generated row, when counting rather than recalling."""
    low = str(tags or "").lower()
    return any(m in low for m in AUTO_TAG_MARKERS)


def is_meta_action(label: Any) -> bool:
    """True for ELI's own plumbing actions."""
    return str(label or "").upper().strip() in META_ACTIONS


def memory_exclusion_sql(
    cols: Iterable[str],
    alias: str = "",
) -> Tuple[str, List[str]]:
    """SQL fragment excluding ELI's own records from a memories query: ``(sql, params)``, `sql` a chain
    of ``AND ...`` conditions for a WHERE clause. `alias` is the table alias with its dot (``"m."``)
    or ``""``. Columns absent from the schema degrade to a constant (older databases)."""
    cols = set(cols or ())
    a = alias or ""
    kind_col = f"COALESCE({a}kind, '')" if "kind" in cols else "''"
    source_col = f"COALESCE({a}source, '')" if "source" in cols else "''"
    tags_col = f"LOWER(COALESCE({a}tags, ''))" if "tags" in cols else "''"

    kinds = sorted(MEMORY_KINDS)
    sources = sorted(MEMORY_SOURCES)
    parts = [
        f"AND {kind_col} NOT IN ({', '.join('?' * len(kinds))}) ",
        f"AND {source_col} NOT IN ({', '.join('?' * len(sources))}) ",
    ]
    for marker in MEMORY_TAG_MARKERS:
        parts.append(f"AND {tags_col} NOT LIKE '%{marker}%' ")
    parts.append(
        f"AND LENGTH(COALESCE({a}text, {a}content, '')) <= {int(MEMORY_MAX_CHARS)}"
    )
    return "".join(parts), list(kinds) + list(sources)


# Retention: bookkeeping observations are churn filtered from every reasoning path, so they are capped; genuine ones get a generous ceiling.
OBSERVATION_RETENTION_BOOKKEEPING = 250
OBSERVATION_RETENTION_DEFAULT = 5000


def observation_retention_limit(category: Any) -> int:
    """Rows to keep for a category."""
    if str(category or "").strip().lower() in OBSERVATION_CATEGORIES:
        return OBSERVATION_RETENTION_BOOKKEEPING
    return OBSERVATION_RETENTION_DEFAULT
