"""The name the user gives: "my name is Rowan", "i'm Rowan", or a name on its own when ELI has just asked for it."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_GIVES_NONE = re.compile(
    r"\bmy\s+name\s+is(?:n'?t|\s+not)\b|\bnot\s+my\s+name\b|\bthat(?:'?s?|\s+is)\s+not\s+my\b|\b(?:don'?t|do\s+not|stop)\s+call(?:ing)?\s+me\b|\bi(?:\s+a|')m\s+not\b"
    r"|\byou\s+call(?:ed)?\s+me\b|\b(?:why|what|when|who|how|did|do|does)\b[^.?!]*\bcall(?:ed)?\s+me\b", re.I)
_DECLARES_ONE = re.compile(r"\b(?:my\s+name(?:'s|\s+is)|call\s+me)\b", re.I)
_I_AM = re.compile(r"^(?:i'?m|i\s+am)\s+(?P<name>[^\W\d_]{3,25})\s*[.,!?]?$", re.I)
_ON_ITS_OWN = re.compile(r"^(?P<name>[^\W\d_]{3,25})\s*[.,!?]?$")
_ASKS_WHO = re.compile(r"\b(?:your name|call you|who (?:am i|i'?m|i am) (?:talking|speaking|working) (?:to|with))\b", re.I)


def _eli_asked() -> bool:
    """ELI's last message asked the user what they are called."""
    from eli.runtime.pending_proposal import get_follow_up
    return bool(_ASKS_WHO.search(str((get_follow_up() or {}).get("question") or "")))


def _is_a_word(said: str) -> bool:
    """A word of ELI's commands, of grammar or of talk, so no name: "Open", "Something", "Okay"."""
    from eli.execution.router_enhanced import _A_WORD_THAT_SAYS_IT_ALL
    from eli.execution.routing.command_parser import _FUNCTION_WORDS
    from eli.runtime.command_splitter import COMMAND_VERBS
    from eli.runtime.identity_validation import normalize_identity_candidate
    low = said.lower()
    return not normalize_identity_candidate(said, max_words=1) or low in COMMAND_VERBS or low in _FUNCTION_WORDS or bool(_A_WORD_THAT_SAYS_IT_ALL.match(low))


def gives_a_name(text: str) -> Optional[Dict[str, Any]]:
    """The route that keeps the name a message gives; None for one that gives none, disputes one, or asks about one."""
    from eli.runtime.identity_validation import _DECLARATION_RE, _drop_hypothetical_clauses, extract_explicit_identity_facts
    raw = str(text or "").strip()
    if _GIVES_NONE.search(raw):
        return None
    said = _drop_hypothetical_clauses(re.sub(r"\bmy name's\b", "my name is", raw, flags=re.I))
    declared = list(_DECLARATION_RE.finditer(said))
    facts = extract_explicit_identity_facts(said[declared[-1].start():]) if declared else {}
    name, how = facts.get("name") or facts.get("preferred_name") or facts.get("nickname") or "", "my_name_is"
    if name.lower() in ("", "you", "eli"):
        asked = _eli_asked()
        given = _I_AM.match(raw) or (_ON_ITS_OWN.match(raw) if asked else None)
        if not given or _DECLARES_ONE.search(raw):
            return None
        name, how = given.group("name"), "answer_to_name_question" if asked else "i_am_word"
        if _is_a_word(name) or not (name[0].isupper() or (asked and given.re is _I_AM)):
            return None
    return _mk("SET_USER_NAME", {"name": name, **({} if how == "my_name_is" else {"declared_by": how})}, 0.97, matched_by="parser.gives_a_name",
               meta_extra={"spoken_as_remark": True, "declared_by": how})
