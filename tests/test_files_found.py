"""FIND_FILES: files found by words of their name, kind, folder, date, size and what is written in them, in a home of the test's own."""
import os
import time
from pathlib import Path

import pytest

from eli.execution.executor_enhanced import execute
from eli.execution.router_enhanced import route
from eli.system import file_search

DAY = 86400


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    for name in ("DESKTOP", "DOCUMENTS", "DOWNLOAD", "PICTURES", "MUSIC", "VIDEOS"):
        monkeypatch.delenv(f"XDG_{name}_DIR", raising=False)
    for path, text, days in (("Documents/Harbour/harbour_plans.docx", "x", 40), ("Documents/notes_a.txt", "first line\nthe tide tables for the lighthouse\n", 2),
                             ("Documents/budget-2026.csv", "a,b", 9), ("Desktop/orbit.pdf", "x", 1), ("Downloads/big.bin", "\0" * 9000, 3),
                             ("Downloads/small.txt", "small", 8), ("elsewhere/rare_kite.txt", "k", 1),
                             ("Documents/proj/node_modules/pkg/harbour plans.txt", "software", 0), ("Documents/.hidden/harbour plans.txt", "x", 0)):
        at = tmp_path / path
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text, encoding="utf-8")
        os.utime(at, (time.time() - days * DAY,) * 2)
    return tmp_path


def _names(**known):
    return [Path(h.path).name for h in file_search.find(**known).hits]


def test_a_name_is_found_in_part_misspelt_or_by_its_folder(home):
    assert _names(name="harbour plans") == ["harbour_plans.docx"], "software's own and hidden folders are left out"
    assert _names(name="harbor plans") == ["harbour_plans.docx"]
    assert _names(name="budget") == ["budget-2026.csv"]
    assert _names(name="rare kite") == ["rare_kite.txt"], "the rest of home, when their own folders hold none"


def test_kind_place_date_and_order(home):
    assert _names(kind="spreadsheet") == ["budget-2026.csv"]
    assert _names(kind=".pdf", where=str(home / "Desktop")) == ["orbit.pdf"]
    assert _names(where=str(home / "Downloads"), order="biggest") == ["big.bin", "small.txt"]
    assert _names(where=str(home / "Downloads"), order="oldest") == ["small.txt", "big.bin"]
    assert _names(name="harbour", kind="folder") == ["Harbour"]
    assert _names(window=(time.time() - 2.5 * DAY, time.time()), where=str(home / "Documents")) == ["notes_a.txt"]


def test_what_is_written_in_them(home):
    got = file_search.find(contains="lighthouse")
    assert [(Path(h.path).name, h.line) for h in got.hits] == [("notes_a.txt", "the tide tables for the lighthouse")]
    about = file_search.find("tide tables")
    assert about.by == "words" and [Path(h.path).name for h in about.hits] == ["notes_a.txt"]


def test_what_was_not_reached_in_time_is_said(home):
    got = file_search.find(contains="lighthouse", patience=-1)
    assert not got.in_time or got.unread
    for known in ({"name": "lighthouse"}, {"contains": "nothing holds this"}):
        assert file_search.find(**known).in_time


@pytest.mark.parametrize("word, kind", [("pdfs", ".pdf"), ("photos", "image"), (".key", ".key"), ("files", ""), ("did", None), ("one", None), ("keys", None)])
def test_an_ending_that_is_a_word_needs_its_dot(word, kind):
    assert file_search.kind_meant(word) == kind


@pytest.mark.parametrize("said, args", [
    ("find the pdf on my desktop", {"kind": "pdf", "where": "Desktop"}), ("which files mention the lighthouse", {"contains": "lighthouse"}),
    ("what is the biggest file in my downloads", {"order": "biggest", "where": "Downloads"}), ("where did i save the harbour plans", {"name": "harbour plans"}),
    ("find every spreadsheet i edited last week", {"kind": "spreadsheet", "when": "last week"}), ("which files did i change today", {"when": "today"}),
    ("find tides.pdf", {"name": "tides.pdf"}), ("find tides.pdf in my documents", {"name": "tides.pdf", "where": "Documents"})])
def test_said_in_words(home, said, args):
    got = route(said)
    assert got["action"] == "FIND_FILES"
    assert {k: Path(v).name if k == "where" else v for k, v in got["args"].items()} == args


@pytest.mark.parametrize("said", ["find my keys", "where is paris", "what did you do yesterday", "find a good restaurant nearby", "what did that file say about pests", "list the files here"])
def test_what_is_no_search_for_a_file_is_left_alone(home, said):
    assert route(said)["action"] != "FIND_FILES"


def test_the_answer_can_be_followed_up(home):
    out = execute("FIND_FILES", {"where": "downloads", "kind": "file", "when": "past two weeks"})
    assert out["ok"] and out["count"] == 2 and "big.bin" in out["response"]
    assert {Path(i["ref"]).name for i in out["listed"]} == {"big.bin", "small.txt"} and out["follow_up"]["action"] == "OPEN_FILE_SYSTEM"
    none = execute("FIND_FILES", {"name": "no such thing at all"})
    assert none["ok"] and none["found"] is False, "a search that found nothing was still carried out"
    assert execute("FIND_FILES", {})["asks_user"]
