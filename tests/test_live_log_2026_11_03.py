"""What went wrong in a live session of 3 November 2026 (the GUI conversation and the audit chain),
each held here so it stays fixed. The sentences are invented ones, of the same shape as those that
went wrong."""
from __future__ import annotations

import time

import pytest

from eli.execution.router_enhanced import route
from eli.execution.routing.when_said import when_said_topic
from eli.runtime.command_splitter import instruction, sentences


def _action(said: str) -> str:
    got = route(said)
    return str(got.get("action") if isinstance(got, dict) else getattr(got, "action", ""))


def test_a_remark_joined_to_an_instruction_by_a_slash_is_split():
    said = "it's all easy going here, no rush/ open Sudoku and pause the music"
    assert sentences(said) == ["it's all easy going here, no rush", "open Sudoku and pause the music"]
    assert instruction("open Sudoku and pause the music")
    assert sentences("open firefox/chrome and steam") == ["open firefox/chrome and steam"]
    assert sentences("the ratio is 16/9 so make it wider") == ["the ratio is 16/9 so make it wider"]


def test_starting_the_audit_is_the_audit_however_it_is_said():
    for said in ("yes start the audit please", "run_audit", "run the audit", "ok do a full audit", "audit yourself"):
        assert _action(said) == "RUNTIME_AUDIT", said
    assert _action("so why did you tell me to type run_audit in order to run the audit?! that is what you said!") == "CHAT", "asks why"
    assert _action("the audit of the accounts is due") != "RUNTIME_AUDIT"


def test_a_sentence_with_paste_in_it_is_not_a_clipboard_read():
    said = ("paste what, i can't paste a phone call with you in it.. never mind then, we will sort that out "
            "another time. how are you doing? have you noticed ANY changes or updates in your code?")
    for part in sentences(said):
        assert _action(part) not in ("GET_CLIPBOARD", "SET_CLIPBOARD"), part
    assert _action("what's in my clipboard") == "GET_CLIPBOARD"
    assert _action("copy hello there to the clipboard") == "SET_CLIPBOARD"


def test_asking_for_the_record_of_a_thing_said_is_a_when_said_question():
    for said in ("i was asking when exactly that message was from, do you have logs eli?",
                 "we are testing eli, can i have the full logs from that comment on the 12th please?",
                 "do you have logs eli?", "give me the transcript of that conversation"):
        assert when_said_topic(said) == "", said
    for said in ("i need the logs for the build", "do you have logs of the build server", "show me the error logs"):
        assert when_said_topic(said) is None, said


def test_remembering_the_one_eli_just_named_goes_to_memory():
    got = route("you remember him, Eli?")
    assert got["action"] == "MEMORY_RECALL" and got["args"] == {"query": "", "referent": "last_reply"}
    assert _action("do you remember that one?") == "MEMORY_RECALL"
    assert _action("you remember the lamp i asked for?") != "MEMORY_RECALL"


def test_updates_to_elis_own_code_are_answered_from_the_record():
    for said in ("notice any updates to your code, voice, plugins etc?",
                 "can you not check the diff, or check your status logs before the install and after the update?",
                 "what version are you", "have you been updated"):
        assert _action(said) == "VERSION_CHANGES", said
    assert _action("any updates to the kitchen plan?") != "VERSION_CHANGES"


def test_the_version_answer_is_held_to_what_is_recorded(tmp_path, monkeypatch):
    from eli.runtime import version_record
    monkeypatch.setattr(version_record, "_seen_path", lambda: tmp_path / "versions_seen.json")
    monkeypatch.setattr(version_record, "current_version", lambda: "3.0.149")
    monkeypatch.setattr(version_record, "_last_examination", lambda: "")
    now = time.time()
    version_record.note_seen("3.0.148", now - 3 * 86400)
    version_record.note_seen(now=now)
    told = version_record.told(now)
    assert told.startswith("I'm ELI v3 3.0.149, first seen here on") and "(today)" in told
    assert "Before that: 3.0.148" in told
    assert version_record.note_seen("3.0.149") == version_record.note_seen(), "noted once"


def test_a_patch_to_elis_own_code_that_nothing_made_is_not_served():
    from eli.cognition import self_claims
    text = ("Fair point. Here is the patch for `router_enhanced.py`.\n\n**File:** /somewhere/eli/execution/router_enhanced.py\n"
            "```diff\n--- a/eli/execution/router_enhanced.py\n+++ b/eli/execution/router_enhanced.py\n-x = 1\n+x = 2\n```\n\nThat is all.")
    out = "".join(self_claims.gate_stream([text], "ok; routed by fallback.chat; model ran 1 time"))
    assert "x = 2" not in out and "Here is the patch" not in out and self_claims.NO_PATCH_NOTE in out
    assert "That is all." in out, "what follows the block is kept"
    kept = "".join(self_claims.gate_stream(["Here is the code:\n```python\nprint(1)\n```\nDone."], ""))
    assert "print(1)" in kept, "code that is not a patch to ELI passes as before"


def test_recall_is_told_in_words_with_the_thing_asked_about_first():
    from eli.execution.effectors.memory_ops import _plain_hit, _recall_in_words
    assert _plain_hit("[earlier starts to the day] (value)\n User —[prefers]→ earlier starts to the day (as of 14 Oct 2026)") \
        == "you prefer earlier starts to the day (as of 14 Oct 2026)"
    assert _plain_hit("Fair point, the cello is my favourite instrument", "Tue 27 Oct 13:01, 7 days ago") \
        == "Tue 27 Oct 13:01 (7 days ago): you said “Fair point, the cello is my favourite instrument”"
    assert _plain_hit("Session digest (20 turns): topics — haha", "Tue 27 Oct 13:02, 7 days ago") == ""
    told = _recall_in_words("the cello", [
        ("[earlier starts to the day] (value)\n User —[prefers]→ earlier starts to the day (as of 14 Oct 2026)", ""),
        ("Fair point, the cello is my favourite instrument", "Tue 27 Oct 13:01, 7 days ago")])
    assert told.splitlines()[0] == "What I have on “the cello”:" and "the cello" in told.splitlines()[1]


def test_what_was_said_is_recalled_with_its_day_in_front_of_the_words():
    import time
    from eli.execution.executor_enhanced import execute_action
    from eli.memory import get_memory
    get_memory().store_memory("The cello lesson moved to the old mill", source="user", metadata={"event_ts": time.time() - 3 * 86400})
    said = execute_action("MEMORY_RECALL", {"query": "cello lesson"})["response"]
    line = next(ln for ln in said.splitlines() if "old mill" in ln)
    assert "3 days ago" in line and line.endswith("you said “The cello lesson moved to the old mill”")


def test_a_reply_denying_what_the_search_found_gives_way_to_the_results():
    from eli.runtime.web_answer_check import denies_what_was_found, from_the_results
    results = [{"title": "The Lantern Keeper (2026) - IMDb", "body": "Directed by Ada Morrow. With Felix Hart.",
                "href": "https://www.imdb.com/title/tt1/"}]
    query = "the lantern keeper 2026 movie"
    assert denies_what_was_found("Because there is no Lantern Keeper movie scheduled for 2026. I searched. Nothing came back.",
                                 results, query)
    assert not denies_what_was_found("The newest one is The Lantern Keeper (2026), directed by Ada Morrow.", results, query)
    assert not denies_what_was_found("There is no such thing.", [{"title": "Best Buy breakfast deals", "body": ""}], query), \
        "results that do not carry the question are not forced on the reply"
    told = from_the_results(query, results)
    assert told.startswith("What the web has on “the lantern keeper 2026 movie” just now:") and "(imdb.com)" in told


def _served(reply: str, asked: str, ran=(), evidence: str = "") -> str:
    from eli.cognition.self_claims import gate_stream
    from eli.kernel import request_context as rc
    token = rc.turn_facts_var.set({"request_id": "r", "user_input": asked, "executed_actions": list(ran), "action": "CHAT"})
    try:
        return "".join(gate_stream([reply[i:i + 7] for i in range(0, len(reply), 7)], evidence=evidence))
    finally:
        rc.turn_facts_var.reset(token)


def test_log_lines_nothing_read_are_not_served_in_a_code_block_either():
    """A reply set out two timestamped lines of a rebuild that never ran, and code blocks passed unchecked."""
    asked = "you said it runs at night, why are you pretending that did not happen?"
    reply = ("It runs when I start. The logs show:\n\n```\n2026-11-03T02:03:07Z  INFO  index rebuild started\n"
             "2026-11-03T02:03:08Z  INFO  index rebuild finished\n```\n\nTell me if you want it at night.")
    out = _served(reply, asked)
    assert "02:03:07" not in out and "The logs show" not in out and "```" not in out
    assert out.startswith("It runs when I start.") and out.rstrip().endswith("Tell me if you want it at night.")
    assert "02:03:07" in _served(reply, asked, evidence="2026-11-03 02:03:07 index rebuild started"), "it was read"
    listing = "Try this:\n\n```python\nprint('hi')\n```\n\nThat is all."
    assert _served(listing, "how do I print in python?") == listing


def test_where_a_film_is_and_what_eli_did_by_night_are_not_made_up():
    out = _served("It is paused. The current playback position is 00:07:32 out of 00:15:44. Say when to go on.",
                  "about time, half the film is gone!", ran=["PAUSE_MEDIA"])
    assert "00:07:32" not in out and out.startswith("It is paused.")
    assert "00:07:32" in _served("The current playback position is 00:07:32.", "where are we?", evidence="position 00:07:32")
    assert "last night" not in _served("They are small tables. I refreshed them last night.", "what minor indexes?")


def test_an_app_is_said_to_be_open_only_when_it_is_running():
    """"Spotify is still running" was told to a person who had just closed it."""
    import psutil
    from eli.system.portable_app_control import app_state
    here = psutil.Process().name()
    assert app_state(here)["running"] is not None
    gone = "Firefox is still running. Shall I close it?"
    running = app_state("Firefox")["running"]
    assert ("still running" in _served(gone, "is it closed?")) is bool(running)
    assert "if Firefox is open" in _served("It fails if Firefox is open.", "why did that fail?")


def test_a_command_whose_program_is_not_here_is_neither_told_nor_offered(own_stores):
    from eli.runtime.shell_followup import proposed
    given = "Send only this:\n```bash\nfirefox-ctl --close\n```\nor:\n```bash\nEli close firefox\n```\n"
    assert proposed(given) == []
    assert [c["command"] for c in proposed("```bash\nls -la\n```")] == ["ls -la"]
    installs = "```bash\npip install zz-notes\nzz-notes --list\n```"
    assert len(proposed(installs)) == 2, "the first line puts it here"
    assert "firefox-ctl" not in _served("The pause ran first, before the reply. Send only the verb: `firefox-ctl --close`", "I waited two minutes")
    assert "zz-notes --all" in _served("On the server, run `zz-notes --all`.", "how do I list the notes on my server?")
