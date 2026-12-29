"""A task told to be done at a time to come ("get the morning report ready for 7"), given to the background workers."""
from __future__ import annotations

import re
from typing import List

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
_SCHEDULE_CHATTER_RX = re.compile(
    r"\b(you think|you're|you are|being so|stop being|i think|i reckon|do you want|don't want|dont want"
    r"|go back to sleep|haha|lol|jesus christ|for fuck'?s sake|shut up|calm down|wake up)\b", re.I)
_SCHEDULE_POLITE_ASK_RX = re.compile(r"^\s*(?:please\s+)?(?:can|could|would|will)\s+you\b", re.I)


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


def _final_clause(text: str) -> str:
    """The last sentence of an utterance, for tests that must not only see the
    opening. Splits on sentence punctuation and returns the final non-empty part."""
    parts = [p.strip() for p in re.split(r"[.!?;]+", str(text or "")) if p.strip()]
    return parts[-1] if parts else str(text or "").strip()


def work_for_later(user_text: str):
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
    if _QUESTION_RX.search(_final_clause(t)):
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


__all__ = ["work_for_later"]
