"""Whether the proactive daemon runs, and starting and stopping it."""
from __future__ import annotations

import re

from eli.execution.routing._helpers import (
    _mk,
)


def route_system_settings(text: str, raw: str, low: str, text_l: str):
    if (
        re.search(r"\bproactive\s+(?:daemon\s+)?(?:status|state|running|doing|up\s+to|activity|active|alive)\b", low)
        or re.search(r"\b(?:status|state)\s+of\s+(?:the\s+)?proactive\s+daemon\b", low)
        or re.search(r"\bwhat(?:'s| is)\s+(?:the\s+)?status\s+of\s+(?:the\s+)?proactive\s+daemon\b", low)
        or re.search(r"\bwhat(?:'s| is)\s+(?:the\s+)?proactive\s+daemon\b", low)
        or re.search(r"\b(?:is|are)\s+(?:the\s+)?proactive\s+(?:daemon|loop)\b.*\b(running|active|on|working|alive)\b", low)
    ):
        return _mk("PROACTIVE_STATUS", {}, 0.95,
                   matched_by="system.proactive_status")
    if re.search(
            r"\b(?:start|launch|run)\s+(?:the\s+)?(?:proactive\s+(?:daemon|mode)|proactive)\b", low):
        return _mk("PROACTIVE_START", {}, 0.95,
                   matched_by="system.proactive_start")
    if re.search(
            r"\b(?:stop|kill|shut\s+down)\s+(?:the\s+)?(?:proactive\s+(?:daemon|mode)|proactive)\b", low):
        return _mk("PROACTIVE_STOP", {}, 0.95,
                   matched_by="system.proactive_stop")
    return None
