"""What ELI changes on disk, kept so that it can be put back.

Python tells an audit hook of every file about to be written, moved, deleted or made, and of every program about
to start. While an action runs (`recording`, which the executor opens for each run), what is about to change is
kept first, so every action, plugin and shell command is covered without knowing of it:

    written over or added to    a copy of what was there
    deleted, moved or replaced  a hard link to it where the disk has them: nothing is copied
    made                        that it was not there
    by a shell command          the paths it changes, as execution/shell_gate.changes reads them

A change that cannot be kept (no room for the copy) is stopped before it happens. `undo()` puts back what the last
turn changed, or all that a goal did, newest first; it is recorded like any run, so it can be undone as well.

What ELI writes of its own state is left out: a change counts when the run was told the path or says it, or when it
lies outside ELI's own folders. What is kept lies on the disk it came from, readable by the owner alone, and the
oldest is given up first so that it never holds more than that disk has free. Not seen: what a program other than
the commands `changes` knows does by itself, and files written by a library's own C code.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import stat
import sys
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

_RECORD = "record.json"
_NO_FILES = ("/proc/", "/sys/", "/dev/")          # the kernel's, not files on a disk
_BESIDE = ".eli-undo"                             # at the top of a disk other than the one ELI's data is on


def _home() -> Path:
    from eli.core.paths import data_dir
    return Path(data_dir()) / "undo"


def _there(path: str) -> Optional[os.stat_result]:
    try:
        return os.lstat(path)
    except OSError:
        return None


def _under(path: str, folder: Any) -> bool:
    folder = os.path.abspath(str(folder))
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def _files(path: str) -> Iterator[str]:
    yield path
    if os.path.isdir(path) and not os.path.islink(path):
        for at, folders, names in os.walk(path):
            yield from (os.path.join(at, name) for name in folders + names)


def _remove(path: str) -> None:
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif _there(path):
        os.unlink(path)


def _store(path: str, entry: str) -> str:
    """Where `entry` keeps something from `path`: on the disk it is on, so a hard link can hold it, else in ELI's data."""
    home = _home()
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    top = os.path.dirname(path)
    disk = os.stat(top).st_dev
    if disk != os.stat(home).st_dev:
        while os.path.dirname(top) != top and os.stat(os.path.dirname(top)).st_dev == disk:
            top = os.path.dirname(top)
        beside = os.path.join(top, _BESIDE, entry)
        try:
            os.makedirs(beside, mode=0o700, exist_ok=True)
            return beside
        except OSError:
            log.debug("[UNDO] nothing can be kept on %s itself", top)
    (home / entry).mkdir(mode=0o700, exist_ok=True)
    return str(home / entry)


def entries() -> List[Dict[str, Any]]:
    """What can be put back, oldest first."""
    found = []
    for record in sorted(_home().glob(f"*/{_RECORD}")):
        try:
            found.append(json.loads(record.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            log.warning("[UNDO] %s cannot be read", record)
    return found


def _forget(entry: Dict[str, Any]) -> None:
    for folder in {*entry["stores"], str(_home() / entry["id"])}:
        shutil.rmtree(folder, ignore_errors=True)


def forget_on_other_disks() -> None:
    """For a memory reset, which clears ELI's data folder itself: what is kept outside it goes too."""
    for entry in entries():
        for store in entry["stores"]:
            if not _under(store, _home()):
                shutil.rmtree(store, ignore_errors=True)


def _make_room(need: int, store: str) -> None:
    """Give up the oldest entries until what is kept, and `need` more, is no more than the disk has free."""
    held = entries()
    while need + sum(e["bytes"] for e in held) > shutil.disk_usage(store).free - need:
        if not held:
            if need:
                raise OSError(errno.ENOSPC, f"there is no room to keep {need / 1e9:.1f} GB as it was")
            return
        log.info("[UNDO] no longer kept, for room: what %s changed", held[0]["action"])
        _forget(held.pop(0))


class _Recording:
    def __init__(self, action: str, args: Any) -> None:
        self.id, self.action, self.args, self.result = str(time.time_ns()), action, args, None
        self.changes: List[Dict[str, Any]] = []
        self.stores: List[str] = []
        self.links: Dict[Tuple[int, int], str] = {}            # (disk, file) -> the link it is kept by
        self.bytes = 0

    def hold(self, path: Any, gone: bool = False) -> None:
        """Keep what `path` is now, the first time it is about to change; `gone`: it is taken away, not written into."""
        path = os.path.abspath(os.fsdecode(path))
        if path.startswith(_NO_FILES) or "__pycache__" in path or _BESIDE in path or _under(path, _home()):
            return
        was = _there(path)
        linked = None if gone or was is None else self.links.pop((was.st_dev, was.st_ino), None)
        if linked:                                             # moved here in this run: a link would change with it
            shutil.copy2(path, linked + "~")
            os.replace(linked + "~", linked)
        if any(_under(path, c["path"]) for c in self.changes):
            return
        if was is None:
            while not _there(os.path.dirname(path)):           # made along with the folders it is in
                path = os.path.dirname(path)
            self.changes.append({"path": path, "kept": ""})
            return
        if not (stat.S_ISREG(was.st_mode) or stat.S_ISDIR(was.st_mode) or stat.S_ISLNK(was.st_mode)):
            return
        store = _store(path, self.id)
        if store not in self.stores:
            self.stores.append(store)
        kept = os.path.join(store, str(len(self.changes)))
        size = sum((_there(f) or was).st_size for f in _files(path))
        try:
            self._keep(path, kept, size, gone)
        except (OSError, shutil.Error) as why:
            shutil.rmtree(kept, ignore_errors=True)
            raise PermissionError(f"{path} was left as it is: {getattr(why, 'strerror', None) or why}") from None
        self.bytes += size
        self.changes.append({"path": path, "kept": kept, "was": [was.st_size, was.st_mtime_ns, was.st_ino]})

    def _keep(self, path: str, kept: str, size: int, gone: bool) -> None:
        def link(a, b, **_):
            os.link(a, b, **({"follow_symlinks": False} if os.link in os.supports_follow_symlinks else {}))
            at = os.lstat(b)
            self.links[(at.st_dev, at.st_ino)] = os.fspath(b)

        def copy(a, b, **_):
            shutil.copy2(a, b, follow_symlinks=False)

        for put in ((link, copy) if gone else (copy,)):
            if put is copy:
                _make_room(size, os.path.dirname(kept))
            try:
                if os.path.isdir(path) and not os.path.islink(path):
                    shutil.copytree(path, kept, symlinks=True, copy_function=put)
                else:
                    put(path, kept)
                return
            except (OSError, shutil.Error):
                if put is copy:
                    raise
                shutil.rmtree(kept, ignore_errors=True)       # a disk without hard links

    def before(self, event: str, args: tuple) -> None:
        if event == "subprocess.Popen":
            self._program(args[1], args[2])
        elif event == "open":
            path, _mode, flags = args
            if not isinstance(path, int) and int(flags or 0) & (os.O_WRONLY | os.O_RDWR):
                self.hold(os.path.realpath(os.fsdecode(path)))
        elif event in ("os.rename", "os.link", "os.symlink"):
            if event == "os.rename":
                self.hold(args[0], gone=True)
            self.hold(args[1], gone=True)
        elif event == "os.truncate":
            if not isinstance(args[0], int):
                self.hold(args[0])
        elif event == "os.mkdir" and _there(args[0]):
            return                                             # it is there: none is made
        elif event == "shutil.rmtree" or args[-1] == -1:       # else a step of a tree walk, already kept whole
            self.hold(args[0], gone=True)

    def _program(self, argv: Any, folder: Any) -> None:
        import shlex
        from eli.execution.shell_gate import changes
        words = (shlex.split(argv, posix=os.name != "nt") if isinstance(argv, str) else
                 [os.fsdecode(w) for w in argv])
        at = os.path.abspath(os.fsdecode(folder or os.getcwd()))
        line = next((after for flag, after in zip(words, words[1:]) if flag.lower() in ("-c", "/c")), words)
        for path, gone in changes(line, at):
            self.hold(path, gone=gone)
        for word in words[1:]:
            path = os.path.join(at, os.path.expanduser(word))
            if os.sep in word and not _there(path) and os.path.isdir(os.path.dirname(path)):
                self.hold(path)                                # what it is told to make ("pandoc a.md -o /x/a.pdf")

    def finish(self) -> None:
        from eli.core import paths
        from eli.execution.route_contracts import changes_something
        told = set(_paths_in([self.args, self.result]))
        own = [folder() for folder in (paths.data_dir, paths.config_dir, paths.cache_dir, paths.db_dir, paths.logs_dir,
                                       paths.models_dir)]
        kept = []
        for change in self.changes:
            path, now = change["path"], _there(change["path"])
            was = change.pop("was", None)
            if was == (now and [now.st_size, now.st_mtime_ns, now.st_ino]):
                continue                                       # it is as it was
            if (any(_under(path, t) or _under(t, path) for t in told)
                    or (changes_something(self.action) and not any(_under(path, o) for o in own))):
                kept.append({**change, "left": now is not None, "file": was[-1] if was else 0})
        if not kept:
            _forget({"id": self.id, "stores": self.stores})
            return
        from eli.kernel.request_context import request_id_var, user_scope
        from eli.runtime.authority_gate import GOAL, caller, kinds_of
        kind, who, _yes = caller()
        _make_room(0, str(_home().parent))
        entry = {"id": self.id, "action": self.action, "ended": time.time_ns(), "user": user_scope() or "",
                 "turn": request_id_var.get() or "", "goal": who if kind == GOAL else "",
                 "kinds": kinds_of(self.action, self.args)[1], "bytes": self.bytes,
                 "stores": self.stores, "changes": kept}
        folder = _home() / self.id
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        (folder / _RECORD).write_text(json.dumps(entry), encoding="utf-8")


def _paths_in(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _paths_in(item)
    elif isinstance(value, (str, os.PathLike)):
        path = os.path.expanduser(os.fspath(value).strip())
        if os.path.isabs(path) and os.path.dirname(path) != path:
            yield os.path.abspath(path)


_UNDER_WAY: ContextVar[Optional[_Recording]] = ContextVar("eli_undo_recording", default=None)
_CHANGES = frozenset({"open", "os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.truncate", "os.link", "os.symlink",
                      "shutil.rmtree", "subprocess.Popen"})


def _about_to(event: str, args: tuple) -> None:
    if event not in _CHANGES:
        return
    recording = _UNDER_WAY.get()
    if recording is None:
        return
    token = _UNDER_WAY.set(None)                               # what keeping does itself is not recorded
    try:
        recording.before(event, args)
    finally:
        _UNDER_WAY.reset(token)


sys.addaudithook(_about_to)


@contextmanager
def recording(action: str, args: Any = None) -> Iterator[_Recording]:
    """While inside, what changes on disk is kept first. A run inside another is part of it."""
    outer = _UNDER_WAY.get()
    if outer is not None:
        yield outer
        return
    run = _Recording(str(action or "").upper(), args)
    token = _UNDER_WAY.set(run)
    try:
        yield run
    finally:
        _UNDER_WAY.reset(token)
        try:
            if run.changes:
                run.finish()
        except OSError:
            log.warning("[UNDO] what %s changed cannot be put back: it could not be recorded", run.action, exc_info=True)


def keep(path: Any) -> None:
    """For a run about to have a program write over `path` that this cannot see: keep what is there first."""
    recording = _UNDER_WAY.get()
    if recording is not None:
        token = _UNDER_WAY.set(None)
        try:
            recording.hold(path)
        finally:
            _UNDER_WAY.reset(token)


def undo(goal: str = "") -> Dict[str, Any]:
    """Put back what the last turn that changed something did, or all that `goal` did: {"of": the actions, "back":
    [paths], "since": [those that had been changed again after it], "failed": [(path, why)], "by_itself": [(turn,
    kind) of each that was a goal's step (authority_gate.kinds_of)]}."""
    from eli.kernel.request_context import user_scope
    mine = [e for e in entries() if e["user"] == (user_scope() or "")]
    last = mine[-1] if mine else {}
    chosen = [e for e in mine if (e["goal"] == goal if goal else e["id"] == last["id"] or
                                  (last["turn"] and e["turn"] == last["turn"]))]
    out: Dict[str, Any] = {"of": [e["action"] for e in chosen],
                           "by_itself": sorted({(e["turn"], k) for e in chosen if e["goal"] for k in e["kinds"]}), "back": [], "failed": [], "since": [
        c["path"] for e in chosen for c in e["changes"] if (_there(c["path"]) is not None) != c["left"]
        or any(_there(f).st_mtime_ns > e["ended"] for f in _files(c["path"]) if _there(f))]}
    for entry in reversed(chosen):
        failed = len(out["failed"])
        for change in reversed(entry["changes"]):
            try:
                _put_back(**{k: change[k] for k in ("path", "kept", "file")})
                out["back"].append(change["path"])
            except OSError as why:
                out["failed"].append((change["path"], why.strerror or str(why)))
        if len(out["failed"]) == failed:
            _forget(entry)
    return out


def _put_back(path: str, kept: str, file: int) -> None:
    now = _there(path)
    if kept and now and now.st_ino == file and stat.S_ISREG(now.st_mode):
        if not os.path.samefile(kept, path):
            shutil.copy2(kept, path)                           # still the same file: other names of it follow
        return
    _remove(path)
    if kept:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.move(kept, path)
