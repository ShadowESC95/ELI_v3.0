"""ELI's own code, known down to each function: where it is, what it is for, what it uses and what uses it, and what has
changed in it. A file is read again when it changes. Each version's source is kept beside the one before it, so what changed
is compared and not recalled: an installed ELI has no git to ask."""
from __future__ import annotations

import ast
import difflib
import hashlib
import re
import sqlite3
import threading
import time
import zlib
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Set, Tuple

from eli.body import connect
from eli.utils.log import get_logger

log = get_logger(__name__)

_ROOTS = ("eli", "api", "scripts", "packaging")
_KINDS = frozenset((".py", ".js", ".html", ".css", ".sh", ".ps1", ".bat"))
_LOOKING = threading.Lock()

Place = Tuple[str, str]   # a file, and the function or class in it ("" for the file itself)


class Change(NamedTuple):
    path: str
    what: str   # "new", "gone" or "changed"
    added: int
    removed: int
    parts: Dict[str, List[str]]   # the functions and classes that are "new", "gone" or "changed" in it


def _files(root: Path) -> Dict[str, Path]:
    return {p.relative_to(root).as_posix(): p for top in _ROOTS for p in (root / top).rglob("*")
            if p.suffix in _KINDS and "__pycache__" not in p.parts and p.is_file()}


def region(path: str) -> str:
    """The folder of ELI's code a file belongs to: eli/gui for eli/gui/widgets/command_bar.py."""
    return "/".join(path.split("/")[:2]) if path.startswith("eli/") and path.count("/") > 1 else path.split("/")[0]


def _first_line(node: Any) -> str:
    said = (ast.get_docstring(node) or "").strip().split("\n\n")[0]
    return re.split(r"(?<=[.!?])\s", " ".join(said.split()))[0]


def _module(path: str) -> str:
    return re.sub(r"(?:/__init__)?\.py$", "", path).replace("/", ".")


def anatomy(text: str, path: str) -> Tuple[str, List[Tuple[str, int, int, str]], Set[Tuple[str, str, str]]]:
    """What a Python file is for, its functions, classes and methods (name, first line, last line, what for), and what each
    uses: (part, module, name) for something imported or defined beside it, (part, "*", method) for a method of its own
    object that another class gives it. Nothing for a file that is not Python, or that does not read as it."""
    try:
        tree = ast.parse(text) if path.endswith(".py") else None
    except (SyntaxError, ValueError):
        tree = None
    if tree is None:
        return "", [], set()
    here, package = _module(path), _module(path) if path.endswith("__init__.py") else _module(path).rpartition(".")[0]
    parts: List[Tuple[str, Any]] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            parts.append((node.name, node))
            parts += [(f"{node.name}.{n.name}", n) for n in node.body
                      if isinstance(node, ast.ClassDef) and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    names = {name for name, _node in parts}

    def imported(nodes: Iterable[Any]) -> Dict[str, Tuple[str, str]]:
        out: Dict[str, Tuple[str, str]] = {}
        for n in nodes:
            if isinstance(n, ast.Import):
                out.update({a.asname or a.name.split(".")[0]: (a.name if a.asname else a.name.split(".")[0], "") for a in n.names})
            elif isinstance(n, ast.ImportFrom):
                up = package.split(".")[:len(package.split(".")) - (n.level - 1)] if n.level else []
                source = ".".join([*up, *([n.module] if n.module else [])])
                out.update({a.asname or a.name: (source, a.name) for a in n.names})
        return out

    inside = {id(n) for _name, node in parts if "." not in _name for n in ast.walk(node)}
    outside = [n for n in ast.walk(tree) if id(n) not in inside]
    everywhere = imported(outside)
    uses: Set[Tuple[str, str, str]] = set()

    def used(part: str, nodes: List[Any]) -> None:
        known = {**everywhere, **imported(nodes)}
        owner = part.split(".")[0]
        if part:
            uses.update((part, *place) for place in imported(nodes).values())
        for n in nodes:
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                if n.id in known:
                    uses.add((part, *known[n.id]))
                elif n.id in names:
                    uses.add((part, here, n.id))
            elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                base = known.get(n.value.id)
                if base:
                    uses.add((part, ".".join(x for x in base if x), n.attr))
                elif n.value.id in ("self", "cls"):
                    uses.add((part, here, f"{owner}.{n.attr}") if f"{owner}.{n.attr}" in names else (part, "*", n.attr))
    used("", outside)
    for name, node in parts:
        if isinstance(node, ast.ClassDef):
            methods = {id(n) for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(m)}
            used(name, [n for n in ast.walk(node) if id(n) not in methods])
        else:
            used(name, list(ast.walk(node)))
    uses.update(("", *place) for place in everywhere.values())
    first = {name: min([node.lineno, *(d.lineno for d in node.decorator_list)]) for name, node in parts}
    return (_first_line(tree), [(name, first[name], node.end_lineno, _first_line(node)) for name, node in parts],
            {(part, to, name) for part, to, name in uses if (to, name) != (here, part)})


class Source:
    """The code under `root`, as body.sqlite3 holds it. `version`, when it is not the running one."""

    def __init__(self, root: Optional[Path] = None, version: str = "") -> None:
        if root is None:
            from eli.core.paths import source_root
            root = source_root()
        self.root, self._version = Path(root), version

    def version(self) -> str:
        from eli.runtime.version_record import current_version
        return self._version or current_version()

    def look(self) -> List[str]:
        """Read what is new or different on disk since the last look; the files that were."""
        now, version, touched = time.time(), self.version(), []
        with _LOOKING, connect() as con:
            had = {r["path"]: (r["mtime"], r["hash"]) for r in con.execute("SELECT path, mtime, hash FROM files")}
            here = _files(self.root)
            for path, at in here.items():
                mtime = at.stat().st_mtime_ns
                if had.get(path, (None,))[0] == mtime:
                    continue
                text = at.read_text(encoding="utf-8", errors="replace")
                digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
                if had.get(path, (None, None))[1] == digest:
                    con.execute("UPDATE files SET mtime=? WHERE path=?", (mtime, path))
                    continue
                touched.append(path)
                about, parts, uses = anatomy(text, path)
                con.execute("INSERT OR IGNORE INTO texts VALUES(?, ?)", (digest, zlib.compress(text.encode("utf-8"))))
                con.execute("INSERT OR REPLACE INTO files VALUES(?, ?, ?, ?, ?, ?)",
                            (path, mtime, digest, now if had else 0.0, text.count("\n") + 1, about))
                self._forget(con, path)
                con.executemany("INSERT OR REPLACE INTO parts VALUES(?, ?, ?, ?, ?)", [(path, *p) for p in parts])
                con.executemany("INSERT OR IGNORE INTO links VALUES(?, ?, ?, ?)",
                                [(path, part, *self._place(to, name, here)) for part, to, name in uses])
            for path in had.keys() - here.keys():
                touched.append(path)
                con.execute("DELETE FROM files WHERE path=?", (path,))
                self._forget(con, path)
            if version and not con.execute("SELECT 1 FROM releases WHERE version=?", (version,)).fetchone():
                con.execute("INSERT INTO releases SELECT ?, ?, path, hash FROM files", (version, now))
                con.execute("DELETE FROM releases WHERE version NOT IN "
                            "(SELECT version FROM releases GROUP BY version ORDER BY MAX(seen) DESC LIMIT 2)")
            if touched:
                con.execute("DELETE FROM texts WHERE hash NOT IN (SELECT hash FROM files UNION SELECT hash FROM releases)")
        return sorted(touched)

    @staticmethod
    def _forget(con: sqlite3.Connection, path: str) -> None:
        con.execute("DELETE FROM parts WHERE path=?", (path,))
        con.execute("DELETE FROM links WHERE path=?", (path,))

    @staticmethod
    def _place(module: str, name: str, here: Dict[str, Path]) -> Place:
        """The file and the part in it that an import names; ("", the package) for one that is not ELI's."""
        if module == "*":
            return "*", name
        dotted, part = f"{module}.{name}" if name else module, ""
        while dotted:   # "a.b.name.attribute" is `name` in a/b.py
            at = next((p for p in (f"{dotted.replace('.', '/')}.py", f"{dotted.replace('.', '/')}/__init__.py") if p in here), "")
            if at:
                return at, part
            dotted, _, part = dotted.rpartition(".")
        return "", part

    # What is where, and what it is joined to

    def lines(self, place: Place, most: Optional[int] = None) -> str:
        """The source of a function or class, or of a whole file."""
        text = (self.root / place[0]).read_text(encoding="utf-8", errors="replace").splitlines()
        with connect() as con:
            at = con.execute("SELECT line, end FROM parts WHERE path=? AND name=?", place).fetchone()
        return "\n".join((text[at["line"] - 1:at["end"]] if at else text)[:most])

    def defined(self, names: Iterable[str]) -> Dict[str, Place]:
        """Where each of these functions or classes is, a method by its own name as well as by Class.method."""
        self.look()
        out: Dict[str, Place] = {}
        with connect() as con:
            for name in names:
                found = con.execute("SELECT path, name FROM parts WHERE name=? OR name LIKE '%.' || ? "
                                    "ORDER BY name=? DESC, path LIMIT 1", (name, name, name)).fetchone()
                if found:
                    out[name] = (found["path"], found["name"])
        return out

    @staticmethod
    def _within(where: str, column: str) -> Tuple[str, str]:
        """The condition for a file, or for every file of a folder."""
        return (f"{column}=?", where) if where.rpartition("/")[2].count(".") else (f"{column} LIKE ? || '/%'", where)

    def uses(self, place: Place) -> List[Place]:
        """What a function, a file or a folder of ELI's code uses outside itself; ("", package) for what is not ELI's."""
        clause, value = self._within(place[0], "path")
        with connect() as con:
            rows = con.execute(f"SELECT DISTINCT to_path, to_part FROM links WHERE {clause} AND to_path != '*'"
                               + (" AND part=?" if place[1] else ""), (value, *([place[1]] if place[1] else []))).fetchall()
        return [(r[0], r[1]) for r in rows if place[1] or not self._inside(r[0], place[0])]

    def used_by(self, place: Place) -> List[Place]:
        """What uses it, by name: a method is also reached through an object that holds it."""
        clause, value = self._within(place[0], "to_path")
        with connect() as con:
            rows = con.execute(f"SELECT DISTINCT path, part FROM links WHERE {clause}" + (" AND to_part=?" if place[1] else ""),
                               (value, *([place[1]] if place[1] else []))).fetchall()
            if "." in place[1]:
                rows += con.execute("SELECT DISTINCT path, part FROM links WHERE to_path='*' AND to_part=?",
                                    (place[1].rpartition(".")[2],)).fetchall()
        return [(r[0], r[1]) for r in rows if (r[0], r[1]) != place and (place[1] or not self._inside(r[0], place[0]))]

    @staticmethod
    def _inside(path: str, where: str) -> bool:
        return path == where or path.startswith(where + "/")

    def regions(self, look: bool = True) -> List[Dict[str, Any]]:
        """The folders ELI's code is in, largest first: {"path", "about", "files", "parts", "lines"}."""
        if look:
            self.look()
        with connect() as con:
            files = con.execute("SELECT path, lines, about FROM files").fetchall()
            parts = Counter(region(r[0]) for r in con.execute("SELECT path FROM parts"))
        out: Dict[str, Dict[str, Any]] = {}
        for f in files:
            at = region(f["path"])
            one = out.setdefault(at, {"path": at, "about": "", "files": 0, "parts": parts[at], "lines": 0})
            one["files"], one["lines"] = one["files"] + 1, one["lines"] + f["lines"]
            if f["path"] == f"{at}/__init__.py":
                one["about"] = f["about"]
        return sorted(out.values(), key=lambda r: -r["lines"])

    def named(self, said: str) -> List[str]:
        """The files and folders of ELI's code a message names, in the order it names them: a path, a file with or without its
        ending, spoken ("the command bar"), or the word its name starts with ("router" for router_enhanced.py). Of several, a
        folder, then the one most of the code uses."""
        with connect() as con:
            paths = [r[0] for r in con.execute("SELECT path FROM files")]
            wanted = Counter(r[0] for r in con.execute("SELECT to_path FROM links"))
        folders = {p.rpartition("/")[0] for p in paths}
        whole: Dict[str, str] = {where.rpartition("/")[2]: where for where in sorted(folders, key=len, reverse=True)}
        begins: Dict[str, str] = {}
        for p in sorted(paths, key=lambda p: -wanted[p]):
            stem = p.rpartition("/")[2].partition(".")[0]
            whole.setdefault(stem, p)
            if "_" in stem:
                begins.setdefault(stem.partition("_")[0], p)
        found: List[Tuple[str, bool]] = [(p.strip("./"), True) for p in re.findall(r"[\w./-]+/[\w./-]+", said)
                                         if p.strip("./") in {*paths, *folders}]
        words = [w for w in re.findall(r"\w+", said.lower()) if w not in ("code", "codebase", "source", "eli", "py")]
        at = 0
        while at < len(words):
            for size in range(min(4, len(words) - at), 0, -1):
                name = "_".join(words[at:at + size])
                hit = whole.get(name) or whole.get(name.removesuffix("s"))
                if hit or size == 1 and name in begins:
                    found.append((hit or begins[name], bool(hit)))
                    at += size - 1
                    break
            at += 1
        by_name = [p for p, by_its_name in found if by_its_name]
        return list(dict.fromkeys(by_name if len(by_name) > 1 else [p for p, _by in found]))

    def joined(self, a: str, b: str) -> List[str]:
        """The shortest way through ELI's code from one file or folder to another, file by file; [] when there is none."""
        with connect() as con:
            to: Dict[str, Set[str]] = defaultdict(set)
            for r in con.execute("SELECT DISTINCT path, to_path FROM links WHERE to_path NOT IN ('', '*')"):
                to[r[0]].add(r[1])
        starts = [p for p in to if self._inside(p, a)]
        came: Dict[str, str] = {p: "" for p in starts}
        queue = deque(starts)
        while queue:
            at = queue.popleft()
            if self._inside(at, b):
                way = [at]
                while came[way[0]]:
                    way.insert(0, came[way[0]])
                return way
            for nxt in sorted(to[at] - came.keys()):
                came[nxt] = at
                queue.append(nxt)
        return []

    # What has changed in it

    def _text(self, con: sqlite3.Connection, digest: str) -> str:
        row = con.execute("SELECT source FROM texts WHERE hash=?", (digest,)).fetchone()
        return zlib.decompress(row[0]).decode("utf-8") if row else ""

    def versions(self) -> List[str]:
        """The versions whose source is kept, the running one first."""
        with connect() as con:
            return [r[0] for r in con.execute("SELECT version FROM releases GROUP BY version ORDER BY MAX(seen) DESC")]

    def _held(self, con: sqlite3.Connection, version: str) -> Dict[str, str]:
        """Each file's hash in a version, or as it is now for ""."""
        rows = (con.execute("SELECT path, hash FROM releases WHERE version=?", (version,)) if version
                else con.execute("SELECT path, hash FROM files"))
        return {r[0]: r[1] for r in rows}

    def changed(self, since: str, until: str = "") -> List[Change]:
        """What differs between a version's source and a later one's, or the source as it is now."""
        out: List[Change] = []
        with connect() as con:
            old, new = self._held(con, since), self._held(con, until)
            for path in sorted(old.keys() | new.keys()):
                if old.get(path) == new.get(path):
                    continue
                was, now = (self._text(con, h) if h else "" for h in (old.get(path), new.get(path)))
                before, after = Counter(was.splitlines()), Counter(now.splitlines())
                then, today = ({name: "\n".join(text.splitlines()[a - 1:b]) for name, a, b, _about in anatomy(text, path)[1]}
                               for text in (was, now))
                parts = {"new": [p for p in today if p not in then], "gone": [p for p in then if p not in today],
                         "changed": [p for p in today if p in then and today[p] != then[p]]}
                out.append(Change(path, "gone" if path not in new else "new" if path not in old else "changed",
                                  (after - before).total(), (before - after).total(), parts))
        return out

    def difference(self, path: str, since: str) -> str:
        """How a file differs now from how it was in a version, line by line."""
        with connect() as con:
            was, now = (self._text(con, self._held(con, v).get(path, "")) for v in (since, ""))
        return "\n".join(difflib.unified_diff(was.splitlines(), now.splitlines(), f"{path} ({since})", f"{path} (now)", lineterm=""))


def _say(places: List[Place], room: int) -> str:
    """Places as words, those of one file together, as many as fit."""
    by: Dict[str, List[str]] = defaultdict(list)
    for path, part in sorted(places):
        by[path].append(part)
    said, left = [], 0
    for path, parts in sorted(by.items(), key=lambda kv: -len(kv[1])):
        one = f"{path or 'other packages'}" + (f" ({', '.join(p for p in parts if p)})" if any(parts) else "")
        if said and len("; ".join([*said, one])) > room:
            left += 1
        else:
            said.append(one)
    return "; ".join(said) + (f"; and {left} more" if left else "") or "nothing"


def _room() -> int:
    from eli.cognition.context_budget import MIN_MEMORY_CHARS, reply_share
    return max(MIN_MEMORY_CHARS, reply_share())


def explain(question: str = "") -> str:
    """ELI's code, as it is on disk now: the function or file a question names, how two of them join, or all of it."""
    source = Source()
    regions, room = source.regions(), _room()
    code = [w for w in re.findall(r"`([\w.]+)`|\b([A-Za-z]\w*_\w+|_\w+|[A-Z][a-z]\w*[A-Z]\w*|\w+\.\w+)\b", question) for w in w if w]
    exact = list(source.defined(code).values())
    if exact:
        place = exact[0]
        head = source.lines(place).split("\n", 1)[0].strip()
        with connect() as con:
            row = con.execute("SELECT line, about FROM parts WHERE path=? AND name=?", place).fetchone()
        return (f"{place[1]} is in {place[0]}, line {row['line']}: {row['about'] or head}\n"
                f"It uses: {_say(source.uses(place), room // 2)}.\nIt is used by: {_say(source.used_by(place), room // 2)}.")
    named = source.named(question)
    if len(named) > 1:
        a, b = named[:2]
        said = []
        for x, y in ((a, b), (b, a)):
            direct = [p for p in source.uses((x, "")) if source._inside(p[0], y)]
            way = [] if direct else source.joined(x, y)
            if direct:
                said.append(f"{x} uses {y} directly: {_say(direct, room // 2)}.")
            elif way:
                said.append(f"{x} reaches {y} by way of {' → '.join(way)}.")
            else:
                said.append(f"Nothing in {x} leads to {y}.")
        return "Read from my source as it is now:\n" + "\n".join(said)
    if named:
        at = named[0]
        clause, value = source._within(at, "path")
        with connect() as con:
            files = con.execute(f"SELECT path, lines, about FROM files WHERE {clause} ORDER BY lines DESC", (value,)).fetchall()
            parts = con.execute(f"SELECT name FROM parts WHERE {clause} ORDER BY line", (value,)).fetchall()
        about = next((f["about"] for f in files if f["path"] in (at, f"{at}/__init__.py")), "")
        inside = _say([(f["path"], "") for f in files], room // 3) if len(files) > 1 else ", ".join(p["name"] for p in parts)[:room // 3]
        return (f"{at}: {about or 'it does not say what it is for'}\n{len(files)} file{'s' if len(files) != 1 else ''}, "
                f"{sum(f['lines'] for f in files):,} lines, {len(parts)} functions and classes: {inside}.\n"
                f"It uses: {_say(source.uses((at, '')), room // 3)}.\nIt is used by: {_say(source.used_by((at, '')), room // 3)}.")
    with connect() as con:
        links = con.execute("SELECT COUNT(*) FROM links WHERE to_path NOT IN ('', '*')").fetchone()[0]
    return "\n".join([f"My code, read from my source as it is now: {sum(r['files'] for r in regions)} files, "
                      f"{sum(r['lines'] for r in regions):,} lines, {sum(r['parts'] for r in regions):,} functions and classes, "
                      f"{links:,} connections between them.",
                      *(f"- {r['path']}: {r['about'] or 'no description'} ({r['files']} files, {r['parts']} functions and classes)"
                        for r in regions), "Name a file, a folder or a function and I say what it does, what it uses and what uses it."])


def _told(changes: List[Change], room: int) -> str:
    """Changes in words, by folder, the largest first, with the functions that are new or gone."""
    by: Dict[str, List[Change]] = defaultdict(list)
    for c in changes:
        by[region(c.path)].append(c)
    said, left = [], 0
    for at, some in sorted(by.items(), key=lambda kv: -sum(c.added + c.removed for c in kv[1])):
        said.append(f"{at}: {len(some)} file{'s' if len(some) != 1 else ''}, +{sum(c.added for c in some)} −{sum(c.removed for c in some)} lines")
        for c in sorted(some, key=lambda c: -(c.added + c.removed)):
            names = "; ".join(f"{how}: {', '.join(c.parts[how])}" for how in ("new", "gone", "changed") if c.parts[how])
            one = f"  - {c.path} ({c.what}, +{c.added} −{c.removed})" + (f" {names}" if names else "")
            if len("\n".join([*said, one])) > room:
                left += 1
            else:
                said.append(one)
    return "\n".join(said) + (f"\n{left} more files changed; name one and I show it." if left else "")


def what_changed(question: str = "") -> str:
    """What has changed in ELI's code: what this version brought beside the one before it, and what has been changed here
    since; for a file the question names, line by line."""
    source = Source()
    source.look()
    kept, room = source.versions(), _room()
    if not kept:
        return "I have no copy of my source to compare with yet."
    before = kept[1] if len(kept) > 1 else ""
    for path in [p for p in source.named(question) if "." in p.rpartition("/")[2]]:
        shown = source.difference(path, before or kept[0])
        if shown:
            from eli.cognition.context_budget import head_and_tail
            return f"{path}, now beside version {before or kept[0]}:\n\n```diff\n{head_and_tail(shown)}\n```"
    said = []
    if before:
        said.append(f"What {kept[0]} changed beside {before}:\n" + (_told(source.changed(before, kept[0]), room) or "nothing in my source."))
    else:
        said.append(f"{kept[0]} is the first version whose source I kept, so I can't show what it changed beside the one before it; "
                    "from the next one on I can.")
    since = source.changed(kept[0])
    said.append(f"Changed on this computer since {kept[0]} first ran here:\n{_told(since, room)}" if since else
                f"Nothing has been changed on this computer since {kept[0]} first ran here.")
    return "\n\n".join(said)
