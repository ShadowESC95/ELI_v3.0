"""Files looked for by what is known of them: words of their name, their kind, where they are, what is written in them, when they
were changed, which is newest or biggest. The disk is read as it is now, on every system: the user's own folders first, and the
rest of their home only when those hold nothing that fits."""
from __future__ import annotations

import mimetypes
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

from eli.system.named_files import _spoken
from eli.utils.log import get_logger

log = get_logger(__name__)

PATIENCE_S = 45.0   # as long as a person waits for an answer; what was not reached by then is said
_OF_A_KIND: Dict[str, Tuple[str, ...]] = {
    "spreadsheet": (".xlsx", ".xls", ".ods", ".csv", ".tsv", ".numbers"),
    "presentation": (".pptx", ".ppt", ".odp", ".key"),
    "document": (".pdf", ".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".tex", ".epub", ".pages", ".html", ".htm"),
    "archive": (".zip", ".tar", ".gz", ".tgz", ".7z", ".rar", ".xz", ".bz2", ".zst"),
}
_KIND_WORDS = {"spreadsheet": "spreadsheet", "table": "spreadsheet", "excel": "spreadsheet", "presentation": "presentation", "slide": "presentation",
               "slideshow": "presentation", "powerpoint": "presentation", "document": "document", "doc": "document", "archive": "archive", "zip": "archive",
               "picture": "image", "photo": "image", "image": "image", "photograph": "image", "screenshot": "image", "video": "video", "movie": "video",
               "film": "video", "song": "audio", "recording": "audio", "audio": "audio", "folder": "folder", "directory": "folder", "file": ""}
ORDERS = {"newest": ("newest", "latest", "most recent", "last"), "oldest": ("oldest", "earliest"),
          "biggest": ("biggest", "largest", "heaviest"), "smallest": ("smallest",)}


@dataclass
class Hit:
    path: str
    size: int
    changed: float
    line: str = ""
    near: float = 0.0


@dataclass
class Search:
    hits: List[Hit] = field(default_factory=list)
    by: str = "name"          # or "words": found by what is written in them
    places: List[str] = field(default_factory=list)
    unread: int = 0           # files whose text was not reached in time
    in_time: bool = True      # every folder was looked through


def kind_meant(said: Any) -> Optional[str]:
    """The kind a word stands for ("spreadsheets", "photo", "pdf", ".docx"): one of the kinds above, an ending, "" for any file,
    None when it is no kind of file. An ending that is a word too ("did", "one", "key") is one only with its dot."""
    from eli.perception.reply_language import is_an_english_word
    given = str(said or "").strip().lower()
    word = given.lstrip(".")
    for one in (word, word[:-1] if word.endswith("s") else word):
        if one in _KIND_WORDS:
            return _KIND_WORDS[one]
        if re.fullmatch(r"[a-z0-9]{2,5}", one) and (given != word or not is_an_english_word(one) and len(one) > 2) and (mimetypes.guess_type(f"x.{one}")[0] or any(f".{one}" in all_of for all_of in _OF_A_KIND.values())):
            return f".{one}"
    return None


def _is_of(kind: str, name: str) -> bool:
    low = name.lower()
    if not kind:
        return True
    if kind.startswith("."):
        return low.endswith(kind) or kind == ".jpg" and low.endswith(".jpeg")
    if kind in _OF_A_KIND:
        return low.endswith(_OF_A_KIND[kind])
    return (mimetypes.guess_type(low)[0] or "").startswith(f"{kind}/")


def _near(words: List[str], name: str, folders: str) -> float:
    """How well a file answers to the words: 0 when one of them is nowhere in its name or its folders' names."""
    from eli.runtime.command_splitter import one_edit_apart
    said, around, total = _spoken(name).split(), _spoken(folders.replace(os.sep, " ")).split(), 0.0
    for w in words:
        stem = w[:-1] if len(w) > 3 and w.endswith("s") else w
        if w in said:
            total += 3
        elif any(t.startswith(stem) for t in said) or len(stem) > 3 and stem in "".join(said):
            total += 2
        elif len(w) > 4 and any(one_edit_apart(w, t) for t in said):
            total += 1
        elif any(t.startswith(stem) for t in around):
            total += .5
        else:
            return 0.0
    return total - len(said) / 1000


def _walk(roots: Iterable[Path], not_in: Iterable[Path], kind: str, until: float) -> Iterator[Tuple[str, str]]:
    """(folder, name) for everything of the kind; "", "" when the time was up before the end."""
    from eli.memory.document_index import _not_documents
    left_out = {os.path.abspath(p) for p in not_in}
    for root in roots:
        for here, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not _not_documents(here, d) and os.path.join(os.path.abspath(here), d) not in left_out]
            for name in dirs if kind == "folder" else files:
                if not name.startswith(".") and (kind == "folder" or _is_of(kind, name)):
                    yield here, name
            if time.monotonic() > until:
                yield "", ""
                return


def _line_with(path: Path, words: List[str]) -> Optional[str]:
    """The line of a file that holds the words, or the first of them when all are in it; None when one is nowhere in its text."""
    from eli.execution.effectors._base import _DOC_READER_SUFFIXES
    from eli.plugins.document_reader.plugin import document_sections
    try:
        if path.suffix.lower() in _DOC_READER_SUFFIXES:
            return _said_in((line for _, text in document_sections(path) for line in text.splitlines()), words)
        with open(path, "rb") as raw:
            if b"\0" in raw.read(4096):
                return None
        with open(path, encoding="utf-8", errors="replace") as text:
            return _said_in(text, words)
    except Exception as e:   # a damaged document raises what its reader raises
        log.debug("%s not read: %s", path, e)
        return None


def _said_in(lines: Iterable[str], words: List[str]) -> Optional[str]:
    left, first = set(words), ""
    for line in lines:
        low = line.casefold()
        here = {w for w in words if w in low}
        if len(here) == len(words):
            return line.strip()
        if here & left:
            first, left = first or line.strip(), left - here
    return None if left else first


def _order(hits: List[Hit], order: str) -> List[Hit]:
    by = {"newest": lambda h: -h.changed, "oldest": lambda h: h.changed, "biggest": lambda h: -h.size, "smallest": lambda h: h.size}
    return sorted(hits, key=by.get(order) or (lambda h: (-h.near, -h.changed)))


def find(name: str = "", *, kind: str = "", where: str = "", contains: str = "", window: Optional[Tuple[float, float]] = None,
         order: str = "", patience: float = PATIENCE_S) -> Search:
    """The files that fit all that is given. A name no file has is looked for in what is written in them ("the file about tide
    tables")."""
    from eli.utils.platform_compat import user_dirs
    home, until = Path.home(), time.monotonic() + patience
    theirs = [p for p in dict.fromkeys(Path(d).expanduser() for d in user_dirs().values()) if p != home and p.is_dir()]
    theirs = [p for p in theirs if not any(p != q and p.is_relative_to(q) for q in theirs)]
    rounds = [([Path(where)], [])] if where else [(theirs, []), ([home], theirs)]
    words, inside = _spoken(name).split(), contains.casefold().split()
    found = Search()
    for roots, not_in in rounds:
        found.places += [str(r) for r in roots]
        every: List[Hit] = []
        for here, one in _walk(roots, not_in, kind, until):
            if not one:
                found.in_time = False
                break
            base = next((str(r) for r in roots if Path(here).is_relative_to(r)), "")
            near = _near(words, one, os.path.relpath(here, base) if base else here) if words else 1.0
            if not near and (inside or kind == "folder"):
                continue
            try:
                st = os.stat(os.path.join(here, one))
            except OSError:
                continue
            if window is None or window[0] <= st.st_mtime < window[1]:
                every.append(Hit(os.path.join(here, one), st.st_size, st.st_mtime, near=near))
        named = [h for h in every if h.near]
        if inside or words and not named and kind != "folder":
            found.by = "words"
            for h in _order(named if inside else every, order or "newest"):
                if time.monotonic() > until:
                    found.unread += 1
                elif (line := _line_with(Path(h.path), inside or words)) is not None:
                    found.hits.append(Hit(h.path, h.size, h.changed, line, 1.0))
        else:
            found.by, found.hits = "name", named
        if found.hits or not found.in_time:
            break
    found.hits = _order(found.hits, order)
    return found
