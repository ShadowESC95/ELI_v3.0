"""What ELI changes on disk can be put back: kept before it changes, whatever changes it (eli/runtime/undo.py)."""
from __future__ import annotations

import os
import shutil

import pytest

from eli.execution.executor_enhanced import execute
from eli.execution.shell_gate import consent
from eli.kernel import request_context as rc
from eli.runtime import authority_gate as gate
from eli.runtime import undo


@pytest.fixture(autouse=True)
def _no_rule_of_the_owners_is_left():
    yield
    for this in gate.own_work():
        gate.allow_own_work(this, False)


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)
    monkeypatch.setattr("eli.execution.effectors.file_ops._full_control", lambda: True)
    monkeypatch.setattr(undo, "_home", lambda: tmp_path / "kept")
    at = tmp_path / "kite"
    (at / "sub" / "empty").mkdir(parents=True)
    (at / "a.txt").write_text("one")
    (at / "b.txt").write_text("two")
    (at / "sub" / "x.txt").write_text("deep")
    return at


def _state(at):
    return {p.relative_to(at).as_posix(): p.read_text() if p.is_file() else None for p in at.rglob("*")}


def _shell(line, at):
    with consent(line):
        return execute("SHELL_EXEC", {"cmd": line, "cwd": str(at)})


def _there_and_back(at, do):
    before = _state(at)
    assert do()["ok"]
    after = _state(at)
    assert after != before
    assert execute("UNDO", {})["ok"] and _state(at) == before
    assert execute("UNDO", {})["ok"] and _state(at) == after, "putting something back can be undone as well"
    assert execute("UNDO", {})["ok"] and _state(at) == before


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell's commands")
@pytest.mark.parametrize("line", [
    "rm a.txt", "rm -rf sub", "rm *.txt", "mv a.txt c.txt", "mv a.txt b.txt", "mv a.txt b.txt sub", "mv sub other",
    "cp a.txt b.txt", "cp -r sub copy", "mkdir -p m/n", "touch t.txt", "ln -s a.txt l", "cat a.txt | tee b.txt",
    "cd sub && rm x.txt", "rm -r sub && mkdir sub",
    "mv a.txt c.txt && cp b.txt c.txt", "mv a.txt c.txt && rm c.txt",
])
def test_what_a_shell_command_changed_goes_back(line, place):
    _there_and_back(place, lambda: _shell(line, place))


@pytest.mark.parametrize("args", [
    {"path": "a.txt", "content": "new", "overwrite": True}, {"path": "new.txt", "content": "new"},
    {"path": "in/a/folder/new.txt", "content": "new"},
])
def test_what_an_action_wrote_goes_back(args, place):
    _there_and_back(place, lambda: execute("CREATE_FILE", {**args, "path": str(place / args["path"])}))


def test_any_code_that_runs_in_an_action_is_covered_without_knowing_of_it(place):
    """An effector or a plugin that moves, replaces, adds to and deletes files, and calls nothing of this."""
    def work():
        with undo.recording("SOME_PLUGIN_ACTION"):
            (place / "a.txt").rename(place / "moved.txt")
            with (place / "moved.txt").open("a") as more:
                more.write(" and more")
            (place / "b.txt.new").write_text("three")
            os.replace(place / "b.txt.new", place / "b.txt")
            shutil.rmtree(place / "sub")
        return {"ok": True}
    _there_and_back(place, work)


def test_a_change_that_cannot_be_kept_is_not_made(place, monkeypatch):
    real = shutil.disk_usage(place)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: real._replace(free=0))
    out = execute("CREATE_FILE", {"path": str(place / "a.txt"), "content": "new", "overwrite": True})
    assert not out["ok"] and "no room" in out["response"] and (place / "a.txt").read_text() == "one"


def test_the_oldest_is_given_up_when_the_disk_needs_the_room(place, monkeypatch):
    for n in range(4):
        with undo.recording("WRITE"):
            (place / "a.txt").write_text(f"{n}" * 1000)
    size = undo.entries()[-1]["bytes"]
    real = shutil.disk_usage(place)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: real._replace(free=3 * size))
    with undo.recording("WRITE"):
        (place / "a.txt").write_text("last")
    held = undo.entries()
    assert 1 < len(held) < 5 and sum(e["bytes"] for e in held) <= 3 * size
    assert undo.undo()["back"] and (place / "a.txt").read_text() == "3" * 1000


def test_a_turn_is_put_back_whole_and_only_by_whoever_made_it(place):
    turn, user = rc.request_id_var.set("turn-1"), rc.user_id_var.set("member-7")
    try:
        for name in ("c.txt", "d.txt"):
            execute("CREATE_FILE", {"path": str(place / name), "content": "new"})
    finally:
        rc.request_id_var.reset(turn)
        rc.user_id_var.reset(user)
    assert not execute("UNDO", {})["ok"] and (place / "c.txt").exists(), "another user's"
    user = rc.user_id_var.set("member-7")
    try:
        assert execute("UNDO", {})["ok"] and not (place / "c.txt").exists() and not (place / "d.txt").exists()
    finally:
        rc.user_id_var.reset(user)


def test_all_that_a_goal_did_goes_back(place, monkeypatch, tmp_path):
    from eli.planning import goal_store
    monkeypatch.setattr(goal_store, "goal_store_path", lambda: tmp_path / "goals.json")
    goal_store.upsert_goal({"goal_id": "g1", "title": "tidy the kite folder", "objective": "tidy it"})
    before = _state(place)
    for name in ("c.txt", "a.txt"):
        with gate.acting_for(gate.GOAL, "g1"):
            execute("CREATE_FILE", {"path": str(place / name), "content": "new", "overwrite": True})
    execute("CREATE_FILE", {"path": str(place / "mine.txt"), "content": "the owner's"})
    out = execute("UNDO", {"goal": "Tidy the kite folder"})
    assert out["ok"] and _state(place) == {**before, "mine.txt": "the owner's"}
    assert not execute("UNDO", {"goal": "no such goal"})["ok"]


def test_one_changed_again_since_is_said_and_nothing_of_it_is_lost(place):
    execute("CREATE_FILE", {"path": str(place / "new.txt"), "content": "ELI's"})
    (place / "new.txt").write_text("the owner's own work")
    os.utime(place / "new.txt")
    out = execute("UNDO", {})
    assert "changed again since" in out["response"] and not (place / "new.txt").exists()
    execute("UNDO", {})
    assert (place / "new.txt").read_text() == "the owner's own work"


def test_a_file_with_no_name_changes_nothing(place):
    """An opener's output caught in a temporary file while it runs (platform_compat.hand_on) was taken as a change
    to the folder the file is made in: all of /tmp was to be kept first, its sockets could not be, and every link
    ELI opened was refused."""
    import tempfile
    if hasattr(os, "mkfifo"):
        os.mkfifo(place / "a-pipe")
    before = undo.entries()
    with undo.recording("OPEN_URL"):
        with tempfile.TemporaryFile(dir=place) as caught:
            caught.write(b"opened")
    assert undo.entries() == before


def test_elis_own_state_is_not_the_last_thing_it_changed(place):
    from eli.core.paths import data_dir
    execute("CREATE_FILE", {"path": str(place / "new.txt"), "content": "new"})
    with undo.recording("SET_TONE"):
        (data_dir() / "some_state.json").write_text("{}")
    with undo.recording("LIST_NOTES"):
        (place / "cache.bin").write_text("what a reading action leaves behind")
    assert [e["action"] for e in undo.entries()] == ["CREATE_FILE"]


def test_a_memory_reset_leaves_nothing_kept_on_another_disk(place, monkeypatch):
    beside = place.parent / "other" / undo._BESIDE / "1"
    beside.mkdir(parents=True)
    monkeypatch.setattr(undo, "_store", lambda path, entry: str(beside))
    with undo.recording("WRITE"):
        (place / "a.txt").write_text("new")
    assert [p.read_text() for p in beside.iterdir()] == ["one"]
    from eli.core import memory_reset
    monkeypatch.setattr(memory_reset, "bases", lambda: (place.parent / "data", place.parent / "config"))
    memory_reset.run_reset(do_backup=False, rebuild=False)
    assert not beside.exists()
