"""Every place ELI keeps state, for a test run: one folder holds all of it.

The suite conftest puts it in its throwaway sandbox (artifacts/_pytest). A module that reaches every
store (tests/test_api_server.py, tests/test_world_spatial_feed.py) also puts it in a folder of its own
with `own_state`, which notes anything opened under this machine's state meanwhile, and both check it
with `stores()`. The list was the conftest's alone, so a module run without the conftest read and wrote
this machine's records: the owner's thoughts, agenda, world and models on a developer's machine.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Tuple


def state_env(root: Path) -> Dict[str, str]:
    """The environment that puts every store under `root`."""
    from eli.utils.platform_compat import _XDG_KEYS
    root = Path(root)
    db = root / "db"
    return {
        "ELI_ARTIFACTS_DIR": str(root),
        "ELI_DATA_DIR": str(root),
        "ELI_LEARNING_DIR": str(root / "training"),
        "ELI_CONFIG_DIR": str(root / "config"),
        "ELI_GPU_PACK_LOG": str(root / "gpu-pack.log"),
        "ELI_VOICE_REFS_DIR": str(root / "voice_profiles"),
        "ELI_KEYS_DIR": str(root / "eli-keys"),                  # licence keys every ELI product shares
        "ELI_PLUGINS_DIR": str(root / "plugins"),
        "ELI_CAPABILITIES_DOC": str(root / "capabilities_and_actions.md"),
        "ELI_USER_DB": str(db / "user.sqlite3"),
        "ELI_MEMORY_DB": str(db / "user.sqlite3"),
        "ELI_CACHE_DIR": str(root / "cache"),
        "ELI_DB_DIR": str(db),
        "ELI_AGENT_DB": str(db / "agent.sqlite3"),
        "ELI_PERSONA_AUTO_PATH": str(root / "persona.auto.txt"),
        "ELI_NOTEBOOK_DIR": str(root / "eli_notebook"),
        "ELI_WORLD_DIR": str(root / "world"),
        "ELI_LAST_TRACE_PATH": str(root / "last_trace.json"),
        "ELI_ORCHESTRATOR_AUDIT_DB": str(db / "orchestrator_audit.sqlite3"),
        "ELI_CAPABILITY_STATE_DB": str(db / "capability_state.sqlite3"),
        "ELI_AUDIT_HMAC_KEY": "eli-pytest-audit-key-not-a-real-secret",
        "ELI_DOCUMENT_INDEX_DB": str(db / "documents.sqlite3"),
        "ELI_AGENDA_DB": str(db / "agenda.sqlite3"),
        "ELI_CALENDAR_FILE": str(root / "calendar.ics"),
        "ELI_AGENDA_NOTIFY": "0",
        "ELI_SETTINGS_FILE": str(root / "settings.json"),
        **{f"XDG_{key}_DIR": str(root / "home" / name.capitalize()) for name, key in _XDG_KEYS.items()},
    }


TEST_OWNER_ID = "a-test-owner"


def said_at(lines, at: float, *, session_id: str = "an-earlier-launch", user_id=None) -> None:
    """(role, text) lines stored as the memory stores a conversation, then dated a minute apart, the last at `at`."""
    from eli.memory.memory import get_memory
    mem = get_memory()
    ids = [mem.add_conversation_turn(role, text, session_id=session_id, user_id=user_id) for role, text in lines]
    assert all(ids), "every line was stored"
    con = mem._get_connection()
    try:
        for back, row in enumerate(reversed(ids)):
            con.execute("UPDATE conversation_turns SET timestamp = ?, ts = ? WHERE id = ?", (at - 60 * back,) * 2 + (row,))
        con.commit()
    finally:
        con.close()


def seed_identity(config_dir: Path) -> None:
    folder = Path(config_dir)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "user_id").write_text(TEST_OWNER_ID, encoding="utf-8")


def stores() -> Dict[str, Path]:
    """Each store as ELI resolves it now."""
    from eli.cognition import persona
    from eli.core import paths
    from eli.core.runtime_settings import _settings_file
    from eli.memory.vector_store import _get_index_paths
    from eli.planning.goal_store import _default_goal_store
    from eli.runtime.evidence_ledger import _default_db_path
    from eli.world.persistence import storage

    found = {
        "data folder": paths.data_dir(), "config folder": paths.config_dir(), "training folder": paths.learning_dir(),
        "user DB": paths.user_db_path(), "memory DB": paths.memory_db_path(), "agent DB": paths.agent_db_path(),
        "orchestrator audit DB": paths.orchestrator_audit_db_path(),
        "capability state DB": paths.capability_state_db_path(), "document index DB": paths.document_index_db_path(),
        "agenda DB": paths.agenda_db_path(), "calendar": paths.calendar_ics_path(),
        "persona overlay": paths.persona_auto_path(), "persona overlay (persona module)": persona.auto_path(),
        "notebook": paths.notebook_dir(), "settings": _settings_file(), "goal store": _default_goal_store(),
        "downloaded plugins": paths.plugins_dir(),
        "evidence ledger": _default_db_path(), "world state": storage.state_file(), "world folder": storage.world_dir(),
    }
    found.update({f"vector index {Path(p).name}": p for p in _get_index_paths(create=False)})
    return {name: Path(p).expanduser().resolve() for name, p in found.items()}


def outside(root: Path) -> Dict[str, Path]:
    """The stores that resolve anywhere but under `root`."""
    safe = Path(root).resolve()
    return {name: p for name, p in stores().items() if p != safe and safe not in p.parents}


class OwnState:
    """What `own_state` holds: the folder, and every file or database opened, and every folder made,
    meanwhile under this machine's own state folders (test, path)."""

    def __init__(self, root: Path, roots: Tuple[str, ...], callers_sandbox: str = "") -> None:
        self.root = Path(root)
        self.roots = roots
        self.callers_sandbox = callers_sandbox
        self.opened_elsewhere: List[Tuple[str, str]] = []


_HELD: List[OwnState] = []
_HOOKED = [False]


def _note_opened(event, args) -> None:
    """Audit hook: a database connected, a file opened or a folder made under the machine's own state,
    while held (a folder made and left empty was missed when only opening was noted)."""
    if not _HELD or event not in ("open", "sqlite3.connect", "os.mkdir") or not args:
        return
    try:
        path = os.path.realpath(os.fsdecode(args[0]))
    except (TypeError, ValueError):
        return
    held = _HELD[-1]
    for own in (str(held.root.resolve()), held.callers_sandbox):
        if own and (path == own or path.startswith(own + os.sep)):
            return
    if any(path == r or path.startswith(r + os.sep) for r in held.roots):
        held.opened_elsewhere.append((os.environ.get("PYTEST_CURRENT_TEST", "").split(" ")[0], path))


def machines_own_state() -> Tuple[str, ...]:
    """This machine's state folders as ELI resolves them now (before a module sets its own): the data
    and config folders, the per-user root of an installed ELI, the checkout's artifacts and config,
    the generic id file, every store as it resolves, and every store the caller's environment names."""
    from eli.core import paths
    roots = {paths.data_dir(), paths.config_dir(), paths._frozen_user_root(), paths.project_root() / "artifacts",
             paths.project_root() / "config", Path.home() / ".eli_user_id", *stores().values()}
    names = state_env(Path(os.sep))
    roots |= {Path(v) for k, v in os.environ.items() if k in names and os.sep in v}
    return tuple(sorted({str(Path(r).expanduser().resolve()) for r in roots}))


@contextmanager
def own_state(root: Path) -> Iterator[OwnState]:
    """Every store under `root`, and test mode on (ELI_TEST_MODE), for as long as it is held, with the
    suite conftest or without it; what is opened under the machine's own state meanwhile, and any
    folder made there, is noted (`opened_elsewhere`). Put back as it was afterwards."""
    import pytest
    from eli.core.paths import data_dir, test_mode
    root = Path(root)
    held = OwnState(root, machines_own_state(), str(data_dir().resolve()) if test_mode() else "")
    seed_identity(root / "config")
    with pytest.MonkeyPatch.context() as mp:
        for name, value in state_env(root).items():
            mp.setenv(name, value)
        mp.setenv("ELI_TEST_MODE", "1")
        if not _HOOKED[0]:
            sys.addaudithook(_note_opened)
            _HOOKED[0] = True
        _HELD.append(held)
        try:
            yield held
        finally:
            _HELD.remove(held)
