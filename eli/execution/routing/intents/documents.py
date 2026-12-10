"""Document creation, clipboard, weather and calendar lookups (GENERATE_DOCUMENT / DATA_FABRICATOR and the guards beside them)."""
from __future__ import annotations

import re

from eli.execution.routing._helpers import (
    _mk,
)


def route_documents(text: str, raw: str, low: str, text_l: str):
    m = re.search(
        r"\b(create|write|generate|draft|make|place|raise)\s+(?:a\s+)?(?:doc|document|report|notes?)\s+(?:about|on|for)\s+(.+)$",
        raw,
        re.I)
    if m:
        topic = m.group(2).strip()
        return _mk("GENERATE_DOCUMENT", {"topic": topic, "format": "md", "use_advanced_generator": True, "use_gguf_only": True,
                   "forbid_ollama": True}, 0.9, matched_by="doc.generate_structured", entities={"topic": topic})

    # Data fabricator alias
    if re.search(
            r"\b(?:fabricate|create|make)\s+data\s+(?:construct|fabricator)\b", raw, re.I):
        topic_match = re.search(
            r"fabricate data construct(?:\s+about\s+|\s+on\s+)?(.+)$", raw, re.I)
        if topic_match:
            topic = topic_match.group(1).strip()
            return _mk("DATA_FABRICATOR", {
                       "topic": topic}, 0.98, matched_by="alias.data_fabricator", entities={"topic": topic})
        return _mk("DATA_FABRICATOR", {}, 0.98,
                   matched_by="alias.data_fabricator")

    # CLIPBOARD / WEATHER / CALENDAR; the clipboard only on an instruction about it.
    m_set = re.match(r"^\s*(?:please\s+)?(?:copy|put)\s+(.+?)\s+(?:to|into|on|onto)\s+(?:the\s+|my\s+)?clipboard\s*[.!]?$"
                     r"|^\s*(?:please\s+)?set\s+(?:the\s+|my\s+)?clipboard\s+to\s+(.+?)\s*[.!]?$", raw, re.I)
    if m_set:
        content = (m_set.group(1) or m_set.group(2) or "").strip(" \"'")
        return _mk("SET_CLIPBOARD", {"text": content}, 0.9, matched_by="clipboard.set", entities={"text": content})
    if re.match(r"^\s*(?:please\s+)?(?:what(?:'s| is)\s+(?:in|on)\s+(?:the|my)\s+clipboard"
                r"|(?:show|read|get|print|paste)\s+(?:me\s+)?(?:the\s+|my\s+)?clipboard(?:\s+contents?)?"
                r"|paste\s+(?:it|that|the\s+clipboard)(?:\s+here)?)\s*[?.!]*$", low):
        return _mk("GET_CLIPBOARD", {}, 0.9, matched_by="clipboard.get")

    if any(w in low for w in ["weather", "forecast", "temperature"]):
        # Only an actual weather request, not a sentence that mentions weather.
        _wx_request = re.search(
            r"\b(?:what(?:'s|s|\s+is|\s+will)?\s+(?:the\s+)?(?:weather|forecast|temperature)|"
            r"how(?:'s|\s+is)\s+(?:the\s+)?weather|"
            r"(?:check|get|tell\s+me|show(?:\s+me)?|give\s+me)\s+(?:the\s+)?(?:weather|forecast|temperature)|"
            r"(?:will\s+it|is\s+it|going\s+to)\s+(?:rain|snow|be\s+(?:hot|cold|warm|sunny|cloudy)))\b",
            low, re.I)
        _wx_topic = re.search(
            r"\b(?:script|code|program|file|function|task|fix|issue|error|this|that)\s+"
            r"(?:is|was|are|were|for|about)\s+(?:a\s+)?(?:weather|forecast)|"
            r"\b(?:stop|don'?t|cease|quit)\b.{0,30}\bweather\b",
            low, re.I)
        if _wx_request and not _wx_topic:
            location_match = re.search(
                r'\b(?:in|at|for)\b\s+([\w\s\-]+?)(?:\s*[,?!.]|\s+and\s+|\s+(?:provide|tell|show|give|also|then|next|tomorrow|today|forecast)|$)',
                raw,
                re.I)
            from eli.plugins.weather.plugin import clean_place
            location = (clean_place(location_match.group(1)) or None) if location_match else None
            return _mk("GET_WEATHER", {"location": location, "_raw_user_text": raw}, 0.95, matched_by="info.weather", entities={
                       "location": location} if location else None)

    # Calendar and reminder requests are routed by router_enhanced._eli_agenda_prepass.
    return None
