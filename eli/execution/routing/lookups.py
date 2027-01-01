"""What is looked up now: the time, the date, the weather, the news, a search of the web, and what changes from week to week (when a film is
out, who won, what something costs). A sentence is read here only when the whole of it, after a greeting or a courtesy, asks for one: "i know
what time it is", "here is the news" and "rain sounds for sleeping" ask for none."""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from eli.execution.routing._helpers import _mk

log = logging.getLogger(__name__)

_WHAT = (r"(?:(?:what|how)(?:'?s|\s+is|\s+are|\s+was|\s+will)?(?:\s+(?:happening|going\s+on|up)\s+with)?\s+)")
_ASKED = (r"(?:(?:(?:can|could|would|will)\s+(?:you|u|i)|please|kindly|just|do\s+(?:you|u)\s+(?:know|have)|any\s+idea|"
          r"i\s+(?:said|asked(?:\s+(?:you\s+)?for)?)|i(?:'d|\s+would)?\s+(?:just\s+)?(?:need|want|like)(?:\s+to\s+(?:know|see|hear|get|check))?|let\s+me\s+(?:know|see|hear|have)|"
          r"(?:tell|show|give|get|fetch|bring|pull(?:\s+up)?|find|read|check|see|hear|look\s+(?:at|up)|list|update|refresh|download|"
          r"catch\s+(?:me\s+)?up\s+(?:on|with)|(?:update|teach)\s+yourself\s+(?:on|with|about|from)|learn(?:\s+(?:about|from))?)(?:\s+(?:me|us))?)\s+)*")
_ENDS = (r"(?:[\s,]+(?:please|thanks|thank\s+you|cheers|now|right\s+now|just\s+now|at\s+the\s+moment|currently|exactly|again|then|eli|bud|buddy|mate|"
         r"pal|man|for\s+(?:me|us|you)|really|because\b.*))*\W*")
_MORE = r"(?:the|current|local|exact|right|correct|actual|latest|today'?s|tomorrow'?s|tonight'?s|bloody|damn|fucking|\w+ing)"
_WHEN = (r"(?:today|tomorrow|tonight|now|right\s+now|later|currently|outside|out(?:\s+there)?|here|this\s+\w+|next\s+\w+|(?:on\s+|for\s+)?(?:mon|tues|wednes|thurs|fri|"
         r"satur|sun)day|at\s+the\s+(?:moment|weekend))")
_PLACE = r"(?:in|at|for|on|around|near|over)\s+(?P<place>(?!(?:which|that|when|where|what)\b)[^?!:;\d]{1,70}?)"
_A_CLOCK_TIME = re.compile(r"\b(?:at|for|by)\s+(?:\d|noon|midnight)|\b\d{1,2}(?::\d\d)?\s*(?:am|pm|o'?clock)\b|\bevery\b", re.I)

_IT_IS = r"(?:\s+(?:is\s+(?:it|this|today)|it\s+is|today\s+is|is))"
_CLOCK_THING = rf"(?:{_MORE}\s+)*(?:time|(?:date|day)(?:\s+of\s+the\s+(?:week|month|year))?|(?:month|year)(?={_IT_IS}))"
_CLOCK = re.compile(
    rf"^{_ASKED}(?P<what>{_WHAT}|what\s+|which\s+)?(?P<things>{_CLOCK_THING}{_IT_IS}?(?:(?:\s*,\s*and\s+|\s*[,/&+]\s*|\s+and\s+)(?:{_WHAT}|what\s+|which\s+)?"
    rf"{_CLOCK_THING}{_IT_IS}?)*)(?:\s+today)?(?:\s+(?:over\s+)?(?:there|here))?(?:\s+(?:now\s+|right\s+now\s+)?{_PLACE})?{_ENDS}$", re.I)
_TODAY = re.compile(rf"^{_ASKED}what(?:'?s|\s+is)\s+today{_ENDS}$", re.I)
_A_CLOCK = re.compile(rf"^(?:{_ASKED}(?:what\s+does\s+)?(?:the\s+)?clock(?:\s+says?)?){_ENDS}$", re.I)

_SKY = r"(?:rain(?:ing|y)?|snow(?:ing|y)?|hail(?:ing)?|thunder(?:ing)?|pour(?:ing)?|storm(?:ing|y)?)"
_FEELS = r"(?:cold|hot|warm|cool|sunny|cloudy|windy|foggy|icy|freezing|humid|dry|wet|mild|nice|clear|chilly|overcast)"
_THEN_WHAT = r"(?:,?\s+(?:and|so)\s+(?:should|do|will|would)\s+(?:i|we|it)\b.*)?"
_THERE = rf"(?:\s+(?:{_WHEN}|like|looking(?:\s+like)?|doing|be(?:\s+like)?|(?:going\s+to|gonna)\s+be(?:\s+like)?))*(?:\s+{_PLACE})?"
_WEATHER = tuple(re.compile(rf"^{_ASKED}{said}{_THEN_WHAT}{_ENDS}$", re.I) for said in (
    rf"(?:{_WHAT}|will\s+)?(?:(?:{_MORE}|a|this\s+\w+(?:'s)?|weekend|weekly|hourly)\s+)*(?:weather(?:\s+(?:forecast|report|outlook))?|forecast){_THERE}",
    rf"{_WHAT}the\s+temp(?:erature)?",
    rf"(?:what\s+temp(?:erature)?|how\s+many\s+degrees)\s+is\s+it{_THERE}",
    rf"(?:{_WHAT})?(?:{_MORE}\s+)*(?:outside\s+)?temp(?:erature)?(?=\s+(?:{_WHEN}|like|(?:in|at|for|near)\s)){_THERE}",
    rf"(?:is\s+it|will\s+it|does\s+it|is\s+there|will\s+there\s+be|any|(?:is\s+it\s+)?(?:going\s+to|gonna))\s+(?:be\s+|look(?:s|ing)?\s+like\s+|a\s+|any\s+)*"
    rf"{_SKY}{_THERE}",
    rf"(?:is\s+it|will\s+it\s+be|how|is\s+it\s+(?:going\s+to|gonna)\s+be)\s+(?:very\s+|really\s+|that\s+)?{_FEELS}(?:\s+(?:is|will)\s+it(?:\s+be)?)?"
    rf"(?=\s+(?:{_WHEN}|(?:in|at|near)\s+\w)){_THERE}",
    rf"what(?:'?s|\s+is|\s+are)\s+the\s+(?:chances?|odds)\s+of\s+(?:rain|snow|a\s+storm|hail){_THERE}",
    rf"(?:do|should|will)\s+i\s+(?:need|take|bring|wear)\s+(?:an?|my)\s+(?:umbrella|(?:rain\s*)?coat|jacket){_THERE}"))

_NOT_THE_NEWS = r"(?!(?:good|bad|great|fake|old|big|no|sad|your|that|this|which|what|is|are|the|any|some|more|all|me|us)\b)"
_TOPIC = r"(?:about|on|in|regarding|covering|concerning|of)\s+(?P<topic>[^?!]{2,60}?)"
_OF_LATE = r"(?:\s+(?:today|now|lately|recently|this\s+(?:morning|afternoon|evening|week)|in\s+the\s+world|around\s+the\s+world|worldwide|globally|out\s+there))*"
_THE_NEWS = (r"(?:(?:the|any|some|more|all|today'?s|this\s+(?:morning|week)'?s|current|latest|recent|newest|breaking|top|main|world)\s+)*"
             rf"(?:(?P<kind>{_NOT_THE_NEWS}[a-z][\w-]*(?:\s+(?!news\b)[\w-]+){{0,3}})\s+)?(?:news(?:\s+(?:articles?|stories|headlines?|updates?|digest|briefing))?|headlines?|current\s+events)")
_THE_WORLD = r"(?:\s+(?:today|lately|recently|globally|worldwide|anywhere|out\s+there|in\s+the\s+(?:world|news)|around\s+the\s+(?:world|globe)))"
_NEWS = re.compile(rf"^(?P<asked>(?:(?:play|watch|summari[sz]e|sum\s+up|recap)\s+(?!.*\barticle\b))?{_ASKED})(?P<what>{_WHAT}(?:in\s+)?|is\s+there\s+)?{_THE_NEWS}{_OF_LATE}(?:\s+{_TOPIC})?{_OF_LATE}{_ENDS}$", re.I)
_WHATS_NEW = re.compile(rf"^{_ASKED}(?:what(?:'?s|\s+is)\s+new(?:{_THE_WORLD})*|what(?:'?s|\s+is)\s+(?:happening|going\s+on){_THE_WORLD}+){_ENDS}$", re.I)
_NEWS_KEPT = re.compile(rf"^{_ASKED}(?:(?:where(?:'?s|\s+is)|what(?:'?s|\s+is))\s+)?my\s+(?:saved\s+|stored\s+)?(?:news|headlines?){_ENDS}$", re.I)
_NEWS_COUNT = re.compile(rf"^{_ASKED}(?:{_WHAT}(?:the\s+)?)?news\s+(?:stats|statistics|status|count|database){_ENDS}$", re.I)
_NEWS_SEARCH = re.compile(rf"^(?:search|look\s+through)\s+(?:the\s+)?news\s+(?:for|about|on)\s+(?P<topic>.{{2,80}}?){_ENDS}$", re.I)


def _of(asked: Optional["re.Match"], part: str) -> Optional[str]:
    """What a question names as its place or topic; None when it goes on to ask or tell something else ("Cork and play some jazz")."""
    from eli.runtime.command_splitter import starts_with_command
    named = str((asked.groupdict().get(part) if asked else "") or "").strip(" .,")
    after = re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+", named)[1:]
    return None if any(starts_with_command(a) or re.match(r"(?:what|how|why|who|when|where|is|do|can|could)\b", a, re.I) for a in after) else named


def _the_clock(said: str) -> Optional[str]:
    if _A_CLOCK.match(said):
        return "TIME"
    if _TODAY.match(said):
        return "DATE"
    asked = _CLOCK.match(said)
    if not asked or _of(asked, "place") is None or not (asked.group("what") or re.match(r"(?:the\s+)?(?:time|date|day\s+and|today)", said, re.I) or said[:asked.start("things")].strip()):
        return None
    if re.fullmatch(r"(?:what|which)\s+(?:time|date|day|month|year)|.*\b(?:need|want|give\s+me|get|have|find)\s+(?:time|date|day)", said.strip(" ?.!"), re.I):
        return None  # "what time?" asks about what was just said, and "i need time" is not about the clock
    return "TIME" if re.search(r"\btime\b", asked.group("things"), re.I) else "DATE"


def _the_sky(said: str) -> Optional[Dict[str, Any]]:
    from eli.plugins.weather.plugin import clean_place
    asked = next((m for shape in _WEATHER if (m := shape.match(said))), None)
    place = _of(asked, "place")
    if asked is None or place is None or _A_CLOCK_TIME.search(said):
        return None
    return {"location": clean_place(place) or None}


def _news(said: str) -> Optional[Dict[str, Any]]:
    if _NEWS_COUNT.match(said):
        return {"mode": "stats"}
    if _NEWS_KEPT.match(said):
        return {"mode": "recent"}
    searched = _NEWS_SEARCH.match(said)
    if searched:
        return {"mode": "search", "query": searched.group("topic")}
    asked = _NEWS.match(said)
    about = _of(asked, "topic")
    if asked is None and not _WHATS_NEW.match(said) or about is None or _A_CLOCK_TIME.search(said):
        return None
    kind = str(asked and asked.group("kind") or "")
    if kind and not (asked.group("asked").strip() or asked.group("what") or said.lower().startswith("any ")):
        return None
    topic = (about or kind).lower()
    return {"mode": "fetch_and_show", "sources": ["all"], **({"topic": topic} if topic else {})}


_PRAISED = re.compile(r"\b(?:good|great|nice|cool|fine)\s+$", re.I)


def _without_greeting(said: str) -> str:
    """"great, any news?" is any news?; "great weather today" keeps its great."""
    from eli.runtime.command_splitter import _LEAD
    lead = _LEAD.match(said)
    return said.strip() if _PRAISED.search(lead.group(0)) else said[lead.end():].strip()


def _asked_in(sentence: str) -> List[str]:
    """The sentence without its greeting, then what follows each comma in it: "right so, what's the news?"."""
    said = _without_greeting(sentence.replace("\u2019", "'"))
    return [said, *(_without_greeting(said[m.end():]) for m in re.finditer(r"[,;:–—]\s*|\s-\s", said))]


def looked_up(text: str, *, alone: bool = True) -> Optional[Dict[str, Any]]:
    """The route for a message that asks the time, the date, the weather or the news. With `alone`, for one that is nothing else."""
    from eli.cognition.query_planner import asks_date_arithmetic
    from eli.runtime.command_splitter import sentences
    said_in = [s for s in sentences(text) if _without_greeting(s).strip(" .,!?")]
    if alone and len(said_in) != 1:
        return None
    for sentence in said_in:
        for said in _asked_in(sentence):
            clock = _the_clock(said)
            if clock and not asks_date_arithmetic(text):
                return _mk(clock, {"original_query": text}, 1.0, matched_by="parser.clock")
            sky = _the_sky(said)
            if sky is not None:
                return _mk("GET_WEATHER", {**sky, "_raw_user_text": text}, 0.97, matched_by="parser.weather",
                           entities={"location": sky["location"]} if sky["location"] else None)
            news = _news(said)
            if news is not None:
                return _mk("NEWS_FETCH", news, 0.95, matched_by="parser.news")
    return None


_THING = r"(?:(?!(?:it|that|this|these|those|he|she|they|them|left|there)\b)[^?!]{2,80}?)"
_COMES_OUT = r"(?:(?:be\s+|coming\s+|come\s+|comes\s+|came\s+|due\s+)*out|air(?:s|ing|ed)?|(?:be\s+|being\s+)?releas(?:e|es|ed|ing)|premi(?:er|ere)(?:s|d|ing)?|dropp?(?:s|ing|ed)?)"
_IS = r"(?:'?s|\s+is|\s+are|\s+was|\s+were|\s+does|\s+do|\s+did|\s+will)"
_CHANGES = tuple(re.compile(rf"^{_ASKED}(?:i\s+wonder\s+)?(?P<asks>{said}){_ENDS}$", re.I) for said in (
    rf"when{_IS}?\s+{_THING}\s+(?:is\s+|will\s+)?{_COMES_OUT}",
    rf"(?:is|are|has|have)\s+{_THING}\s+(?:been\s+)?(?:out|released|come\s+out)\s+yet",
    rf"(?:(?:what|when){_IS}\s+)?(?:the\s+)?release\s+date\s+(?:of|for)\s+{_THING}|(?:what{_IS}\s+)?(?:the\s+)?{_THING}\s+release\s+date",
    rf"who(?:\s+has|'?s)?\s+won\s+{_THING}",
    rf"how\s+much\s+(?:is|are|does|do)\s+{_THING}(?:\s+cost)?",
    rf"what{_IS}\s+the\s+(?:(?:current|latest|going)\s+)*(?:(?:share\s+|stock\s+)?price|cost|score|exchange\s+rate)\s+(?:of|for|in|between)\s+{_THING}",
    rf"what{_IS}\s+the\s+latest\s+(?:(?:on|with|about|in|for|from)\s+)?{_THING}"))
_NOT_OUT_THERE = re.compile(r"\b(?:my|your|our|eli'?s?|you|we|us)\b|\d\s*(?:[+*/x%-]|times|plus|minus|over|percent|divided)", re.I)
_A_QUESTION_WORD = re.compile(r"(?<!\w)(?=(?:when|who|what|how\s+much)\b)", re.I)
_KNOWN_OR_TOLD = re.compile(r"\b(?:know|knows|knew|sure|remember|forgot|said|says|told|tell|tells|depends|on|of|if|care)\s*$", re.I)


def _net_is_on() -> bool:
    from eli.core.config import network_allowed
    return bool(network_allowed())


def worked_from(before: List[str], asks: str) -> bool:
    """Whether a question is worked out from figures the message gave about most of what it names ("each uniform has a hat that
    costs $25 ... how much does each uniform cost?"), and asks for nothing as it is now."""
    from eli.cognition.scoring import term_overlap
    return not re.search(r"\b(?:now|today|currently|current|latest|these\s+days)\b", asks, re.I) and (
        term_overlap(asks, " ".join(said for said in before if re.search(r"\d", said))) > 0.5)


def changes_out_there(text: str) -> Optional[Dict[str, Any]]:
    """A web search for a question whose answer changes, when the net is on: answered from the model it was argued about from what it
    learnt years ago. With the net off it stays talk, and ELI says it cannot check."""
    from eli.execution.routing.command_parser import sum_asked
    from eli.runtime.command_splitter import sentences
    every = sentences(text)
    for n, sentence in enumerate(every):
        said = _without_greeting(sentence.replace("\u2019", "'"))
        if sum_asked(said):
            continue
        starts = [0, *(m.start() for m in _A_QUESTION_WORD.finditer(said) if m.start() and not _KNOWN_OR_TOLD.search(said[:m.start()]))]
        for start in starts[-4:]:
            asked = next((m for shape in _CHANGES if (m := shape.match(said[start:]))), None)
            if asked and not _NOT_OUT_THERE.search(asked.group("asks")) and not worked_from(every[:n], asked.group("asks")) and _net_is_on():
                query = asked.group("asks").strip(" .,")
                return _mk("WEB_SEARCH", {"query": query}, 0.92, matched_by="parser.changing_fact", entities={"query": query})
    return None


_POINTS_BACK = re.compile(r"^(?:(?:for|on|about)\s+)?(?:it|that|this|them|those|these|again|once\s+more|one\s+more\s+time|what\s+(?:you|u)\s+(?:find|get|see|think))?(?:\s+(?:again|online|out))*$", re.I)
_SEARCH_LEAD = re.compile(r"^(?:(?:(?:through|in|on|across)\s+)?(?:the\s+)?(?:web|internet|net|online)(?:\s+(?:for|about|on)\s+|\s+(?=and\s)|$)|and\s+(?:tell|show|find|get|bring|come(?:\s+back)?)\s+(?:(?:me|us)\s+|with\s+)?|(?:for|up|me|about|on)\s+|(?:for|about|on)$)", re.I)
_NOTHING_NAMED = re.compile(r"^(?:(?:some|the|any|more|actual|real)\s+)*(?:facts?|info(?:rmation)?|context|answers?|results?|sources?|(?:any|some|every)thing)$|^$", re.I)
_SEARCH_TAIL = re.compile(r"\s+(?:online|(?:on|from|off)\s+the\s+(?:web|internet|net)|on\s+google|for\s+me|please|now)[\s.!?]*$", re.I)
_ON_THE_WEB = re.compile(r"\b(?:online|(?:on|from|off)\s+(?:the\s+)?(?:web|internet|net)|on\s+google)\b", re.I)
_OWN_PAST = re.compile(r"\b(?:your|our|my)\s+(?:memory|memories|records|notes?|history|logs?|conversations?|chats?|messages?|files?|documents?|emails?)\b"
                       r"|\b(?:i|we)\s+(?:said|told|mentioned|asked|wrote|talked)\b|^(?:through|in|inside|within|at|to|and|or)\b", re.I)
_ONE_THERE_IS = re.compile(r"^(?:the|my|your|our|his|her|their|this|that|these|those|it|them|him|every|all|any|which|what|where|out)\b"
                           r"|\b(?:in|on|from|inside)\s+(?:the|my|your|our|this|that|these)\b|\b(?:files?|folders?|director(?:y|ies)|bugs?|errors?|logs?|code)\b", re.I)
_NEEDS_THE_WEB_NAMED = frozenset(("learn about", "read up on", "read about"))


def _recent_turns(limit: int = 8) -> List[Dict[str, str]]:
    """The last few messages of this conversation, for a search that points back at them ("search again", "look it up")."""
    try:
        from eli.kernel.request_context import turn_session
        from eli.memory import get_memory
        session = turn_session()
        turns = get_memory().get_recent_conversation(limit=limit, session_id=session) or [] if session else []
        return [{"role": str(t.get("role") or ""), "content": str(t.get("content") or "")} for t in turns if isinstance(t, dict)]
    except Exception:
        log.debug("recent turns not read", exc_info=True)
        return []


def web_search(cmd: Any, confidence: float) -> Optional[Dict[str, Any]]:
    """The search a command asks for: answered here from the web when the net is on or the web is named, else opened in the browser.
    "find" and "look for" are one when what they name is any such thing ("find a recipe"), not one there is ("find the largest log")."""
    from eli.runtime.conversation_thread import build_thread_aware_query, expand_web_query, web_query_has_substance
    from eli.execution.app_aliases import is_app_name
    asked = cmd.object.strip(" ?.!")
    as_said = cmd.text[len(cmd.said):].strip() if cmd.text.lower().startswith(cmd.said) else asked  # with its "my" or "the"
    named = bool(_ON_THE_WEB.search(asked) or _ON_THE_WEB.search(cmd.said) or "web" in cmd.said or "online" in cmd.said or "internet" in cmd.said)
    query = asked
    while (shorter := _SEARCH_TAIL.sub("", _SEARCH_LEAD.sub("", query)).strip(" ?.!")) != query:
        named, query = named or bool(re.match(r"(?:(?:through|in|on|across)\s+)?(?:the\s+)?(?:web|internet|net|online)\b", query, re.I)), shorter
    if cmd.said in _NEEDS_THE_WEB_NAMED and not named or _OWN_PAST.search(as_said):
        return None
    if cmd.said in ("find", "find me", "look for") and not named and _ONE_THERE_IS.search(as_said):
        return None
    if cmd.said == "find out" and _NOT_OUT_THERE.search(query) or cmd.said == "google" and is_app_name(cmd.text):
        return None
    if _POINTS_BACK.match(query) or _NOTHING_NAMED.match(query):
        if cmd.said in ("find", "find me", "look for", "find out"):
            return None
        again = "again" in cmd.text.lower()
        query = build_thread_aware_query("search again", _recent_turns()) if query or again or named else ""
        if not query or query.lower() == "search again":  # one repeated with nothing before it: the action asks what for
            return _mk("WEB_SEARCH", {"query": ""}, confidence, matched_by="parser.search") if again else None
    elif re.search(r"\b(?:by|on|at|to|from|with|for|in|of|and)$", query, re.I):
        return None
    if not web_query_has_substance(query):
        return None
    query = expand_web_query(query)
    return _mk("WEB_SEARCH" if named or _net_is_on() else "OPEN_BROWSER", {"query": query}, confidence, matched_by="parser.search",
               entities={"query": query})


LINK_RE = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
_OPEN_LINK_RE = re.compile(r"^\s*(?:open|launch|visit|browse|go\s+to|navigate\s+to|show)\b", re.I)


def linked_page(raw: str):
    """A link with a question or request about it ("<link> --> what do you think?", "summarise
    this <link>"): the page is read (WEB_FETCH) and the reply answers from it. Answered as pasted
    text, ELI said it could not browse the web. A link on its own, or with "open"/"go to", is left
    to the rules that open it."""
    m = LINK_RE.search(raw or "")
    if not m:
        return None
    url = m.group(0).rstrip(".,;:!?")
    rest = re.sub(r"[-=]+>|<[-=]+|[\s,;:]+", " ", (raw[:m.start()] + " " + raw[m.end():])).strip()
    if not rest or _OPEN_LINK_RE.match(rest) or len(rest.split()) > 40:
        return None
    from eli.runtime.command_splitter import is_request, starts_with_command
    asks = "?" in rest or bool(re.match(r"(?:what|how|why|who|which|is|are|does|do|can|could|would|should)\b",
                                        rest, re.I))
    if not (asks or starts_with_command(rest, after_lead=True) or is_request(rest)):
        return None
    return _mk("WEB_FETCH", {"url": url}, 0.95, matched_by="web.read_linked_page", entities={"url": url})
