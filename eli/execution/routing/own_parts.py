"""A question about how a part of ELI works ("explain how your memory works internally", "how do you use FAISS", "is the
vector index healthy"). The parts and the report that explains each are the catalogue's `parts`; this reads the question."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

from eli.execution.routing._helpers import _mk

_LEAD = (r"^\W*(?:(?:so|and|ok|okay|well|hey|eli|please|now|right)\b\W*|(?:can|could|would|will)\s+you\s+(?:please\s+)?"
         r"|i\s+(?:want|need)\s+you\s+to\s+)*")
_WORKS = (r"(?:works?|working|functions?|operates?|fits?|flows?|connects?|(?:is|are)\s+(?:built|made|structured|stored|kept|"
          r"organi[sz]ed|wired|laid\s+out))")
_EXPLAIN = re.compile(
    rf"{_LEAD}(?:(?:explain|describe|compare|walk\s+me\s+through|take\s+me\s+through|break\s*down|outline|detail)\b"
    r"|tell\s+me\s+(?:\w+\s+)?how\b|(?:[^?.!]*,\s*)?show\s+me\s+(?:the|your)\b|i\s+(?:want|need)\s+(?:the|all|full)\b.*\b(?:information|details?)\b"
    rf"|how\s+(?!(?:well|good|bad|long|often|far|many|much|sure)\b)[^?.!]*\b(?:{_WORKS}|do\s+you\s+(?:use|store|keep|search|build|index))\b"
    r"|(?:which|what)\s+(?:\w+\s+)?(?:files?|tables?|functions?|databases?)\b|where\b[^?.!]*\b(?:stored|kept|saved|live)\b"
    r"|what\s+(?:do|does)\b[^?.!]*\bdo\b"
    r"|(?:is|are)\s+(?:the|your)\b[^?.!]*\b(?:healthy|stale|broken|intact|up\s+to\s+date|corrupt(?:ed)?)\b)", re.I)
_NOT_ELIS = re.compile(r"\b(?:a|an|my|his|her|their|our|someone|people|person|humans?|children|animals?|brains?|muscle|computer|"
                       r"in\s+(?:general|python|linux|windows|java|rust))\b", re.I)
_ELIS = re.compile(r"\b(?:you|your|yours|yourself|eli|eli'?s)\b", re.I)
_OF_THE_USER = re.compile(r"\b(?:about|of|on)\s+me\b|\babout\s+my\b|\bpersonal(?:i[sz]ed)?\s+memor", re.I)
_YOUR = r"(?:your|eli'?s)\s+(?:(?:own|whole|full|entire|actual|current|personal\w*|long[\s-]term|short[\s-]term)\s+)*"


@lru_cache(maxsize=1)
def _parts() -> Tuple[Tuple["re.Pattern", str], ...]:
    """(a part of ELI as said, the action that explains it), the longest name first. One declared as "your memory" is ELI's
    only when said to be: the word alone is anyone's."""
    from eli.execution.effectors import registry
    named = [(part, action) for action, parts in registry.facet_values("parts").items() for part in parts]
    said = lambda words: r"\s+".join(map(re.escape, words.split()))  # noqa: E731
    return tuple((re.compile((rf"\b{_YOUR}{said(part[5:])}" if part.startswith("your ") else rf"\b{said(part)}") + r"\b(?!\.\w)", re.I), action)
                 for part, action in sorted(named, key=lambda p: -len(p[0])))


def route_own_part_question(text: str) -> Optional[Dict[str, Any]]:
    """The report that explains the part of ELI a message asks about; the user's own profile with it when the message also
    asks what is held about them. None for someone else's memory, a term asked for in general, what was said or stored, or
    a remark."""
    from eli.execution.route_contracts import asks_where_the_name_comes_from, personal_memory_deep_route
    from eli.execution.routing.memory_runtime import _not_asking_about_the_memory_machinery
    from eli.runtime.command_splitter import without_statements
    raw = str(text or "").strip()
    if asks_where_the_name_comes_from(raw):
        return _mk("NAME_SOURCE_AUDIT", {"question": raw}, 0.97, matched_by="parser.own_part", need_grounding=True,
                   allow_chat_without_evidence=False)
    said = " ".join((without_statements(raw) or raw).split())
    if not _EXPLAIN.match(said) or (_NOT_ELIS.search(said) and not _ELIS.search(said)):
        return None
    action = next((action for part, action in _parts() if part.search(said)), "")
    if not action or _not_asking_about_the_memory_machinery(raw):
        return None
    if _OF_THE_USER.search(said):
        return personal_memory_deep_route(raw)
    return _mk(action, {"question": raw}, 0.97, matched_by="parser.own_part", need_grounding=True,
               allow_chat_without_evidence=False, task_family="grounded_audit")


__all__ = ["route_own_part_question"]
