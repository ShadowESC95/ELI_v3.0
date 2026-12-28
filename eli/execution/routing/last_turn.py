"""A question about ELI's last turn: how sure the reply was, how long it took, which agents did it, what it rests on,
whether it was written in advance; or what just happened, and why it was done that way. One frame: the turn is pointed at
("that", "your last answer") and something is asked of it."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_NAMED = (r"(?:(?:your|my|the|that|this)\s+(?:(?:last|previous|prior|latest)\s+)*(?:response|reply|answer|turn|cycle|request|run)"
          r"|(?:your|the)\s+(?:last|previous)\s+one)")
_IT = rf"(?:{_NAMED}|(?:any\s+of\s+)?(?:that|this|it|those))"
_LONG = r"(?:slow|forever|ages|(?:too|so)\s+long)"
_SURE = r"(?:sure|certain|confident|positive)"
_RIGHT = r"(?:right|correct|true|accurate|wrong)"
_END = r"\s*(?:,|\bthen\b|\bnow\b|\bexactly\b|\breally\b|\beli\b|\bas\s+a\s+percentage\b|\bin\s+percent\b|[?.!]|$)"

_ASKED = {
    "sureness": rf"\b(?:how|what\s+(?:percent(?:age)?|%))\s+{_SURE}\s+(?:are|were)\s+you"
                rf"(?:\s+(?:about|of|on|in)\s+{_IT}|\s+(?:that\s+)?(?:{_IT}(?:'?s|\s+is|\s+was)|you(?:'?re|\s+are|\s+were))\s+{_RIGHT})?{_END}"
                rf"|\bconfidence\s+(?:level\s+)?(?:in|of|on|about)\s+{_IT}{_END}"
                rf"|\bwhat(?:'?s|\s+is|\s+are)\s+the\s+(?:odds|chances?|probability)\s+(?:that\s+)?(?:{_IT}(?:'?s|\s+is|\s+was)|you(?:'?re|\s+are|\s+were))\s+{_RIGHT}{_END}",
    "agents": rf"\bagents\s+contributed\b|\bagents?\b[^?.!]*\bcontribut\w+\s+to\s+{_NAMED}\b",
    "trace": r"^.*\b(?:grounded\s+trace|trace\s+metadata|(?:last|previous)\s+(?:turn|response)\s+trace)\b"
             rf"|^(?=.*\b(?:metrics?|telemetry|agent\s+logs?|raw\s+logs?|dispatch\s+log|breakdown|trace|logs?)\b)(?!.*\b(?:delete|clear|disable|turn\s+off|stop)\b).*\b{_NAMED}\b",
    "timing": rf"\bhow\s+long\s+did\s+{_IT}\s+take(?:\s+you)?(?:\s+to\s+(?:answer|reply|respond|say|write|think)\b|{_END})"
              rf"|\b(?:took|take|taking)\s+(?:you\s+)?(?:(?:about|roughly|like)\s+)?(?:\d|a|an|half|couple|few|several|{_LONG})\b[^?.!\n]*?\bfor\s+{_NAMED}\b"
              rf"|\b{_NAMED}\s+(?:took|was)\s+[^?.!\n]*?\b{_LONG}\b",
    "source": rf"\bwhere\s+(?:are|did)\s+you\s+get(?:ting)?\s+(?:{_IT}|the\s+\w+)\b|\bwhere\s+(?:is|did)\s+{_IT}\s+(?:com(?:e|ing)\s+)?from\b"
              rf"|\bhow\s+do\s+you\s+know\s+{_IT}(?:(?:'?s|\s+is|\s+was)\s+{_RIGHT})?{_END}|\bwhat\s+are\s+you\s+basing\s+{_IT}\s+on\b|\bwhat(?:'?s|\s+is)\s+{_IT}\s+based\s+on\b|\bsays\s+who\b",
    "written": rf"\b(?:is|was|are|were)\s+(?:{_IT}|you)\b[^?.!]*\b(?:hard[\s-]?coded|deterministic|scripted|canned|pre[\s-]?written|"
               r"templated|generated\s+(?:live|on\s+the\s+fly))\b",
}
_ASKED = {about: re.compile(pattern, re.I) for about, pattern in _ASKED.items()}


_IT_WENT = re.compile(
    r"\bwhy\b[^?]*\b(?:did|does|didn'?t|do)\b[^?]*\b(?:that|this|it|those|the\s+(?:others?|first|last|previous|other\s+ones?))\b"
    r"[^?]*\b(?:work(?:ing|ed)?|fail(?:ed)?|open|run|route[ds]?)\b|\bwhy\b[^?]*\b(?:was|were|is|got)\b[^?]*\b(?:mis-?)?routed\b", re.I)
_IT_WENT_WRONG = re.compile(r"\bwhy\b[^?]*\b(?:fail(?:ed)?|(?:not|didn'?t|did\s+not)\s+work|(?:mis-?)?rout(?:ed|ing))\b", re.I)
_WENT_ONLINE = re.compile(
    r"\bwhy\b[^.?!]*\b(?:did|do|does|are|were|would|have|has)\s+(?:you|eli|it)\b[^.?!]*\b(?:go|went|going|open(?:ed|ing)?|send|sent|sending|"
    r"search(?:ed|ing)?|us(?:e|ed|ing)|launch(?:ed)?|pull(?:ed)?|take|took|bring|brought|redirect(?:ed)?)\b[^.?!]*\b(?:browser|web|online|internet|google)\b"
    r"|\bwhy\b[^.?!]*\b(?:go|goes|went)\b[^.?!]*\bbrowser\b", re.I)
_WANTED_ONLINE = re.compile(
    r"\bwhy\b[^.?!]*\b(?:did\s*n[o']?t|didn'?t|not|never|failed\s+to|couldn'?t)\b[^.?!]*\b(?:search|look|check|google|browse)\b"
    r"|\b(?:search|look|google|browse)\w*\b[^.?!]*\b(?:properly|correctly|right|better|thoroughly|harder|again)\b", re.I)
_TOOK_LONG = re.compile(
    r"\bwhy\s+(?:the\s+\w+\s+)?(?:did|does|is|was)\s+(?:(?:it|that|this)\s+tak\w+\s+(?:you\s+)?|you\s+tak\w+\s+)(?:so|that)\s+long"
    r"(?:\s+to\s+(?:answer|reply|respond|do|get|come|load|think|say|work)\b[^?,]*)?\s*(?:\?|$|,|\band\b)"
    r"|\bwhy\s+(?:are|were|was|is)\s+(?:you|that|it)\s+(?:so\s+|that\s+)?slow\b"
    r"|\b(?:that|it|this|you)\s+took\s+(?:you\s+)?(?:(?:over|nearly|almost|more\s+than|about|just\s+under|like)\s+)?"
    r"(?:(?:a|an|one|\d+)\s*(?:minutes?|mins?|seconds?|secs?|hours?)|(?:way\s+)?(?:so|too)\s+long|ages|forever)\b"
    r"|\b(?:you(?:'?re|\s+are|\s+were)|(?:that|it)(?:'?s|\s+was|\s+is))\s+(?:(?:so|too|really|very)\s+slow|taking\s+(?:so|(?:way\s+)?too)\s+long)\b"
    r"|\bwhat\s+(?:exactly\s+)?did\s+you\s+(?:just\s+|actually\s+)?do\s*(?:\?|$|there\b|to\s+(?:answer|get)\b|just\s+now\b|(?:for|with)\s+that\b)", re.I)


_OF_SOMETHING_ELSE = re.compile(r"\s+(?:in|at|to|with|on|during)\s+(?!(?:answer|reply|respond|generate|think|say|write|load|do|that|this|it|you|me)\b)",
                                re.I)


_PROVE = re.compile(r"\b(?:prove|proof|timestamps?|(?:don'?t|do\s+not)\s+believe|lying|convince\s+me)\b", re.I)
_THAT_ELI_READ = re.compile(
    r"\bproof\s+that\s+you\b|\bprove\s+(?:to\s+me\s+)?(?:that\s+)?you\b"
    r"|\b(?:did|have|haven'?t|didn'?t)\s+you\s+(?:(?:actually|even|really)\s+)?(?:read|scan|open|look)"
    r"|\byou\s+(?:actually|really|even|genuinely|truly)\s+(?:read|scann?ed|looked\s+at|opened|examined|checked)\b"
    r"|\byou\s+(?:scann?ed|looked\s+at|opened|examined)\b"
    r"|\b(?:gui|audit|runtime|your\s+(?:code|source|files?)|source\s+code|the\s+codebase)\b", re.I)


def _about_elis_doing(raw: str) -> bool:
    """Whether what failed is ELI's doing: ELI is named, or the thing is one of ELI's own commands ("the search", "the
    timer"), not a thing of the world ("the roman empire", "my wifi")."""
    from eli.runtime.command_splitter import _command_words
    from eli.execution.route_contracts import names_eli
    named = re.search(r"\bwhy\s+(?:did|does|do|didn'?t|doesn'?t|is|was|isn'?t|wasn'?t|has|hasn'?t)\s+(?:the|that|this)\s+([a-z]+)\b", raw, re.I)
    return names_eli(raw) or bool(named and named.group(1).lower() in _command_words())


def _why_it_went_so(raw: str) -> bool:
    """Whether a message asks why the last turn went as it did, or what happened in it: not over a period named."""
    from eli.cognition.query_planner import parse_window
    from eli.cognition.self_claims import WHAT_JUST_HAPPENED
    if (_WENT_ONLINE.search(raw) and not _WANTED_ONLINE.search(raw)) or _IT_WENT.search(raw):
        return True
    if _IT_WENT_WRONG.search(raw) and _about_elis_doing(raw):
        return True
    went = _TOOK_LONG.search(raw) or re.search(WHAT_JUST_HAPPENED, raw, re.I)
    return bool(went) and not _OF_SOMETHING_ELSE.match(raw, went.end()) and not parse_window(raw)


def route_last_turn_question(text: str) -> Optional[Dict[str, Any]]:
    """The report on ELI's last reply a message asks for, with what is asked of it; None when it asks for none, or is
    about a record in the user's hand. How sure ELI was is asked by a message that says nothing else: "it was Sydney.
    how sure are you about that?" is about what the user said."""
    from eli.execution.routing.intents.self_report import _sentences_that_ask
    from eli.execution.routing.intents.world_held import route_world_held
    from eli.runtime.command_splitter import sentences
    raw = " ".join(str(text or "").split())
    asking = _sentences_that_ask(raw)
    about = next((about for about, asked in _ASKED.items() for said in (asking if about == "trace" else [raw])
                  if asked.search(said) and (about != "sureness" or len(sentences(raw)) == 1)), "")
    why = not about and _why_it_went_so(raw)
    if _PROVE.search(raw) and _THAT_ELI_READ.search(raw):
        return _mk("GUI_RUNTIME_AUDIT", {"question": raw, "proof_requested": True, "audit_depth": "proof"}, 0.99,
                   matched_by="parser.prove_it", need_grounding=True, allow_chat_without_evidence=False, task_family="grounded_audit")
    if not (about or why) or route_world_held(raw, raw, raw.lower(), raw):
        return None
    if why:
        return _mk("ROUTING_FAULT_EXPLAIN", {"question": raw}, 0.97, matched_by="parser.last_turn", need_grounding=True,
                   allow_chat_without_evidence=False)
    return _mk("EXPLAIN_LAST_RESPONSE", {"about": about, "question": raw}, 0.97, matched_by="parser.last_turn",
               need_grounding=True, allow_chat_without_evidence=False, entities={"about": about})


__all__ = ["route_last_turn_question"]
