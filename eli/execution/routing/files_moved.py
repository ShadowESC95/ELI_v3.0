"""A file or folder to be moved, copied, renamed, deleted or printed. Which one is read here when it is said by its path or file name, is
called a file or a folder, or is pointed at. A name alone ("print the harbour plans") is left to the model: most of what is deleted, copied
or moved is no file."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional, Tuple

from eli.execution.routing._helpers import _mk
from eli.execution.routing.command_parser import place_referred_to
from eli.execution.routing.files import _MARK, _folder, _whole

_END = r"(?:\s+(?:please|now|for\s+(?:me|us)))*[\s.!?]*$"
_INTO = r"\s+(?:to|in|into|onto|on|under|inside)\s+"
_TRASH = r"(?:(?:the|my)\s+)?(?:trash|bin|rubbish|recycle\s+bin|wastebasket)"
_TOLD: Tuple[Tuple[str, "re.Pattern"], ...] = tuple((action, re.compile(rf"^{said}{_END}", re.I)) for action, said in (
    ("DELETE_FILE", rf"(?:move|put|send|throw|chuck)\s+(?P<thing>.+?){_INTO}{_TRASH}"),
    ("DELETE_FILE", r"(?:delete|remove|erase|trash|bin|get\s+rid\s+of|throw\s+(?:away|out))\s+(?P<thing>.+?)"),
    ("MOVE_FILE", r"(?:rename|change\s+the\s+name\s+of)\s+(?P<thing>.+?)\s+(?:to|as|into)\s+(?P<name>.+?)"),
    ("MOVE_FILE", rf"(?:move|shift|put|transfer)\s+(?P<thing>.+?){_INTO}(?P<to>.+?)"),
    ("COPY_FILE", rf"(?:copy|duplicate|back\s?up)\s+(?P<thing>.+?){_INTO}(?P<to>.+?)"),
    ("COPY_FILE", r"(?:make\s+a\s+copy\s+of|copy|duplicate)\s+(?P<thing>.+?)"),
    ("PRINT_FILE", r"print(?:\s+(?:out|off))?\s+(?P<thing>.+?)(?:\s+(?:out|off))?"),
))
_KIND = r"(?:file|folder|directory|document|spreadsheet|picture|photo)"
_THE = rf"(?:(?:the|a|an|my|our|this|that|attached)\s+)*(?:(?:text\s+|pdf\s+|word\s+)?{_KIND}\s+(?:(?:called|named)\s+)?)?"
_AND = r"(?:\s*,\s*(?:and\s+)?|\s+and\s+)"
_MARKED = re.compile(rf"^{_THE}(?P<words>(?:[\w'’()&+-]+\s+){{0,4}}?)§(?P<at>\d+)§(?:\s+(?:in|from|on|inside)\s+(?P<of>.+))?$", re.I)
_SEVERAL = re.compile(rf"^{_THE}§\d+§(?:{_AND}{_THE}§\d+§)+$", re.I)
_CALLED_ONE = re.compile(rf"^(?:(?:the|my|our|that|this)\s+)?(?:{_KIND}\s+(?:(?:called|named)\s+)?(?P<name>\S.*)|(?P<before>\S.*?)\s+{_KIND})$", re.I)
_NO_NAME = re.compile(r"\b(?:all|any|every|each|both|other|last|latest|newest|oldest|first|second|third|next|same|whole|entire|old|new|empty|duplicate|duplicates|temp|temporary|"
                      r"wrong|current|lines?|words?|spaces?|text|code|from|in|on|of|to|at|off|with|about|and|or|that|which|i|you|it|them)\b", re.I)


def _which(thing: str, names: List[str]) -> Optional[Dict[str, str]]:
    """The file or folder a phrase means, as {"path"}; {} when it points at one and there is none to mean; None when it is no file, or
    is something in one ("duplicates from data.csv")."""
    thing = thing.strip(" \"'“”‘’")
    marked = _MARKED.match(thing)
    if marked:
        name, inside = marked["words"] + names[int(marked["at"])], _folder(marked["of"], names) if marked["of"] else ""
        if marked["of"] and not inside or marked["words"] and (_NO_NAME.search(marked["words"]) or "/" in name):
            return None
        return {"path": os.path.join(inside, name) if inside else _whole(name)}
    pointed = place_referred_to(thing)
    if pointed is not None:
        return {"path": pointed} if pointed else {} if re.search(rf"\b{_KIND}\b", thing, re.I) else None
    called = _CALLED_ONE.match(thing)
    return {"path": thing} if called and not _NO_NAME.search(called["name"] or called["before"]) else None


def _to(said: str, names: List[str]) -> Optional[Dict[str, str]]:
    """Where it goes: {"to": a folder}, or {"name"} for a bare file name; None when that is no place on the disk."""
    said = said.strip(" \"'“”‘’")
    marked = _MARKED.match(said)
    if marked and not marked["of"]:
        name = marked["words"] + names[int(marked["at"])]
        return {"to": _whole(name)} if re.search(r"[\\/~]", name) else {"name": name}
    folder = _folder(said, names)
    if folder:
        return {"to": os.path.abspath(folder)}
    return {"to": said} if re.search(r"\b(?:folder|directory)\b", said, re.I) and _which(said, names) else None


def moved(told: str, names: List[str]) -> Optional[Dict[str, Any]]:
    from eli.execution.routing.files import _keep_place
    for action, pattern in _TOLD:
        asked = pattern.match(told)
        if not asked:
            continue
        said = asked.groupdict()
        if _SEVERAL.match(said["thing"]):
            before, after = told[:asked.start("thing")], told[asked.end("thing"):]
            return _mk("MULTI_COMMAND", {"commands": [_MARK.sub(lambda m: names[int(m[1])], f"{before}§{n}§{after}") for n in _MARK.findall(said["thing"])],
                                         "raw": _MARK.sub(lambda m: names[int(m[1])], told)}, 0.92, matched_by="parser.several_files")
        which = _which(said["thing"], names)
        if which is None:
            continue
        args = dict(which)
        if said.get("name"):
            args["name"] = _MARK.sub(lambda m: names[int(m[1])], said["name"]).strip(" \"'“”‘’")
        elif said.get("to"):
            place = _to(said["to"], names)
            if place is None:
                continue
            args.update(place)
        elif action == "COPY_FILE" and place_referred_to(said["thing"]) is not None:
            continue  # "copy that": its words, to the clipboard
        if args.get("path"):
            _keep_place(args["path"])
        return _mk(action, args, 0.95, matched_by=f"parser.{action.lower()}", entities=args)
    return None
