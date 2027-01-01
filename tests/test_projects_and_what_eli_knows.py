"""One project list, one search over the person's work, and the page that shows what ELI knows: real stores, invented work."""
from __future__ import annotations

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from eli.bundles import shared_memory
from eli.memory import get_memory, known, projects

DAY = 86400.0


@pytest.fixture()
def work(monkeypatch, tmp_path):
    from eli.planning import goal_store
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    for bundle in shared_memory.POLICY:
        shared_memory.forget(bundle)
    for name in projects.kept():
        projects.drop(name)
    now = time.time()
    shared_memory.share("creation", "work", "Spring poster", "in two greens", refs={"project": "Northwind"}, at=now - 9 * DAY)
    shared_memory.share("cax", "work", "Pipe bend study", "pressure drop 1.9 kPa", refs={"project": "Cooling loop"}, at=now - 3 * DAY)
    shared_memory.share("legal", "preferences", "Citation style", "short form")
    projects.keep("Northwind", description="a shop for kites")
    task = goal_store.open_task("Repaint the shed", "two coats of green")
    goal_store.close_task(task.goal_id)
    yield now
    for bundle in shared_memory.POLICY:
        shared_memory.forget(bundle)
    for name in projects.kept():
        projects.drop(name)


def _found(said: str) -> str:
    return "\n".join(h["text"] for h in projects.work_hits(said))


def test_a_question_finds_the_work_it_is_about(work):
    assert "Spring poster" in _found("how is the Northwind project going?") and "a shop for kites" in _found("how is the Northwind project going?")
    assert "1.9 kPa" in _found("what was the pressure drop in the pipe bend?")
    assert "Finished task, " in _found("did I finish repainting the shed?")


@pytest.mark.parametrize("said", ["hello there", "what is the capital of France?", "write a poem about spring", "open the door",
                                  "what citation style do I use?"])
def test_work_stays_out_of_what_is_not_about_it(work, said):
    """A legal preference is never read for a general question: only from inside ELI Legal."""
    assert _found(said) == ""


def test_the_turns_own_retrieval_holds_the_work(work):
    from eli.memory.retrieval import retrieve_for_turn
    found = retrieve_for_turn(get_memory(), "how is the Northwind project going?", use_cache=False)
    assert found.searched["work"] == 2 and any("Spring poster" in h["text"] for h in found.semantic_hits)


def test_an_add_ons_project_joins_the_one_of_that_name(work):
    every = projects.every()
    assert [r["title"] for r in every["Northwind"]["work"]] == ["Spring poster"] and "from" not in every["Northwind"]
    assert every["Cooling loop"]["from"] == "ELI CAx"


def test_the_lists_labs_kept_in_files_come_over_once(tmp_path, monkeypatch):
    monkeypatch.setattr("eli.core.paths.data_dir", lambda: tmp_path)
    labs = tmp_path / "labs"
    labs.mkdir()
    (labs / "labs_workspaces.json").write_text(json.dumps({"Kite": {"paths": ["~/kite"], "commands": [], "notes": "wind", "memory_tag": "project.kite"}}))
    (labs / "labs_notebook.json").write_text(json.dumps({"Kite": "string is 40 m", "Shed": ""}))
    db = tmp_path / "user.sqlite3"
    kept = projects.kept(db_path=db)
    assert kept["Kite"]["paths"] == ["~/kite"] and kept["Kite"]["notes"] == "wind\n\nstring is 40 m" and "Shed" in kept
    (labs / "labs_workspaces.json").write_text('["not", "a", "store"]')
    assert projects.drop("Kite", db_path=db) and "Kite" not in projects.kept(db_path=db), "one taken off the list came back from the file"


def _one(store: str, words: str) -> dict:
    found = known.listing(store, words)
    assert len(found) == 1, found
    return found[0]


def test_every_store_can_be_listed(work):
    for store in known.STORES:
        assert isinstance(known.listing(store), list)
    assert _one("add-ons", "pipe bend")["can"] == ("forget",) and _one("tasks", "repaint shed")["title"] == "Repaint the shed"


def test_a_memory_is_put_right_and_taken_away():
    get_memory().store_memory("The kettle in the workshop holds two litres", source="user")
    known.correct(_one("memories", "kettle workshop"), "The kettle in the workshop holds three litres")
    assert "three litres" in _one("memories", "kettle workshop")["title"]
    known.correct(_one("memories", "kettle workshop"), "The kettle in the workshop holds THREE litres.")
    assert _one("memories", "kettle workshop")["title"].endswith("THREE litres.")
    known.forget(_one("memories", "kettle workshop"))
    assert known.listing("memories", "kettle workshop") == []


def test_a_fact_is_put_right_in_the_persons_words():
    from contextlib import closing
    from eli.memory import claims
    mem = get_memory()
    with closing(mem._get_connection()) as conn, conn:
        claims.record(conn, "favourite_bird", "heron", origin="eli_said")
    known.correct(_one("facts", "favourite bird"), "kingfisher")
    now = _one("facts", "favourite bird")
    assert now["value"] == "kingfisher" and "you said so" in now["detail"]
    known.forget(now)
    assert known.listing("facts", "favourite bird") == []


def test_what_cannot_be_changed_here_is_refused(work):
    with pytest.raises(ValueError):
        known.correct(_one("add-ons", "pipe bend"), "other")
    with pytest.raises(ValueError):
        known.forget(_one("projects", "cooling loop"))


def test_a_member_of_the_house_sees_none_of_the_owners_work(work, monkeypatch):
    monkeypatch.setattr("eli.memory.policy.owner_key", lambda user_id=None: "guest")
    assert projects.work_hits("how is the Northwind project going?") == []
    assert all(known.listing(store) == [] for store in ("add-ons", "tasks", "projects", "machine"))


def test_the_pages_work(work):
    from PySide6.QtWidgets import QApplication, QPushButton
    app = QApplication.instance() or QApplication([])
    from eli.gui.labs.notebook_tab import _NotebookTab
    from eli.gui.labs.workspaces_tab import _WorkspacesTab
    from eli.gui.tabs.known_tab import KnownTab

    def until(what):
        end = time.monotonic() + 10
        while not what() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        assert what()

    notebook, spaces = _NotebookTab(), _WorkspacesTab()
    notebook._project_list.setCurrentRow(0)
    notebook._note_editor.setPlainText("open on Sundays")
    notebook._save()
    spaces._ws_list.setCurrentRow(0)
    assert spaces._ws_notes.toPlainText() == "open on Sundays" and spaces._ws_desc.text() == "a shop for kites"
    spaces._ws_desc.setText("kites and string")
    spaces._save_current()
    assert projects.kept()["Northwind"]["description"] == "kites and string" and projects.kept()["Northwind"]["notes"] == "open on Sundays"

    page = KnownTab()
    page.store.setCurrentIndex(page.store.findData("projects"))
    until(lambda: len(page._items) == 2)
    assert {b.text() for b in page.rows.findChildren(QPushButton)} == {"Correct", "Forget"}
    page._do(known.forget, next(i for i in page._items if i["id"] == "Northwind"))
    until(lambda: page.said.text().startswith("Northwind is off the list"))
    assert "Northwind" not in projects.kept()
    for w in (notebook, spaces, page):
        w.deleteLater()
