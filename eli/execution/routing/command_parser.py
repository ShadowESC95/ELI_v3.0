"""
eli/execution/routing/command_parser.py
───────────────────────────────────────
The command language: a sentence read as what it tells ELI to do.

A command has a form: something in front of it (a greeting, "could you", "please"), a verb, what
the verb is about, and what qualifies it ("on spotify", "for five minutes", "at 7am", "again").
The rules of the other readers (reading_order.py) each know one phrasing of one command as a pattern
over its words; this reads the form first, so a request the patterns have not met ("could you
fire up spotify", "set a timer for twenty minutes", "jot down that ...", "close it") is understood
by its parts and carried to the action the catalogue gives those parts.

    read(text)          the Command in a sentence: its verb as the catalogue says it and as it
                        was said, its object, its modifiers by preposition; None when the
                        sentence is not telling ELI to do something
    route_command(...)  a route for the Command's frame, or None for the rules to try; `strict`, the
                        router's first stage, keeps it to frames whose object is an atom (an address,
                        a path, a duration, a time of day, a known site, what the last command was
                        about); the rest read after the rules (route_command_tail)

The vocabulary is ELI's own. The verbs of each frame are the ones the capability catalogue's
activation phrases start with (eli/tools/registry/capabilities_doc.py; the test holds them to
it), with what else is said for them (SAID_FOR: "fire up", "put on", "jot down"); a catalogue
phrase with nothing variable in it ("show my habits") is a literal of the language and names
its action outright. The atoms are the router's own readers: a web address and a path
(routing/_helpers), a known site (app_aliases.WEBSITE_ALIASES), a streaming service
(media_runtime), a time of day (runtime/agenda), the number words of a duration (here). The
frames (FRAMES) say which verb with which kind of object is which action, and how the parts
become the action's arguments, in the shape the executor already takes from the rules. A
pronoun ("close it", "open it again") stands for what the last command was about, which the
engine puts on the turn's facts.

Not read here: a chain ("open spotify then play jazz") is divided first by
runtime/command_splitter and each part arrives alone; a question or a statement is not a
command (command_splitter.instruction says which) and goes on to the rules and the chat; a
shell command, a deletion, or a change to who the user is, is explicit-only and never comes
from a reading of form.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from contextvars import ContextVar
from datetime import datetime
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from eli.core.calculator import IN_WORDS, as_written, worked_out
from eli.execution.routing._helpers import _is_likely_url, _mk, _normalize_url
from eli.system.named_files import folders_by_place
from eli.utils.platform_compat import known_user_dir
from eli.utils.log import get_logger

log = get_logger(__name__)

_UNITS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_NUMBER_WORD = "|".join([*_UNITS, *_TENS, "hundred"])
_SPELLED = re.compile(rf"\b((?:{_NUMBER_WORD})(?:[\s-]+(?:and[\s-]+)?(?:{_NUMBER_WORD}))*)\b", re.I)
_TIME_UNIT = r"(?:hours?|hrs?|minutes?|mins?|seconds?|secs?)"
_FRACTIONS = (
    (re.compile(r"\b(?:an?\s+)?hour\s+and\s+a\s+half\b", re.I), "90 minutes"),
    (re.compile(r"\b(\d+)\s+and\s+a\s+half\s+hours?\b", re.I), lambda m: f"{int(m.group(1)) * 60 + 30} minutes"),
    (re.compile(r"\bhalf\s+an?\s+hour\b", re.I), "30 minutes"),
    (re.compile(r"\b(?:a\s+)?quarter\s+of\s+an?\s+hour\b", re.I), "15 minutes"),
    (re.compile(r"\bhalf\s+a\s+minute\b", re.I), "30 seconds"),
    (re.compile(rf"\ban?\s+({_TIME_UNIT})\b", re.I), lambda m: f"1 {m.group(1)}"),
    (re.compile(rf"\ba\s+couple\s+of\s+({_TIME_UNIT})\b", re.I), lambda m: f"2 {m.group(1)}"),
)


def _spelled_value(words: str) -> int:
    total = 0
    for w in re.split(r"[\s-]+", words.lower()):
        if w in _UNITS:
            total += _UNITS[w]
        elif w in _TENS:
            total += _TENS[w]
        elif w == "hundred":
            total = (total or 1) * 100
    return total


def in_digits(text: str) -> str:
    """The text with its spelled numbers as digits: "twenty five minutes" is "25 minutes", "half an
    hour" is "30 minutes", "an hour and a half" is "90 minutes"."""
    out = re.sub(r"\ba\s+(?=hundred\b)", "", str(text or ""), flags=re.I)
    out = _SPELLED.sub(lambda m: str(_spelled_value(m.group(1))), out)
    for rx, to in _FRACTIONS:
        out = rx.sub(to, out)
    return out


_ORDINAL_WORDS = {w: i + 1 for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth fourteenth fifteenth "
    "sixteenth seventeenth eighteenth nineteenth".split())}
_ORDINAL_WORDS.update({w[:-1] + "ieth": n for w, n in _TENS.items()}, hundredth=100)
_ORDINAL = re.compile(rf"\b(?:({'|'.join(_TENS)})[\s-]+)?({'|'.join(_ORDINAL_WORDS)})\b", re.I)
_ROMAN = {w: i + 1 for i, w in enumerate(
    "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx".split()) if len(w) > 1}   # "I" is a word
_ROMAN_NUMBER = re.compile(rf"\b(?:{'|'.join(_ROMAN)})\b", re.I)


def _ordinal(m: "re.Match[str]") -> str:
    n = _TENS.get((m.group(1) or "").lower(), 0) + _ORDINAL_WORDS[m.group(2).lower()]
    ending = "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{ending}"


def numbers_alike(text: str) -> str:
    """The text with every number written one way, for comparing two names: "The Third World" is "The 3rd World", "Part Two" and
    "Part II" are "Part 2"."""
    return in_digits(_ROMAN_NUMBER.sub(lambda m: str(_ROMAN[m.group(0).lower()]), _ORDINAL.sub(_ordinal, str(text or ""))))


_DURATION = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\b", re.I)
_PER_UNIT = {"h": 3600, "m": 60, "s": 1}


def duration_seconds(text: str) -> Optional[int]:
    """The duration a phrase names, in seconds, every part summed ("1 hour 30 minutes" is 5400;
    the rules took the first part only); None when it names none."""
    total = 0.0
    found = False
    for m in _DURATION.finditer(in_digits(text)):
        total += float(m.group(1)) * _PER_UNIT[m.group(2).lower()[0]]
        found = True
    return int(round(total)) if found and total > 0 else None


def clock_time(text: str) -> Optional[str]:
    """The time of day a phrase names, as HH:MM in 24-hour form ("7am" is 07:00, "half past six" is
    06:30, "7:30pm" is 19:30), from the agenda's reader (runtime/agenda.py). An hour said without
    am or pm is taken as said: "6:30" is 06:30. None when none is named."""
    from eli.runtime.agenda import _clock_candidates
    found = _clock_candidates(in_digits(text))
    if not found:
        return None
    _start, _end, hour, minute, ampm = found[0]
    if ampm == "pm" and hour < 12:
        hour += 12
    elif ampm == "am" and hour == 12:
        hour = 0
    return f"{hour:02d}:{minute:02d}"


def alarm_said(words: str) -> Optional[Dict[str, str]]:
    """When an alarm said this way rings: {"time": HH:MM, "day": the words for it when one is named}; None when no time of day
    is named. 7am on friday rang the next morning."""
    from eli.core.when import parse_when
    from eli.runtime.agenda import day_said
    at, day = clock_time(words), day_said(words)
    if at is None:
        return None
    rings = parse_when(words)
    return {"time": datetime.fromtimestamp(rings).strftime("%H:%M") if rings else at, **({"day": day} if day else {})}


@dataclass
class Command:
    verb: str
    said: str
    object: str
    modifiers: Dict[str, str] = field(default_factory=dict)
    text: str = ""
    verbs: Tuple[str, ...] = ()


_ARTICLE = re.compile(r"^(?:the|a|an|some|my|me|us)\s+", re.I)
_PRONOUN = re.compile(r"^(?:it|that|this|them|that one|this one|the same|the same one)$", re.I)
_AGAIN = re.compile(r"\s+(?:again|back up|up again|once more|one more time)$", re.I)
_MEDIA_NOUNS = frozenset(("music", "track", "song", "video", "tune", "playback", "media", "audio", "film",
                          "movie", "episode", "show", "podcast", "stream", "album", "playlist"))
_FILLER = frozenset(("the", "a", "an", "this", "that", "it", "my", "current", "same", "one", "playing", "now",
                     "please", "again"))
_VOLUME_NOUNS = frozenset(("", "volume", "sound", "music", "audio", "level"))
_A_BIT = re.compile(r"\s+(?:a\s+(?:bit|little|touch|notch|tad|lot|bit\s+more|little\s+more)|slightly|somewhat|"
                    r"a\s+little\s+bit|more|less)$", re.I)
_PERCENT = r"(?:%|percent|per\s*cent)"
_BY_PERCENT = re.compile(rf"\b(by|to)\s+(\d{{1,3}})\s*{_PERCENT}?$", re.I)
_SAYS_NOTE = re.compile(r"\bnotes?\b", re.I)
_NOTE_LEAD = re.compile(r"^(?:that\s+|saying\s+|saying\s+that\s+|of\s+|this:?\s+|:\s*)", re.I)
_NOTE_CALLED = re.compile(r"^(?:called|named|titled)\s+(?P<title>[\"“'][^\"”']+[\"”']|\S.*?)(?:(?:\s*:\s*|\s+(?:saying|that\s+says|with|containing)\s+(?:that\s+|the\s+(?:text|words?)\s+)?)(?P<words>\S.*))?$", re.I | re.S)
_PICTURE = re.compile(r"^(?:picture|pic|photo|image|snapshot)$", re.I)
_SCREEN = re.compile(r"^(?:screenshot|screen\s*shot|screen\s*grab|screen\s*capture|capture\s+of\s+(?:the|my)\s+screen|"
                     r"screen)$", re.I)
_SCREEN_OF = re.compile(r"^(?:the|my)\s+(?:screen|desktop|display)$|^(?:this|it|everything)$", re.I)
_PART_OF_IT = re.compile(r"^(?:(?:the|an?|this|that|my|selected|one)\s+)*(?:(?:left|right|top|bottom|upper|lower)\s+)*(?:area|region|selection|part|bit|corner|section|half|side)\b", re.I)
_BROWSER = re.compile(r"^(?:(?:(?:web|internet|network)\s+)?browser|web|internet)$", re.I)
_ADDRESS_SAID = re.compile(r"^(?:url|address|link|web\s*page|page|file|document)\s+(?=\S+\.\S)", re.I)
_IDE = re.compile(r"^(?:ide|(?:code\s+)?editor|built[- ]in\s+ide|eli\s+ide|internal\s+ide|ide\s+tab)$", re.I)


def _bare(phrase: str) -> str:
    """A phrase without its filler: "the current song" is "song", "it" is ""."""
    return " ".join(w for w in str(phrase or "").lower().split() if w not in _FILLER)


def _last_command() -> Dict[str, Any]:
    """What the turn's facts say this conversation's last command was (the engine puts it there)."""
    from eli.kernel.request_context import turn_facts_var
    last = (turn_facts_var.get() or {}).get("last_command") or {}
    return last if isinstance(last, dict) and last.get("action") else {}


def what_was_played(query: str) -> str:
    """A play's query with a pronoun for what was last asked to play ("play it on youtube", "no,
    play that one again"): that query, or "" when nothing was. Any other query as it is."""
    said = str(query or "").strip()
    if not _PRONOUN.match(_AGAIN.sub("", said).strip()):
        return said
    last = _last_command()
    return str(((last.get("args") or {}).get("query")) or "").strip() if "PLAY" in str(last.get("action") or "") else ""


def last_object() -> str:
    """What the last command was about: what the executor resolved its target to (`acted_on`: the
    folder it found, the app it opened), else the app, address, path or query in its arguments."""
    last = _last_command()
    for args in (last.get("acted_on") or {}, last.get("args") or {}):
        for key in ("name", "target", "url", "path", "query"):
            value = args.get(key)
            if isinstance(value, str) and value.strip() and not _PRONOUN.match(value.strip()):
                return value.strip()
    return ""


_POINTS_AT_A_PLACE = re.compile(
    r"^(?:(?:what|everything|all)\s+(?:is\s+)?(?:in\s+)?)?(?:the\s+contents?\s+of\s+)?"
    r"(?:it|that|this|there|(?:that|this|the|those|these)\s+(?:same\s+)?(?:folder|directory|dir|file|files|document|place))"
    r"(?:\s+(?:contains?|has|holds|has\s+in\s+it|again))?$", re.I)


def place_referred_to(phrase: str) -> Optional[str]:
    """The place a phrase points back at ("it", "that folder", "what that folder contains"): the
    path the last command acted on, when it names one that exists. "" when the phrase points back
    and there is nothing it can mean (a path is never made of the word "it"); None when the phrase
    is not a pointer."""
    said = re.sub(r"\s+", " ", str(phrase or "").strip().strip(".,;:!?")).strip()
    if not _POINTS_AT_A_PLACE.match(said):
        return None
    was = last_object()
    if not was:
        return ""
    import os
    for candidate in (was, known_user_dir(was.lower()) or ""):
        if candidate and os.path.exists(os.path.expanduser(candidate)):
            return os.path.abspath(os.path.expanduser(candidate))
    return ""


SAID_FOR: Dict[str, Tuple[str, ...]] = {
    "open": ("open", "launch", "start", "run", "fire up", "bring up", "pull up", "boot up", "start up", "open up",
             "go to", "browse", "browse to", "navigate to", "visit"),
    "close": ("close", "quit", "exit", "kill", "shut", "shut down", "close down", "terminate"),
    "focus": ("focus", "focus on", "switch to", "jump to", "go over to"),
    "maximise": ("maximise", "maximize", "fullscreen", "full screen", "make fullscreen"),
    "minimise": ("minimise", "minimize", "hide"),
    "play": ("play", "put on", "stick on", "throw on", "queue up", "start playing"),
    "pause": ("pause", "hold"),
    "stop": ("stop", "stop playing", "end"),
    "next": ("next", "skip", "skip to the next", "go to the next", "move on to the next", "jump to the next"),
    "previous": ("previous", "go back", "back", "go back to the previous", "go back to the last", "replay the last",
                 "rewind to the previous", "back to the previous"),
    "search": ("search", "search for", "search the web for", "google", "look up", "look for", "find", "find me",
               "web search", "web search for", "search online for", "find out", "learn about", "read up on", "read about",
               *(f"{look} {where} for" for look in ("look", "check") for where in ("online", "on the web", "on the internet", "the web", "the internet"))),
    "screenshot": ("take", "grab", "capture", "snap", "get", "make", "screenshot"),
    "note": ("write", "jot down", "note down", "write down", "take down", "note", "make a note", "take a note",
             "write a note", "add a note", "save a note", "create a note", "note that", "new note", "a new note", "make note", "take notes",
             "write note", "add note", "create note", "take note", "save note"),
    "set": ("set", "create", "start", "make", "set up", "give me"),
    "wake": ("wake me", "wake me up", "get me up"),
    "turn up": ("turn up", "raise", "increase", "crank up", "bump up", "turn the volume up"),
    "turn down": ("turn down", "lower", "decrease", "turn the volume down"),
    "describe": ("describe", "describe the picture", "describe the image", "describe the photo"),
    "save": ("save", "export", "put"),
    "undo": ("undo", "revert", "roll back", "take back", "reverse"),
    "enroll": ("enroll", "enrol"),
    "say": ("say", "speak", "read aloud", "tts"),
    "compare": ("compare", "diff"),
    "ocr": ("ocr", "read the text in", "read the text from", "read the text on", "read the words in",
            "extract the text from", "get the text from", "pull the text out of", "pull the text from"),
    "click": ("click", "click on", "tap", "tap on", "press", "press on", "left click", "left-click", "right click",
              "right-click", "middle click", "double click", "double-click", "double tap"),
    "key": ("press", "hit", "press down", "push"),
    "draw": ("draw", "draw up", "draw me", "sketch", "make", "create", "generate", "build", "produce", "show me",
             "diagram", "graph", "chart", "plot", "visualise", "visualize", "map out"),
    "list": ("list", "list out"),
    "audit": ("audit", "inventory", "take an inventory of", "do a file audit of", "do a file audit on",
              "run a file audit on", "run a file audit of", "count the files in", "count the files under"),
}

EXPLICIT_ONLY: Dict[str, Tuple[str, ...]] = {
    "delete": ("delete", "remove", "erase", "wipe", "trash", "get rid of", "rm"),
    "copy": ("copy",),
    "move": ("move",),
    "rename": ("rename",),
    "install": ("install", "uninstall", "reinstall"),
    "shell": ("sudo", "execute", "cd", "mkdir", "chmod", "chown"),
    "power": ("shut down", "shutdown", "power off", "power down", "reboot", "restart", "log out", "log off",
              "sign out", "turn off", "switch off"),
}
_THE_MACHINE = re.compile(r"^(?:computer|pc|laptop|machine|system|workstation)(?:\s+(?:now|please))*$", re.I)
_POWER_ALONE = frozenset(("shut down", "shutdown", "power off", "power down", "reboot", "restart", "log out",
                          "log off", "sign out"))
_WHEN_ONLY = re.compile(r"^(?:(?:right\s+)?now|please|immediately)(?:\s+(?:(?:right\s+)?now|please|immediately))*$", re.I)


@dataclass(frozen=True)
class Frame:
    name: str
    verb: str
    action: str
    kind: str
    modifiers: Tuple[str, ...] = ()
    strict: bool = False
    confidence: float = 0.9


FRAMES: Tuple[Frame, ...] = (
    Frame("timer", "set", "SET_TIMER", "duration", ("for",), strict=True, confidence=0.95),
    Frame("alarm", "set", "SET_ALARM", "clock", ("for", "at"), strict=True, confidence=0.95),
    Frame("wake", "wake", "SET_ALARM", "clock", ("at", "for"), strict=True, confidence=0.95),
    Frame("screenshot", "screenshot", "SCREENSHOT", "screen", ("of",), strict=True, confidence=0.95),
    Frame("open_url", "open", "OPEN_URL", "url", ("in",), strict=True, confidence=0.95),
    Frame("open_place", "open", "OPEN_FILE_SYSTEM", "place", ("in",), strict=True, confidence=0.95),
    Frame("open_browser", "open", "OPEN_BROWSER", "browser", (), strict=True, confidence=0.95),
    Frame("open_ide", "open", "OPEN_IDE", "ide", (), strict=True, confidence=0.95),
    Frame("open_app", "open", "OPEN_APP", "app", ("in",), confidence=0.9),
    Frame("close_app", "close", "CLOSE_APP", "window"),
    Frame("focus_app", "focus", "FOCUS_APP", "window"),
    Frame("maximise_app", "maximise", "MAXIMISE_WINDOW", "window"),
    Frame("minimise_app", "minimise", "MINIMIZE_APP", "window"),
    Frame("search", "search", "WEB_SEARCH", "text", (), confidence=0.88),
    Frame("note", "note", "WRITE_NOTE", "text", (), strict=True, confidence=0.9),
    Frame("describe_image", "describe", "ANALYZE_IMAGE", "image", (), strict=True, confidence=0.93),
    Frame("ocr_image", "ocr", "OCR_IMAGE", "image", (), strict=True, confidence=0.93),
    Frame("compare", "compare", "SHOW_DIFF", "files", (), strict=True, confidence=0.93),
    Frame("save_reply", "save", "DOC_GENERATE", "reply", ("as", "into", "in", "to"), strict=True, confidence=0.93),
    Frame("save_reply_note", "save", "WRITE_NOTE", "reply", ("as", "into", "in", "to"), strict=True, confidence=0.93),
    Frame("undo_goal", "undo", "UNDO", "goal", (), strict=True, confidence=0.95),
    Frame("power", "power", "OPEN_POWER_SETTINGS", "machine", (), strict=True, confidence=0.95),
    Frame("speaker", "enroll", "SPEAKER_ENROLL", "person", (), strict=True, confidence=0.95),
    Frame("say", "say", "SPEAK", "words", (), strict=True, confidence=0.95),
    Frame("key", "key", "KEYBOARD", "key", (), strict=True, confidence=0.95),
    Frame("click", "click", "SCREEN_LOCATE", "control", ("on", "in"), strict=True, confidence=0.94),
    Frame("volume_up", "turn up", "VOLUME", "volume", (), strict=True, confidence=0.9),
    Frame("volume_down", "turn down", "VOLUME", "volume", (), strict=True, confidence=0.9),
    Frame("draw", "draw", "DRAW_GRAPH", "drawing", (), strict=True, confidence=0.93),
    Frame("list_dir", "list", "LIST_DIR", "folder", (), strict=True, confidence=0.93),
    Frame("file_audit", "audit", "FILE_AUDIT", "folder", (), strict=True, confidence=0.93),
)
_DRAWING = re.compile(r"\b(?:graphs?|diagrams?|charts?|flow\s*charts?|plots?|histograms?|mind\s*maps?|"
                      r"state\s+machines?|family\s+trees?|decision\s+trees?)\b", re.I)
_DRAWS_ANYTHING = frozenset(("diagram", "graph", "chart", "plot", "visualise", "visualize", "map out"))
_HEAD_ENDS = re.compile(r"\s+(?:of|for|about|showing|that|which|with|between|from|on|in|to)\b", re.I)

_TIMER_HEAD = re.compile(r"^(?:timer|countdown|count\s*down)\b", re.I)
_ALARM_HEAD = re.compile(r"^(?:alarm|wake[- ]up\s+call)\b", re.I)
_NOT_AN_APP = re.compile(r"^(?:window|this|everything|all|all\s+windows|workspace\b.*|desktop|tab|it|that)$", re.I)
_POINTS_AT_THINGS = frozenset(("each", "every", "those", "these", "that", "this", "all", "them", "it", "again",
                               "more", "last", "previous", "earlier", "findings", "results", "one", "ones", "once"))
_NOT_IN_A_NAME = _POINTS_AT_THINGS | frozenset((
    "and", "or", "but", "so", "then", "tell", "show", "explain", "describe", "say", "report", "what", "why",
    "how", "when", "where", "who", "which", "please", "thanks", "thank", "to", "for", "about", "regarding", "if",
    "whether", "could", "would", "should", "can", "may", "might", "do", "does", "did", "is", "are", "was",
    "were", "the", "on", "in", "into", "onto", "with", "from", "via", "using", "search", "searching", "find",
    "google", "lookup", "command", "commands", "yourself", "both"))
_NOT_A_NAME_FIRST = frozenset((
    "over", "again", "away", "now", "up", "down", "off", "out", "with", "by", "from", "on", "at", "in", "to",
    "through", "that", "this", "it", "them", "me", "us", "as", "for", "into", "around", "ahead", "fresh",
    "afresh", "here", "there"))
_APP_NAME_WORDS = 4
_ON_SCREEN = re.compile(r"\b(?:on|in)\s+(?:the\s+|this\s+|my\s+)?(?:screen|page|window)\b"
                        r"|^(?:the\s+)?(?:word|text|button|label|icon|field)\b", re.I)
_UNFINISHED = re.compile(r"\b(?:by|on|at|to|from|with|for|in|of|and)$", re.I)
_FOLDER = re.compile(r"\b(?:folder|directory|dir)$", re.I)
_FOLDER_CALLED = re.compile(r"^(?:folder|directory)\s+(?!(?:in|on|with|for|of|to|from|manager|explorer|browser|viewer)\b)\S", re.I)
_OPENED_IN = re.compile(r"^(?P<what>\S.*?)\s+(?:with|in|using)\s+(?:the\s+)?(?P<app>\S.*?)(?:\s+app)?$", re.I)
_SCRIPT = re.compile(r"^(?:bash|sh|zsh|python3?|node|perl|ruby)\b|\.(?:sh|py|js|rb|pl|ps1|bat|exe)$", re.I)
_CONTROL = re.compile(r"^(?P<words>.+?)\s+(?:button|link|tab|icon|menu|item|option|check\s*box|box|toggle|switch|field|label)"
                      r"(?:\s+(?P<at>on|in|at)\s+(?P<where>.+))?$", re.I)
_AT_POINT = re.compile(r"^(?:at\s+)?(?P<x>\d+)(?:\s*[,x]\s*|\s+)(?P<y>\d+)$", re.I)
_BUTTON = re.compile(r"^(?:with\s+)?(?:the\s+)?(?P<button>left|right|middle)(?:\s+(?:button|mouse\s+button))?$", re.I)
_AT_THE_POINTER = re.compile(r"^(?:here|there|at\s+(?:the\s+)?(?:cursor|pointer|mouse))$", re.I)
_NAMES_NOTHING = re.compile(r"^(?:it|that|this|them|the\s+same|screen|the\s+screen|mouse|cursor|pointer|at|where)\b", re.I)
_SAYS_WHAT_IS = frozenset(("is", "are", "was", "were", "am", "isn't", "aren't", "wasn't", "weren't"))
_TRANSPORT = frozenset(("play", "pause", "stop", "resume", "next", "previous", "skip", "mute", "unmute"))

KEYS = frozenset((
    "enter", "return", "space", "tab", "escape", "esc", "backspace", "delete", "del", "insert", "ins", "home", "end",
    "pageup", "pagedown", "capslock", "print", "up", "down", "left", "right", "menu",
    *(f"f{n}" for n in range(1, 13)), "ctrl", "alt", "shift", "super", "meta", "command",
    "comma", "period", "dot", "slash", "backslash", "minus", "plus", "equals", "semicolon", "quote",
    "bracketleft", "bracketright", *"abcdefghijklmnopqrstuvwxyz0123456789"))
MODIFIER_KEYS = frozenset(("ctrl", "alt", "shift", "super", "meta", "command"))
_KEY_SAID_AS = {"space bar": "space", "spacebar": "space", "page up": "pageup", "page down": "pagedown",
                "caps lock": "capslock", "print screen": "print", "up arrow": "up", "down arrow": "down",
                "left arrow": "left", "right arrow": "right", "arrow up": "up", "arrow down": "down", "arrow left": "left",
                "arrow right": "right", "control": "ctrl", "cmd": "command", "win": "super", "windows": "super",
                "option": "alt", "page_up": "pageup", "page_down": "pagedown"}
_KEY_NAME = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(_KEY_SAID_AS, key=len, reverse=True))) + r")\b", re.I)


def key_said(obj: str) -> str:
    """The key, or the keys held together, an object names, as press_key takes them ("ctrl+c"); "" when it names none:
    "ctrl c", "control+shift+t", "alt and f4", "the up arrow", "the enter key". Keys held together are modifiers and
    one key: "a b" is two presses. It pressed ctrl alone for "press ctrl+c", and alt alone for "press alt f4"."""
    said = re.sub(r"^(?:the\s+)?", "", str(obj or "").strip(" .!\"'").lower())
    said = re.sub(r"\s+(?:keys?|button)$", "", said)
    said = _KEY_NAME.sub(lambda m: _KEY_SAID_AS[m.group(0).lower()], said)
    keys = [k for k in re.split(r"\s*\+\s*|\s+(?:plus|and|then)\s+|\s+", said) if k]
    if not keys or any(k not in KEYS for k in keys) or any(k not in MODIFIER_KEYS for k in keys[:-1]):
        return ""
    return "+".join(keys)


def names_an_app(obj: str) -> bool:
    """Whether a phrase can be an app's name: a short phrase, starting with a word an app or a
    program can be called, holding no word of a sentence. The one test every rule that opens,
    closes or installs a named app asks."""
    words = str(obj or "").split()
    return (0 < len(words) <= _APP_NAME_WORDS
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._\-+]{0,40}", words[0]) is not None
            and words[0].lower() not in _NOT_A_NAME_FIRST
            and not any(w.lower() in _NOT_IN_A_NAME for w in words))
_NOT_AN_OBJECT = re.compile(r"^(?:with|by|from|on|at|in|to|through|over|again|now|off|out|as|for|into|away|around|"
                            r"ahead|here|there|up|down)\b", re.I)
_ADDRESS_ONLY = frozenset(("go to", "browse to", "navigate to", "visit"))
_IN_A_WINDOW = re.compile(r"^(?:an?\s+|the\s+)?(?:(?:new|private|incognito|separate|different|another|own)\s+)*(?:window|tab|background|foreground)$", re.I)
_SOMEONES = re.compile(r"^(?:my|our|your|his|her|their|the\s+(?:doctor|dentist|shop|office))\b", re.I)
_A_THING_OF_THEIRS = re.compile(r"^(?:the|my|this|that|our|your)\s+", re.I)


def _runs_a_thing(cmd: "Command") -> bool:
    """"run the backup", "start my build": after "run" or "start", a thing said with "the" or "my" is a task or one
    of the user's things, not an app, unless ELI knows an app by that name ("start the calculator", "run the
    terminal"). "open the backup" and "run firefox" are read as before."""
    if cmd.said not in ("run", "start"):
        return False
    return bool(_A_THING_OF_THEIRS.match(cmd.text[len(cmd.said):].strip())) and not _known_by_name(cmd.object)


def _known_by_name(obj: str) -> bool:
    """Whether what is named is an app ELI knows by that name: an alias, or a role any OS's app table has ("settings",
    "sound settings", "terminal"). "go to" opens no other app: "go to sleep", "go to work"."""
    from eli.execution.app_aliases import is_app_name
    return is_app_name(obj)
_LOOK_UP = re.compile(r"^(?:look|google)\s+(it|that|this|them|(?!at\b|for\b|up\b|on\b|in\b)\S.*?)(?:\s+up|(?<=\bit)|(?<=\bthat))(?:\s+(?:online|on\s+the\s+web|for\s+me|again|please))*$", re.I)
_DO_A_SEARCH = re.compile(r"^(?:do|run|make|try)\s+(?:an?|another|one\s+more)\s+(?:\w+\s+)?search(?:\s+(?:for|on|about|and\s+(?:get|find|see|bring|show|give|tell)(?:\s+me)?)\s+(.+)|\s*[.!?]*)$", re.I)
_PHRASAL = re.compile(r"^turn\s+(.+?)\s+(up|down)(?:\s+(.*))?$", re.I)
_ANOTHER_VERB = {"shut": re.compile(r"\bup\b", re.I), "hold": re.compile(r"\b(?:on|up)\b", re.I),
                 "back": re.compile(r"\bup\b", re.I), "end": re.compile(r"\bup\b", re.I)}


_LET_ME_SEE = re.compile(r"^(?:(?:can|could|may)\s+(?:i|we)\s+(?:please\s+|just\s+)?|let\s+me\s+(?:just\s+)?)(?:see|have\s+a\s+look\s+at|take\s+a\s+look\s+at|look\s+at|view)\s+", re.I)
_LET_ME_HAVE = re.compile(r"^(?:can|could|may)\s+(?:i|we)\s+(?:please\s+|just\s+)?have\s+(?=(?:the|my|your|today)\b)", re.I)


def _instruction(text: str) -> str:
    """The instruction in a sentence without what stands in front of it or the courtesy after it;
    "" when the sentence tells ELI nothing to do."""
    from eli.runtime.command_splitter import instruction
    said = instruction(str(text or ""))
    if not said:
        return ""
    from eli.execution.routing.courtesy import without_courtesy
    asked = without_courtesy(said).strip(" .,!;:")
    return _LET_ME_HAVE.sub("give me ", _LET_ME_SEE.sub("show me ", asked, count=1), count=1)


def _verb_forms() -> List[Tuple[str, Tuple[str, ...]]]:
    """(said form, the verbs it may be) longest first, so "search the web for" is read before
    "search"; "start" is open or set, and the frames decide by the object."""
    by_form: Dict[str, List[str]] = {}
    for verb, said in (*SAID_FOR.items(), *EXPLICIT_ONLY.items()):
        for form in said:
            by_form.setdefault(form, []).append(verb)
    return sorted(((form, tuple(verbs)) for form, verbs in by_form.items()), key=lambda f: -len(f[0]))


_FORMS = _verb_forms()


def _split_modifiers(obj: str, preps: Tuple[str, ...]) -> Tuple[str, Dict[str, str]]:
    """The object before its last modifier and the modifiers by preposition: "juicy by x on spotify"
    with ("on",) is ("juicy by x", {"on": "spotify"})."""
    mods: Dict[str, str] = {}
    rest = obj
    for prep in preps:
        m = re.search(rf"\s+{prep}\s+(.+)$", rest, re.I)
        if m and not mods:
            mods[prep] = m.group(1).strip()
            rest = rest[:m.start()].strip()
    if not rest and not mods:
        return "", {}
    return rest, mods


def read(text: str) -> Optional[Command]:
    """The Command a sentence is, or None when it is not one: no verb of the language starts it."""
    said = _instruction(text)
    if not said:
        return None
    low = said.lower()
    looked = _LOOK_UP.match(said) or _DO_A_SEARCH.match(said)
    if looked:
        return Command(verb="search", said="web search" if looked.re is _DO_A_SEARCH else "look up",
                       object=_ARTICLE.sub("", looked.group(1) or ""), text=said, verbs=("search",))
    phrasal = _PHRASAL.match(said)
    if phrasal:
        verb = f"turn {phrasal.group(2).lower()}"
        obj = " ".join(p for p in (phrasal.group(1), phrasal.group(3)) if p)
        return Command(verb=verb, said=f"turn … {phrasal.group(2).lower()}", object=_ARTICLE.sub("", obj), text=said,
                       verbs=(verb,))
    for form, verbs in _FORMS:
        if low == form or low.startswith((form + " ", form + ":")):
            rest = said[len(form):].lstrip(" :").strip()
            powers_off = "power" in verbs and form in _POWER_ALONE and bool(_WHEN_ONLY.match(rest))
            if rest and _NOT_AN_OBJECT.match(rest) and not powers_off and set(verbs) & (
                    {"open", "close", "focus", "play", "set"} | set(EXPLICIT_ONLY) - {"power"}):
                continue
            if form in _ANOTHER_VERB and _ANOTHER_VERB[form].search(rest):
                return None
            obj = _ARTICLE.sub("", rest) if rest else ""
            if "power" in verbs:
                machine = bool(_THE_MACHINE.match(obj)) or (form in _POWER_ALONE and (not obj or bool(_WHEN_ONLY.match(obj))))
                verbs = ("power",) if machine else tuple(v for v in verbs if v != "power")
                if not verbs:
                    continue
            return Command(verb=verbs[0], said=form, object=obj, text=said, verbs=verbs)
    return None


_PROGRAMS = frozenset("""ls cd pwd cat head tail grep find wc date df du free top ps kill chmod chown cp mv rm mkdir rmdir
touch echo which whoami uname uptime hostname ip ifconfig ping curl wget tar zip unzip apt pip pip3 npm git docker podman
systemctl python python3 bash sh env export source less more htop nano vim vi ssh scp rsync nc netstat ss lsblk lsusb lspci
dmesg journalctl lsof strace make cmake gcc g++ cargo go java node ruby pytest ruff mypy sudo""".split())
_TYPED_FOR_THE_SHELL = re.compile(r"^(?:ls\s+-\w|(?:cat|head|tail|find|diff|wc|du|df|stat|tree)\s+(?:[~/.]|-\w)|grep\s+\S|(?:whoami|uptime|hostname|uname|pwd|df|free)$)", re.I)
_IN_SENTENCES = re.compile(r"(?:\s[a-z']+){4}|\b(?:is|was|are|were|should|did|does)\b", re.I)  # "ls /tmp was blocked by the gate" is about it
_RUN_IT = re.compile(r"^(?:run|execute)\b\s*:?\s*(.*)$", re.I | re.S)
_ENDS_THE_SENTENCE = re.compile(r"(?<=[\w\"')])[.!,;?]+$")
_CALLED_A_COMMAND = re.compile(r"^(?:(?:the|this|that)\s+)?(?:(?:shell|terminal)\s+)?(?:(?P<program>[\w.-]+)\s+)?(?:command|cmd)\b\s*:?\s*(?P<rest>.*)$", re.I | re.S)
_ON_WHAT = re.compile(r"^\S+(?:\s+(?:on|to|with|against|for|at|in|from|over))?\s+(?:it|this|that|them|these|those|here|there)$", re.I)


def shell_line(text: str, *, any_program: bool = False) -> str:
    """The line a sentence tells ELI to run, or "": "also run git log | grep fix" is `git log | grep fix`. Read
    before any frame that opens something: the opener took that line for a place, because it held a "/".
    `any_program`: once no other frame took the sentence, any program on this machine may stand first."""
    from eli.execution.effectors.shell import runnable
    from eli.execution.shell_gate import read_line, written_for_the_shell
    from eli.runtime.command_splitter import instruction, up_to_the_next
    from eli.system.portable_app_control import terminal_program
    typed = str(text or "").strip()
    if _TYPED_FOR_THE_SHELL.match(typed) and not _IN_SENTENCES.search(typed):
        return typed
    told = _RUN_IT.match(instruction(typed).strip())
    if not told:
        return ""
    said = told.group(1).strip()
    called = None if said.startswith("`") else _CALLED_A_COMMAND.match(said)
    program = str(called.group("program") or "") if called else ""
    if called and (not program or program.lower() in _PROGRAMS):
        said = f"{program} {called.group('rest')}".strip()
    if said.startswith("`"):
        return said.strip("`").strip()
    line = _ENDS_THE_SENTENCE.sub("", said)
    first = up_to_the_next(line)
    line = first if read_line(first) else line
    if not line or _ON_WHAT.match(line):
        return ""
    program = ((read_line(line) or ([], []))[0] or [line.split()])[0][0]
    if program.lower() in _PROGRAMS or (runnable(line) and (called or any_program or (
            re.search(r"[^A-Za-z]", program) and terminal_program(program)))):
        return line
    return line if (" " in line or os.path.isfile(os.path.expanduser(line))) and runnable(line) and written_for_the_shell(line) else ""


_PLACE = r"(?P<place>\"[^\"]+\"|'[^']+'|(?:~|/|\.{1,2}/|[A-Za-z]:\\)\S*)"
_IN_A_PLACE = r"(?:in|inside|within|through|across|under)"
_FILE_SEARCHES = (
    re.compile(r"^(?:search|look|scan|grep)\s+(?:" + _IN_A_PLACE + r"\s+)?(?:(?:the|my)\s+(?:\w+\s+)?)?" + _PLACE
               + r"\s+for\s+(?P<words>.+)$", re.I | re.S),
    re.compile(r"^(?:search|look|scan|grep|find)\s+(?:for\s+)?(?P<words>.+?)\s+" + _IN_A_PLACE
               + r"\s+(?:(?:the|my)\s+(?:\w+\s+)?)?" + _PLACE + r"$", re.I | re.S),
)
_WORDS_LEAD = re.compile(
    r"^(?:(?:the\s+)?(?:words?|phrase|text|string|term|name)\s+|(?:any(?:thing)?|all|every|the)?\s*"
    r"(?:mentions?|references?|uses|occurrences|lines)\s+(?:of|to|with)\s+|anything\s+(?:about|on|with)\s+)", re.I)
_KINDS_OF_FILE = re.compile(r"\b(?:files?|folders?|director(?:y|ies)|documents?|images?|pictures?)\b", re.I)


def searched_here(text: str) -> Optional[Dict[str, Any]]:
    """The search of a folder on this machine for words in its files ("search ~/projects/kite for the word licence"),
    as the command that does it. None for a folder that is not here, and for files of a kind."""
    import shlex
    from eli.runtime.command_splitter import instruction
    said = _ENDS_THE_SENTENCE.sub("", instruction(str(text or "")).strip())
    m = next((m for m in (p.match(said) for p in _FILE_SEARCHES) if m), None)
    if m is None:
        return None
    place = os.path.expanduser(m.group("place").strip("\"'"))
    words = _WORDS_LEAD.sub("", m.group("words").strip()).strip(" \"'`“”")
    if not words or not os.path.exists(place) or _KINDS_OF_FILE.search(words):
        return None
    if os.name == "nt":
        where = os.path.join(place, "*") if os.path.isdir(place) else place
        line = 'findstr /s /i /n /l /c:"' + words.replace('"', "") + f'" "{where}"'
    else:
        line = shlex.join(["grep", "-rIinF", "--exclude-dir=.?*", "-e", words, "--", place])
    return _mk("SHELL_EXEC", {"cmd": line}, 0.92, matched_by="parser.search_here", entities={"place": place, "query": words})


_COMMAND_NOUN = frozenset(("command", "commands", "cmd", "cmds"))
_POINTS = frozenset(("it", "that", "this", "them", "these", "those", "both", "all", "everything", "the", "of", "one", "ones",
                     "first", "second", "third", "fourth", "fifth", "sixth", "last", "each", "every", "your", "1", "2", "3"))
_AFTER_THEM = frozenset(("you", "that", "which", "above", "from", "in", "yourself", "again", "please", "now", "for", "there",
                         "then", "instead", "too", "and", "here", "eli", "myself", "just"))


AGREED_FIRST = re.compile(r"^\W*(?:i\s+)?confirm(?:ed)?\b[\s,:;.!–—-]*", re.I)


def points_at_commands(text: str) -> Optional[Tuple[str, bool]]:
    """What a sentence that tells ELI to run the commands ELI itself gave says of them: (the words that pick among
    them, whether it says "command"). None for anything else: a command written out, an app, a task by name."""
    from eli.runtime.command_splitter import instruction
    told = _RUN_IT.match(instruction(AGREED_FIRST.sub("", str(text or ""))).strip())
    if not told or re.search(r"\b(?:an?|some|any)\s+(?:\w+\s+)?commands?\b", told.group(1), re.I):
        return None
    words = re.findall(r"[\w.+-]+", told.group(1).lower().replace("`", " "))
    words = [w.strip(".") for w in words if w.strip(".")]
    noun = next((i for i, w in enumerate(words) if w in _COMMAND_NOUN), None)
    if noun is not None:
        after = words[noun + 1:]
        return (" ".join(words[:noun]), True) if not after or after[0] in _AFTER_THEM else None
    end = next((i for i, w in enumerate(words) if w not in _POINTS), len(words))
    if not words:
        return "", False
    if end == 0:
        return None
    if words[end:] and words[end] not in _AFTER_THEM:
        close = next((i for i, w in enumerate(words) if w in ("one", "ones")), None)
        return (" ".join(words[:close]), False) if words[0] == "the" and close is not None and close <= 3 else None
    return " ".join(words[:end]), False


def file_named(obj: str) -> str:
    """The file an open-verb's object names, by its ending: "harbour plans.txt" for "the file harbour plans.txt"; "" when it names none."""
    from eli.execution.portable_intent_contract import _FILE_EXTENSIONS
    named = re.sub(r"^(?:(?:my|your|our)\s+)?(?:(?:file|document)\s+)?(?:(?:called|named)\s+)?", "", obj, flags=re.I)
    of = _A_FILE_NAME.match(obj) or _A_FILE_NAME.match(re.sub(r"\s+(?!(?:and|then|with|in|on|to|for|from|as)\s)", "_", named))
    return named if of and of.group("ext").lower() in _FILE_EXTENSIONS else ""


def _classify_open(obj: str, article: str = "") -> Tuple[str, Any]:
    """What an open-verb's object is: ("url", address) | ("web", (action, args)) | ("place", path) |
    ("browser", None) | ("ide", None) | ("app", name). "web" is any whole route: a search, a page pointed at, several at once."""
    from eli.execution.app_aliases import WEBSITE_ALIASES
    from eli.execution.portable_intent_contract import _browser_open_target
    obj = _ADDRESS_SAID.sub("", obj)
    low = obj.lower().strip()
    low = re.sub(r"\s+app$", "", low)
    opened_in = _OPENED_IN.match(obj)
    file = opened_in and (opened_in["what"] if _PATH_START.match(opened_in["what"]) else place_referred_to(opened_in["what"]) or file_named(opened_in["what"]))
    if file and names_an_app(opened_in["app"]):
        return "web", ("OPEN_APP", {"name": opened_in["app"], "file": file})
    looked_for = None if _BROWSER.match(low) else _browser_open_target(obj)
    if looked_for:
        return "web", ("OPEN_BROWSER", {"query": looked_for})
    several = [re.sub(r"^(?:the|my)\s+", "", p.strip(), flags=re.I) for p in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+(?:then\s+)?", obj) if p.strip()]
    if len(several) > 1:
        read_as = [_classify_open(p) for p in several]
        if all(kind == "place" for kind, _ in read_as):
            return "web", ("SEQUENCE", {"steps": [{"action": "OPEN_FILE_SYSTEM", "args": {"path": path}} for _, path in read_as]})
        if all(kind == "url" for kind, _ in read_as):
            return "web", ("OPEN_BROWSER", {"url": read_as[0][1], "urls": [url for _, url in read_as]})
    if _BROWSER.match(low):
        return "browser", None
    if _IDE.match(low):
        return "ide", None
    if low in WEBSITE_ALIASES:
        return "url", WEBSITE_ALIASES[low]
    if _is_likely_url(obj):
        return "url", _normalize_url(obj)
    from eli.execution.portable_intent_contract import web_open_target
    web = web_open_target(obj)
    if web is None and article:
        pointed = web_open_target(f"{article} {obj}")
        web = pointed if pointed is not None and "refers_to" in pointed[1] else None
    if web is not None:
        return "web", web
    file = file_named(obj)
    place = _place(file or obj) or file or (obj if _FOLDER.search(obj) or _FOLDER_CALLED.match(obj) else "")
    if place:
        return "place", place
    return "app", obj


def _in_ordinary_words(obj: str) -> bool:
    """Whether a name is only words of the language and no app ELI knows or finds installed has it: "a bank account", "a business"."""
    from eli.perception.reply_language import is_an_ordinary_word
    from eli.system.portable_app_control import installed_by_name
    return (not _known_by_name(obj) and all(is_an_ordinary_word(w) for w in re.findall(r"[a-z]+", obj.lower()))
            and not installed_by_name(obj))


def _place(obj: str) -> str:
    """The place a phrase names: "trash", "~" for the home folder ("my files"), a path, a well-known folder ("my downloads"), or
    one with the place it is in ("RAIMS folder on the desktop"); "" for anything else."""
    low = re.sub(r"\s+app$", "", obj.lower().strip())
    if low in ("trash", "/trash"):
        return "trash"
    from eli.execution.effectors.system_open import HOME_NAMES
    if low in HOME_NAMES:
        return "~"
    if obj.startswith(("/", "~", "./", "../")) or "/" in obj or "\\" in obj:
        return obj
    in_full = f"the {obj}"
    return known_user_dir(low) or next((path for start, end, path in folders_by_place(in_full) if start <= 4 and end == len(in_full)), "")


_FILES_OF = re.compile(r"^(?:(?:all|every|each)\s+(?:of\s+)?)?(?:the\s+)?(?:files?|contents?|folders?|everything)\s+"
                       r"(?:in|inside|of|under|within)\s+(?:the\s+)?", re.I)
_PATH_START = re.compile(r"^(?:[~/]|\.{1,2}[/\\]|[A-Za-z]:[/\\])")


_NO_PART_OF_IT = r"(?:and|or|then|to|into|in|on|as|with|for|from|please|now|using|recursively|again|called|named|containing)\b"
_TO_THE_END = re.compile(rf"[~/\w.][^\s\"'<>,;|*?]*(?:\s(?!{_NO_PART_OF_IT})[\w()&+'-]+)+(?=\s+{_NO_PART_OF_IT}|[\s.!?]*$)", re.I)
_A_PLACE_IS_NEXT = re.compile(r"(?:^|\b(?:in|inside|under|within|at|folder|directory|called|named|list|ls)\s+)$", re.I)


def missing_place(line: str, at: int = 0) -> str:
    """A path that is not there, as far as it was said: all of it in "the files in ~/Documents/blue boat", where a place is said, else its first word."""
    whole = _TO_THE_END.match(line, at) if _A_PLACE_IS_NEXT.search(line[:at]) else None
    return whole[0].strip() if whole else line[at:].split(" ")[0]


def _leading_path(said: str) -> str:
    """The path a phrase starts with, the words after it being how ("/srv/logs recursively"): the longest run of
    its leading words that is a folder, so a path with a space in it is kept whole."""
    words = said.split()
    for n in range(len(words), 0, -1):
        head = " ".join(words[:n]).rstrip(".,;:!?")
        if os.path.isdir(os.path.expanduser(head)):
            return head
    return missing_place(said).rstrip(".,;:!?")


_ELIS_OWN = re.compile(r"^(?:all\s+(?:of\s+)?)?(?:your|eli'?s)(?:\s+own)?\s+(?:files?|code(?:\s*base)?|source(?:\s+code)?|folders?|"
                       r"project(?:\s+files?)?|modules?|scripts?)$", re.I)


def folder_named(phrase: str) -> Optional[str]:
    """The folder a command's object names, as an absolute path: ELI's own code for "your files" or "your code",
    the place the last command acted on for "it" or "that folder", else a path that is one, the home folder
    ("my files") or a well-known one ("my downloads"). None when it names no folder."""
    said = _FILES_OF.sub("", str(phrase or "").strip().strip(".,;:!?\"'“”")).strip()
    if _ELIS_OWN.match(said):
        from eli.core.paths import source_root
        return str(source_root() / "eli")
    pointed = place_referred_to(said)
    if pointed is not None:
        return pointed or None
    if _PATH_START.match(said):
        said = _leading_path(said)
    place = _place(said)
    if not place or place == "trash":
        return None
    if place == said and not said.startswith(("/", "~", "./", "../")) and not os.path.isdir(os.path.expanduser(said)):
        return None
    return os.path.abspath(os.path.expanduser(place))


def app_to_open(text: str) -> Optional[str]:
    """The app an "open / launch / start / run ..." sentence opens, as the language reads it, or
    None when it opens no app by name: "open with a short story about ...", "launch into the history
    of ...", "run me through how ..." and "start the timer" open nothing; "open it" and "open each
    of those findings" point at things. "open up spotify" opens spotify and "open firefox in a new
    window" firefox. The rules that open an app by any name ask this."""
    cmd = read(text)
    if cmd is None or "open" not in cmd.verbs or (cmd.said in _ADDRESS_ONLY and not _known_by_name(cmd.object)):
        return None
    if _runs_a_thing(cmd):
        return None
    obj = _split_modifiers(cmd.object, ("in",))[0]
    joined = re.match(r"^(.+?)\s+(?:and\s+then|and|then)\s+(.+)$", obj, re.I)
    if joined:
        from eli.runtime.command_splitter import tells_by_form
        if tells_by_form(joined.group(2)):
            return None
        obj = joined.group(1)
    obj = re.sub(r"\s+app$", "", obj, flags=re.I).strip()
    if (not obj or _NOT_AN_APP.match(obj) or _TIMER_HEAD.match(obj) or _ALARM_HEAD.match(obj)
            or _classify_open(obj)[0] != "app" or not names_an_app(obj)):
        return None
    return obj


_ASKING_THE_RULES: "ContextVar[bool]" = ContextVar("eli_parser_asking_the_rules", default=False)


def asking_the_rules() -> bool:
    return _ASKING_THE_RULES.get()


def _by_the_rules(frame: Frame, cmd: Command, obj: str, entities: Dict[str, Any], canonical: str = "") -> Optional[Dict[str, Any]]:
    """The command said in the catalogue's words ("fire up spotify" as "open spotify"), or as `canonical`, put to the
    rules, which know more of objects than a frame does (a file manager, a site said by name, a
    browser with a query). Their route when they give a command; None when they do not, or when
    the words are the ones already read (the rules had them)."""
    canonical = canonical or f"{frame.verb} {obj}".strip()
    if canonical.lower() == cmd.text.lower():
        return None
    from eli.execution.route_contracts import is_command
    from eli.execution.router_enhanced import route
    token = _ASKING_THE_RULES.set(True)
    try:
        hit = route(canonical)
    finally:
        _ASKING_THE_RULES.reset(token)
    if not isinstance(hit, dict) or not is_command(hit):
        return None
    args = {k: (cmd.text if isinstance(v, str) and v.lower() == canonical.lower() else v)
            for k, v in (hit.get("args") or {}).items()}
    for key in ("name", "target"):
        if isinstance(args.get(key), str):
            args[key] = re.sub(r"\s+app$", "", args[key], flags=re.I).strip() or args[key]
    hit = {**hit, "args": args}
    meta = dict(hit.get("meta") or {})
    meta["matched_by"] = f"parser.{frame.name}>{meta.get('matched_by') or 'rule'}"
    meta["entities"] = {**entities, "canonical": canonical, **(meta.get("entities") or {})}
    return {**hit, "meta": meta}


_POINTS_AT_A_REPLY = re.compile(r"^(?:that|this|it|that\s+one|(?:(?:your|last|latest)\s+)*(?:answer|reply|response|message)"
                                r"|what\s+you\s+(?:just\s+)?(?:wrote|said|gave\s+me))$", re.I)
_A_DOCUMENT = re.compile(r"^(?:(?:a|an|the|new)\s+)*(?:(?:(?P<of>text|word|markdown|pdf|docx|md|txt)\s+)?(?:document|doc|file)|(?P<format>pdf|docx))"
                         r"(?:\s+(?:called|named|titled)\s+(?P<title>\S[^:]*?))?$", re.I)
_WRITTEN_AS = {"word": "docx", "markdown": "md", "text": "txt"}
_A_FILE_NAME = re.compile(r"^(?P<stem>[\w-][\w.-]*)\.(?P<ext>[A-Za-z][A-Za-z0-9]{0,4})$")
_THE_NOTES = re.compile(r"^(?:(?:a|the|my|your|new)\s+)*notes?$", re.I)
_A_THAT_CLAUSE = re.compile(r"^that\s+(?!(?:as|to|into|in|on|onto|for)\b)\S", re.I)
_GIVEN_A_VALUE = re.compile(r"^(?P<what>.+?)(?:\s*:\s*|\s+(?:as|is|are|was|were)\s+)(?P<value>\S.*)$", re.I)


def _where_a_reply_goes(where: str) -> bool:
    return bool(_A_DOCUMENT.match(where) or _A_FILE_NAME.match(where) or _THE_NOTES.match(where))


def _in_a_folder(said: str) -> Tuple[str, str]:
    """("letter.pdf", the folder) for "letter.pdf in my documents", ("a file", its path) for "~/notes/letter.pdf"; (said, "")
    when no place is named."""
    m = re.match(r"^(?P<what>\S.*?)\s+(?:in|into|on|onto|to)\s+(?P<place>\S.*)$", said, re.I)
    place = m.group("place") if m else said
    if _PATH_START.match(place) and _A_FILE_NAME.match(re.split(r"[/\\]", place)[-1]) and not os.path.isdir(os.path.expanduser(place)):
        return (m.group("what") if m else "a file"), os.path.expanduser(place)
    folder = folder_named(place) if m else ""
    return (m.group("what"), folder) if folder else (said, "")


def saves_a_thing(text: str) -> bool:
    """Whether a "save …" names a thing to save, or somewhere to save it, and no statement to keep: "save the
    page", "save my progress", "save the file as report.md". The memory rule keeps the rest."""
    cmd = read(text)
    if cmd is None or cmd.said != "save":
        return False
    obj = cmd.text[len(cmd.said):].strip()
    if _A_THAT_CLAUSE.match(obj):
        return False
    given = _GIVEN_A_VALUE.match(obj)
    if not given:
        return True
    pointed = _POINTS_AT_A_REPLY.match(given.group("what")) or _A_DOCUMENT.match(given.group("what"))
    return bool(pointed and _where_a_reply_goes(given.group("value")))
_IMAGE_FILE = re.compile(r"\.(?:png|jpe?g|gif|bmp|webp|tiff?|heic)[\"'”]?$", re.I)
_A_PATH = re.compile(r"^(?:~|\.{1,2})?/?[\w./-]*[\w-]\.[A-Za-z][A-Za-z0-9]{0,7}$")
_TWO_FILES = re.compile(r"^(?P<a>\S+)\s+(?:(?:and|&|with|to|against)\s+)?(?P<b>\S+)(?:\s+(?:and|then)\s+(?P<rest>\S.*))?$", re.I)
_GIVEN_WORDS = re.compile(r"^[\"“'‘](?P<quoted>.+)[\"”'’]$", re.S)
_NOT_THE_WORDS = re.compile(r"^(?:it|that|this|them|something|anything|nothing|more|what|why|how|who|whatever|"
                            r"in|to|with|like|about|up|out|for|at|on|from|into|back)\b", re.I)


def _words_to_say(frame: Frame, cmd: Command, entities: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """SPEAK for the words a "say" command gives, or None when what follows the verb is not the words. "speak" is
    followed by how ("speak in full", "speak english", "speak slower", "speak to me like a pirate"), so it gives
    words only quoted."""
    words = cmd.text[len(cmd.said):].strip()
    given = _GIVEN_WORDS.match(words)
    if given:
        words = given.group("quoted").strip()
    elif cmd.said == "speak" or _NOT_THE_WORDS.match(words):
        return None
    if not words:
        return None
    return _mk(frame.action, {"text": words}, frame.confidence, matched_by=f"parser.{frame.name}",
               entities={**entities, "text": words})


def _control(frame: Frame, cmd: Command, obj: str, mods: Dict[str, str], entities: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """What a click names on the screen, by its words without the kind of control: "tap the play button on youtube"
    clicks "play" (it played a search for "button" on YouTube). The kind of control is read before where it is: "the
    sign in button" is no "sign" in "button". The pointer's own words click where it is or goes ("click at 200 300"
    looked for the text "200 300"; "click right" was talk). A key's name was read first (the "key" frame)."""
    said = cmd.said.replace("-", " ")
    button = next((b for b in ("right", "middle") if said.startswith(b)), "left")
    double = said.startswith("double")
    point, named_button = _AT_POINT.match(obj), _BUTTON.match(obj)
    if point or named_button or _AT_THE_POINTER.match(obj):
        args = {"action": "click", "button": named_button.group("button").lower() if named_button else button, "double": double,
                **({"x": int(point.group("x")), "y": int(point.group("y"))} if point else {})}
        return _mk("MOUSE_CONTROL", args, frame.confidence, matched_by="parser.pointer", entities={**entities, **args})
    if button != "left" or double:
        return None
    kind = _CONTROL.match(_ARTICLE.sub("", cmd.object).strip(" \"'“”.!?"))
    if kind:
        words, mods = kind.group("words").strip(" \"'“”"), {kind.group("at").lower(): kind.group("where")} if kind.group("where") else {}
    else:
        words = obj.strip(" \"'“”.!?")
    at, where = next(((k, v) for k, v in mods.items()
                      if not _SCREEN_OF.match(v) and not re.match(r"^(?:the\s+)?(?:screen|page)$", v, re.I)), ("", ""))
    if words.lower() in _TRANSPORT and where:
        played = _by_the_rules(frame, cmd, obj, entities, canonical=f"{words} {at} {where}")
        if played is not None:
            return played
    if not words or _NAMES_NOTHING.match(words) or (not kind and any(w.lower() in _SAYS_WHAT_IS for w in words.split())):
        return None
    or_player = {"or_player": True} if words.lower() in _TRANSPORT and not where else {}
    return _mk(frame.action, {"query": words, "click": True, **or_player}, frame.confidence, matched_by=f"parser.{frame.name}",
               entities={**entities, "query": words, **({"where": where} if where else {})})


def _realise(frame: Frame, cmd: Command, *, strict: bool) -> Optional[Dict[str, Any]]:
    """The route for a Command read under a frame, or None when the frame does not fit it."""
    obj, mods = _split_modifiers(cmd.object, frame.modifiers)
    entities = {"verb": cmd.said, "object": obj, **({"modifiers": mods} if mods else {})}
    pronoun = bool(obj) and bool(_PRONOUN.match(_AGAIN.sub("", obj).strip()))
    if frame.kind == "duration":
        if not _TIMER_HEAD.match(obj) and not (cmd.verb == "set" and _TIMER_HEAD.search(obj)):
            return None
        seconds = duration_seconds(" ".join([obj, *mods.values()]))
        if seconds is None:
            return None
        return _mk(frame.action, {"duration": seconds}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities={**entities, "seconds": seconds})
    if frame.kind == "clock":
        if frame.verb == "set" and not _ALARM_HEAD.match(obj):
            return None
        when = alarm_said(cmd.object)
        if when is None:   # "in 20 minutes" and nothing else
            left = _TIME_WORDS.sub("", _DURATION.sub(" ", in_digits(cmd.object)))
            seconds = None if left else duration_seconds(cmd.object)
            return _mk("SET_TIMER", {"duration": seconds}, frame.confidence, matched_by="parser.timer", entities=entities) if seconds else None
        return _mk(frame.action, when, frame.confidence, matched_by=f"parser.{frame.name}", entities={**entities, **when})
    if frame.kind == "goal":
        named = re.search(r"\bgoal\b(?:\s+(?:called|named))?:?\s+(.+)$", obj, re.I)
        return _mk(frame.action, {"goal": named.group(1).strip(" \"'“”.!")}, frame.confidence,
                   matched_by=f"parser.{frame.name}", entities=entities) if named else None
    if frame.kind == "person":
        named = re.match(r"^(?:(?:the|a)\s+)?(?:new\s+)?(?:speaker|voice\s+of)\s+(?:called\s+|named\s+)?(\S.*)$", obj, re.I)
        return _mk(frame.action, {"name": named.group(1).strip(" \"'“”.!")}, frame.confidence,
                   matched_by=f"parser.{frame.name}", entities=entities) if named else None
    if frame.kind == "machine":
        return _mk(frame.action, {}, frame.confidence, matched_by=f"parser.{frame.name}", entities=entities)
    if frame.kind == "folder":
        folder = folder_named(obj)
        if folder is None:
            return None
        return _mk(frame.action, {"path": folder}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities={**entities, "path": folder})
    if frame.kind == "screen":
        said_screenshot = cmd.said == "screenshot"
        if said_screenshot and obj and not _SCREEN_OF.match(obj):
            return None
        if not said_screenshot and not _SCREEN.match(obj) and not (_PICTURE.match(obj) and _SCREEN_OF.match(mods.get("of", ""))):
            return None
        part = bool(_PART_OF_IT.match(mods.get("of", "") or mods.get("for", "")))
        if mods and not part and not _SCREEN_OF.match(mods.get("of", "")):
            return None
        return _mk(frame.action, {"region": "area" if part else "full"}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities=entities)
    if frame.kind in ("url", "place", "browser", "ide", "app"):
        if mods:
            if frame.verb == "open" and _IN_A_WINDOW.match(mods.get("in", "")):
                mods = {}
            else:
                obj, pronoun = cmd.object, False
        if not obj:
            return None
        if pronoun:
            was = last_object()
            if not was:
                return None
            obj = was
            entities["object"] = was
        said_the = re.search(r"\bthe\s+" + re.escape(obj.lower()) + r"\b", cmd.text.lower())
        kind, value = _classify_open(obj, "the" if said_the else "") if cmd.verb == "open" else ("app", obj)
        if mods and kind != "web" and not (kind == "place" and value not in obj):   # "the boat plans folder in my documents": one place
            return None
        if kind == "web":
            if frame.name != "open_url":
                return None
            action, args = value
            return _mk(action, dict(args), frame.confidence, matched_by="parser.open_site", entities=entities)
        if kind != frame.kind:
            return None
        if kind == "app":
            if _NOT_AN_APP.match(obj) or (strict and not pronoun and not _known_by_name(obj)):
                return None
            if cmd.said in _ADDRESS_ONLY and not _known_by_name(obj):
                if cmd.said == "go to" or _SOMEONES.match(cmd.text[len(cmd.said):].strip()) or not names_an_app(obj):
                    return None
                return _mk("OPEN_URL", {"site": obj}, frame.confidence, matched_by="parser.visit", entities=entities)
            if not pronoun and not names_an_app(obj):
                obj = app_to_open(cmd.text) or ""
            if not pronoun and (not obj or _runs_a_thing(cmd)):
                return None
            by_rule = _by_the_rules(frame, cmd, obj, entities)
            if by_rule is not None and by_rule.get("action") != frame.action:
                return by_rule
            an_app = bool(re.search(r"\sapp$", obj, re.I))
            if not pronoun and not an_app and re.match(r"^an?\s", cmd.text[len(cmd.said):].strip(), re.I) and _in_ordinary_words(obj):
                return None
            if not pronoun and not an_app and (_UNFINISHED.search(obj) or _FOLDER.search(obj) or _SCRIPT.search(obj)
                                or clock_time(obj) or duration_seconds(obj) or _only_elis_own_words(obj)):
                return None
            if by_rule is not None:
                return by_rule
            from eli.execution.app_aliases import repaired_name
            obj = re.sub(r"\s+app$", "", obj, flags=re.I).strip() or obj
            name = repaired_name(obj)
            args = {"name": name, "target": name} if frame.action in ("OPEN_APP", "MAXIMISE_WINDOW", "MINIMIZE_APP") \
                else {"name": name}
        elif kind == "url":
            args = {"url": value}
        elif kind == "place":
            args = {"path": value}
        elif kind == "ide":
            args = {"name": "ide"}
        else:
            args = {}
        return _mk(frame.action, args, frame.confidence, matched_by=f"parser.{frame.name}", entities=entities)
    if frame.kind == "reply":
        where = next(iter(mods.values()), "")
        where, _, words = (part.strip() for part in where.partition(":"))
        folder = ""
        if cmd.said != "put" and not _POINTS_AT_A_REPLY.match(obj):
            obj, folder = _in_a_folder(obj)
        elif cmd.said != "put" and not _where_a_reply_goes(where):
            where, folder = _in_a_folder(where)
            if not folder and (folder := folder_named(where) or ""):
                where = "a document"
        if not _POINTS_AT_A_REPLY.match(obj) or not (folder or _where_a_reply_goes(where)):
            return None
        if bool(_THE_NOTES.match(where)) != (frame.action == "WRITE_NOTE"):
            return None
        args: Dict[str, Any] = {"text": words} if words else {"referent": "last_reply"}
        said_as = _A_DOCUMENT.match(where)
        if said_as:
            kind = (said_as.group("of") or said_as.group("format") or "").lower()
            args.update({k: v for k, v in (("title", said_as.group("title")), ("format", _WRITTEN_AS.get(kind, kind))) if v})
        named = _A_FILE_NAME.match(where)
        if named:
            args.update(title=named.group("stem"), format=named.group("ext").lower())
        if folder:
            args["path" if _A_FILE_NAME.match(os.path.basename(folder)) and not os.path.isdir(folder) else "folder"] = folder
        return _mk(frame.action, args, frame.confidence, matched_by=f"parser.{frame.name}", entities=entities)
    if frame.kind == "image":
        if not _IMAGE_FILE.search(obj):
            return None
        from eli.execution.routing.files import _whole
        path = _whole(obj.strip("\"'“”"))
        return _mk(frame.action, {"path": path}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities={**entities, "path": path})
    if frame.kind == "files":
        from eli.runtime.command_splitter import starts_with_command
        pair = _TWO_FILES.match(obj)
        names = [n.strip(" \"'“”.,!?") for n in (pair.group("a"), pair.group("b"))] if pair else []
        if not names or not all(_A_PATH.match(n) for n in names) or (pair.group("rest") and not starts_with_command(pair.group("rest"))):
            return None
        return _mk(frame.action, {"paths": names}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities={**entities, "paths": names})
    if frame.kind == "volume":
        direction = "up" if frame.verb == "turn up" else "down"
        obj = in_digits(obj)
        m = _BY_PERCENT.search(obj)
        if m:
            obj = obj[:m.start()].strip()
        obj = _A_BIT.sub("", obj).strip()
        tail = re.search(r"\s+(up|down)$", obj, re.I)
        if tail:
            direction = tail.group(1).lower()
            obj = obj[:tail.start()].strip()
        if _bare(obj) not in _VOLUME_NOUNS:
            return None
        args = {"direction": direction} if not m else _to_level(int(m.group(2))) if m.group(1).lower() == "to" else {
            "direction": direction, "delta": int(m.group(2))}
        return _mk(frame.action, args, frame.confidence, matched_by=f"parser.{frame.name}", entities=entities)
    if frame.kind == "words":
        return _words_to_say(frame, cmd, entities)
    if frame.kind == "drawing":
        if not obj or pronoun or (cmd.said.lower() not in _DRAWS_ANYTHING
                                  and not _DRAWING.search(_HEAD_ENDS.split(obj, 1)[0])):
            return None
        return _mk(frame.action, {"what": cmd.text}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities=entities)
    if frame.kind == "control":
        return _control(frame, cmd, obj, mods, entities)
    if frame.kind == "key":
        key = key_said(obj)
        return _mk(frame.action, {"key": key}, frame.confidence, matched_by=f"parser.{frame.name}",
                   entities={**entities, "key": key}) if key else None
    if frame.kind == "text":
        if strict and not (frame.name == "note" and not cmd.said.startswith("note") and (_SAYS_NOTE.search(cmd.said) or _SAYS_NOTE.match(cmd.object))):   # "note that i prefer tea" is for the memory
            return None
        if frame.name == "search":
            from eli.execution.routing.lookups import web_search
            return None if _ON_SCREEN.search(cmd.object) else web_search(cmd, frame.confidence)
        if frame.name == "note":
            body = cmd.text[len(cmd.said):].lstrip(" :") if cmd.text.lower().startswith(cmd.said) else cmd.object   # its own words, "the" and all
            if cmd.said in ("write", "note", "take down"):
                m = re.match(r"^(?:(?:a|the|down)\s+)*notes?(?:\s+down)?\s*[:\s]\s*(.+)$", body, re.I | re.S)
                if not m and cmd.said != "note":
                    return None
                body = m.group(1) if m else body
            body = _NOTE_LEAD.sub("", body).strip()
            if not body:
                return None
            titled = _NOTE_CALLED.match(body)
            if titled or cmd.said in ("new note", "a new note", "create note"):   # a note of its own, not a line in today's
                args = {"title": titled["title"].strip(" \"'“”"), "content": (titled["words"] or "").strip()} if titled else {"text": body, "content": body}
                return _mk("NEW_NOTE", args, frame.confidence, matched_by="parser.new_note", entities={**entities, "text": body})
            return _mk(frame.action, {"text": body}, frame.confidence, matched_by=f"parser.{frame.name}",
                       entities={**entities, "text": body})
    return None


_APPS_AND_WINDOWS = "App & window control"
_WHOLE_ALONE = frozenset(("screen", "volume"))
_READ_ALONE = frozenset(("duration", "clock", "screen", "image", "volume"))
_NEW_ON_DISK = re.compile(r"^(?:new\s+)?(?:folder|directory|dir|file)s?\b", re.I)


def _frames_of(cmd: Command) -> List[Frame]:
    return [f for f in FRAMES if f.verb in cmd.verbs]


def acts_on_the_machine(text: str) -> bool:
    """Whether a sentence tells ELI to act on the machine: open, close or switch an app or a window, delete, copy,
    move or rename, install, run a shell command, make something new on the disk, or the machine's power. The voice
    gate asks it so that a voice it cannot tell is the user's (a television, another person) starts none of these
    without the wake word. Read from the words alone: routing changes what is pending, so it is not asked."""
    cmd = read(text)
    if cmd is None:
        return False
    if any(v in EXPLICIT_ONLY for v in cmd.verbs):
        return True
    frames = _frames_of(cmd)
    if any(f.kind in _READ_ALONE and _realise(f, cmd, strict=True) is not None for f in frames):
        return False
    if "set" in cmd.verbs and _NEW_ON_DISK.match(cmd.object):
        return True
    from eli.tools.registry.capabilities_doc import _C
    return any((_C.get(f.action) or ("",))[0] == _APPS_AND_WINDOWS for f in frames)


def waits_for_an_object(text: str) -> bool:
    """A command's verb said with nothing after it that needs something to act on ("open", "delete", "search"): the
    voice gate waits for the rest. "pause", "play", "take a screenshot" and "shut down" are whole."""
    cmd = read(text)
    if cmd is None or cmd.object.strip() or "power" in cmd.verbs:
        return False
    if any(v in EXPLICIT_ONLY for v in cmd.verbs):
        return True
    frames = _frames_of(cmd)
    return bool(frames) and not any(f.kind in _WHOLE_ALONE for f in frames)


_VOLUME_NOUN = r"(?:vol(?:ume)?|sound|audio)"
_VOLUME_SAID = re.compile(
    rf"^(?:(?:set|change|put|make|turn)\s+)?(?:the\s+|my\s+)?{_VOLUME_NOUN}"
    r"(?:\s+(?P<dir>up|down|louder|quieter|higher|lower))?"
    r"(?:\s+(?P<how>to|at|by))?"
    rf"(?:\s+(?P<num>\d{{1,3}})\s*{_PERCENT}?|\s+(?P<word>max(?:imum)?|full|off|zero|mute|half))?"
    r"(?:\s+(?:please|now|thanks))*\s*[.!]*$", re.I)


_LOUDER = re.compile(r"^(?:(?:a\s+)?(?:bit|little|touch|tad)\s+)?(louder|quieter)(?:\s+(?:please|now|thanks))*\s*[.!]*$", re.I)


_VOLUME_ASKED = re.compile(
    rf"^(?:(?:what(?:'s|\s+is)|whats|check|tell\s+me|show(?:\s+me)?)\s+)?(?:the\s+|my\s+)?(?:current\s+)?{_VOLUME_NOUN}"
    r"(?:\s+(?:level|status|now|set\s+to|at))*\s*[?.!]*$"
    rf"|^(?:what(?:'s|\s+is)|whats)\s+(?:the\s+|my\s+)?(?:current\s+)?{_VOLUME_NOUN}\s+(?:level|at|set\s+to)\b.*$"
    r"|^how\s+loud\s+(?:is\s+(?:it|the\s+(?:sound|music|volume|audio))|am\s+i|are\s+you)(?:\s+(?:now|set))?\s*[?.!]*$",
    re.I)


_GRID = re.compile(r"^\W*(?:(?:make|set\s+up|give\s+me|arrange|tile)\s+(?:(?:the|my|all)\s+)*(?:windows\s+)?(?:in(?:to)?\s+)?(?:an?\s+)?)?(\d{1,2})\s*(?:x|×|by)\s*(\d{1,2})(?:\s*(?:grid|layout|windows?))?[\s.!?]*$", re.I)


def grid_said(text: str) -> Optional[Dict[str, Any]]:
    """The window grid a message is and nothing else ("2x2 grid", "four by two"); "tree" is how a three is heard."""
    found = _GRID.match(in_digits(re.sub(r"\btree\b", "three", str(text or ""), flags=re.I)))
    cols, rows = (int(n) for n in found.groups()) if found else (0, 0)
    if not (1 <= cols <= 8 and 1 <= rows <= 8) or cols * rows == 1:
        return None
    return _mk("TILE_WINDOWS", {"cols": cols, "rows": rows, "grid": [cols, rows]}, 0.97, matched_by="parser.grid")


_CLOCK_SET = re.compile(r"^(?P<does>(?:set|start|create|make|put\s+on|add|give\s+me|i\s+(?:need|want))\s+)?(?:an?\s+|(?P<the>the)\s+|another\s+)?(?:(?P<long>\S.*?)\s+)?"
                        r"(?P<what>timer|countdown|alarm)(?:\s+(?P<rest>\S.*))?$", re.I)
_TIME_WORDS = re.compile(r"\b(?:for|at|in|of|and|to|on|a|an|the|please|now|today|tomorrow|tonight|morning|evening|night|this|half|long|o'?clock)\b|[\W_]", re.I)


def clock_said(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that is a timer or an alarm and when it goes off, however short ("timer for 10 minutes", "10 minute timer",
    "alarm 7am"). One with no time in it is asked about; one that says anything else ("my neighbour set a timer for 10 minutes and still
    burnt the pie") is left alone."""
    said = in_digits(_instruction(text) or str(text or "").strip()).strip(" .,!?")
    m = _CLOCK_SET.match(said) if "(" not in said else None
    if not m or (m.group("the") and not m.group("does")):
        return None
    called = " ".join(_TIME_WORDS.sub(" ", _DURATION.sub(" ", m.group("long") or "")).split())
    if called and (not m.group("does") or len(called.split()) > 2):
        return None
    when = " ".join(p for p in (re.sub(re.escape(called) + r"$", " ", m.group("long") or "").strip(), f"at {m.group('rest')}" if m.group("rest") else "") if p)
    alarm = m.group("what").lower() == "alarm"
    if not when:
        return _mk("CHAT", {"message": text}, 0.6, matched_by="parser.clock_no_time") if said.lower() != m.group("what").lower() else None
    seconds, at = duration_seconds(when), alarm_said(when)
    from eli.runtime.agenda import _clock_candidates
    left = _DURATION.sub(" ", when)
    if alarm and seconds is None:
        for start, end, *_ in sorted(_clock_candidates(when), reverse=True):
            when = when[:start] + " " + when[end:]
        left = when
    if _TIME_WORDS.sub("", left) or (at is None if alarm and seconds is None else seconds is None):
        return None
    if seconds is not None:
        action, args, by = "SET_TIMER", {"duration": seconds}, "parser.timer"
    else:
        action, args, by = "SET_ALARM", at, "parser.alarm"
    return _mk(action, {**args, **({"label": called} if called else {})}, 0.95, matched_by=by, entities=dict(args),
               meta_extra={"spoken_as_remark": True})


_SILENCED = re.compile(r"^(?P<what>mute|unmute)(?:\s+(?:it|this|that|everything|(?:(?:the|my|your|all)\s+)*(?:sound|audio|volume|speakers?|music|computer|system|pc|laptop|headphones|headset|video|output)))?[\s.!]*$", re.I)
_ALL_THE_WAY = re.compile(r"^(?:(?:go|set|put|turn)\s+(?:it\s+|the\s+(?:volume|sound)\s+)?(?:to|at|up\s+to)\s+)?(?:max(?:imum)?|full)\s+(?:volume|sound)[\s.!]*$", re.I)


def _to_level(level: int) -> Dict[str, Any]:
    level = max(0, min(100, level))
    return {"level": level, "percent": level, "mode": "absolute", "direction": "set"}


def volume_said(text: str) -> Optional[Dict[str, Any]]:
    """The VOLUME route for a message that names the volume and what to do with it, or None.
    Absolute when a level is named without a direction, or gone up or down to ({"level", "percent", "mode": "absolute"}),
    relative with a direction ({"direction", "delta"?}), a reading when it asks what the volume is
    ({"direction": "get"}: the effector reads the level back)."""
    said = _instruction(text) or str(text or "").strip()
    if _VOLUME_ASKED.match(said) and not re.search(r"\d", said):
        return _mk("VOLUME", {"direction": "get"}, 0.95, matched_by="parser.volume_get", entities={"said": said},
                   meta_extra={"spoken_as_remark": True})
    silenced = _SILENCED.match(said)
    if silenced:
        return _mk("VOLUME", {"direction": silenced.group("what").lower()}, 0.95, matched_by="parser.volume_mute", entities={"said": said})
    if _ALL_THE_WAY.match(said):
        return _mk("VOLUME", _to_level(100), 0.95, matched_by="parser.volume_max", entities={"said": said, "level": 100})
    louder = _LOUDER.match(said)
    if louder:
        return _mk("VOLUME", {"direction": "up" if louder.group(1).lower() == "louder" else "down"}, 0.95,
                   matched_by="parser.volume_louder", entities={"said": said})
    m = _VOLUME_SAID.match(in_digits(said).strip())
    if not m or not (m.group("dir") or m.group("num") or m.group("word")):
        return None
    word = (m.group("word") or "").lower()
    direction = (m.group("dir") or "").lower()
    direction = {"louder": "up", "higher": "up", "quieter": "down", "lower": "down"}.get(direction, direction)
    entities = {"said": said}
    if direction and not (m.group("num") and (m.group("how") or "").lower() in ("to", "at")):
        if word:
            return None
        args: Dict[str, Any] = {"direction": direction}
        if m.group("num"):
            args["delta"] = max(1, min(100, int(m.group("num"))))
        return _mk("VOLUME", args, 0.95, matched_by=f"parser.volume_{direction}", entities=entities)
    if word in ("off", "zero", "mute"):
        level = 0
    elif word in ("max", "maximum", "full"):
        level = 100
    elif word == "half":
        level = 50
    else:
        level = int(m.group("num"))
    return _mk("VOLUME", _to_level(level), 0.99,
               matched_by="parser.volume_absolute", entities={**entities, "level": _to_level(level)["level"]})


_VARIABLE = re.compile(r"\b[XY]\b|…|\.\.\.|\w+\.\w{2,4}\b|\d|“|”|\(|/", re.I)
_FUNCTION_WORDS = frozenset(("the", "a", "an", "my", "me", "your", "you", "this", "that", "it", "up", "of", "to",
                             "for", "in", "on", "at", "with", "and", "or", "all", "please", "now", "i", "how",
                             "what", "which", "some", "any", "do", "does", "are", "is", "be", "give", "get", "show",
                             "tell", "run", "check", "list", "explain", "new", "latest", "last", "current"))


def _names_its_action(said: str, action: str) -> bool:
    """Whether every word of a phrase that means something is a word of the action's own name or
    description: "stop the pomodoro" for POMODORO_STOP, not "more on the transformer story" for
    NEWS_FETCH (the story is an example, not the action)."""
    from eli.execution.route_contracts import _same_word
    from eli.tools.registry.capabilities_doc import action_words
    own = set(re.findall(r"[a-z]+", action_words(action, with_phrases=False)))
    for word in re.findall(r"[a-z]+", said.lower()):
        if word in _FUNCTION_WORDS:
            continue
        if word not in own and not any(_same_word(word, w) for w in own):
            return False
    return True


@lru_cache(maxsize=1)
def literals() -> Dict[str, str]:
    """Catalogue phrases that have nothing variable in them, by their words, where the phrase is a question
    or names its action in the action's own words: "stop the pomodoro" is POMODORO_STOP, and "how does
    your memory work" MEMORY_STATUS. A command's object may be the catalogue's example ("more on the
    transformer story" is not the news); a question asks for what its whole form names; and an action's
    `whole` sayings, declared in its catalogue entry, name it said whole ("catch me up"). Internal and
    explicit-only actions are named only by their declared sayings, ELI's world (a game needs to be on) only
    by those too, and CHAT never."""
    from eli.tools.registry.capabilities_doc import _C
    from eli.cognition.llm_intent import _EXPLICIT_ONLY_ACTIONS, _INTERNAL_ACTIONS
    from eli.execution.effectors import registry
    out: Dict[str, str] = {}
    out.update({" ".join(said.lower().split()).strip(" .!?"): action
                for action, sayings in registry.facet_values("whole").items() for said in sayings})
    for action, (category, _desc, phrases) in _C.items():
        if action in _INTERNAL_ACTIONS or action in _EXPLICIT_ONLY_ACTIONS or category == "ELI's world":
            continue
        for phrase in phrases:
            said = phrase.strip("“”\"' ").lower().strip(" .!?")
            if not said or _VARIABLE.search(said) or not (_A_QUESTION.match(said) or _names_its_action(said, action)):
                continue
            out.setdefault(said, action)
    return out


@lru_cache(maxsize=1)
def _action_names() -> Tuple[Tuple[str, frozenset], ...]:
    """Each catalogued action by the words of its name: SEARCH_NOTES is search, notes."""
    from eli.tools.registry.capabilities_doc import _C
    return tuple((a, frozenset(w for w in a.lower().split("_") if len(w) > 2)) for a in _C)


@lru_cache(maxsize=1)
def _action_vocabulary() -> frozenset:
    return frozenset(w for _a, words in _action_names() for w in words)


def _only_elis_own_words(obj: str) -> bool:
    """Whether a phrase is made only of words of ELI's own action names and names no known app: "upgrade",
    "the audit", "the test suite" are ELI's functions, not apps to open."""
    from eli.execution.route_contracts import _same_word
    words = [w for w in re.findall(r"[a-z]+", obj.lower()) if w not in _FUNCTION_WORDS]
    vocab = _action_vocabulary()
    return (bool(words) and not _known_by_name(obj) and not re.search(r"\w-\w", obj)
            and all(w in vocab or any(_same_word(w, v) for v in vocab) for w in words))


def _names_another_action(cmd: Command, action: str) -> Optional[str]:
    """The action whose whole name a command says, when that is not `action`: "run the test suite" says
    RUN_TESTS, "search notes for budget" SEARCH_NOTES, "start proactive mode" PROACTIVE_START. A verb frame
    that reads only its verb (an app to open, a search, something to play) stands aside for it."""
    from eli.execution.route_contracts import _same_word
    said = set(re.findall(r"[a-z]+", f"{cmd.said} {cmd.object}".lower()))
    best: Optional[Tuple[str, frozenset]] = None
    for other, words in _action_names():
        if other == action or len(words) < 2:
            continue
        if all(w in said or any(_same_word(w, s) for s in said) for w in words):
            if best is None or len(words) > len(best[1]):
                best = (other, words)
    return best[0] if best else None


def catalogue_phrase(text: str) -> Optional[Dict[str, Any]]:
    """The route a message names by being one of the catalogue's phrases said whole, or None."""
    cmd = read(text)
    return _literal(cmd.text if cmd is not None else (_instruction(text) or text))


def _literal(cmd_text: str) -> Optional[Dict[str, Any]]:
    action = literals().get(cmd_text.lower().strip(" .!?"))
    if not action:
        return None
    return _mk(action, {}, 0.92, matched_by="parser.literal", entities={"said": cmd_text})


_A_QUESTION = re.compile(r"^\W*(?:why|what|how|who|when|where|which|do|does|did|is|are|was|were|can|could|would|"
                         r"should|will|have|has|am)\b", re.I)


@lru_cache(maxsize=1)
def _you_do() -> "re.Pattern":
    """"you add it", "you need to analyse your failures": ELI told what to do, its subject said, at the
    start of a sentence or of a clause, with the verbs a command starts with."""
    from eli.runtime.command_splitter import COMMAND_VERBS
    return re.compile(r"(?:^|[,;.!?]\s*|\band\s+)(?:you|u)\s+(?:(?:should|need\s+to|have\s+to|must|gotta|got\s+to|"
                      r"ought\s+to|better)\s+)?(?:" + "|".join(re.escape(v) for v in COMMAND_VERBS) + r")\b", re.I)


@lru_cache(maxsize=1)
def _command_heads() -> frozenset:
    """The words a command to ELI starts with: the verbs a command starts with (command_splitter), the
    verbs of the frames (SAID_FOR), and the first word of every phrase in the action catalogue
    (capabilities_doc), less the words that open a question or say who a sentence is about. "Prove to
    me you read the file" is an instruction though "prove" is no listed verb: the catalogue asks it."""
    from eli.runtime.command_splitter import COMMAND_VERBS, _SAYS
    from eli.tools.registry.capabilities_doc import _C
    heads = {v.lower() for v in COMMAND_VERBS} | {f.split()[0] for forms in SAID_FOR.values() for f in forms}
    for _action, (_cat, _desc, phrases) in _C.items():
        for phrase in phrases:
            words = re.findall(r"[a-z][a-z'-]*", str(phrase).strip("“”\"' ").lower())
            if words:
                heads.add(words[0])
    return frozenset(h for h in heads if not _A_QUESTION.match(h) and not _SAYS.match(h))


def _starts_a_command(sentence: str) -> bool:
    from eli.runtime.command_splitter import _LEAD
    words = re.findall(r"[a-z][a-z'-]*", _LEAD.sub("", str(sentence or ""), count=1).lower())
    return bool(words) and words[0] in _command_heads()


_REACT_ASK = re.compile(
    r"\b(what(?:'s| is| do| are)?\s+(?:you|your)\s+(?:think|reckon|make|take|opinion|view|thoughts?)"
    r"|what do you (?:think|reckon|make) of"
    r"|your (?:thoughts?|opinion|take|view)\b"
    r"|thoughts on\b"
    r"|respond to\b|react to\b|reply to\b"
    r"|read (?:this|the following)\b)", re.I)
_POINTS_AT_CONTENT = re.compile(
    r"\b(the following(?: (?:reply|response|message|text|paragraph))?"
    r"|this (?:reply|response|message|paste|text)"
    r"|(?:reply|response|message|text) (?:from|by) \w+"
    r"|i (?:just )?(?:sent|pasted|posted|shared|wrote)"
    r"|(?:message|reply|response|text) (?:above|earlier)|(?:above|earlier) (?:message|reply|response)"
    r"|above|earlier|chatgpt|gpt|that (?:reply|response|message))\b", re.I)


def reacts_to_supplied(text: str) -> bool:
    """Whether the message asks ELI to react to, or give its view of, text the person pasted or points
    at. The words inside that text belong to the thing being judged: a long paste that mentions memory
    or the runtime was taken for a status question and answered with a data dump."""
    said = str(text or "")
    low = " ".join(said.lower().split())
    if not low:
        return False
    asks, points = bool(_REACT_ASK.search(low)), bool(_POINTS_AT_CONTENT.search(low))
    supplied = "-->" in said or said.count("\n") >= 2 or len(said) > 600
    return (supplied and (asks or points)) or (asks and points)


def is_identity_depth_followup(user_input: Any) -> bool:
    """A short nudge to go on with what ELI just said about itself ("go deeper", "tell me more",
    "elaborate"): length-gated, so a full new sentence that happens to say "in depth" ("give me an in
    depth response about X") is a fresh question, not a nudge."""
    low = re.sub(r"\s+", " ", str(user_input or "").strip().lower())
    if not low or len(low.split()) > 8:
        return False
    if re.search(r"\b(?:reasoning modes?|all modes|every mode)\b", low):
        return False
    return bool(re.search(
        r"\b(?:be (?:more )?(?:in depth|detailed|specific)|(?:go |be )?(?:more )?(?:in depth|deeper)|more detail"
        r"|tell me more|what else|go on|elaborate|expand)\b", low))


_GO_ON = re.compile(r"(?:(?:yeah|yes|sure|ok|okay|please)\s+)?(?:continue|go\s+on|go\s+ahead|go|more|proceed|keep\s+going|carry\s+on|expand|"
                    r"(?:elaborate|explain)(?:\s+more)?|be\s+more\s+detailed)(?:\s+please)?", re.I)


def asks_to_go_on(text: Any) -> bool:
    """Whether a message only asks for more of what was just said ("go on", "tell me more", "go deeper")."""
    return bool(_GO_ON.fullmatch(" ".join(str(text or "").split()).strip(" .,!?:;"))) or is_identity_depth_followup(text)


def _something_open() -> bool:
    """ELI has left something a reply may answer: an offer, a detail asked for or a listing (pending_proposal), a
    habit, code-fix or install offer, a game in its rooms, or someone in them ("I give up" is a move in a
    game there). A reply to one is read by its own readers (the router's pending stages, the game's), not
    as talk. A question a reply only closed on has no reader: answering it is talk."""
    readers = (("eli.runtime.pending_proposal", "has_a_reader"), ("eli.world.games", "current"),
               ("eli.world.embodiment", "present"))
    import importlib
    for module, name in readers:
        try:
            if getattr(importlib.import_module(module), name)():
                return True
        except (ImportError, AttributeError, OSError, ValueError, TypeError, KeyError) as failure:
            log.debug("open state %s.%s not read: %s", module, name, failure)
    return False


def _said_as_remarks(text: str) -> bool:
    """Whether every clause of a message is a remark: it opens on who or what it is about ("you did not
    play it"), or says no, or is a short verdict with no command in it ("half right"). "Prove to me that
    you scanned the file" complains and demands, and its first word is what it asks for."""
    from eli.runtime.command_splitter import _LEAD, _SAYS
    for clause in re.split(r"[,;:.!]+|\s+-+\s+|\s+—\s+", str(text or "")):
        said = _LEAD.sub("", clause.strip(), count=1).strip()
        words = re.findall(r"[a-z][a-z'-]*", said.lower())
        if not words:
            continue
        if _SAYS.match(said) or words[0] in ("no", "nope", "nah", "not"):
            continue
        if len(words) <= 3 and words[0] not in _command_heads():
            continue
        return False
    return True


def talk(text: str) -> str:
    """Why a message is talk ("a greeting", "a statement", "a complaint", "a reaction to what was
    supplied"), or "" when it is not: it tells ELI to do something, asks something, names a time, asks
    ELI to check again, or answers something ELI left open."""
    from eli.cognition.correction_patterns import (complains_about_eli, is_answer_correction,
                                                   is_model_identity_dispute, is_runtime_recheck_correction,
                                                   rejects_reply, split_pasted)
    from eli.kernel.stages._common import _is_brief_phatic_prompt
    from eli.runtime import command_splitter as splitter
    from eli.execution.routing.lookups import LINK_RE
    said = str(text or "")
    own = split_pasted(said)[0]
    low = " ".join(own.lower().split())
    if not low or LINK_RE.search(own):
        return ""
    if reacts_to_supplied(said):
        why = "a reaction to what was supplied"
    elif _is_brief_phatic_prompt(low):
        why = "a greeting"
    else:
        parts = splitter.sentences(own)
        if not parts or "?" in own or any(_A_QUESTION.match(splitter._LEAD.sub("", p, count=1)) for p in parts):
            return ""
        if (splitter.tells_eli_to_do(own) or _you_do().search(own)
                or any(splitter.is_request(p) or splitter.tells_by_form(p) or _starts_a_command(p) for p in parts)):
            return ""
        if clock_time(own) or duration_seconds(own):
            return ""
        if is_runtime_recheck_correction(own) or is_model_identity_dispute(own):
            return ""
        if splitter.says_rather_than_asks(own):
            why = "a statement"
        elif (rejects_reply(own) or complains_about_eli(own) or is_answer_correction(own)) and _said_as_remarks(own):
            why = "a complaint"
        else:
            return ""
    return "" if why != "a greeting" and _something_open() else why


_UNREAD = frozenset(("fallback.chat", "eli.priority_pipeline.fallback_chat"))


def read_as_talk(text: str, routed: Dict[str, Any]) -> Dict[str, Any]:
    """The route for a message once every reading that is a request has had it. A rule's route, or the
    parser's strict or literal pass, stands: talk never takes a route that carries something out or
    answers from a store ("what's new?" is the news, "I'm Alex" names the user, "thanks" has its own).
    Only when the rules found nothing is talk read (talk), and the message goes to chat as talk: not to
    the resolver to be guessed into an action, nor to a status shortcut."""
    meta = (routed or {}).get("meta") if isinstance(routed, dict) else None
    if not isinstance(meta, dict) or str(meta.get("matched_by") or "") not in _UNREAD:
        return routed
    why = talk(text)
    if not why:
        return routed
    return _mk("CHAT", {"message": str(text or "")}, 0.9, matched_by="parser.talk", allow_chat_without_evidence=True,
               meta_extra={"read_as": why})


def echoes_elis_prompt(text: str) -> bool:
    """Whether a message says ELI's own prompt headings back (its speech heard by the microphone): data, not
    an instruction. The headings are the prompt's own (kernel/stages/generation)."""
    from eli.kernel.stages.generation import _EVIDENCE_BLOCK_STARTS
    low = str(text or "").lower()
    return sum(h.strip("- ").lower() in low for h in _EVIDENCE_BLOCK_STARTS) >= 2


_SHOW_ME = re.compile(r"^(?:show|give|get|see|check)\s+(?:me\s+)?", re.I)
_WHAT_IS_YOUR = re.compile(r"^(?:what|how)(?:'?s|\s+is|\s+are)\s+your\s+", re.I)
_OF_ELIS = re.compile(r"\s+(?:for|of|on|in|to)\s+(?:your\b|yourself\b|eli\b).*$", re.I | re.S)
_DOES_A_TASK = re.compile(r"^(?:run|start(?:\s+up)?|launch|do|perform|carry\s+out)\s+(?P<task>.+)$", re.I | re.S)
_ELIS_SCOPE = re.compile(r"\b(?:your|yours|yourself|eli|everything|all|every|modules?|runtime|system|pipeline|memory|world|labs)\b(?!.*\b(?:my|our|files?|code|codebase)\b)", re.I)
_TASK_SCOPE = re.compile(r"\s+(?:for|of|on|across|covering|over)\s+.*$", re.I | re.S)
_TASK_TAIL = re.compile(r"[\s,.!?]*(?:(?:now|please|for me|again|real quick|quickly)[\s,.!?]*|and\s+(?:tell|show)\s+me\b[^.!]*[\s,.!?]*)*$", re.I)


@lru_cache(maxsize=1)
def _tasks() -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """{a task as said: (the action that carries it out, its arguments)}, from the catalogue's `runs`."""
    from eli.execution.effectors import registry
    out: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    for action, runs in registry.facet_values("runs").items():
        for task, args in runs.items():
            out[" ".join(task.lower().split())] = (action, dict(args or {}))
    return out


_GOAL = re.compile(r"^(?:execute|run)\s+(?:the\s+)?goal\b[\s:]*(.*)$", re.I | re.S)
_SHELL_PREFIX = re.compile(r"^(?:(?:execute|shell|terminal|run\s+in\s+(?:the\s+)?(?:shell|terminal))\s*:|\$\s|shell\s+cmd\s|(?=bash\s+[\w./~-]+\.sh\b)|bash\s)\s*(.+)$|^`([^`]+)`$", re.I | re.S)


def _plain_saying(said: str) -> str:
    """A saying without what does not tell it from another: capitals, "the", "your", the marks around it."""
    return " ".join(re.sub(r"\b(?:the|an?|your|please)\s+|\s+please$", "", " ".join(re.sub(r"['’]", "", str(said or "").lower()).replace("_", " ").split()).strip(" .!?`")).split())


@lru_cache(maxsize=1)
def _declared_sayings() -> Dict[str, Tuple[str, Dict[str, Any]]]:
    """{a saying as said: (its action, its arguments)}: the `whole` sayings the catalogue declares. A declared saying is
    the explicit way to ask, so it names an internal or explicit-only action too."""
    from eli.execution.effectors import registry
    return {_plain_saying(said): (action, dict(sayings[said]) if isinstance(sayings, dict) else {})
            for action, sayings in registry.facet_values("whole").items() for said in sayings}


@lru_cache(maxsize=1)
def _searched() -> Tuple[Dict[str, str], "re.Pattern"]:
    """({what is searched: the action that searches it}, the object of a search verb that names one and a query),
    from the catalogue's `searches`."""
    from eli.execution.effectors import registry
    things = {" ".join(t.lower().split()): a for a, ts in registry.facet_values("searches").items() for t in ts}
    alts = "|".join(sorted((r"\s+".join(map(re.escape, t.split())) for t in things), key=len, reverse=True)) or "(?!)"
    return things, re.compile(rf"^(?:through\s+|in\s+)?({alts})\s+(?:for|about)\s+(.+?)[\s.!?]*$", re.I)


def searched_in(cmd: "Command") -> Optional[Dict[str, Any]]:
    """The search of one of ELI's own stores a search command names ("search plugins for weather", "search my
    notes for budget"); None when it searches anything else (the web, for the frames)."""
    if "search" not in cmd.verbs:
        return None
    things, pattern = _searched()
    m = pattern.match(cmd.object.strip())
    if not m:
        return None
    action = things[" ".join(m.group(1).lower().split())]
    query = m.group(2).strip()
    return _mk(action, {"query": query}, 0.92, matched_by="parser.search_store", entities={"store": m.group(1), "query": query})


def web_search_told(text: str) -> Optional[Dict[str, Any]]:
    """The web search a sentence asks for, when it searches none of ELI's own stores."""
    cmd = read(text)
    if cmd is None or "search" not in cmd.verbs or searched_in(cmd) is not None:
        return None
    return _realise(next(f for f in FRAMES if f.name == "search"), cmd, strict=False)


def task_named(said: str) -> Optional[Dict[str, Any]]:
    """The action an instruction to run, start or do something carries out when that is one of ELI's own tasks ("run
    diagnostics", "do a mic check"); None when it names something else (an app, for the frames). A task that is a
    declared saying means ELI's own by itself, so it may be given a scope ("a full system audit of your memory"),
    unless its action takes one (a file audit of a folder)."""
    from eli.execution.effectors import registry
    told = _DOES_A_TASK.match(str(said or "").strip())
    if not told:
        return None
    thing = " ".join(_ARTICLE.sub("", _TASK_TAIL.sub("", told.group("task"))).lower().split())
    scoped = _TASK_SCOPE.sub("", thing)
    hit = _tasks().get(thing)
    if hit is None and _ELIS_SCOPE.search(thing[len(scoped):]) and _plain_saying(scoped) in _declared_sayings() and scoped in _tasks():
        if not set(registry.facets_of(_tasks()[scoped][0]).get("takes") or ()) - {"question"}:
            hit = _tasks()[scoped]
    if hit is None:
        return None
    action, args = hit
    return _mk(action, dict(args), 0.92, matched_by="parser.run_task", entities={"task": thing})


_OPEN_SAID_LAST = re.compile(r"^\W*(?P<name>[\w .+-]{2,40}?)\s+open[\s.!]*$", re.I)
_ADDRESSED = re.compile(r"^\W*(?:computer|assistant|vera|buddy)[\s,]+(?=\w)", re.I)


def route_command(text: str, raw: str, low: str, text_l: str, *, strict: bool = False,
                  literals: bool = True) -> Optional[Dict[str, Any]]:
    """A route for the command a sentence is, under the first frame that fits its parts. With
    `strict`, only what the parser is sure of, which runs before the rules: frames whose object is an
    atom. The verb frames that take any object (an app, a search, something to play) wait for the rules,
    and a catalogue phrase said whole has the last word over them (reading_order.py: catalogue_phrase).
    `literals=False` reads frames only. None leaves the sentence to the rules."""
    if echoes_elis_prompt(raw):
        return None
    raw = _ADDRESSED.sub("", raw)
    said_last = _OPEN_SAID_LAST.match(raw)
    if said_last and _known_by_name(said_last.group("name")):
        raw = f"open {said_last.group('name')}"
    from eli.execution.routing.apps import window_said
    from eli.execution.routing.lookups import looked_up
    from eli.execution.routing.making import made_in_code
    from eli.execution.routing.media import media_said
    from eli.execution.routing.own_things import device_told, own_thing
    from eli.execution.routing.screen import on_the_screen
    from eli.execution.routing.voices import voice_told
    named = own_thing(raw) or voice_told(raw) or made_in_code(raw) or volume_said(raw) or grid_said(raw) or clock_said(raw) or media_said(raw) or window_said(raw) or looked_up(raw) or device_told(raw) or on_the_screen(raw)
    if named:
        return named
    shell = _SHELL_PREFIX.match(str(raw or "").strip())
    if shell and (typed := str(shell.group(1) or shell.group(2)).strip().strip("`")):
        return _mk("SHELL_EXEC", {"cmd": typed}, 0.95, matched_by="parser.shell_prefix", entities={"cmd": typed})
    line = shell_line(raw)
    if line:
        return _mk("SHELL_EXEC", {"cmd": line}, 0.95, matched_by="parser.shell_line", entities={"cmd": line})
    here = searched_here(raw)
    if here:
        return here
    told = str(_instruction(raw) or raw)
    goal = _GOAL.match(told.strip())
    if goal:
        return _mk("EXECUTE_GOAL", {"goal": goal.group(1).strip()}, 0.95, matched_by="parser.goal")
    declared = next((found for words in (raw, told, _SHOW_ME.sub("", told), _OF_ELIS.sub("", told), _WHAT_IS_YOUR.sub("", told))
                     if (found := _declared_sayings().get(_plain_saying(words)))), None)
    if declared:
        from eli.execution.effectors import registry
        action, args = declared
        if "question" in (registry.facets_of(action).get("takes") or ()):
            args = {**args, "question": raw}
        return _mk(action, args, 0.92, matched_by="parser.saying", entities={"said": raw})
    task = task_named(_instruction(raw) or "")
    if task is not None:
        return task
    cmd = read(raw)
    if cmd is None:
        return None if strict or not literals else _literal(_instruction(raw) or raw)
    phrase = None if strict else _literal(cmd.text)
    named = phrase if literals else None
    stored = searched_in(cmd)
    if stored is not None:
        return stored
    pronoun = bool(_PRONOUN.match(_AGAIN.sub("", cmd.object).strip()))
    for frame in FRAMES:
        known = frame.name == "open_app" and _known_by_name(cmd.object)
        if frame.verb not in cmd.verbs or (strict and not (frame.strict or pronoun or known)):
            continue
        if not frame.strict and _names_another_action(cmd, frame.action):
            continue
        hit = _realise(frame, cmd, strict=strict)
        if hit is not None:
            if phrase is not None and phrase["action"] != hit.get("action"):
                return named
            return hit
    return named


def route_command_tail(text: str, raw: str, low: str, text_l: str) -> Optional[Dict[str, Any]]:
    """The verb frames after the rules: what they left. A catalogue phrase said whole has the last word (reading_order.py)."""
    line = shell_line(raw, any_program=True)
    if line and not re.search(r"\b(?:script|function|program|code)\b", line, re.I):
        return _mk("SHELL_EXEC", {"cmd": line}, 0.95, matched_by="parser.shell_line", entities={"cmd": line})
    from eli.execution.routing.apps import done_by_hand
    return route_command(text, raw, low, text_l, literals=False) or done_by_hand(raw)


_ASKS_FOR_IT = re.compile(r"^\W*(?:what|which|where|who|how\s+(?:many|much)|show|list|print|tell\s+me|give\s+me|analy[sz]e|"
                          r"count|(?:the\s+)?(?:total\s+)?number\s+of)\b", re.I)
_TOLD_TO_REPORT = re.compile(r"\byou\s+(?:(?:need|have|ought)\s+to|should|must)\s+(?:show|list|print|tell\s+me|give\s+me|analy[sz]e|count)\b[^.?!]*", re.I)
_WHOSE = {"your": r"(?:your|the|in)", "my": r"my", "own": r"your(?:\s+own)?"}


_HOW_MANY = r"(?:how\s+many(?:\s+of)?|(?:the\s+)?(?:total\s+)?(?:number|count)\s+of|^\W*count)\s+(?:(?:your|the|my)\s+)?(?:stored\s+)?"
_SOMEONE_ELSE = re.compile(r"\b(?:a|an|someone|somebody|people|person|persons|human|humans|brains?|he|she|they|"
                           r"his|her|their|its)\b", re.I)


@lru_cache(maxsize=1)
def _reported_things() -> Tuple[Tuple["re.Pattern", str, Dict[str, Any]], ...]:
    """(the thing as said, its action, its arguments) for every declared report thing and counted thing, the
    longest first."""
    from eli.execution.effectors import registry
    things = []
    for action, reports in registry.facet_values("reports").items():
        for thing, args in reports.items():
            whose, _, noun = thing.partition(" ")
            said = r"\s+".join(re.escape(w) for w in noun.split())
            asked = rf"\b{_WHOSE[whose]}\s+{said}\b"
            if whose == "your" and noun.endswith("s"):
                asked += rf"|^\W*(?:what|which)\s+{said}\s+(?:have|do|did)\s+you\b"
            things.append((len(noun), re.compile(asked, re.I), action, dict(args)))
    for action, counts in registry.facet_values("counts").items():
        for noun, args in counts.items():
            said = r"\s+".join(re.escape(w) for w in noun.split())
            things.append((len(noun) + 1, re.compile(rf"\b{_HOW_MANY}{said}\b", re.I), action, {**args, "_counted": True}))
    return tuple((p, a, args) for _n, p, a, args in sorted(things, key=lambda t: -t[0]))


_OF_ITSELF = (r"(?:\s+(?:(?:at\s+)?(?:all|anything)|about\s+yourself|from\s+(?:(?:your|the|any)\s+)?(?:\w+\s+)?(?:mistakes?|failures?|"
              r"errors?|experience|it|them|that)|lately|recently|so\s+far|over\s+time|today|yet|(?:this|last|the\s+last)\s+[\w\s]+))*\s*[?.!]*$")


@lru_cache(maxsize=1)
def _own_changes() -> Tuple[Tuple["re.Pattern", str, Dict[str, Any]], ...]:
    """(what ELI has done to itself as a question says it, the action that reports it, its arguments), from `changed`."""
    from eli.execution.effectors import registry
    return tuple((re.compile(r"^\W*(?:(?:so|and|ok|okay|well|hey|eli)\W+)*(?:(?:what|how)\s+(?:\w+\s+)?)?(?:have|are|did|were)\s+you\s+"
                             r"(?:(?:been|just|actually|really|even|ever)\s+)*" + r"\s+".join(verb.split()) + _OF_ITSELF, re.I),
                  action, dict(args)) for action, verbs in registry.facet_values("changed").items() for verb, args in verbs.items())


_HOW_IT_WORKS = re.compile(r"\bhow\s+(?!many\b|much\b)[^.?!]*?\b(?:works?|working|functions?|operates?|"
                           r"is\s+(?:built|made|structured|organi[sz]ed|laid\s+out))\b", re.I)
_WHAT_YOU_KNOW = re.compile(r"^\W*what\s+(?:do|did|else\s+do)\s+you\s+(?:know|remember|recall)\b", re.I)
_WHERE_KEPT = re.compile(r"^\W*where\b.*\b(?:stored|kept|saved|held|comes?\s+from|written)\b"
                         r"|^\W*(?:which|what)\s+(?:files?|folders?|db|databases?|tables?)\b", re.I)


_A_SUM = re.compile(r"^(?:(?:and|so|ok|eli|please|what(?:'?s|\s+is)?|how\s+much\s+is|calculate|compute|solve|work\s+out|"
                    r"tell\s+me|the\s+sum(?:\s+of)?)\b[\s,:]*)*(?P<sum>(?=.*\d)(?:[\d\s.,+*^×÷()/−√²³°%-]|x\b|percent\b|of\b|deg(?:rees?)?\b|"
                    + "|".join(rf"{name}\b" for name in re.findall(r"[a-z]\w+", IN_WORDS)) + r")+?)\s*[=?.!]*$", re.I)


def sum_asked(text: str) -> str:
    """The sum a message asks for, as the calculator reads it; "" when it is none."""
    found = _A_SUM.match(" ".join(str(text or "").split()))
    if not found:
        return ""
    said = as_written(re.sub(r"\s[x×]\s", " * ", found.group("sum"), flags=re.I))
    return said if re.search(r"[+*]|\s[-/]\s|\w\(", said) and worked_out(said) is not None else ""


def route_report_question(text: str, raw: str, low: str, text_l: str) -> Optional[Dict[str, Any]]:
    """The report a question asks for, by the thing it names in the sentence that asks; None when it names none,
    or things of two reports, or asks where a thing is kept."""
    from eli.runtime.command_splitter import sentences
    whole = " ".join(str(raw or text or "").split())
    if asked := sum_asked(whole):
        return _mk("CALCULATE", {"sum": asked}, 0.97, matched_by="parser.sum", entities={"said": whole})
    said = (sentences(whole) or [whole])[0]
    for asked, action, args in _own_changes():
        if asked.match(said):
            return _mk(action, {**args, "question": whole}, 0.9, matched_by="parser.own_change", entities={"said": said})
    if not _ASKS_FOR_IT.match(whole):
        told = _TOLD_TO_REPORT.search(whole)
        if not told:
            return None
        said = told.group(0)
    if _WHERE_KEPT.search(said) or _HOW_IT_WORKS.search(said) or _WHAT_YOU_KNOW.match(said):
        return None
    found = [(m, action, {k: v for k, v in args.items() if k != "_counted"})
             for pattern, action, args in _reported_things()
             for m in [pattern.search(said)] if m and not (args.get("_counted") and _SOMEONE_ELSE.search(said, m.start()))
             and not re.match(r"\s+(?:of|for)\b", said[m.end():], re.I)]
    if len({a for _, a, _ in found}) > 1:
        found = [f for f in found if not re.search(r"\b(?:in|from|inside)\s*$", said[:f[0].start()], re.I)
                 and not f[0].group(0).lower().startswith("in ")]
    hits = [(action, args) for _, action, args in found]
    if not hits or len({a for a, _ in hits}) > 1:
        return None
    action, args = hits[0]
    return _mk(action, {**args, "question": whole}, 0.9, matched_by="parser.report", entities={"said": said})


_WHY = re.compile(r"\b(?:why|how\s+come|where\s+(?:do|did|does)\s+you\s+(?:keep\s+)?get\w*)\b", re.I)
_REPORT_ASK = re.compile(r"^\W*(?:what|which|how\s+(?:many|much|fast|hot)|show|list|print|tell\s+me|give\s+me|provide|check|report)\b",
                         re.I)
_ADDRESSES_ELI = re.compile(r"\b(?:you|your|you'?re|yourself|eli)\b", re.I)
_HOW_TO = re.compile(r"^\W*how\s+(?:can|could|do|would|should|might)\s+(?:we|i|you)\b", re.I)
_A_REQUEST = re.compile(r"^\W*(?:(?:can|could|would|will)\s+you|please)\b(?!\s+(?:be|tell|explain|say))", re.I)
_OTHER_LAYERS = re.compile(r"\b(?:image|photo|photoshop|after\s?effects|composit\w*|design|canvas|css|z-index|onion\s?skin)\b",
                           re.I)
_A_GPU_WORD = re.compile(r"\b(?:gpus?|vram|cuda|nvidia|(?:graphics|video)\s+(?:cards?|memory|ram))\b", re.I)
_BRUSHED_OFF = re.compile(r"\b(?:i\s+don'?t\s+care|don'?t\s+care\s+about|not\s+asking\s+about|forget\s+(?:that|it)|"
                          r"never\s?mind|i\s+know\s+that|not\s+what\s+i\s+(?:asked|meant|said))\b", re.I)
_WHICH_MODEL = re.compile(r"\b(?:what|which)(?:'s|\s+is|\s+are)?\s+(?:(?:the|your|this|that|current|new)\s+)*models?\b"
                          r"(?!\s+(?:of|for|should|would|do\s+i))"
                          r"|\bwhat\s+(?:are\s+you|is\s+eli)\s+(?:actually\s+|really\s+)?running(?:\s+on)?\b", re.I)
_A_STATE_ASKED = re.compile(r"\b(?:using|use|used|running|run|loaded|load|free|available|enabled|active|offload\w*|on)\b",
                            re.I)
_YES_NO = re.compile(r"^\W*(?:is|are|am|was|were|do|does|did|have|has)\b", re.I)
_A_STATE_NOUN = re.compile(r"\b(?:status|stats|usage|temperature|temp|diagnostics?|info|details)\b", re.I)
_JOINING = re.compile(r"\b(?:and|or|plus|the|my|your|its|this|of|current|now|please|is|are|s|a|an)\b|[^\w\s]+", re.I)
_FEELING = re.compile(r"\b(?:feel|feels|feeling|feelings)\b", re.I)
_CLAUSE = re.compile(r"\s*[,;:—–]\s*|\s+-\s+")
_QUOTE_MARK = re.compile(r"[\"\u201c\u201d]")


def outside_quotes(text: str) -> str:
    """The utterance with quoted passages removed: what the user asked.

    Quoting ELI's own words back is a conversational move, not a request to run whatever those words
    mention. Anything left empty (the message was only a quote) falls back to the whole text, so a bare
    quote still routes."""
    stripped = re.sub(r"[\"\u201c\u201d][^\"\u201c\u201d]{12,}?[\"\u201c\u201d]", " ", str(text or ""))
    return stripped if stripped.strip() else str(text or "")


def _only_names(q: str, words: "re.Pattern") -> bool:
    """`q` is nothing but things whose state is asked ("gpu status and temperature?", "nvidia-smi")."""
    return bool(words.search(q)) and not _JOINING.sub(" ", _A_STATE_NOUN.sub(" ", words.sub(" ", q))).strip()


@lru_cache(maxsize=1)
def _runtime_words() -> Tuple[Dict[str, List[Tuple["re.Pattern", Dict[str, Any]]]], Dict[str, "re.Pattern"], str]:
    """({action: [(a thing it reports the state of, the arguments for it)]}, {action: what it explains}, every
    thing whose state is reported, as one pattern's alternatives) from the catalogue."""
    from eli.execution.effectors import registry

    def alts(words) -> List[str]:
        return sorted((r"\s+".join(map(re.escape, w.split())) for w in words), key=len, reverse=True)

    def pattern(words) -> "re.Pattern":
        return re.compile(r"\b(?:" + "|".join(alts(words)) + r")\b", re.I)
    held = registry.facet_values("state_of")
    states = {a: [(pattern([w]), dict(held[a][w] or {})) for w in sorted(held[a], key=len, reverse=True)] for a in held}
    every = "|".join(alts(w for words in held.values() for w in words))
    return states, {a: pattern(w) for a, w in registry.facet_values("explains").items()}, every


def asks_what_eli_meant(text: str) -> bool:
    """Whether a message asks ELI to explain something it said: not a runtime-diagnostics request, even when it
    quotes words like "context window" or "max_tokens". Ungated, "can you explain what you meant by 'the context
    window was full of noise'?" got a raw runtime dump. "why did you take 20 minutes" is a real diagnostic."""
    low = str(text or "").lower()
    return bool(
        re.search(r"\b(can|could|would)\s+you\s+explain\b", low)
        or re.search(r"\bexplain\s+(what\s+you\s+meant|that|this|your\s+(?:last|previous|prior)\s+(?:reply|answer|response|point))\b", low)
        or re.search(r"\bwhat\s+(?:do|did)\s+you\s+mean\b", low)
        or (re.search(r"\byou\s+(?:said|told\s+me|claimed|mentioned|wrote|meant)\b", low)
            and re.search(r"\b(explain|clarify|mean|what)\b", low))
    ) and not re.search(r"\b(audit|diagnos|prove|proof|\bscan\b)\b", low)


def this_one(term: str, low: str) -> bool:
    """Whether a thing is named as the one in front of us ("the context window", "my batch size"): ELI's own.
    "a context window", "the biggest context window" and "the context window of llama 3" are anyone's or the
    named one's. `term` is a pattern."""
    for m in re.finditer(rf"\b(?:the|my|our|your|this)\s+(?:current\s+)?(?:{term})\b", low, re.I):
        if not re.match(r"\s+(?:of|for)\b", low[m.end():], re.I):
            return True
    return False


def _opens_a_question(clause: str) -> bool:
    return bool(_A_QUESTION.match(clause) or _REPORT_ASK.match(clause) or _WHY.match(clause))


def _questions(text: str) -> List[Tuple[str, bool]]:
    """What `text` asks, sentence by sentence: [(the question, whether it is asked in a question's form)]. A
    sentence asks from its first clause that opens as a question or a request for a report to its end ("okay
    fine, but you have two cards, why were none of the layers loaded?" asks "why were none ..."); one ending in
    "?" with no such clause is a short question that is only the thing asked ("gpu status and temperature?")."""
    from eli.runtime import command_splitter as splitter
    out = []
    for part in splitter.sentences(text) or [text]:
        lead = splitter._LEAD.sub("", part, count=1).strip()
        clauses = [c for c in _CLAUSE.split(lead) if c.strip()]
        for i, clause in enumerate(clauses):
            if _opens_a_question(clause) or (_WHY.search(clause) and part.rstrip().endswith("?")):
                out.append((", ".join(clauses[i:]).strip(), True))
                break
        else:
            if part.rstrip().endswith("?"):
                out.append((lead, False))
    return out


def route_runtime_question(text: str, raw: str, low: str, text_l: str) -> Optional[Dict[str, Any]]:
    """A question about this machine's runtime or ELI's speed: why ELI is as it is goes to the action that
    explains it from the runtime, in words; a state asked goes to the report that holds it (the GPU's, or the
    whole runtime's when more than the GPU is asked). The last question asked is read, words in quotes left out;
    None for any other message."""
    said = " ".join(str(raw or text or "").split())
    if _BRUSHED_OFF.search(said) or asks_what_eli_meant(said):
        return None
    states, explains, every = _runtime_words()
    if not states or not explains:
        return None
    explaining = next(iter(explains))
    every_state = re.compile(rf"\b(?:{every})\b", re.I)

    def named_in(q: str) -> Dict[str, Dict[str, Any]]:
        """{action: the arguments of the first thing of its asked in q}"""
        out = {}
        for action, words in states.items():
            hit = next((args for word, args in words if word.search(q)), None)
            if hit is not None:
                out[action] = hit
        return out

    asked = _QUOTE_MARK.sub(" ", outside_quotes(said))
    if _only_names(asked, every_state):
        named = named_in(asked)
        if list(named) == ["GPU_STATUS"]:
            return _mk("GPU_STATUS", {"question": said, **named["GPU_STATUS"]}, 0.9,
                       matched_by="parser.runtime_state", entities={"asked": asked.strip()})
    for q, formed in reversed(_questions(asked)):
        if _A_REQUEST.match(q) or _FEELING.search(q):
            continue
        named = named_in(q)
        if "GPU_STATUS" in named and _OTHER_LAYERS.search(q) and not _A_GPU_WORD.search(q):
            del named["GPU_STATUS"]
        speed = any(words.search(q) for words in explains.values())
        about_eli = (bool(_ADDRESSES_ELI.search(q)) or this_one(every, q)
                     or _only_names(_REPORT_ASK.sub(" ", q, count=1), every_state))
        if not about_eli and (speed or set(named) - {"GPU_STATUS"} or _WHICH_MODEL.search(q)):
            from eli.execution.route_contracts import asks_about_eli
            about_eli = asks_about_eli(said)
        which_model = bool(_WHICH_MODEL.search(q)) and (about_eli or bool(_A_STATE_ASKED.search(q)))
        if which_model:
            named.setdefault("RUNTIME_STATUS", {})
        why = _WHY.search(q)
        asked_why = named_in(q[why.start():]) if why else {}
        if formed and ((why and asked_why and (about_eli or "GPU_STATUS" in asked_why))
                       or (speed and (about_eli or _HOW_TO.match(q)))):
            return _mk(explaining, {"question": said, "diagnostic_focus": "inference_runtime"}, 0.9,
                       matched_by="parser.runtime_why", entities={"asked": q})
        if why and not asked_why and not speed:
            continue
        if not formed and not _only_names(q, every_state):
            continue
        if formed and _YES_NO.match(q) and not _A_STATE_ASKED.search(q):
            continue
        if not named or ("GPU_STATUS" not in named and not about_eli and not which_model):
            continue
        if len(named) == 1:
            ((one, args),) = named.items()
            how = "parser.runtime_model" if which_model else "parser.runtime_state"
            return _mk(one, {"question": said, **args}, 0.9, matched_by=how, entities={"asked": q})
        return _mk("RUNTIME_STATUS", {"question": said}, 0.9, matched_by="parser.runtime_state", entities={"asked": q})
    return None


__all__ = ["Command", "searched_in", "task_named", "asks_what_eli_meant", "this_one", "outside_quotes", "FRAMES", "Frame", "SAID_FOR", "clock_time", "duration_seconds", "in_digits", "last_object",
           "talk", "read_as_talk", "reacts_to_supplied", "is_identity_depth_followup", "asks_to_go_on",
           "place_referred_to", "volume_said", "what_was_played", "literals", "read", "route_command",
           "catalogue_phrase", "echoes_elis_prompt", "asking_the_rules", "route_command_tail",
           "route_report_question", "route_runtime_question"]
