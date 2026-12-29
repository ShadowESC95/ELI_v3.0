"""When something was said: "when did I mention the boiler", "what did we talk about this morning", "check that timestamp"."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk
from eli.utils.log import get_logger

log = get_logger(__name__)

_OUR_TALK_RE = re.compile(
    r"\b(?:we|our|us|you and (?:i|me)|me and you)\b.{0,60}?\b(?:conversations?|chats?|sessions?|discussions?|talk(?:s|ed|ing)?|"
    r"discuss(?:ed|ing)?|spoke|spoken|said|covered|went (?:over|through)|been (?:doing|working on))\b"
    r"|\b(?:conversations?|chats?|sessions?|discussions?)\b.{0,40}?\b(?:we|our|us)\b"
    r"|\b(?:conversation|chat|session)s?\s+(?:history|logs?|records?)\b", re.I)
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


def asks_what_was_said_then(raw: str, low: str) -> bool:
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


_CHECKS = r"(?:dig(?:\s+in)?(?:to)?|look(?:ing)?\s+(?:into|at)|check|investigate|trace|examine|fix)"
_CHECK_THE_STAMPS = re.compile(rf"\b{_CHECKS}.{{0,60}}\btimestamp|\btimestamp.{{0,40}}\b(?:dig|check|investigate|trace|fix)\b", re.I)
_ABOUT_WHAT_WAS_SAID = re.compile(
    r"\b(?:summaris|summariz|discuss(?:ed|ing|ion)?|(?:past|last)\s+\d+\s+days?|what have we|memory,?\s*logs?)\b", re.I)


def timestamps_to_check(text: str) -> Optional[Dict[str, Any]]:
    """A question about whether the timestamps are right, answered by reading the clock."""
    said = " ".join(text.split())
    if _CHECK_THE_STAMPS.search(said) and not _ABOUT_WHAT_WAS_SAID.search(said):
        return _mk("TIMESTAMP_DIAG", {}, 0.96, matched_by="shell.timestamp_diag")
    return None


__all__ = ["asks_what_was_said_then", "timestamps_to_check", "when_said_topic"]
