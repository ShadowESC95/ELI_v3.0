"""A question about what has changed in ELI's own code: which version it is and what came with it, or what ELI has done to
it lately. "What have you been doing?" alone is conversation; it is a question about the work when it names the work."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_CHANGE = r"(?:updates?|upgrades?|changes?|modifications?|patches|repairs?|checks|maintenance|new\s+code)"
_CODE = r"(?:code|codebase|version|self|runtime|install|installation|software|build|files|source|release|vr|legal)"
_VERSION = re.compile(
    rf"\b(?:notic\w+|see|seen|aware\s+of|know\s+of|spot(?:ted)?|any|been)\s+(?:(?:any|some|new|recent)\s+)*{_CHANGE}\s+(?:to|in|of|on)\s+"
    rf"(?:your|the|eli'?s)\s+(?:own\s+)?{_CODE}\b"
    r"|\bcheck\s+(?:(?:the|your)\s+)?(?:diff|status\s+logs?|install\s+logs?|change\s*log)\b|\b(?:pre|post)[- ]?(?:install|update|upgrade)\b"
    r"|\bwhat(?:'?s|\s+is|\s+has)?\s+(?:changed|new)\s+in\s+(?:your|this|the\s+(?:new|latest))\s+(?:code|version|build|release|install)\b"
    r"|\b(?:which|what)\s+version\s+(?:are\s+you|is\s+this|is\s+running|of\s+(?:you|eli)\b)"
    r"|\b(?:were\s+you|have\s+you\s+been)\s+(?:updated|upgraded)\b", re.I)
_WORK = re.compile(rf"\b(?:what|which)\s+(?:(?!my\b)\w+\s+)?{_CHANGE}(?:\s+(?:and|or)\s+{_CHANGE})?\s+(?:have|has|did|were|was)\b"
                   r"(?![^?.!]*\b(?:my|our|his|her|their)\b)", re.I)
_ACTIVITY = re.compile(r"\bwhat\s+(?:(?:have\s+)?you\s+been\s+(?:doing|processing|working\s+on|up\s+to)|(?:have|did)\s+you\s+(?:check|update|upgrade)\w*)\b", re.I)
_THE_WORK = re.compile(r"\b(?:code|codebase|repo|repositor\w*|git|commit\w*|version|build|patch\w*|capabilit\w*|module|tests?|upgrad\w*|check(?:s|ed)|"
                       r"updat\w*|maintenance|deploy\w*|repair\w*|refactor\w*|fix(?:es|ed|ing)?|runtime|pipeline|system)\b", re.I)
_FELT = re.compile(r"\b(?:notic\w+|sens\w+|feel\w*|mood|awareness|consciousness|thoughts|wellbeing|state\s+of\s+mind|memory\s+continuity)\b", re.I)


def route_own_changes_question(text: str) -> Optional[Dict[str, Any]]:
    """The report on ELI's version, or on its recent work on itself, that a message asks for; None when it asks for none:
    what has changed in the world, or in how ELI feels, is not in either."""
    from eli.execution.route_contracts import asks_about_eli
    from eli.execution.routing.intents.self_report import _sentences_that_ask
    raw = " ".join(str(text or "").split())
    asking = _sentences_that_ask(raw)
    if any(_VERSION.search(said) for said in asking):
        return _mk("VERSION_CHANGES", {}, 0.94, matched_by="parser.own_version", allow_chat_without_evidence=False)
    if not any((_WORK.search(said) and not _FELT.search(said)) or (_ACTIVITY.search(said) and _THE_WORK.search(said)) for said in asking):
        return None
    if not asks_about_eli(raw):
        return None
    return _mk("SELF_REPORT", {"question": raw, "self_report_scope": "recent_updates"}, 0.99, matched_by="parser.own_work",
               need_grounding=True, allow_chat_without_evidence=False, task_family="self_report_runtime",
               meta_extra={"forbid_chat_fallback": True})


__all__ = ["route_own_changes_question"]
