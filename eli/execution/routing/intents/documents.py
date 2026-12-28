"""Document creation, clipboard and calendar lookups (GENERATE_DOCUMENT / DATA_FABRICATOR and the guards beside them)."""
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

    m_set = re.match(r"^\s*(?:please\s+)?(?:copy|put)\s+(.+?)\s+(?:to|into|on|onto)\s+(?:the\s+|my\s+)?clipboard\s*[.!]?$"
                     r"|^\s*(?:please\s+)?set\s+(?:the\s+|my\s+)?clipboard\s+to\s+(.+?)\s*[.!]?$", raw, re.I)
    if m_set:
        content = (m_set.group(1) or m_set.group(2) or "").strip(" \"'")
        return _mk("SET_CLIPBOARD", {"text": content}, 0.9, matched_by="clipboard.set", entities={"text": content})
    if re.match(r"^\s*(?:please\s+)?(?:what(?:'s| is)\s+(?:in|on)\s+(?:the|my)\s+clipboard"
                r"|(?:show|read|get|print|paste)\s+(?:me\s+)?(?:the\s+|my\s+)?clipboard(?:\s+contents?)?"
                r"|paste\s+(?:it|that|the\s+clipboard)(?:\s+here)?)\s*[?.!]*$", low):
        return _mk("GET_CLIPBOARD", {}, 0.9, matched_by="clipboard.get")

    return None
