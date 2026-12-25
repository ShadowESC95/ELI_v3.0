"""What ELI has updated and checked lately is its self-report, in every mode. The engine here has no model (it is
made with auto_init_gguf=False, so a model chosen on the machine running the tests cannot change that), and the
answer is the report itself."""
from __future__ import annotations

import pytest

from eli.kernel.engine import CognitiveEngine


@pytest.mark.parametrize("mode", ("quick", "chain_of_thought", "self_consistency"))
def test_recent_updates_are_the_self_report_in_every_mode(mode):
    eng = CognitiveEngine(auto_init_gguf=False)
    assert eng._gguf_available is False
    out = eng.process("What updates and checks have you performed as of late?", reasoning_mode=mode)
    assert out.get("action") == "SELF_REPORT" and out.get("ok") is True
    assert "Grounded ELI self-report" in str(out.get("content") or "")
