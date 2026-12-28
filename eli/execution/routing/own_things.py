"""What ELI has and can be told to do with it: "end the pomodoro", "is gaze tracking on", "show me my notes", "remove the weather plugin",
"find a note about the plumber". Each action says in its catalogue entry which things it turns on or off, lists, looks through, adds or
removes (`ways`); how people say each of those is the same for every thing, and is read here."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from eli.execution.routing._helpers import _mk

_ITS = r"(?:(?:the|my|your|our|a|an|any|some|all|every|this|that|of|current|eli'?s|new)\s+)*"
_HELD = r"(?:(?:the|my|your|our|any|some|all(?:\s+of)?|every|current|latest|eli'?s|available|real|actual|own|full|whole|entire|complete)\s+)*"
_SHOW = r"(?:list|show|read|see|display|print|give|tell|check|get|view|pull\s+up)(?:\s+(?:me|us|out|up|over|through|about|on))*"
_LAST = r"(?:\s+(?:mode|session|please|now|for\s+me|right\s+now|again|back|list|today))*[\s.!?]*$"
_WHAT_IS = r"(?:what(?:'?s|\s+is|\s+are)|whats)"

# How each way is said, {t} standing for the thing. A way not named here is its own verb ("calibrate gaze").
_WAYS: Dict[str, Tuple[str, ...]] = {
    "on": (rf"(?:start|begin|enable|activate|resume|kick\s+off|fire\s+up|(?:turn|switch|put)\s+on)\s+{_ITS}{{t}}", rf"(?:turn|switch|put)\s+{_ITS}{{t}}\s+(?:back\s+)?on",
           r"{t}\s+(?:on|start)"),
    "off": (rf"(?:stop|end|cancel|disable|deactivate|finish|quit|kill|leave|exit|(?:turn|switch|shut)\s+(?:off|down))\s+{_ITS}{{t}}",
            rf"(?:turn|switch|shut)\s+{_ITS}{{t}}\s+(?:off|down)", r"{t}\s+(?:off|stop)"),
    "state": (rf"(?:(?:{_WHAT_IS}|{_SHOW})\s+)?{_ITS}{{t}}\s+(?:status|state|results?|output|progress)", rf"{_SHOW}\s+{_ITS}{{t}}", rf"how(?:'?s|\s+is|\s+are)\s+{_ITS}{{t}}(?:\s+(?:going|doing|coming\s+along|looking|getting\s+on))?",
              rf"(?:is|are)\s+{_ITS}{{t}}\s+(?:(?:still|currently|even|already)\s+)?(?:on|off|running|working|active|enabled|disabled|set|locked|going|done|finished|ready|complete|hot|busy|full|overheating)",
              rf"{_WHAT_IS}\s+{_ITS}{{t}}\s+(?:doing|up\s+to)",
              rf"(?:(?:{_WHAT_IS}|{_SHOW}|where(?:'?s|\s+is|\s+are))\s+)?{_ITS}(?:status|state|temperature|temp|load|usage|results?|output)(?:\s+(?:readings?|figures?|levels?))?\s+(?:of|for|from)\s+{_ITS}{{t}}", rf"how\s+(?:long|much(?:\s+time)?)\s+is\s+left\s+(?:on|in|of)\s+{_ITS}{{t}}", r"{t}"),
    "list": (rf"{_SHOW}\s+{_HELD}{{t}}(?:\s+(?:i|you|we)(?:'ve|\s+have)(?:\s+got)?)?", rf"(?:{_WHAT_IS}|which(?:\s+are)?)\s+{_HELD}{{t}}",
             rf"(?:{_SHOW}\s+)?(?:what|which)\s+{{t}}\s+(?:i|you|we)(?:'ve|\s+have)?\s+\w+(?:\s+(?:so\s+far|lately|yet|up))?",
             r"(?:what|which)\s+{t}\s+(?:(?:do|did|have|can)\s+(?:i|you|we)\s+(?:have|got|use|run|get|made|saved?|see|noticed|take)(?:\s+(?:got|installed|saved|running|available|on\s+you))?"
             r"|(?:are|is)\s+(?:there|available|installed|running|scheduled|pending|queued|saved|enabled))",
             r"(?:do\s+(?:i|you|we)\s+have|have\s+(?:i|you|we)\s+(?:got|noticed|spotted|seen|found|picked\s+up|learned)|are\s+there)\s+(?:any\s+)?{t}(?:\s+(?:on\s+record|saved|yet|running))?", r"(?:(?:the|my|all|any|current|latest)\s+)*{as_it_is}"),
    "find": (rf"(?:(?:find|search|show|list|read)(?:\s+(?:me|for|through|in))*|look\s+(?:through|in|for|up)|is\s+there|are\s+there|do\s+(?:i|you|we)\s+have)\s+{_ITS}{{t}}\s+"
             r"(?:for|about|on|with|mentioning|regarding|that\s+(?:mentions?|says?))\s+(?P<name>\S.*?)",),
    "add": (rf"(?:add|install|get|download|fetch|set\s*up|connect|create|make)\s+(?:me\s+)?{_ITS}{{t}}",),
    "remove": (rf"(?:remove|uninstall|delete|drop|erase|clear|reset|wipe|discard|cancel|release|get\s+rid\s+of|take\s+off)\s+{_ITS}{{t}}",),
    "change": (rf"(?:change|move|push|shift|switch|set|make|reschedule|put\s+back|turn)\s+{_ITS}{{t}}\s+(?:back\s+)?(?:to|until|till|for|as)\s+(?P<to>\S.*?)",),
    "use": (rf"(?:use|try|switch\s+to|change\s+to|go\s+with|speak\s+(?:in|with)|talk\s+(?:in|with))\s+{_ITS}{{t}}",),
    "holds": (rf"{_WHAT_IS}\s+(?:in|on|inside)\s+{_ITS}{{t}}", rf"{_SHOW}\s+{_WHAT_IS}\s+(?:in|on)\s+{_ITS}{{t}}"),
    "notify": (rf"(?:let\s+me\s+know|tell\s+me|ping\s+me|notify\s+me|alert\s+me|message\s+me)\s+(?:when|once|as\s+soon\s+as)\s+{_ITS}{{t}}(?:'?s|\s+is|\s+has)?\s+\w+",),
    "check": (rf"(?:check|test|diagnose|debug|troubleshoot)(?:\s+(?:why|what'?s\s+wrong\s+with))?\s+{_ITS}{{t}}(?:\s+is(?:n'?t)?\s+\w+)?", r"{t}\s+(?:doctor|diagnostics?|check|test|health)",
              rf"(?:why\s+(?:is|are|isn'?t|aren'?t)\s+)?{_ITS}{{t}}\s+(?:(?:is|are)\s+)?(?:not\s+working|isn'?t\s+working|aren'?t\s+working|won'?t\s+\w+|broken|failing|down)"),
}
_HEATED = re.compile(r"\s+(?:(?:the|in\s+the)\s+(?:fuck|hell|heck)|on\s+earth)\b|\b(?:fucking|bloody|damn|goddamn)\s+", re.I)   # "where the hell are my results"
_ASKED = frozenset(("state", "list", "find", "check", "holds"))
_BY_A_DASH = re.compile(r"\s+(?:—|–|-{1,2})\s+")
_IN_THE_NAME = {"{rest}": r"(?P<name>\S.*?)", "{name}": r"(?P<name>[\w#'][\w.@/'#-]*(?:\s+[\w.@/'-]+){0,3}?)", "{number}": r"(?:#\s*|no\.?\s*|number\s+)?(?P<number>\d{1,6})"}


def _pattern(thing: str, as_it_is: bool = False) -> str:
    """A thing as it may be said: singular or plural unless `as_it_is`, its words joined by a space or a hyphen, with the name or number in it."""
    words = r"[\s-]*".join(_IN_THE_NAME.get(w) or re.escape(w) for w in thing.split()) if "{number}" in thing else r"[\s-]+".join(_IN_THE_NAME.get(w) or re.escape(w) for w in thing.split())
    if as_it_is:
        return words
    return re.sub(r"s$", "s?", words) if thing.endswith("s") else words if thing.endswith("}") else words + "s?"


def _plain(thing: str) -> str:
    return re.sub(r"[\s-]+", " ", thing.strip().lower()).rstrip("s")


@lru_cache(maxsize=1)
def _forms() -> List[Tuple[bool, "re.Pattern", Dict[str, Tuple[str, Dict[str, Any]]]]]:
    """[(whether a question says it too, the form, {the thing said: (its action, the arguments)})] for every way declared."""
    from eli.execution.effectors import registry
    held: Dict[str, Dict[str, Tuple[str, Dict[str, Any]]]] = {}
    for action, ways in registry.facet_values("ways").items():
        for said, args in ways.items():
            way, _, thing = said.partition(" ")
            held.setdefault(way, {})[thing] = (action, dict(args))
    out = []
    for way, things in sorted(held.items(), key=lambda w: w[0] == "state"):   # "show my notes" lists them before it asks how they are
        plain = {t: v for t, v in things.items() if "{" not in t}
        longest = sorted(plain, key=len, reverse=True)
        groups = [("|".join(map(_pattern, longest)), "|".join(_pattern(t, True) for t in longest), {_plain(t): v for t, v in plain.items()})] if plain else []
        groups += [(_pattern(t), _pattern(t, True), {"": v}) for t, v in things.items() if "{" in t]
        for said_as, as_it_is, to in groups:
            for form in _WAYS.get(way) or (rf"{way}\s+{_ITS}{{t}}",):
                form = form.replace("{t}", f"(?P<thing>{said_as})").replace("{as_it_is}", f"(?P<thing>{as_it_is})")
                out.append((way in _ASKED, re.compile("^(?:" + form + ")" + _LAST, re.I), to))
    return out


def own_thing(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that tells ELI to do something with a thing it has, or asks about one; None for any other."""
    from eli.execution.routing.command_parser import _instruction
    from eli.runtime.command_splitter import _LEAD
    asked = _HEATED.sub("", " ".join(str(text or "").replace("’", "'").split()))
    if not asked or len(asked.split()) > 16:
        return None
    told = _instruction(asked)
    asked = _LEAD.sub("", asked, count=1).strip()
    for question, form, things in _forms():
        for said in dict.fromkeys((told, asked, *_BY_A_DASH.split(asked)[1:]) if question else (told,)):
            found = form.match(said) if said else None
            if not found:
                continue
            action, args = things.get("" if "" in things else _plain(found.group("thing"))) or ("", {})
            if not action:
                continue
            parts = found.groupdict()
            name = str(parts.get("name") or "").strip(" \"'.,!?")
            values = {"{name}": name, "{to}": str(parts.get("to") or "").strip(" \"'.,!?"), "{said}": asked, "{number}": parts.get("number")}
            given = {k: values.get(v, v) if isinstance(v, str) else v for k, v in args.items()}
            return _mk(action, {k: v for k, v in given.items() if v not in (None, "")}, 0.95, matched_by="parser.own_thing", entities={"said": found.group("thing")},
                       meta_extra={"spoken_as_remark": True})
    return None


_DEVICE = r"(?:lights?|lamps?|bulbs?|thermostat|heating|heaters?|radiators?|plugs?|sockets?|outlets?|fans?|blinds|curtains|shades|dimmer)"
_HOME = re.compile(rf"^(?:(?:turn|switch|toggle|dim|brighten|set|open|close|raise|lower|shut)\s+(?:(?!\band\b)[^.?!,]){{0,40}}?\b{_DEVICE}\b.*|(?:smart\s+home|home\s+automation)\s+(?P<command>.+))$", re.I)
_HEARD_ON = re.compile(r"\b(?:head\s?phones?|headset|ear\s?buds?|earphones?|buds|air\s?pods|speakers?|sound\s?bar|bluetooth|smart\s*watch|earpiece|dongle)\b", re.I)
_SOUND_TO = re.compile(r"^(?:play|route|send|switch|output|put|move|change)\s+(?:the\s+)?(?P<what>audio|sound|music|media|playback|it|everything)?\s*(?:through|to|on|onto|via|over|out\s+(?:of|to))\s+"
                       r"(?:my\s+|the\s+)?(?P<device>[a-z0-9][\w '-]*?)[\s.!]*$|^use\s+(?:my\s+|the\s+)?(?P<used>.+?)\s+(?:for|as)\s+(?:the\s+)?(?:audio|sound|output|speaker|playback)[\s.!]*$", re.I)
_JOINS = re.compile(r"^(?P<does>re-?connect|connect|pair|disconnect)\s+(?:(?:to|from|with)\s+)?(?:my\s+|the\s+)?(?P<device>.+?)[\s.!]*$", re.I)
_OVER_BLUETOOTH = re.compile(r"\s*\b(?:over|via|by|using|through|from|on)\s+bluetooth\b", re.I)
_NOT_A_SPEAKER = re.compile(r"\b(?:spotify|youtube|netflix|playlist|song|track|video|album|podcast|radio|wi-?fi|internet|network|vpn|server|hotspot|ethernet|the\s+call)\b", re.I)


def device_told(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that tells a thing in the home what to do ("dim the lights"), or where the sound should come out ("send the
    sound to my headset"); None for any other."""
    from eli.execution.routing.command_parser import _instruction
    told = _instruction(text)
    if not told or len(told.split()) > 16:
        return None
    home = _HOME.match(told)
    if home:
        command = home.group("command") or told
        return _mk("SMART_HOME", {"command": command, "text": command}, 0.94, matched_by="parser.home_device", entities={"command": command})
    if _NOT_A_SPEAKER.search(told):
        return None
    sound, joins = _SOUND_TO.match(told), _JOINS.match(told)
    device, does = "", "use_for_audio"
    if sound:
        device = sound.group("device") or sound.group("used")
        if not sound.group("used") and str(sound.group("what") or "it").lower() in ("it", "everything") and not _HEARD_ON.search(device):
            return None
    elif joins and _HEARD_ON.search(told):
        device, does = _OVER_BLUETOOTH.sub("", joins.group("device")), joins.group("does").lower().replace("-", "").replace("reconnect", "connect")
    if not device or len(device.split()) > 5:
        return None
    return _mk("SMART_HOME", {"device": device.strip(" .!?").lower(), "command": does, "bt": True}, 0.95, matched_by="parser.sound_device", entities={"device": device})
