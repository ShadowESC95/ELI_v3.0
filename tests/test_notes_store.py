"""Notes live in one folder (core.paths.notes_dir(), or ELI_NOTES_DIR when set), never the folder
ELI happens to run from, and WRITE_NOTE writes where LIST_NOTES and SEARCH_NOTES look."""
from __future__ import annotations

from pathlib import Path


def _run(action, args):
    from eli.execution.effectors.registry import get
    import eli.execution.effectors  # noqa: F401  (registers every effector, as the executor does)
    return get(action)(action, args)


def test_an_unset_notes_variable_is_not_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("ELI_NOTES_DIR", raising=False)
    here = tmp_path / "somewhere"
    here.mkdir()
    (here / "README.md").write_text("# not a note\n", encoding="utf-8")
    monkeypatch.chdir(here)
    from eli.core.paths import notes_dir
    from eli.execution.effectors.notes import notes_folder

    assert notes_folder() == Path(notes_dir())
    listed = _run("LIST_NOTES", {})
    assert "README.md" not in listed.get("notes", [])
    made = _run("NEW_NOTE", {"title": "garden plan", "content": "plant the tulips"})
    assert Path(made["path"]).parent == Path(notes_dir())
    assert not (here / "garden_plan.md").exists()


def test_a_written_note_is_listed_and_found(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_NOTES_DIR", str(tmp_path / "notes"))
    monkeypatch.chdir(tmp_path)
    wrote = _run("WRITE_NOTE", {"text": "the boiler service is on the ninth"})
    assert wrote["ok"] is True
    assert Path(wrote["path"]).parent == tmp_path / "notes"
    assert not (tmp_path / "eli_notebook").exists()
    assert Path(wrote["path"]).name in _run("LIST_NOTES", {})["notes"]
    assert _run("SEARCH_NOTES", {"query": "boiler service"})["hits"] == [Path(wrote["path"]).name]


def test_the_reply_pointed_at_is_the_note_under_one_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_NOTES_DIR", str(tmp_path))
    monkeypatch.setattr("eli.runtime.session_continuity.elis_last_reply",
                        lambda mem=None: "Pack a torch.\nCheck the tide times.")
    wrote = _run("WRITE_NOTE", {"referent": "last_reply"})
    assert wrote["ok"] is True
    assert Path(wrote["path"]).read_text(encoding="utf-8").endswith("] Pack a torch.\n  Check the tide times.\n")
    monkeypatch.setattr("eli.runtime.session_continuity.elis_last_reply", lambda mem=None: "")
    assert _run("WRITE_NOTE", {"referent": "last_reply"})["ok"] is False


def test_a_second_note_of_the_same_name_keeps_the_first(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_NOTES_DIR", str(tmp_path))
    _run("NEW_NOTE", {"title": "shopping", "content": "oat milk"})
    again = _run("NEW_NOTE", {"title": "shopping", "content": "lemons"})
    text = Path(again["path"]).read_text(encoding="utf-8")
    assert "oat milk" in text and "lemons" in text


def test_write_note_has_one_handler_and_it_is_the_notes_one():
    from eli.execution.effectors.registry import get
    import eli.execution.effectors  # noqa: F401
    from eli.execution.effectors import files_notes, notes
    assert get("WRITE_NOTE") is notes._h_write_note
    assert not hasattr(files_notes, "_eli_safe_write_note")
