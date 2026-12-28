from __future__ import annotations

def _eli_pipeline_trace(stage: str, **data):
    try:
        import json, time, os
        from pathlib import Path
        from eli.core.paths import logs_dir
        out = Path(logs_dir()) / "pipeline_visibility" / "runtime_pipeline_trace.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "stage": stage, **data}, ensure_ascii=False, default=str) + "\n")
        if os.environ.get("ELI_PIPELINE_TRACE_VERBOSE", "0").lower() in {"1", "true", "yes", "on"}:
            _preview = {k: (v[:60] + "..." if isinstance(v, str) and len(v) > 60 else v) for k, v in data.items()}
            _SWLOG.debug(f"[PIPELINE_TRACE] {stage} {_preview}")
    except Exception as _e:
        _SWLOG.debug(f"[PIPELINE_TRACE_ERR] {stage}: {_e}")

import json
import re
from typing import Dict, Any, Optional, List

import logging as _swlog_logging
_SWLOG = _swlog_logging.getLogger(__name__)

from eli.execution.routing.intents import INTENT_STAGES
from eli.execution.routing._helpers import (
    _is_likely_url,
    _mk,
    _normalize_text,
    _normalize_url,
)

_COURTESY_TAIL = re.compile(
    r"(?:[\s,.!]+(?:please|pls|plz|thanks|thank\s+you|thx|cheers|mate|pal|bud|buddy|for\s+me|"
    r"right\s+now|now|eli))+[\s,.!?]*$", re.I)


_COURTESY_HEAD = re.compile(
    r"^\s*(?:(?:good|great|nice|cool|ok|okay|right|alright|perfect|lovely|grand|brilliant|sweet|cheers|thanks|"
    r"thank\s+you)(?:\s+(?:mate|pal|bud|buddy|man|dude|eli|again|a\s+lot|so\s+much|very\s+much))*"
    r"\s*[,.!;:]+\s*)+(?=\w)", re.I)


_ADDRESSED = re.compile(r"^(?P<cmd>.*\w)\s*,\s*(?P<to>[^\W\d_][\w'’-]*(?:\s+[^\W\d_][\w'’-]*)?)[\s.!?]*$")


def _without_courtesy(text: str) -> str:
    """`text` without the please / thanks / for me / now / mate after it, or the "good." / "ok," before
    it, when what is left still names something (a bare "play" is kept as said: "play thank you" is a song)."""
    stripped = _COURTESY_TAIL.sub("", _COURTESY_HEAD.sub("", str(text or ""))).strip()
    if (stripped == str(text or "").strip() or len(stripped.split()) < 2
            or re.search(r"\b(?:and|or|about|on|for|to|of|with|by|called|named|look\s+up)$", stripped, re.I)):  # "a search on kites and ELI"
        return str(text or "")
    return stripped


def _run_the_commands_given(text: str):
    """"Run the commands yourself", "run it", "run the git one": the commands ELI gave, carried out by the engine
    (_carry_out_agreed, eli.runtime.shell_followup). Read before any offer or app is: what is said beside it in the
    message is answered after."""
    from eli.execution.routing.command_parser import AGREED_FIRST, points_at_commands, shell_line
    from eli.runtime.command_splitter import read_message
    from eli.runtime.shell_followup import given, picked
    parts = read_message(str(text or ""))
    for at, part in enumerate(parts):
        told = part["said"] if AGREED_FIRST.match(part["said"]) else part["tells"]
        pointed = points_at_commands(told) if told else None
        if pointed is None:
            continue
        commands = given()
        if not commands and (not pointed[1] or shell_line(told)):
            return None
        rest = " ".join(p["said"] for i, p in enumerate(parts) if i != at).strip()
        asks = rest if len(re.findall(r"[A-Za-z0-9']+", rest)) >= 3 and "?" in rest else ""
        return _mk("CHAT", {"message": text, "agreed": {"shell": picked(commands, pointed[0]), "tasks": [asks] if asks else [],
                                                       "rest_of_message": bool(asks), "offer": ""}},
                   0.97, matched_by="shell.commands_given")
    return None


def _eli_shell_prepass(user_text: str):
    """A question about the clock's own timestamps, answered by reading the clock."""
    import re as _re
    text = str(user_text or "").strip()
    _low = _re.sub(r"\s+", " ", text.lower())
    _broad_memory_request = bool(_re.search(
        r"\b(?:summaris|summariz|discuss(?:ed|ing|ion)?|past\s+\d+\s+days?|last\s+\d+\s+days?|"
        r"what have we|memory,?\s*logs?)\b",
        _low,
    ))
    if not _broad_memory_request and (_re.search(
        r"\b(?:dig(?:\s+in)?to|look(?:ing)?\s+(?:into|at)|check|investigate|trace|examine|fix)"
        r".{0,60}\btimestamp",
        _low,
    ) or _re.search(r"\btimestamp.{0,40}\b(?:dig|check|investigate|trace|fix)\b", _low)):
        return {
            "action": "TIMESTAMP_DIAG",
            "args": {},
            "confidence": 0.96,
            "meta": {"matched_by": "shell.timestamp_diag"},
        }
    return None


_SCHEDULE_TIME_RX = re.compile(
    r"\b(overnight|tonight|later tonight|tomorrow(?:\s+(?:morning|afternoon|evening|night))?|today"
    r"|this\s+(?:morning|afternoon|evening|noon)"
    r"|every\s+(?:morning|day|night|evening|week)|each\s+(?:morning|day|night)"
    r"|at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?"
    r"|(?:for|by|at)\s+\d{1,2}[:\s]\d{2}\s*(?:am|pm)?"
    r"|(?:for|by|at)\s+\d{1,2}\s*(?:am|pm)"
    r"|in\s+\d+\s*(?:hours?|hrs?|minutes?|mins?))\b", re.I)
_EXPLICIT_WHEN_RX = re.compile(
    r"\b(overnight|later tonight"
    r"|every\s+(?:morning|day|night|evening|week)|each\s+(?:morning|day|night)"
    r"|at\s+\d{1,2}(?::\d{2})?\s*(?:am|pm)?"
    r"|(?:for|by|at)\s+\d{1,2}[:\s]\d{2}\s*(?:am|pm)?"
    r"|(?:for|by|at)\s+\d{1,2}\s*(?:am|pm)"
    r"|in\s+\d+\s*(?:hours?|hrs?|minutes?|mins?))\b", re.I)
_DEFER_RX = re.compile(
    r"\b(schedule|queue|remind|run|upgrade|update yourself|reflect|later|while\s+i(?:'m|\s+am)\s+(?:asleep|sleeping|out|away)"
    r"|when\s+i\s+wake|by\s+(?:tomorrow|tonight|morning|the\s+morning)|ready\s+(?:for|by))\b", re.I)
_SCHEDULE_VERB_RX = re.compile(
    r"\b(build|make|write|code|create|generate|implement|develop|design"
    r"|research|analyse|analyze|investigate|study|work on|put together"
    r"|run|upgrade|update yourself|reflect|schedule|remind|prepare|queue)\b", re.I)
_SCHEDULE_ACTION_RX = re.compile(
    r"\b(morning report|daily report|intelligence report|morning briefing"
    r"|daily briefing|daily summary|engine eval|test suite|test report"
    r"|self[\s_-]?test|generate tests?|test generation|lora|fine[\s_-]?tune"
    r"|self[\s_-]?upgrade|reflection)\b", re.I)


_DAY_QUALIFIER_RX = re.compile(r"^(today|tonight|tomorrow|overnight)$", re.I)


def _extract_when(t: str) -> str:
    """The time markers of a request, for the time parser. A clock time and its day are separate
    matches and both are needed ("for 8:45am today"), but a clock time beats a vague day-part from
    another clause: in "it rained this morning. Schedule it for 8:45am today", "this morning" is
    narration. The whole sentence fed the parser a paragraph."""
    parts: List[str] = []
    for m in _SCHEDULE_TIME_RX.finditer(t):
        p = m.group(0).strip()
        if p.lower() not in {s.lower() for s in parts}:
            parts.append(p)
    if any(ch.isdigit() for p in parts for ch in p):
        parts = [p for p in parts if any(ch.isdigit() for ch in p) or _DAY_QUALIFIER_RX.match(p)]
    return " ".join(parts).strip()


def _strip_schedule_time(t: str) -> str:
    """Remove time/scheduling words so a re-run can't re-trigger the prepass."""
    s = _SCHEDULE_TIME_RX.sub(" ", t)
    s = re.sub(r"\b(for me|ready|please|tomorrow|morning|tonight)\b", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" ,.")
    return s or t


_IMPERATIVE_RX = re.compile(
    r"\b(open|launch|start|play|pause|stop|close|quit|kill|get|fetch|show|check"
    r"|run|remind|turn|mute|unmute|screenshot|take|send|search|find|read|enable"
    r"|disable|update|download|email|message|post)\b", re.I)
_QUESTION_RX = re.compile(
    r"^\s*(what|whats|what's|how|why|who|where|which|whose|tell me|show me what)\b"
    r"|^\s*(do|does|did|are|is|was|were|have|has|had|am)\s+"
    r"(you|i|we|it|that|this|there|they)\b",
    re.I,
)

_DEDICATED_TIME_RX = re.compile(r"\b(alarm|timer|stopwatch|pomodoro)\b", re.I)


def _eli_final_clause(text: str) -> str:
    """The last sentence of an utterance, for tests that must not only see the
    opening. Splits on sentence punctuation and returns the final non-empty part."""
    parts = [p.strip() for p in re.split(r"[.!?;]+", str(text or "")) if p.strip()]
    return parts[-1] if parts else str(text or "").strip()


_AG_CAL = r"(?:calendar|calender|calander|diary|agenda|schedule)"
_AG_ITEM = r"(?:events?|appointments?|meetings?|reminders?|alarms?|timers?)"
_AG_WHOSE = r"(?:my|your|our|the)"
_AG_POLITE = r"(?:(?:please|pls|eli|hey|ok(?:ay)?|so|now|then|just|you|can you|could you|would you|will you|let'?s|let me)[\s,]+)*"
_AG_DAY = r"(?:today|tonight|tomorrow|this (?:morning|afternoon|evening|week)|next week|(?:on\s+)?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
_AG_LIST_RX = re.compile(
    rf"^{_AG_POLITE}(?:show|list|check|read|double-?check|look at|go through|pull up|what(?:'s| is)(?:\s+(?:on|in))?)\s+(?:me\s+)?{_AG_WHOSE}\s+{_AG_CAL}\b"
    rf"|^{_AG_POLITE}(?:show|list|check|read)\s+(?:me\s+)?(?:{_AG_WHOSE}|all {_AG_WHOSE}|any)\s+(?:upcoming\s+)?{_AG_ITEM}\b"
    rf"|\bwhat(?:'s| is| have i got| do i have)\s+(?:on|planned|scheduled|coming up)\b[^?]{{0,40}}\b{_AG_DAY}\b"
    rf"|\bwhat(?:'s| is| does)\s+my\s+(?:{_AG_CAL}|day|week)\b"
    rf"|\bdo i have\s+(?:anything|something|any\s+{_AG_ITEM}|an?\s+{_AG_ITEM})\b[^?]{{0,40}}(?:\b(?:on|planned|scheduled)\b|\b{_AG_DAY}\b|\?|$)"
    rf"|\bwhat\s+{_AG_ITEM}\s+do i have\b|\bwhat are my\s+{_AG_ITEM}\b|\bany(?:thing)?\s+on\s+{_AG_DAY}\b"
    rf"|\b(?:am i|are we)\s+free\b[^?]{{0,30}}\b{_AG_DAY}\b",
    re.I)
_AG_NOT_LIST_RX = re.compile(r"\b(?:tv|telly|television|netflix|cinema|radio|the news|spotify|youtube)\b", re.I)
_AG_REMIND_RX = re.compile(
    rf"\bremind\s+(?:me|us)\b|^{_AG_POLITE}(?:set|add|create|make|setting)\s+(?:up\s+)?(?:(?:a|an|another|the)\s+)?reminders?\b"
    r"|^(?:consider\s+)?setting\s+(?:(?:a|an|another)\s+)?reminders?\b|^reminder\b", re.I)
_AG_REMIND_QUESTION_RX = re.compile(r"\bremind\s+(?:me|us)\s+(?:again\s+)?(?:what|why|how|who|where|which|whether|if)\b", re.I)
_AG_ADD_RX = re.compile(
    rf"\b(?:add|put|pop|stick|create|make|schedule|book|pencil in|save|log)\b[^?!\n]{{0,160}}?"
    rf"(?:\b(?:in|into|to|on|onto)\s+{_AG_WHOSE}\s+{_AG_CAL}\b|\b(?:an?|the|new)\s+(?:calendar\s+)?(?:event|entry|appointment)\b)", re.I)
_AG_BOOK_RX = re.compile(
    rf"^{_AG_POLITE}(?:schedule|book|pencil in)\s+(?:a|an|my|the|our)\s+(?:[\w'-]+\s+){{0,2}}?"
    r"(?:presentation|meeting|appointment|interview|exam|class|lecture|call|session|dinner|lunch|breakfast|brunch|party|"
    r"flight|gig|concert|match|seminar|workshop|check-?up|review|demo|stand-?up|webinar|tutorial|haircut|dentist|doctor|"
    r"gp|physio|vet|drinks|trip|rehearsal|training|table)\b", re.I)
_AG_ADD_IT_RX = re.compile(
    rf"^{_AG_POLITE}(?:add|put|pop|stick|schedule|save|log|book)\s+(?:it|that|this|them|those|the event)\b"
    rf"(?:\s+(?:in|into|to|on|onto)(?:\s+{_AG_WHOSE})?\s+{_AG_CAL})?(?:\s+(?:then|please|now|for me|in))*[\s.!]*$", re.I)


_AG_NOUN = (r"(?:event|reminder|appointment|meeting|alarm|timer|presentation|interview|exam|class|lecture|call|session|dinner|"
            r"lunch|breakfast|brunch|party|flight|gig|concert|match|seminar|workshop|check-?up|review|demo|stand-?up|"
            r"webinar|tutorial|haircut|dentist|doctor|gp|physio|vet|drinks|trip|rehearsal|training)s?")
_AG_REMOVE_RX = re.compile(
    rf"^{_AG_POLITE}(?:cancel|delete|remove|drop|scrap|clear|wipe|(?:stop|turn\s+off|end|kill)(?=[^?!\n]*\b(?:timers?|alarms?)\b))\b[^?!\n]{{0,120}}?"
    rf"(?:\b{_AG_NOUN}\b|\b(?:from|in|on|off)\s+{_AG_WHOSE}\s+{_AG_CAL}\b|\b{_AG_WHOSE}\s+{_AG_CAL}\b)", re.I)
_AG_MOVE_RX = re.compile(
    rf"^{_AG_POLITE}(?:no[,.!\s]+|sorry[,.!\s]+|actually[,.!\s]+|wait[,.!\s]+|cancel that[,.!\s]+)*"
    r"(?:i meant|i mean|make (?:it|that)|change (?:it|that|the [\w' -]{2,40}?) to|move (?:it|that|the [\w' -]{2,40}?) to|"
    r"push (?:it|that|the [\w' -]{2,40}?) (?:back |forward )?to|reschedule (?:it|that|the [\w' -]{2,40}?)(?: (?:to|for))?|"
    r"it'?s actually(?: at| on)?|it is actually(?: at| on)?)\s+\S"
    r"|^(?:no|sorry|actually|wait)[,.!\s]+(?:it'?s|it is|that'?s)\s+(?:at|on)\s+\S", re.I)
_AG_ASKING_RX = re.compile(
    r"^(?:did|have|has|had|was|were|is|are)\s+(?:you|it|that|this|the|my|there)\b[^?]*\b(?:add|added|put|set|saved|in|on)\b", re.I)


def _eli_agenda_prepass(user_text: str):
    """Calendar and reminder requests, by what they say and not by a stray word.

    The rule this replaces matched substrings: "add the presentation at 7.30pm to my calendar"
    listed events (it contains "my"), "what a boring meeting" listed events, ELI's own
    "check your calendar for any scheduled events" added one (it contains "schedule"), and
    "remind me at 4pm to prepare" became a background work task."""
    t = (user_text or "").strip()
    if not t or len(t) > 400:
        return None
    low = t.lower()
    try:
        from eli.runtime.command_splitter import split_commands
        if len(split_commands(t) or []) >= 2:
            return None
    except Exception:
        log.debug("agenda prepass: split probe failed", exc_info=True)
    if _AG_ASKING_RX.search(low) and re.search(rf"\b{_AG_CAL}\b|\b{_AG_ITEM}\b", low):
        return _mk("LIST_EVENTS", {"text": t}, 0.96, matched_by="agenda.list")
    _own_form = {"spoken_as_remark": True}
    try:
        from eli.runtime.command_splitter import read_message as _ag_read
        _ag_told = [part["tells"] for part in _ag_read(t) if part["tells"]]
    except Exception:
        _ag_told = []
    if _AG_MOVE_RX.search(t):
        try:
            from eli.runtime.agenda import parse_when as _ag_when
            if _ag_when(t) is not None:
                return _mk("ADD_EVENT", {"text": t, "move": True}, 0.96, matched_by="agenda.move", meta_extra=_own_form)
        except Exception:
            log.debug("agenda prepass: time probe failed", exc_info=True)
    if _AG_REMOVE_RX.search(t) and not re.search(
            r"\b(?:pomodoro|download|upload|job|task|order|subscription|files?|folders?|notes?|documents?|photos?|"
            r"pictures?|emails?|messages?|apps?|contacts?|songs?|playlists?|tabs?|windows?|recordings?|minutes)\b", low):
        return _mk("REMOVE_EVENT", {"text": t}, 0.96, matched_by="agenda.remove", meta_extra=_own_form)
    if _AG_ADD_IT_RX.search(t):
        from eli.runtime.agenda import an_event_said_lately
        if re.search(rf"\b{_AG_CAL}\b", low) or an_event_said_lately(t):
            return _mk("ADD_EVENT", {"text": t}, 0.96, matched_by="agenda.add_it", meta_extra=_own_form)
    if not _AG_REMIND_QUESTION_RX.search(t):
        _anchored_remind = _AG_REMIND_RX.match(t) and not _AG_REMIND_RX.match(t).group(0).lower().startswith("remind")
        if _anchored_remind or any(_AG_REMIND_RX.match(told) for told in _ag_told):
            return _mk("SET_ALARM", {"text": t}, 0.96, matched_by="agenda.remind",
                       meta_extra=_own_form if _anchored_remind else None)
    if _AG_BOOK_RX.search(t):
        return _mk("ADD_EVENT", {"text": t}, 0.96, matched_by="agenda.add", meta_extra=_own_form)
    if any(_AG_ADD_RX.match(told) for told in _ag_told):
        return _mk("ADD_EVENT", {"text": t}, 0.96, matched_by="agenda.add")
    if _AG_LIST_RX.search(low) and not _AG_NOT_LIST_RX.search(low):
        return _mk("LIST_EVENTS", {"text": t}, 0.96, matched_by="agenda.list")
    return None


_SCHEDULE_CHATTER_RX = re.compile(
    r"\b(you think|you're|you are|being so|stop being|i think|i reckon|do you want|don't want|dont want"
    r"|go back to sleep|haha|lol|jesus christ|for fuck'?s sake|shut up|calm down|wake up)\b", re.I)
_SCHEDULE_POLITE_ASK_RX = re.compile(r"^\s*(?:please\s+)?(?:can|could|would|will)\s+you\b", re.I)


def _eli_schedule_prepass(user_text: str):
    """Detect 'do <any command> at <future time>' → SCHEDULE_TASK (background workers).

    Fires when a future-time marker is present AND the utterance is an IMPERATIVE
    command — a heavy task verb, a known schedulable action, OR an app/media/system
    verb (open/play/get/close…). So 'get a morning report ready for tomorrow',
    'open spotify at 8pm', and 'get the news at 7am' all SCHEDULE, while questions
    ('what's on tonight?'), alarms/timers (own handlers), and bare 'morning report'
    are NOT captured. The re-run `request` is the clean command (time stripped) so the
    background worker (eng.process) executes the action once and never re-schedules."""
    t = (user_text or "").strip()
    if len(t.split()) < 3:
        return None
    if not _SCHEDULE_TIME_RX.search(t):
        return None
    if _DEDICATED_TIME_RX.search(t):
        return None
    if _QUESTION_RX.search(t):
        return None
    if _QUESTION_RX.search(_eli_final_clause(t)):
        return None
    if any(not _SCHEDULE_POLITE_ASK_RX.match(q) for q in re.findall(r"[^.!?\n]+\?", t)):
        return None
    if _SCHEDULE_CHATTER_RX.search(t):
        return None
    m_action = _SCHEDULE_ACTION_RX.search(t)
    _timed = [s for s in re.split(r"(?<=[.!?])\s+|\n+", t) if _SCHEDULE_TIME_RX.search(s)]
    if not (m_action or any(_SCHEDULE_VERB_RX.search(s) or _IMPERATIVE_RX.search(s) for s in _timed)):
        return None
    if not (_EXPLICIT_WHEN_RX.search(t) or m_action or _DEFER_RX.search(t)):
        return None
    inner = m_action.group(0) if m_action else _strip_schedule_time(t)
    if re.fullmatch(r"(?i)test suite|test report|engine eval|self[\s_-]?test", inner):
        inner = f"run the {inner}"
    return {
        "action": "SCHEDULE_TASK",
        "args": {"request": inner, "when": _extract_when(t)},
        "confidence": 0.9,
        "meta": {"matched_by": "schedule.prepass"},
    }


def _eli_multi_command_prepass(user_text: str):
    """Several commands in one sentence ("close steam and set an alarm for 7am"), run in order; one command said two ways
    ("purge the stale context and update the active profile") is that command. Before the schedule is read, so each part has its own time."""
    try:
        from eli.runtime.command_splitter import split_commands
        segs = split_commands(user_text or "")
    except Exception:
        segs = None
    if not segs:
        return None
    try:
        from eli.execution.route_contracts import is_command
        routes = [route(seg) for seg in segs]
        if not any(map(is_command, routes)):
            return None
        if all((r.get("action"), r.get("args")) == (routes[0].get("action"), routes[0].get("args")) for r in routes):
            return routes[0]
    except Exception:
        log.debug("multi_command: part check failed", exc_info=True)
        return None
    return {
        "action": "MULTI_COMMAND",
        "args": {"commands": segs, "raw": str(user_text or "")},
        "confidence": 0.92,
        "meta": {"matched_by": "multi_command.prepass"},
    }


def _is_time_recall_query(raw: str, low: str) -> bool:
    patterns = [
        r"\bwhat did (?:we|i|you) (?:discuss|talk|say|mention)\b",
        r"\bwhat was (?:the )?last (?:thing|topic|subject|conversation)\b",
        r"\b(?:an?\s+hour\s+ago|earlier today|this morning|yesterday)\b",
        r"\bwhat did i (?:say|ask|tell you)\b",
    ]
    if any(re.search(p, low) for p in patterns):
        return True
    if _OUR_TALK_RE.search(low):
        try:
            from eli.cognition.query_planner import plan_window
            return plan_window(raw) is not None
        except Exception:
            log.debug("period not read for a recall request", exc_info=True)
    return False


_OUR_TALK_RE = re.compile(
    r"\b(?:we|our|us|you and (?:i|me)|me and you)\b.{0,60}?\b(?:conversations?|chats?|sessions?|discussions?|talk(?:s|ed|ing)?|"
    r"discuss(?:ed|ing)?|spoke|spoken|said|covered|went (?:over|through)|been (?:doing|working on))\b"
    r"|\b(?:conversations?|chats?|sessions?|discussions?)\b.{0,40}?\b(?:we|our|us)\b"
    r"|\b(?:conversation|chat|session)s?\s+(?:history|logs?|records?)\b", re.I)


_JOB_PROGRESS = re.compile(
    r"\b(?:eta(?!\s+(?:on|for|of)\s+(?!(?:it|that|this|the\s+job)\b))|how\s+much\s+longer|how\s+far\s+along|time\s+(?:left|remaining)|any\s+progress|"
    r"how\s+long\s+(?:left|to\s+go|(?:will|does|is|should)\s+(?:it|that|this)(?:\s+(?:take|be))?)|"
    r"(?:is\s+(?:it|that)|it'?s)\s+(?:done|finished|ready)(?:\s+yet)?|"
    r"how'?s\s+(?:it|that)\s+(?:going|coming\s+along))\b")


_LINK_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_OPEN_LINK_RE = re.compile(r"^\s*(?:open|launch|visit|browse|go\s+to|navigate\s+to|show)\b", re.I)


def _eli_linked_page_prepass(raw: str):
    """A link with a question or request about it ("<link> --> what do you think?", "summarise
    this <link>"): the page is read (WEB_FETCH) and the reply answers from it. Answered as pasted
    text, ELI said it could not browse the web. A link on its own, or with "open"/"go to", is left
    to the rules that open it."""
    m = _LINK_RE.search(raw or "")
    if not m:
        return None
    url = m.group(0).rstrip(".,;:!?")
    rest = re.sub(r"[-=]+>|<[-=]+|[\s,;:]+", " ", (raw[:m.start()] + " " + raw[m.end():])).strip()
    if not rest or _OPEN_LINK_RE.match(rest) or len(rest.split()) > 40:
        return None
    from eli.runtime.command_splitter import is_request, starts_with_command
    asks = "?" in rest or bool(re.match(r"(?:what|how|why|who|which|is|are|does|do|can|could|would|should)\b",
                                        rest, re.I))
    if not (asks or starts_with_command(rest, after_lead=True) or is_request(rest)):
        return None
    return _mk("WEB_FETCH", {"url": url}, 0.95, matched_by="web.read_linked_page", entities={"url": url})


_WHEN_SAID_RE = re.compile(
    r"\b(?:when|what\s+(?:day|date|time))\s+did\s+(?:i|we)\s+(?:first\s+|last\s+|ever\s+)?"
    r"(?:tell|told|mention|say|said|talk|speak|bring|ask|go|went|drive|travel|visit|fly|head)\w*\s+"
    r"(?:(?:you|me|up|about|of|to|from|on|that)\s+)*(?P<topic>[^,.;!?]+)", re.I)
_DAY_I_RE = re.compile(
    r"\bthe\s+(?:\w+\s+)?(?:day|date|time)\s+(?:that\s+|when\s+)?(?:i|we)\s+"
    r"(?:went|drove|travelled|traveled|flew|headed|visited|told|mentioned|said|talked|spoke)\w*\s+"
    r"(?:(?:you|me|about|of|to|from|that)\s+)*(?P<topic>[^,.;!?]+)", re.I)
_TIMESTAMPS_OF_RE = re.compile(
    r"\btime\s?stamps?\s+(?:of|for|on)\s+(?:that|this|the|those|our)\s+"
    r"(?:interaction|conversation|chat|message|talk|exchange)s?\b"
    r"|^(?:\w+[\s,]+){0,3}(?:give|show|tell)\s+me\s+the\s+time\s?stamps?(?:\s+then)?[\s.!?]*$"
    r"|\b(?:when|what\s+(?:time|date|day))\s+(?:was|is|were)\s+(?:that|this|the)\s+"
    r"(?:time\s?stamps?|message|comment|conversation|chat|exchange|log|record)\s+(?:from|of|for)\b"
    r"|\b(?:do\s+you\s+have|have\s+you\s+got|is\s+there)\s+(?:the\s+|those\s+|any\s+|some\s+|a\s+)?"
    r"(?:full\s+|raw\s+|exact\s+|complete\s+|actual\s+)?(?:logs?|transcripts?|records?|time\s?stamps?)"
    r"(?:\s+(?:of|from|for|on)\s+(?:that|this|it|those))?\s*(?:[,.!?]|$|\beli\b)"
    r"|\b(?:can\s+i\s+(?:have|see|get)|could\s+i\s+(?:have|see|get)|give\s+me|show\s+me|send\s+me|pull\s+up|"
    r"i\s+(?:want|need)|do\s+you\s+have|have\s+you\s+got)\s+(?:the\s+|those\s+|any\s+|some\s+|me\s+the\s+|a\s+)?"
    r"(?:full\s+|raw\s+|exact\s+|complete\s+|actual\s+)?(?:logs?|transcripts?|records?|time\s?stamps?)\s+"
    r"(?:of|from|for|on)\s+(?:that|this|it|those|(?:that|this|the|our|my)\s+"
    r"(?:comment|message|conversation|chat|exchange|interaction|session|turn|remark|statement|thing\s+i\s+said))\b", re.I)


def when_said_topic(text: str) -> Optional[str]:
    """What a "when did I mention X" question asks about: X; "" when it points back at the exchange
    just had ("give me the timestamps of that interaction"); None when it is not that question."""
    t = str(text or "").strip()
    for rx in (_WHEN_SAID_RE, _DAY_I_RE):
        m = rx.search(t)
        if m:
            topic = re.split(r"\s+(?:because|but|since|cause|cos|and then)\b", m.group("topic"), maxsplit=1)[0]
            topic = topic.strip(" '\"")
            if topic:
                return topic
    return "" if _TIMESTAMPS_OF_RE.search(t) else None


def _route_core(text: str) -> Dict[str, Any]:
    """What the readers before it left: ELI's rooms, an address on its own, the job in hand, a command said loosely, and talk."""
    raw, low = _normalize_text(text)
    if not raw:
        return _mk("CHAT", {"message": ""}, 0.2, matched_by="empty_input")
    from eli.execution.routing.talk import known_talk
    for _stage_name, _stage in INTENT_STAGES:
        _hit = _stage(text, raw, low, low)
        if _hit is not None:
            return _hit
    if _is_likely_url(raw):
        return _mk("OPEN_URL", {"url": _normalize_url(raw)}, 0.99, matched_by="url.bare", entities={"url": _normalize_url(raw)})
    _known = _about_the_job_in_hand(raw, low) or known_talk(raw)
    if _known is not None:
        return _known
    _eli_pipeline_trace("router.fallback_chat_selected", text=str(raw)[:160])
    return _mk("CHAT", {"message": raw}, 0.6, matched_by="fallback.chat")


def _about_the_job_in_hand(raw: str, low: str) -> Optional[Dict[str, Any]]:
    """"how much longer", "results?": a question only a background job answers, while there is one."""
    from eli.runtime.background_tasks import get_background_tasks, job_in_hand
    if _JOB_PROGRESS.search(low) and get_background_tasks().list(limit=1, status="running"):
        return _mk("CHECK_JOB", {"job_id": None, "text": raw}, 0.9, matched_by="dev.running_job_progress")
    if re.fullmatch(r"\W*(?:(?:and|so|any|the|my)\s+)*results?\W*", low):
        in_hand = job_in_hand()
        if in_hand:
            return _mk("CHECK_JOB", {"job_id": in_hand["id"], "text": raw}, 0.9, matched_by="dev.job_results_in_hand")
    return None


_RESUME_TASK_RX = re.compile(
    r"\b(?:continue|resume|pick\s+(?:back\s+)?up|go\s+back\s+to|get\s+back\s+to)\s+"
    r"(?:working\s+on\s+)?(?:the\s+|my\s+|that\s+|our\s+)?"
    r"([^.?!,;]{2,80}\b(?:project|task|work|assignment|plan|build|effort)\b[^.?!,;]{0,30})",
    re.I,
)


def _eli_resume_task_pre_route(text):
    raw = str(text or "").strip()
    low = raw.lower()
    m = _RESUME_TASK_RX.search(low)
    if not m:
        return None
    topic = m.group(1).strip().rstrip(" .")
    if not topic:
        return None
    return _mk(
        "RESUME_TASK",
        {"topic": topic, "question": raw},
        0.9,
        matched_by="resume_task.explicit_continue",
        need_grounding=True,
    )


from eli.utils.log import get_logger
log = get_logger(__name__)





def _eli_phase38_route_precedence_contract(raw):
    try:
        from eli.execution.route_contracts import classify_precedence_route
        return classify_precedence_route(raw)
    except Exception:
        return None


_A_WORD_THAT_SAYS_IT_ALL = re.compile(
    r"^(?:elaborate|continue|expand|explain|why|how|what|where|when|who|okay|ok|yes|no|nope|yep|yeah|sure|agreed|correct|exactly|right|fair|nice|cool|great|perfect|"
    r"good|understood|alright|indeed|true|false|hi|hello|hey|howya|hiya|yo|sup|afternoon|morning|evening|night|fucksake|jesus|jaysus|seriously|thanks|ta|cheers|bye|goodbye|sorry|please|wow|lol|haha|hmm+)$", re.I)


def _eli_half_heard(raw, result):
    """A scrap of speech that is no command ("ply", "here i wi-") is asked for again, unless it answers what ELI asked. Typed words are what was meant."""
    from eli.kernel.request_context import input_channel_var
    from eli.runtime.pending_proposal import get_follow_up
    heard = str(raw or "").strip()
    if (input_channel_var.get() == "typed" or not isinstance(result, dict) or str(result.get("action") or "").upper() != "CHAT"
            or re.search(r"[.?!]\s*$", heard) or (len(re.findall(r"[\w']+", heard)) > 1 and not heard.endswith("-"))
            or _A_WORD_THAT_SAYS_IT_ALL.match(heard.strip(" ,:;-"))
            or str((result.get("meta") or {}).get("matched_by") or "").startswith("pending_proposal.") or get_follow_up()):
        return result
    msg = f"I only caught \u201c{heard}\u201d \u2014 could you say that again?" if heard else "I didn't catch that \u2014 could you say it again?"
    return _mk("NOOP", {"message": msg, "response": msg, "content": msg,
                        "diagnostic": {"event": "input_fragment_guard", "heard": heard, "routed_to_cognition": False, "reason": "fragmentary_input"}},
               0.999, matched_by="eli.tiny_chat_fragment_guard")


log.debug("[ROUTER] router_enhanced module loaded — canonical dispatch pipeline active")

def _eli_route_priority_stages():
    def _stage_precedence(text, *_a, **_k):
        return _eli_phase38_route_precedence_contract(text)

    def _stage_mcp_explicit(text, *_a, **_k):
        m = re.search(r"\b(?:run|call|use|invoke)\s+(?:the\s+)?mcp\s+tool\s+"
                      r"(?P<t>[\w.\-]+)(?:\s+with\s+(?P<rest>.+))?$",
                      str(text or ""), re.I)
        if not m:
            return None
        args = {"tool": m.group("t")}
        rest = (m.groupdict().get("rest") or "").strip()
        if rest:
            try:
                parsed = json.loads(rest)
                if isinstance(parsed, dict):
                    args["arguments"] = parsed
            except Exception:
                args["arguments"] = {"input": rest}
        return {"action": "MCP_CALL", "args": args, "confidence": 0.97,
                "matched_by": "mcp.call_explicit"}

    def _stage_parser(text, *_a, **_k):
        from eli.execution.routing.command_parser import asking_the_rules, route_command
        if asking_the_rules():
            return None
        raw, low = _normalize_text(text)
        return route_command(str(text or ""), raw, low, low, strict=True)

    def _stage_runtime_question(text, *_a, **_k):
        from eli.execution.routing.command_parser import asking_the_rules, route_runtime_question
        if asking_the_rules():
            return None
        raw, low = _normalize_text(text)
        return route_runtime_question(str(text or ""), raw, low, low)

    def _stage_report_question(text, *_a, **_k):
        from eli.execution.routing.command_parser import asking_the_rules, route_report_question
        if asking_the_rules():
            return None
        from eli.execution.routing.last_turn import route_last_turn_question
        raw, low = _normalize_text(text)
        from eli.execution.routing.own_parts import route_own_part_question
        from eli.execution.routing.about_user import route_about_user_question
        from eli.execution.routing.own_changes import route_own_changes_question
        from eli.execution.routing.own_code import route_code_question
        from eli.execution.routing.own_faults import route_own_faults_question
        from eli.execution.routing.who import route_who_question
        from eli.execution.routing.apps import app_state_asked
        said = str(text or "")
        return (route_last_turn_question(said) or app_state_asked(said) or route_own_part_question(said) or route_about_user_question(said)
                or route_own_changes_question(said) or route_own_faults_question(said) or route_code_question(said)
                or route_who_question(said)
                or route_report_question(said, raw, low, low))

    def _stage_computer_use_explicit(text, *_a, **_k):
        m = re.match(r"^\s*computer[\s_-]?use\b[:,]?\s*(.+)$", str(text or ""), re.I)
        if not m:
            return None
        goal = m.group(1).strip(" .?!,")
        if not goal:
            return None
        return {"action": "COMPUTER_USE", "args": {"goal": goal},
                "confidence": 0.97, "matched_by": "computer_use.explicit"}

    def _stage_resume_task_pre_route(text, *_a, **_k):
        resume_pre = globals().get("_eli_resume_task_pre_route")
        if callable(resume_pre):
            try:
                out = resume_pre(text)
                if out is not None:
                    return out
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)
        return None

    def _stage_files(text, *_a, **_k):
        from eli.execution.routing.files import file_work
        return file_work(text)

    def _stage_lookups(text, *_a, **_k):
        from eli.execution.routing.command_parser import web_search_told
        from eli.execution.routing.lookups import changes_out_there, looked_up
        said = str(text or "")
        return looked_up(said, alone=False) or web_search_told(said) or changes_out_there(said)

    def _stage_of_a_command(text, *_a, **_k):
        from eli.execution.routing.referring import of_a_command, the_rest
        return the_rest(text) or of_a_command(text)

    def _stage_of_a_report(text, *_a, **_k):
        from eli.execution.routing.referring import of_a_report
        return of_a_report(text)

    def _stage_not_done(text, *_a, **_k):
        from eli.execution.routing.referring import not_done
        return not_done(text)

    def _stage_remembered(text, *_a, **_k):
        from eli.execution.routing.remembering import remembered
        return remembered(text)

    def _stage_followup_passthrough(text, *_a, **_k):
        from eli.execution.routing.command_parser import asks_to_go_on
        return _mk("CHAT", {"message": str(text or "")}, 0.92, matched_by="eli.followup.go_on",
                   allow_chat_without_evidence=True) if asks_to_go_on(text) else None

    def _stage_set_user_name(text, *_a, **_k):
        from eli.execution.routing.named import gives_a_name
        return gives_a_name(str(text or ""))

    def _stage_set_communication_style(text, *_a, **_k):
        from eli.execution.routing.voices import way_of_speaking
        return way_of_speaking(str(text or ""))

    def _stage_core_router(text, *a, **k):
        return _route_core(text, *a, **k)

    def _stage_timestamp_and_shell_followup(text, *_a, **_k):
        """Real timestamp diagnostics, and the commands ELI gave, before
                pending-proposal 'yes' hijacks or OPEN_APP steals 'that command'."""
        routed = _run_the_commands_given(str(text or "")) or _eli_shell_prepass(str(text or ""))
        if isinstance(routed, dict) and routed.get("action"):
            return routed
        return None

    def _stage_pending_proposal_confirm(text, *_a, **_k):
        """The user's message read against what ELI's last reply left open
                (eli.runtime.pending_proposal): a "yes" runs what was offered, a pick
                ("the second one", "do 1-3") runs those steps, an answer to a detail an
                action asked for completes that request. A decline clears it and falls
                through to chat."""
        from eli.runtime import pending_proposal as _pp
        prop = _pp.get_follow_up()
        if not prop:
            return None
        low = re.sub(r"\s+", " ", str(text or "").strip().lower())
        from eli.runtime.grounded_remediation import (
            is_affirmation, is_negation,
        )
        _said = low.split()

        def _first(reader):
            return next((i for i in range(1, len(_said) + 1) if reader(" ".join(_said[:i]))), None)

        _no_at, _yes_at = _first(is_negation), _first(is_affirmation)
        _declined = _pp.declines(low)
        if _declined or (_no_at is not None and (_yes_at is None or _no_at < _yes_at)):
            turned_down = next((i for i in prop.get("items") or [] if i.get("decline")), None) if _declined else None
            _pp.clear_pending_proposal()
            if turned_down:
                return _mk(turned_down["decline"], {**dict(turned_down.get("args") or {}), "message": text}, 0.97,
                           matched_by="pending_proposal.decline")
            return None
        offered = bool(prop.get("command") or prop.get("items"))
        chosen = []
        if offered and _pp.is_consent(low):
            chosen = _pp.chosen_items(prop, low)
        elif offered:
            chosen = _pp.selection(prop, low)
        if chosen:
            _pp.clear_pending_proposal()
            as_offered = next((i for i in chosen if isinstance(i.get("args"), dict)), None)
            if as_offered:
                return _mk(as_offered["action"], {**as_offered["args"], "message": text}, 0.97,
                           matched_by="pending_proposal.confirm")
            got = _pp.agreed(chosen, offer=prop.get("question") or prop.get("summary") or "",
                             written=prop.get("written") or "")
            cmds = got["commands"]
            if got["tasks"] or got["explicit"] or got["saves"] or got.get("shell"):
                return _mk("CHAT", {"message": text, "agreed": got}, 0.95,
                           matched_by="pending_proposal.confirm")
            if len(cmds) == 1:
                routed = route(cmds[0])
                if isinstance(routed, dict):
                    routed.setdefault("meta", {})
                    routed["meta"]["matched_by"] = "pending_proposal.confirm"
                    routed["meta"]["rerouted_from_proposal"] = cmds[0]
                    return routed
            elif cmds:
                return _mk("MULTI_COMMAND", {"commands": cmds, "raw": " and ".join(cmds),
                                             "results_only": True}, 0.95,
                           matched_by="pending_proposal.confirm")
            return None
        waiting = prop.get("awaiting") if isinstance(prop.get("awaiting"), dict) else None
        if waiting and _pp.is_the_detail(text, waiting.get("needs")):
            _pp.clear_pending_proposal()
            _asked_cmd = str(waiting.get("command") or "")
            _detail = _pp.detail_of(text, waiting.get("needs"))
            if waiting.get("arg") and waiting.get("action"):
                return _mk(str(waiting["action"]).upper(),
                           {**dict(waiting.get("args") or {}), str(waiting["arg"]): _detail}, 0.95,
                           matched_by="pending_proposal.answer")
            whole = route(_asked_cmd.replace("{answer}", _detail) if "{answer}" in _asked_cmd
                          else f"{_asked_cmd} {_detail}".strip())
            if str(whole.get("action") or "").upper() == str(waiting.get("action") or "").upper():
                whole.setdefault("meta", {})
                whole["meta"]["matched_by"] = "pending_proposal.answer"
                return whole
            return None
        follow = _pp.follow_up_on(prop, text)
        if follow:
            return _mk(follow["action"], follow["args"], 0.9,
                       matched_by="pending_proposal.follow_up",
                       meta_extra={"follow_up_of": follow["listed_by"],
                                   "follow_up_item": (follow.get("item") or {}).get("n")})
        if offered and _pp.is_consent(low):
            _pp.clear_pending_proposal()
            return None
        return None

    return (
        ("timestamp_and_shell_followup", _stage_timestamp_and_shell_followup),
        ("pending_proposal_confirm", _stage_pending_proposal_confirm),
        ("read_linked_page", lambda t, *a, **k: _eli_linked_page_prepass(str(t or ""))),
        ("of_a_command", _stage_of_a_command),
        ("parser", _stage_parser),
        ("runtime_question", _stage_runtime_question),
        ("report_question", _stage_report_question),
        ("mcp_explicit", _stage_mcp_explicit),
        ("computer_use_explicit", _stage_computer_use_explicit),
        ("precedence", _stage_precedence),
        ("agenda", lambda t, *a, **k: _eli_agenda_prepass(t)),
        ("resume_task_pre_route", _stage_resume_task_pre_route),
        ("multi_command_prepass", lambda t, *a, **k: _eli_multi_command_prepass(t)),
        ("schedule_prepass", lambda t, *a, **k: _eli_schedule_prepass(t)),
        ("set_user_name", _stage_set_user_name),
        ("set_communication_style", _stage_set_communication_style),
        ("of_a_report", _stage_of_a_report),
        ("followup_passthrough", _stage_followup_passthrough),
        ("files", _stage_files),
        ("lookups", _stage_lookups),
        ("remembered", _stage_remembered),
        ("not_done", _stage_not_done),
        ("core_router", _stage_core_router),
    )

_ELI_ROUTE_PRIORITY_STAGES = _eli_route_priority_stages()
_ELI_STATE_STAGES = frozenset(("timestamp_and_shell_followup", "pending_proposal_confirm", "read_linked_page"))

def _eli_route_apply_post_contracts(raw, out):
    """What every route gets before it is carried out: a fragment settled, and for a question about the user the question
    itself, with what of them it asks. Neither names an action the stages did not."""
    from eli.execution.route_contracts import identity_scope
    out = _eli_half_heard(raw, out)
    action = str((out or {}).get("action") or "").upper() if isinstance(out, dict) else ""
    if action in ("PERSONAL_MEMORY_SUMMARY", "USER_IDENTITY_SUMMARY"):
        asked = {"question": str(raw or ""), **({"identity_scope": identity_scope(raw)} if action == "USER_IDENTITY_SUMMARY" else {})}
        out = dict(out, args={**dict(out.get("args") or {}), **asked})
    return out

_ELI_WORD_RULE_STAGES = frozenset((
    "schedule_prepass", "files", "lookups", "remembered", "core_router"))
_ELI_REPLY_STAGES = frozenset((
    "pending_proposal_confirm", "of_a_command", "of_a_report", "not_done", "mcp_explicit", "computer_use_explicit", "multi_command_prepass"))

def _eli_fits(text, candidate):
    try:
        from eli.execution.route_contracts import fits
        from eli.runtime.command_splitter import without_correction_lead
        return fits(without_correction_lead(text), candidate)
    except Exception:
        _SWLOG.debug("fits check failed", exc_info=True)
        return True

def _eli_told(stage_name, text, candidate) -> bool:
    """Whether a stage's match is carried out. By what the action does, not only by which
            stage matched it: every stage's rules match words, and "you remind me of my brother" set
            an alarm from a stage the six word-rule stages did not include. An action that changes
            something is carried out only when a sentence of the message tells ELI to do it
            (route_contracts.fits); a word-rule stage's reading action only when it was asked for."""
    if stage_name in _ELI_REPLY_STAGES or not isinstance(candidate, dict):
        return True
    try:
        from eli.execution.route_contracts import (asks_what_was_done, cannot_take, changes_something,
                                                   does_work)
        action = candidate.get("action")
        mismatch = cannot_take(text, candidate)
        if mismatch:
            _SWLOG.debug("[ROUTER] %s is not for this: %s", action, mismatch)
            return False
        if (changes_something(action) or does_work(action)) and asks_what_was_done(text):
            return False
        if stage_name in _ELI_WORD_RULE_STAGES or changes_something(action):
            return _eli_fits(text, candidate)
    except Exception:
        _SWLOG.debug("route gate failed", exc_info=True)
    return True

def _eli_target_took_the_rest(whole) -> bool:
    """Whether a command took the rest of the message as its target: "open steam, set an
            alarm for 30 minutes, and tell me the meaning of life" opened an app by that whole
            name, and "look up the tide tables and tell me what you can see" searched for the instruction."""
    from eli.execution.route_contracts import TARGET_ARGS
    from eli.runtime.command_splitter import holds_more_than_one
    args = (whole or {}).get("args") or {}
    return any(isinstance(args.get(k), str) and holds_more_than_one(args[k]) for k in TARGET_ARGS)

def _eli_carried_by(tells, told, whole, told_parts=(), text="") -> bool:
    """Whether the command the whole message routed to carries this instruction: it is that
            command with what the instructions name ("write a note saying buy milk", "open the
            browser and search kite"), or the instruction is inside what it was given ("call mom" in
            the note's text). "open steam, set an alarm for 30 minutes" set the timer and left "open
            steam" out. The same command is not enough: "<a complaint> man.. play <song> by <artist>"
            played a search for the complaint and the song together, because the whole message had
            also routed to a play. What the whole command was given has to be said by the
            instructions that are that command (`told_parts`, with this one), unless this one left it to the
            conversation ("do a web search" of "do a web search and get some reviews"). An argument that is the whole
            message carries only what is looked at and told for it, unless it is the work itself ("write a function
            that sorts a list and test it"), and one the whole command was not given is another act
            ("type hello and press enter", "read the screen and click the send button")."""
    from eli.execution.route_contracts import TARGET_ARGS, changes_something
    from eli.runtime.command_splitter import asks_to_be_told
    words = lambda t: re.findall(r"[a-z0-9']+", str(t).lower())   # noqa: E731
    whole_args = (whole or {}).get("args") or {}
    action = str((whole or {}).get("action") or "").upper()
    if action == "EXECUTE_GOAL" and ((whole or {}).get("meta") or {}).get("matched_by") != "parser.done_by_hand":
        return True
    if str((told or {}).get("action") or "").upper() == action:
        if set((told or {}).get("args") or {}) - set(whole_args) and not set(whole_args) & set((told or {}).get("args") or {}):
            return False
        if not set(words(((told or {}).get("args") or {}).get("query") or "")) <= set(words(tells)):
            return True
        said = set()
        for part_tells, part_told in [(tells, told), *told_parts]:
            if str((part_told or {}).get("action") or "").upper() != action:
                continue
            part_args = (part_told or {}).get("args") or {}
            said |= set(words(part_tells)) | {w for k in TARGET_ARGS if isinstance(part_args.get(k), str)
                                              for w in words(part_args[k])}
        return all(w in said for k in TARGET_ARGS if isinstance(whole_args.get(k), str)
                   for w in words(whole_args[k]))
    all_of_it = " ".join(words(text))
    held = [v for arg in whole_args.values() for v in (arg if isinstance(arg, list) else [arg]) if isinstance(v, str)]
    given = " ".join(v for v in held if " ".join(words(v)) != all_of_it)
    told_action = str((told or {}).get("action") or "").upper()
    clicks = ((told or {}).get("args") or {}).get("click")
    looks = (asks_to_be_told(tells) or told_action == "SCREENSHOT" or not (changes_something(told_action) or clicks)
             or action != "EXECUTE_GOAL" and changes_something(action))
    return bool(words(tells)) and (" ".join(words(tells)) in " ".join(words(given))
                                   or looks and any(" ".join(words(v)) == all_of_it for v in held))

def _eli_what_it_points_back_at(parts, routed, *args, **kwargs):
    """"..., and yes - keep March 3rd as the boiler service day, remember that": an instruction whose object only
            points back ("remember that", "write that down") is about the clause said just before it, when what it then
            routes to keeps words (the catalogue says it takes a text). Read alone, "remember that" asked for ELI's last
            reply, and the birthday was never stored. The clause it takes is no longer talk."""
    from eli.execution.effectors.registry import facets_of
    from eli.execution.route_contracts import is_command
    from eli.runtime.command_splitter import _CLAUSE_END, _LEAD, POINTS_BACK_ONLY
    parts, routed = [dict(p) for p in parts], list(routed)
    for at in range(1, len(parts)):
        ask = POINTS_BACK_ONLY.match(_without_courtesy(parts[at]["tells"] or ""))
        if not ask or parts[at - 1]["tells"] or not parts[at - 1]["said"].strip():
            continue
        clause = _LEAD.sub("", _CLAUSE_END.split(parts[at - 1]["said"].strip(" ,;.!"))[-1], count=1).strip(" ,;.!")
        if not clause:
            continue
        filled = f"{ask.group('verb')}{ask.group('down') or ''} that {clause}"
        told = _eli_route_with_courtesy(filled, *args, **kwargs)
        if is_command(told) and "text" in (facets_of(str(told.get("action") or "")).get("takes") or {}):
            routed[at] = (filled, told)
            parts[at] = {"said": f"{parts[at - 1]['said']} {parts[at]['said']}", "tells": filled}
            parts[at - 1] = {"said": "", "tells": ""}
    return parts, routed

def _eli_said_to_eli(parts, routed):
    """"WHY ARE YOU STILL OPENING THINGS I NEVER ASKED FOR?! STOP!!": a verb with nothing to act on, beside
            talk about what ELI is doing, is said to ELI about that, and is answered with the rest. Read alone, "STOP"
            stopped the film in the browser. Said beside anything else ("ugh, this song. stop") it is carried out."""
    from eli.cognition.self_claims import about_eli
    from eli.execution.route_contracts import is_command
    from eli.execution.routing.command_parser import read as read_command
    talk = " ".join(p["said"] for p, (t, o) in zip(parts, routed) if not (t and is_command(o))).strip()
    if not talk or not about_eli(talk):
        return routed
    out = []
    for tells, told in routed:
        said = read_command(_without_courtesy(tells)) if tells and is_command(told) else None
        out.append((tells, None) if said is not None and not said.object and not said.modifiers else (tells, told))
    return out

def _eli_asked_last(said, *args, **kwargs):
    """The route of the question a message ends on, when ELI looks its answer up: "the old one is broken now anyway. What's the
    morning report?" asks for the report. One that points back at the rest ("how much does it weigh?") is answered with it."""
    from eli.execution.route_contracts import changes_something, is_command
    from eli.memory.salience import is_question
    if not is_question(said) or re.search(r"\b(?:this|that|these|those|it|its|them|they|he|she|him|her|one)\b", said, re.I):
        return None
    asked = _eli_route_with_courtesy(said, *args, **kwargs)
    if not is_command(asked) or changes_something(asked.get("action")) or float(asked.get("confidence") or 0) <= .5:
        return None
    asked["meta"] = dict(asked.get("meta") or {}, read_as="message.asked_last")
    return asked


_THEN_OPENED = re.compile(r"^\W*(?:then\s+)?(?:open|show)\s+(?:me\s+)?(?:it|that|this)(?:\s+(?:up|for\s+me))?[\s.!]*$", re.I)


def _eli_instructions_and_talk(text, whole, *args, **kwargs):
    """A message of several sentences or instructions that is not one command: the ones that
            tell ELI to do something are carried out, and the rest is talk to be answered.

            "see, you can do it! open spotify" was answered by the model alone, which wrote that
            it had opened Spotify. A complaint ending in "open nasa website" stopped the film and
            never opened anything."""
    try:
        from eli.execution.route_contracts import goes_by_what_was_found, is_command, points_at_the_reply
        from eli.runtime.command_splitter import _A_BARE_SEARCH, is_request, read_message, starts_with_command
        from eli.cognition.supplied_in_message import supplied_as_data, without_supplied_text
        if supplied_as_data(text):
            return None
        if ((whole or {}).get("meta") or {}).get("matched_by") == "parser.saying":
            return None
        own_words = without_supplied_text(text)
        parts = read_message(own_words, chains=True)
        if not (2 <= len(parts) <= 12):
            return None
        steps, talk, told_parts = [], [], []
        routed = [(part["tells"], _eli_route_with_courtesy(part["tells"], *args, **kwargs) if part["tells"] else None)
                  for part in parts]
        parts, routed = _eli_what_it_points_back_at(parts, routed, *args, **kwargs)
        routed = _eli_said_to_eli(parts, routed)
        if goes_by_what_was_found(routed):
            return _mk("EXECUTE_GOAL", {"goal": own_words}, 0.92, matched_by="message.task")
        after, writes = [], False
        for part, (tells, told) in zip(parts, routed):
            writes = writes or bool(tells) and not is_command(told) and (starts_with_command(tells, after_lead=True) or is_request(tells))
            if writes and points_at_the_reply(told):
                after.append(tells.rstrip(" .!"))
            elif after and _THEN_OPENED.match(tells or ""):
                continue
            elif tells and is_command(told):
                steps.append(tells.rstrip(" .!"))
                told_parts.append((tells, told))
            elif not _A_BARE_SEARCH.match(part["said"].strip(" .,!")):
                talk.append(part["said"])
        from eli.execution.effectors.registry import facets_of
        from eli.execution.route_contracts import changes_something
        _whole_facets = facets_of(str((whole or {}).get("action") or ""))
        if (not steps and is_command(whole) and not changes_something(whole.get("action"))
                and _whole_facets.get("takes") == {} and _whole_facets.get("direct")):
            from eli.execution.routing.command_parser import talk as _talk
            from eli.memory.salience import is_question
            asked = [p["said"] for p in parts if not p["tells"] and str(
                (_eli_route_with_courtesy(p["said"], *args, **kwargs) or {}).get("action")) == str(whole.get("action"))]
            others = [p["said"] for p in parts if p["said"] not in asked]
            rest = " ".join(others).strip()
            if len(asked) == 1 and any(is_question(o) and _talk(o) for o in others):
                return _mk("CHAT", {"message": text, "agreed": {"commands": asked, "tasks": [rest], "offer": "",
                                                                 "rest_of_message": True}},
                           0.95, matched_by="message.instructions_and_talk")
        if not steps and not after and not is_command(whole):
            return _eli_asked_last(parts[-1]["said"], *args, **kwargs)
        if not (steps or after) or len(steps) > 5:
            return None
        if (is_command(whole) and not after and not _eli_target_took_the_rest(whole)
                and all(_eli_carried_by(tells, told, whole, told_parts, text) for tells, told in told_parts)):
            return None
        rest = " ".join(talk).strip()
        if not after and len(re.findall(r"[A-Za-z0-9']+", _without_courtesy(rest) if rest else "")) < 3:
            rest = ""
        if (rest and not after and len(told_parts) == 1 and not changes_something(told_parts[0][1].get("action"))
                and not re.search(r"\b(?:this|that|these|those|it|them)\b", told_parts[0][0], re.I)):
            out = dict(told_parts[0][1])
            out["meta"] = dict(out.get("meta") or {}, read_as="message.read_and_answer")
            return out
        if not rest:
            if len(steps) == 1:
                out = _eli_route_with_courtesy(steps[0], *args, **kwargs)
                out.setdefault("meta", {})["read_as"] = "message.instructions"
                return out
            return _mk("MULTI_COMMAND", {"commands": steps, "raw": text}, 0.92,
                       matched_by="message.instructions")
        return _mk("CHAT", {"message": text,
                            "agreed": {"commands": steps, "tasks": [rest], "offer": "",
                                       **({"after": after} if after else {}), "rest_of_message": True}},
                   0.95, matched_by="message.instructions_and_talk")
    except Exception:
        _SWLOG.debug("sentence reading failed", exc_info=True)
        return None

def _eli_route_with_courtesy(raw="", *args, **kwargs):
    text = str(raw or "")
    clean = _without_courtesy(text)
    if clean != text:
        out = _eli_priority_route_core(clean, *args, **kwargs)
        if isinstance(out, dict) and str(out.get("action") or "").upper() not in ("", "CHAT"):
            return out
    out = _eli_priority_route_core(text, *args, **kwargs)
    addressed = _ADDRESSED.match(text)
    if addressed and isinstance(out, dict) and str(out.get("action") or "").upper() in ("", "CHAT"):
        from eli.execution.route_contracts import is_command
        if len(addressed.group("cmd").split()) > 1:
            return out
        alone = _eli_priority_route_core(addressed.group("cmd"), *args, **kwargs)
        if is_command(alone):
            return alone
    return out

def _eli_misspelt_command(text, whole, *args, **kwargs):
    """A short message that is a command with a letter wrong ("vol don"): the one reading
            with a word corrected that routes to a command. It went to chat, which wrote "Volume
            down again." while nothing ran."""
    try:
        from eli.execution.route_contracts import TARGET_ARGS, is_command
        from eli.runtime.command_splitter import COMPLETERS, misspelt_commands
        if is_command(whole) or str(((whole or {}).get("meta") or {}).get("matched_by") or "") == "chat.greeting":
            return None
        found = []
        for reading, corrected in misspelt_commands(text):
            out = _eli_route_with_courtesy(reading, *args, **kwargs)
            given = " ".join(str(v) for k, v in (out.get("args") or {}).items()
                             if k in TARGET_ARGS + ("text", "message", "content") and isinstance(v, str))
            target = re.findall(r"[a-z]+", given.lower())
            if is_command(out) and corrected not in target and not (target and set(target) <= set(COMPLETERS)):
                found.append((reading, out))
        if len({str(o.get("action")) for _r, o in found}) != 1:
            return None
        reading, out = found[0]
        out = dict(out)
        out["meta"] = dict(out.get("meta") or {}, read_as=f"misspelt: {reading}")
        return out
    except Exception:
        _SWLOG.debug("misspelling check failed", exc_info=True)
        return None

def _eli_priority_route(raw="", *args, **kwargs):
    try:
        from eli.runtime.command_splitter import correction, starts_with_command
        from eli.runtime.pending_proposal import get_follow_up
        _repeated = correction(str(raw or ""))
        if _repeated and starts_with_command(_repeated, after_lead=True) and not get_follow_up():
            raw = _repeated
    except Exception:
        _SWLOG.debug("correction lead not read", exc_info=True)
    from eli.cognition.correction_patterns import split_pasted
    own, pasted = split_pasted(str(raw or ""))
    if pasted:
        return _eli_route_own_words(str(raw or ""), own, *args, **kwargs)
    return _eli_route_said(raw, *args, **kwargs)


def _eli_route_own_words(raw, own, *args, **kwargs):
    """A message holding pasted text (after an arrow or "here's what it said:"): what is carried out is what the
    person's own words ask, and the paste only what it is about. A pasted critique that named ELI's memory got
    the memory report. The whole message's route stands when it is the action the own words ask for, so the
    paste can be what that action works on."""
    mine = _eli_route_said(own, *args, **kwargs) if own else None
    asked = str((mine or {}).get("action") or "").upper()
    if asked in ("", "CHAT", "NOOP"):
        return _mk("CHAT", {"message": raw}, 0.9, matched_by="router.own_words_of_a_paste",
                   allow_chat_without_evidence=True)
    whole = _eli_route_said(raw, *args, **kwargs)
    return whole if str((whole or {}).get("action") or "").upper() == asked else mine


def _eli_route_said(raw="", *args, **kwargs):
    whole = _eli_route_with_courtesy(raw, *args, **kwargs)
    said = str(raw or "")
    routed = _eli_instructions_and_talk(said, whole, *args, **kwargs)
    if routed:
        return routed
    try:
        from eli.execution.route_contracts import asks_for_work_here, is_command
        from eli.cognition.supplied_in_message import supplied_as_data
        if not is_command(whole) and not supplied_as_data(said) and asks_for_work_here(said):
            return _mk("EXECUTE_GOAL", {"goal": said}, 0.9, matched_by="message.task")
    except Exception:
        _SWLOG.debug("task not read", exc_info=True)
    try:
        from eli.execution.routing.command_parser import read_as_talk
        talked = read_as_talk(said, whole)
    except (ImportError, AttributeError, TypeError, ValueError, OSError):
        _SWLOG.debug("talk not read", exc_info=True)
        talked = whole
    return talked if talked is not whole else (_eli_misspelt_command(said, whole, *args, **kwargs) or whole)

def _eli_priority_route_core(raw="", *args, **kwargs):
    text = str(raw or "")
    result = None
    matched_by = "unmatched"
    _trace = str(__import__("os").environ.get("ELI_PIPELINE_TRACE", "")).strip().lower() in {"1", "true", "yes", "on"}
    _perf = __import__("time").perf_counter
    _route_t0 = _perf()

    if _trace:
        _preview = text.replace("\n", " ").strip()
        if len(_preview) > 160:
            _preview = _preview[:157] + "..."
        log.debug(f"[PIPELINE][ROUTER] begin text={_preview!r}")

    not_told = None
    for stage_name, stage_fn in _ELI_ROUTE_PRIORITY_STAGES:
        _stage_t0 = _perf() if _trace else 0.0
        try:
            candidate = stage_fn(text, *args, **kwargs)
        except Exception:
            _SWLOG.warning("[ROUTER] stage %s failed on this message, the next ones read it", stage_name, exc_info=True)
            candidate = None
        if _trace:
            _dt = (_perf() - _stage_t0) * 1000.0
            log.debug(
                f"[PIPELINE][ROUTER] stage={stage_name} hit={candidate is not None} dt_ms={_dt:.2f}",
            )
        if candidate is not None and not _eli_told(stage_name, text, candidate):
            not_told = not_told or {
                "action": str(candidate.get("action") or ""), "stage": stage_name,
                "matched_by": str((candidate.get("meta") or {}).get("matched_by") or "")}
            continue
        if candidate is not None:
            result = candidate
            matched_by = stage_name
            break

    if result is None:
        result = {
            "action": "CHAT",
            "args": {"message": text},
            "confidence": 0.25,
            "meta": {"matched_by": "eli.priority_pipeline.fallback_chat"},
        }
    if not_told and str(result.get("action") or "").upper() in ("", "CHAT", "NOOP"):
        result = {
            "action": "CHAT",
            "args": {"message": text},
            "confidence": 0.6,
            "meta": {"matched_by": "router.not_an_instruction", "not_told": not_told,
                     "allow_chat_without_evidence": True},
        }
        matched_by = "not_an_instruction"

    if matched_by not in _ELI_STATE_STAGES and isinstance(result, dict):
        from eli.execution.routing.command_parser import catalogue_phrase
        named = catalogue_phrase(text)
        if (named is not None and str(result.get("action") or "").upper() != named["action"]
                and _eli_told("catalogue_phrase", text, named)):
            result, matched_by = named, "catalogue_phrase"

    result = _eli_route_apply_post_contracts(text, result)
    if isinstance(result, dict):
        meta = dict(result.get("meta") or {})
        meta.setdefault("priority_pipeline_stage", matched_by)
        result["meta"] = meta
        if _trace:
            _total = (_perf() - _route_t0) * 1000.0
            log.debug(
                f"[PIPELINE][ROUTER] final action={result.get('action')} "
                f"confidence={result.get('confidence')} stage={matched_by} total_ms={_total:.2f}",
            )
    return result

route = _eli_priority_route  # type: ignore[assignment]
route_intent = route
route_command = route
classify = route
