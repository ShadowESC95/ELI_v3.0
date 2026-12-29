"""MOVE_FILE, COPY_FILE, DELETE_FILE and PRINT_FILE: a file or folder found by the name it is given. Nothing is written over unless
that is asked for, a deleted one goes to the system's trash, and runtime/undo keeps what each of them changes."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from eli.execution.effectors._base import asked_for, outside_allowed
from eli.system.named_files import file_meant, files_named
from eli.utils import platform_compat
from eli.utils.log import get_logger
from eli.utils.programs import find_program

log = get_logger(__name__)


def _said(action: str, ok: bool, msg: str, **more: Any) -> Dict[str, Any]:
    return {"ok": ok, "action": action, "content": msg, "response": msg, **({} if ok else {"error": msg}), **more}


def _holds_eli(path: Path) -> bool:
    """Whether home, or what ELI runs from, lies at or under `path`."""
    from eli.core.paths import data_dir, source_root
    return any(Path(p).resolve().is_relative_to(path.resolve()) for p in (Path.home(), source_root(), data_dir(), sys.prefix))


def _the_one(action: str, args: Dict[str, Any], do: str, *, folders: bool = True, changes: bool = True) -> Tuple[Path, Dict[str, Any]]:
    """The file or folder meant, or what to say instead of doing anything to it."""
    given = str(args.get("path") or "").strip()
    if not given:
        return Path(), asked_for(action, f"Which file should I {do}?", f"{do} {{answer}}", "path")
    path = Path(file_meant(given, folders=folders))
    if not os.path.lexists(path):
        return path, _said(action, False, f"I found nothing called {given} to {do}.", found=False)
    several: List[str] = [] if given == str(path) else list(files_named(given, folders=folders))
    if len(several) > 1:
        return path, _said(action, False, f"There are {len(several)} called {path.name}. Which one should I {do}?\n" + "\n".join(
            f"{n}. {one}" for n, one in enumerate(several, 1)), listed=[{"title": one, "ref": one} for one in several],
            follow_up={"action": action, "arg": "path", "field": "ref", "args": {k: v for k, v in args.items() if k != "path"}})
    if changes and _holds_eli(path):
        return path, _said(action, False, f"I left {path} where it is: your home folder or ELI itself is in it.")
    return path, outside_allowed(action, path) if changes else {}


def _goes_to(source: Path, args: Dict[str, Any]) -> Tuple[Path, str]:
    """Where a move or copy ends: in the folder `to`, made if a path to one is given, under the new `name`, which keeps the
    file's ending when it has none. With a folder that is not found: its name."""
    to, name = str(args.get("to") or "").strip(), Path(str(args.get("name") or "").strip()).name
    folder = source.parent
    if to:
        known = platform_compat.known_user_dir(to)
        folder = Path(os.path.abspath(os.path.expanduser(known or to))) if known or os.sep in to or "/" in to else Path(
            next((f for f in files_named(to, folders=True) if os.path.isdir(f)), ""))
        if not folder.name:
            return source, to
        if folder.suffix and source.is_file() and not folder.is_dir():
            folder, name = folder.parent, name or folder.name
    if name and source.is_file() and not Path(name).suffix:
        name += source.suffix
    return folder / (name or source.name), ""


def _h_move_or_copy(a: str, args: Any) -> Dict[str, Any]:
    args, copies = dict(args or {}), a == "COPY_FILE"
    do, done = ("copy", "Copied") if copies else ("move", "Moved") if args.get("to") else ("rename", "Renamed")
    source, instead = _the_one(a, args, do, changes=not copies)
    if instead:
        return instead
    if not (args.get("to") or args.get("name")):
        return asked_for(a, f"Where should I {'copy' if copies else 'move'} {source.name}?", f"{'copy' if copies else 'move'} {source} to {{answer}}", "to")
    target, missing = _goes_to(source, args)
    if missing:
        return asked_for(a, f"I found no folder called {missing}. Where should {source.name} go?", f"{do} {source} to {{answer}}", "to")
    refused = outside_allowed(a, target)
    if refused:
        return refused
    if os.path.lexists(target) and not (os.path.samefile(source, target) and target.name != source.name and not copies):
        if os.path.samefile(source, target):
            return _said(a, False, f"{source} is already there.", exists=True)
        if not args.get("overwrite") or target.is_dir():
            return _said(a, False, f"Did not {do} {source.name}: {target} is already there, and I left it as it is.", exists=True, path=str(source))
    if source.is_dir() and target.is_relative_to(source):
        return _said(a, False, f"{source} can't go inside itself.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not copies:
        shutil.move(str(source), str(target))
    elif source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target)
    return _said(a, True, f"{done} {source} to {target}.", path=str(target), source=str(source))


def _into_the_trash(path: Path) -> bool:
    """Whether the system's trash took it. Nothing here removes a file for good. The trash is made in the account's data
    folder, which a new account does not have yet, and Qt makes the one and not the other."""
    from eli.runtime.undo import keep
    keep(path, gone=True)
    try:
        from PySide6.QtCore import QFile, QStandardPaths
        Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)).mkdir(mode=0o700, parents=True, exist_ok=True)
        return bool(QFile.moveToTrash(str(path)))
    except ImportError:   # ELI without its window
        gio = find_program("gio")
        return bool(gio and subprocess.run([gio, "trash", "--", str(path)], capture_output=True).returncode == 0)


def _h_delete_file(a: str, args: Any) -> Dict[str, Any]:
    path, instead = _the_one(a, dict(args or {}), "delete")
    if instead:
        return instead
    if _into_the_trash(path):
        return _said(a, True, f"Moved {path} to the trash.", path=str(path))
    return _said(a, False, f"I left {path} where it is: there is no trash here to put it in.", path=str(path))


_OFFICE = frozenset((".doc", ".docx", ".odt", ".rtf", ".ppt", ".pptx", ".odp", ".xls", ".xlsx", ".ods", ".csv", ".html", ".htm"))


def _h_print_file(a: str, args: Any) -> Dict[str, Any]:
    path, instead = _the_one(a, dict(args or {}), "print", folders=False, changes=False)
    if instead:
        return instead
    if path.is_dir():
        return _said(a, False, f"{path} is a folder: name a file in it to print.")
    if platform_compat.WINDOWS:
        sent = platform_compat.start_file(str(path), "print")
        return _said(a, sent, f"Sent {path.name} to the printer." if sent else f"No program here prints {path.suffix or path.name}.", path=str(path))
    office = find_program("soffice") or find_program("libreoffice")
    printer = find_program("lp")
    if not printer or path.suffix.lower() in _OFFICE and not office:
        return _said(a, False, f"I can't print {path.name} here: {'LibreOffice, which prints that kind of file,' if printer else 'the printing system (CUPS)'} is not installed.")
    ran = subprocess.run([office, "--headless", "-p", str(path)] if path.suffix.lower() in _OFFICE else [printer, "--", str(path)],
                         capture_output=True, text=True, errors="replace")
    said = (ran.stderr or ran.stdout).strip()
    if ran.returncode:
        return _said(a, False, f"{path.name} was not printed: {said or 'the printing system refused it'}", path=str(path))
    return _said(a, True, f"Sent {path.name} to the printer.", path=str(path), printed=said)


from eli.execution.effectors.registry import register as _register  # noqa: E402 - the registry imports this module

for _action, _fn in {"MOVE_FILE": _h_move_or_copy, "COPY_FILE": _h_move_or_copy, "DELETE_FILE": _h_delete_file, "PRINT_FILE": _h_print_file}.items():
    _register(_action, _fn)
