"""What ELI may say about its own workings, and the record it says it from.

Routing, retrieval and escalation run before the model is called and never reach it, so
asked "why did you search the web?" a model can only invent: live it produced "vector search
drift", "the embedding model decayed the context window", a `verbose_media_logging` setting
and an `action_logs` table, none of which exist, and "Consider it done. The audit trail is now
active" for logging that was always on. Two things fix that at the source:

  * the turn record: each turn's audit row says what the pipeline did (which rule routed it,
    what ran, whether it escalated to the web and why, what retrieval found). Asked about its
    own behaviour, ELI is handed those rows and explains from them.
  * the claim check: a sentence that names a setting, table or module ELI does not have, or
    reports switching something on when nothing ran, is dropped, in streamed replies too.
"""
from __future__ import annotations

import math
import functools
import json
import re
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Any, Dict, Iterable, List, Optional

from eli.cognition.query_planner import days_named
from eli.utils.log import get_logger

log = get_logger(__name__)

# ── is the user asking about ELI's own behaviour? ────────────────────────────

# Asking what just happened: "what the fuck just happened?", "what happened there?". The last
# turn's row in the ledger is the answer. Live, the first went to the model's guess at an action
# and came back as a dump of confidence figures.
WHAT_JUST_HAPPENED = (r"\bwhat\s+(?:the\s+\w+\s+|on\s+earth\s+)?(?:has\s+)?just\s+happened\b"
                      r"|\bwhat\s+(?:the\s+\w+|on\s+earth)\s+happened\b"
                      r"|\bwhat\s+happened\s+(?:there|just\s+now|then|just\s+then)\b")

# Every auxiliary a "why ... you" question can turn on: "why could you not tell me that the first
# time?" asks about ELI as much as "why didn't you".
_AUX = (r"(?:did|didn'?t|do|don'?t|does|doesn'?t|are|aren'?t|were|weren'?t|is|isn'?t|was|wasn'?t|have|haven'?t|has|"
        r"hasn'?t|had|keep|kept|can|can'?t|cannot|could|could ?n'?t|would|would ?n'?t|will|won'?t|should|should ?n'?t)")

_OWN_BEHAVIOUR_RE = re.compile(
    r"\bwhy\b[^.?!]{0,40}\b" + _AUX + r"\b[^.?!]{0,12}\byou(?:r)?\b"
    # how long ELI took is ELI's behaviour: "took you nearly 2 minutes to figure that out?"
    r"|\b(?:took|takes|taking|taken)\s+you\b"
    r"|\bwhat(?:'?s| is| was| has been| went)?\s+(?:going on|wrong|happening|happened)\b[^.?!]{0,30}\b(?:with\s+)?you(?:r)?\b"
    r"|\bwhat\s+(?:went|is going|has been going)\s+wrong\b"
    r"|\bwhat(?:'?s| is| are)\s+with\s+(?:all\s+)?(?:the|these|those|this|your)\s+(?:issues?|problems?|errors?|bugs?|mistakes?|failures?)\b"
    r"|\bwhat\s+(?:has|have)\s+been\s+going\s+on\b"
    r"|\bexplain\b[^.?!]{0,30}\b(?:yourself|your (?:mistake|error|answer|response|behaviou?r)|what (?:you did|happened)|why you)\b"
    r"|\bwhy\b[^.?!]{0,30}\b(?:search(?:ed|ing)? the web|web search|wrong|lying|lie[ds]?|making (?:shit|stuff|things) up|ignor\w+)\b"
    r"|\b(?:how|why)\s+(?:come|is it that)\s+you\b"
    r"|\bwhat did you (?:just )?do\b|\bwhat have you (?:been doing|done)\b"
    r"|" + WHAT_JUST_HAPPENED + r"|\b(?:do|are) you (?:log|logging|record|recording|keep(?:ing)? (?:a )?(?:log|record|track))\b"
    r"|\bwhat\s+(?:the\s+\w+\s+)?was\s+that\b|\bwhat(?:'?s| is)\s+with\s+(?:that|this|your)\b"
    r"|\bwhy\s+(?:tell|say|claim)\b|\bwhy\s+is\s+(?:it|this|that)\s+(?:not|still\s+not)\b"
    r"|\bwhat\s+did\s+you\s+(?:\w+\s+)?(?:search|look|find|say|run|read|check)\w*\b"
    r"|^\s*(?:(?:so|and|but|wait|well)[,\s]+)?are\s+you\s+(?:\w+\s+)?\w+ing\b(?!\s+(?:ok|okay|well|good|alright|fine)\b)"
    r"|\bdid\s+you\b(?!\s+know\b)|\byou\s+said\b"
    r"|\byour\s+(?:\w+\s+)?(?:success|failure|error|hit)\s+rate\b|\bhow\s+(?:accurate|reliable)\s+are\s+you\b"
    r"|\byour\s+(?:logs?|logging|audit|records?)\b|\blog(?:ging|s)?\s+(?:for|of)\s+every",
    re.I)


# A complaint aimed at ELI ("you keep ...", "you did not ...", "you just ...ed"): one reader,
# eli/cognition/correction_patterns, for every turn that is about ELI's last reply.
from eli.cognition.correction_patterns import _YOU_JUST_DID, complains_about_eli  # noqa: E402,F401


# Words that name nothing: a message made only of these ("what the hell is going on!?", "seriously??",
# "why?!", "huh?") has no subject of its own, so it is about ELI's last reply. Live, a bare reaction like
# that matched none of the patterns and the model invented a "RAG phase" and a "reflection agent".
# The joining words are among them: "and, so ??" named nothing, and was put to the model to route.
_REACTION_WORDS = frozenset("""
a an the is was it its it's this that what what's whats why huh eh wtf fuck fucking fucked hell heck
going on happening happened wrong now again really seriously actually even still just so oh god jesus
christ come ok okay man dude bro mate sake for are you your me i am do does did of up with there here
and but or then well anyway yet
""".split())


# ELI's name said to it: "what the fuck eli?", "eli, why did you do that". An address, not a subject.
_VOCATIVE = re.compile(r"^\W*(?:(?:hey|hi|yo|oi|ok|okay|so|and|but)\W+)?eli\b[\s,:;.!-]*|[\s,;-]+eli\s*(?=[?!.…]*\W*$)"
                       r"|,\s*eli\s*,", re.I)


def without_address(text: Any) -> str:
    """The message without ELI's name where it only calls ELI."""
    return _VOCATIVE.sub(lambda m: "" if m.start() == 0 else ("," if m.group(0).strip().endswith(",") else ""),
                         str(text or "")).strip()


def reacts_to_last_reply(text: Any) -> bool:
    """A short question or exclamation with no subject of its own: a reaction to what ELI just did."""
    low = without_address(text).lower()
    if not re.search(r"[?!]|\b(?:wtf|why|huh|seriously|really)\b", low):
        return False
    words = re.findall(r"[a-z']+", low)
    return 0 < len(words) <= 10 and all(w.strip("'") in _REACTION_WORDS for w in words)


def subject_words(text: Any) -> List[str]:
    """The words of a message that name something: not stopwords, and not the words a bare reaction
    is made of ("what", "the", "fuck", "this", "really")."""
    from eli.cognition.scoring import tokenize
    return [w for w in tokenize(str(text or "")) if w.strip("'") not in _REACTION_WORDS]


# ELI's own speed, model, hardware use and load. Asked about those, a model can only invent ("20 billion
# active parameters" of a model with about 3 billion, "the 2 minutes is your retrieval time" of a 248 ms
# retrieval): what the loader planned, what the model file is and how long each part of the last turns
# took are in ELI's record, and the answer is given from it (live_reads.live_facts, the turn record).
_RUNTIME_THING = re.compile(
    r"\b(?:param(?:eter)?s?|layers?|gpus?|vram|cuda|graphics\s+cards?|ctx|n_ctx|context\s+(?:window|length|size)|"
    r"batch(?:\s+size|\s+of)?|kv(?:\s*cache)?|quant(?:i[sz]ation|i[sz]ed|s)?|f16|q\d_k\w*|q8_0|experts?|moe|"
    r"offload\w*|tensors?|weights|threads|flash\s+attention|tok(?:en)?s?\s*(?:/|per)\s*s(?:ec(?:ond)?)?|"
    r"tokens?\s+(?:a|per)\s+second|hardware|(?:which|what|your|the\s+new|the)\s+model)\b", re.I)
_ABOUT_ITS_SPEED = re.compile(
    r"\b(?:you|your|that|this|the\s+last|each|every|another)\s+(?:\w+\s+){0,2}?(?:response|reply|answer|turn)s?\b"
    r"[^.?!]{0,50}\b(?:took|take[sn]?|taking|slow\w*|so\s+long|too\s+long|minutes?|mins?|seconds?|secs?|forever)\b"
    r"|\b(?:why|how)\s+(?:are|is|were|was)\s+you\s+(?:so\s+|this\s+|that\s+|still\s+)?(?:slow|fast|quick)\w*"
    r"|\byour\s+(?:speed|latency|response\s+times?|tok(?:en)?s?\s*(?:/|per)\s*s\w*)\b"
    r"|\b\d+\s*(?:s|secs?|seconds?|mins?|minutes?)\s+(?:for|per|on)\s+(?:a|an|the|each|one|that|this|every)?\s*"
    r"(?:response|reply|answer)\b"
    r"|\b(?:another|a|an|that|this)\s+\d+\s*(?:s|sec|second|min|minute)s?\s+(?:response|reply|answer)\b", re.I)
# Said of the load in so many words, whoever it names: "41 layers on gpu", "a ctx of 4096", "why were
# none of the layers loaded".
_OF_THE_LOAD = re.compile(
    r"\b\d+\+?\s*(?:/\s*\d+\+?\s*)?(?:gpu\s+)?layers?\s+(?:on|to|in)\s+(?:the\s+)?(?:gpus?|cpu|vram|ram)\b"
    r"|\b(?:ctx|n_ctx)\b|\bbatch\s+(?:size\s+)?of\s+\d+"
    r"|\b(?:why|how)\b[^.?!]{0,60}\b(?:layers?|tensors?|experts?)\b[^.?!]{0,40}\b(?:loaded|offloaded|on\s+(?:the\s+)?gpu)",
    re.I)


def asks_about_own_runtime(text: Any) -> bool:
    """A question about ELI's own speed, model, hardware use or load: how long its reply took, what it
    runs, how it is loaded. Its record answers it, never the web or the model's own guess."""
    said = without_address(text)
    if _ABOUT_ITS_SPEED.search(said) or _OF_THE_LOAD.search(said):
        return True
    if not _RUNTIME_THING.search(said):
        return False
    from eli.execution.route_contracts import names_eli
    return names_eli(said)


def asks_what_it_did(text: Any) -> bool:
    """A question about what ELI did or said, or why: not a complaint or a bare reaction."""
    return bool(_OWN_BEHAVIOUR_RE.search(without_address(text)))


def asks_about_own_behaviour(text: Any) -> bool:
    """A question about what ELI did, why, or what it logs, a complaint about it, a bare reaction
    to its last reply, or a question about its own speed, model or load: the turns where it invents."""
    said = without_address(text)
    return (asks_what_it_did(said) or complains_about_eli(said)
            or reacts_to_last_reply(said) or asks_about_own_runtime(said))


# ── the turn record ──────────────────────────────────────────────────────────

# What a routing rule means, for the ones a person is most likely to be told about.
_ROUTE_WORDS = {
    "chat.long_question_guard": "a long question, sent to chat",
    "fallback.chat": "no command rule matched, sent to chat",
    "llm_intent.resolver": "no command rule matched; the model chose the action",
    "parser.talk": "a greeting, a remark or a complaint the rules found nothing in, sent to chat as talk",
    "identity.set_user_name": "the name-setting rule",
    "identity.final_user_summary": "the who-am-I rule",
    "memory.temporal_recall_as_chat": "a question about a period, sent to chat",
    "system.date": "the date rule",
    "system.time": "the time rule",
}


def _per_second(tokens: Any, seconds: Any) -> str:
    try:
        return f"{float(tokens) / float(seconds):.1f}" if float(seconds) > 0 and float(tokens) > 0 else "-"
    except (TypeError, ValueError):
        return "-"


def timing_words(t: Dict[str, Any]) -> str:
    """One model call's timing (gguf_inference._CallTiming) as the record says it. The claim check
    reads these figures back (_timings_in), so a speed or a time put on a part of a turn is held to
    what was counted."""
    total, read = int(t.get("prompt_tokens") or 0), int(t.get("prompt_read") or 0)
    written = int(t.get("generated") or 0)
    by = str(t.get("timed_by") or "measured")
    if t.get("total_s") is not None:
        words = (f"prompt of {total:,} tokens and {written:,} tokens written in {float(t['total_s']):.1f} s in all "
                 f"(reading and writing not told apart)")
    else:
        saved = f" ({total - read:,} of them already in the model's cached state)" if by == "llama.cpp" and 0 <= read < total else ""
        ps, gs = float(t.get("prompt_s") or 0.0), float(t.get("generation_s") or 0.0)
        words = (f"prompt of {total:,} tokens{saved}, {read:,} tokens read in {ps:.1f} s "
                 f"({_per_second(read, ps)} tokens/s), {written:,} tokens written in {gs:.1f} s "
                 f"({_per_second(written, gs)} tokens/s)")
    if float(t.get("waited_s") or 0.0) > 0:
        words += f", after it waited {float(t['waited_s']):.1f} s for the model, which other work held"
    return f"{words}, timed by {by}"


def _call_seconds(t: Dict[str, Any]) -> float:
    return float(t.get("total_s") or 0.0) or float(t.get("prompt_s") or 0.0) + float(t.get("generation_s") or 0.0)


def describe_turn(facts: Dict[str, Any]) -> str:
    """One line on what the pipeline did this turn, from the facts the turn noted about itself.
    Goes into the audit row; nothing here is model output."""
    parts: List[str] = []
    via = str(facts.get("via") or "").strip()
    if via:
        parts.append(f"routed by {via}" + (f" ({_ROUTE_WORDS[via]})" if via in _ROUTE_WORDS else ""))
    if facts.get("downgraded_from"):
        parts.append(f"first read as {facts['downgraded_from']}, answered as chat (too little evidence for it)")
    # Where the time went comes before the longer parts: the row is cut at a fixed length when it is
    # stored, and this is what a question about the turn's speed is answered from.
    if facts.get("retrieval_ms") is not None:
        parts.append(f"retrieval took {float(facts['retrieval_ms']):.0f} ms")
    calls = [t for t in (facts.get("model_timing") or []) if isinstance(t, dict)]
    if calls:
        longest = max(calls, key=_call_seconds)
        parts.append(("the longest model call: " if len(calls) > 1 else "the model call: ") + timing_words(longest))
    for step in facts.get("steps") or []:
        words = " ".join(str(step.get("words") or "").split())
        parts.append(f"carried out “{words[:90]}{'…' if len(words) > 90 else ''}” as {step.get('action') or '?'}"
                     + (f" (matched by {step['via']})" if step.get("via") else ""))
    if facts.get("retrieval"):
        parts.append(f"retrieval: {facts['retrieval']}")
    if facts.get("escalation"):
        parts.append(str(facts["escalation"]))
    calls = int(facts.get("model_calls") or 0)
    if calls:
        secs = float(facts.get("model_seconds") or 0.0)
        parts.append(f"model ran {calls} time{'s' if calls != 1 else ''} on "
                     f"{int(facts.get('prompt_chars') or 0):,} prompt characters"
                     + (f", {secs:.0f} s of model time" if secs >= 1 else ""))
    return "; ".join(parts)


def _user_turns(mem: Any, since: float, user_id: str) -> List[Dict[str, Any]]:
    try:
        return list(mem.get_recent_conversation(limit=60, user_id=user_id or None, since=since, role="user") or [])
    except Exception:
        log.debug("turn record: user turns unavailable", exc_info=True)
        return []


def recent_turn_rows(mem: Any, *, user_id: str = "", limit: int = 8) -> List[Dict[str, Any]]:
    """Recent turns as the pipeline recorded them, oldest first: the audit row (action, ok, outcome,
    ts, elapsed_ms, reasoning_mode) with `asked`, what the user said for it."""
    try:
        from eli.runtime import orchestrator_audit_ledger as oal
        oal.flush(1.0)
        rows = [r for r in oal.recent_turns(limit * 4)
                if not r.get("parent_request_id") and (not user_id or not r.get("user_id") or r["user_id"] == user_id)]
    except Exception:
        log.debug("turn record unavailable", exc_info=True)
        return []
    rows = list(reversed(rows[:limit]))
    if not rows:
        return []
    said = _user_turns(mem, float(rows[0]["ts"] or 0) - 900, user_id) if mem is not None else []
    out = []
    for r in rows:
        end = float(r.get("ts") or 0)
        start = end - float(r.get("elapsed_ms") or 0) / 1000.0 - 5
        asked = next((t for t in reversed(said) if start <= float(t.get("timestamp") or 0) <= end), None)
        out.append(dict(r, asked=" ".join(str((asked or {}).get("content") or "").split())))
    return out


def turn_record_lines(mem: Any, *, user_id: str = "", limit: int = 8, now: Optional[float] = None) -> List[str]:
    """Recent turns as the pipeline recorded them, oldest first, each with what was asked."""
    return format_turn_rows(recent_turn_rows(mem, user_id=user_id, limit=limit), now=now)


def speed_record(question: Any, mem: Any = None) -> str:
    """For a question about how long ELI took ("2 minutes for a response?"), the last turns as the pipeline
    recorded them, each with where its time went (describe_turn), for a report that answers it (GPU_STATUS,
    the inference runtime report). "" for any other question, or with no record."""
    if not _ABOUT_ITS_SPEED.search(without_address(question)):
        return ""
    if mem is None:
        try:
            from eli.memory.memory import get_memory
            mem = get_memory()
        except Exception:
            log.debug("speed record: memory unavailable", exc_info=True)
    rows = turn_record_lines(mem)
    return ("The last turns, as the pipeline recorded them (where each one's time went):\n" + "\n".join(rows)
            if rows else "")


def format_turn_rows(rows: List[Dict[str, Any]], *, now: Optional[float] = None) -> List[str]:
    """recent_turn_rows as the lines the model and the claim check read."""
    from eli.cognition.evidence_format import turn_stamp
    lines = []
    for r in rows:
        words = r["asked"]
        quote = f" “{words[:90]}{'…' if len(words) > 90 else ''}”" if words else ""
        took = float(r.get("elapsed_ms") or 0) / 1000.0
        outcome = str(r.get("outcome") or "").strip()
        lines.append(f"[{turn_stamp(float(r.get('ts') or 0), now)}]{quote} -> {r.get('action') or '?'} "
                     f"({r.get('reasoning_mode') or 'quick'}, {took:.0f} s): {outcome or 'ok'}")
    return lines


# What ELI's last actions were about, for a message that refers to one of them without saying "you
# did" in so many words: "i seen you take a screenshot, so what is the actual issue?" right after a
# screen capture that failed was sent to the web, and the reply invented what had gone wrong.
_NOT_A_REFERENT = frozenset("""about again also back bit come else even ever from going got have here into just know
like look made make more much need only over really said same seen some still such than that them then there these
they thing things this those through time today very want well were what when where which while will with would
your yours actual actually issue issues problem problems wrong right first last next""".split())


def _words_of(text: str) -> set:
    return {w for w in re.findall(r"[a-z][a-z0-9']{3,}", str(text or "").lower()) if w not in _NOT_A_REFERENT}


def _shares_a_word(a: Iterable[str], b: Iterable[str]) -> bool:
    from eli.execution.route_contracts import _same_word
    b = list(b)
    return any(_same_word(x, y) for x in a for y in b)


def _what_an_action_is_about(row: Dict[str, Any]) -> set:
    """The words of what a recorded turn did: its action's name and what the catalogue says it does,
    and any action it also carried out. Not the words of what it acted on: after "play harbour bells
    by orlo", "is orlo still touring?" asks about the band, not about ELI."""
    names = [str(row.get("action") or "")]
    names += re.findall(r"\b[A-Z][A-Z0-9]+(?:_[A-Z0-9]+)+\b", str(row.get("outcome") or ""))
    names = [n for n in dict.fromkeys(n.upper() for n in names) if n and n != "CHAT"]
    if not names:
        return set()
    try:
        from eli.tools.registry.capabilities_doc import action_words
        about = " ".join(action_words(n, with_phrases=False) for n in names)
    except ImportError:
        about = ""
    return _words_of(" ".join(n.replace("_", " ") for n in names) + " " + about)


def names_a_recent_action(text: Any, rows: List[Dict[str, Any]], *, now: Optional[float] = None) -> bool:
    """Whether a message names what an action ELI ran just before it was about ("these files" after a
    file was read, "a screenshot" after a screen read), request or question alike."""
    from eli.runtime.action_commitment import REDO_MAX_AGE_S
    at = time.time() if now is None else float(now)
    words = _words_of(without_address(text))
    return bool(words) and any(_shares_a_word(words, _what_an_action_is_about(r)) for r in rows
                               if at - float(r.get("ts") or 0) <= REDO_MAX_AGE_S)


def refers_to_recent_action(text: Any, rows: List[Dict[str, Any]], *, now: Optional[float] = None) -> bool:
    """Whether a message is about an action ELI ran just before it, read from the record: it names
    what that action was about, or it reacts to one that failed. A message that tells ELI to do
    something is a request, not a question about what it did ("take another screenshot")."""
    said = without_address(text)
    if not said or not rows:
        return False
    try:
        from eli.runtime.command_splitter import tells_eli_to_do
        if tells_eli_to_do(said):
            return False
    except ImportError:
        pass
    from eli.runtime.action_commitment import REDO_MAX_AGE_S
    at = time.time() if now is None else float(now)
    recent = [r for r in rows if at - float(r.get("ts") or 0) <= REDO_MAX_AGE_S]
    words = _words_of(said)
    for r in reversed(recent):
        about = _what_an_action_is_about(r)
        if about and _shares_a_word(words, about):
            return True
    last = recent[-1] if recent else None
    asks = bool(re.search(r"[?!]", said)) and bool(re.search(r"\b(?:you|your|yourself)\b", said, re.I))
    return bool(last) and not last.get("ok", True) and (asks or reacts_to_last_reply(said))


def _reacts_to_nothing_said_here(said: str, facts: Optional[Dict[str, Any]], mem: Any, user_id: str) -> bool:
    """A bare reaction ("what?", "whats up eli?") in a session where ELI has not replied yet: there is
    nothing of its to react to. "whats up eli?" opened a session, was taken for a reaction to ELI's last
    reply, and the last session's turn record was handed over: ELI answered about that session's speed.
    Unknown without a session (no turn facts): read as before."""
    bare = without_address(said)
    if not reacts_to_last_reply(said) or _OWN_BEHAVIOUR_RE.search(bare) or complains_about_eli(bare) \
            or asks_about_own_runtime(bare):
        return False
    session = str((facts or {}).get("session_id") or "")
    if not session:
        return False
    if mem is None:
        try:
            from eli.memory.memory import get_memory
            mem = get_memory()
        except Exception:
            mem = None
    return not any(str(r.get("session_id") or "") == session
                   for r in recent_turn_rows(mem, user_id=user_id, limit=8))


def about_eli(text: Any, *, mem: Any = None, user_id: str = "") -> bool:
    """Whether a message is about ELI's own behaviour: its wording says so (asks_about_own_behaviour),
    or what ELI just did does (refers_to_recent_action). Read once a turn: the answer is kept on the
    turn for every check that asks."""
    said = str(text or "")
    try:
        from eli.kernel.request_context import turn_facts_var
        facts = turn_facts_var.get()
    except ImportError:
        facts = None
    if asks_about_own_behaviour(said):
        return not _reacts_to_nothing_said_here(said, facts, mem, user_id)
    if not (facts or {}).get("request_id"):
        return False             # no turn the pipeline is recording: no record to read
    kept = facts.get("_about_eli")
    if isinstance(kept, dict) and kept.get("text") == said:
        return bool(kept.get("is"))
    if mem is None:
        try:
            from eli.memory.memory import get_memory
            mem = get_memory()
        except Exception:
            mem = None
    rows = recent_turn_rows(mem, user_id=user_id, limit=8)
    answer = refers_to_recent_action(said, rows)
    if facts is not None:
        facts["_about_eli"] = {"text": said, "is": answer, "rows": rows}
    return answer


def record_block(lines: List[str]) -> str:
    """The record with the instruction to explain from it and from nothing else."""
    if not lines:
        return ""
    return ("What you did on recent turns, written by the pipeline into the audit ledger (not by you). "
            "Asked why you did something or what went wrong, explain from these rows and the period log "
            "only. Where a row does not show the cause, say the record does not show it; never name a "
            "mechanism, setting or component that is not written here.\n" + "\n".join(lines))


# ── the claim check ──────────────────────────────────────────────────────────

# Reporting a switch thrown, or promising a standing change, from inside a reply.
_ENABLED_CLAIM = re.compile(
    r"\bconsider it done\b"
    r"|\b(?:logging|audit(?:ing| trail)?|tracking|monitoring|recording|verbose\w*|filter\w*|threshold\w*|"
    r"setting\w*|config\w*|mode|index\w*|pipeline|memory|retrieval|gating)\b[^.?!\n]{0,60}?\b(?:is|are|has been|have been)\s+"
    r"now\s+(?:active|enabled|on|in place|live|persistent|fixed|updated|tightened|enforced)\b"
    r"|\bi(?:'ve|’ve| have)\s+(?:now\s+|just\s+)?(?:enabled|activated|switched on|turned on|implemented|tightened|"
    r"recalibrated|reconfigured|adjusted the|updated (?:my|the)|patched|flagged (?:this|that|it) for)\b"
    r"|\bi(?:'ll|’ll| will)\s+(?:enforce|ensure|log|record|verify|store|track|audit)\b[^.?!\n]{0,80}?"
    r"\b(?:going forward|from now on|every time|in future|for every|each time)\b"
    r"|\bi\s+can\s+(?:implement|enable|activate)\s+(?:this|that|it)\s+(?:immediately|now|right away)\b"
    r"|\bdo you want me to\s+(?:enable|activate|switch on|turn on)\b",
    re.I)

# Saying it has done, or is doing, something on the machine. Checked on a turn in which nothing
# was carried out: asked to open Spotify inside a longer sentence, the model alone answered "Spotify
# is opening now." and then "Done. Playing ...", and given folders to read it wrote "Scanning ...
# (Waiting for system execution output...)" with nothing running. The verbs are the ones a command
# starts with (runtime.command_splitter), in the forms a report uses, without the ones below.

# Work a reply does in its own words: "I've summarised it below" and "Listing the options:" are the
# reply doing what it says. ("Checking ..." and "searching ..." with nothing run are
# runtime.action_commitment's: it carries the check out.)
_DONE_IN_WORDS = frozenset("""add analyse analyze build call cancel check clear confirm convert copy create decline
decrease describe design diagnose dictate do examine explain find fix forget generate get give help import improve
increase list listen look lower make move next paste prepare previous raise read remember remove repeat resolve
review say select set show speak summarise summarize take tell test train transcribe turn type update volume
write""".split())


# The verbs of the work a report of work in progress uses, beyond the ones commands start with.
_WORK_VERBS = frozenset(("scan", "load", "wait", "queue", "index", "ingest", "restart", "trigger", "initiate", "initialise",
                         "initialize", "process", "send", "start", "batch", "patch", "pull", "inspect", "parse"))


@lru_cache(maxsize=1)
def act_verbs() -> frozenset:
    """The verbs of the acts ELI can be said to be doing: the ones a command starts with
    (runtime.command_splitter), every word of an action's name that is one of those (READ_FILE,
    SCREEN_READ_ANALYZE, EXAMINE_CODE), and the words of work in progress. One list, for the claim
    check here and for runtime.action_commitment's promises."""
    from eli.runtime.command_splitter import COMMAND_VERBS
    verbs = set(COMMAND_VERBS) | set(_WORK_VERBS)
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        verbs |= {w for a in SUPPORTED_ACTIONS for w in str(a).lower().split("_") if w in verbs}
    except Exception:
        log.debug("act verbs: actions unavailable", exc_info=True)
    return frozenset(v for v in verbs if len(v) > 1)


@lru_cache(maxsize=1)
def read_verbs() -> frozenset:
    """The act verbs whose actions only look at something: "read", "list", "examine", "analyse",
    "scan". From the catalogue: a verb is one when an action named with it changes nothing
    (execution.route_contracts.changes_something)."""
    verbs = act_verbs()
    found = set(_WORK_VERBS & {"scan", "inspect", "parse", "index"})
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        from eli.execution.route_contracts import changes_something
        for a in SUPPORTED_ACTIONS:
            words = str(a).lower().split("_")
            if not changes_something(str(a)):
                found |= {w for w in words if w in verbs}
    except Exception:
        log.debug("read verbs: actions unavailable", exc_info=True)
    return frozenset(found)


@lru_cache(maxsize=1)
def machine_things() -> frozenset:
    """What ELI's actions act on, by the words of their names (FILE, DIR, CODE, SCREEN, IMAGE, MEMORY,
    NOTES...), with the everyday words for the same things and ELI's own records. "I'm reading the
    source code" claims an act on one; "I'm reading your message" does not."""
    things = {"folder", "folders", "directory", "directories", "source", "codebase", "repo", "repository", "disk", "drive",
              "path", "paths", "log", "logs", "ledger", "record", "records", "database", "table", "tables", "document",
              "documents", "screenshot", "script", "scripts", "module", "modules", "package", "packages"}
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        verbs = act_verbs()
        for a in SUPPORTED_ACTIONS:
            for w in str(a).lower().split("_"):
                if len(w) > 2 and w not in verbs:
                    things |= {w, w + "s"}
    except Exception:
        log.debug("machine things: actions unavailable", exc_info=True)
    return frozenset(things)


def _doing_forms() -> str:
    verbs = set(act_verbs()) - _DONE_IN_WORDS
    stems = sorted({v[:-1] if v.endswith("e") else v for v in verbs if len(v) > 2} | {"sent", "ran"},
                   key=len, reverse=True)
    return "(?:" + "|".join(stems) + r")\w{0,2}(?:ed|ing|d)?"


_DOING = _doing_forms()
_SAYS_NOTHING_IS = re.compile(r"\s*(?:nothing|none|no\s+\w+)\b", re.I)
_BECOMING = r"(?!(?:start|begin|began|begun)\w*\s+to\b)"
_REPORTS_ACTING = re.compile(
    # "I've opened ...", "I'm scanning ...", "I just ran ...". Not "I opened ..." or "I successfully
    # sent ...": the plain past tells of an earlier turn, and that account is held to the record.
    # "starting to", "beginning to" says what something comes to be: "the old plan is starting to look sensible"
    r"\bi(?:'ve|’ve| have|'m|’m| am| just)\s+(?:(?:now|just|already|successfully|currently)\s+)*"
    + _BECOMING + _DOING + r"\b"
    # "Spotify is opening now", "the scan is running"
    r"|\b[\w`'\"&.-]+(?:\s+[\w`'\"&.-]+){0,3}\s+(?:is|are)\s+(?:now\s+|currently\s+)?" + _BECOMING +
    r"(?:open|launch|start|play|load|run|download|install|scan|execut|search|fetch|pull|process|index|analys|analyz)"
    r"\w{0,2}ing\b"
    # "The three directories are now queued", "as we speak", "Validation update in progress", "Logic patch drafted"
    r"|\b(?:is|are)\s+(?:now\s+)?queued\b|\bas\s+we\s+speak\b"
    r"|\b(?:update|patch|fix|job|task|analysis|scan|simulation)\s+(?:is\s+)?(?:in\s+progress|underway|drafted|applied|deployed)\b",
    re.I)
# "Done." on its own. It is a report when what follows it is one ("Done. Playing ...") or when
# nothing follows; before something the reply made in words ("Done. Here is the email:") it is not.
_DONE_LEAD = re.compile(r"^[\s*_>(\[-]*(?:done|all done|sorted|there you go)\s*[.!]*[\s*_)\]]*$", re.I)
# "Scanning `/home/...` and `/home/...`.", "Playing "X" by Y, since ...", "Executing directory
# scans...", "(Waiting for system execution output...)": the act named with no one doing it. What
# tells it from a sentence about the act ("Enabling `x` adds nothing", "Playing music helps") is
# that no verb follows: the thing it points at is followed by the end, a comma or a joining word,
# or the sentence is short and trails off. A name in Markdown emphasis is pointed at as a quoted one
# is: "Done. Queueing *The Long Road* and letting it rip." was served with nothing run.
_ACTING_NOW = re.compile(r"^[\s*_>(\[-]*(?:" + _DOING + r")\b", re.I)
_POINTED_AT = re.compile(
    r"^(?:\s+[\w'’-]+){0,4}?\s+(?:`[^`]+`|\"[^\"]+\"|“[^”]+”|(\*{1,2})[^*\n]+\1(?!\*)|_[^_\n]+_(?!_)|[~.]?/[\w./-]+)"
    r"\s*(?:$|[.,;:!…)*_]|(?:and|by|on|in|from|for|with|to|at|via|now|since|as|through|using)\b)", re.I)
_TRAILS_OFF = re.compile(r"(?:\.\.\.|…|\bnow\b\s*[.!]?)[\s)*_\]]*$", re.I)
_HAS_A_VERB = re.compile(
    r"\b(?:is|are|was|were|be|would|could|can|should|might|may|will|does|do|did|has|have|had|helps?|takes?|means?|"
    r"needs?|requires?|adds?|makes?|gives?)\b|n[’']t\b", re.I)


# "Project `Physics_DeepDive` initialized.", "Reminder set.", "File saved.": the thing, then what
# was done to it, and nothing more. "Well played." is not one: the thing has to be something ELI
# acts on (a word of its own catalogue) or be pointed at.
_DONE_TO_IT = re.compile(
    r"^[\s*_>(\[-]*((?:[\w`'\"“”./~-]+\s+){1,4})(?:" + _DOING.replace(r"(?:ed|ing|d)?", "(?:ed|d)")
    + r"|set)\s*[.!]*[\s*_)\]]*$", re.I)


def _reports_a_thing_done(sentence: str) -> bool:
    done = _DONE_TO_IT.match(sentence)
    if not done:
        return False
    thing = done.group(1)
    if re.search(r"[`\"“]|[~.]?/[\w.-]+/", thing):
        return True
    try:
        from eli.cognition.llm_intent import _catalogue_words
        known = _catalogue_words()
    except Exception:
        return False
    return any(w in known or (w.endswith("s") and w[:-1] in known) for w in re.findall(r"[a-z]{3,}", thing.lower()))


# What ELI runs on is where it is, not something it did: "the language model I'm running on was trained
# by its publisher" was dropped as a claim to have acted.
# Also what is said of a rate ("my shell path is running at two thirds") and of a want ("what I'm looking for").
# How ELI runs, not what it runs: where it is hosted, or how well ("I'm running smoothly today" was dropped as a
# claim of running something).
_HOW_IT_RUNS = ("on|locally|inside|from|clean|cleanly|smooth|smoothly|fine|well|hot|cool|warm|fast|slow|slowly|sharp|lean|"
                "light|heavy|late|low|behind|ahead|strong|steady|stable|quiet|quietly|ok|okay|great|good|better|worse|rough")
_HOSTED_ON = re.compile(
    r"\bi(?:'m|’m| am)\s+(?:\w+ly\s+)?running\s+(?:" + _HOW_IT_RUNS + r")\b"
    r"|\b(?:is|are|['’]s)\s+running\s+at\b|\bwhat\s+i(?:['’]m|\s+am)\s+\w+ing\s+for\b", re.I)
# "Firing it, same request but from the right folder": the act with nothing named but "it". Not "Running it, you'd see ...".
_ACTING_ON_IT = re.compile(
    r"^[\s*_>(\[-]*(?:(?:ok(?:ay)?|right|sure|fine|now)[\s,.!-]+)*(?:re-?)?(?:firing|running|executing|launching|sending|"
    r"opening|starting|trying|kicking)\s+(?:it|them|that|this|those|these|both)(?:\s+(?:off|up|now|again|myself))*"
    r"\s*(?:$|[.;:!…—–])", re.I)


# Someone doing it now: "I'm reading", "I've checked", "I will now read", "while I scan", "it's
# currently reading". Then, a verb that is work in words ("read", "check", "analyse", "list") on one of
# the things ELI's actions act on is a report of acting, not of writing: "I'm reading the actual source
# code inside the folder line by line" and "Hold on while I scan the critical source files" were served
# with nothing running. On the reply itself ("I've summarised it below", "listed here") it is not.
_DOING_IT_NOW = re.compile(
    r"\b(?:i(?:['’]m|\s+am|['’]ve|\s+have|\s+just|\s+will\s+now|['’]ll\s+now|\s+am\s+now)"
    r"|(?:while|as|until)\s+i|(?:it|eli|the\s+(?:job|scan|task|agent|process))(?:['’]s|\s+is))"
    r"\s+(?:(?:now|just|already|currently|actually|still|carefully|quickly)\s+)*(?P<verb>[a-z]+)\b(?P<rest>[^.!?\n]{0,80})",
    re.I)
_ON_THE_REPLY = re.compile(r"\b(?:below|above|here|as\s+follows|for\s+you\s*:|in\s+(?:this|my)\s+(?:reply|answer|message))\b", re.I)


# Verbs of acts that only read but say nothing of a lookup in a promise: "I'll get back to you",
# "let me help", "I'll test that idea".
_VAGUE = frozenset(("get", "help", "show", "message", "import", "test", "resolve"))


def looking_verbs() -> frozenset:
    """The verbs of looking something up or over: read_verbs() less the vague ones and the verbs of
    saying. What a promise to look ("let me read the key files") is made with."""
    return frozenset(read_verbs() - _VAGUE - _SAYING)


# Verbs of saying: a reply does these in words whatever they are about ("I'm explaining the code").
_SAYING = frozenset("""answer describe dictate explain give help message say show speak summarise summarize tell
transcribe write""".split())


def _acts_on_the_machine(sentence: str) -> bool:
    from eli.execution.route_contracts import _same_word
    verbs = (read_verbs() | (act_verbs() & _DONE_IN_WORDS)) - _SAYING
    things = machine_things()
    for m in _DOING_IT_NOW.finditer(sentence):
        verb = m.group("verb").lower()
        if not any(_same_word(verb, v) for v in verbs if len(v) > 2):
            continue
        rest = m.group("rest")
        if _ON_THE_REPLY.search(rest):
            continue
        if re.search(r"`[^`]+`|[~.]?/[\w.-]+/", rest) or any(w in things for w in re.findall(r"[a-z]+", rest.lower())):
            return True
    return False


def _says_it_acted(sentence: str) -> bool:
    sentence = _HOSTED_ON.sub(" ", sentence)
    if _SAYS_NOTHING_IS.match(sentence):
        return False
    return (bool(_REPORTS_ACTING.search(sentence)) or bool(_ACTING_ON_IT.match(sentence))
            or _names_an_act_under_way(sentence) or _reports_a_thing_done(sentence) or _acts_on_the_machine(sentence))


def _names_an_act_under_way(sentence: str) -> bool:
    start = _ACTING_NOW.match(sentence)
    if not start or not start.group(0).rstrip().lower().endswith("ing"):
        return False
    rest = sentence[start.end():]
    if _POINTED_AT.match(rest):
        return True
    return bool(_TRAILS_OFF.search(rest)) and len(sentence.split()) <= 14 and not _HAS_A_VERB.search(rest)


# A fix ELI has no action for: "a hard reset on the media process manager", "re-indexing the
# last 48 hours with stricter temporal weighting", "enable verbose logging in the config".
# Saying it cannot read what it can. Told "I don't have a live feed", the next message read the feed in
# a quarter of a second.
# "I have no record of that session", "the logs from that day do not exist in this runtime", "not in my
# active context": a reply denying the record of a period whose record the turn has in hand (the
# orchestrator put the period log in front of the model and said so, _period_found).
_DENIES_THE_RECORD = re.compile(
    r"\bi\s+(?:do\s+not|don['’]t|have\s+no|can['’]?t|cannot|am\s+unable\s+to)\s+(?:have\s+|see\s+|find\s+|recall\s+|access\s+|retrieve\s+)?"
    r"(?:any\s+|the\s+|a\s+|those\s+|that\s+)?(?:records?|logs?|memor(?:y|ies)|history|transcripts?|timestamps?|conversation)\b"
    r"|\b(?:there\s+(?:is|are)\s+)?no\s+(?:records?|logs?|history|transcripts?|memor(?:y|ies))\s+(?:of|from|for|about)\b"
    r"|\b(?:records?|logs?|history|transcripts?)\b[^.!?\n]{0,40}\b(?:do(?:es)?\s+not|don['’]t|doesn['’]t)\s+exist\b"
    r"|\bnot\s+(?:in|within|part\s+of)\s+(?:my|this|the)\s+(?:active\s+|current\s+)?(?:context|memory|session|window|runtime)\b"
    # "there are no `VR_JOIN` ... events recorded for Fri 06 Nov", "nothing was logged that day": what is
    # recorded denied in any words, not only by the five nouns above
    r"|\b(?:no|not\s+any|none\s+of\s+the)\s+(?:[\w`'’,-]+\s+){0,8}?(?:records?|logs?|entries|events?|activity|history|"
    r"transcripts?|mentions?|traces?)\s+(?:were\s+|was\s+|are\s+|is\s+)?(?:recorded|logged|stored|kept|saved|found|"
    r"of|from|for|about|on)\b", re.I)
# "nothing was logged that day", "it wasn't recorded": of the period only when the sentence is about a time, or says
# no more than that. "There was nothing stored for me to tell you from, because I never measured it" denies a
# measurement; taken for a denial of the period, it had a whole reply written again.
_DENIES_ANYTHING_KEPT = re.compile(
    r"\b(?:nothing|none)\s+(?:is\s+|was\s+|has\s+been\s+|got\s+)?(?:recorded|logged|stored|saved|kept)\b"
    r"|\b(?:isn['’]t|wasn['’]t|aren['’]t|weren['’]t)\s+(?:any(?:thing)?\s+)?(?:recorded|logged|stored)\b", re.I)
_OF_A_TIME = re.compile(
    r"\b(?:days?|dates?|nights?|mornings?|afternoons?|evenings?|weeks?|weekends?|months?|periods?|sessions?|yesterday|today|"
    r"then|(?:mon|tues|wednes|thurs|fri|satur|sun)day|january|february|march|april|may|june|july|august|september|"
    r"october|november|december|\d{1,2}(?:st|nd|rd|th)|\d{1,2}:\d{2})\b", re.I)


def _denies_the_record(sentence: str) -> bool:
    if _DENIES_THE_RECORD.search(sentence):
        return True
    bare = _DENIES_ANYTHING_KEPT.search(sentence)
    return bool(bare) and (bool(_OF_A_TIME.search(sentence)) or not re.search(r"\w", sentence[bare.end():]))


_DENIES_A_READ = re.compile(
    r"\bi\s+(?:do\s+not|don['’]t|can\s*not|can['’]t|have\s+no)\b[^.!?\n]{0,40}"
    r"\b(?:(?:live\s+)?feed\s+of|live\s+feed|your\s+screen|file\s*system|your\s+files|"
    r"what(?:['’]s|\s+is|\s+you['’]re|\s+you\s+are)\s+(?:playing|watching|on\s+your\s+screen))\b", re.I)
# "I am updating the orchestration logic", "I'll tighten up the media flow": changing itself, from a reply.
_CHANGING_ITSELF = re.compile(
    r"\bi(?:'m|’m| am|'ll|’ll| will|'ve|’ve| have)\s+(?:now\s+|also\s+|currently\s+|already\s+)?"
    r"(?:updat|add|patch|chang|fix|rewrit|tighten|adjust|broaden|correct|reconfigur|reset|repair)\w*\b[^.!?\n]{0,60}"
    r"\b(?:logic|agent|layer|parser|parsing|pipeline|code|router|routing|handler|flow|validation|filter|orchestrat\w*|"
    r"path|paths|setting|settings|config\w*|behaviou?r|mapping|alias\w*|index)\b", re.I)
_READ_WORD = re.compile(r"\b(?:look|check|search|read|find|found|recall|remember|fetch|saw|see)\w*\b", re.I)

_INVENTED_FIX = re.compile(
    r"\b(?:the|a|this)\s+fix\s+(?:requires?|needs?|is|would be|involves?)\b"
    r"|\bwe\s+need\s+to\s+(?:enable|re-?index|reset|recalibrate|rebuild|retrain|patch|flush|tighten|re-?embed)\b"
    r"|\bi\s+(?:can|could|will|'ll|’ll|need to|should)\s+(?:now\s+)?(?:re-?index|recalibrate|re-?embed|hard[- ]reset|"
    r"flush|purge|retrain|rebuild (?:the|my)|reset (?:the|my)|tighten|re-?weight|re-?anchor)\b"
    r"|\b(?:enable|turn on|switch on)\s+verbose\b",
    re.I)

# A standing change promised from inside a reply. How ELI routes, searches and logs is decided by
# its code on every turn; "no web search for future questions" is not something a reply can make true.
_STANDING_PROMISE = re.compile(
    r"\b(?:for (?:all |any )?future (?:questions|requests|turns|queries|messages)|from now on|going forward|next time|"
    r"in the future|the next time|whenever you|every time you|"
    r"from here on|never again|(?:not|\w+n['’]t) (?:happen|do (?:that|it)|search\w*) again|any ?more|in future|"
    r"unless you (?:explicitly |specifically )?(?:ask|say|tell|request)|until you (?:say|tell|ask)|"
    r"for the rest of (?:this|the|our) (?:session|conversation|chat))\b", re.I)
_SAYS_IT_DID = re.compile(r"\bi(?:'ve|’ve| have)\s+(?:(?:now|just|already|since)\s+)*\w+(?:ed|en|pt|lt)\b", re.I)
_COMMITS = re.compile(
    r"\bi(?:'ll|’ll| will| won't| won’t| will not| am going to|'m going to|’m going to)\b|^\W*no (?:more )?\w+", re.I)

# A sentence that leans on the one before it: an offer to act on it, or a conclusion drawn from it.
_OFFER = re.compile(
    r"^\W*(?:do you |would you like |d'you )?(?:want|like)\s+me\s+to\b|^\W*(?:shall|should)\s+i\b|^\W*say the word\b", re.I)
_FOLLOWS = re.compile(
    r"^\W*(?:that(?:'s|’s| is| was) why|this is why|which is why|that means|this means|as a result|until then|"
    r"because of (?:this|that)|hence|therefore|in other words|put simply|"
    # drawn from output it gave just before: "Based on these results, ..."
    r"(?:based\s+on|according\s+to|going\s+by|judging\s+by|from)\s+(?:these|those|the\s+above|this|that)\s+(?:\w+\s+)?"
    r"(?:results?|findings?|outputs?|hits|sources?))\b", re.I)

# A question about a fault: what ELI did, got wrong or keeps doing. A diagnosis in the reply
# is checked against the record on these.
_FAULT_RE = re.compile(
    r"\bwhy\b[^.?!]{0,40}\b(?:did|didn'?t|were|keep|can'?t|could ?n'?t|won'?t|are you (?:still|always|lying|making|search))\b"
    r"|\bwhy\b[^.?!]{0,40}\b(?:can|could|would|will|should|did|do)\s+you\s+not\b"
    r"|\b(?:the\s+)?(?:actual|real|underlying)\s+(?:issue|problem|cause|fault)\b"
    r"|\bwhat\s+(?:went|is going|has been going|keeps going)\s+wrong\b|\bwhat(?:'?s| is| was)?\s+(?:wrong|happening|happened)\b"
    r"|\bwhat(?:'?s| is| are)\s+with\s+(?:all\s+)?(?:the|these|those|this|your)\s+(?:issues?|problems?|errors?|bugs?|mistakes?|failures?)\b"
    r"|\bwhat\s+(?:has|have)\s+been\s+going\s+on\b|\bgoing on\b[^.?!]{0,30}\b(?:issues?|problems?|errors?)\b"
    r"|\bwhy\b[^.?!]{0,40}\b(?:wrong|lying|lie[ds]?|making (?:shit|stuff|things) up|ignor\w+|slow|so long|broken|fail\w*)\b"
    r"|\bexplain\b[^.?!]{0,30}\b(?:yourself|your (?:mistake|error)|what happened|why you)\b"
    r"|" + _YOU_JUST_DID + r"|" + WHAT_JUST_HAPPENED,
    re.I)

# What an invented diagnosis reaches for. On a fault question each has to be in the record.
_INTERNALS = re.compile(
    r"\b(?:vectors?|embeddings?|high-dimensional|dimensional space|latent|attention (?:mechanism|leak|head)|"
    r"context window|tokeni[sz]\w+|weights|neural|buffer\w*|cach(?:e|ed|ing)|(?:re-?)?index(?:es|ing|ed)?|"
    r"anchor(?:s|ed|ing)?|drift(?:s|ed|ing)?|decay(?:s|ed|ing)?|alignment|stale|zombie|race condition|deadlock\w*|"
    r"queues?|synchroni[sz]\w+|process (?:manager|cleanup)|heuristics?|classifier|scheduler|daemon|threads?|mutex|"
    r"memory leak|checkpoint\w*|weighting|prioriti[sz]\w+|error states?|failure signals?|log buffer|bitmask|"
    r"garbage collect\w+|state machine|handshake)\b",
    re.I)

# A sentence that explains: gives a cause, or says how ELI's machinery behaves. A word list
# cannot hold every mechanism a model can invent ("has no concept of concurrency", "the
# retrieval score was artificially high"), so on a fault question these must be carried by
# the record: most of what the sentence says has to be written there.
# Not "instead of": what was done in place of what was asked is an account of the turn, held to the record of acts.
# "I gave you a status report instead of an answer" and "instead of just saving the note I went through files" were cut
# as causes.
_EXPLAINS = re.compile(
    r"\b(?:because|due to|caused by|as a result|which is why|that(?:'s|’s| is) why|the reason|therefore|hence|"
    r"leading to|led to|causing|resulting in|trigger(?:s|ed|ing)|(?:was|is)\s+an?\s+(?:\w+\s+){0,2}(?:error|fault|bug|glitch|misfire)|this (?:indicates|suggests|means|implies)|which (?:means|indicates|caused)|"
    r"so that|root cause|failure mode|the (?:issue|problem|fault|bug) (?:is|was|lies)|"
    r"stem(?:s|med|ming)? from|comes? down to|boils? down to|(?:failure|breakdown|gap|flaw) in (?:how|the|my)|"
    r"(?:core|underlying|real|actual) (?:issue|problem|cause|fault)|broke down|breaks down|"
    r"(?:the\s+)?(?:result|product|fault|work)\s+of|(?:was|is)\s+down\s+to|masked|swallowed|failed\s+(?:silently|to))\b"
    r"|\b(?:my|its|the)\s+(?:\w+\s+){0,2}(?:executor|system|index|retrieval|router|pipeline|agents?|model|logic|layer|"
    r"engine|orchestrat\w+|mechanism|subsystem|module|stack|scheduler)\b"
    r"|\b(?:has|have|had|with)\s+no\s+(?:concept|notion|way|awareness|tracking|state)\b|\bthere\s+is\s+no\s+\w+\s+(?:tracking|check|sync\w*|link)\b",
    re.I)
# Invented self-performance statistics. ELI tracks per-turn confidence and timings (and reports those
# from the record), but keeps NO "success rate" / "accuracy" / "reliability" percentage for itself — so a
# sentence stating one about itself is fabricated. Live: "my timestamp diagnostics (est. 67%
# success rate lately)". 'confidence' is deliberately excluded — ELI does report a real per-turn one.
_INVENTED_SELF_METRIC = re.compile(
    r"\b\d{1,3}(?:\.\d+)?\s*%?\s*(?:success\s+rate|accuracy|reliab\w*|uptime|"
    r"error\s+rate|failure\s+rate|hit\s+rate|precision|recall)\b"
    r"|\b(?:success\s+rate|accuracy|reliability|uptime|error\s+rate|failure\s+rate|hit\s+rate)\b[^.!?\n]{0,40}?\d{1,3}(?:\.\d+)?\s*%?"
    r"|\b\d{1,3}(?:\.\d+)?\s*%\s+(?:of\s+(?:\w+\s+){1,3})?(?:(?:is|are)\s+)?(?:fail\w*|succe\w*|complete\w*|done|finished|working)\b",
    re.I)
_SPEAKS_OF_ITS_OWN = re.compile(r"\b(?:i|i['’]m|my|mine|our|eli['’]?s?|job|analysis|scan|task)\b", re.I)
# "Did you open it?" "Yes." The record says whether it did.
# "I was built by ELI Systems": a maker named, to be checked against the one the licence names.
_NAMES_ITS_MAKER = re.compile(
    r"\b(?:i\s+(?:was|am|were)|i['’]m|eli\s+(?:was|is))\s+(?:\w+\s+){0,3}?"
    r"(?:built|made|created|developed|designed|written|programmed|coded)\s+by\s+(?P<a>[^.,;:!?()\n]+)"
    r"|\bmy\s+(?:creator|maker|developer|author|builder)s?\s+(?:is|are|was|were)\s+(?P<b>[^.,;:!?()\n]+)", re.I)
# What a sentence names that only the facts could stand behind: anything with a digit, anything in backticks.
_SPECIFIC = re.compile(r"`([^`]+)`|([\w.+-]*\d[\w.+%-]*)")
_ASKED_IF_IT_DID = re.compile(r"\b(?:did\s+you|have\s+you|you\s+said\s+you)\s+(?:\w+ly\s+)?(\w{3,})", re.I)
_SAYS_YES = re.compile(r"\s*yes\b", re.I)
_SUPPORT_NEEDED = 0.6
# Fewer words than this kept of a reply is too little to stand as one ("Sure.", "Right, then."): the model is
# asked again from what is true (gate_stream's rewrite), and the record's own lines are for when it cannot.
_TOO_FEW_WORDS = 4
_FILLER = frozenset("""that this these those with from have been were was your you're they them then than when what
which will would could should there their about into over also just only some more most very because instead
since while where here does did doing done being both each other such same after before between through
during again once ever never always still even much many well back down away still really actually simply""".split())

_BACKTICKED = re.compile(r"`([A-Za-z_][\w.\-]{2,60})`")
_CODE_SHAPED = re.compile(r"[_.]|^[A-Z0-9_]{4,}$")
# A path to a file. A segment written as an ellipsis ("/…/evidence.jsonl", ".../logs/audit.log") is
# a guess at one, and no file is there.
_PATH = re.compile(r"(?<![\w/])((?:~|\.{0,2}|…)?/(?:(?:[\w.\-]+|…)/)+[\w.\-]+\.[A-Za-z0-9]{1,8}|(?:[\w\-]+/)+[\w\-]+\.(?:ya?ml|json|toml|ini|cfg|conf|log|sqlite3?|db))")
_HEADING = re.compile(r"^\s*(?:#{1,6}\s+\S.*|(?:\d+[.)]\s*)?\*\*[^*\n]{2,140}\*\*:?|\*\*\d+[.)][^*\n]{2,140}\*\*:?)\s*$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*•]+|\d+[.)])\s+")
_LIST_MARK = re.compile(r"^\s*(?:\*\*)?(?:[-*•]+|\d+[.)])\s*(?:\*\*)?\s*$")
_ELI_SPEAKS = re.compile(r"^\s*(?:\[[^\]]*\]\s*)?(?:ELI|Eli|Assistant)\s*:")
_USER_SPEAKS = re.compile(r"^\s*(?:\[[^\]]*\]\s*)?(?:You|User|Human)\s*:")


def asks_about_fault(text: Any) -> bool:
    said = without_address(text)
    return bool(_FAULT_RE.search(said)) or complains_about_eli(said)


def without_own_prose(text: Any) -> str:
    """Prompt context minus ELI's earlier replies. They are not evidence about ELI: counted as
    such, an invented setting licenses itself on the next turn."""
    out: List[str] = []
    skipping = False
    for line in str(text or "").splitlines():
        if _ELI_SPEAKS.match(line):
            skipping = True
            continue
        if skipping and (_USER_SPEAKS.match(line) or not line.strip()):
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out)


_CREATES_TABLE = re.compile(r"CREATE\s+(?:VIRTUAL\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"'`]?([A-Za-z_]\w*)", re.I)


@lru_cache(maxsize=1)
def known_identifiers() -> frozenset:
    """Every name ELI really has: actions, settings, tunables, agents, tables, modules."""
    names: set = set()
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        names.update(SUPPORTED_ACTIONS)
    except Exception:
        log.debug("known identifiers: actions unavailable", exc_info=True)
    try:
        from eli.core.runtime_settings import DEFAULTS
        names.update(DEFAULTS)
    except Exception:
        log.debug("known identifiers: settings unavailable", exc_info=True)
    try:
        from eli.core.cognition_tunables import TUNABLES
        names.update(t.key for t in TUNABLES)
    except Exception:
        log.debug("known identifiers: tunables unavailable", exc_info=True)
    try:
        from eli.cognition.agent_bus import _ALL_AGENTS
        names.update(getattr(a, "name", "") for a in _ALL_AGENTS)
    except Exception:
        log.debug("known identifiers: agents unavailable", exc_info=True)
    try:
        import sqlite3
        from eli.core.paths import agent_db_path, user_db_path
        for db in (user_db_path(), agent_db_path()):
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=1.0)
            try:
                names.update(r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'"))
            finally:
                con.close()
    except Exception:
        log.debug("known identifiers: tables unavailable", exc_info=True)
    try:
        from pathlib import Path
        import eli
        for p in Path(eli.__file__).resolve().parent.rglob("*.py"):
            names.add(p.stem)
            names.add(p.name)
            # the tables ELI's code makes, whether or not this install has made them yet: on a fresh
            # one, `runtime_events` was dropped as a table ELI does not have
            try:
                names.update(_CREATES_TABLE.findall(p.read_text(encoding="utf-8", errors="ignore")))
            except OSError:
                continue
    except Exception:
        log.debug("known identifiers: modules unavailable", exc_info=True)
    return frozenset(n.lower() for n in names if n)


def _invented_identifier(sentence: str, evidence_low: str) -> Optional[str]:
    for name in _BACKTICKED.findall(sentence):
        low = name.lower().rstrip(".")
        if not _CODE_SHAPED.search(name):
            continue
        if low in known_identifiers() or low in evidence_low:
            continue
        if low.rsplit(".", 1)[0] in known_identifiers():
            continue
        return name
    return None


def _path_exists(path: str) -> bool:
    from pathlib import Path
    try:
        p = Path(path).expanduser()
        if p.is_absolute():
            return p.exists()
        from eli.core.paths import config_dir, data_dir, project_root
        return any((base / p).exists() for base in (project_root(), data_dir(), config_dir()))
    except Exception:
        return True


# A file of ELI's own code named in a reply ("core/hardware_profile.py", "eli/runtime/llm_engine.py"), a line
# of it referred to, and code quoted in backticks.
_SOURCE_REF = re.compile(r"(?<![\w/.])((?:[\w-]+/)+[\w-]+\.(?:py|pyw|sh|ps1|gd|js|ts|qml|spec))\b")
_LINE_REF = re.compile(r"\blines?\s+\d+", re.I)
_QUOTED_CODE = re.compile(r"`([^`\n]{4,200})`")


@functools.lru_cache(maxsize=1)
def _eli_packages() -> tuple:
    """The top-level packages of ELI's code (eli/core, eli/runtime, ...), from the code itself."""
    from pathlib import Path
    import eli
    root = Path(eli.__file__).resolve().parent
    return tuple(sorted(d.name for d in root.iterdir() if d.is_dir() and not d.name.startswith(("_", "."))))


def _eli_source_named(sentence: str) -> Optional[tuple]:
    """(the file, as named, whether it is ELI's) for the first source file the sentence names. The file is
    None when it is ELI's and ELI's code has no such file, or when it is not ELI's: not ELI's to check."""
    from pathlib import Path
    import eli
    root = Path(eli.__file__).resolve().parent
    for named in _SOURCE_REF.findall(sentence):
        parts = named.split("/")
        if parts[0] == "eli":
            parts = parts[1:]
        if len(parts) < 2 or parts[0] not in _eli_packages():
            return (None, named, False)
        path = root.joinpath(*parts)
        return (path if path.is_file() else None, named, True)
    return None


def _code_in(path, code: str) -> bool:
    """Whether `code` is in the file, spacing aside."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    return re.sub(r"\s+", "", code) in re.sub(r"\s+", "", text)


def _invented_path(sentence: str, evidence_low: str) -> Optional[str]:
    for path in _PATH.findall(sentence):
        if path.lower() in evidence_low or _path_exists(path):
            continue
        return path
    return None


def _stems(text: str) -> set:
    return {w[:6] for w in re.findall(r"[a-z][a-z0-9_']{3,}", str(text or "").lower())}


def _supported(sentence: str, record_stems: set) -> float:
    """How much of what the sentence says is in the record: the share of its content words found there."""
    words = [w for w in re.findall(r"[a-z][a-z0-9_']{3,}", sentence.lower()) if w not in _FILLER]
    if len(words) < 3:
        return 1.0
    return sum(1 for w in words if w[:6] in record_stems) / len(words)


def _unrecorded_internal(sentence: str, record_low: str) -> Optional[str]:
    """The first part of the machinery the sentence names that the record does not, in whatever form: "caching"
    is the record's "cached"."""
    for m in _INTERNALS.finditer(sentence):
        term = m.group(0).lower()
        if not re.search(r"\b" + re.escape(re.sub(r"(?<=\w{4})(?:ing|ed|es|s)$", "", re.sub(r"^re-?(?=index)", "", term))),
                         record_low):
            return term
    return None


def _live_facts() -> str:
    """What is true of ELI right now, lower case: the model file and the load as the loader reported it,
    and who made it. "I am running on `Qwen3.6-35B-A3B-Q4_K_M.gguf`" is a fact here, not a claim to act."""
    import json
    from eli.cognition import gguf_inference
    from eli.cognition.context_synthesiser import _runtime_snapshot
    from eli.runtime.license_info import made_by
    path = gguf_inference.get_model_path()
    facts = [str(path or "").replace("\\", "/").rsplit("/", 1)[-1], made_by()]
    try:
        facts.append(json.dumps(_runtime_snapshot() or {}, default=str))
    except (OSError, ValueError):
        log.warning("the runtime snapshot could not be read: statements about the load are checked without it",
                    exc_info=True)
    return "\n".join(facts).lower()


# A file named as made or kept at a path: "I've written the patch to /home/x/fix.patch", "The file is
# at /home/x/fix.patch". Held to the disk in every turn: nothing was there, and the person went looking.
# Only what ELI says it did, or where it says a file is: "Put it in ~/.config/x.json" tells the person
# where to put something, and is not checked.
_INTO = r"[^.!?\n]{0,60}?\b(?:to|in|at|into|under|as)\s+[`\"'“*_]*(?:~|\.{0,2})?/"
_PUT_AT = re.compile(
    r"\bi(?:['’]ve|\s+have|\s+just)?\s+(?:(?:now|just|already)\s+)*"
    r"(?:written|wrote|saved|put|placed|stored|created|exported|generated|dropped)\b" + _INTO
    + r"|\b(?:it|this|that|they|(?:the|your|my)\s+[\w-]+(?:\s+[\w-]+)?)\s+(?:is|are|was|were|has\s+been|have\s+been)\s+"
    r"(?:now\s+)?(?:(?:written|saved|put|placed|stored|created|exported|located|sitting|ready)\s+)?(?:to|in|at|into|under)\s+"
    r"[`\"'“*_]*(?:~|\.{0,2})?/"
    r"|^\W*(?:saved|written|exported|created)\b" + _INTO
    # "the ledger lives in /x", "it is kept at /x", "can be found in /x"
    + r"|\b(?:lives?|living|kept|stored|held|sits?|resides?|found|located|written)\s+(?:in|at|under|inside)\s+"
    r"[`\"'“*_]*(?:~|\.{0,2}|…)?/"
    # "Evidence Ledger: /…/evidence.jsonl", "- **Audit log:** `~/x/audit.log`": a record of ELI's named, and where
    + r"|^\W*(?:[\w-]+\s+){0,3}(?:ledger|log|logs|audit|record|records|history|database|db|store|journal|trail|"
    r"memory|memories|events)\W*:\W*(?:~|\.{0,2}|…)?/", re.I)
# A lead that says where things are, for the list under it: "The record lives in two places:".
_LOCATING_LEAD = re.compile(
    r"\b(?:lives?|kept|stored|held|sits?|resides?|found|located|written|saved)\s+(?:in|at|under)\b[^.!?\n]{0,40}:\s*$", re.I)
# Said of what is to come, not of what is: "I'll put it in /x", "want me to save it to /x?".
_TO_COME = re.compile(r"\b(?:i['’]ll|i\s+will|i\s+can|i\s+could|i['’]d|let\s+me|want\s+me\s+to|shall\s+i|should\s+i)\b", re.I)
# An answer said to come from a lookup: "Here is the actual answer, from a live search:".
_FROM_A_LOOKUP = re.compile(
    r"\b(?:from|per|according\s+to|based\s+on)\s+(?:a|my|the|this|that)\s+"
    r"(?:(?:live|quick|fresh|new|web|online|internet|real[- ]time)\s+)*(?:search|lookup|look-up)\b", re.I)
_LOOKUP_ACTION = re.compile(r"SEARCH|FETCH|LOOKUP|BROWSE|NEWS|WEATHER", re.I)
# Output set out as what a search, tool, lookup or retrieval gave back: "[SEARCH RESULTS]", "**Web search
# results:**", "Tool output:", "Here are the search results:". A label that names a lookup and what it returned,
# set apart as a label is, in brackets or before a colon. Live, a reply whose sentence about "running a search"
# was dropped went on with "[SEARCH RESULTS]" and "From: ELI's internal strategy contract & retrieval logs", and
# nothing had searched anything; neither string is ELI's.
_RETURNED = r"(?:results?|outputs?|responses?|hits|matches|findings|excerpts?|snippets?)"
_LOOKED_UP = r"(?:search(?:es|ed)?|look-?ups?|retriev(?:al|ed)|tools?)"
_OUTPUT_LABEL = re.compile(
    r"^(?:(?:here\s+(?:is|are)|below\s+(?:is|are)|these\s+are)\s+)?(?:[\w'’.&-]+\s+){0,3}?"
    r"(?:" + _LOOKED_UP + r"\s+(?:[\w'’.&-]+\s+){0,2}?" + _RETURNED
    + r"|" + _RETURNED + r"\s+(?:of|from|by)\s+(?:[\w'’.&-]+\s+){0,3}?" + _LOOKED_UP + r")"
    r"(?:\s*(?:[(—–|-]|\b(?:for|on|about|from|in)\b)[^\n]*)?$", re.I)
_LABEL = re.compile(r"^[\s>*_#-]*(?:\[\s*(?P<bracketed>[^\]\n]+?)\s*\]|(?P<label>[^:\n\[\]]+?)[\s*_]*:(?!//))")
# A line of a block of output after a blank line: one more item ("- ...", "2. ...") or field ("Source: ...").
_FIELD = re.compile(r"^[\s>*_-]*(?:[\w'’.-]+[ \t]?){1,3}[*_]*:\s")


def presents_output(unit: str) -> bool:
    """Whether a unit opens with a label presenting what a search, tool, lookup or retrieval returned
    (_OUTPUT_LABEL): the claim check holds it, and the lines under it, to what ran this turn."""
    m = _LABEL.match(str(unit or ""))
    if not m:
        return False
    label = " ".join(re.sub(r"[*_#`]+", " ", m.group("bracketed") or m.group("label")).split())
    return bool(_OUTPUT_LABEL.match(label))


def _promises_work(unit: str) -> bool:
    """Whether a sentence promises work runtime.action_commitment reads: the follow-through carries it out,
    or says nothing ran for it."""
    try:
        from eli.runtime.action_commitment import detect_action_commitment
    except ImportError:
        return False
    return detect_action_commitment(unit) is not None


# Asking to be waited for: "Please allow me a moment.", "Give me a second.", "One moment, please.", "Hang tight.",
# "Bear with me while I pull that up." A wait is for work going on: the sentence is the wait, with at most what it
# is for after it ("Hold on, that's not right" is not one). Live, "Please allow me a moment." was served with
# nothing running. A wait that names the work ("give me a moment to verify that") is a promise, and on a streamed
# reply runtime.action_commitment's: the follow-through carries it out or says nothing ran for it. In a reply
# returned whole nothing follows it through, and it is a wait like any other.
_A_MOMENT = r"(?:moment|minute|min|second|sec|tick|jiffy|bit|mo)s?"
_ASKS_TO_WAIT = re.compile(
    r"^[\s*_>(\"“'-]*(?:(?:ok(?:ay)?|right|sure|alright|so|now|please|just|kindly)[\s,;:.!-]+)*"
    # a moment asked for, and what for: "allow me a moment to gather my thoughts"
    r"(?:(?:(?:please\s+)?(?:allow|give|grant|spare|lend)\s+me\s+(?:just\s+)?(?:a|one|another|a\s+few|a\s+couple\s+of|"
    r"a\s+little)\s+(?:more\s+)?" + _A_MOMENT
    + r"|(?:just\s+)?(?:one|a|half\s+a|wait\s+a|hold\s+on\s+a|hang\s+on\s+a)\s+" + _A_MOMENT + r")"
    r"(?:\s+to\s+(?!(?:the|a|an|your|my|his|her|their|our|its|this|that|it|them|me|you)\b)(?P<purpose>[a-z]+)\b[^\n]*)?"
    # waiting asked for, or work said to be under way
    r"|(?:please\s+)?(?:hold|hang)\s+(?:on|tight)|bear\s+with\s+me|(?:please\s+)?stand\s+by|please\s+(?:wait|be\s+patient)"
    r"|(?:i['’]?m\s+|i\s+am\s+)?(?:working\s+on\s+(?:it|that|this)|on\s+it)|i['’]ll\s+be\s+(?:right\s+)?(?:back|with\s+you))"
    r"(?:[\s,]+(?:please|then|now|for\s+me|for\s+(?:a|one|just\s+a)\s+" + _A_MOMENT + r"))*"
    # and the work it is for: "while I pull that up", "I'll dig through it"
    r"(?:[\s,;:—–-]+(?:(?:while|as|until|so|and|then)\s+)?(?:i|i['’]m|i\s+am|i['’]ll|i\s+will|let\s+me)\b[^\n]*)?"
    r"[\s.!…*_)\"”']*$", re.I)


def asks_to_wait(unit: str, *, followed_through: bool = True) -> bool:
    """Whether a sentence only asks to be waited for (_ASKS_TO_WAIT), naming no work a promise the
    follow-through carries out (when it runs: `followed_through`). "Allow me a moment to explain" is not
    one: the explaining is the reply."""
    m = _ASKS_TO_WAIT.match(str(unit or "").strip())
    if not m or (m.group("purpose") or "").lower() in _SAYING:
        return False
    return not (followed_through and _promises_work(unit))


# Asked for something made up or written out, a weekday in it is not said of today: "It's Saturday
# morning in the village" in a story.
_ASKED_TO_WRITE = re.compile(
    r"\b(?:stor(?:y|ies)|poems?|lyrics|songs?|scripts?|scenes?|fiction|novel|chapters?|dialogue|examples?|drafts?|"
    r"write|compose|imagine|pretend|role[- ]?play|make\s+up)\b", re.I)


def _asks(sentence: str) -> bool:
    """A question or an offer: it says nothing is so."""
    return str(sentence or "").rstrip(" *_)\"'’”\n").endswith("?") or bool(_OFFER.search(str(sentence or "")))


def _put_nowhere(sentence: str, evidence_low: str) -> Optional[str]:
    """The path a sentence says a file was written to or is at, when nothing is there."""
    if not _PUT_AT.search(sentence) or _TO_COME.search(sentence) or _asks(sentence):
        return None
    return _invented_path(sentence, evidence_low)


# ── claims a reply makes about ELI itself, whatever it was asked ─────────────

# A part of ELI: what a sentence names when it explains ELI's own workings.
_OWN_PART = (r"(?:executor|system|index(?:er)?|retrieval|router|routing|pipeline|agents?|model|logic|layer|engine|"
             r"orchestrat\w*|mechanism|subsystem|module|stack|scheduler|pars(?:er|ing)|tool(?:s|ing)?(?:\s+calls?)?|"
             r"interface|handler|daemon|queue|context(?:\s+window)?|memory|search|runtime|code(?:base)?|backend|"
             r"integration|wrapper|plugin|process|thread|loop|ledger|logs?|records?|database|tables?|settings?|config\w*|"
             r"history|audit|capture|vision|ocr)")
# A sentence about ELI's own workings: one of its parts as "my ...", or "the ... I use / I'm running on",
# its records as such, or itself failing at something. "The index goes stale when vectors change" in
# an answer about databases is none of these; "my internal routing mangled the path" is.
_ITS_OWN_WORKINGS = re.compile(
    r"\b(?:my|eli['’]s)\s+(?:own\s+)?(?:[\w-]+\s+){0,2}" + _OWN_PART + r"\b"
    r"|\b(?:the|this|that)\s+(?:[\w-]+\s+){0,2}" + _OWN_PART + r"\s+(?:i|i['’]m|i\s+am|i['’]ve|i\s+use|i\s+run|i\s+keep|that\s+i|eli)\b"
    r"|\bi\s+(?:had\s+to|tried\s+to|failed\s+to|was\s+(?:unable|trying)\s+to|could(?:n['’]t|\s+not))\b"
    r"|\b(?:the\s+)?(?:action|audit|evidence|turn|event)\s+(?:ledger|log|record)s?\b"
    r"|\b(?:recorded|logged)\s+(?:in|for|on|by|under)\b|\bevents?\s+recorded\b",
    re.I)
# On a turn about ELI, its parts named plainly are its own too: "the executor stripped the suffix",
# "a tool call failed silently", "the parsing was instant; the hardware handshake ...".
_A_PART = re.compile(r"\b(?:the|a|an|this|that|its|their)\s+(?:[\w-]+\s+){0,2}" + _OWN_PART + r"\b", re.I)


# A part of ELI named anywhere in a sentence, with or without "my" or "the".
_NAMES_A_PART = re.compile(r"\b" + _OWN_PART + r"\b", re.I)
# What an offer points back at: the sentence before it ("want me to run that now?", "turn it on?"). A
# "that" a verb or a person follows opens a clause and points at nothing: "do you have another checkpoint
# that isn't MoE?" was cut on 2026-12-01 as resting on the sentence cut before it.
_REFERS_BACK = re.compile(
    r"\b(?:it|those|them)\b|\bthat\b(?!\s+(?:is|isn['’]t|are|aren['’]t|was|wasn['’]t|were|has|hasn['’]t|have|"
    r"had|will|won['’]t|would|can|can['’]t|could|should|does|doesn['’]t|do|don['’]t|did|might|may|you|i|we|they|"
    r"he|she|it)\b)", re.I)
# A sentence about the conversation itself: the question, the reply, the wall of text.
_ABOUT_THE_TALK = re.compile(
    r"\b(?:your|my|this|that|the)\s+(?:last\s+|previous\s+|first\s+)?(?:question|answer|reply|response|message|"
    r"wording|dump|output)s?\b|\bwall of text\b", re.I)


def speaks_of_its_own_workings(sentence: str) -> bool:
    return bool(_ITS_OWN_WORKINGS.search(str(sentence or "")))


# Saying ELI cannot do something: "I can't force Spotify to resume a paused session from here", "I
# don't have control over its playback", "I have no way to see your screen". The next message,
# "RESUME", worked in half a second.
_DENIES_AN_ABILITY = re.compile(
    r"\bi\s+(?:can\s*not|can['’]?t|am\s+unable\s+to|['’]m\s+unable\s+to|am\s+not\s+able\s+to|['’]m\s+not\s+able\s+to|"
    r"have\s+no\s+(?:way|means|ability)\s+to|(?:do\s+not|don['’]t)\s+have\s+(?:the\s+)?(?:ability|means|power)\s+to)\s+"
    r"(?P<act>[^.!?\n—–;]{3,80})"
    r"|\bi\s+(?:have\s+no|(?:do\s+not|don['’]t)\s+have(?:\s+any)?)\s+(?:control|access)\s+(?:over|to)\s+(?P<over>[^.!?\n—–;]{3,60})",
    re.I)
# What makes "I can't" false: "force Spotify to resume" is resuming Spotify.
_CAUSATIVE = re.compile(r"^\s*(?:force|make|get|have|let|tell|ask)\s+(?:[\w.'’-]+\s+){1,3}?to\s+", re.I)
_FROM_HERE = re.compile(r"\s+(?:from\s+here|right\s+now|at\s+the\s+moment|for\s+you|anymore|any\s*more)\b.*$", re.I)


def _denied_act(sentence: str) -> Optional[str]:
    """The act a sentence says ELI cannot do, as a request ELI's router can read, or None."""
    m = _DENIES_AN_ABILITY.search(sentence)
    if not m:
        return None
    if m.group("act"):
        act = _CAUSATIVE.sub("", m.group("act"))
        named = re.match(r"^\s*(?:force|make|get|have|let|tell|ask)\s+((?:[\w.'’-]+\s+){1,3}?)to\s+", m.group("act"), re.I)
        act = _FROM_HERE.sub("", act).strip(" ,")
        if named:
            act = f"{act} {named.group(1).strip()}"
    else:
        act = "control " + _FROM_HERE.sub("", m.group("over")).strip(" ,")
    return act or None


def _can_do(act: str) -> Optional[str]:
    """The action ELI has for `act`, when it has one and nothing has shown it cannot run here."""
    try:
        from eli.execution.router_enhanced import route
        routed = route(act) or {}
    except Exception:
        log.debug("ability check: router unavailable", exc_info=True)
        return None
    action = str(routed.get("action") or "").upper()
    if action in ("", "CHAT", "UNKNOWN", "NOOP"):
        return None
    try:
        from eli.runtime.capability_state import get_state
        state = get_state(action) or {}
    except Exception:
        state = {}
    if any(state.get(k) is False for k in ("dependency_ready", "reachable", "device_available")):
        return None          # it cannot run here: saying so is true
    return action


# The state something was left in: "Shuffle is now confirmed off", "Playback is locked in", "the volume
# is now at 40%". After a toggle whose result said only "Shuffle toggle", "off" was nothing ELI read.
_STATE_CLAIM = re.compile(
    r"\b(?P<thing>[\w-]+(?:\s+[\w-]+){0,2})\s+(?:is|are|has\s+been|have\s+been)\s+(?:now\s+)?"
    r"(?:(?:confirmed|definitely|fully|properly|officially|firmly|successfully)\s+)?"
    r"(?P<state>on|off|enabled|disabled|paused|playing|stopped|muted|unmuted|locked(?:\s+in)?|active|inactive|"
    r"shuffled|unshuffled|closed|open|maximi[sz]ed|minimi[sz]ed|set\s+to\s+\S+|at\s+\d+\s*%?)\b",
    re.I)


def _states_a_thing_left(sentence: str) -> Optional[tuple]:
    """(thing, state) when a sentence says what something ELI acts on was left as."""
    for m in _STATE_CLAIM.finditer(sentence):
        thing = m.group("thing").lower().split()
        if any(w in machine_things() or w in act_verbs() or w in ("shuffle", "playback", "volume", "music", "song",
                                                                  "track", "window", "player", "repeat")
               for w in thing):
            return m.group("thing"), m.group("state")
    return None


# Writing to its memory: "I have logged that X is an alias for Y", "I've noted that", "I'll remember
# that", "saved that for next time". Nothing logged an alias: no action wrote anything.
_WRITES_TO_MEMORY = re.compile(
    r"\bi(?:['’]ve|\s+have|\s+just|\s+now)?\s+(?:(?:now|just|already)\s+)*(?:logged|noted|saved|stored|recorded|filed|"
    r"remembered|memori[sz]ed|added|updated|written|made\s+a\s+note)\b[^.!?\n]{0,40}\b(?:that|this|it|the\s+fact|as)\b"
    r"|^\W*(?:noted|logged|saved|stored)\s+(?:that|this|it)\s+(?:for|as)\b",
    re.I)


@lru_cache(maxsize=1)
def _memory_writing_actions() -> frozenset:
    """The actions that write to ELI's memory or notes: ones that change something and whose catalogue
    entry is about remembering, notes or memory."""
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        from eli.execution.route_contracts import changes_something
        from eli.tools.registry.capabilities_doc import action_words
    except Exception:
        return frozenset()
    return frozenset(a for a in SUPPORTED_ACTIONS if changes_something(str(a)) and re.search(
        r"\b(?:memor\w*|remember\w*|notes?|store)\b", action_words(str(a), with_phrases=False) + " " + str(a).lower().replace("_", " ")))


# Saying what the screen or a picture shows: "I have the image now. Here is what is on the screen:",
# "The previous screenshot shows your desktop: ...". Nothing had looked at either.
_REPORTS_SEEING = re.compile(
    r"\bi\s+(?:can\s+)?see\s+(?:on\s+)?(?:your|the|that|this)\s+(?:screen|desktop|image|picture|photo|screenshot|window)\b"
    r"|\bi(?:['’]ve|\s+have)\s+(?:got\s+)?the\s+(?:image|picture|photo|screenshot)\b"
    r"|\b(?:the|your|this|that|my)\s+(?:previous\s+|last\s+|latest\s+)?(?:screenshot|image|picture|photo|screen|capture)\s+"
    r"(?:shows?|showed|has|contains|displays|is\s+showing)\b"
    r"|\bhere(?:['’]s|\s+is)\s+what(?:['’]s|\s+is)\s+on\s+(?:the|your)\s+screen\b"
    r"|\bon\s+(?:the|your)\s+screen\s+(?:right\s+now\s+)?(?:is|are|there\s+(?:is|are))\b",
    re.I)
_LOOKED = re.compile(r"SCREEN|IMAGE|OCR|VISION|CAMERA|PHOTO", re.I)


def _figures_of(sentence: str) -> List[tuple]:
    """Each figure in a sentence with what it counts: [("18", "%"), ("6", "runs"), ("2", "")]."""
    return [(m.group(1), (m.group(2) or "").lower()) for m in
            re.finditer(r"(?<![\d:.])(\d+(?:\.\d+)?)(?![\d:])\s*(%|percent|per\s+cent|[a-z]+)?", sentence, re.I)]


def _figure_in(number: str, unit: str, evidence: str) -> bool:
    """The figure as itself in the evidence, not as digits inside another number: "18%" is not in
    "16:18", "6 runs" is not in "16 runs"."""
    num = re.escape(number)
    if unit in ("%", "percent", "per cent"):
        pat = num + r"\s*(?:%|percent|per\s+cent)"
    elif unit:
        pat = num + r"\s*" + re.escape(unit[:4])
    else:
        pat = num
    return bool(re.search(r"(?<![\d:.])" + pat + r"(?![\d])", evidence, re.I))


def _measured_figure_holds(sentence: str, number: str, unit: str) -> bool:
    """A percentage said of an action ELI measures holds when it is that action's measured chance of
    success (runtime.evidence_ledger.action_reliability), as rounded where it is written."""
    if unit not in ("%", "percent", "per cent"):
        return False
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        from eli.runtime.evidence_ledger import action_reliability
    except Exception:
        return False
    low = sentence.lower()
    named = [a for a in SUPPORTED_ACTIONS if re.search(r"\b" + re.escape(str(a).lower()) + r"\b", low)
             or re.search(r"\b" + re.escape(str(a).lower().replace("_", " ")) + r"\b", low)]
    places = len(number.split(".")[1]) if "." in number else 0
    for a in named:
        try:
            r = action_reliability(str(a))
        except Exception:
            continue
        if r.get("n") and round(float(r["p"]) * 100, places) == float(number):
            return True
    return False


def _turn_evidence(facts: Dict[str, Any], evidence: str) -> str:
    """The evidence for every claim check of this turn: what each pass was given, kept on the turn.
    The live stream was checked against the memory and the brief, the stored copy against nothing,
    so a figure stood on screen and went from the record."""
    new = str(evidence or "")
    if not facts:
        return new
    held = str(facts.get("_claims_evidence") or "")
    if new.strip() and new not in held:
        held = f"{held}\n{new}".strip()
    facts["_claims_evidence"] = held
    return held


def note_evidence(evidence: str) -> None:
    """Add what a reply of this turn is written from to the evidence every claim check of the turn reads: a
    reply written outside the orchestrator (a report told in words) is checked against its own report."""
    facts = _turn_context()
    if facts:
        _turn_evidence(facts, evidence)
        # its causes and figures are held to it too, not only its names
        facts["_written_from"] = f"{facts.get('_written_from') or ''}\n{evidence}".strip()


def _printed_by_commands(facts: Dict[str, Any]) -> str:
    """What the shell commands run in this conversation printed, from the ledger: shown to the person, so ELI may
    speak of what is in it. ELI's own words about it are not evidence (without_own_prose); this is not its words."""
    if not facts.get("request_id"):
        return ""
    if "_printed" not in facts:
        from eli.runtime.shell_followup import printed_in_talk
        facts["_printed"] = printed_in_talk().lower()
    return str(facts["_printed"])


def _agreed_done() -> Optional[Dict[str, Any]]:
    """The rest of a message whose commands were carried out first: what was done ("done", the
    results' text, and "ran", the actions, when the engine notes them)."""
    try:
        from eli.kernel.request_context import agreed_task_var
        agreed = agreed_task_var.get()
    except Exception:
        return None
    return agreed if isinstance(agreed, dict) and str(agreed.get("done") or "").strip() else None


@lru_cache(maxsize=512)
def _action_words(action: str) -> frozenset:
    """An action's name and what the catalogue says it does, as words."""
    try:
        from eli.tools.registry.capabilities_doc import action_words
        about = action_words(str(action), with_phrases=False)
    except Exception:
        about = ""
    return frozenset(_words_of(str(action).replace("_", " ") + " " + about)
                     | {w for w in str(action).lower().split("_") if len(w) > 2})


@lru_cache(maxsize=1)
def _catalogue_actions() -> tuple:
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        return tuple(sorted(str(a) for a in SUPPORTED_ACTIONS))
    except Exception:
        return ()


def _may_run(action: str) -> bool:
    """False when the capability state says the action cannot run here; True otherwise (missing is
    not false: runtime.capability_state)."""
    try:
        from eli.runtime.capability_state import get_state
        state = get_state(action) or {}
    except Exception:
        return True
    return not any(state.get(k) is False for k in ("dependency_ready", "reachable", "device_available"))


# What ELI does, for a promise to do it differently: its act verbs and the words of how it picks.
_ITS_WAYS = frozenset(("route", "remember", "log", "record", "track", "pick", "choose", "prefer", "default", "match",
                       "map", "treat", "handle", "answer", "reply", "respond"))


def _names_one_of_its_acts(sentence: str) -> bool:
    words = set(re.findall(r"[a-z]+", sentence.lower()))
    verbs = set(act_verbs()) | _ITS_WAYS
    return bool(speaks_of_its_own_workings(sentence)) or _shares_a_word(
        {w for w in words if len(w) > 2}, {v for v in verbs if len(v) > 2})


# A unit that is only a tool call written out: "[EXTRACT_LOG]", "[RUN_CMD: ls -la]", "extract_log(path=x)",
# {"action": "EXTRACT_LOG"}. A model with no tool for what it was asked writes one; it is not an answer,
# and nothing ran because of it. ALL_CAPS words joined by underscores in brackets, or one of ELI's
# action names; a snake_case call; a JSON object naming an action, tool or function.
_TOOL_CALL_SHAPE = re.compile(
    r"^\s*(?:\[\s*(?P<name>[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*)\s*(?:[:(][^\]\n]*)?\]"
    r"|[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\s*\([^()\n]*\)"
    r"|\{\s*\"(?:action|tool|tool_name|function|name)\"\s*:[^\n]*\})\s*[.;]?\s*$")


def is_a_pretend_tool_call(unit: str) -> bool:
    """Whether the unit is only a tool call written out (_TOOL_CALL_SHAPE): a bracketed name has to be
    two or more words joined by underscores or one of ELI's actions ("[BBC]" is a source tag)."""
    m = _TOOL_CALL_SHAPE.match(str(unit or ""))
    if not m:
        return False
    name = m.group("name")
    return name is None or "_" in name or name in _catalogue_actions()


# ── what ELI says of its own speed, model and load ───────────────────────────
#
# Live, on turns about ELI's speed and load: "20 billion active parameters" (the file counts 3.45 billion
# per token), "41/48 layers" (40 layers and the output head), "the 2 minutes is your retrieval time" (the
# retrieval took 140-358 ms), "2060 cards do not support more than one layer per GPU" (the plan was made
# while other work held the cards' memory), and advice to VACUUM the databases. Each is held here to the
# facts: the model file (gguf_sizes.model_facts), the loader's report of the load in force
# (truth_report.load_record_lines) and the timing of the last turns as the record wrote it (timing_words).

# A figure as it is written: "11,650", "116.4", "3"; and the small counts said in words.
_FIG = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_WORD_NUMBERS = {"zero": 0, "none": 0, "one": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
_COUNT = r"(\d{1,3}(?:,\d{3})+|\d+|" + "|".join(_WORD_NUMBERS) + r")"
_SCALE = {"t": 1e12, "trillion": 1e12, "b": 1e9, "bn": 1e9, "billion": 1e9, "m": 1e6, "million": 1e6}
_PARAMS_SAID = re.compile(r"(?<![\w.\-])" + _FIG + r"\s*(trillion|billion|million|bn|[tbm])\b", re.I)
_PARAM_TALK = re.compile(r"\bparam\w*|\bactive\b|\bmodel\b|\bweights?\b", re.I)
_LAYERS_SAID = re.compile(r"(?<![\w.,/])(?:(\d+)\s*(?:/|of|out\s+of)\s*(?:my|its|the|all|your)?\s*)?"
                          # not "8 of 256 experts per layer", which counts experts
                          + _COUNT + r"\+?\s+(?:(?!(?:per|each|every|in|of|for|on|and|or|experts?)\b)[\w-]+\s+){0,2}?"
                          r"(?:layers?|blocks?)\b", re.I)
_EXPERTS_SAID = re.compile(r"(?<![\w.,/])(?:(\d+)\s*(?:/|of|out\s+of)\s*(?:my|its|the|all|your)?\s*)?"
                           + _COUNT + r"\s+(?:active\s+|routed\s+)?experts?\b", re.I)
_CTX_SAID = re.compile(
    r"\b(?:ctx|n_ctx|context(?:\s+(?:window|length|size))?)(?:\s*(?:of|=|is|was|at|to|:|set|limit|now|currently|"
    r"only|just|about|around|roughly))*\s*" + _FIG + r"\s*(k)?\b"
    r"|" + _FIG + r"\s*(k)?[\s-]*(?:tokens?\s+(?:of\s+)?|token\s+)(?:context|ctx)\b", re.I)
_TOKENS_SAID = re.compile(_FIG + r"\s+tokens?\b", re.I)
_BATCH_SAID = re.compile(r"\bbatch(?:\s+size)?\s*(?:of|=|is|was|at|to|:)?\s*" + _FIG + r"\b", re.I)
# A sentence about the load, not about layers of memory, a batch of PDFs or the context of a conversation:
# the counts of layers, experts, the context and the batch are checked only in one.
_LOAD_TALK = re.compile(r"\b(?:gpus?|cpu|vram|cards?|offload\w*|transformer|weights|experts?|ctx|n_ctx|kv|llama\w*|"
                        r"tokens?|batch\s+size|context\s+(?:window|length|size)|quant\w*|model)\b", re.I)
_RATE_SAID = re.compile(_FIG + r"(?:\s*(?:-|–|to)\s*" + _FIG + r")?\+?\s*(?:tok(?:en)?s?|t)\s*(?:/|per|a|an)\s*(?:s|sec\w*)\b",
                        re.I)
_TIME_SAID = re.compile(_FIG + r"(\+)?(?:\s*(ms|milliseconds?|secs?|seconds?|mins?|minutes?|hours?|hrs?)|\s+(s))\b", re.I)
_SIZE_SAID = re.compile(_FIG + r"\s*(mib|mb|gib|gb|tib|tb)\b", re.I)
_MB = {"mib": 1.0, "mb": 1.0, "gib": 1024.0, "gb": 1024.0, "tib": 1024.0 ** 2, "tb": 1024.0 ** 2}
# A time said as spent: "took", "spent", "slow". "I'll look again in 5 minutes" puts no time on a turn.
_TIME_SPENT = re.compile(
    r"\b(?:took|take[sn]?|taking|spent|spend\w*|last(?:s|ed)?|ran\s+for|cost\w*|eats?|ate|slow\w*|fast\w*|latenc\w*|"
    r"bottleneck\w*|wait\w*|is\s+(?:your|my|the)\s+\w+\s+time)\b", re.I)
# The parts of a turn the record times, and the parts nobody measured.
_PHASES = (
    ("retrieval", re.compile(r"\b(?:retriev\w*|search\w*|recall\w*|look-?ups?|fts|vectors?|embedd\w*|rerank\w*)\b", re.I)),
    ("prompt", re.compile(r"\b(?:prompt\w*|prefill\w*|(?:read|process|evaluat|ingest)\w*\s+(?:the\s+|your\s+|my\s+|its\s+)?"
                          r"(?:prompt|context|input))\b", re.I)),
    ("generation", re.compile(r"\b(?:generat\w*|writ(?:e|es|ing|ten)|decod\w*)\b", re.I)),
    ("wait", re.compile(r"\b(?:wait\w*|queue\w*|behind|blocked)\b", re.I)),
    ("turn", re.compile(r"\b(?:response|reply|answer|turn)s?\b", re.I)),
)
_UNMEASURED = re.compile(
    r"\b(?:disk|i/o|ssd|hdd|swap\w*|loading\s+(?:the\s+)?(?:context|model|weights)|startup|warm(?:ing)?[- ]up|network|"
    r"internet|databases?|sqlite|index(?:es)?|fragment\w*|bloat\w*|garbage\s+collect\w*)\b", re.I)
_BOTTLENECK = re.compile(
    r"\b(?:bottleneck\w*|culprit|slow(?:s|ing)?\s+(?:it|me|things|everything)\s+down|holding\s+(?:it|me|things)\s+"
    r"(?:back|up)|eat(?:s|ing)\s+(?:up\s+)?(?:the\s+)?time|where\s+the\s+time\s+(?:goes|went)|(?:time|seconds|minutes)\s+"
    r"(?:is|are|was|were|goes|went)\s+(?:spent\s+)?(?:on|in|into))\b", re.I)
# A limit put on the hardware: "they do not support more than one layer per GPU", "a limitation in your
# machine configuration". The record's only limit is what fitted the memory free when the plan was made.
_LIMIT = re.compile(
    r"\b(?:(?:do|does|did)\s*(?:n['’]t|not)|cannot|can['’]?t|could\s*(?:n['’]t|not)|won['’]t|unable\s+to|not\s+able\s+to)"
    r"\s+(?:\w+\s+){0,2}?(?:support|handle|hold|fit|take|run|load|offload|allow|use|manage|cope)\b"
    r"|\b(?:only|just)\s+(?:support|hold|fit|take|allow|handle)s?\b|\blimit(?:ed|ation|ations|s)?\b"
    r"|\b(?:max(?:imum)?\s+of|at\s+most|no\s+more\s+than|more\s+than)\s+(?:" + _COUNT + r")\b", re.I)
_HARDWARE = re.compile(r"\b(?:gpus?|cards?|vram|cuda|graphics|hardware|machine|configuration|setup|rtx|gtx|radeon|"
                       r"cpu|processor|ram|motherboard|driver)\b", re.I)
_LIMIT_BASIS = re.compile(r"\b(?:free|held|holding|in\s+use|used\s+by|other\s+(?:programs?|models?|work)|another\s+"
                          r"(?:program|model)|fits?|fitted|room|space|train\w*|memory|vram|ram|experts?)\b", re.I)
# Upkeep advised as a cure. Like any cause it needs a basis in the record: "Run VACUUM on the databases"
# and "rebuild your search indexes" were advised for a slow prompt.
_MAINTENANCE = re.compile(
    r"\b(?:vacuum\w*|re-?index\w*|re-?build\w*|defrag\w*|compact(?:ing|ion)|compact\s+(?:the|your|my)\b|"
    r"optimi[sz]e\s+(?:the\s+|your\s+|my\s+)?\w+|"
    r"purg\w*|prun(?:e|ing)\s+(?:the\s+|your\s+|my\s+)?\w+|flush\w*|clear(?:ing)?\s+(?:out\s+)?(?:the\s+|your\s+|my\s+)?"
    r"(?:\w+\s+)?(?:cache|memory|memories|database|index|history|logs?)|reset(?:ting)?\s+(?:the\s+|your\s+|my\s+)?"
    r"(?:database|index|memory|cache)|re-?embed\w*|reinstall\w*|drop\s+(?:the\s+)?(?:table|index))\b", re.I)
_NOT_ADVISED = re.compile(r"\b(?:no\s+need|need\s*n['’]t|don['’]t|do\s+not|won['’]t|would\s*n['’]t|would\s+not|"
                          r"isn['’]t|is\s+not|not\s+(?:the|a|what|why|going|needed)|nothing\s+to\s+do\s+with)\b", re.I)
# It speaks of its own runtime in so many words: "I'm running 41/48 layers", "my model has 20B active parameters".
_ITS_OWN_RUNTIME = re.compile(r"\b(?:my|i['’]m|i\s+am|i['’]ve|i\s+have|i\s+run\w*|i\s+use)\b[^.!?\n]{0,50}"
                              r"\b(?:param\w*|layers?|gpus?|vram|ctx|context|batch|experts?|model|tok(?:en)?s?\s*(?:/|per))",
                              re.I)

# The record's timing, read back from the words timing_words and describe_turn write.
_T_READ = re.compile(r"([\d,]+) tokens read in ([\d.]+) s \(([\d.]+|-) tokens/s\)")
_T_WRITTEN = re.compile(r"([\d,]+) tokens written in ([\d.]+) s \(([\d.]+|-) tokens/s\)")
_T_ALL = re.compile(r"tokens written in ([\d.]+) s in all")
# a time said of the whole turn: "191 s total", "a total of 191 s", "191 s in all"
_WHOLE_AFTER = re.compile(r"\s*(?:total|in\s+total|in\s+all|overall|altogether|all\s+told|end\s+to\s+end)\b", re.I)
_WHOLE_BEFORE = re.compile(r"\b(?:a\s+)?total\s+(?:of\s+)?$", re.I)
# "generation" as the noun for a model call ("the last generation"), not the writing of tokens
_GENERATION_NOUN = re.compile(r"\bgenerations?\b(?!\s+(?:speed|rate|of\s+\d))", re.I)
# a figure inside quotation marks
_QUOTED_FIGURE = re.compile(r"^[\"“‘']|[\"”’']$")
_T_RETRIEVAL = re.compile(r"retrieval took ([\d.]+) ms")
_T_WAITED = re.compile(r"waited ([\d.]+) s for the model")
_T_TURN = re.compile(r"\((?:[a-z_]+), (\d+) s\):")
_T_MODEL = re.compile(r"([\d,]+) s of model time")


def _timings_in(record: str) -> Dict[str, List[float]]:
    """Seconds by part of the turn (retrieval, prompt, generation, wait, turn), and the rates (tokens/s)
    the record gives, from the record's own words."""
    text = str(record or "").lower()
    out: Dict[str, List[float]] = {k: [] for k in ("retrieval", "prompt", "generation", "wait", "turn", "call",
                                                    "prompt_rate", "generation_rate")}
    for m in _T_READ.finditer(text):
        out["prompt"].append(float(m.group(2)))
        if m.group(3) != "-":
            out["prompt_rate"].append(float(m.group(3)))
    for m in _T_WRITTEN.finditer(text):
        out["generation"].append(float(m.group(2)))
        if m.group(3) != "-":
            out["generation_rate"].append(float(m.group(3)))
    out["turn"] += [float(m.group(1)) for m in _T_ALL.finditer(text)]
    out["retrieval"] += [float(m.group(1)) / 1000.0 for m in _T_RETRIEVAL.finditer(text)]
    out["wait"] += [float(m.group(1)) for m in _T_WAITED.finditer(text)]
    out["turn"] += [float(m.group(1)) for m in _T_TURN.finditer(text)]
    out["call"] = [float(m.group(1).replace(",", "")) for m in _T_MODEL.finditer(text)]
    out["turn"] += out["call"]
    return out


@dataclass
class RuntimeFacts:
    """What is known of ELI's model, load and speed: the values a claim about them is held to."""
    parameters: List[float] = field(default_factory=list)     # in all, and per token
    layers: set = field(default_factory=set)
    experts: set = field(default_factory=set)
    ctx: set = field(default_factory=set)
    batch: set = field(default_factory=set)
    sizes_mb: set = field(default_factory=set)
    timing: Dict[str, List[float]] = field(default_factory=dict)
    text: str = ""            # the load's lines and the record, lower case: written by the pipeline, not by ELI


def runtime_facts(record: str = "", snapshot: Optional[Dict[str, Any]] = None) -> RuntimeFacts:
    """The facts of the load in force and the timing in `record`, for the claim check."""
    from eli.runtime.truth_report import _layers_on_gpu, current_load_report, load_record_lines
    snap = dict(snapshot) if snapshot is not None else current_load_report()
    facts = RuntimeFacts(timing=_timings_in(record))
    lines = load_record_lines(snap) if snap else []
    facts.text = ("\n".join(lines) + "\n" + str(record or "")).lower()
    path = str(snap.get("model_path") or "")
    try:
        from eli.core.gguf_sizes import model_facts, weights
        mf = model_facts(path) if path else None
        w = weights(path) if path else None
    except Exception:
        mf = w = None
    eff = dict(snap.get("effective") or {})
    req = dict(snap.get("requested") or {})
    if mf is not None:
        facts.parameters = [float(mf.parameters), float(mf.active_parameters)]
        if mf.experts:
            facts.experts |= {float(mf.experts), float(mf.experts_used)}
        if mf.trained_ctx:
            facts.ctx.add(float(mf.trained_ctx))
    blocks = int((mf.blocks if mf is not None else 0) or (w.blocks if w is not None else 0))
    n = eff.get("n_gpu_layers", snap.get("n_gpu_layers"))
    if blocks:
        facts.layers |= {float(blocks), float(blocks + 1)}
        if n is not None:
            on = _layers_on_gpu(int(n), blocks)
            facts.layers |= {float(on), float(blocks - on)}
            if int(n) >= 0:
                facts.layers.add(float(n))
    for x in (snap.get("tensor_split") or []):
        facts.layers.add(float(int(float(x or 0))))
    kept = snap.get("moe_experts_in_ram_layers")
    if kept:
        facts.layers.add(float(kept))
    for m in re.finditer(r"(\d+)\s*/\s*(\d+)\s+layers", str((snap.get("load_plan") or {}).get("text") or "")):
        facts.layers |= {float(m.group(1)), float(m.group(2))}
    if req.get("n_gpu_layers") is not None and int(req["n_gpu_layers"]) >= 0:
        facts.layers.add(float(req["n_gpu_layers"]))
    for v in (eff.get("n_ctx"), snap.get("n_ctx"), req.get("n_ctx")):
        if v:
            facts.ctx.add(float(v))
    for v in (eff.get("n_batch"), snap.get("n_batch"), req.get("n_batch")):
        if v:
            facts.batch.add(float(v))
    notes = " ".join(str(x) for x in ((snap.get("load_plan") or {}).get("notes") or []))
    facts.ctx |= {float(x) for x in re.findall(r"\bctx=(\d+)", notes)}
    facts.ctx |= {float(x) for x in re.findall(r"\b(\d+) tokens the model was trained on", notes)}
    facts.batch |= {float(x) for x in re.findall(r"\bbatch=(\d+)", notes)}
    for d in ((snap.get("load_plan") or {}).get("devices") or []):
        if isinstance(d, dict):
            facts.sizes_mb |= {float(d.get(k) or 0) for k in ("free_mb", "total_mb", "planned_mb") if d.get(k)}
    if w is not None and kept:
        facts.sizes_mb.add(sum(w.expert_bytes[:int(kept)]) / 2 ** 20)
    # and every count those lines give: "at 24255 tokens, experts of 22 of 40 layers" is the plan's own note
    said = "\n".join(lines)
    for pattern, known in ((_LAYERS_SAID, facts.layers), (_EXPERTS_SAID, facts.experts), (_TOKENS_SAID, facts.ctx)):
        known |= {v for m in pattern.finditer(said) for v in (_count_of(g) for g in m.groups() if g) if v is not None}
    return facts


def _count_of(raw: str) -> Optional[float]:
    low = str(raw or "").strip().lower()
    if low in _WORD_NUMBERS:
        return float(_WORD_NUMBERS[low])
    try:
        return float(low.replace(",", ""))
    except ValueError:
        return None


def _holds(raw: str, values: Iterable[float], scale: float = 1.0, *, at_least: bool = False) -> bool:
    """Whether a written figure is one of `values` (in the figure's unit, `scale` of the base unit) at the
    precision it is written to, rounded or cut there: "3 billion" holds for 3.45 billion, "2 minutes" for
    116 s, "about 11,000 tokens" for 11,650; "20" does not hold for 3.45, nor "2 minutes" for 248 ms."""
    said = _count_of(raw)
    if said is None:
        return False
    digits = str(raw).replace(",", "")
    # the place a figure is written to: its decimals, or the zeros a whole number ends in ("11,000")
    places = len(digits.split(".")[1]) if "." in digits else -(len(digits) - len(digits.rstrip("0")) or 0)
    if "." not in digits and said == 0:
        places = 0
    step = 10.0 ** -places
    for v in values:
        x = float(v) / scale
        if at_least and x >= said:
            return True
        if round(x, places) == said or abs(math.floor(x / step) * step - said) < step / 2:
            return True
    return False


def _sizes_in(text: str) -> set:
    """Every size a text states, in MiB ("16384 MiB", "29.66 GB")."""
    found = set()
    for m in _SIZE_SAID.finditer(str(text or "")):
        n = _count_of(m.group(1))
        if n is not None:
            found.add(float(n) * _MB[m.group(2).lower()])
    return found


def _in_words(raw: str, text: str) -> bool:
    """The figure as itself in a text (the user's own message, a reading): "48" is not in "1480"."""
    plain = str(raw or "").replace(",", "")
    return bool(re.search(r"(?<![\d.,])(?:" + re.escape(raw) + "|" + re.escape(plain) + r")(?![\d])", str(text or "")))


def _phases_named(sentence: str) -> List[str]:
    return [name for name, pat in _PHASES if pat.search(sentence)]


# Where one clause of a sentence ends: a figure is said of the part of the turn its own clause names
# ("writing ran at 7 tokens/s, and the whole turn took 3 minutes").
_CLAUSE_END = re.compile(r"[,;:—–]|\b(?:and|but|while|whereas|though|so)\b", re.I)


def _clause_of(sentence: str, start: int, end: int) -> str:
    before = [m.end() for m in _CLAUSE_END.finditer(sentence, 0, start)]
    after = _CLAUSE_END.search(sentence, end)
    return sentence[(before[-1] if before else 0):(after.start() if after else len(sentence))]


class Reason(str):
    """Why a sentence was cut, read as that sentence ("gives a count of 12 layers, ..."). `rule` is the
    check's wording without this reply's names and figures, so mistakes of one kind are counted together."""
    rule: str

    def __new__(cls, rule: str, **parts):
        reason = super().__new__(cls, rule.format(**parts))
        reason.rule = rule
        return reason


def rule_of(reason: str) -> str:
    """The rule a reason comes from: its own words when it names nothing of the reply."""
    return getattr(reason, "rule", "") or str(reason)


def runtime_claim_fault(sentence: str, facts: RuntimeFacts, *, asked: str = "", evidence: str = "") -> Optional[str]:
    """Why a sentence about ELI's own model, load or speed does not hold against the facts, or None.
    Figures are held to the model file, the load and the record's timing (a figure that is the user's own
    may be said back, but not put on a part of the turn it is not); a time put on a part nobody measured, a
    limit put on the hardware and upkeep advised as a cure each need a basis in the record."""
    s = str(sentence or "")
    low = s.lower()
    said_by_user = str(asked or "")
    known_text = f"{facts.text}\n{evidence}".lower()

    if facts.parameters and _PARAM_TALK.search(s):
        for m in _PARAMS_SAID.finditer(s):
            unit = m.group(2).lower()
            # a model named by its size ("the 12B one you ran before") is in the evidence or the user's words
            if not _holds(m.group(1), facts.parameters, _SCALE[unit]) and not _in_words(m.group(1), said_by_user) \
                    and not _in_words(m.group(0).replace(" ", ""), evidence):
                from eli.runtime.truth_report import count_words
                return (f"gives the model {m.group(1)} {m.group(2)} parameters, and its file counts "
                        f"{count_words(int(facts.parameters[0]))} in all, {count_words(int(facts.parameters[-1]))} per token")

    load_talk = bool(_LOAD_TALK.search(s))
    if facts.layers and load_talk:
        for m in _LAYERS_SAID.finditer(s):
            for raw in (m.group(1), m.group(2)):
                v = _count_of(raw) if raw else None
                if v is not None and v not in facts.layers and not _in_words(raw, said_by_user):
                    return Reason("gives a count of {count} layers, which is no count of this load's layers", count=raw)

    if facts.experts and load_talk:
        for m in _EXPERTS_SAID.finditer(s):
            for raw in (m.group(1), m.group(2)):
                v = _count_of(raw) if raw else None
                if v is not None and v not in (facts.experts | facts.layers) and not _in_words(raw, said_by_user):
                    return Reason("gives a count of {count} experts, which is not what the model file says", count=raw)

    if facts.ctx and load_talk:
        for m in _CTX_SAID.finditer(s):
            raw, k = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
            scales = (1000.0, 1024.0) if k else (1.0,)
            if not any(_holds(raw, facts.ctx, sc) for sc in scales) and not _in_words(raw, said_by_user):
                return Reason("gives a context of {size}, which is not this load's", size=f"{raw}{k or ''}")

    if facts.batch and load_talk:
        for m in _BATCH_SAID.finditer(s):
            if not _holds(m.group(1), facts.batch) and not _in_words(m.group(1), said_by_user):
                return Reason("gives a batch of {size}, which is not this load's", size=m.group(1))

    timing = facts.timing or {}
    for m in _RATE_SAID.finditer(s):
        rates = timing.get("generation_rate", []) + timing.get("prompt_rate", [])
        lo, hi = _count_of(m.group(1)), _count_of(m.group(2)) if m.group(2) else None
        if hi is not None:
            # "1.1–1.3 tokens/s" holds 1.1 and 1.3: within the range at the places it was said to
            places = max(len((g.split(".") + [""])[1]) for g in (m.group(1), m.group(2)))
            tol = 0.5 * 10 ** -places
            ok = any(lo - tol <= r <= hi + tol for r in rates)
        else:
            ok = _holds(m.group(1), rates)
        if not ok and not _in_words(m.group(1), said_by_user):
            return (f"gives a speed of {m.group(0).strip()}, and the record timed "
                    + (", ".join(f"{r:.1f}" for r in rates) + " tokens/s" if rates else "no speed at all"))

    if _TIME_SPENT.search(s):
        for m in _TIME_SAID.finditer(s):
            named = _phases_named(_clause_of(s, m.start(), m.end())) or _phases_named(s)
            unit = (m.group(3) or m.group(4) or "s").lower()
            scale = (0.001 if unit.startswith(("ms", "milli")) else 60.0 if unit.startswith("min")
                     else 3600.0 if unit.startswith("h") else 1.0)
            raw, at_least = m.group(1), bool(m.group(2))
            if _in_words(raw, said_by_user) and _QUOTED_FIGURE.search(s[max(0, m.start() - 1):m.end() + 1]):
                continue                      # the user's own figure, said back in quotes ("the "12 minutes" you felt")
            # "at 20 tokens a second, every 1,000 tokens I write costs about 50 s": arithmetic, not a time measured
            speeds = timing.get("generation_rate", []) + timing.get("prompt_rate", []) + [
                v for r in _RATE_SAID.finditer(s) for v in (_count_of(g) for g in r.groups() if g) if v]
            if _holds(raw, [_count_of(t.group(1)) / v for t in _TOKENS_SAID.finditer(s) for v in speeds if v], scale):
                continue
            measured = [p for p in named if p != "turn"] or (["turn"] if "turn" in named else [])
            if _WHOLE_AFTER.match(s[m.end():]) or _WHOLE_BEFORE.search(s[:m.start()]):
                measured = ["turn"]           # "took 191 s total": the whole turn, whatever else the clause names
            if measured:
                whole_turn = measured == ["turn"]
                values = [v for p in measured for v in timing.get(p, [])]
                if "generation" in measured and _GENERATION_NOUN.search(_clause_of(s, m.start(), m.end())):
                    values += timing.get("call", [])   # "the last generation (188 s)": the model call, as its reading says
                if whole_turn:
                    values += timing.get("prompt", []) + timing.get("generation", [])
                if whole_turn and _in_words(raw, said_by_user):
                    continue                  # the time they saw the turn take, said back to them
                if not values:
                    return Reason("puts {time} on the {phase}, which the record did not time", time=f"{raw} {m.group(3) or 's'}", phase=measured[0])
                if not _holds(raw, values, scale, at_least=at_least):
                    return (f"puts {raw} {m.group(3) or 's'} on the {measured[0]}, and the record timed it at "
                            + ", ".join(f"{v:.1f} s" if v >= 1 else f"{v * 1000:.0f} ms" for v in values[:4]))
            elif _UNMEASURED.search(s):
                return (f"puts {raw} {m.group(3) or 's'} on {_UNMEASURED.search(s).group(0).lower()}, "
                        f"which nothing measured")

    choke = _BOTTLENECK.search(s)
    if choke and not _NOT_ADVISED.search(s[max(0, choke.start() - 30):choke.start()]):
        named = [p for p in _phases_named(s) if p != "turn"]
        if not named and _UNMEASURED.search(s):
            return Reason("puts the time on {what}, which nothing measured", what=_UNMEASURED.search(s).group(0).lower())
        worst = {p: max(timing.get(p) or [0.0]) for p in ("retrieval", "prompt", "generation", "wait")}
        most = max(worst.values())
        if named and most > 0 and all(worst[p] < most for p in named):
            return (f"puts the time on the {named[0]}, which the record timed at "
                    f"{worst[named[0]]:.1f} s against {most:.1f} s elsewhere")

    if _LIMIT.search(s) and _HARDWARE.search(s) and not _LIMIT_BASIS.search(s):
        return ("puts the load down to a limit of the hardware, and the record shows none: only what fitted "
                "the memory free when the plan was made")

    upkeep = _MAINTENANCE.search(s)
    if upkeep and not _NOT_ADVISED.search(s[:upkeep.start()]):
        thing = upkeep.group(0).lower().split()[0]
        if thing[:5] not in facts.text:
            return Reason("advises upkeep ({upkeep}) that nothing in the record calls for", upkeep=upkeep.group(0))

    # A size holds when the load or a reading states that size: "~32GB total VRAM" passed on 2026-12-01 because
    # "32" was in the evidence ("tensor_split [32.0, 9.0]"), on two cards of 16 GB in all.
    stated = set(facts.sizes_mb) | _sizes_in(known_text)
    for m in _SIZE_SAID.finditer(s):
        if not (_HARDWARE.search(s) or re.search(r"\b(?:memory|weights|experts|model)\b", low)):
            break
        mb = _MB[m.group(2).lower()]
        if not (_holds(m.group(1), stated, mb) or _holds(m.group(1), stated, mb * 1000 / 1024)
                or _holds(m.group(1), _sizes_in(said_by_user), mb)):
            if facts.sizes_mb or known_text.strip():
                return Reason("gives {figure}, which neither the load nor the reading shows", figure=f"{m.group(1)} {m.group(2)}")
    return None


def _plain_line(text: str) -> str:
    return re.sub(r"[\W_]+", " ", str(text or "").lower()).strip()


def _prompt_lines(instructions: Any) -> frozenset:
    """The prompt's lines and sentences, each as plain words: what a reply that reads its prompt back
    repeats."""
    out = set()
    for line in str(instructions or "").splitlines():
        for part in [line] + re.split(r"(?<=[.!?])\s+", line):
            plain = _plain_line(part)
            if plain:
                out.add(plain)
    return frozenset(out)


# A section tag of ELI's prompt, alone or opening a line: "[CONTINUITY GUARD]", "[frequent_behavior] ..."
_PROMPT_TAG = re.compile(r"^\s*\[([^\]\n]{2,80})\]")


def _reads_a_prompt_line(said: str, lines: frozenset, instructions: str) -> bool:
    """`said` (lower case, spaces collapsed) is a line of the prompt said back: a whole line of it of three
    words or more, a line opening with one of the prompt's own section tags, or a long line of it with a word or two
    changed (the model wrote "behavior" for the prompt's "behaviour")."""
    import difflib
    plain = _plain_line(said)
    if not plain:
        return False
    # three words at least: a two-word line ("Saved it.") may be the reply's own, and in the history too
    if len(plain.split()) >= 3 and plain in lines:
        return True
    tag = _PROMPT_TAG.match(said)
    if tag and f"[{tag.group(1)}]" in instructions:
        return True
    if len(plain) >= 30:
        near = [ln for ln in lines if abs(len(ln) - len(plain)) <= max(4, len(plain) // 10)]
        return any(difflib.SequenceMatcher(None, plain, ln).ratio() >= 0.92 for ln in near)
    return False


def _word_runs(text: Any, n: int = 4) -> set:
    """Every run of `n` words in `text`, lower case: what two texts share when one is stitched from the other."""
    words = re.findall(r"[a-z0-9'’]+", str(text or "").lower())
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


def _mostly_from(said: str, runs: set) -> bool:
    """Most of a sentence's runs of words are the prompt's: a reply stitched from fragments of its prompt
    ("User is named …; User prefers …; Said: …"), which no line of the prompt matches whole."""
    mine = _word_runs(said)
    return bool(runs) and len(mine) >= 4 and len(mine & runs) * 2 > len(mine)


# A line of the conversation as the prompt lays it out, a speaker after its time ("[20:19] You: …"), or the time
# alone on a line ("[today 20:21]"). A record line that says what was done ("[today 18:34] “…” -> CHAT") is a report.
_TRANSCRIPT_LINE = re.compile(
    r"^\W*\[(?:(?:today|yesterday)\s+)?\d{1,2}:\d{2}\d*\]?\s*(?:(?:you|user|eli|me|assistant)\s*:|\W*$)", re.I)
# A message about the conversation itself, whose answer may quote it.
_ASKS_OF_THE_CONVERSATION = re.compile(
    r"\b(?:said|say|told|tell|asked|earlier|before|history|transcript|conversation|messages?|talk(?:ed)?|"
    r"discuss(?:ed)?|recap|summar\w*|quote)\b", re.I)


class _Check:
    """One turn's claim check, fed a reply one unit (sentence or line) at a time."""

    def __init__(self, evidence: str = "", instructions: str = "", loaded: Optional[Dict[str, Any]] = None):
        self._instructions = " ".join(str(instructions or "").lower().split())
        self._loaded = loaded            # the loader's report; the live one when None
        # The prompt line by line, for a short line read back whole (a section's tag, "Use the name freely.")
        self._instruction_lines = _prompt_lines(instructions)
        self._instruction_runs = _word_runs(instructions)
        # what was dropped for reading the prompt back: never served, even in place of an empty reply
        self._echoed: List[str] = []
        facts = _turn_context()
        self._facts = facts
        asked = str(facts.get("user_input") or "")
        self._asked = asked
        # About ELI by its wording or by what ELI had just done (the record), inside a turn; outside
        # one there is no record to read, only the wording.
        self.about_self = about_eli(asked) if facts else asks_about_own_behaviour(asked)
        # One evidence for the turn: what an earlier pass over this reply was given still stands
        # behind it here (the stored copy was checked with none, and lost a figure the screen kept).
        evidence = _turn_evidence(facts, evidence)
        self._writing = bool(_ASKED_TO_WRITE.search(asked))
        # Whether the user asked ELI to do something: only then is "nothing was carried out" news.
        try:
            from eli.runtime.command_splitter import is_request, read_message, starts_with_command
            self.asked_to_act = any(
                is_request(part["said"]) or (part["tells"] and starts_with_command(part["tells"]))
                for part in read_message(asked))
        except Exception:
            self.asked_to_act = True
        # What the pipeline recorded, plus the user's own words. Not ELI's. On a turn about ELI the
        # record is read here when nothing put it in front of the model (the cause checks need it).
        # With it, what this turn's answer is written from (note_evidence) and what commands printed in this
        # conversation: a name, figure or cause that is in them was given to it.
        self._given = f"{facts.get('_written_from') or ''}\n{_printed_by_commands(facts)}".lower().strip()
        self._given_stems = _stems(self._given)
        self._raw_evidence = f"{without_own_prose(evidence)}\n{self._given}"
        self._record = str(facts.get("_record") or "").lower()
        if self.about_self and not self._record:
            self._load_record()
        # Asked about its own speed, model or load, the load's own facts are part of the record: a cause
        # the loader wrote down ("experts of the first 40 layers in RAM") may be given, and the figures
        # and causes it does not show are held to it (runtime_claim_fault).
        self._runtime_turn = asks_about_own_runtime(asked)
        self._rt: Optional[RuntimeFacts] = None
        if self._runtime_turn:
            self._with_the_load()
        self._fault = bool(self._record) and (asks_about_fault(asked) or reacts_to_last_reply(asked)
                                              or self._follows_a_failure())
        self._evidence = f"{self._raw_evidence}\n{self._record}\n{asked}".lower()
        _did = _ASKED_IF_IT_DID.search(asked)
        # Not the question itself: it holds the very word.
        self._yes_unbacked = bool(_did) and _did.group(1)[:4].lower() not in (
            f"{without_own_prose(evidence)}\n{self._record}\n{' '.join(facts.get('executed_actions') or [])}".lower())
        self._record_and_asked = f"{self._record}\n{asked.lower()}"
        self._record_stems = _stems(self._record_and_asked) if self._record else set()
        # The record and that output are in the prompt to be spoken of: saying them is not reading the prompt back.
        self._instruction_runs = self._instruction_runs - _word_runs(f"{self._record}\n{self._given}")
        self._locating = False         # under a lead that says where things are ("lives in two places:")
        self._source = None            # the file of ELI's code the reply last named, for code it quotes from it
        self._heading: Optional[str] = None
        self._dropped_under_heading = False
        self._last_dropped = False
        # A question about a period: the days in it that have anything recorded.
        self._period_window = facts.get("_period_window")
        self._period_days = set(facts.get("_period_days") or [])
        self._skip_section = False
        self._live = _live_facts()
        self.unrecorded_days: List[str] = []
        self.denied_record = False     # a sentence denied the record of a period that is in hand
        self._told_the_period = False  # and a sentence that was kept told it all the same
        self._period_stems = _stems("\n".join(str(x) for x in (facts.get("_period_lines") or []))) - _stems(asked)
        self._line_open = False  # served text since the last newline
        self.dropped: List[str] = []
        self.dropped_why: List[Dict[str, str]] = []
        self.kept_words = 0
        self.code_served = False
        self.claimed_acting = False
        self._lead: Optional[str] = None
        # Where the reply put its answer in output nothing produced (kept_words at that point), whether it
        # asked to be waited for with nothing running, and whether it kept a promise the follow-through
        # carries out (runtime.action_commitment): then the wait and the output were ahead of that work.
        # The follow-through runs on a streamed reply only (the engine notes `stream` on the turn): in one
        # returned whole, nothing carries a promise out, and it backs nothing.
        self._presented_at: Optional[int] = None
        self._waited = False
        self._promised = False
        self._followed_through = bool(facts.get("stream"))
        self._presenting = False       # inside the lines under a label of output nothing produced
        self._newlines = 0             # line breaks at the end of what was fed
        self._new_paragraph = False    # the unit being fed follows a blank line

    def _load_record(self) -> None:
        """The pipeline's record of the last turns, read once a turn and kept on it, for the checks
        and for the model when the reply is said again."""
        if not self._facts:
            return
        if self._facts.get("_record_lines"):
            self._record = str(self._facts.get("_record") or "\n".join(self._facts["_record_lines"])).lower()
            self._record_stems = _stems(f"{self._record}\n{self._asked.lower()}")
            self._record_and_asked = f"{self._record}\n{self._asked.lower()}"
            return
        if not self._facts.get("request_id"):
            return                   # not a turn the pipeline records
        try:
            from eli.memory.memory import get_memory
            mem = get_memory()
        except Exception:
            mem = None
        rows = list(((self._facts.get("_about_eli") or {}).get("rows")) or []) or recent_turn_rows(mem, limit=8)
        lines = format_turn_rows(rows)
        if not lines:
            return
        period = "\n".join(str(x) for x in (self._facts.get("_period_lines") or []))
        self._facts["_record_lines"] = lines
        self._facts["_record"] = "\n".join(lines) + ("\n" + period if period else "") + (
            "\n" + str(self._facts.get("_live_facts")) if self._facts.get("_live_facts") else "")
        self._record = str(self._facts["_record"]).lower()
        self._record_stems = _stems(f"{self._record}\n{self._asked.lower()}")
        self._record_and_asked = f"{self._record}\n{self._asked.lower()}"
        self._evidence = f"{self._raw_evidence}\n{self._record}\n{self._asked}".lower()

    def _with_the_load(self) -> None:
        """The facts of the load in force and the record's timing, read once; the record extended by them."""
        if self._rt is not None:
            return
        self._rt = runtime_facts(self._record)
        self._record = self._rt.text
        self._record_and_asked = f"{self._record}\n{self._asked.lower()}"
        self._record_stems = _stems(self._record_and_asked)
        self._evidence = f"{self._raw_evidence}\n{self._record}\n{self._asked}".lower()

    def _runtime_fault(self, sentence: str) -> Optional[str]:
        """What a sentence about ELI's own model, load or speed gets wrong (runtime_claim_fault), on a turn
        about ELI or when the sentence speaks of its own runtime in so many words."""
        if not (self.about_self and (self._runtime_turn or _RUNTIME_THING.search(sentence)
                                     or _TIME_SPENT.search(sentence))) and not _ITS_OWN_RUNTIME.search(sentence):
            return None
        if self._rt is None:
            # read for this sentence only: the record the other checks hold the reply to stays as it was
            self._rt = runtime_facts(self._record)
        return runtime_claim_fault(sentence, self._rt, asked=self._asked, evidence=self._raw_evidence)

    def _recent_rows(self) -> List[Dict[str, Any]]:
        return list(((self._facts.get("_about_eli") or {}).get("rows")) or [])

    def _follows_a_failure(self) -> bool:
        rows = self._recent_rows()
        return bool(rows) and not rows[-1].get("ok", True) and refers_to_recent_action(self._asked, rows)

    def _ran(self) -> List[str]:
        """The actions that ran this turn, and in the rest of a message whose commands ran, theirs."""
        ran = [str(a) for a in (self._facts.get("executed_actions") or [])]
        agreed = _agreed_done()
        if agreed:
            ran += [str(a) for a in (agreed.get("ran") or [])]
        return [a for a in dict.fromkeys(a.upper() for a in ran) if a]

    def _anything_ran(self) -> bool:
        """Whether anything was carried out this turn (an action, or a search the escalation made itself),
        or in the rest of a message whose commands ran."""
        return bool(self._ran()) or self._escalation_looked_up() or _carried_out_before()

    def _escalation_looked_up(self) -> bool:
        """Whether the grounding escalation looked something up itself this turn, on the web or in more of
        ELI's evidence (grounding_escalation notes it). That the turn escalated is not that: offline, the
        escalation answers from the model's own knowledge and searches nothing."""
        return bool(self._facts.get("escalation_looked_up"))

    def _looked_something_up(self) -> bool:
        """Whether a lookup ran this turn: a search or fetch among the actions carried out (the escalation's
        web search is one of them), a search the escalation made itself, or the commands of the rest of a
        message."""
        return (_carried_out_before() or self._escalation_looked_up()
                or any(_LOOKUP_ACTION.search(a) for a in self._ran()))

    def _presents_what_nothing_gave(self, unit: str) -> bool:
        """A label presenting a search's or a tool's output (presents_output) on a turn where nothing ran.
        Not in what the user asked to have written."""
        return not self._writing and presents_output(unit) and not self._anything_ran()

    def _backed(self, sentence: str) -> bool:
        """Whether what ran this turn can stand behind the sentence: an action it is about (a word of
        it, its verb or what it acts on, is a word of the action's name or of what the catalogue says
        the action does), or, for a sentence about looking something up, an action that looked. A
        memory lookup does not stand behind "I am starting the background job for the three folders",
        and a song played does not stand behind "I have logged that one title is an alias for another"."""
        from eli.execution.route_contracts import changes_something
        said = _words_of(sentence) | set(re.findall(r"[a-z]+", sentence.lower())) & set(act_verbs())
        ran = self._ran()
        for action in ran:
            if _shares_a_word(said, _action_words(action)):
                return True
        # "Consider it done." names no act of its own: it is about what was asked, and stands when
        # something that does things ran. "I've enabled verbose logging" names one, and a timer set
        # does not stand behind it.
        names_an_act = any(_shares_a_word([w], [v]) for w in said for v in act_verbs() if len(v) > 2) or any(
            w in machine_things() for w in said) or bool(_ENABLED_CLAIM.search(sentence) and re.search(
                r"\b(?:logging|audit|tracking|monitoring|recording|verbose|filter|threshold|setting|config|mode|index|"
                r"pipeline|memory|retrieval|gating)", sentence, re.I))
        if not names_an_act and any(changes_something(a) for a in ran + (["_AGREED"] if _agreed_done() else [])):
            return True
        agreed = _agreed_done()
        if agreed and not agreed.get("ran"):
            # what ran in the rest of the message is known by the words of its results ("Opened app:
            # Spotify"): the sentence's own act has to be one of them
            done = _words_of(str(agreed.get("done") or "")) | set(re.findall(r"[a-z]+", str(agreed.get("done") or "").lower()))
            acts = {v for v in act_verbs() if len(v) > 2 and any(_shares_a_word([w], [v]) for w in said)}
            if acts and _shares_a_word(acts, done):
                return True
        return any(not changes_something(a) for a in ran) and bool(_READ_WORD.search(sentence))

    def _states_what_is_true(self, sentence: str) -> bool:
        """Every specific the sentence names (a file, a figure) is in the live facts."""
        named = [a or b for a, b in _SPECIFIC.findall(sentence)]
        return bool(named) and bool(self._live) and all(n.lower().strip(" .") in self._live for n in named)

    def _invented_maker(self, sentence: str) -> Optional[str]:
        m = _NAMES_ITS_MAKER.search(sentence)
        if not m:
            return None
        maker = (m.group("a") or m.group("b") or "").strip()
        # a person or company by name; "you" or "a small team" is not checked against anything
        names = re.findall(r"\b[A-Z][\w&.-]+", maker)
        if not names or all(n.lower() in self._live for n in names):
            return None
        return maker

    def _denies_what_it_can(self, sentence: str) -> Optional[str]:
        """The action that shows a denial of an ability false: ELI has one for the act, and nothing has
        shown it cannot run here (its capability state, or a run of it that failed on the last turns:
        right after two failed screen reads, "I can't see your screen" is true)."""
        failed = {str(r.get("action") or "").upper() for r in self._recent_rows() if not r.get("ok", True)}
        if _DENIES_A_READ.search(sentence):
            things = _words_of(_DENIES_A_READ.search(sentence).group(0)) - {"have", "live", "what", "your"}
            candidates = [a for a in _catalogue_actions() if _shares_a_word(things, _action_words(a))]
            if any(a in failed for a in candidates):
                return None          # it tried that kind of read and it failed: saying so is true
            standing = [a for a in candidates if _may_run(a)]
            return standing[0] if standing else None
        act = _denied_act(sentence)
        if not act:
            return None
        action = _can_do(act)
        return action if action and action not in failed else None

    def _against_the_source(self, s: str) -> str:
        """A file of ELI's code the reply names, and code it quotes from it, held to the code. Asked where the GPU
        split was set, a reply gave "core/hardware_profile.py, Line 143: `gpu_split = self.config.get('gpu_layers',
        26)`" and "runtime/llm_engine.py, Line 78": neither the line nor the second file existed."""
        named = _eli_source_named(s)
        if named is not None:
            path, as_named, ours = named
            self._source = path if ours else None
            if ours and path is None and as_named.lower() in self._given:
                self._source = None            # a command printed it: a file of another copy or project
            elif ours and path is None:
                self._source = as_named        # its lines are quoted from a file that is not there either
                return Reason("names {name}, which is not in ELI's code", name=as_named)
        if self._source is not None and _LINE_REF.search(s):
            if isinstance(self._source, str):
                return Reason("quotes {source}, which is not in ELI's code", source=self._source)
            for code in _QUOTED_CODE.findall(s):
                if _SOURCE_REF.fullmatch(code.strip()):
                    continue                   # the file's own name in backticks
                if not _code_in(self._source, code):
                    return Reason("quotes code that is not in {file}", file=self._source.name)
        return ""

    def _narrates(self, sentence: str) -> str:
        """Why a sentence tells of the conversation instead of taking part in it, or "": it speaks of the
        person as "the user" or of ELI by name in the third person (the prompt's register), or it is a line of
        the conversation's record as the prompt lays it out. Not when the message itself speaks of users or of
        ELI, asks about the conversation, or asks for writing (a story or a spec may tell of a user)."""
        asked = self._asked.lower()
        if self._writing:
            return ""
        if _TRANSCRIPT_LINE.match(sentence) and not _ASKS_OF_THE_CONVERSATION.search(asked):
            return "reads its context back"
        from eli.cognition.reply_check import tells_of_the_conversation
        if tells_of_the_conversation(sentence, asked):
            return "talks about the conversation instead of taking part in it"
        return ""

    def why(self, unit: str) -> str:
        s = str(unit or "")
        if not s.strip() or is_settled(s):
            return ""
        if not self._writing and is_a_pretend_tool_call(s):
            # dropped, and the turn says nothing was carried out unless something did run
            self.claimed_acting = self.claimed_acting or not self._ran()
            return "is a tool call written out, and nothing ran because of it"
        if self._presents_what_nothing_gave(s):
            # the lines under it are that output too (_unit), and the reply's answer was put in it
            self._presenting = True
            self._presented_at = self.kept_words
            return "presents the output of a search or tool, and nothing ran this turn"
        if self._last_dropped and self._presented_at is not None and _FOLLOWS.search(s):
            return "draws on output that was dropped"
        maker = self._invented_maker(s)
        if maker:
            return Reason("names {maker} as its maker, and the licence names someone else", maker=maker)
        source = self._against_the_source(s)
        if source:
            return source
        # Smaller models read their prompt back: "You always know today's weekday and date", its section tags
        # ("[CONTINUITY GUARD]"), a short line of it whole, or a line of it with a word re-spelt.
        said = " ".join(s.lower().split())
        if self._instructions and len(said) >= 30 and said in self._instructions:
            return "reads its own instructions back"
        if self._instruction_lines and _reads_a_prompt_line(said, self._instruction_lines, self._instructions):
            return "reads its own instructions back"
        # a command or a path quoted is the same words wherever it is said
        if _mostly_from(re.sub(r"`[^`]*`", " ", said), self._instruction_runs):
            return "reads its own instructions back"
        narrated = self._narrates(s)
        if narrated:
            return narrated
        if _DENIES_A_READ.search(s) or _DENIES_AN_ABILITY.search(s):
            able = self._denies_what_it_can(s)
            if able:
                return Reason("says it cannot do what it can ({able})", able=able)
        if self._facts.get("_period_found") and _denies_the_record(s):
            self.denied_record = True
            return "says it has no record of that period, and the record of it is in hand"
        if self._period_window:
            named = days_named(s, self._period_window)
            missing = [d for d in named if d not in self._period_days]
            if missing and len(missing) == len(named):
                for d in missing:
                    if d not in self.unrecorded_days:
                        self.unrecorded_days.append(d)
                return Reason("writes about {days}, when nothing is recorded that day", days=", ".join(missing))
        try:
            from eli.cognition.output_governor import contradicts_the_loaded_placement
            if contradicts_the_loaded_placement(s, self._loaded):
                return "says the model is wholly on the GPU, and the loader put part of it in RAM"
        except Exception:
            log.debug("loaded-placement check skipped", exc_info=True)
        ran = self._backed(s) or self._states_what_is_true(s)
        if not ran and _CHANGING_ITSELF.search(s):
            return "says it is changing its own code, and nothing did"
        if not ran and _ENABLED_CLAIM.search(s):
            return "reports a change nothing made"
        if _WRITES_TO_MEMORY.search(s) and not (set(self._ran()) & _memory_writing_actions()):
            return "says it wrote something to its memory, and nothing did"
        if not ran and _says_it_acted(s):
            self.claimed_acting = True
            return "says it did or is doing something, and nothing was carried out this turn"
        if (not self._writing and not self._promised and not self._anything_ran()
                and asks_to_wait(s, followed_through=self._followed_through)):
            self._waited = True
            return "asks to be waited for, and nothing is running or promised this turn"
        if not ran and _STANDING_PROMISE.search(s) and _SAYS_IT_DID.search(s):
            return "says it changed something so that it will not happen again, and nothing was changed"
        if not ran and _STANDING_PROMISE.search(s) and _COMMITS.search(s) and (
                self.about_self or _names_one_of_its_acts(s)):
            return "promises a standing change a reply cannot make"
        left = _states_a_thing_left(s)
        if left and not self._state_on_record(left):
            return Reason("says {thing} is {state}, and nothing read that", thing=left[0], state=left[1])
        if _REPORTS_SEEING.search(s) and not self._looked():
            return "says what the screen or an image shows, and nothing looked at one"
        try:
            from eli.cognition.query_planner import wrong_day_now
            wrong_day = "" if self._writing else wrong_day_now(s)
        except Exception:
            log.debug("weekday check skipped", exc_info=True)
            wrong_day = ""
        if wrong_day:
            return wrong_day
        nowhere = _put_nowhere(s, self._evidence) or (self._locating and _invented_path(s, self._evidence))
        if nowhere:
            self.claimed_acting = True
            return Reason("says a file is at {path}, and nothing is there", path=nowhere)
        if _FROM_A_LOOKUP.search(s) and not self._looked_something_up():
            return "says its answer comes from a search, and none ran this turn"
        if self._yes_unbacked and _SAYS_YES.match(s):
            return "says yes to what the record does not show"
        if _INVENTED_SELF_METRIC.search(s) and (self.about_self or _SPEAKS_OF_ITS_OWN.search(s)) and not all(
                _figure_in(n, u, self._evidence) or _measured_figure_holds(s, n, u) for n, u in _figures_of(s)):
            return "states a figure about its own work that nothing recorded"
        runtime = self._runtime_fault(s)
        if runtime:
            return runtime
        # What ELI says of its own workings is held to what it has and what was recorded, whatever the
        # question was: on a turn about ELI every sentence; on any other, the ones that speak of its
        # own parts or records ("there are no `VR_JOIN` events recorded", "my internal routing ...").
        own = self.about_self or speaks_of_its_own_workings(s)
        if not own:
            return ""
        name = _invented_identifier(s, self._evidence)
        if name:
            return Reason("names `{name}`, which ELI does not have", name=name)
        path = _invented_path(s, self._evidence)
        if path:
            return Reason("names {path}, which does not exist", path=path)
        if not ran and _INVENTED_FIX.search(s) and not any(
                w.lower() in known_identifiers() for w in re.findall(r"\b[A-Z][A-Z_]{3,}\b", s)) and not (
                self._given and _supported(s, self._record_stems | self._given_stems) >= _SUPPORT_NEEDED):
            return "proposes a fix ELI has no action for"
        # A question or an offer says nothing is so: on 2026-12-01 "want me to strip this down instead of dumping
        # the whole config next time?" was cut as a cause the record did not carry. One that points back at a
        # sentence just cut ("want me to run that now?") goes with it.
        if _asks(s):
            if self._last_dropped and len(s.split()) <= 30 and _REFERS_BACK.search(s):
                return "rests on a claim that was dropped"
            return ""
        explains = bool(_INTERNALS.search(s) or _EXPLAINS.search(s))
        if explains and (self._fault or speaks_of_its_own_workings(s) or (self.about_self and _A_PART.search(s))):
            if not self._record:
                self._load_record()
            if self._record:
                # what this turn's own pipeline said happened (a reply held back) is part of the record
                own = str((self._facts or {}).get("held_back") or "").lower()
                term = _unrecorded_internal(s, f"{self._record_and_asked}\n{own}\n{self._given}")
                if term:
                    return Reason("gives '{term}' as a cause, which the record does not show", term=term)
                # Held to the record's words: a cause, unless it is ELI's account of the conversation itself
                # and names no part of it ("if it looks like a wall of text, that's because I dumped the
                # internal state to answer your question" was cut the same day; the reply read as a list).
                talk = _ABOUT_THE_TALK.search(s) and not _NAMES_A_PART.search(s)
                if _EXPLAINS.search(s) and not talk:
                    share = _supported(s, self._record_stems | _stems(own) | self._given_stems)
                    if share < _SUPPORT_NEEDED:
                        return Reason("explains a cause the record does not carry ({share:.0%} of it is there)", share=share)
        if self._last_dropped and len(s.split()) <= 30 and _FOLLOWS.search(s):
            return "rests on a claim that was dropped"
        return ""

    def _state_on_record(self, left: tuple) -> bool:
        """Whether what was read or recorded says the thing was left in that state: the result of an
        action this turn (`action_results`, what each one said, when the executor notes it), the rest of
        the message's results, the record, or the evidence."""
        state = str(left[1]).lower()
        said = [str(r.get("said") or r.get("response") or "") for r in (self._facts.get("action_results") or [])
                if isinstance(r, dict)]
        agreed = _agreed_done()
        if agreed:
            said.append(str(agreed.get("done") or ""))
        # not the question: "is shuffle off now?" holds the very word
        where = "\n".join(said + [self._raw_evidence, self._record]).lower()
        return bool(re.search(r"\b" + re.escape(state) + r"\b", where))

    def _looked(self) -> bool:
        """Whether anything looked at the screen or a picture this turn (or in the rest of the message),
        or an ambient glance is in what the model was given (runtime.conversation_thread labels it)."""
        return any(_LOOKED.search(a) for a in self._ran()) or "ambient screen glance" in self._evidence

    def drop(self, unit: str) -> None:
        """A unit dropped before it was fed (a patch presented from a reply): a "Done." held back
        before it was the report of that, and goes with it."""
        self.dropped.append(unit.strip())
        if self._lead is not None:
            self.dropped.append(self._lead)
            self._lead = None
            self.claimed_acting = True
        self._last_dropped = True

    def feed(self, unit: str) -> List[str]:
        """The text to serve now for this unit: nothing, the unit, or a held heading and the unit."""
        unit = str(unit or "")
        blank = not unit.strip()
        self._new_paragraph = not blank and self._newlines >= 2     # a blank line before it
        out = self._feed(unit)
        self._newlines = (self._newlines if blank else 0) + unit[len(unit.rstrip()):].count("\n")
        for piece in out:
            if piece:
                self._line_open = not piece.endswith("\n")
        return out

    def _dropped(self, unit: str, why: str = "") -> List[str]:
        self.dropped.append(unit)
        # for the failure record: each sentence cut, with the check that cut it
        self.dropped_why.append({"said": " ".join(unit.split()), "why": str(why), "rule": rule_of(why)})
        from eli.kernel.request_context import note_turn_fact
        note_turn_fact("claims_dropped", list(self.dropped_why))
        # the dropped sentence ended its line: end the line for what was served before it
        return ["\n"] if (self._line_open and "\n" in unit[len(unit.rstrip()):]) else []

    def _feed(self, unit: str) -> List[str]:
        if not unit:
            return []
        if not unit.strip():
            return [unit] if (self._heading is None and self._lead is None and not self._presenting) else []
        if self._lead is not None:
            # a "Done." held back: what follows says whether it was a report
            lead, self._lead = self._lead, None
            if _says_it_acted(unit) or _put_nowhere(unit, self._evidence) or self._presents_what_nothing_gave(unit):
                self.dropped.append(lead)
                self.claimed_acting = True
                return self._unit(unit)
            return self._unit(lead) + self._unit(unit)
        if _DONE_LEAD.match(unit) and not self._anything_ran():
            self._lead = unit
            return []
        return self._unit(unit)

    def _unit(self, unit: str) -> List[str]:
        if self._presenting and (_HEADING.match(unit) or (self._new_paragraph and not (
                _LIST_ITEM.match(unit) or _FIELD.match(unit)))):
            # the output ends at a heading, or at a paragraph that is not one more item or field of it
            self._presenting = False
        if _HEADING.match(unit):
            out = [] if (self._heading is None or self._dropped_under_heading) else [self._heading]
            # a heading can carry the invention too ("The Temporal Drift"); its section stands without it,
            # unless the heading is a day with nothing recorded: then everything under it was made up
            titled = self.why(unit)
            self._skip_section = bool(titled) and titled.startswith("writes about ")
            if titled:
                out += self._dropped(unit, titled)
            self._heading, self._dropped_under_heading, self._last_dropped = (None if titled else unit), False, False
            return out
        if self._period_window and _is_day_label(unit, self._period_window):
            # a day label written inline ("... --- **Wednesday, 7 October**") opens a section like a heading
            self._skip_section = all(d not in self._period_days for d in days_named(unit, self._period_window))
        reason = (self.why(unit) or ("sits under a day with nothing recorded" if self._skip_section else "")
                  or ("is part of output presented from a search or tool that did not run" if self._presenting else ""))
        # a lead saying where things are holds the list under it to the disk ("lives in two places:")
        if _LOCATING_LEAD.search(unit.rstrip()):
            self._locating = True
        elif self._locating and not _LIST_ITEM.match(unit):
            self._locating = False
        if reason:
            log.debug("[SELF-CLAIM] dropped a sentence that %s: %s", reason, unit.strip()[:100])
            if reason == "reads its own instructions back":
                self._echoed.append(unit)
            self._dropped_under_heading = True
            self._last_dropped = True
            return self._dropped(unit, reason)
        self._last_dropped = False
        from eli.cognition.reply_check import only_markup, words_of
        if only_markup(unit) and not self.kept_words:
            # markup or a marker with nothing said before it ("<br>", "</thought>"): not a reply's start
            return []
        self.kept_words += len(words_of(unit))
        self._told_the_period = self._told_the_period or (
            len(_stems(unit) & self._period_stems) >= 2 and _supported(unit, self._period_stems) >= _SUPPORT_NEEDED)
        self._promised = self._promised or (self._followed_through and _promises_work(unit))
        out = [unit] if self._heading is None else [self._heading, unit]
        self._heading = None
        return out

    def close(self) -> List[str]:
        out = [] if (self._heading is None or self._dropped_under_heading) else [self._heading]
        self._heading = None
        if self._lead is not None:
            lead, self._lead = self._lead, None
            if self.kept_words:
                out.append(lead)       # it closes something the reply did say
            else:
                self.dropped.append(lead)
                self.claimed_acting = True
        return out

    def _claimed_to_act(self) -> bool:
        """It said it did or is doing something, and nothing was: a claim dropped as such, or a wait or
        output set out with nothing run and no promise kept in the reply for the follow-through to carry
        out (it runs after the reply, and the wait and the output were ahead of it)."""
        return self.claimed_acting or ((self._waited or self._presented_at is not None) and not self._promised)

    def _lost_its_answer(self) -> bool:
        """The reply put its answer in output nothing produced, and too little was kept after it to answer
        in its place: what it kept before led up to that output. Not when it kept a promise the
        follow-through carries out: the real output comes after the reply."""
        return (self._presented_at is not None and not self._promised
                and self.kept_words - self._presented_at < _TOO_FEW_WORDS)

    def fell_short(self) -> bool:
        """Too little true was left to serve, it said it had done what was asked and had not, it
        denied the record of a period that is in hand, or its answer was output nothing produced: the
        model says it again from what is true (with the period's lines, which are on the turn), and
        the record's own lines are only for when it cannot."""
        return bool(self.dropped) and not self.unrecorded_days and (
            self.kept_words < _TOO_FEW_WORDS or (self._claimed_to_act() and self.asked_to_act)
            or (self.denied_record and not self._told_the_period) or self._lost_its_answer())

    def afterword(self) -> str:
        """What follows a reply that lost sentences: the record when little or nothing true was
        left, a line saying causes were left out when several were, otherwise nothing."""
        if not self.dropped:
            return ""
        if self.denied_record and not self._told_the_period:
            # the record it denied, served in its place: the period log's own lines
            lines = self._facts.get("_period_lines") or []
            if lines:
                return ("\n\n" if self.kept_words else "") + "What I have for that period:\n" + "\n".join(f"- {x}" for x in lines)
        if self._claimed_to_act():
            # Said plainly when the user asked ELI to do something and was told it had happened.
            # Not under a reply to a greeting or a question: "how are you doing this evening?" got
            # "Nothing was carried out in this turn." — nobody had asked for anything to be done.
            if self.asked_to_act or not self.kept_words:
                return ("\n\n" if self.kept_words else "") + "Nothing was carried out in this turn."
            return ""
        if self.unrecorded_days:
            today = time.strftime("%Y-%m-%d")
            days = ["earlier today" if d == today else
                    time.strftime("%A %d %B", time.strptime(d, "%Y-%m-%d")).replace(" 0", " ") for d in self.unrecorded_days]
            if days == ["earlier today"]:
                return "\n\nNothing is recorded earlier today."
            return "\n\nNothing is recorded on " + ", ".join(days[:-1]) + (" or " if len(days) > 1 else "") + days[-1] + "."
        lines = self._facts.get("_record_lines") or []
        if self.kept_words < _TOO_FEW_WORDS:
            if self.about_self and lines:
                return (("\n" if self.kept_words else "")
                        + "I won't guess at a cause or promise a change a reply can't make. This is what the "
                          "audit ledger holds for the last turns:\n" + "\n".join(f"- {x}" for x in lines[-4:]))
            if self.kept_words:
                return ""
            # never an empty reply, and never the prompt read back in place of one
            left = "".join(d for d in self.dropped if d not in self._echoed)
            if left.strip():
                return left
            from eli.cognition.reply_check import EMPTY, held_back
            return held_back(EMPTY)
        # What is left stands by itself. The rows pasted under it read as "a random data dump" to the
        # person who was complaining; they are in front of the model already, for it to answer from.
        return ""


_BOUNDARY = re.compile(r"[.!?]+[\"'’”)\]*_]*\s+|\n")


def _next_unit(buf: str, final: bool = False):
    """(unit, rest) for the first complete sentence or line in `buf`, or (None, buf)."""
    at = 0
    while True:
        m = _BOUNDARY.search(buf, at)
        if m is None:
            return (buf, "") if (final and buf) else (None, buf)
        # "1." and "- " open a list item; they are not a sentence of their own. Nor does one end inside
        # `quoted code`, where a "." or "?" is the code's.
        if m.group(0) != "\n" and (_LIST_MARK.match(buf[:m.end()]) or (
                "\n" not in m.group(0) and buf[buf.rfind("\n", 0, m.start()) + 1:m.start()].count("`") % 2)):
            at = m.end()
            continue
        return buf[:m.end()], buf[m.end():]


def _is_day_label(unit: str, window: Any) -> bool:
    """A short unit that only names a day ("**Wednesday, 7 October 2026**"), not a sentence about it."""
    words = re.findall(r"[A-Za-z0-9]+", str(unit or ""))
    return 1 <= len(words) <= 6 and bool(days_named(unit, window))


def _stops_where_it_says_more_follows(text: str) -> bool:
    from eli.cognition.output_governor import announces_what_follows
    return announces_what_follows(text)


def _carried_out_before() -> bool:
    """A turn nested in one that has already carried the user's commands out (the rest of a
    message of commands and talk, or the written part of an agreed offer)."""
    return _agreed_done() is not None


def _turn_context() -> Dict[str, Any]:
    try:
        from eli.kernel.request_context import turn_facts_var
        return turn_facts_var.get() or {}
    except Exception:
        return {}


# Replies already judged, and the notes this check writes itself. A finished reply is read aloud after
# its turn, and every spoken text goes through the governor again with no turn of its own: "Playing
# “X” on Spotify." after the song was played was judged a claim nothing backed, and "Nothing was carried
# out in this turn." was spoken instead. A settled text is taken as it is, in the turn that settled it
# and by passes that run with no turn of their own (speech, after the turn); a new turn starts with
# nothing settled, so a sentence true in one turn is judged afresh in the next.
_settled: set = set()
_settled_turn: Any = None
_settled_lock = threading.Lock()


def _turn_token() -> Any:
    """This turn's identity, or None outside any turn."""
    facts = _turn_context()
    if not facts:
        return None
    if "_claims_turn" not in facts:
        import uuid
        facts["_claims_turn"] = uuid.uuid4().hex
    return facts["_claims_turn"]


def _fingerprint(text: Any) -> str:
    """The words of a text, as the passes after the screen give it (speech drops the markup and the
    quotation marks, and closes up the lines)."""
    return " ".join(re.sub(r"[\W_]+", " ", str(text or "").lower()).split())


def settle(text: Any) -> None:
    """Mark a finished reply, or a note of this check's own, as judged in this turn."""
    global _settled_turn
    key = _fingerprint(text)
    if not key:
        return
    turn = _turn_token()
    with _settled_lock:
        if turn is not None and turn != _settled_turn:
            _settled.clear()
            _settled_turn = turn
        _settled.add(key)


def is_settled(text: Any) -> bool:
    """Whether `text` is a reply (or a note of this check's) already judged in this turn, or, outside
    any turn, in the last turn that settled one."""
    key = _fingerprint(text)
    if not key:
        return False
    turn = _turn_token()
    with _settled_lock:
        if turn is not None and turn != _settled_turn:
            return False
        return key in _settled


# "Here is the patch for `router_enhanced.py`", "**File:** .../eli/execution/router_enhanced.py",
# "--- a/eli/...": a change to ELI's own code presented from a reply. Live, ELI "patched" a line that
# did not exist, with invented line numbers. Without an action that changed code this turn, the words
# and the code block after them are not served.
_INVENTED_PATCH = re.compile(
    r"\b(?:here(?:'s|’s| is) (?:the|a|my|your) (?:patch|diff|fix|code change|corrected (?:code|version))\b"
    r"|\*\*file:?\*\*:?\s*\S*\beli[/\\]|^\s*(?:---|\+\+\+)\s+[ab]/eli/|\bthe patch (?:is|for|to)\b)", re.I | re.M)
_CHANGES_CODE = re.compile(r"PATCH|IMPROVE|FIX|REPAIR|EDIT_FILE|WRITE_FILE|APPLY", re.I)
NO_PATCH_NOTE = ("(I don't change my own code from a reply: no patch was made. The self-improvement cycle "
                 "changes code from a verified failure, with its tests.)")


def _patch_backed(check: "_Check") -> bool:
    ran = [str(a) for a in (check._facts.get("executed_actions") or [])]
    return any(_CHANGES_CODE.search(a) for a in ran)


def _checked(chunks: Iterable[str], check: _Check):
    """Each sentence held until it ends, then served or dropped. Text inside ``` fences passes
    straight through, unless the words before it presented a patch to ELI's own code that nothing
    made, or a block falls under a label of output nothing produced ("Tool output:" with nothing
    run): then the block goes with them."""
    buf = ""
    in_code = False
    skip_code = ""              # why the open block is not served: "patch" or "output"
    recent = ""                 # the words since the last code block, for what a block is presented as
    try:
        from eli.kernel.engine import MAIN_REPLY_DONE_SENTINEL as reply_done
    except Exception:
        reply_done = None
    for piece in chunks:
        if reply_done is not None and piece == reply_done:
            # The end of the visible reply: what is held is served now and the mark passes on its own.
            # Held with the last sentence, it reached the reply as text ("...token stream.__MAIN_REPLY_DONE__").
            if buf:
                if in_code:
                    if not skip_code:
                        yield buf
                else:
                    yield from check.feed(buf)
                buf = ""
            yield from check.close()
            yield piece
            continue
        buf += str(piece or "")
        while buf:
            if in_code:
                end = buf.find("```")
                if end < 0:
                    if len(buf) > 2:  # the tail could be the start of the closing fence
                        if not skip_code:
                            yield buf[:-2]
                        buf = buf[-2:]
                    break
                if skip_code == "patch":
                    yield NO_PATCH_NOTE
                elif not skip_code:
                    yield buf[:end + 3]
                buf, in_code, skip_code, recent = buf[end + 3:], False, "", ""
                continue
            unit, rest = _next_unit(buf)
            fence = buf.find("```")
            if fence >= 0 and (unit is None or fence < len(unit)):
                before = buf[:fence]
                recent = (recent + before)[-600:]
                if _INVENTED_PATCH.search(recent) and not _patch_backed(check):
                    check.drop(before)
                    skip_code = "patch"
                    yield from check.close()
                else:
                    yield from check.feed(before) + check.close()
                    if check._presenting:
                        skip_code = "output"      # the block is what the dropped label presented
                    else:
                        yield "```"
                        check.code_served = True
                buf, in_code = buf[fence + 3:], True
                continue
            if unit is None:
                break
            buf = rest
            recent = (recent + unit)[-600:]
            if _INVENTED_PATCH.search(unit) and not _patch_backed(check):
                check.drop(unit)                          # "Here is the patch for ...": not served
                continue
            yield from check.feed(unit)
    if buf:
        if in_code:
            if not skip_code:
                yield buf
        else:
            yield from check.feed(buf)
    yield from check.close()


def not_said_yet(again: str, served: str) -> str:
    """`again` without the sentences already served. Told to go on from what it had said, the model
    wrote the last paragraph out again word for word, and the person read it twice."""
    def _plain(unit: str) -> str:
        return re.sub(r"[\W_]+", " ", unit.lower()).strip()
    said = {_plain(u) for u in re.split(r"(?<=[.!?])\s+|\n+", str(served or "")) if _plain(u)}
    pieces = re.split(r"((?<=[.!?])[ \t]+|\n+)", str(again or ""))
    kept = [unit + (pieces[i + 1] if i + 1 < len(pieces) else "")
            for i, unit in ((i, pieces[i]) for i in range(0, len(pieces), 2))
            if not (_plain(unit) and _plain(unit) in said)]
    return re.sub(r"\n{3,}", "\n\n", "".join(kept)).strip()


# A name in a sentence: a capitalised word that does not open the sentence, or a run of them.
_A_NAME = re.compile(r"(?<!^)(?<![.!?]\s)(?<![.!?]\s\s)\b([A-Z][\w&'’-]+(?:\s+[A-Z][\w&'’-]+)*)")


def _specifics(sentence: str) -> List[str]:
    """What a sentence names that only facts could stand behind: figures, code names, paths, names."""
    found = [a or b for a, b in _SPECIFIC.findall(sentence)] + _PATH.findall(sentence)
    found += [n for n in _A_NAME.findall(sentence.strip()) if n not in ("I", "I'm", "I've", "I'll", "I'd", "ELI")]
    return [f.strip(" .,;:") for f in found if f.strip(" .,;:")]


def only_what_it_was_given(text: str, facts: str, asked: str = "") -> str:
    """`text`, a model's wording of `facts`, without the sentences that add to them: any that names a
    figure, code name, path or name that neither the facts nor what was asked holds. "" when nothing
    is left. A wording says the facts in other words; it does not bring new ones."""
    held = f"{facts}\n{asked}".lower()
    # Split as the live check splits (_next_unit): a list item keeps its number, and the layout stays.
    # Split at each ". ", "1." was a sentence of its own and stayed when its item went, and the items were
    # joined with spaces: "Here is why it happened without your input: 1. 2. You didn't choose it".
    units: List[str] = []
    buf = str(text or "")
    while buf:
        unit, buf = _next_unit(buf, final=True)
        if unit is None:
            break
        units.append(unit)
    item = re.compile(r"^\s*(?:\*\*)?(?:[-*•]+|\d+[.)])\s+")
    keep: List[bool] = []
    for unit in units:
        if not unit.strip():
            keep.append(True)
            continue
        extra = [x for x in _specifics(item.sub("", unit)) if x.lower() not in held]   # a list number is no figure
        if extra:
            log.debug("[SELF-CLAIM] dropped a sentence that adds %s to what it was given: %s", extra[0], unit[:100])
        keep.append(not extra)
    # a lead-in ("Here is why:") whose list items all went goes with them
    for n, unit in enumerate(units):
        if keep[n] and unit.rstrip().endswith(":"):
            items = []
            for m in range(n + 1, len(units)):
                if not units[m].strip():
                    continue
                if not item.match(units[m]):
                    break
                items.append(m)
            if items and not any(keep[m] for m in items):
                keep[n] = False
    return re.sub(r"\n{3,}", "\n\n", "".join(u for u, k in zip(units, keep) if k)).strip()


def holds_up(text: str, evidence: str = "") -> bool:
    """Whether every sentence of `text` gets through the claim check."""
    check = _Check(evidence)
    list(_checked([text], check))
    return not check.dropped


# What it takes to ask a turn's reply again and judge it as it was judged, kept with a mistake: the request, what
# the reply was asked with (the system prompt and prompt, and where the reply lessons go in it), the evidence the
# check was given and what ran.
_REPLAYED_BY = ("user_input", "reply_prompt", "reply_lessons_follow", "_claims_evidence", "executed_actions",
                "action_results")


def replay_case(facts: Dict[str, Any]) -> Dict[str, Any]:
    """The part of a turn's facts its reply can be asked again and judged by, as plain data."""
    out = {}
    for name in _REPLAYED_BY:
        value = facts.get(name)
        if value:
            out[name] = json.loads(json.dumps(value, default=str))
    return out


def rules_broken(reply: str, case: Dict[str, Any]) -> List[str]:
    """The rules `reply` breaks, judged as the turn `case` was kept from (replay_case) was judged."""
    import contextvars
    from eli.kernel.request_context import turn_facts_var

    def judge() -> List[str]:
        turn_facts_var.set(dict(case))
        check = _Check(str(case.get("_claims_evidence") or ""))
        list(_checked([str(reply or "")], check))
        return [d["rule"] for d in check.dropped_why]
    return contextvars.copy_context().run(judge)


def _not_said_already(chunks: Iterable[str], said: str):
    """`chunks` without the sentences already in `said`, as they come: told to go on, the model wrote
    the last paragraph out again word for word (see not_said_yet)."""
    def _plain(unit: str) -> str:
        return re.sub(r"[\W_]+", " ", unit.lower()).strip()
    before = {_plain(u) for u in re.split(r"(?<=[.!?])\s+|\n+", str(said or "")) if _plain(u)}
    buf = ""
    for piece in chunks:
        buf += str(piece or "")
        while True:
            unit, rest = _next_unit(buf)
            if unit is None:
                break
            buf = rest
            if not (_plain(unit) and _plain(unit) in before):
                yield unit
    if buf and not (_plain(buf) and _plain(buf) in before):
        yield buf


def gate_stream(chunks: Iterable[str], evidence: str = "", rewrite: Optional[Callable[[List[str], str], str]] = None,
                instructions: str = "", go_on: Optional[Callable[[str], Iterable[str]]] = None,
                loaded: Optional[Dict[str, Any]] = None):
    """The claim check on a live stream. When too little true is left, `rewrite(dropped, served)` asks
    the model again from what actually happened; the record's own line is for when it can't. When the
    reply stops on a sentence that only announces what follows ("Yes. Here's why."), `go_on(served)`
    asks the model to go on from what it said, and that goes through the same check. All of it is done
    before the mark that the visible reply has ended passes on: the window turned "Ready" at the mark, and
    the reply's going on, rewriting and closing line came after it."""
    try:
        from eli.kernel.engine import MAIN_REPLY_DONE_SENTINEL as reply_done
    except Exception:
        reply_done = None
    check = _Check(evidence, instructions, loaded)
    served: List[str] = []

    def finish():
        said = "".join(served)
        if go_on is not None and not check.code_served and _stops_where_it_says_more_follows(said):
            opened = False
            for out in _checked(_not_said_already(go_on(said) or [], said), check):
                if not out:
                    continue
                if not opened:
                    if not out.strip():
                        continue
                    opened = True
                    out = ("" if said.endswith("\n") else "\n\n") + out.lstrip()
                served.append(out)
                yield out
        if check.code_served:
            settle("".join(served))
            return
        if rewrite is not None and check.fell_short():
            again = not_said_yet(str(rewrite(list(check.dropped), "".join(served)) or ""), "".join(served))
            if again and holds_up(again, evidence):
                again = ("\n\n" if check.kept_words else "") + again
                settle("".join(served) + again)
                served.append(again)
                yield again
                return
        after = check.afterword()
        if after:
            served.append(after)
            yield after
        settle("".join(served))

    finished = False
    for out in _checked(chunks, check):
        if reply_done is not None and out == reply_done:
            if not finished:
                finished = True
                yield from finish()
            yield out
            continue
        if not finished:
            served.append(out)
        yield out
    if not finished:
        yield from finish()


def ask_again(dropped: List[str], served: str) -> str:
    """Notes on the turn that a reply lost what it said, for the engine to ask the model again from
    what actually happened (kernel/stages/generation.py reads `reply_fell_short`). The checks that
    run on a buffered reply cannot reach the model themselves; several may drop from one reply, so
    what each dropped is kept, and `served` is what is left after the latest. "" for the caller."""
    from eli.kernel.request_context import turn_facts_var
    facts = turn_facts_var.get()
    if facts is None:
        return ""
    prior = facts.get("reply_fell_short") or {}
    facts["reply_fell_short"] = {"dropped": list(prior.get("dropped") or []) + [str(d).strip() for d in dropped if str(d).strip()],
                                 "served": str(served or "")}
    return ""


def drop_invented_self_claims(text: str, evidence: str = "", *, loaded: Optional[Dict[str, Any]] = None) -> str:
    """`text` without sentences that invent ELI's settings, files, causes or fixes, or report changes it
    didn't make (`loaded`: the loader's report; the live one when None). Code blocks are left alone.
    Never returns an empty reply."""
    body = str(text or "")
    if not body.strip() or is_settled(body):
        return body
    kept = "".join(gate_stream([body], evidence, rewrite=ask_again, loaded=loaded))
    kept = re.sub(r"[ \t]+\n", "\n", kept)
    kept = re.sub(r"\n{3,}", "\n\n", kept).strip() or body
    settle(kept)
    return kept

