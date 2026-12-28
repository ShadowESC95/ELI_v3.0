"""A question about what ELI holds of the user ("what do you know about me?", "show me my preferences", "what is in my
memory"): the summary, or the deep account with where it is kept when that is asked too. What part of the profile is
wanted is read by the action (executor_enhanced._eli_profile_scope_infer). Or why ELI believes something: the memories
behind it."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

PERSON = (r"(?:interests?|habits?|personality|character|background|academ\w+|research|work|studies|field|life|preferences?|"
          r"traits?|history|projects?)")
_ME = rf"(?:me\b|my\s+{PERSON}\b)"
_HOLD = r"(?:know|remember|recall|learned|learnt|gathered|got|stored?|kept?|hold|have|saved?|picked\s+up|noticed)"
_ASKS = re.compile(
    rf"\b(?:what|how\s+much|anything|something|much|everything)\b[^.?!]*\b{_HOLD}\b[^.?!]*\b(?:about|of|on)\s+{_ME}"
    rf"|\bdo\s+you\s+(?:know|remember|recall)\s+(?:anything|much|something)\b[^.?!]*\babout\s+{_ME}"
    rf"|\btell\s+me\s+(?:more\s+|everything\s+|all\s+)?(?:about|(?:what\s+)?you\s+know\s+(?:about|of))\s+{_ME}"
    r"|\b(?:dump|print)\s+my\s+(?:full|whole|complete|entire|personal)\s+(?:\w+\s+)?(?:profile|memory)\b"
    r"|\b(?:show|list|read|display|summari[sz]e|recall|what\s+are|tell\s+me)\s+(?:me\s+)?(?:(?:all|the|of|full|whole|complete|entire)\s+)*"
    r"my\s+(?:(?:stored|saved|full|whole|complete|entire|personal|memory)\s+)*(?:preferences|profile|personal\s+memory)\b"
    r"|^\W*(?:my\s+(?:stored\s+)?|(?:show|list)\s+)preferences\W*$"
    r"|\bpatterns\s+have\s+you\s+(?:detected|noticed|seen)\b", re.I)
_WHERE_KEPT = re.compile(r"\b(?:internals?|internally|databases?|db|tables?|which\s+files?|where\s+(?:it|that|this)(?:'?s|\s+is)\s+(?:stored|kept)|"
                         r"cognition\s+pipeline)\b", re.I)


_BELIEVED = re.compile(r"\bwhy\s+did\s+you\s+(?:think|believe|assume|remember|say(?=\s+(?:that\s+)?(?:i|my|i'?m)\b))\s+(?!(?:that|this|it|so)\b\W*(?:$|[?.!,]|by\b))(?P<what>.+?)[?.!]*$"
                       r"|\bwhy\s+do\s+you\s+(?:think|believe|assume)\s+(?:that\s+)?(?P<of_me>(?:i|my|i'?m)\b.+?)[?.!]*$"
                       r"|\bmemory\s+audit\s+(?:for|of|on)\s+(?P<audit>.+?)[?.!]*$"
                       r"|\bexplain\s+(?:your|the)\s+(?:belief|assumption)\s+(?:that\s+|about\s+)?(?P<belief>.+?)[?.!]*$", re.I)


def route_about_user_question(text: str) -> Optional[Dict[str, Any]]:
    """The report on the user a message asks for; None when it asks for none. Read in the sentences that ask."""
    from eli.execution.route_contracts import personal_memory_deep_route
    from eli.execution.routing.intents.self_report import _asks_about_what_is_kept_of_them, _sentences_that_ask
    raw = str(text or "").strip()
    believed = _BELIEVED.search(raw)
    if believed:
        return _mk("MEMORY_AUDIT", {"query": next(filter(None, believed.groupdict().values())).strip(" ?.")}, 0.96,
                   matched_by="parser.belief", need_grounding=True, allow_chat_without_evidence=False)
    asking = _sentences_that_ask(raw)
    if any(_asks_about_what_is_kept_of_them(said) and (_WHERE_KEPT.search(said) or not _ASKS.search(said)) for said in asking):
        return personal_memory_deep_route(raw)
    if not any(_ASKS.search(said) for said in asking):
        return None
    if any(_WHERE_KEPT.search(said) for said in asking):
        return personal_memory_deep_route(raw)
    return _mk("PERSONAL_MEMORY_SUMMARY", {"question": raw}, 0.97, matched_by="parser.about_user", need_grounding=True,
               allow_chat_without_evidence=False, task_family="personal_memory")


__all__ = ["PERSON", "route_about_user_question"]
