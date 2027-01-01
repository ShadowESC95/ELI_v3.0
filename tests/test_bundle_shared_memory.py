"""What ELI's other applications share with ELI: one database for each, what each may share (ELI
Legal only the practitioner's own preferences, never matter, client or case data), kept for its
category's time, forgotten on request, and read back for recall and the prompt."""
from __future__ import annotations

import sqlite3
import time
from types import SimpleNamespace

import pytest

from eli.bundles import shared_memory as sm


@pytest.fixture(autouse=True)
def _own_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(sm, "folder", lambda: tmp_path / "bundles")
    return tmp_path / "bundles"


def test_each_application_has_a_database_of_its_own(_own_folder):
    sm.share("creation", "work", "Made a 30 s lo-fi track for Northwind", refs={"path": "/out/lofi.wav"})
    sm.share("legal", "preferences", "Report style", "Short paragraphs, citations as footnotes", key="report")
    assert (_own_folder / "creation" / "shared.sqlite3").is_file()
    assert (_own_folder / "legal" / "shared.sqlite3").is_file()
    assert [r["title"] for r in sm.records("creation")] == ["Made a 30 s lo-fi track for Northwind"]
    assert [r["title"] for r in sm.records("legal")] == ["Report style"]


def test_eli_legal_shares_only_the_practitioners_own_preferences():
    """GDPR purpose limitation and minimisation: matters, clients and cases stay in ELI Legal."""
    for category in ("work", "matter", "case", "client"):
        with pytest.raises(sm.Refused):
            sm.share("legal", category, "Smith v Jones: hearing on Monday")
    with pytest.raises(sm.Refused, match="references"):
        sm.share("legal", "preferences", "Exhibits folder", refs={"path": "/matters/smith/exhibits"})
    assert sm.allowed("legal") == {"preferences": None}


def test_an_application_not_named_shares_nothing():
    with pytest.raises(sm.Refused):
        sm.share("vr", "work", "anything")
    with pytest.raises(sm.Refused):
        sm.share("someone-else", "work", "anything")
    assert sm.records("someone-else") == []


def test_a_kept_record_is_replaced_and_an_event_is_added():
    sm.share("creation", "preferences", "Brand kit: Northwind", "voice: warm", key="brand:northwind")
    sm.share("creation", "preferences", "Brand kit: Northwind", "voice: bold", key="brand:northwind")
    sm.share("creation", "work", "Made an ad")
    sm.share("creation", "work", "Made an ad")
    kept = [r for r in sm.records("creation") if r["key"]]
    assert [r["text"] for r in kept] == ["voice: bold"]
    assert len([r for r in sm.records("creation") if not r["key"]]) == 2


def test_work_done_while_eli_was_closed_keeps_its_own_day_and_is_kept_once():
    """An application tells it when it next finds ELI, and again where the first answer was lost."""
    then = time.time() - 3 * sm.DAY
    told = [sm.share("creation", "work", "Made a film: Harbour", at=then) for _ in range(2)]
    assert told[0] == told[1]
    assert [r["title"] for r in sm.between(then - 60, then + 60)] == ["Made a film: Harbour"]
    sm.share("creation", "work", "Made by a clock that is wrong", at=time.time() + 9 * sm.DAY)
    assert sm.records("creation")[0]["at"] <= time.time()


def test_work_is_kept_two_years_and_then_goes():
    long_ago = time.time() - 731 * sm.DAY
    sm.share("creation", "work", "An old film", at=long_ago)
    sm.share("creation", "work", "A new film")
    assert [r["title"] for r in sm.records("creation", since=0)] == ["A new film"]


def test_forgetting_one_record_or_everything(_own_folder):
    rid = sm.share("creation", "work", "Made a poster")
    sm.share("creation", "work", "Made a jingle")
    assert sm.forget("creation", rid) == 1
    assert [r["title"] for r in sm.records("creation")] == ["Made a jingle"]
    assert sm.forget("creation") == 1
    assert sm.records("creation") == []
    raw = (_own_folder / "creation" / "shared.sqlite3").read_bytes()
    assert b"jingle" not in raw and b"poster" not in raw, "forgotten words do not stay in the file"


def test_the_period_log_says_what_was_made_in_an_application():
    from eli.memory.unified_retrieval import format_period_log

    now = time.time()
    sm.share("creation", "work", "Made a 30 s lo-fi track for Northwind", at=now - 3600)
    tr = SimpleNamespace(window_stats={"since": now - 86400, "until": now}, conv_hits=[], presence=[], actions=[])
    log = format_period_log(tr, "what did I make yesterday?")
    assert "In ELI Creation Station: Made a 30 s lo-fi track for Northwind" in log
    assert "ELI Creation Station) recorded of the work done in them" in log


def test_the_prompt_carries_an_applications_records_only_when_it_is_where_the_person_is_or_named():
    sm.share("creation", "preferences", "Brand kit: Northwind", "voice: warm, plain words", key="brand:northwind")
    sm.share("creation", "work", "Made an ad for Northwind")
    from_inside = sm.context_block("what voice did we pick?", "creation-station-ab12cd")
    assert "Brand kit: Northwind: voice: warm, plain words" in from_inside and "Made an ad for Northwind" in from_inside
    assert "Brand kit" in sm.context_block("what did I make in Creation Station?", "web-1")
    assert sm.context_block("what's the weather?", "web-1") == ""
    assert sm.context_block("what's the weather?", None) == ""


def test_a_turn_from_creation_stations_panel_is_said_to_be_there():
    from eli.world.surfaces import where

    assert where("creation-station-ab12cd") == "in ELI Creation Station"
    assert sm.bundle_of_session("creation-station-ab12cd") == "creation"


def test_the_database_is_the_owners_alone(_own_folder):
    import os
    import stat

    sm.share("creation", "work", "Made a film")
    if os.name == "nt":
        pytest.skip("permissions are the account's own folders on Windows")
    mode = stat.S_IMODE((_own_folder / "creation" / "shared.sqlite3").stat().st_mode)
    assert mode == 0o600
    con = sqlite3.connect(str(_own_folder / "creation" / "shared.sqlite3"))
    assert con.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 1
    con.close()


def test_eli_cax_shares_the_studies_it_solved_and_nothing_else():
    """ELI CAx tells ELI a study was solved: its headline results and the project and run it came
    from, kept two years. Nothing else: no preferences, no model."""
    assert sm.allowed("cax") == {"work": 730}
    sm.share("cax", "work", "Solved duct (converged)", "duct: done, converged; pressure drop 2.55 Pa",
             refs={"project": "duct", "run": "run-001"})
    assert [(r["bundle_name"], r["refs"]) for r in sm.records("cax")] == [
        ("ELI CAx", {"project": "duct", "run": "run-001"})]
    with pytest.raises(sm.Refused):
        sm.share("cax", "preferences", "Mesh settings", "cell size 0.2 m")


def test_a_turn_from_eli_caxs_panel_is_said_to_be_there_and_brings_its_studies():
    from eli.memory.unified_retrieval import format_period_log
    from eli.world.surfaces import where

    assert where("eli-cax-duct") == "in ELI CAx" and where("eli-vr-1765700000") == "in VR"
    assert sm.bundle_of_session("eli-cax-duct") == "cax"
    now = time.time()
    sm.share("cax", "work", "Solved duct (converged)", "pressure drop 2.55 Pa", at=now - 3600)
    assert "Solved duct (converged)" in sm.context_block("what did it give?", "eli-cax-duct")
    assert "Solved duct (converged)" in sm.context_block("what did I solve in CAx?", "web-1")
    assert sm.context_block("what's the weather?", "web-1") == ""
    tr = SimpleNamespace(window_stats={"since": now - 86400, "until": now}, conv_hits=[], presence=[], actions=[])
    assert "In ELI CAx: Solved duct (converged) (pressure drop 2.55 Pa)" in format_period_log(tr, "what did I do today?")
