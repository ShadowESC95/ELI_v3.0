"""Recalled dialogue is dated, or yesterday reads as now, and what was said comes before its label.

Undated, last night's sign-off came back the next afternoon as current: at 14:39 ELI said "Night's still young" and
"I'll be here when you finally wake up". With the label in front of the words, a small model answered with a label:
"[memory_id=62 status=verified]", "[today 08:41]"."""
import time

import pytest

SAID = time.mktime((2026, 3, 4, 9, 30, 0, 0, 0, -1))


@pytest.fixture
def recalled(tmp_path, monkeypatch):
    """What the memory agent puts in the prompt about a turn of an earlier session, said at `ts`."""
    from eli.cognition.agent_bus import BusMemoryAgent
    from eli.memory import memory as module
    store = module.Memory(db_path=tmp_path / "user.sqlite3")
    monkeypatch.setattr(module, "get_memory", lambda *a, **k: store)
    monkeypatch.setattr("eli.memory.get_memory", lambda *a, **k: store)

    def ask(ts):
        store.add_conversation_turn("user", "the ferry to the island leaves from the north quay", session_id="earlier")
        with store._get_connection() as c:
            c.execute("UPDATE conversation_turns SET timestamp = ? WHERE session_id = 'earlier'", (ts,))
            c.commit()
        found = BusMemoryAgent().run("which quay does the ferry leave from?", {"action": "CHAT"}, "now", "")
        text = str(found.data.get("memory_context") or "")
        return text, [ln for ln in text.splitlines() if "north quay" in ln]
    return ask


def test_a_turn_of_an_earlier_session_says_when_it_was_said_after_what_was_said(recalled):
    text, lines = recalled(SAID)
    assert "EARLIER sessions" in text
    assert "  user: the ferry to the island leaves from the north quay [2026-03-04 09:30]" in lines
    assert all(ln.endswith("2026-03-04 09:30]") and not ln.strip(" -").startswith("[") for ln in lines)


def test_a_stored_memory_says_when_it_was_said_after_what_it_holds():
    from eli.memory.unified_retrieval import format_verified_memory_block
    block = format_verified_memory_block([{"id": 7, "text": "the spare key hangs by the back door", "timestamp": SAID}], shown=5)
    assert block.splitlines()[-1] == ("  - the spare key hangs by the back door [memory_id=7 status=verified | 2026-03-04 09:30]")


def test_a_line_nothing_is_known_of_has_no_empty_label():
    from eli.cognition.evidence_format import dated, labelled
    assert labelled("the ferry leaves at six", "", None) == dated("the ferry leaves at six", None) == "the ferry leaves at six"


def test_the_same_words_are_one_line_of_the_prompt_whatever_their_label():
    from eli.cognition.prompt_dedupe import dedupe
    text, _ = dedupe("  - my ferry leaves from the north quay [memory_id=7 status=verified]\n"
                     "User: my ferry leaves from the north quay [today 09:30]\n01. my ferry leaves from the north quay [fts | score=0.9]")
    assert text == "  - my ferry leaves from the north quay [memory_id=7 status=verified]"


TALK = [{"role": "user", "content": "where does my cousin live?", "timestamp": SAID}, {"role": "assistant", "content": "By the harbour.", "timestamp": SAID + 20},
        {"role": "assistant", "content": "The kettle timer is done.", "timestamp": SAID + 900}, {"role": "user", "content": "thanks", "timestamp": SAID + 960}]


@pytest.mark.parametrize("block", ["build_inline_exchange_block", "build_session_thread_block"])
def test_the_thread_says_when_each_thing_was_said_and_leaves_elis_answers_bare(block):
    """A model that saw a label on each of its past replies ended the next one with it, and put
    "[memory_id=143 status=verified]" on a fact it had made up."""
    from eli.runtime import session_continuity
    lines = getattr(session_continuity, block)(TALK).splitlines()[1:]
    assert lines[0].startswith("User: where does my cousin live? [") and lines[1] == "ELI: By the harbour."
    assert lines[2].startswith("ELI: The kettle timer is done. [") and lines[3].startswith("User: thanks [")


def test_a_label_of_elis_own_record_never_reaches_the_person():
    from eli.cognition.self_claims import drop_invented_self_claims
    said = drop_invented_self_claims("She works as a tailor [memory_id=143 status=verified | today 08:54]. She likes the sea (memory_id=9).", "x")
    assert said == "She works as a tailor. She likes the sea."
    assert "memory_id" not in drop_invented_self_claims("[memory_id=62 status=verified]", "x")
