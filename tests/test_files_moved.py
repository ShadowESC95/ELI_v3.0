"""Moving, copying, renaming, deleting and printing files (effectors/file_moves.py), and how the words for it are read
(routing/files_moved.py): the right file and no other, nothing written over, and undo puts back what was. Every file touched here
is one this test made in its own temporary folder."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

from eli.execution.executor_enhanced import execute
from eli.execution.router_enhanced import route


@pytest.fixture
def home(tmp_path, monkeypatch):
    here = tmp_path / "home"
    for folder in ("Desktop", "Documents/Boats", "Downloads", "data"):
        (here / folder).mkdir(parents=True)
    for key, value in (("HOME", here), ("USERPROFILE", here), ("XDG_DATA_HOME", here / "data"), ("XDG_DESKTOP_DIR", here / "Desktop"),
                       ("XDG_DOWNLOAD_DIR", here / "Downloads"), ("XDG_DOCUMENTS_DIR", here / "Documents")):
        monkeypatch.setenv(key, str(value))
    monkeypatch.chdir(tmp_path)
    (here / "Documents" / "Boats" / "Harbour_Plans.txt").write_text("moorings", encoding="utf-8")
    return here


def test_a_file_said_by_name_is_found_moved_and_put_back(home):
    plans = home / "Documents" / "Boats" / "Harbour_Plans.txt"
    done = execute("MOVE_FILE", {"path": "the harbour plans", "to": "my desktop"})
    assert done["ok"], done
    assert done["path"] == str(home / "Desktop" / plans.name) and not plans.exists()
    assert execute("UNDO", {})["ok"]
    assert plans.read_text(encoding="utf-8") == "moorings" and not Path(done["path"]).exists()


def test_a_new_name_keeps_the_ending_and_nothing_is_written_over(home):
    plans = home / "Documents" / "Boats" / "Harbour_Plans.txt"
    renamed = plans.with_name("tide tables.txt")
    assert execute("MOVE_FILE", {"path": str(plans), "name": "tide tables"})["path"] == str(renamed)
    other = plans.with_name("other.txt")
    other.write_text("mine", encoding="utf-8")
    kept = execute("COPY_FILE", {"path": str(renamed), "name": "other.txt"})
    assert not kept["ok"] and kept["exists"] and other.read_text(encoding="utf-8") == "mine"
    assert execute("COPY_FILE", {"path": str(renamed), "name": "other.txt", "overwrite": True})["ok"]
    assert other.read_text(encoding="utf-8") == "moorings"


def test_a_folder_is_copied_whole_and_never_into_itself(home):
    boats = home / "Documents" / "Boats"
    assert execute("COPY_FILE", {"path": "the folder boats", "to": "my downloads"})["ok"]
    assert (home / "Downloads" / "Boats" / "Harbour_Plans.txt").exists() and boats.exists()
    assert not execute("MOVE_FILE", {"path": str(boats), "to": str(boats / "inner")})["ok"]
    assert (boats / "Harbour_Plans.txt").exists()


@pytest.mark.parametrize("wrote, said, meant", [
    ("/home/u/tide_tables.pdf", "run off a copy of the tide tables on the printer", "tide tables"),
    ("/home/user/harbor_plan.desktop", "copy the harbour plans to my desktop", "harbour plans"),
    ("/home/u/tide.pdf", "print the tide pdf", "tide.pdf"),
    ("tide.pdf", "print the pdf of the tide", "tide.pdf"),
    ("/var/harbor/plans", "delete the harbour plans", "harbour plans"),
    ("/srv/x.py", "solve /srv/x.py", "/srv/x.py"),
    ("documents", "move the tide tables into documents", "documents"),
    ("a.txt", "delete b", ""), ("copypaste", "copy that", ""), ("report.txt", "delete everything", ""),
])
def test_a_file_the_model_names_is_the_one_that_was_said(home, wrote, said, meant):
    """Small models wrote the folder and ending of an example, or a file nobody named."""
    from eli.cognition.action_values import as_said
    held = as_said("DELETE_FILE", {"path": wrote, "name": wrote}, said)
    assert held == ({"path": meant} if meant else {}) | {"name": wrote}
    from pathlib import Path
    made = as_said("CREATE_FILE", {"path": wrote}, said)["path"]
    assert made == (meant or Path(wrote).name), "ELI may name what it makes itself, not where nobody said"


def test_the_whole_disk_is_only_meant_when_it_is_named(home):
    from eli.cognition.action_values import as_said
    assert as_said("LIST_DIR", {"path": "/"}, "the remaining 3 folders, not that one!") == {}
    assert as_said("LIST_DIR", {"path": "/"}, "what is in the root folder") == {"path": "/"}
    assert as_said("LIST_DIR", {"path": "/"}, "list /") == {"path": "/"}


@pytest.mark.skipif(sys.platform != "linux", reason="the data folder is the system's own there")
def test_an_account_with_no_data_folder_yet_has_a_trash_too(home):
    pytest.importorskip("PySide6.QtCore")
    (home / "data").rmdir()
    plans = home / "Documents" / "Boats" / "Harbour_Plans.txt"
    assert execute("DELETE_FILE", {"path": str(plans)})["ok"] and not plans.exists()
    assert (home / "data" / "Trash" / "files" / plans.name).read_text(encoding="utf-8") == "moorings"


def test_a_deleted_file_goes_to_the_trash_and_undo_brings_it_back(home):
    plans = home / "Documents" / "Boats" / "Harbour_Plans.txt"
    done = execute("DELETE_FILE", {"path": "harbour plans.txt"})
    assert done["ok"] != plans.exists(), "in the trash, or left where it is and said so"
    if sys.platform.startswith("linux") and done["ok"]:
        assert [p.name for p in (home / "data" / "Trash" / "files").iterdir()] == [plans.name]
    if done["ok"]:
        assert execute("UNDO", {})["ok"]
    assert plans.read_text(encoding="utf-8") == "moorings"


def test_which_one_is_asked_when_several_have_the_name(home):
    in_downloads, in_boats = home / "Downloads" / "harbour plans.txt", home / "Documents" / "Boats" / "Harbour_Plans.txt"
    in_downloads.write_text("older", encoding="utf-8")
    asked = execute("MOVE_FILE", {"path": "harbour plans", "to": "my desktop"})
    assert not asked["ok"] and {one["ref"] for one in asked["listed"]} == {str(in_downloads), str(in_boats)}
    assert in_downloads.exists() and in_boats.exists()
    follow = asked["follow_up"]
    assert execute(follow["action"], {**follow["args"], follow["arg"]: str(in_boats)})["ok"]
    assert in_downloads.exists() and not in_boats.exists()


def test_what_holds_the_home_folder_or_eli_is_protected(home):
    """Only asked of the rule: nothing here tells ELI to move or delete them."""
    from eli.core.paths import data_dir, source_root
    from eli.execution.effectors.file_moves import _holds_eli
    for path in (home, home.parent, Path(home.anchor), source_root(), Path(data_dir()), Path(sys.prefix)):
        assert _holds_eli(path), path
    assert not _holds_eli(home / "Documents")


def test_what_is_not_there_or_not_said_is_asked_for(home):
    assert execute("DELETE_FILE", {"path": "sail repairs.txt"})["found"] is False
    assert execute("MOVE_FILE", {"path": "harbour plans", "to": "the folder sails"})["asks_user"]
    assert execute("DELETE_FILE", {})["asks_user"]


def test_printing_hands_the_file_over_or_says_why_not(home, monkeypatch):
    monkeypatch.setenv("PATH", str(home))
    if os.name == "nt":
        pytest.skip("Windows prints with the program the file opens in")
    said = execute("PRINT_FILE", {"path": "harbour plans"})
    assert not said["ok"] and "not installed" in said["content"]
    printed, printer = home / "printed", home / "lp"
    printer.write_text(f"#!/bin/sh\n{shutil.which('cat', path=os.defpath)} \"$2\" > '{printed}'\n", encoding="utf-8")
    printer.chmod(0o755)
    assert execute("PRINT_FILE", {"path": "harbour plans"})["ok"] and printed.read_text(encoding="utf-8") == "moorings"
    printer.write_text("#!/bin/sh\necho 'lp: Error - no default destination available.' >&2\nexit 1\n", encoding="utf-8")
    assert "no default destination" in execute("PRINT_FILE", {"path": "harbour plans"})["content"]


@pytest.mark.parametrize("said, action, args", [
    ("delete harbour plans.txt", "DELETE_FILE", {"path": "harbour plans.txt"}),
    ("please delete the text file harbour plans.txt", "DELETE_FILE", {"path": "harbour plans.txt"}),
    ("send harbour.txt to the trash", "DELETE_FILE", {"path": "harbour.txt"}),
    ("delete the folder blue boat", "DELETE_FILE", {"path": "the folder blue boat"}),
    ("delete that file", "DELETE_FILE", {}),
    ("move harbour plans.txt to my desktop", "MOVE_FILE", {"path": "harbour plans.txt", "to": "~/Desktop"}),
    ("move the file tide.txt to the folder blue boat", "MOVE_FILE", {"path": "tide.txt", "to": "the folder blue boat"}),
    ("rename harbour plans.txt to tide plans.txt", "MOVE_FILE", {"path": "harbour plans.txt", "name": "tide plans.txt"}),
    ('rename the file tide tables to "harbour plans"', "MOVE_FILE", {"path": "the file tide tables", "name": "harbour plans"}),
    ("back up harbour.txt to my documents", "COPY_FILE", {"path": "harbour.txt", "to": "~/Documents"}),
    ("could you print report.pdf for me?", "PRINT_FILE", {"path": "report.pdf"}),
    ("delete a.txt and b.txt", "MULTI_COMMAND", {"commands": ["delete a.txt", "delete b.txt"]}),
    ("print the contents of notes.txt", "READ_FILE", {"path": "notes.txt"}),
    ("open tide tables.pdf with firefox", "OPEN_APP", {"name": "firefox", "file": "tide tables.pdf"}),
    ("open harbour plans.txt with gedit", "OPEN_APP", {"name": "gedit", "file": "harbour plans.txt"}),
    ("open the folder harbour plans", "OPEN_FILE_SYSTEM", {"path": "folder harbour plans"}),
    ("list the files in ~/Documents/blue boat", "LIST_DIR", {"path": "~/Documents/blue boat"}),
    ("list ~/Documents/blue boat and tell me what is there", "LIST_DIR", {"path": "~/Documents/blue boat"}),
    ("create a folder in ~/Documents/blue boat called sails", "CREATE_FOLDER", {"name": "~/Documents/blue boat/sails"}),
    ("make a note called harbour plans saying buy rope", "NEW_NOTE", {"title": "harbour plans", "content": "buy rope"}),
    ("make it a word doc", "DOC_GENERATE", {"referent": "last_reply", "format": "docx"}),
])
def test_how_it_is_said(home, said, action, args):
    read = route(said)
    assert read["action"] == action, read
    wanted = {k: os.path.expanduser(v) if isinstance(v, str) else v for k, v in args.items()}
    assert {k: read["args"].get(k) for k in wanted} == wanted and ("path" in read["args"]) == ("path" in args)


@pytest.mark.parametrize("said", [
    "remove duplicates from data.csv", "remove the spaces in notes.txt", "delete line 3 of notes.txt", "delete code from main.py",
    "remove the first page of report.pdf", "delete everything in my downloads", "delete the old files", "remove milk from my shopping list",
    "delete the last reminder", "copy that", "copy this text to the clipboard", "move firefox to the left", "print hello world in python",
    "rename yourself to bob", "pause my worries", "put the kettle on"])
def test_what_is_no_file_to_move_or_delete(home, said):
    assert route(said)["action"] not in ("DELETE_FILE", "MOVE_FILE", "COPY_FILE", "PRINT_FILE", "MEDIA_CONTROL"), said


@pytest.fixture
def two_files(home):
    from eli.kernel.request_context import turn_facts_var
    from eli.runtime import pending_proposal
    plans, tide = home / "Documents" / "Boats" / "Harbour_Plans.txt", home / "Documents" / "Boats" / "tide.txt"
    tide.write_text("high at six", encoding="utf-8")
    token = turn_facts_var.set({"request_id": "t", "last_command": {"action": "READ_FILE", "args": {"path": str(plans)}}})
    yield plans, tide
    turn_facts_var.reset(token)
    pending_proposal.clear_pending_proposal()


@pytest.mark.parametrize("said, action, more", [
    ("print it", "PRINT_FILE", {}), ("delete it", "DELETE_FILE", {}), ("rename it to tide tables", "MOVE_FILE", {"name": "tide tables"}),
    ("move that file to my desktop", "MOVE_FILE", {"to": "~/Desktop"}), ("open it in firefox", "OPEN_APP", {"name": "firefox"})])
def test_it_is_the_file_spoken_of(two_files, said, action, more):
    read = route(said)
    assert (read["action"], read["args"].get("path") or read["args"].get("file")) == (action, str(two_files[0]))
    assert {k: read["args"].get(k) for k in more} == {k: os.path.expanduser(v) for k, v in more.items()}


@pytest.mark.parametrize("said, action, which", [
    ("delete the second one", "DELETE_FILE", 1), ("print number 1", "PRINT_FILE", 0), ("open the 2nd file", "OPEN_FILE_SYSTEM", 1),
    ("move the second one to my desktop", "MOVE_FILE", 1), ("read the first one", "READ_FILE", 0)])
def test_any_command_can_be_told_of_one_in_a_list(two_files, said, action, which):
    from eli.runtime.pending_proposal import set_pending_proposal
    set_pending_proposal("", listed={"action": "LIST_DIR", "items": [{"title": p.name, "ref": str(p)} for p in two_files],
                                     "follow_up": {"action": "LIST_DIR", "arg": "path", "field": "ref"}})
    read = route(said)
    assert (read["action"], read["args"].get("path")) == (action, str(two_files[which]))
    assert route("delete the first line of notes.txt")["action"] == "CHAT"
