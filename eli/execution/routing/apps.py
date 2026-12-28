"""What is said to windows, tabs and apps that are open: focus, minimise, maximise, tile, restore, close, and the browser's tabs. Opening
one is the parser's open frame (command_parser). A message is read here only when the whole of it is such a command, and a name is an app's
only when it can be one: "raise the roof", "switch to research mode", "exit status 1" and "close the door" are left alone."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

from eli.execution.routing._helpers import _mk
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
