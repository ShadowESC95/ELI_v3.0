"""How many memories ELI holds is its long-term memory rows, in every mode. With no model to word it, as here, the
answer is the count report itself, and the instructions meant for the model stay out of it."""
import sqlite3

import pytest


@pytest.mark.parametrize("mode", ("quick", "chain_of_thought", "constitutional_ai"))
def test_how_many_memories_is_answered_by_the_rows_the_store_holds_in_every_mode(tmp_path, monkeypatch, mode):
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.core.paths import user_db_path
    from eli.kernel.engine import CognitiveEngine
    from eli.memory.memory import Memory
    eng = CognitiveEngine(auto_init_gguf=False)
    mem = Memory(db_path=user_db_path())
    mem.store_memory("The allotment gate code changed to the one on the shed door.", source="user")
    mem.store_memory("The plumber comes on the second Tuesday of the month.", source="user")
    with sqlite3.connect(user_db_path()) as con:
        held = con.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
    out = eng.process("How many memories do you have, eli?", reasoning_mode=mode)
    text = str(out.get("content") or "")
    assert out.get("action") == "MEMORY_STATUS"
    assert f"long_term_memory_rows: {held}" in text, text
    assert "answer_contract" not in text and "Do not invent" not in text
