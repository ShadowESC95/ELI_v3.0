"""What ELI remembers: something to keep, to call back, to forget, and when it was said. A thing asked to be kept is a statement ("remember
that the gate code is 4411"); "remember the plumber?" asks for one back, and "forget it" lets the matter drop."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_MEMORY = r"(?:(?:your|the|eli'?s)\s+)?(?:long[- ]term\s+)?memor(?:y|ies)(?:\s+bank)?"
_CONFIRMED = re.compile(r"^confirm\s+forget\s+(?P<what>documents?|memor(?:y|ies))\s+(?P<ids>[\d\s,]+)$", re.I)
_FORGETS = re.compile(
    r"^(?:forget\s+(?:about\s+|that\s+|what\s+(?:i|we)\s+(?:said|told\s+you)\s+about\s+|everything\s+(?:you\s+know\s+)?about\s+)?"
    r"|(?:delete|erase|remove|wipe|clear)\s+(?:(?:the|any|all|every|your)\s+)*memor(?:y|ies)\s+(?:about|of|that)\s+"
    r"|(?:delete|erase|wipe)\s+(?:what|everything|anything)\s+you\s+(?:know|have|remember)\s+(?:about|on)\s+)(?P<what>\S.{3,200}?)[.!]?$", re.I | re.S)
_LETS_IT_DROP = re.compile(r"^(?:about\s+)?(?:(?:it|this|that|me|him|her|them)(?:$|\s*[,;:.!?—–-])|(?:everything|all)\b)", re.I)

_KEEPS_IN_MEMORY = re.compile(
    rf"^(?:store|save|record|remember|keep|put|add|commit)\s+(?:(?:this|that|the\s+following)\s*)?(?:(?:fact|information|detail|note)\s*)?(?:(?:in|to|into|inside)\s+{_MEMORY}|memory)\s*(?:[:\-]|that\b)\s*(?P<what>\S.*?)"
    r"(?:\.\s+(?:then|and|also)\s+(?:confirm|tell|say|report|let|reply|answer)\b.*)?$", re.I | re.S)
_ADDS_IT = re.compile(rf"^(?:store|save|record|keep|put|add|commit)\s+(?P<what>\S.*?)\s+(?:in|to|into)\s+{_MEMORY}$", re.I | re.S)
_KEEPS = re.compile(r"^(?P<verb>remember|store|save|note(?=\s+that\b)|(?:keep|bear|have)\s+in\s+mind|make\s+a\s+mental\s+note|don'?t\s+(?:you\s+)?forget)(?:\s+(?:this|that|the\s+following)(?=\s*:))?(?:\s*[:,])?\s+(?:that\s+|of\s+the\s+fact\s+that\s+)?(?P<what>\S.*)$", re.I | re.S)

_HIM = (r"(?:him|her|them|it|that\s+(?:one|guy|band|song|place|name|person|artist)|this\s+one|that)")
_REMEMBER_THAT = re.compile(rf"^\W*(?:eli[,!]?\s+)?(?:do\s+you\s+|d'?you\s+|you\s+|can\s+you\s+|still\s+)*(?:remember|recall|recogni[sz]e|know|heard\s+of|know\s+of)\s+{_HIM}[\s,]*(?:eli|bud|mate|pal|man)?\W*$", re.I)
_AND_TELL = re.compile(r"^and\s+(?:tell|show|find|give|see)\s+(?:(?:me|us)\s+)?", re.I)
_LOOKS_IN_IT = re.compile(rf"^(?:search|check|look\s+(?:in|through)|query|go\s+through)\s+(?:in\s+)?{_MEMORY}(?:\s+(?:for\s+)?(?P<for>\S.*))?$", re.I)
_CALLS_BACK = re.compile(
    r"^(?:do\s+you\s+(?:have|know|remember)\s+anything\s+(?:in\s+(?:your\s+)?memor(?:y|ies)\s+)?(?:about|related\s+to|on)"
    r"|(?:memory\s+recall|recall|retrieve)(?:\s+from\s+(?:your\s+)?memor(?:y|ies))?(?:\s+(?:anything|everything|something|what\s+you\s+know)\s+(?:about|related\s+to))?)\s+(?P<for>\S.*)$", re.I)
_DO_YOU_REMEMBER = re.compile(r"\b(?:do|can|did)\s+you\s+remember\b|\bwhat\s+(?:were|was)\s+we\s+(?:talking|discussing|chatting)\s+about\b|\bremember\s+what\s+we\s+(?:were\s+)?(?:talking|discussing)\b", re.I)
_ABOUT_THEM = re.compile(r"\bwhat(?:'?s|\s+is|\s+was)\s+(?:my|our)\s+(?P<what>favou?rite\s+[\w-]+(?:\s+[\w-]+)?|name)\b|\b(?P<called>what\s+should\s+you\s+call\s+me)\b|\btell\s+me\s+(?:my|our)\s+(?P<told>favou?rite\s+[\w-]+)\b", re.I)
_OUR_HISTORY = re.compile(
    r"^summari[sz]e\s+(?:the\s+|our\s+)?(?:conversation|chat|discussion|what\s+we\s+talked\s+about)"
    r"|^(?:summari[sz]e|show|list|read|give)\s+(?:me\s+)?(?:(?:the|our|my)\s+)?last\s+(?P<last>\d+)\s+(?:messages|conversations?|turns|chats|exchanges)"
    r"|^(?:(?:show|list|give)\s+(?:me\s+)?|what(?:'?s|\s+is)\s+)?(?:our|my|the)\s+(?:conversation|chat)\s+(?:history|log)\b[\s?.!]*$", re.I)
_WHAT_WE_SAID = re.compile(r"^(?:read\s+(?P<read>about\s+\S.+)|summari[sz]e\s+(?:the\s+)?(?P<sum>.+\b(?:we|i|you)\s+(?:\w+\s+)?(?:talked|discussed|said|mentioned|spoke|told|decided|agreed)\b.*))$", re.I)

_ITS_HEALTH = re.compile(r"\bhow(?:'s|\s+is|\s+are)\s+(?:your|the|ur)\s+memor(?:y|ies)\b(?!\s+(?:of|about|for|on)\b)|\bmemor(?:y|ies)\W{0,4}how(?:'s|\s+is|\s+are)\s+(?:that|it|they)\s+(?:doing|holding|working|going|getting|coming)\b"
                         r"|\bis\s+(?:your|the)\s+memory\s+(?:ok|okay|fine|good|working|back|alright|holding)\b", re.I)
_ITS_STATUS = re.compile(r"\bmemory\s*(?:status|stats|report|info|summary|check|usage|count|size|total)|\bmemories\s+(?:do\s+you\s+have|count|total)", re.I)
_FIRST_OR_LAST = (re.compile(r"\b(?:what\s+time|when)\b", re.I), re.compile(r"\b(?:i|we|my)\b", re.I), re.compile(r"\b(?:first|last|latest|most\s+recent|start|started|began|begin)\b", re.I),
                  re.compile(r"\b(?:messag\w+|sent|send|talk\w*|spoke|speak|chat\w*|contact\w*|said|say)\b", re.I))


_PUT_SOMEWHERE = re.compile(r"^(?:save|store)\s+(?:this|that|it|these|those)\s+(?:as|in|into|under|to|on|with)\b", re.I)   # "save that under work" keeps nothing said
_LOOKS_BACK = re.compile(r"^(?:when|how|what|who|where|why|(?:the|that)\s+(?:time|day|night))\b", re.I)
_STATES_IT = re.compile(r"\b(?:is|are|was|were|am|has|have|had|will|can|can'?t|does|do|don'?t|\w+'s|i'?m)\b", re.I)
_OF_SOMEONE = re.compile(r"^(?:my|our|his|her|their|the|an?|this|these|that|i|i'm|we|he|she|they|it)$", re.I)


def _recalled(query: str, by: str, confidence: float = 0.94, **more: Any) -> Dict[str, Any]:
    return _mk("MEMORY_RECALL", {"query": query, **more}, confidence, matched_by=f"parser.{by}", entities={"query": query}, allow_chat_without_evidence=not more.get("referent"))


def _kept(raw: str, told: str) -> Optional[Dict[str, Any]]:
    """Something to keep, in the words it was said in."""
    from eli.execution.routing.command_parser import saves_a_thing
    said = _KEEPS_IN_MEMORY.match(told) or _ADDS_IT.match(told)
    if not said:
        said = _KEEPS.match(told)
        if not said or saves_a_thing(raw) or _PUT_SOMEWHERE.match(told) or (raw.endswith("?") and said.group("verb").lower() == "remember"):
            return None
        verb, first = said.group("verb").lower(), said.group("what").split()[0].lower()
        if verb == "remember" and _LOOKS_BACK.match(said.group("what")):
            return _recalled(said.group("what").strip(" ?."), "recall")
        if not re.search(r"\bthat\s+|:", told[len(verb):said.start("what")], re.I):
            if verb.startswith("don") and (first == "to" or not _STATES_IT.search(said.group("what"))):
                return None  # "don't forget to call her" is a thing to do, "don't forget your coat" a thing to take
            if verb in ("store", "save") and not (_OF_SOMEONE.match(first) or first.endswith(("'s", "’s"))):
                return None  # "store cupboard staples are cheap"
    what = said.group("what").strip()
    return _mk("MEMORY_STORE", {"text": what.rstrip("."), "tags": ["user_memory", "remembered"]}, 0.97, matched_by="parser.keep_in_memory", entities={"text": what})


def _talked_of(raw: str) -> Optional[Dict[str, Any]]:
    """A look back at what was said in a period or just now: the conversation itself answers it."""
    from eli.cognition.correction_patterns import refers_to_earlier_reply
    from eli.cognition.query_planner import parse_window
    from eli.execution.routing.when_said import asks_what_was_said_then
    if refers_to_earlier_reply(raw) and re.search(r"\b(?:summar\w*|recap\w*|break\s*down|go\s+over|run\s+through|what\s+(?:has|have|had|was|were)?\s*(?:been\s+)?(?:said|happening|going\s+on|discussed))\b", raw, re.I):
        return _mk("CHAT", {"message": raw}, 0.95, matched_by="conversation.recap")
    if _DO_YOU_REMEMBER.search(raw):
        return _mk("CHAT", {"message": raw}, 0.98, matched_by="memory.temporal_recall_as_chat") if parse_window(raw) else _recalled(raw, "recall_conversation")
    if asks_what_was_said_then(raw, raw.lower()):
        return _mk("CHAT", {"message": raw}, 0.98, matched_by="memory.temporal_recall_as_chat")
    return None


def _its_own_state(raw: str) -> Optional[Dict[str, Any]]:
    from eli.execution.route_contracts import asks_about_eli
    from eli.runtime.inference_footprint import is_inference_ram_question
    if _ITS_HEALTH.search(raw):
        return _mk("MEMORY_STATUS", {"memory_scope": "health", "question": raw}, 0.97, matched_by="parser.memory_health")
    if not _ITS_STATUS.search(raw) and not (re.search(r"\bhow\s+many\s+memories\b", raw, re.I) and asks_about_eli(raw)):
        return None
    if is_inference_ram_question(raw):
        return _mk("EXPLAIN_COGNITION_RUNTIME", {"question": raw, "diagnostic_focus": "inference_ram"}, 0.99, matched_by="parser.inference_ram", need_grounding=True,
                   allow_chat_without_evidence=False, task_family="grounded_audit")
    return _mk("MEMORY_STATUS", {}, 0.95, matched_by="parser.memory_status")


def remembered(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that keeps, recalls or forgets something, or asks when it was said; None for any other."""
    from eli.execution.routing.when_said import when_said_topic
    from eli.execution.routing.command_parser import _instruction
    raw = str(text or "").strip()
    told = _instruction(raw).strip()
    confirmed, forgets = _CONFIRMED.match(told), _FORGETS.match(told)
    if confirmed:
        key = "document_ids" if confirmed.group("what").lower().startswith("doc") else "ids"
        return _mk("MEMORY_FORGET", {key: [int(n) for n in re.findall(r"\d+", confirmed.group("ids"))], "confirm": True}, 0.99, matched_by="parser.forget_confirmed")
    topic = when_said_topic(raw)
    if topic is not None:
        return _mk("MESSAGE_TIME_QUERY", {"topic": topic, "question": raw}, 0.95, matched_by="parser.when_said", allow_chat_without_evidence=False)
    if _REMEMBER_THAT.match(raw):
        return _recalled("", "remember_that_one", referent="last_reply")
    if forgets and not _LETS_IT_DROP.match(forgets.group("what").strip()):
        return _mk("MEMORY_FORGET", {"query": forgets.group("what").strip()}, 0.95, matched_by="parser.forget")
    looks = _LOOKS_IN_IT.match(told)
    if looks:
        return _recalled(_AND_TELL.sub("", looks.group("for") or "").strip(" ?.") or "recent conversations", "look_in_memory")
    kept = _kept(raw, told)
    if kept:
        return kept
    if all(word.search(raw) for word in _FIRST_OR_LAST):
        return _mk("MESSAGE_TIME_QUERY", {"which": "last" if re.search(r"\b(?:last|latest|most\s+recent|recently)\b", raw, re.I) else "first", "scope": "today" if re.search(r"\btoday\b", raw, re.I) else "all"},
                   0.95, matched_by="parser.message_time", allow_chat_without_evidence=False)
    back = _CALLS_BACK.match((told or raw).rstrip(" ?.!"))
    if back:
        return _recalled(back.group("for"), "recall")
    talked = _talked_of(raw)
    if talked:
        return talked
    if raw.endswith("?") and (named := _KEEPS.match(told)) and named.group("verb").lower() == "remember":
        return _recalled(named.group("what").strip(" ?."), "recall")
    history = _OUR_HISTORY.match(told) or _OUR_HISTORY.match(raw)
    if history:
        return _recalled("recent", "our_history", limit=int(history.group("last") or 10))
    theirs = _ABOUT_THEM.search(raw)
    if theirs:
        return _recalled("name" if theirs.group("called") else str(theirs.group("what") or theirs.group("told")).lower(), "about_them")
    state = _its_own_state(raw)
    if state:
        return state
    said = _WHAT_WE_SAID.match(told)
    return _recalled((said.group("read") or said.group("sum")).strip(" ?.!"), "what_we_said", 0.8) if said else None
