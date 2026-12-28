"""Talk that is known to be talk: a greeting, asking how ELI is or what it likes, a long question that holds no command. The model is not asked to
guess an action for it."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_FRIEND = r"(?:eli|there|everyone|all|mate|buddy|bud|pal|man)"
_GREETING = re.compile(rf"^(?:hi+|hey+|hello+|yo|sup|howdy|hiya|heya|hai|gm|gn|greetings|good\s+(?:morning|afternoon|evening|day|night)|morning|afternoon|evening)[\s,.!]*{_FRIEND}?[\s,.!]*$", re.I)
_WELL = r"(?:ok|okay|alright|all\s+right|fine)"
_HOW_IT_IS = re.compile(
    rf"\bare\s+you\s+(?:{_WELL}|good|well)\b|\bis\s+everything\s+{_WELL}\b|\beverything\s+{_WELL}\s*\??$|\bwhat'?s?\s+wrong(?:\s+with\s+you)?\b"
    r"|\bwhat(?:'?s?|\s+is)\s+(?:happening|going\s+on|up)\s+with\s+you\b|\bwhat(?:'?s?|\s+is)\s+(?:happening|going\s+on)\b(?=.*\b(?:you|eli)\b)|\beli[,\s]+what(?:'?s?|\s+is)\s+(?:happening|going\s+on|wrong)\b", re.I)
_WHAT_IT_LIKES = re.compile(
    r"\b(?:what|which)(?:'?s|\s+is|\s+are|\s+would\s+be)?\s+(?:your|ur)\s+(?:favou?rite|fav|preferred)\b|\bdo\s+(?:you|u)\s+(?:like|love|enjoy|prefer|hate|dislike)\b|\bhow\s+do\s+(?:you|u)\s+feel\s+about\b"
    r"|\bwhat\s+(?:kind|sort|type)s?\s+of\s+\w+(?:\s+\w+)?\s+do\s+(?:you|u)\s+(?:like|enjoy|prefer|listen\s+to|watch|read)\b", re.I)
_WHY_IT_DOES = re.compile(r"^\W*(?:(?:so|and|but|ok(?:ay)?|eli)\W+)*(?:why\s+(?:is|are|was|were|do|does|did|don'?t|didn'?t|aren'?t|isn'?t|can'?t|won'?t|would|have|haven'?t)\s+you(?:r|rs)?\b|what(?:'?s|\s+is|\s+was)\s+with\b)", re.I)
_FOR_WORDS = re.compile(r"^\W*(?:(?:please|eli|ok(?:ay)?|so|and|but|well)\W+)*(?:(?:do|does|did)\s+(?:you|i|we|they|he|she|it|the|that|this)|tell|explain|describe|discuss|compare)\b", re.I)
_LONG = 12


def is_long(raw: str) -> bool:
    """A question or outburst of a dozen words or more that no command starts, or that asks for words alone ("explain the difference…?")."""
    from eli.runtime.command_splitter import starts_with_command
    return ("?" in raw or "!" in raw) and len(raw.split()) >= _LONG and (_FOR_WORDS.match(raw) is not None or not starts_with_command(raw))


def known_talk(text: str) -> Optional[Dict[str, Any]]:
    """The conversation route for a message that is plainly talk; None when that is not known."""
    raw = str(text or "").strip()
    kind = next((name for name, shape in (("greeting", _GREETING), ("relational_concern", _HOW_IT_IS), ("opinion_of_eli", _WHAT_IT_LIKES), ("why_it_does", _WHY_IT_DOES)) if shape.search(raw)), "")
    if kind or is_long(raw):
        return _mk("CHAT", {"message": raw}, 0.9 if kind else 0.85, matched_by=f"chat.{kind or 'long_question_guard'}")
    return None
