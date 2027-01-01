"""A file looked for by what is known of it: "find the pdf on my desktop", "which files mention the harbour project", "the newest file in
my downloads". Read here when the words say it is a file of theirs; what may as well be the web or a thing in the world is the model's to read."""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, Optional

from eli.execution.routing._helpers import _mk
from eli.system.file_search import ORDERS, kind_meant

_SEEKS = re.compile(r"^(?:can\s+you\s+)?(?:find|locate|look\s+for|search\s+for|search|look\s+through|list|show\s+me|get\s+me|which|what)\s+(?:me\s+)?(?P<all>all\s+(?:of\s+)?|every\s+|any\s+)?(?P<rest>.+?)[\s.?!]*$"
                    r"|^(?:where(?:'?s|\s+is|\s+are|\s+did\s+(?:i|you|we)\s+(?:put|save|leave|store|keep)|\s+have\s+i\s+(?:put|saved|left))|what(?:'?s|\s+is))\s+(?P<lost>.+?)[\s.?!]*$", re.I)
_LOST = re.compile(r"^where\s+did\s+(?:i|you|we)\s+save\b", re.I)
_TIME = re.compile(r"\s*\b(?:that\s+|which\s+)?(?:(?:i|we|you)\s+)?(?:(?:have\s+)?(?:edited|changed|modified|made|created|wrote|written|saved|downloaded|worked\s+on|took|taken|opened)\s+)?"
                   r"(?:(?:from|in|on|since|during|within)\s+)?(?:the\s+)?(?P<when>day\s+before\s+yesterday|yesterday|today|this\s+(?:morning|afternoon|evening|week|month|year)|last\s+night|"
                   r"(?:last|past|previous)\s+(?:(?:\d+|two|three|four|five|six|seven|few|couple\s+of)\s+)?(?:day|week|weekend|month|year|monday|tuesday|wednesday|thursday|friday|saturday|sunday)s?|"
                   r"(?:\d+|two|three|four|five|six|seven|a\s+few)\s+(?:day|week|month)s?\s+ago|(?<=\b(?:in|om)\s)(?:january|february|march|april|may|june|july|august|september|october|november|december)(?:\s+\d{4})?|"
                   r"(?<=from\s)(?:january|february|march|april|may|june|july|august|september|october|november|december)(?:\s+\d{4})?)\b", re.I)
_HOLDS = re.compile(r"\s+(?:that\s+|which\s+)?(?:mentions?|mentioning|contains?|containing|says?|saying|(?:has|have|with)\s+(?:the\s+)?(?:words?|phrase|text)|for\s+the\s+(?:words?|phrase|text))\s+(?P<words>.+)$", re.I)
_IN_PLACE = re.compile(r"\s+(?:in|on|under|inside|within|from)\s+(?P<place>(?:(?:my|the)\s+)?[^\s].*)$", re.I)
_ORDER = re.compile(rf"\b(?P<order>{'|'.join(w for said in ORDERS.values() for w in said if w != 'last')})\b\s*", re.I)
_MADE = re.compile(r"(?:^|\s+)(?:that\s+)?(?:(?:did|have)\s+)?i\s+(?:just\s+|last\s+)?(?:edit(?:ed)?|chang(?:ed?)|ma[dk]e|creat(?:ed?)|wr[oi]te|sav(?:ed?)|download(?:ed)?|work(?:ed)?\s+on|t[oa]ke?)\b", re.I)
_ELSEWHERE = re.compile(r"\b(?:online|web|internet|youtube|google|netflix|spotify|site|website|repo|repository|codebase|code|project|clipboard|screen|recipe|memor(?:y|ies)|calendar|world|room)\b", re.I)
_FILLER = re.compile(r"\b(?:the|my|our|a|an|some|called|named|titled|about|for|with|of|on|regarding|that|which|is|are|one|all|every|any)\b", re.I)


def sought(asked: str, folder: Callable[[str], Optional[str]]) -> Optional[Dict[str, Any]]:
    """The route for a file looked for by its description, or None. `folder`: the folder a phrase names, as file_work reads one."""
    hit = _SEEKS.match(asked)
    if not hit or _ELSEWHERE.search(asked):
        return None
    left, args = hit["rest"] or hit["lost"], {}
    if holds := _HOLDS.search(left):
        args["contains"], left = re.sub(r"^(?:the|a|an)\s+", "", holds["words"], flags=re.I).strip(" \"'“”"), left[:holds.start()]
    if when := _TIME.search(left):
        from eli.cognition.query_planner import parse_window
        said = re.search(r"\b(?:in|from)\s+$", left[:when.start("when")], re.I)
        phrase = f"in {when['when']}" if said and when["when"].split()[0].isalpha() and len(when["when"].split()) < 3 and not parse_window(when["when"]) else when["when"]
        if parse_window(phrase):
            args["when"], left = phrase, left[:when.start()] + " " + left[when.end():]
    through = re.match(r"(?P<place>(?:(?:my|the)\s+)?\w+(?:\s+folder)?)\s+for\s+(?P<words>.+)$", left, re.I) if re.match(r"(?:search|look\s+through)\b", asked, re.I) else None
    if through and (place := folder(through["place"])) and os.path.isdir(os.path.expanduser(place)):
        args["where"], args["contains"], left = place, through["words"].strip(" \"'“”"), ""
    else:
        for at in reversed(list(re.finditer(r"\s+(?:in|on|under|inside|within|from)\s+", f" {left}", re.I))):
            place = folder(f" {left}"[at.end():])
            if place:
                args["where"], left = place, f" {left}"[:at.start()].strip()
                break
    if order := _ORDER.search(left):
        args["order"], left = order["order"].lower(), left[:order.start()] + left[order.end():]
    left = _MADE.sub("", left)
    words = re.findall(r"[^\s,]+", left)
    at = next((i for i, w in enumerate(words) if kind_meant(w) is not None), None)
    noun = words.pop(at) if at is not None else ""
    if noun and kind_meant(noun):
        args["kind"] = noun.lower()
    name = " ".join(_FILLER.sub(" ", " ".join(words)).split()).strip(" \"'“”")
    if name:
        args["name"] = name
    a_file = noun.lower().rstrip("s") in ("file", "folder", "directory", "directorie", "document", "spreadsheet") or (kind_meant(noun) or "").startswith(".")
    theirs = bool(re.match(r"(?:my|the|our)\b", (hit["rest"] or hit["lost"]), re.I)) or hit["all"]
    if re.match(r"(?:which|what|list|show|get)\b", asked, re.I) and not (noun and set(args) & {"contains", "when", "order"} and not (name and re.match(r"wh", asked, re.I))):
        return None
    sure = args.get("where") and (noun or through) or a_file and (theirs or set(args) - {"name", "kind"}) or _LOST.match(asked) and name
    if not sure or not (set(args) - {"where"}):
        return None
    return _mk("FIND_FILES", args, 0.92, matched_by="parser.find_file", entities=dict(args))
