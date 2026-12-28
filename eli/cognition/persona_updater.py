"""
Rewrites the persona overlay from what ELI has come to like, dislike and hold, and refreshes the user's side
(tone preferences, the knowledge graph, the user model, user_profile.json). Run at boot and after reflection.
"""

from __future__ import annotations
import re

import logging
import threading
import time
from typing import Any, Dict, List, Optional

log = logging.getLogger(__name__)

_VOLATILE_STALE_DAYS: float = 7.0
_TRAVEL_STALE_DAYS: float = 3.0

_PERSONA_OVERLAY_LAST_RUN: float = 0.0
_PERSONA_OVERLAY_MIN_INTERVAL: float = 120.0
_PERSONA_OVERLAY_LOCK: threading.Lock = threading.Lock()

_USER_PROFILE_LAST_RUN: float = 0.0
_USER_PROFILE_MIN_INTERVAL: float = 120.0
_USER_PROFILE_LOCK: threading.Lock = threading.Lock()

SECTIONS = {1: "What you like", -1: "What you dislike", 0: "What you hold"}


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def positions(rows: Any, now: Optional[float] = None) -> Dict[str, List[str]]:
    """ELI's positions as the persona's sections: the ones its model judged that come to mind readily (activation at
    least ACT-R's retrieval threshold, eli/memory/policy), strongest first."""
    from eli.cognition.stance_store import activation
    from eli.memory.policy import ACTR_THRESHOLD
    judged = [(activation(r, now), r) for r in rows or ()
              if r.get("current") and r.get("judged") is not None and r.get("valence") is not None]
    out: Dict[str, List[str]] = {}
    for strength, r in sorted(judged, key=lambda pair: pair[0], reverse=True):
        if strength >= ACTR_THRESHOLD:
            out.setdefault(SECTIONS[int(r["valence"])], []).append(str(r["position"]))
    return out


def write_positions(memory: Any) -> bool:
    """The persona overlay (persona.auto.txt) rewritten from ELI's positions; True when it changed."""
    from eli.cognition.persona import update_auto_sections
    return update_auto_sections(positions(memory.stances()))


def update_persona_overlay(memory: Any = None) -> Dict[str, Any]:
    """write_positions, then the user's side: tone preferences, the graph, the user model and user_profile.json. At
    most once per _PERSONA_OVERLAY_MIN_INTERVAL."""
    global _PERSONA_OVERLAY_LAST_RUN
    now = time.time()
    with _PERSONA_OVERLAY_LOCK:
        if now - _PERSONA_OVERLAY_LAST_RUN < _PERSONA_OVERLAY_MIN_INTERVAL:
            return {"ok": True, "skipped": True, "reason": "debounce"}
        _PERSONA_OVERLAY_LAST_RUN = now
    try:
        if memory is None:
            from eli.memory import get_memory
            memory = get_memory()
        changed = write_positions(memory)
    except Exception as exc:
        log.warning("persona_updater: failed: %s", exc)
        return {"ok": False, "error": str(exc)}

    def _tone():
        from eli.cognition.tone_analyzer import run_tone_analysis
        run_tone_analysis(memory)

    def _user_model():
        from eli.runtime.user_model import refresh_user_model_brief
        refresh_user_model_brief(memory, db_path=getattr(memory, "db_path", None) or getattr(memory, "_db_path", None))

    for name, step in (("tone analysis", _tone), ("graph sync", lambda: _populate_kg_from_user_patterns(memory)),
                       ("user-model refresh", _user_model)):
        try:
            step()
        except Exception:
            log.debug("persona_updater: %s failed", name, exc_info=True)
    update_user_profile_overlay(memory)
    return {"ok": True, "changed": changed}


def _read_user_patterns(memory: Any) -> Dict[str, List[str]]:
    """
    Read user_patterns table directly and group by pattern type.
    Returns {type_prefix: [data_string, ...]} for preference/identity/project/research.
    """
    try:
        import sqlite3 as _sqlite3
        db_path = getattr(memory, "db_path", None) or getattr(memory, "_db_path", None)
        if db_path is None:
            from eli.core.paths import user_db_path
            db_path = str(user_db_path())
        con = _sqlite3.connect(str(db_path))
        try:
            try:
                rows = con.execute(
                    """
                    SELECT pattern_type, pattern_data, COALESCE(timestamp, ts)
                    FROM user_patterns
                    WHERE length(COALESCE(pattern_data,'')) > 10 AND COALESCE(user_id, '') = ''
                    ORDER BY COALESCE(timestamp, ts, id) DESC
                    """
                ).fetchall()
            except _sqlite3.OperationalError:
                rows = con.execute(
                    """
                    SELECT pattern_type, pattern_data, COALESCE(timestamp, ts)
                    FROM user_patterns
                    WHERE length(COALESCE(pattern_data,'')) > 10
                    ORDER BY COALESCE(timestamp, ts, id) DESC
                    """
                ).fetchall()
        finally:
            con.close()
        import time as _time
        now = _time.time()
        groups: Dict[str, List[str]] = {}
        seen: set = set()
        from eli.runtime.profile_extractor import split_evidence
        for (ptype, pdata, pts) in rows:
            pdata = split_evidence(pdata or "")[0]
            key = pdata.lower()[:120]
            if not pdata or key in seen:
                continue
            seen.add(key)
            prefix = (ptype or "other").split(".")[0]
            if prefix in ("project", "interest") and pts:
                age_days = (now - float(pts)) / 86400.0
                try:
                    from eli.cognition.personal_context_gate import looks_like_travel_or_schedule
                    _stale_limit = (
                        _TRAVEL_STALE_DAYS
                        if looks_like_travel_or_schedule(pdata)
                        else _VOLATILE_STALE_DAYS
                    )
                except Exception:
                    _stale_limit = _VOLATILE_STALE_DAYS
                if age_days > _stale_limit:
                    continue
                age_h = (now - float(pts)) / 3600
                if age_h >= 4:
                    age_label = f"{age_h/24:.0f}d ago" if age_h >= 48 else f"{age_h:.0f}h ago"
                    pdata = f"{pdata} (last active: {age_label})"
            groups.setdefault(prefix, []).append(pdata)
        return groups
    except Exception as e:
        log.debug("_read_user_patterns error: %s", e)
        return {}


def _populate_kg_from_user_patterns(memory: Any) -> None:
    """
    Sync structured user_patterns data into the knowledge graph.
    Extracts project, research, and preference signals and inserts
    them as typed triples so the KG agent has meaningful content.
    """
    from eli.memory.knowledge_graph import get_knowledge_graph
    kg = get_knowledge_graph()
    patterns = _read_user_patterns(memory)

    kg.upsert_entity("User", "person")

    try:
        from eli.kernel.state import get_user_name
        name = get_user_name().strip()
        if name:
            kg.upsert_entity(name, "person")
            kg.add_relation("User", "has_name", name, source="user_profile")
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    _REL = {
        "project":    ("works_on",     "project"),
        "research":   ("researches",   "research_area"),
        "interest":   ("interested_in", "topic"),
        "preference": ("prefers",      "preference"),
        "identity":   ("has_attribute", "attribute"),
        "goal":       ("pursues",      "goal"),
    }
    seen_pairs: set = set()
    for ptype, (rel, etype) in _REL.items():
        for item in patterns.get(ptype, [])[:8]:
            ent = _kg_entity_from_pattern(item, ptype)
            if not ent:
                continue
            pair = (rel, ent.lower())
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            kg.upsert_entity(ent, etype)
            kg.add_relation("User", rel, ent, source="user_patterns")

    log.debug("persona_updater: kg sync complete — %d entities, %d relations",
              kg.stats().get("entities", 0), kg.stats().get("relations", 0))


def _kg_entity_from_pattern(text: str, ptype: str) -> str:
    """Extract a clean, bounded KG entity name from a free-text user_pattern. Returns ""
    when nothing clean can be pulled (so the graph isn't polluted with sentences)."""
    raw = _clean(text)
    if not raw:
        return ""
    raw = re.sub(r"\s*\(last active:.*?\)\s*$", "", raw).strip()
    if ptype == "project":
        m = re.search(r"(?:developing|building|working\s+on|debugging|tuning|making|"
                      r"creating)\s+(?:the\s+|a\s+|an\s+)?([A-Za-z][\w\-+ ]{1,34})", raw, re.I)
        if m:
            raw = m.group(1)
        elif re.match(r"[A-Za-z]+ing\b", raw) or raw.count('"') % 2:
            return ""
    elif ptype == "preference":
        m = re.search(r"prefers?\s+(in[- ]depth|brief|executable|thorough|detailed|"
                      r"direct|concise|blunt|technical|honest|verbose)\b", raw, re.I)
        if m:
            return m.group(1).lower()
    raw = re.sub(r"(?i)^(?:the\s+)?user(?:'s|s)?\s+"
                 r"(?:is\s+|are\s+|was\s+)?(?:currently\s+|actively\s+|now\s+)?"
                 r"(?:likes?\s+|loves?\s+|enjoys?\s+|wants?\s+|prefers?\s+|"
                 r"researches?\s+|researching\s+|studies\s+|studying\s+|works?\s+on\s+|"
                 r"working\s+on\s+|developing\s+|building\s+|interested\s+in\s+|"
                 r"focused\s+on\s+|exploring\s+|pursuing\s+|name\s+is\s+)?", "", raw).strip()
    raw = raw.strip(" .,;:\"'()[]")
    raw = re.sub(r"['’]s$", "", raw).strip()
    raw = raw[:48].strip()
    if len(raw) < 2 or len(raw.split()) > 8:
        return ""
    if raw.lower() in {"unknown", "none", "the user", "user", "various", "stuff", "things"}:
        return ""
    return raw


def update_user_profile_overlay(memory: Any = None) -> Dict[str, Any]:
    """
    Update user_profile.json from identity signals discovered in memory.
    Pulls from user_patterns table (authoritative, data-driven) rather
    than relying on free-text memory search which is fragile.
    """
    global _USER_PROFILE_LAST_RUN
    now = time.time()
    with _USER_PROFILE_LOCK:
        if memory is None and now - _USER_PROFILE_LAST_RUN < _USER_PROFILE_MIN_INTERVAL:
            return {"ok": True, "skipped": True, "reason": "debounce"}
        _USER_PROFILE_LAST_RUN = now

    from eli.kernel.state import load_user_profile, update_user_profile

    updates: Dict[str, Any] = {}

    if memory is not None:
        patterns = _read_user_patterns(memory)

        pref_lines = patterns.get("preference", [])
        if pref_lines:
            updates["preferences"] = pref_lines[:6]

        proj_lines = patterns.get("project", [])
        if proj_lines:
            updates["active_projects"] = proj_lines[:4]

        research_lines = patterns.get("research", [])
        if research_lines:
            updates["research"] = research_lines[:3]

        for item in patterns.get("identity", []):
            if "nickname" in item.lower() or "nick" in item.lower() or "alias" in item.lower():
                if "nickname" not in updates:
                    updates["nickname"] = item

    try:
        current = load_user_profile() or {}
    except Exception:
        current = {}
    updates = {k: v for k, v in updates.items() if current.get(k) != v}
    if updates:
        try:
            update_user_profile(updates)
            log.info("persona_updater: user profile updated: %s", list(updates.keys()))
            return {"ok": True, "updated": list(updates.keys())}
        except Exception as exc:
            log.warning("persona_updater: user profile update failed: %s", exc)
            return {"ok": False, "error": str(exc)}

    return {"ok": True, "updated": []}
