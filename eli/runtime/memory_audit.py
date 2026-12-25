"""User-visible memory audit — explain why ELI believed something.

Surfaces evidence from the evidence ledger and memory retrieval so users can
ask "why did ELI think X?" without reading raw logs.
"""
from __future__ import annotations

from typing import Any, Dict, List

from eli.utils.log import get_logger

log = get_logger(__name__)


def _search_memories(query: str, *, limit: int = 5) -> List[Dict[str, Any]]:
    try:
        from eli.memory.memory import get_memory
        mem = get_memory()
        hits = mem.search_memories(query, limit=limit) or []
        out: List[Dict[str, Any]] = []
        for h in hits:
            if isinstance(h, dict):
                out.append(h)
            else:
                out.append({"text": str(h)})
        return out
    except Exception:
        log.debug("memory search in audit failed", exc_info=True)
        return []


def _ledger_hits(query: str, *, limit: int = 8) -> List[Dict[str, Any]]:
    try:
        from eli.runtime.evidence_ledger import recent_events
        q = " ".join(str(query or "").lower().split())
        terms = [t for t in q.split() if len(t) > 3][:6]
        events = recent_events(limit=80, reusable_only=False, mine=True)
        now = str(_this_turn().get("request_id") or "")
        asking = _asking_now()
        hits: List[Dict[str, Any]] = []
        for ev in events:
            if (now and str(ev.get("request_id") or "") == now) or (
                    asking and " ".join(str(ev.get("content") or "").lower().split()) == asking):
                continue
            blob = " ".join([
                str(ev.get("event_type") or ""),
                str(ev.get("source") or ""),
                str(ev.get("action") or ""),
                str(ev.get("subject") or ""),
                str(ev.get("content") or ""),
                str(ev.get("payload_json") or ""),
            ]).lower()
            if not terms or any(t in blob for t in terms):
                hits.append(ev)
            if len(hits) >= limit:
                break
        return hits
    except Exception:
        log.debug("ledger search in audit failed", exc_info=True)
        return []


def _said_in_a_turn(hit: Dict[str, Any]) -> bool:
    store = str(hit.get("_source") or hit.get("source") or hit.get("kind") or "").lower()
    return store.startswith("conversation")


def _this_turn() -> Dict[str, Any]:
    try:
        from eli.kernel.request_context import turn_facts_var
        return dict(turn_facts_var.get() or {})
    except Exception:
        return {}


def _asking_now() -> str:
    """This turn's own message, which the search finds too and is no evidence of anything."""
    return " ".join(str(_this_turn().get("user_input") or "").lower().split())


def name_sources() -> str:
    """Where the name ELI holds for the asking user comes from, read from the stores: the profile file it is read
    from, each claim in ELI's memory that names them (when, how and how often it was said, and the names it
    replaced), a copy left in the settings, and what was said and stored that matches it."""
    from eli.kernel.state import get_user_name, profile_path
    from eli.memory import claims as _claims
    from eli.memory.memory import get_memory
    from eli.memory.policy import owner_key
    from eli.runtime.profile_extractor import NAME_RELATIONS
    name = str(get_user_name("") or "").strip()
    whose = owner_key()
    lines = [f"The name I hold for you: {name}." if name else "I hold no name for you.",
             f"- Read from your profile: {profile_path()}" + ("" if name else " (it holds no name)")]
    mem = get_memory()
    conn = mem._get_connection()
    try:
        said = [c for rel in NAME_RELATIONS for c in _claims.history(conn, rel, subject=_claims.user_subject(whose))]
    finally:
        conn.close()
    if said:
        lines.append(f"- What my memory ({mem.db_path}) holds that names you, the oldest first:")
        lines.extend(f"  - {_claims.describe(c)}" for c in sorted(
            said, key=lambda c: (float(c.get("valid_from") or 0), int(c.get("id") or 0))))
    else:
        lines.append(f"- My memory ({mem.db_path}) holds nothing that names you.")
    if not whose:
        from eli.core.runtime_settings import load_settings_from_disk
        copy = str(load_settings_from_disk().get("user_name") or "").strip()
        if copy:
            lines.append(f"- A copy left in settings.json: {copy}")
    if name:
        lines += ["", explain_belief(name)]
    return "\n".join(lines)


def explain_belief(query: str, *, limit: int = 5) -> str:
    """Why ELI might believe ``query``: the memories it stored that match, what the person said that matches, and
    the logged events that do."""
    q = str(query or "").strip()
    if not q:
        return "No query provided — ask what ELI remembered or why it answered a certain way."

    asking = _asking_now()
    found = [m for m in _search_memories(q, limit=limit)
             if " ".join(str(m.get("text") or m.get("content") or "").lower().split()) != asking]
    stored = [m for m in found if not _said_in_a_turn(m)]
    said = [m for m in found if _said_in_a_turn(m)]
    events = _ledger_hits(q, limit=limit)

    lines = [f"Memory audit for: {q}", ""]

    if stored:
        lines.append("Stored memories that matched:")
        for i, m in enumerate(stored, 1):
            text = str(m.get("text") or m.get("content") or m)
            imp = m.get("importance")
            src = m.get("_source") or m.get("source") or m.get("kind") or "memory"
            suffix = f" (importance={imp:.2f})" if isinstance(imp, (int, float)) else ""
            lines.append(f"  {i}. [{src}]{suffix} {text[:240]}")
    else:
        lines.append("No stored memories matched this query.")
    if said:
        lines.append("")
        lines.append("What you said that matched:")
        for i, m in enumerate(said, 1):
            lines.append(f"  {i}. {str(m.get('text') or m.get('content') or '')[:240]}")

    lines.append("")
    if events:
        lines.append("Recent evidence events:")
        for i, ev in enumerate(events, 1):
            et = ev.get("event_type") or "event"
            src = ev.get("source") or ""
            content = str(ev.get("content") or "")[:180]
            conf = ev.get("confidence")
            conf_s = f", confidence={conf:.2f}" if isinstance(conf, (int, float)) else ""
            lines.append(f"  {i}. {et} ({src}{conf_s}): {content or '(no content)'}")
    else:
        lines.append("No recent evidence-ledger events matched.")

    lines.append("")
    lines.append(
        "This audit shows what ELI actually stored and logged — not a reconstructed guess. "
        "If nothing matched, ELI likely synthesized the answer without durable memory evidence."
    )
    return "\n".join(lines)
