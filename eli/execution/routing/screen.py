"""The screen, the pointer and the keyboard: what is on the screen and where, moves, clicks and scrolling, typing, and the browser's tabs.
A question about the screen is one only a look at it answers ("what does the error on my screen say"); "so you can see my screen?" asks what
ELI can do, and is talk."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_THE_SCREEN = r"(?:(?:the|my|this|our)\s+)(?:\w+\s+)?(?:screen|display|monitor|desktop)"
_READS_IT = re.compile(rf"^(?:read|analy[sz]e|describe|interpret|examine|check|explain|summari[sz]e|scan|study|look\s+at|have\s+a\s+look\s+at|tell\s+me\s+about|see)\s+"
                       rf"(?:(?:out|exactly|all|everything|what(?:'?s|\s+is))\s+)*(?:(?:on|of)\s+)?{_THE_SCREEN}\b(?!\s*(?:shots?|time|saver|size|resolution|brightness|settings))|^screen\s*(?:read|analy[sz]e|ocr)\b"
                       r"|^(?:take|grab|capture)\s+(?:a\s+)?screen\s*shot\s*(?:,|and|then)+\s+(?:then\s+)?(?:tell|describe|explain|read|analy[sz]e|summari[sz]e|see|say|check)\b", re.I)
_ON_IT = re.compile(rf"\bon\s+(?:{_THE_SCREEN}|screen)\b(?!\s*(?:shots?|time|saver|labell?ed|named|called|marked))|\b{_THE_SCREEN}\s+(?:say|show|shows|says|saying|showing|displaying)\b", re.I)
_ASKS = re.compile(r"^(?:what|which|who|whose|where|when|why|how|is|are|does|do|did|has|have|can|could|would|see|show|tell|give|read|explain|summari[sz]e|describe|analy[sz]e|translate|count|list|check|answer|solve|help|name|exactly)\b", re.I)
_WHAT_IS_SEEN = re.compile(r"^(?:what\s+(?:do|can)\s+you\s+see(?:\s+(?:here|now|there|right\s+now))?|can\s+you\s+see\s+(?:this|that|it|my\s+screen|the\s+screen|what\s+i.*)|do\s+you\s+see\s+(?:this|that|my\s+screen|the\s+screen|what\s+i.*)"
                           r"|(?:see|look\s+at)\s+(?:this|what\s+i(?:'?m|\s+am)?\s*(?:see|seeing|looking\s+at|doing)|my\s+screen)|what\s+am\s+i\s+looking\s+at|what'?s\s+this\s+on\s+my\s+screen)[\s.!?]*$", re.I)
_CAN_IT_SEE = re.compile(r"\b(?:just\s+(?:confirming|checking|making\s+sure)|(?<!can\s)you\s+can\s+(?:actually\s+|really\s+)?(?:see|read|view)\b|(?:are|so)\s+you\s+saying|you\s+(?:are|can)\s+able\s+to\s+see)\b", re.I)

_FINDS_ON_IT = re.compile(r"^(?:(?:find|locate|highlight|point\s+(?:to|out)|show\s+me|look\s+for)|where(?:'?s|\s+is|\s+are))\s+(?:the\s+)?(?P<what>.+?)\s+(?:on|in)\s+(?:(?:the|my|this)\s+)?(?:screen|page|window)[\s.!?]*$"
                          r"|^(?:find|locate|highlight|show\s+me|point\s+(?:to|out)|where(?:'?s|\s+is))\s+(?:the\s+)?(?:(?:words?|text|button|link|label|icon|field)\s+(?P<named>\S.{0,40}?)|(?P<control>\S.{0,40}?)\s+(?:button|link|icon|field|label|tab|menu))[\s.!?]*$", re.I)

_KEPT_ON_THE_DESKTOP = re.compile(r"\b(?:files?|folders?|director(?:y|ies)|documents?|docs?|pdfs?|spreadsheets?)\b(?:\s+[\w.&'-]+){0,5}?\s+(?:on|in|from)\s+(?:(?:the|my|our)\s+)?desktop\b", re.I)

_POINTER = r"(?:mouse(?:\s+(?:pointer|cursor))?|cursor|pointer)"
_WAY_ROUND = r"(?P<way>left|right|up|down)(?:wards?)?"
_HOW_FAR = r"(?:\s+(?:by\s+)?(?P<far>\d+)(?:\s*(?:pixels?|px|lines?|times|steps?|notches))?|\s+(?:a\s+)?(?:bit|little|lot|touch|more|further))*"
_MOVES = re.compile(rf"^(?:move|nudge|shift|push|put|drag|bring)\s+(?:the\s+|my\s+)?{_POINTER}\s+(?:(?:to\s+the\s+)?{_WAY_ROUND}{_HOW_FAR}|to\s+(?:position\s+)?(?P<x>\d+)(?:\s*[,x]\s*|\s+)(?P<y>\d+))[\s.!]*$"
                    rf"|^{_POINTER}\s+(?P<bare>left|right|up|down)(?:\s+(?P<bare_far>\d+))?[\s.!]*$", re.I)
_SCROLLS = re.compile(rf"^(?:keep\s+)?(?:scroll(?:ing)?|page)\s+(?:the\s+(?:page|screen|window)\s+)?{_WAY_ROUND}{_HOW_FAR}[\s.!]*$", re.I)
_CLICKS = re.compile(r"^(?P<how>(?:gaze|eye|left|right|double)[\s-]?)?(?:click|tap)(?:\s+(?:the\s+)?mouse)?(?P<there>\s+(?:where\s+i(?:'?m|\s+am)\s+looking|what\s+i(?:'?m|\s+am)\s+looking\s+at))?[\s.!]*$", re.I)
_ON_THAT = re.compile(r"^(?P<does>open|click|tap|double[\s-]?click)\s+(?:on\s+)?(?:it|that|this|here|there)[\s.!]*$", re.I)
_TYPES = re.compile(r"^type(?:\s+(?:in|out))?[\s:]+(?P<words>\S.*?)(?:\s+(?:in|into)\s+(?:(?:the|this|that|my)\s+)?(?:(?:open|current|active|focused)\s+)"
                    r"(?:window|app|document|box|field|page|tab|file)[\s.!]*)?$", re.I | re.S)
_TO_CLIPBOARD = re.compile(r"^(?:copy|put)\s+(?P<text>\S.*?)\s+(?:to|into|on|onto|in)\s+(?:the\s+|my\s+)?clip\s?board[\s.!]*$|^set\s+(?:the\s+|my\s+)?clip\s?board\s+to\s+(?P<set>\S.*?)[\s.!]*$", re.I | re.S)
_WHAT_WAS_SAID = re.compile(r"^(?:it|that|this|your\s+(?:last\s+)?(?:reply|answer|message)|what\s+you\s+(?:just\s+)?said)$", re.I)
_TAB = r"(?:(?:the|this|a|my|current|browser|last)\s+)*tabs?"
_TABS = tuple((re.compile(rf"^{said}[\s.!]*$", re.I), key) for said, key in (
    (rf"(?:(?:go|switch|move|change)\s+(?:to\s+)?)?(?:the\s+)?next\s+(?:browser\s+)?tab|(?:switch|change)\s+{_TAB}", "ctrl+tab"),
    (r"(?:(?:go|switch|move)\s+(?:back\s+)?(?:to\s+)?)?(?:the\s+)?(?:previous|prev|last)\s+(?:browser\s+)?tab|go\s+back\s+(?:a|one)\s+tab|back\s+(?:a|one)\s+tab", "ctrl+shift+tab"),
    (r"(?:re-?open|restore|bring\s+back)\s+(?:the\s+)?(?:(?:last|closed|previous)\s+)*tab(?:\s+i\s+(?:just\s+)?closed)?", "cmdorctrl+shift+t"),
    (rf"(?:close|exit|kill|shut)\s+{_TAB}", "cmdorctrl+w"),
    (r"(?:(?:open|start|make|give\s+me)\s+)?(?:a\s+|another\s+)?(?:new\s+|blank\s+)(?:browser\s+)?tab|open\s+(?:a\s+|another\s+)?tab", "cmdorctrl+t")))


def _gaze_is_on() -> bool:
    from eli.perception.gaze_engine import is_gaze_running
    return bool(is_gaze_running())


def _pointer(told: str) -> Optional[Dict[str, Any]]:
    from eli.execution.routing.command_parser import in_digits
    said = in_digits(told)
    if moved := _MOVES.match(said):
        if moved.group("x"):
            args = {"action": "move", "x": int(moved.group("x")), "y": int(moved.group("y"))}
        else:
            far = moved.group("far") or moved.group("bare_far")
            args = {"action": "move", "direction": (moved.group("way") or moved.group("bare")).lower(), **({"amount": int(far)} if far else {})}
        return _mk("MOUSE_CONTROL", args, 0.95, matched_by="parser.pointer", entities=args)
    if scrolled := _SCROLLS.match(said):
        args = {"action": "scroll", "direction": scrolled.group("way").lower(), **({"amount": int(scrolled.group("far"))} if scrolled.group("far") else {})}
        return _mk("MOUSE_CONTROL", args, 0.93, matched_by="parser.pointer", entities=args)
    clicked, that = _CLICKS.match(told), _ON_THAT.match(told)
    if clicked:
        how = str(clicked.group("how") or "").lower()
        return _mk("GAZE_CLICK", {"button": "right" if how.startswith("right") else "left", **({"double": True} if how.startswith("double") else {})}, 0.95, matched_by="parser.gaze_click")
    if that and _gaze_is_on():
        return _mk("GAZE_CLICK", {"button": "left", **({"double": True} if that.group("does").lower()[0] in "od" else {})}, 0.95, matched_by="parser.gaze_click")
    return None


def on_the_screen(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that asks what the screen shows or where something is on it, or works the pointer, the keyboard or the
    browser's tabs; None for any other."""
    from eli.execution.routing.command_parser import _instruction
    from eli.runtime.command_splitter import _LEAD, sentences
    whole = " ".join(str(text or "").split())
    told = _instruction(whole)
    if told and len(told.split()) <= 12:
        if worked := _pointer(told):
            return worked
        if pressed := next((key for said, key in _TABS if said.match(told)), None):
            return _mk("KEYBOARD", {"key": pressed}, 0.93, matched_by="parser.tab", entities={"key": pressed})
    if typed := _TYPES.match(told or ""):
        words = typed.group("words").strip()
        return _mk("KEYBOARD", {"type": words}, 0.95, matched_by="parser.type", entities={"text": words})
    if copied := _TO_CLIPBOARD.match(told or ""):
        words = str(copied.group("text") or copied.group("set")).strip(" \"'")
        return _mk("SET_CLIPBOARD", {"referent": "last_reply"} if _WHAT_WAS_SAID.match(words) else {"text": words}, 0.94, matched_by="parser.to_clipboard", entities={"text": words})
    if _CAN_IT_SEE.search(whole) or _KEPT_ON_THE_DESKTOP.search(whole):
        return None
    for sentence in sentences(whole) or [whole]:
        asked = _LEAD.sub("", sentence, count=1).strip()
        instructed = _instruction(sentence)
        for said in dict.fromkeys(filter(None, (instructed, asked))):
            if sought := _FINDS_ON_IT.match(said):
                what = str(sought.group("what") or sought.group("named") or sought.group("control")).strip(" \"'")
                what = re.sub(r"^(?:words?|text|label)\s+", "", what, flags=re.I)
                return _mk("SCREEN_LOCATE", {"query": what}, 0.93, matched_by="parser.locate", entities={"query": what})
            if _WHAT_IS_SEEN.match(said) or _READS_IT.match(said) or _ON_IT.search(said) and _ASKS.match(said):
                return _mk("SCREEN_READ_ANALYZE", {"text": whole}, 0.93, matched_by="parser.read_screen", meta_extra={"spoken_as_remark": True})
    return None
