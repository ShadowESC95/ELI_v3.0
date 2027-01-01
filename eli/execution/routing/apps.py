"""What is said to windows, tabs and apps that are open: focus, minimise, maximise, tile, restore, close, and the browser's tabs. Opening
one is the parser's open frame (command_parser). A message is read here only when the whole of it is such a command, and a name is an app's
only when it can be one: "raise the roof", "switch to research mode", "exit status 1" and "close the door" are left alone."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from eli.execution.routing._helpers import _mk
from eli.execution.routing.email_asked import email_to_write
from eli.execution.routing.command_parser import (_in_ordinary_words, _instruction, _known_by_name, _names_another_action, last_object,
                                                  names_an_app, read)

_OF_THE_BROWSER = r"(?:\s+(?:in|on|of)\s+(?:the\s+|my\s+)?(?:\w+\s+)?browser)?"
_GO = r"(?:(?:go|switch|move|jump|skip|change)\s+(?:back\s+)?(?:to\s+)?)?(?:the\s+)?"
_IN_FRONT = r"(?:(?:the|this|that|my|current)\s+)*(?:window|this|it|that|current)"
_EVERY = r"(?:(?:all|my|the|of|every)\s+)*"

_WHOLE: Tuple[Tuple["re.Pattern", str, Dict[str, Any]], ...] = tuple((re.compile(rf"^(?:{said})$", re.I), action, args) for said, action, args in (
    (rf"{_GO}next\s+(?:browser\s+)?tab{_OF_THE_BROWSER}", "KEYBOARD", {"key": "ctrl+tab"}),
    (rf"{_GO}(?:previous|prev|last)\s+(?:browser\s+)?tab{_OF_THE_BROWSER}|go\s+back\s+(?:a|one)\s+tab", "KEYBOARD", {"key": "ctrl+shift+tab"}),
    (rf"(?:close|closed|exit|quit|kill|shut)\s+(?:(?:the|this|that|my|current)\s+)*(?:browser\s+)?tab{_OF_THE_BROWSER}", "KEYBOARD", {"key": "cmdorctrl+w"}),
    (rf"(?:(?:open|make|start|give\s+me|i\s+(?:need|want))\s+)?(?:a\s+)?(?:new|another)\s+(?:browser\s+)?tab{_OF_THE_BROWSER}|open\s+(?:a\s+)?tab",
     "KEYBOARD", {"key": "cmdorctrl+t"}),
    (rf"optimi[sz]e\s+(?:my\s+|the\s+)?screen|(?:tile|arrange|organi[sz]e|tidy(?:\s+up)?|fit)\s+{_EVERY}windows?(?:\s+(?:on|to)\s+(?:the\s+|my\s+)?screen)?",
     "TILE_WINDOWS", {}),
    (rf"(?:minimi[sz]e|hide)\s+(?:everything|{_EVERY}(?:windows|apps))|minimi[sz]e\s+all|show\s+(?:me\s+)?(?:the\s+|my\s+)?desktop|clear\s+(?:the\s+|my\s+)?screen",
     "MINIMISE_ALL", {}),
    (rf"minimi[sz]e(?:\s+{_IN_FRONT})?", "MINIMISE_WINDOW", {}),
    (rf"(?:maximi[sz]e|full\s?screen)(?:\s+{_IN_FRONT})?|make\s+{_IN_FRONT}\s+full\s?screen|go\s+full\s?screen", "MAXIMISE_WINDOW", {}),
    (rf"(?:restore|unminimi[sz]e|bring\s+back)\s+(?:everything|all|{_EVERY}windows?)", "RESTORE_WINDOWS", {}),
    (rf"{_GO}next\s+window|switch\s+windows?|cycle\s+(?:through\s+)?(?:the\s+|my\s+)?windows?", "NEXT_WINDOW", {}),
    (rf"{_GO}(?:previous|prior|last)\s+window", "PREVIOUS_WINDOW", {}),
    (rf"{_GO}(?:next|right)\s+(?:workspace|desktop)|(?:workspace|desktop)\s+right|switch\s+(?:workspaces?|desktops?)", "SWITCH_WORKSPACE", {"direction": "right"}),
    (rf"{_GO}(?:previous|prior|last|left)\s+(?:workspace|desktop)|(?:workspace|desktop)\s+left", "SWITCH_WORKSPACE", {"direction": "left"}),
))
_WORKSPACE_NUMBER = re.compile(rf"^(?:{_GO}|open\s+)(?:workspace|desktop)\s+(?:number\s+)?(?P<n>\d)$", re.I)
_TAB_WITH = re.compile(r"^(?:open|show|find|get|focus|bring\s+up)\s+(?:me\s+)?(?:the\s+|my\s+)?tab\s+(?:with|for|of|about|called|named|showing)\s+(?P<name>\S.*)$", re.I)
_TO_A_TAB = re.compile(r"^(?:focus(?:\s+on)?|bring\s+up|raise|(?:go|change|move|switch|jump)\s+(?:over\s+)?to)\s+(?P<name>\S.*?\s+tab(?:\s+(?:in|on|of)\s+.+)?)$", re.I)

_FOCUS = re.compile(r"^(?:focus(?:\s+on)?|switch\s+(?:over\s+)?to|jump\s+to|go\s+over\s+to|raise|activate)\s+(?P<name>\S.*)$", re.I)
_MINIMISE = re.compile(r"^(?:minimi[sz]e|hide)\s+(?P<name>\S.*)$", re.I)
_MAXIMISE = re.compile(r"^(?:maximi[sz]e|full\s?screen)\s+(?P<name>\S.*)$|^make\s+(?P<made>\S.*?)\s+(?:full\s?screen|maximi[sz]ed|as\s+big\s+as\s+(?:possible|it\s+goes))$", re.I)
_CLOSE = re.compile(r"^(?P<verb>force\s+(?:close|quit)|close(?:\s+down)?|closed|quit|exit|kill|shut(?:\s+down)?|terminate|end)\s+(?P<name>\S.*)$", re.I)
_SAID_AS_AN_APP = re.compile(r"\s+(?:window|app|application|program)$", re.I)
_NOT_AN_APP_NAME = re.compile(r"^(?:(?:status|code|error|line|page|step|with|on)\b.*|\d+|.*\b(?:mode|thought|profile|persona|voice|self|selves|myself|yourself|himself|herself|"
                              r"itself|ourselves|themselves|you|me|him|her|us|them|someone|everyone|people)|(?:.*\s)?workspaces?(?:\s.*)?)$", re.I)


def _an_app(said: str) -> Tuple[str, bool]:
    """(the app or window a phrase names, whether it is one of the browser's tabs); ("", False) when it names none. A thing said in
    ordinary words ("the door", "enough") is an app only when one of that name is installed, or it is said to be one ("the drawing app")."""
    from eli.execution.media_runtime import player_named
    from eli.execution.portable_intent_contract import site_named, window_target
    phrase = str(said or "").strip(" .,!?;:")
    to = window_target(phrase)
    name = re.sub(r"^(?:a|an)\s+", "", to["name"], flags=re.I)
    if not name or _NOT_AN_APP_NAME.match(name):
        return "", False
    if to.get("tab") or _known_by_name(name) or site_named(name) or player_named(name):
        return name, bool(to.get("tab"))
    if not names_an_app(name):
        return "", False
    if _in_ordinary_words(name) and not _SAID_AS_AN_APP.search(phrase):
        return "", False
    return name, False


_UP_OR_NOT = r"(?:open(?:ed)?|running|up\s+and\s+running|closed|shut(?:\s+down)?|not\s+(?:open|running))"
_WHEN_NOW = r"(?:\s+(?:right\s+now|now|at\s+(?:the|this)\s+moment|currently|yet|still|already|again|here|or\s+not|on\s+(?:my|this|the)\s+(?:\w+\s+)?(?:computer|laptop|pc|mac|machine|desktop)))*"
_ASKED_OF_AN_APP = re.compile(
    rf"^(?:(?:is|are|isn't|aren't|was)\s+(?P<is>\S.*?)\s+(?:(?:still|currently|already|even|actually|now)\s+)*{_UP_OR_NOT}(?:\s+or\s+(?:is\s+it\s+)?{_UP_OR_NOT})?"
    rf"|(?:do\s+i\s+(?:still\s+)?have|have\s+i\s+(?:still\s+)?got)\s+(?P<have>\S.*?)\s+(?:open|running)"
    rf"|(?:did|has|have)\s+(?P<did>\S.*?)\s+(?:actually\s+)?(?:open(?:ed)?|close[d]?|start(?:ed)?|launch(?:ed)?|shut(?:\s+down)?))"
    rf"{_WHEN_NOW}$", re.I)
_KEPT_IN_AN_APP = re.compile(r"^(?:the|my|your|a|an|any|these|those)\s+(?:files?|music|e?mails?|photos?|pictures?|videos?|documents?|notes?|songs?)$", re.I)
_LEADS = re.compile(r"^(?:(?:so|and|but|ok(?:ay)?|hey|wait|well|no|eli|please|hold\s+on)\b[\s,!.]*|(?:can|could)\s+you\s+(?:tell\s+me|check|see)\s+(?:if|whether)\s+|(?:check|tell\s+me|do\s+you\s+know)\s+(?:if|whether)\s+)+", re.I)
_PUT_FIRST = re.compile(r"^(?P<name>\S.*?)\s+(?P<is>is|are)\s+(?P<how>.+)$", re.I)


def app_state_asked(text: str) -> Optional[Dict[str, Any]]:
    """The route for a question whether an app is open or running ("is spotify open or closed at this moment?"), or None. The
    answer is what runs now, so it is never left to the talk."""
    from eli.execution.media_runtime import player_named
    from eli.runtime.command_splitter import sentences
    said = " ".join(str(text or "").split())
    if len(sentences(said)) != 1:
        return None
    bare = said.strip(" .,!?:;")
    asked = _LEADS.sub("", bare)
    indirect = re.search(r"\b(?:if|whether)\s+$", bare[:len(bare) - len(asked)], re.I)
    first = _PUT_FIRST.match(asked) if indirect else None
    m = _ASKED_OF_AN_APP.match(f"{first['is']} {first['name']} {first['how']}" if first else asked)
    if not m:
        return None
    names = [n for n in re.split(r"\s*(?:,|&|\band\b|\bor\b)\s*", next(g for g in m.groupdict().values() if g)) if n]
    if any(_KEPT_IN_AN_APP.match(n) for n in names):
        return None
    if any(re.fullmatch(r"it|that|this(?:\s+one)?", n, re.I) for n in names):
        names = [last_object() if re.fullmatch(r"it|that|this(?:\s+one)?", n, re.I) else n for n in names]
    known = [found for n in names if (found := _an_app(n)[0]) and (player_named(found) or _here(found))]
    if not known or len(known) != len(names):
        return None
    return _mk("APP_STATUS", {"name": " and ".join(known)}, 0.96, matched_by="parser.app_status")


_OPEN_OR_SHUT = re.compile(r"\b(?:open|clos|shut|quit|run|launch|start)\w*", re.I)


def apps_spoken_of(text: str) -> List[str]:
    """The apps a message about something opening, closing or running names, by the names they are known by here."""
    from eli.perception.reply_language import is_an_english_word
    from eli.system.portable_app_control import installed_names
    said = str(text or "")
    if not _OPEN_OR_SHUT.search(said):
        return []
    here = installed_names()
    first_words = {n.split()[0] for n in here}

    def an_app(some: List[str]) -> bool:
        name = " ".join(some).lower()
        if all(is_an_english_word(w.lower()) for w in some):
            return (len(some) > 1 and name in here) or (
                _known_by_name(name) and re.search(rf"\b{re.escape(name)}\s+(?:is|isn|was|wasn|has|hasn)\b", said, re.I) is not None)
        return name in here or _known_by_name(name) or (len(some) == 1 and name in first_words)

    longest = max((len(n.split()) for n in here), default=1)
    words, found, at = re.findall(r"[\w+.-]*\w", said), [], 0
    while at < len(words):
        name = next((" ".join(words[at:at + n]) for n in range(min(longest, len(words) - at), 0, -1) if an_app(words[at:at + n])), "")
        if name and name.lower() not in (f.lower() for f in found):
            found.append(name)
        at += len(name.split()) or 1
    return found


def apps_line(text: str) -> str:
    """What runs now of the apps a message speaks of, for the reply to go by, or ""."""
    from eli.system.portable_app_control import app_state
    states = [app_state(name) for name in apps_spoken_of(text)]
    known = [f"{s['name']} is {'running' if s['running'] else 'not running (it is closed)'}" for s in states if s["running"] is not None]
    return "\nRIGHT NOW, read from this computer: " + "; ".join(known) + "." if known else ""


def _app_by_name(name: str) -> bool:
    from eli.system.portable_app_control import installed_by_name
    return _known_by_name(name) or installed_by_name(name)


def _here(name: str) -> bool:
    """Whether an app or a program of this name is on this computer."""
    from eli.utils.programs import find_program
    return _app_by_name(name) or bool(" " not in name and find_program(name))


_SOMEBODY = r"(?!(?:me|us|you|yourself|it|this|that|them|these|those|what|how|in|with|to|about|by|as|from)\b)[\w'@.+-]+"
_SENT = r"e-?mails?|mails?|messages?|texts?|dms?|letters?|invit(?:e|ation)s?|repl(?:y|ies)|links?|photos?|pictures?|files?|documents?|reports?|notes?|pdfs?|[\w-]+\.\w{2,4}"
_BY_HAND = re.compile(
    rf"^(?:(?:reply|respond|write\s+back|get\s+back)\s+to\s+(?:{_SOMEBODY}|(?:this|that)\s+\w+)\b"
    rf"|(?:e-?mail|text|message|dm)\s+(?:my\s+|the\s+)?{_SOMEBODY}(?:\s+{_SOMEBODY})?(?:\s+(?:that|saying|about|to|asking|and|with|the|my|a|an)\b|$)"
    rf"|(?:send|forward|e-?mail|text|message|dm)\s+(?:\S+\s+){{0,6}}?(?:{_SENT}|it|this|that|them)\s+(?:\S+\s+){{0,4}}?(?:on\s+)?to\s+{_SOMEBODY}"
    rf"|send\s+(?:my\s+|the\s+)?{_SOMEBODY}(?:\s+{_SOMEBODY})?\s+(?:an?|the|my|this|that)\s+(?:\S+\s+){{0,3}}?(?:{_SENT})\b"
    r"|(?:attach|upload|submit)\s+(?:(?:the|my|a|an|this|that|these|those)\s+\S|(?:it|them)\s+to\b)"
    r"|fill\s+(?:in|out)\s+(?:the|my|a|an|this|that|these|those|it)\b"
    r"|(?:sign|log)\s+(?:me\s+)?in(?:\s+to|to)\s+\S)", re.I)
_ON_THE_SCREEN = re.compile(r"\bon\s+(?:the|my|this)\s+(?:screen|page)\b|\b(?:that|which)\s+is\s+open\b|\bin\s+(?:the|this)\s+(?:open|current)\s+\w+", re.I)


def done_by_hand(text: str) -> Optional[Dict[str, Any]]:
    """The route for what a person does inside an app and ELI has no command for: write to somebody, send or attach
    something, fill in a form, sign in ("text editor" is a thing). A task to work out, or work on the screen when that is where it is said to be.
    Text given with it after a colon is to be answered in the chat ("reply to this message: ...")."""
    told = str(_instruction(" ".join(str(text or "").split())) or "")
    if (mail := email_to_write(told)) and not _ON_THE_SCREEN.search(told):
        return mail
    from eli.perception.reply_language import is_an_english_word
    noun = re.fullmatch(r"(?:e-?mail|text|message|dm)\s+(\w+)[.!?]*", told, re.I)
    if not _BY_HAND.match(told) or noun and is_an_english_word(noun.group(1).lower()) or re.match(r"[^:]{0,60}\b(?:this|that|following)\b[^:]{0,30}:", told):
        return None
    if _ON_THE_SCREEN.search(told):
        return _mk("COMPUTER_USE", {"goal": told}, 0.9, matched_by="parser.done_by_hand", entities={"goal": told})
    return _mk("EXECUTE_GOAL", {"goal": told}, 0.9, matched_by="parser.done_by_hand", entities={"goal": told})


def window_said(text: str) -> Optional[Dict[str, Any]]:
    """The route for a message that does something to a window, a tab or an app that is open, or None."""
    from eli.execution.portable_intent_contract import site_named
    from eli.runtime.command_splitter import sentences, without_correction_lead
    raw = str(text or "").strip()
    if len(sentences(raw)) > 1:
        return None
    told = " ".join((_instruction(raw) or _instruction(without_correction_lead(raw))).split()).strip(" .,!?:;")
    if not told:
        return None

    def go(action: str, by: str, **args: Any) -> Dict[str, Any]:
        return _mk(action, args, 0.95, matched_by=f"parser.{by}", entities={"said": told, **{k: v for k, v in args.items() if k == "name"}})

    for said, action, args in _WHOLE:
        if said.match(told):
            return go(action, action.lower(), **args)
    m = _WORKSPACE_NUMBER.match(told)
    if m:
        return go("SWITCH_WORKSPACE", "switch_workspace", number=int(m.group("n")))
    m = _TAB_WITH.match(told)
    if m:
        return go("FOCUS_APP", "focus_tab", name=m.group("name").strip(), tab=True)
    m = _TO_A_TAB.match(told) or _FOCUS.match(told)
    if m:
        name, tab = _an_app(m.group("name"))
        return go("FOCUS_APP", "focus_app", name=name, **({"tab": True} if tab else {})) if name else None
    for pattern, action in ((_MINIMISE, "MINIMIZE_APP"), (_MAXIMISE, "MAXIMISE_WINDOW")):
        m = pattern.match(told)
        if m:
            name, _tab = _an_app(m.group("name") or (m.groupdict().get("made") or ""))
            return go(action, action.lower(), name=name, target=name) if name else None
    m = _CLOSE.match(told)
    if not m:
        return None
    if re.fullmatch(r"(?:it|that|this)(?:\s+(?:one|app|window))?", m.group("name"), re.I):
        name = last_object()
        return go("CLOSE_APP", "close_app", name=name, target=name) if name else None
    cmd = read(told)
    if cmd is not None and "power" in cmd.verbs:
        return None
    name, _tab = _an_app(m.group("name"))
    if not name or (cmd is not None and not _known_by_name(name) and _names_another_action(cmd, "CLOSE_APP")):
        return None
    site = site_named(name)
    return go("CLOSE_APP", "close_app", name=name, target=name, **({"site": site, "tab": True} if site else {}),
              **({"force": True} if m.group("verb").lower().startswith("force") and not site else {}))
