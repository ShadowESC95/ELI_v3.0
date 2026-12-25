"""MULTI_COMMAND must survive a crash mid-sequence and never re-run a step that already
succeeded when the same phrase is resubmitted in the same conversation."""
import pytest

from eli.execution import command_sequence_log as log
from eli.execution.executor_enhanced import execute

SESSION = "evening-at-the-desk"


@pytest.fixture(autouse=True)
def in_a_conversation(tmp_path, monkeypatch):
    from eli.kernel import request_context as rc
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_COMMAND_SEQUENCE_LOG", str(tmp_path / "seq.json"))
    token = rc.session_id_var.set(SESSION)
    yield
    rc.session_id_var.reset(token)


def _said(*turns, session=SESSION):
    from eli.memory import get_memory
    for role, text in turns:
        get_memory().add_conversation_turn(role, text, session)


def test_resumes_after_a_simulated_crash():
    raw = "what time is it and what time is it"
    cmds = ["what time is it", "what time is it"]

    seq = log.start_or_resume(raw, cmds)
    log.mark_step(seq["sequence_id"], 0, True, "• what time is it →\nSTEP-0-RESULT")

    r = execute("MULTI_COMMAND", {"commands": cmds, "raw": raw})
    assert r["ok"] is True
    assert r["meta"]["resumed"] is True
    assert "STEP-0-RESULT" in r["content"]
    assert "(already done)" in r["content"]
    assert r["content"].count("•") == 2


def test_a_failed_step_is_retried_not_the_whole_chain():
    raw = "what time is it and this will definitely fail and what time is it"
    cmds = ["what time is it", "this will definitely fail", "what time is it"]

    seq = log.start_or_resume(raw, cmds)
    log.mark_step(seq["sequence_id"], 0, True, "• what time is it →\nOK-0")
    log.mark_step(seq["sequence_id"], 1, False, "• this will definitely fail →\nfailed: nope")
    log.mark_step(seq["sequence_id"], 2, True, "• what time is it →\nOK-2")
    log.finish(seq["sequence_id"], all_ok=False)

    resumed = log.start_or_resume(raw, cmds)
    assert resumed["resumed"] is True
    assert set(resumed["done_ok"].keys()) == {0, 2}
    assert 1 not in resumed["done_ok"]


def test_a_fully_successful_run_does_not_resume():
    raw = "what time is it"
    cmds = ["what time is it"]
    seq = log.start_or_resume(raw, cmds)
    log.mark_step(seq["sequence_id"], 0, True, "• what time is it →\nOK")
    log.finish(seq["sequence_id"], all_ok=True)

    again = log.start_or_resume(raw, cmds)
    assert again["resumed"] is False
    assert again["done_ok"] == {}
    assert again["sequence_id"] != seq["sequence_id"]


def test_a_resend_right_after_its_reply_picks_up_where_it_stopped():
    raw = "water the seedlings and close the greenhouse vents"
    cmds = ["water the seedlings", "close the greenhouse vents"]
    seq = log.start_or_resume(raw, cmds)
    log.mark_step(seq["sequence_id"], 0, True, "• water the seedlings →\nOK")
    _said(("user", raw), ("assistant", "The seedlings are watered; the vents did not answer."))
    assert log.start_or_resume(raw, cmds)["resumed"] is True


def test_the_same_phrase_after_more_was_said_is_a_new_request():
    """It resumed within an hour by the clock: steps done before a talk about something else were
    skipped, and an hour and one minute later nothing was."""
    raw = "water the seedlings and close the greenhouse vents"
    cmds = ["water the seedlings", "close the greenhouse vents"]
    seq = log.start_or_resume(raw, cmds)
    log.mark_step(seq["sequence_id"], 0, True, "• water the seedlings →\nOK")
    _said(("user", raw), ("assistant", "The seedlings are watered; the vents did not answer."),
          ("user", "Will it frost tonight, do you think?"), ("assistant", "Not by the forecast I have."))
    later = log.start_or_resume(raw, cmds)
    assert later["resumed"] is False and later["done_ok"] == {}
    assert [r["sequence_id"] for r in log._load()] == [later["sequence_id"]], "the spent record was kept"


def test_a_resend_after_a_crash_and_restart_picks_up_where_it_stopped():
    """The crash leaves the turn unstored, and the window that opens again is a new conversation."""
    from eli.kernel import request_context as rc
    raw = "water the seedlings and close the greenhouse vents"
    cmds = ["water the seedlings", "close the greenhouse vents"]
    seq = log.start_or_resume(raw, cmds)
    log.mark_step(seq["sequence_id"], 0, True, "• water the seedlings →\nOK")
    token = rc.session_id_var.set("after-the-restart")
    try:
        assert log.start_or_resume(raw, cmds)["resumed"] is True
        _said(("user", "Will it frost tonight, do you think?"), ("assistant", "Not by the forecast I have."),
              ("user", "Then leave the vents open."), session="after-the-restart")
        assert log.start_or_resume(raw, cmds)["resumed"] is False
    finally:
        rc.session_id_var.reset(token)


def test_execute_without_raw_key_does_not_crash():
    r = execute("MULTI_COMMAND", {"commands": ["what time is it", "what time is it"]})
    assert r["ok"] is True
    assert r["content"].count("•") == 2
