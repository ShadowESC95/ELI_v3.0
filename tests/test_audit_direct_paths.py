"""Actions that never go through CognitiveEngine.process() still get an audit row.

The GUI's voice fast path sends OPEN_APP, CLOSE_APP, READ_FILE, LIST_DIR,
SCREENSHOT, SET_TIMER, NEWS_FETCH and media/volume commands straight to the
executor for latency; the Files tab's Convert button calls CONVERT_DOCUMENT.
Neither reached the engine, so neither was ever recorded. The Convert button
also called self.execute_action, which EliMainWindow has never had, so it
failed with an AttributeError every time since it was added.

GUI module is Qt-coupled; checked at the source level like
test_audit_tab_gui.py.
"""
from pathlib import Path
from unittest.mock import patch


from eli.kernel import request_context as rc
from eli.kernel.engine import CognitiveEngine
from eli.runtime import orchestrator_audit_ledger as L

from tests._live_gui import live_gui_source
ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "eli" / "kernel" / "stages" / "generation.py"


def _block(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i:src.index(end, i + len(start))]


def test_record_direct_action_writes_a_signed_row(tmp_path):
    db = tmp_path / "orch.sqlite3"
    with patch.dict("os.environ", {"ELI_ORCHESTRATOR_AUDIT_DB": str(db)}):
        rid = L.record_direct_action(action="open_app", ok=False, outcome="app not found",
                                     source="voice_direct", session_id="s", user_id="u",
                                     elapsed_ms=12.34)
        assert L.flush(timeout=10.0)
    row = L.recent_turns(limit=1, db_path=db)[0]
    assert row["request_id"] == rid
    assert (row["action"], row["source"], row["ok"], row["outcome"]) == (
        "OPEN_APP", "voice_direct", False, "app not found")
    assert (row["session_id"], row["user_id"], row["elapsed_ms"]) == ("s", "u", 12.3)
    assert L.verify_chain(db_path=db)["ok"] is True


def test_convert_button_calls_a_real_executor_and_is_audited():
    src = live_gui_source()
    block = _block(src, "def _convert_selected_file(self", "\n    def ")
    assert "self.execute_action(" not in block
    assert "executor_enhanced import execute" in block
    assert "record_direct_action(" in block
    assert 'source="gui_button"' in block
    i = src.index("class EliMainWindow(")
    j = src.find("\nclass ", i + 1)
