"""What an action's arguments may hold, and what a model wrote in them held to what the user said.

The catalogue declares each argument in a few words (`takes`), and those words say what fits: "up, down or get" is one of
three, "true to click it" is yes or no, "0 to 100" is a number, "in figures, with + - *" is those and nothing else. A
model's answer is held to that (rule, schema): asked to "knock the sound down" one wrote "decrease", which no volume
handler knows, and one wrote "105 - 45 = (4 * ?)" as a sum.

A length, a time, a place and a file are the user's own (as_said). A model said "10" for ten minutes, and the timer rang
after ten seconds.
"""
from __future__ import annotations

import json
import re
from difflib import get_close_matches
from typing import Any, Dict, List, Tuple, Union

from eli.core.calculator import FUNCTIONS

PLACES = ("path", "file", "folder", "to", "source", "paths")   # the arguments that are a file or folder
_ONE_VALUE = {"type": ["string", "number", "boolean", "null"]}




def _signs(words: str) -> Tuple[str, List[str]]:
    """What a value "in figures, with + - * sqrt pi" may hold beside figures: its signs, as a character class takes them (the
    minus last), and its names, a function's with the bracket it opens."""
    said = re.search(r"in figures, with (.+)", words)
    parts = said.group(1).split() if said else []
    names = [part + "(" * (part in FUNCTIONS) for part in parts if part[0].isalpha()]
    return "".join(sorted({sign for part in parts if not part[0].isalpha() for sign in part}, key=lambda s: (s == "-", s))), names


def may_be(words: str) -> Union[Tuple[Any, ...], range, None]:
    """What an argument declared in these words may hold: its choices, a range of numbers, or None for anything."""
    numbers = re.fullmatch(r"(\d+) to (\d+)", words)
    if numbers:
        return range(int(numbers.group(1)), int(numbers.group(2)) + 1)
    if words.split(" ", 1)[0] == "true":
        return True, False
    choices = re.split(r", | or ", words)
    return tuple(choices) if " or " in words and all(re.fullmatch(r"\w+", c) for c in choices) else None


def rule(words: str) -> str:
    """The grammar rule for such a value (`one` is any single one: llm_intent._action_grammar)."""
    held, (signs, names) = may_be(words), _signs(words)
    if signs:
        named = "".join(f' | "{name}"' for name in names)
        return rf'"\"" ( [0-9(-]{named} ) ( [0-9. {signs}]{named} )* "\""'
    if held is None:
        return "one"
    if isinstance(held, range):
        return f"[0-9]{{1,{len(str(held[-1]))}}}"
    return "( " + " | ".join(json.dumps(json.dumps(value)) for value in held) + " )"


def schema(words: str) -> Dict[str, Any]:
    """The same as JSON Schema, for a server that takes that."""
    held, (signs, names) = may_be(words), _signs(words)
    if signs:
        named = "".join(f"|{re.escape(name)}" for name in names)
        return {"type": "string", "pattern": f"^(?:[0-9(-]{named})(?:[0-9. {signs}]{named})*$"}
    if held is None:
        return _ONE_VALUE
    return {"type": "integer", "minimum": held[0], "maximum": held[-1]} if isinstance(held, range) else {"enum": list(held)}


def as_said(action: str, args: Dict[str, Any], text: str, before: str = "") -> Dict[str, Any]:
    """The arguments a model gave `action` for `text`, with each file, length, time and place as the user said it, there or in
    what came `before`. A file or place they did not say is left out: the action asks, or knows where they are."""
    from eli.execution.effectors.registry import facets_of
    from eli.runtime.agenda import day_said
    facets, out = facets_of(action), {}
    takes, makes = facets.get("takes") or {}, facets.get("makes") or ()
    for key, value in args.items():
        words = str(takes.get(key) or "")
        if key in PLACES and isinstance(value, (str, list)):
            value = _files(value, f"{text}\n{before}", key in makes)
        elif words.startswith("how long"):
            value = _length(value, text, 60 if key == "minutes" else 1)
        elif words.startswith("the place"):
            value = value if _is_said(value, f"{text}\n{before}") else None
        elif words.startswith("the day,"):
            value = day_said(text)
        elif words in ("the time", "the new time"):
            out.update(_time(key, value, text, "day" in takes))
            continue
        if value not in (None, "", []):
            out[key] = value
    return out


def _files(value: Any, said: str, new: bool) -> Any:
    from eli.system.named_files import as_said as file_as_said
    held = [file_as_said(str(v), said, new=new) for v in ([value] if isinstance(value, str) else value)]
    return held[0] if isinstance(value, str) else [v for v in held if v]


def _length(value: Any, text: str, unit: int) -> Any:
    from eli.execution.routing.command_parser import _DURATION, duration_seconds, in_digits
    said = duration_seconds(text)
    if said is None:
        return value
    theirs = {duration_seconds(m.group()) for m in _DURATION.finditer(in_digits(text))} | {said}
    written = duration_seconds(str(value))
    return (written if written in theirs else said) // unit


def _time(key: str, value: Any, text: str, with_day: bool) -> Dict[str, Any]:
    from eli.execution.routing.command_parser import alarm_said, duration_seconds, in_digits
    from eli.runtime.agenda import _clock_candidates, day_said
    clocks, length = _clock_candidates(in_digits(text)), duration_seconds(text)
    if not clocks and length:
        return {"duration": length} if with_day else {key: f"in {length} seconds"}
    said, day = alarm_said(text) if len(clocks) == 1 else {"time": value}, day_said(text)
    if with_day:
        return {**said, **({"day": day} if day else {})}
    return {key: f"at {said['time']} {day}".strip() if len(clocks) == 1 else value}


def _is_said(value: Any, said: str) -> bool:
    heard = re.findall(r"\w+", said.lower())
    return any(get_close_matches(word, heard, n=1) for word in re.findall(r"\w+", str(value).lower()))
