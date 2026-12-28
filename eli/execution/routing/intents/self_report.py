"""Self-report and grounded-diagnostics contracts: what ELI actually did (updates, latency, inference state), answered from real evidence."""
from __future__ import annotations

import re

_ASKING_STEMS = (
    "what", "which", "how", "why", "when", "where", "who", "whose",
    "can you", "could you", "do you", "did you", "are you", "is your",
    "have you", "has your", "show me", "tell me", "list", "explain",
    "describe", "check", "report", "give me", "walk me",
)

_ASKING_RE = re.compile(
    r"\b(?:" + "|".join(s.replace(" ", r"\s+") for s in _ASKING_STEMS) + r")\b",
    re.I,
)


_YES_OR_NO = re.compile(r"^(?:is|are|was|were|do|does|did|has|have|can|could|will|would)\s+(?:there|any|you|your|the|my|it|that|this|these|those|"
                        r"i|we|they|he|she|eli)\b", re.I)
_OWN_FACULTY_RE = re.compile(
    r"\b(?:improve|train|boost|sharpen|strengthen|exercise|protect|test|help(?: with)?|fix)\b.{0,24}\bmy memory\b"
    r"|\bmy memory\s+(?:is|has|was|'s|seems|feels|keeps)\s+(?:been\s+)?(?:so\s+|really\s+|very\s+|getting\s+)?"
    r"(?:bad|terrible|awful|poor|rubbish|shot|worse|failing|going|slipping|not what)\b"
    r"|\b(?:losing|lost)\s+my memory\b", re.I)


def _pm_own_faculty(low: str) -> bool:
    """The user means their own memory, the one in their head: "how do i improve my memory",
    "my memory is terrible lately". Nothing ELI has stored is being asked about."""
    return bool(_OWN_FACULTY_RE.search(low or ""))


def _pm_asks_something(low: str) -> bool:
    """True when the turn is a question or an explicit request, not a remark. Generous: a false negative only falls through to CHAT."""
    t = (low or "").strip()
    if not t:
        return False
    return "?" in t or bool(_ASKING_RE.search(t) or _YES_OR_NO.match(t))

_STATES = re.compile(r"\b(?:is|are|was|were|am|isn'?t|aren'?t|wasn'?t|weren'?t|has|have|had|keeps?|kept|says?|said|"
                     r"saying|seems?|needs?|needed|does|did|doesn'?t|didn'?t)\b", re.I)


def _asks_about_what_is_kept_of_them(asked: str) -> bool:
    """One sentence that asks how ELI's memory holds what it knows of the user ("what is in your memory about me?",
    "how is my memory personalised?"), not their own memory. Read sentence by sentence: a long message holding a
    question somewhere and "about me" somewhere else got the memory report in place of an answer."""
    return (_pm_asks_something(asked) and not _pm_own_faculty(asked) and "memory" in asked
            and (any(w in asked for w in ("personal", "personalised", "personalized", "about me", "my memory"))
                 or (("internals" in asked or "internally" in asked)
                     and re.search(r"\b(my|me|about me|stored about me)\b", asked) is not None)))


def _sentences_that_ask(raw: str) -> list:
    """The sentences of a message that ask for something, lower case: a question or a request
    (`_pm_asks_something`), an instruction ("show me the logs"), or a bare phrase naming what is
    wanted ("logs for the last turn"). A report from ELI's records answers one of these, not a
    complaint that holds its words."""
    from eli.runtime.command_splitter import sentences, starts_with_command
    out = []
    for sentence in sentences(raw):
        low = sentence.lower()
        if _pm_asks_something(low) or starts_with_command(sentence, after_lead=True) or not _STATES.search(low):
            out.append(low)
    return out


from eli.execution.routing._helpers import _mk, _is_wallclock_question


def route_self_report(text: str, raw: str, low: str, text_l: str):
    from eli.cognition.correction_patterns import (
        is_correction_query as _is_corr_q,
        is_model_identity_dispute as _is_model_dispute,
        is_runtime_recheck_correction as _is_runtime_recheck,
    )
    if _is_model_dispute(low):
        return _mk("RUNTIME_STATUS", {}, 0.98, matched_by="router.model_identity_dispute",
                   allow_chat_without_evidence=False, meta_extra={"spoken_as_remark": True})
    if _is_runtime_recheck(low):
        return _mk("RUNTIME_STATUS", {"question": raw}, 0.96,
                   matched_by="router.runtime_recheck_correction",
                   allow_chat_without_evidence=False)
    if _is_corr_q(low) and not _is_wallclock_question(low):
        return _mk("CHAT", {"message": raw}, 0.92, matched_by="router.correction_chat", allow_chat_without_evidence=True)

    return None
