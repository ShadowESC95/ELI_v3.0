"""A question about who someone is: ELI itself (it answers in its own words, or from the runtime when the machinery is
asked too), the user, or which of its rooms ELI is in."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_WHO_ELI_IS = re.compile(
    r"\bwho\s+(?:are\s+you|(?:do\s+you\s+think\s+)?you\s+are)\b|\bwhat\s+are\s+you\b(?!\s+\w)"
    r"|\bwhat\s+are\s+you\s+(?:exactly|really|actually|up\s+to|\w+ing)\b(?![^?.!]*\b(?:running|based|basing|using)\b)"
    r"|\bwhat(?:'?s|\s+is)\s+your\s+(?:name|purpose)\b|\bwhat\s+do\s+you\s+want\b|\bdescribe\s+yourself\b"
    r"|\b(?:tell\s+me|what\s+(?:else\s+)?(?:do\s+you\s+know|can\s+you\s+tell\s+me))\s+(?:about|of)\s+yourself\b", re.I)
_MACHINERY = re.compile(r"\b(?:model|running\s+on|provider|context|gpu|llm|specs?|technical|runtime|layers|threads|batch)\b", re.I)
_WHAT_ELI_IS = re.compile(
    r"\bclassify\s+(?:eli|yourself)\b|\bwhat\s+(?:exactly\s+)?is\s+eli\b|\bwhat\s+(?:should\s+(?:eli|you)\s+be|are\s+you)\s+classified\s+as\b", re.I)
_WHICH_ROOM = re.compile(
    r"\b(?:what|which)\s+room\s+(?:are\s+(?:you|we)|you'?re|is\s+eli)\b|^\W*(?:and\s+)?(?:what|which)\s+room\W*$"
    r"|\bwhere\s+are\s+you\s+(?:right\s+now|currently|at|in\s+your\s+world)\b|\byour\s+(?:other\s+)?(?:favou?rite|other)\s+room\b"
    r"|\bare\s+you\s+(?:still\s+)?(?:stuck\s+)?in\s+(?:the\s+)?\w+(?:\s+\w+)?\s+room\b", re.I)


def route_who_question(text: str) -> Optional[Dict[str, Any]]:
    """Where a question about who ELI or the user is goes; None for any other message. A message that asks who both are is
    ELI's to talk about; who the user is comes from what is stored of them (route_contracts.identity_question)."""
    from eli.execution.route_contracts import identity_question
    from eli.execution.routing.intents.self_report import _sentences_that_ask
    raw = " ".join(str(text or "").split())
    if _WHAT_ELI_IS.search(raw):
        return _mk("ELI_IDENTITY_AUDIT", {"question": raw}, 0.99, matched_by="parser.who", need_grounding=True,
                   allow_chat_without_evidence=False, task_family="grounded_identity_audit")
    if _WHO_ELI_IS.search(raw):
        if _MACHINERY.search(raw):
            return _mk("SELF_REPORT", {}, 0.99, matched_by="parser.who", allow_chat_without_evidence=False)
        return _mk("CHAT", {"message": raw}, 0.99, matched_by="parser.who", allow_chat_without_evidence=True)
    if _WHICH_ROOM.search(raw):
        return _mk("CHAT", {"message": raw}, 0.97, matched_by="parser.which_room", allow_chat_without_evidence=True)
    asked = next((found for said in _sentences_that_ask(raw) if (found := identity_question(said))), None)
    return _mk(asked["action"], asked["args"], 0.99, matched_by=asked["matched_by"], allow_chat_without_evidence=False) if asked else None


__all__ = ["route_who_question"]
