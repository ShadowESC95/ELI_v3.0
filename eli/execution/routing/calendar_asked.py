"""The user's calendar and reminders: to list them, to add, move or remove one, read by what the sentence says and not by a stray word."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk
from eli.runtime.agenda import an_event_said_lately, parse_when
from eli.runtime.command_splitter import read_message, split_commands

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
_AG_NOT_AN_EVENT_RX = re.compile(
    r"\b(?:pomodoro|download|upload|job|task|order|subscription|files?|folders?|notes?|documents?|photos?|pictures?|emails?|messages?|"
    r"apps?|contacts?|songs?|playlists?|tabs?|windows?|recordings?|minutes)\b", re.I)


def calendar_asked(text: str) -> Optional[Dict[str, Any]]:
    """Calendar and reminder requests, by what they say and not by a stray word.

    The rule this replaces matched substrings: "add the presentation at 7.30pm to my calendar"
    listed events (it contains "my"), "what a boring meeting" listed events, ELI's own
    "check your calendar for any scheduled events" added one (it contains "schedule"), and
    "remind me at 4pm to prepare" became a background work task."""
    said, low = text.strip(), text.strip().lower()
    if not said or len(said) > 400 or len(split_commands(said) or []) >= 2:
        return None
    told = [part["tells"] for part in read_message(said) if part["tells"]]

    def _to(action: str, by: str, in_its_own_form: bool = False, **args: Any) -> Dict[str, Any]:
        return _mk(action, {"text": said, **args}, 0.96, matched_by=f"agenda.{by}", meta_extra={"spoken_as_remark": True} if in_its_own_form else None)

    if _AG_ASKING_RX.search(low) and re.search(rf"\b{_AG_CAL}\b|\b{_AG_ITEM}\b", low):
        return _to("LIST_EVENTS", "list")
    if _AG_MOVE_RX.search(said) and parse_when(said) is not None:
        return _to("ADD_EVENT", "move", True, move=True)
    if _AG_REMOVE_RX.search(said) and not _AG_NOT_AN_EVENT_RX.search(said):
        return _to("REMOVE_EVENT", "remove", True)
    if _AG_ADD_IT_RX.search(said) and (re.search(rf"\b{_AG_CAL}\b", low) or an_event_said_lately(said)):
        return _to("ADD_EVENT", "add_it", True)
    if not _AG_REMIND_QUESTION_RX.search(said):
        reminds = _AG_REMIND_RX.match(said)
        named = bool(reminds) and not reminds.group(0).lower().startswith("remind")
        if named or any(_AG_REMIND_RX.match(part) for part in told):
            return _to("SET_ALARM", "remind", named)
    if _AG_BOOK_RX.search(said):
        return _to("ADD_EVENT", "add", True)
    if any(_AG_ADD_RX.match(part) for part in told):
        return _to("ADD_EVENT", "add")
    if _AG_LIST_RX.search(low) and not _AG_NOT_LIST_RX.search(low):
        return _to("LIST_EVENTS", "list")
    return None


__all__ = ["calendar_asked"]
