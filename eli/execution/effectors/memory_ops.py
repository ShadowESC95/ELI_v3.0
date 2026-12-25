"""Memory-ops effector: the store, recall, forget and profile actions, over the canonical Memory.
Memory *reports* are the executor's (executor_enhanced.py).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Tuple, Any, Dict, List, Optional
from eli.utils.log import get_logger
log = get_logger(__name__)


_ASKS_FOR_THE_RECORD = re.compile(r"\b(?:logs?|transcripts?|records?|time\s?stamps?)\b", re.I)


def _named_in_last_reply(mem: Any) -> List[str]:
    """Proper names in ELI's last reply, longest first: what a bare "him", "her" or "that" points at
    when ELI itself just named it ("▶ Playing — spotify (Quiet Rivers — Marigold Avenue)")."""
    from eli.runtime.session_continuity import elis_last_reply
    last = elis_last_reply(mem)
    names = re.findall(r"\b(?:[A-Z][\w'’]+(?:\s+(?:of|the|and|&)\s+)?){2,}|\b[A-Z][\w'’]{3,}\b", last)
    try:
        from eli.kernel.state import get_user_name
        own = (get_user_name() or "").strip().lower()
    except Exception:  # noqa: BLE001 - no profile: nothing of the user's to leave out
        own = ""
    out: List[str] = []
    for name in sorted((n.strip() for n in names), key=len, reverse=True):
        if name and name.lower() not in ("playing", "paused", "spotify", "eli", own) and name not in out:
            out.append(name)
    return out[:4]


def _when_said_answer(a: str, topic: str, turn_args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """When the user wrote about `topic`: every one of their messages that mentions it, by day, from
    the conversation log. An empty topic means the exchange just had ("give me the timestamps of that
    interaction"): what the user's recent messages were about. Questions asking when are left out,
    or the answer would list them."""
    import time as _t
    from eli.cognition.evidence_format import age_label, row_time
    from eli.execution.router_enhanced import when_said_topic
    from eli.memory import get_memory
    from eli.runtime.conversation_thread import last_subject
    mem = get_memory()
    asked_for_record = bool(_ASKS_FOR_THE_RECORD.search(str((turn_args or {}).get("question") or "")))
    candidates = [topic] if topic else []
    if not topic:
        recent = []
        from eli.kernel.request_context import turn_session
        for turn in mem.get_recent_conversation(role="user", session_id=turn_session()) or []:
            asked = when_said_topic(turn.get("content"))
            if asked != "":
                recent.append({**turn, "content": asked} if asked else turn)
        candidates = [t for t in [last_subject(recent)] if t]
        candidates += _named_in_last_reply(mem)
    hits: List[Tuple[float, Dict[str, Any]]] = []
    for candidate in candidates:
        found = [(row_time(h), h) for h in mem.search_conversations(candidate, limit=None, match_all=True) or []
                 if when_said_topic(h.get("content")) is None]
        found = sorted((when, h) for when, h in found if when)
        if found:
            topic, hits = candidate, found
            break
    if not candidates:
        msg = "Which conversation do you mean? Tell me what it was about and I'll give you the times."
        return {"ok": True, "action": a, "needs_input": True, "content": msg, "response": msg}
    if not hits:
        msg = f"I can't find a message of yours that mentions “{topic}” in our conversation log."
        return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "conversation_turns"}
    if asked_for_record:
        shown = hits[-8:]
        lines = [f"- {_t.strftime('%a %d %b %Y at %H:%M', _t.localtime(when))} ({age_label(when)}): "
                 f"“{' '.join(str(h.get('content') or '').split())[:400]}”" for when, h in shown]
        msg = (f"The record of you on “{topic}”, {len(hits)} message{'s' if len(hits) != 1 else ''}"
               f"{' (the last 8)' if len(hits) > 8 else ''}:\n" + "\n".join(lines))
        return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "conversation_turns"}
    days: Dict[str, List[float]] = {}
    for when, _h in hits:
        days.setdefault(_t.strftime("%Y-%m-%d", _t.localtime(when)), []).append(when)
    lines = [f"- {_t.strftime('%a %d %b %Y', _t.localtime(times[0]))} ({age_label(times[0])}): "
             + ", ".join(_t.strftime("%H:%M", _t.localtime(x)) for x in times) for _day, times in sorted(days.items())]
    first_when, first = hits[0]
    opening = re.split(r"(?<=[.!?])\s", str(first.get("content") or "").strip(), maxsplit=1)[0]
    msg = (f"You wrote about “{topic}” in {len(hits)} message{'s' if len(hits) != 1 else ''}, first on "
           f"{_t.strftime('%a %d %b %Y at %H:%M', _t.localtime(first_when))} (“{opening}”):\n" + "\n".join(lines)
           + "\nThese are when you wrote about it; the day of the event itself is only here if you said it.")
    return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "conversation_turns"}


def _get_memory_path():
    from eli.core.paths import user_db_path
    return user_db_path()


def memory_store(*a, **k):
    from eli.execution.executor_enhanced import memory_store as _f
    return _f(*a, **k)


__all__ = ['_get_memory_path', 'memory_store']


def set_user_name(*a, **k):
    from eli.execution.executor_enhanced import set_user_name as _f
    return _f(*a, **k)


def clear_chat_history(*a, **k):
    from eli.execution.executor_enhanced import clear_chat_history as _f
    return _f(*a, **k)


def _eli_refresh_user_info(*a, **k):
    from eli.execution.executor_enhanced import _eli_refresh_user_info as _f
    return _f(*a, **k)


def _eli_user_info_report(*a, **k):
    from eli.execution.executor_enhanced import _eli_user_info_report as _f
    return _f(*a, **k)


_POINTS_BACK = re.compile(r"^(?:it|that|this|them|those)(?:\s+(?:properly|permanently|please|now|again|for\s+good|"
                          r"in|into|to|the|your|my|long[- ]term|database|db|memory|memories))*\W*$", re.I)


def _h_memory_store(a, args):
    txt = str(args.get("text") or args.get("content") or args.get("message") or "").strip()
    txt = re.sub(r'^memory:\s*', '', txt, flags=re.IGNORECASE)
    txt = re.sub(r'^"(.+)"$', r'\1', txt)
    if not txt or _POINTS_BACK.match(txt):
        from eli.cognition.correction_patterns import split_pasted
        from eli.memory.salience import said_of_eli
        from eli.runtime.session_continuity import said_before
        before = split_pasted(said_before())[0].strip()
        txt = (". ".join(said_of_eli(before)) + ".") if said_of_eli(before) else before
    if not txt:
        msg = "Nothing was said before this for me to keep: tell me what to remember."
        return {"ok": False, "action": a, "error": "nothing to keep", "content": msg, "response": msg}

    tags = args.get("tags", [])
    if isinstance(tags, str):
        tags = [x.strip() for x in tags.split(",") if x.strip()]
    elif isinstance(tags, (tuple, set)):
        tags = [str(x).strip() for x in tags if str(x).strip()]
    elif not isinstance(tags, list):
        tags = []

    result = memory_store(txt, tags=tags)
    if isinstance(result, dict):
        result.setdefault("action", a)
        if result.get("ok"):
            _idx = result.get("vector_indexed")
            _where = Path(str(result.get("path") or "user.sqlite3")).name
            _msg = (f'Stored in long-term memory ({_where}'
                    + (f", row {result['id']}" if result.get("id") else "")
                    + ("; semantic index: yes" if _idx else "; semantic index: no" if _idx is False else "")
                    + f'): "{txt}"')
        elif result.get("skipped"):
            _msg = f"Not stored: the memory filter rejected it ({result.get('reason') or 'not durable knowledge'})."
        else:
            _msg = f"Not stored: {result.get('error') or result.get('reason') or 'the memory write failed'}."
        result["content"] = _msg
        result["response"] = _msg
    return result


def _h_set_user_name(a, args):
    return set_user_name(str(args.get("name", "")), declared_by=str(args.get("declared_by") or ""))


def _h_clear_chat_history(a, args):
    return clear_chat_history()


def _h_refresh_user_info(a, args):
    return _eli_refresh_user_info(
        force=args.get("force", False),
        reason=args.get("reason", "manual"),
    )


def _h_user_info_report(a, args):
    return _eli_user_info_report(
        force=args.get("force", False),
        reason=args.get("reason", "identity_query"),
    )


def _h_message_time_query(a, args):
    if (args or {}).get("topic") is not None:
        try:
            return _when_said_answer(a, str((args or {}).get("topic") or "").strip(), args or {})
        except Exception as e:
            return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}
    import sqlite3 as _sq3
    from datetime import datetime as _dt
    from eli.memory import get_memory as _mt_get_memory
    from eli.memory.policy import rows_of
    from eli.utils.sqlite_meta import table_columns
    which = str((args or {}).get("which", "first")).lower()
    scope = str((args or {}).get("scope", "all")).lower()
    try:
        mem = _mt_get_memory()
        dbp = getattr(mem, "db_path", None)
        if not dbp or not Path(dbp).exists():
            msg = "I don't have a conversation-history database to read that from yet."
            return {"ok": False, "action": a, "content": msg, "response": msg}
        where = "role='user'"
        params: List[Any] = []
        if scope == "today":
            midnight = _dt.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            where += " AND timestamp >= ?"
            params.append(midnight)
        agg = "MAX" if which in ("last", "latest") else "MIN"
        conn = _sq3.connect(str(dbp))
        try:
            mine = rows_of(table_columns(conn, "conversation_turns"), raw_ids=True)
            row = conn.execute(
                f"SELECT {agg}(timestamp) FROM conversation_turns WHERE {where} AND {mine[0]}",
                [*params, *mine[1]],
            ).fetchone() if mine else None
        finally:
            conn.close()
        ts = (row or [None])[0]
        scope_txt = " today" if scope == "today" else ""
        if not ts:
            msg = f"I have no record of a message from you{scope_txt or ' on file'}."
            return {"ok": True, "action": a, "content": msg, "response": msg,
                    "evidence_source": "conversation_turns"}
        stamp = _dt.fromtimestamp(float(ts)).strftime("%H:%M:%S on %Y-%m-%d")
        label = "most recent" if agg == "MAX" else "first"
        msg = f"Your {label} message{scope_txt} was at {stamp}."
        return {"ok": True, "action": a, "content": msg, "response": msg,
                "evidence_source": "conversation_turns"}
    except Exception as e:
        return {"ok": False, "action": a, "error": str(e),
                "content": str(e), "response": str(e)}


_GRAPH_LINE = re.compile(
    r"^\s*\[(?P<obj>[^\]]+)\]\s*\((?P<kind>\w+)\)\s*\n?\s*(?P<subj>[\w ]+?)\s*—\[(?P<rel>[^\]]+)\]→\s*"
    r"(?P<obj2>.+?)(?:\s*\(as of (?P<when>[^)]+)\))?\s*$", re.S)
_RELATION_WORDS = {"prefers": "prefer", "likes": "like", "dislikes": "dislike", "loves": "love", "hates": "hate",
                   "is": "are", "has": "have", "wants": "want", "needs": "need", "owns": "own", "uses": "use",
                   "lives_in": "live in", "works_at": "work at", "works_on": "work on"}
_DIGEST_LINE = re.compile(r"session digest \(\d+ turns\)", re.I)


def _plain_hit(text: str) -> str:
    """A memory as a sentence: a graph edge ("User —[prefers]→ X (as of 14 Oct)") as "you prefer X (as
    of 14 Oct)"; a turn ("[Tue 27 Oct 13:01, 7 days ago] ...") as "Tue 27 Oct 13:01 (7 days ago): you
    said “...”"; a session digest as nothing. ELI dumped the raw lines in the user's face."""
    text = str(text or "").strip()
    if _DIGEST_LINE.search(text):
        return ""
    m = _GRAPH_LINE.match(text)
    if m:
        who = "you" if m.group("subj").strip().lower() in ("user", "you", "owner") else m.group("subj").strip()
        rel = m.group("rel").strip().lower()
        verb = _RELATION_WORDS.get(rel, rel.replace("_", " ")) if who == "you" else rel.replace("_", " ")
        when = f" (as of {m.group('when')})" if m.group("when") else ""
        return f"{who} {verb} {m.group('obj2').strip()}{when}"
    m = re.match(r"^\[(?P<stamp>[^\]]+)\]\s*(?P<said>.+)$", text, re.S)
    if m:
        stamp = m.group("stamp").strip()
        said = " ".join(m.group("said").split())
        if not re.search(r"\d{1,2}:\d{2}|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b",
                         stamp):
            return f"{stamp} {said}"
        if ", " in stamp:
            day, ago = stamp.split(", ", 1)
            stamp = f"{day} ({ago})"
        return f"{stamp}: you said “{said}”"
    return " ".join(text.split())


def _recall_in_words(q: str, lines: List[str]) -> str:
    """The recall as an answer: what matches the question first, then the rest, each a sentence."""
    words = [w for w in re.findall(r"[a-z0-9']+", q.lower()) if len(w) > 2]
    told = [s for s in (_plain_hit(l) for l in lines) if s]
    told.sort(key=lambda s: -sum(w in s.lower() for w in words))
    if not told:
        return f"I have nothing on “{q}” in my memory."
    head = f"What I have on “{q}”:" if q else "What I have:"
    return head + "\n" + "\n".join(f"- {s}" for s in told[:8])


def _h_memory_recall(a, args):
    q = str(args.get("query", "")).strip()
    if not q and str(args.get("referent") or "") == "last_reply":
        from eli.memory.memory import get_memory as _get_mem_named
        names = _named_in_last_reply(_get_mem_named())
        if not names:
            msg = "Who do you mean? Give me the name and I'll tell you what I have."
            return {"ok": True, "action": a, "needs_input": True, "content": msg, "response": msg}
        q = names[0]
    if not q:
        return {"ok": False, "action": a, "error": "empty_query", "content": "empty_query", "response": "empty_query"}

    def _dated(h: Dict[str, Any], text: str) -> str:
        from eli.cognition.evidence_format import row_time, turn_stamp
        when = row_time(h)
        stamp = turn_stamp(when) if when else ""
        return f"[{stamp}] {text}" if stamp else text

    try:
        from eli.memory.memory import get_memory as _get_mem_recall
        _mem_r = _get_mem_recall()
        hits = _mem_r.search_memory(q, limit=20) or []
        from eli.kernel.request_context import turn_facts_var
        _said = str((turn_facts_var.get() or {}).get("user_input") or "").strip()
        hits = [h for h in hits if str(h.get("text", "") or "").strip() != _said]
        if isinstance(hits, list):
            _PER_HIT_CHARS = 300
            _MAX_TOTAL_CHARS = 3000
            lines, total = [], 0
            for h in hits:
                t = (h.get("text", "") or "").strip()
                if not t:
                    continue
                t = _dated(h, t[:_PER_HIT_CHARS])
                lines.append(t)
                total += len(t)
                if total >= _MAX_TOTAL_CHARS:
                    break
            content = _recall_in_words(q, lines)
        else:
            content = _recall_in_words(q, [])
        if not content.strip():
            content = _recall_in_words(q, [])
        return {"ok": True, "action": a, "hits": hits, "content": content, "response": content}
    except Exception as e:
        log.debug("memory recall failed", exc_info=True)
        return {"ok": False, "action": a, "error": str(e), "content": str(e), "response": str(e)}


def _h_memory_forget(a, args):
    from eli.memory import get_memory as _gm_forget
    _mem_f = _gm_forget(db_path=_get_memory_path())
    if args.get("confirm") and args.get("ids"):
        _rep = _mem_f.forget(args.get("ids"))
        try:
            from eli.runtime.pending_proposal import clear_pending_proposal
            clear_pending_proposal()
        except Exception:
            log.debug("pending forget not cleared", exc_info=True)
        _parts = [f"{v} {k}" for k, v in _rep.items() if v and not k.endswith("_kept")]
        _kept = [f"{v} {k[:-len('_kept')].replace('_', ' ')}" for k, v in _rep.items() if v and k.endswith("_kept")]
        msg = ("Forgotten: " + ", ".join(_parts) + "."
               + (" Kept, as it cannot be removed: " + ", ".join(_kept) + "." if _kept else "")) \
            if _rep.get("memories") else "Nothing matched those ids, so nothing was deleted."
        return {"ok": bool(_rep.get("memories")), "action": a, "report": _rep, "content": msg, "response": msg}
    query = str(args.get("query") or "").strip()
    _dindex, _duid, _docs = None, "", []
    try:
        from eli.kernel import request_context as _rc_forget
        from eli.memory.document_index import get_document_index
        _dindex, _duid = get_document_index(), str(_rc_forget.user_id_var.get() or "")
    except Exception:
        log.debug("document index unavailable for forget", exc_info=True)
    if args.get("confirm") and args.get("document_ids"):
        _gone = _dindex.remove(args.get("document_ids"), user_id=_duid) if _dindex else []
        try:
            from eli.runtime.pending_proposal import clear_pending_proposal
            clear_pending_proposal()
        except Exception:
            log.debug("pending forget not cleared", exc_info=True)
        msg = ("Removed from the document index: " + ", ".join(f"{d['title']} ({d['passages']} passages)" for d in _gone)
               + ". The files themselves are untouched.") if _gone else "No indexed document has those ids, so nothing was removed."
        return {"ok": bool(_gone), "action": a, "documents": _gone, "content": msg, "response": msg}
    if _dindex and query:
        try:
            _docs = _dindex.matching(query, _duid)
        except Exception:
            log.debug("document match failed", exc_info=True)
    _doc_note = ""
    if _docs:
        _doc_note = ("\nIndexed documents that match:\n" + "\n".join(
            f"- document #{d['id']}: {d['title']} ({d['passages']} passages)" for d in _docs)
            + "\nSay confirm forget documents " + " ".join(str(d["id"]) for d in _docs)
            + " to remove them from the index (the files stay on disk).")
    found = _mem_f.forget_candidates(query) if query else []
    if not found and _docs:
        try:
            from eli.runtime.pending_proposal import set_pending_proposal
            set_pending_proposal("confirm forget documents " + " ".join(str(d["id"]) for d in _docs),
                                 summary="forget documents")
        except Exception:
            log.debug("pending forget not set", exc_info=True)
        msg = f"No stored memory matches '{query}'." + _doc_note
        return {"ok": True, "action": a, "matches": [], "documents": _docs, "content": msg, "response": msg}
    if not found:
        msg = f"I found nothing stored that matches '{query}', so there is nothing to forget."
        return {"ok": True, "action": a, "matches": [], "content": msg, "response": msg}
    ids = [f["id"] for f in found]
    try:
        from eli.runtime.pending_proposal import set_pending_proposal
        set_pending_proposal("confirm forget memories " + " ".join(str(i) for i in ids), summary="forget memories")
    except Exception:
        log.debug("pending forget not set", exc_info=True)
    lines = "\n".join(f"- #{f['id']}: {f['text']}" for f in found)
    msg = (f"These stored memories match '{query}':\n{lines}\nSay yes to delete them and everything derived from them "
           f"(summaries, profile items, index entries, claims), or say confirm forget memories with the ids you want gone."
           + _doc_note)
    return {"ok": True, "action": a, "matches": found, "documents": _docs, "content": msg, "response": msg}


def _h_user_identity_summary(a, args):
    """Who the active user is, as the question asked it (`identity_scope`): their name only, whether ELI holds
    anything of them, or who they are. Their preferences are the personal-memory report's."""
    from eli.kernel.state import get_active_user_id, get_user_name
    from eli.memory.policy import owner_key
    args = args if isinstance(args, dict) else {}
    scope = str(args.get("identity_scope") or "identity_only").strip().lower()
    name = str(get_user_name("") or "").strip()
    uid = owner_key() or str(get_active_user_id() or "").strip()
    if scope == "name_only":
        lines = [f"Confirmed active-user name: {name}" if name else "No confirmed name is stored for the active user."]
    elif scope == "memory_presence_only":
        from eli.memory.memory import get_memory
        held = get_memory().held_of()
        kept, turns = held["memories"], held["conversation_turns"]
        lines = [f"Yes: I hold {kept} {'memory' if kept == 1 else 'memories'} and {turns} conversation "
                 f"{'turn' if turns == 1 else 'turns'} of yours." if kept or turns
                 else "No: I hold nothing of yours yet.",
                 f"Confirmed active-user name: {name}" if name else "No confirmed name is stored for the active user."]
    else:
        lines = [f"Confirmed active-user identity: {name}" if name
                 else "No confirmed name/identity label is stored for the active user."]
    if uid:
        lines.append(f"Active user ID: {uid}")
    text = "\n".join(lines)
    return {"ok": True, "action": a, "content": text, "response": text, "evidence_source": "active_user_identity_scope"}


def _h_personal_memory(a, args):
    """What ELI keeps of the user: the part of their profile asked for (what kinds of things it holds, their
    preferences, the whole profile), else how its memory of them is made and what it holds now."""
    from eli.execution.executor_enhanced import _eli_profile_scope_execute_answer
    from eli.runtime.personal_memory_clean_response import build_clean_personal_memory_response
    from eli.runtime.reasoning_status import current_reasoning_mode_label
    args = args if isinstance(args, dict) else {}
    scoped = _eli_profile_scope_execute_answer(a, args)
    if scoped is not None:
        return scoped
    msg = build_clean_personal_memory_response(str(args.get("question") or ""), mode_label=current_reasoning_mode_label())
    return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "personal_memory_sqlite"}


def _h_memory_audit(a, args):
    """Why ELI believes something: the stored memories and the logged events that match it."""
    from eli.runtime.memory_audit import explain_belief
    msg = explain_belief(str((args or {}).get("query") or ""))
    return {"ok": True, "action": a, "content": msg, "response": msg, "evidence_source": "memory_audit"}


from eli.execution.effectors.registry import register as _register

_register("MEMORY_FORGET", _h_memory_forget)
_register("MEMORY_STORE", _h_memory_store)
_register("SET_USER_NAME", _h_set_user_name)
_register("CLEAR_CHAT_HISTORY", _h_clear_chat_history)

_register("REFRESH_USER_INFO", _h_refresh_user_info)
_register("USER_INFO_REPORT", _h_user_info_report)
_register("USER_IDENTITY_SUMMARY", _h_user_identity_summary)
_register("PERSONAL_MEMORY_SUMMARY", _h_personal_memory)
_register("PERSONAL_MEMORY_DEEP_EXPLAIN", _h_personal_memory)

_register("MESSAGE_TIME_QUERY", _h_message_time_query)

_register("MEMORY_RECALL", _h_memory_recall)
_register("MEMORY_AUDIT", _h_memory_audit)
