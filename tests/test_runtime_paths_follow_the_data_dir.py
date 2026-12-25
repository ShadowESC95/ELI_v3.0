"""Runtime state must live in the user's data dir, not the installation.

`project_root()` is the source tree in dev and the READ-ONLY AppImage mount on a
packaged install, so `project_root()/artifacts/...` silently fails to persist —
or reads a file that was written somewhere else entirely.

Live at 2.3.2: the model loaded at ctx=8192 and the streaming guard still logged
"truncated to fit n_ctx=2048", trimming memory context to 400 chars and capping
output at 128 tokens. `_effective_n_ctx()` read the runtime snapshot from
project_root()/artifacts while the loader had written it to
~/.local/share/ELI_v3/artifacts — so the read never found it and fell through to
a conservative default. ELI was budgeting every prompt against a context it was
not using.
"""
import importlib

import pytest

from eli.core import paths


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path))
    yield tmp_path


def _reload(name):
    mod = importlib.import_module(name)
    return importlib.reload(mod)


@pytest.mark.parametrize("module,func", [
    ("eli.planning.autonomy_scheduler", "scheduler_state_path"),
    ("eli.execution.operator_actions", "queue_path"),
    ("eli.planning.attention_queue", "attention_path"),
    ("eli.planning.attention_queue", "told_path"),
])
def test_runtime_state_lives_in_the_data_dir(module, func, data_dir):
    m = _reload(module)
    p = getattr(m, func)()
    assert str(p).startswith(str(data_dir)), f"{module}.{func}() escaped to {p}"


def test_the_operator_console_reads_the_files_their_owners_write(data_dir, monkeypatch):
    """Its own project_root()/artifacts paths named files that are not there on an install, and the
    console's two queue readers ignored the queue's own override, so they read another file."""
    from eli.execution import operator_actions
    from eli.planning import goal_store, proposal_queue
    from eli.runtime import operator_state
    recent, status = operator_state.safe_recent_proposals(), operator_state.safe_self_model_status()
    assert recent["queue_path"] == str(proposal_queue.queue_path())
    assert recent["archive_path"] == str(proposal_queue.archive_path())
    assert status["goal_store_path"] == str(goal_store.goal_store_path())
    for shown in (recent["queue_path"], recent["archive_path"], status["goal_store_path"],
                  status["runtime_snapshot_path"]):
        assert shown.startswith(str(data_dir)), shown
    elsewhere = data_dir / "elsewhere" / "queue.jsonl"
    monkeypatch.setenv("ELI_PROPOSAL_QUEUE_PATH", str(elsewhere))
    assert operator_actions.queue_path() == proposal_queue.queue_path() == elsewhere
    assert operator_state.safe_recent_proposals()["queue_path"] == str(elsewhere)


def test_the_runtime_snapshot_is_written_whole_where_every_reader_reads_it(data_dir):
    """Two readers looked under the install folder, which an installed copy keeps no data in, and the load wrote
    the file in place, so a reader in another process could catch part of it."""
    from eli.runtime import runtime_snapshot as rs
    rs.save_snapshot({"model_name": "m.gguf", "n_ctx": 8192})
    assert str(rs.snapshot_path()).startswith(str(data_dir))
    assert rs.saved_snapshot() == {"model_name": "m.gguf", "n_ctx": 8192}
    rs.update_snapshot(live_inference_memory={"rss_mb": 1})
    assert rs.saved_snapshot() == {"model_name": "m.gguf", "n_ctx": 8192, "live_inference_memory": {"rss_mb": 1}}
    assert [p.name for p in rs.snapshot_path().parent.iterdir()] == ["runtime_snapshot.json"], "no scratch file left"


