"""The file or folder a person means by its name: said in full, without its ending, or spoken ("the harbour plans" is
harbour_plans.docx). Looked for when the action runs, in the working folder, home, ELI's documents folder, and in the user's own
folders with all that is in them (platform_compat.user_dirs)."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterator, List, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

_KIND = r"file|document|picture|photo|image|recording|(?P<{}>folder|directory)"
_PHRASE = re.compile(rf"^(?:(?:the|my|our|your|that|this)\s+)*(?:(?:{_KIND.format('folder')})\s+(?:(?:called|named|titled)\s+)?)?"
                     rf"(?P<name>\S.*?)(?:\s+(?:{_KIND.format('a_folder')}))?$", re.I)
_ENDING = re.compile(r"\.[a-z][a-z0-9]{0,7}$", re.I)


def _spoken(name: str) -> str:
    return " ".join(re.split(r"[\s_.\-]+", name.casefold())).strip()


def file_meant(path: Any, said: Any = "", *, folders: bool = False) -> str:
    """The file an action was given: where it was said to be, else found by its name. Every action that opens one asks this, so "read
    notes.txt" finds the notes.txt in Documents as "summarise report.pdf" always found its report."""
    from eli.core.paths import resolve_user_repo_path
    given = str(path or "").strip()
    whole = resolve_user_repo_path(given) if given else None
    if whole is None or whole.exists() and (not said or re.search(r"[\\/]", given)):
        return str(whole or "")
    return next(files_named(given, said, folders=folders), str(whole))


def as_said(value: str, said: str, *, new: bool = False) -> str:
    """A file or folder the model wrote, held to the words it read. A folder nobody named and an ending nobody said are its own
    ("/home/u/tide_tables.pdf" for "the tide tables"), so they are left out, and the name is spelt as it was said. "" when the
    name was not said at all, unless it is for something `new`, which may be given one."""
    from eli.runtime.command_splitter import one_edit_apart
    from eli.utils.platform_compat import known_user_dir, user_dirs
    value = value.strip()
    at = Path(value.replace("\\", "/")).expanduser()
    if str(at) == "." or value.lower() in said.lower() or str(at) in (str(Path.home()), *user_dirs().values()):
        return value
    words = [(m[0].casefold(), *m.span()) for m in re.finditer(r"[^\W_]+", said)]

    def told(name: str) -> str:
        """The words of `name` as they were said, one after the other, each at most a letter off."""
        wanted = _spoken(name).split()
        for i in range(len(words) - len(wanted) + 1 if wanted else 0):
            run = words[i:i + len(wanted)]
            if all(w == s or len(w) > 3 and one_edit_apart(w, s) for w, (s, _, _) in zip(wanted, run)):
                return said[run[0][1]:run[-1][2]]
        return ""

    if not at.name:   # the whole disk
        return value if told("root") or at.drive and told(at.drive.rstrip(":")) else ""
    ending = _ENDING.search(at.name)
    parts = [p for p in at.parts[:-1] if p != at.anchor]
    name = next((n for i in range(len(parts) + 1) for last in (at.name, at.stem) if (n := told(" ".join((*parts[i:], last))))), "")
    if name and ending and not _ENDING.search(name) and not known_user_dir(ending[0][1:]) and any(w == ending[0][1:].lower() for w, _, _ in words):
        name = re.sub(rf"\s+{ending[0][1:]}$", "", name, flags=re.I) + ending[0]
    if not name:
        name = at.name if new else ""
    return str(at.parent / name) if name and at.parent.name and at.parent.is_dir() and told(at.parent.name) else name


def files_named(name: Any, said: Any = "", *, folders: bool = False) -> Iterator[str]:
    """Each file of that name, and with `folders` each folder, the likeliest first. "The folder harbour plans" is a folder alone.
    The name may have spaces, so the words said before it come with it ("summarise my orbit notes.pdf"): the longest run of
    them that names a file is the name."""
    from eli.core.paths import documents_dir
    from eli.utils.platform_compat import user_dirs
    name = str(name or "").strip()
    if not name:
        return
    home = Path.home()
    if re.search(r"[\\/]", name):   # a place, and a name in it: "~/Documents/harbour plans"
        at = Path(name.replace("\\", "/")).expanduser()
        name, home, theirs = at.name, at.parent, []
        roots = {home: None}
    else:
        theirs = [p for p in dict.fromkeys(Path(d).expanduser() for d in user_dirs().values()) if p != home]
        roots = dict.fromkeys([Path.cwd(), home, *theirs, Path(documents_dir())])
    inside: List[Tuple[str, bool]] = []

    def all_inside() -> List[Tuple[str, bool]]:
        for root in (home, *theirs) if not inside else ():
            for at, dirs, files in (next(os.walk(root), ("", [], [])),) if root is home else os.walk(root):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                inside.extend((os.path.join(at, d), True) for d in dirs)
                inside.extend((os.path.join(at, f), False) for f in files)
        return inside

    def found(candidate: str, only_folders: bool, any_kind: bool) -> Iterator[str]:
        def right(is_folder: bool) -> bool:
            return is_folder if only_folders else any_kind or not is_folder

        for root in roots:
            at = root / candidate
            try:
                if at.exists() and right(at.is_dir()):
                    yield os.path.abspath(at)
            except (OSError, ValueError) as e:
                log.debug("%s not looked through for %s: %s", root, candidate, e)
        spoken, by_stem, near = _spoken(candidate), not _ENDING.search(candidate), []
        for path, is_folder in all_inside() if spoken else ():
            of = os.path.basename(path)
            if right(is_folder) and (_spoken(of) == spoken or by_stem and _spoken(os.path.splitext(of)[0]) == spoken):
                near.append((of != candidate, -os.lstat(path).st_mtime, path))
        yield from (os.path.abspath(path) for _, _, path in sorted(near))

    words = str(said or "").split(" ")
    ends = [i + 1 for i, w in enumerate(words) if w.strip(" ,.;:)]}>").endswith(name)]
    runs = [" ".join(words[start:ends[-1]]).strip(" ,.;:)]}>([{<") for start in range(ends[-1])] if ends else []
    phrase = _PHRASE.match(name)
    a_folder = bool(phrase and (phrase["folder"] or phrase["a_folder"]))
    tried = [(r, False, folders) for r in runs if r.endswith(name)] + [(name, False, folders)]
    if phrase and phrase["name"] != name:
        tried.append((phrase["name"], a_folder, folders and not re.search(r"\b(?:file|document|picture|photo|image|recording)\b", name, re.I)))
    for candidate in dict.fromkeys(tried):
        given: set = set()
        for path in found(*candidate):
            if path not in given:
                yield path
            given.add(path)
        if given:
            return
