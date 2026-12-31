"""The Audit page over a real record: what it shows, what it finds, and what it says when the record was changed."""
import os
import sqlite3
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from eli.runtime import orchestrator_audit_ledger as ledger  # noqa: E402


@pytest.fixture
def page(own_stores):
    app = QApplication.instance() or QApplication([])
    ledger.record_turn(request_id="r1", action="PLAY_MEDIA", ok=True, outcome="ok", source="gui", elapsed_ms=2400, confidence=1)
    ledger.record_turn(request_id="r2", action="OPEN_APP", ok=False, outcome="no such program", source="voice", elapsed_ms=90.5)
    ledger.record_turn(request_id="r3", action="CHAT", ok=True, outcome="ok", source="gui", parent_request_id="r1")
    from eli.gui.tabs.audit_tab import RecordPage
    made = RecordPage()

    def read():
        made.refresh()
        end = time.time() + 20
        while made._reading and time.time() < end:
            app.processEvents()
            time.sleep(0.01)
        assert not made._reading
    made.read = read
    read()
    return made


def _cells(page, column):
    return [page.table.item(i, column).text() for i in range(page.table.rowCount())]


def test_every_entry_is_a_row_newest_first_and_the_record_is_whole(page):
    assert _cells(page, 1) == ["↳ Chat", "Open app", "Play media"]
    assert _cells(page, 2) == ["ok", "no such program", "ok"]
    assert _cells(page, 3) == ["", "90 ms", "2.4 s"] and _cells(page, 4) == ["", "", "100%"]
    assert page.whole.text().startswith("The record is whole: 3 entries checked")


def test_search_result_and_source_narrow_the_rows(page):
    page.search.setText("open program")
    assert _cells(page, 1) == ["Open app"]
    page.search.setText("")
    page.ended.choose(False)
    assert _cells(page, 1) == ["Open app"]
    page.ended.choose(None)
    page.source.setCurrentIndex(page.source.findData("gui"))
    assert _cells(page, 1) == ["↳ Chat", "Play media"]
    page.search.setText("zebra")
    assert page.table.rowCount() == 0 and page.about.text() == "Nothing in the record fits that."


def test_a_chosen_row_says_all_that_is_kept_and_stays_chosen(page):
    page.table.selectRow(1)
    assert "Request: r2" in page.about.text() and "Result: no such program" in page.about.text()
    ledger.record_turn(request_id="r4", action="CHAT")
    page.read()
    assert page.table.rowCount() == 4 and "Request: r2" in page.about.text()


def test_a_changed_record_is_said_to_be_changed(page):
    with sqlite3.connect(ledger._default_db_path()) as conn:
        conn.execute("UPDATE orchestrator_audit SET outcome = 'ok' WHERE request_id = 'r2'")
    page.read()
    assert "was changed" in page.whole.text() and "entry 2" in page.whole.text()
