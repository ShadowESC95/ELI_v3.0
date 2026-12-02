from __future__ import annotations
import dataclasses
import json
import os
import tempfile
import threading
from pathlib import Path
from time import time
from typing import Any, Dict, Optional
from eli.world.agency.world_constitution import get_world_constitution, get_world_identity
from eli.world.core.ontology import get_default_rooms
from eli.world.core.schemas import AwarenessState, AvatarState, EliWorldState, WorldAction, WorldEvent, WorldObject

from eli.utils.log import get_logger

log = get_logger(__name__)


def _world_dir() -> Path:
    """Return the absolute path to the world state directory.

    Resolved through get_paths(), so it does not depend on the working directory.
    Override: ELI_WORLD_DIR.
    """
    override = os.environ.get("ELI_WORLD_DIR")
    if override:
        return Path(override).expanduser().resolve()
    try:
        from eli.core.paths import get_paths as _gp
        return Path(_gp().artifacts_dir) / "world"
    except Exception:
        # Fallback: resolve relative to this file → project root / artifacts / world
        return Path(__file__).resolve().parents[4] / "artifacts" / "world"


def world_dir() -> Path:
    """Public accessor for the world state directory, resolved at every call, never kept."""
    return _world_dir()


def state_file() -> Path:
    """The world state file, in world_dir() as it resolves now."""
    return world_dir() / "eli_world_state.json"


_CORRUPT_BACKUP_KEEP = 5
# Serialises the read-modify-write swap; the GUI, the daemon and the panel timer all write this file.
_SAVE_LOCK = threading.RLock()

# These logs grow on every autonomy tick and only their tail is read, so they are trimmed.
_JSONL_MAX_LINES = int(os.environ.get("ELI_WORLD_LOG_MAX_LINES", "20000"))
_JSONL_CHECK_EVERY = 250          # stat() cost, not a rewrite, on most appends
_jsonl_since_check: Dict[str, int] = {}


def _trim_jsonl(path: Path, max_lines: int = 0) -> None:
    """Keep the newest `max_lines` of an append-only log. Never raises.

    Counted rather than size-capped so a trim never splits a JSON line. The first append to a path
    in a process always checks; after that, every N appends.
    """
    limit = max_lines or _JSONL_MAX_LINES
    if limit <= 0:
        return
    key = str(path)
    if key in _jsonl_since_check:
        n = _jsonl_since_check[key] + 1
        if n < _JSONL_CHECK_EVERY:
            _jsonl_since_check[key] = n
            return
    _jsonl_since_check[key] = 0
    try:
        if not path.exists():
            return
        with path.open("r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        if len(lines) <= limit:
            return
        keep_lines = lines[-limit:]
        tmp = path.with_suffix(path.suffix + ".trim")
        with tmp.open("w", encoding="utf-8") as f:
            f.writelines(keep_lines)
        os.replace(tmp, path)      # atomic; a crash mid-trim leaves the original
        log.debug("world log %s trimmed %d → %d lines", path.name, len(lines), len(keep_lines))
    except Exception:
        log.debug("world log trim failed for %s", path, exc_info=True)


def _prune_corrupt_backups(state_path: Path, keep: int = _CORRUPT_BACKUP_KEEP) -> None:
    """Keep only the newest corrupt-state backups to avoid unbounded disk use."""
    try:
        backups = sorted(
            state_path.parent.glob(f"{state_path.stem}.corrupt_*.json"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for old in backups[keep:]:
            try:
                old.unlink()
            except Exception:
                log.debug("suppressed exception", exc_info=True)
    except Exception:
        log.debug("suppressed exception", exc_info=True)

def _fit(cls, data: Any):
    """Build `cls` from a saved dict, ignoring fields it no longer declares.

    A renamed or dropped field must not get the whole world filed as corrupt.
    """
    if not isinstance(data, dict):
        return cls()
    known = {f.name for f in dataclasses.fields(cls)}
    extra = set(data) - known
    if extra:
        log.debug("world state: ignoring unknown %s field(s) %s", cls.__name__, sorted(extra))
    try:
        return cls(**{k: v for k, v in data.items() if k in known})
    except TypeError:
        # A required field is missing: better to lose one record than the whole world.
        log.debug("world state: could not rebuild %s from %s", cls.__name__, sorted(data), exc_info=True)
        return None


def _fit_all(cls, items) -> list:
    built = [_fit(cls, i) for i in (items or [])]
    return [b for b in built if b is not None]


def _state_from_dict(data: Dict[str, Any]) -> EliWorldState:
    state = EliWorldState()
    state.world_name = data.get("world_name", state.world_name)
    state.identity = data.get("identity") or get_world_identity()
    state.constitution = data.get("constitution") or get_world_constitution()
    state.awareness = _fit(AwarenessState, data.get("awareness", {})) or AwarenessState()
    state.avatar = _fit(AvatarState, data.get("avatar", {})) or AvatarState()
    state.rooms = data.get("rooms") or get_default_rooms()
    spaces = data.get("spaces")
    state.spaces = {str(k): dict(v) for k, v in spaces.items() if isinstance(v, dict)} if isinstance(spaces, dict) else {}
    objects = {k: _fit(WorldObject, v) for k, v in (data.get("objects") or {}).items()}
    state.objects = {k: v for k, v in objects.items() if v is not None}
    state.events = _fit_all(WorldEvent, data.get("events", [])[-300:])
    state.actions = _fit_all(WorldAction, data.get("actions", [])[-300:])
    state.goals = data.get("goals", [])
    state.habits = data.get("habits", [])
    state.timestamp = data.get("timestamp", time())
    return state

class EliWorldStorage:
    """The world kept in one state file, its event and action logs beside it. With no `state_path`,
    the file is state_file() as it resolves at each use, so a long-lived storage (the autonomy
    engine's) follows the data folder instead of the one there was when it was made."""

    def __init__(self, state_path: Optional[Path] = None):
        self._state_path = Path(state_path) if state_path is not None else None
        self._ensure()

    @property
    def state_path(self) -> Path:
        return self._state_path if self._state_path is not None else state_file()

    @state_path.setter
    def state_path(self, value: Optional[Path]) -> None:
        self._state_path = Path(value) if value is not None else None

    def _ensure(self) -> Path:
        folder = self.state_path.parent
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def load(self) -> EliWorldState:
        if not self.state_path.exists():
            state = EliWorldState(identity=get_world_identity(), constitution=get_world_constitution(), rooms=get_default_rooms())
            self.save(state)
            return state
        try:
            raw = self.state_path.read_text(encoding="utf-8")
        except OSError as exc:
            # A transient read failure (EIO/EBUSY) is not corruption.
            log.warning("world state unreadable; keeping the file", exc_info=True)
            return self._stand_in(f"it could not be read ({type(exc).__name__}: {exc})")
        try:
            data = json.loads(raw)
        except ValueError:
            # Genuinely unparseable. This is the only case that earns a backup.
            log.warning("world state is not valid JSON; filing it as corrupt")
            data = None
        if data is not None:
            try:
                return _state_from_dict(data)
            except Exception as exc:
                # The JSON parsed, so the data on disk is intact: keep the file and start fresh in memory.
                log.warning("world state parsed but could not be rebuilt; leaving "
                            "the file in place", exc_info=True)
                return self._stand_in(f"this build could not rebuild it ({type(exc).__name__}: {exc})")
        corrupt = self.state_path.with_suffix(f".corrupt_{int(time())}.json")
        try:
            self.state_path.rename(corrupt)
        except Exception:
            log.debug("could not file the corrupt world state aside", exc_info=True)
        _prune_corrupt_backups(self.state_path)
        state = EliWorldState(identity=get_world_identity(), constitution=get_world_constitution(), rooms=get_default_rooms())
        self.save(state)
        return state

    def _stand_in(self, why: str) -> EliWorldState:
        """A default world to work with in memory while the one on disk cannot be read. It carries
        where it stands in for, and save() never writes it over that file: the next save after a
        failed read used to replace the user's rooms, objects, goals and habits with the default."""
        state = EliWorldState(identity=get_world_identity(), constitution=get_world_constitution(),
                              rooms=get_default_rooms())
        object.__setattr__(state, "_stands_in_for", (str(self.state_path), why))
        return state

    def save(self, state: EliWorldState) -> bool:
        """Atomically persist the world state. False, with nothing written, for a stand-in world
        (see _stand_in) while the file it stands in for is still there.

        The scratch file is unique per write and the swap is serialised: several writers share this file.
        """
        stands_in = getattr(state, "_stands_in_for", None)
        if stands_in and Path(stands_in[0]).exists():
            log.warning("the world on disk at %s was not read (%s); it is left as it is and this change "
                        "is not saved over it", stands_in[0], stands_in[1])
            return False
        self._ensure()
        state.timestamp = time()
        payload = json.dumps(state.to_dict(), indent=2, ensure_ascii=False)
        with _SAVE_LOCK:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self.state_path.parent),
                prefix=f"{self.state_path.stem}.",
                suffix=".tmp",
            )
            tmp = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                    fh.flush()
                    os.fsync(fh.fileno())
                tmp.replace(self.state_path)
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    log.debug("world-state scratch cleanup failed", exc_info=True)
                raise
        return True

    def append_event(self, event: WorldEvent) -> None:
        path = self._ensure() / "events.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event.__dict__, ensure_ascii=False) + "\n")
        _trim_jsonl(path)

    def append_action(self, action: WorldAction) -> None:
        path = self._ensure() / "actions.jsonl"
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(action.__dict__, ensure_ascii=False) + "\n")
        _trim_jsonl(path)
