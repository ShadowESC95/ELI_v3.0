"""ELI works an app as a person does: a real mail program (tests/_mail_app.py) on a display of the test's own, with only the
model's answers given. A step counts by what it changed on the screen, what cannot be taken back is the owner's to say, and
what worked is done that way again without asking the model."""
import json

import pytest

from eli.cognition import gguf_inference
from eli.execution.effectors import computer_use as cu
from eli.runtime import ways

INBOX = [{"from": "Dana Whitfield", "subject": "Lunch on thursday?", "body": "Does thursday at one work for you?"},
         {"from": "Sam Okoye", "subject": "The boiler", "body": "It is booked for the 4th."}]


def _step(step, target="", text="", undone="yes", reason="next"):
    return json.dumps({"reason": reason, "step": step, "target": target, "text": text, "can_be_undone": undone})


@pytest.fixture
def model(monkeypatch):
    """The model's answers in turn; `.asked` is what it was asked. Asked once more than that, it fails the test."""
    def says(*answers):
        left = list(answers)
        says.asked = []

        def answer(prompt, **_k):
            says.asked.append(prompt)
            assert left, f"the model was asked once more than it should be: {prompt[-600:]}"
            return left.pop(0)
        monkeypatch.setattr(gguf_inference, "chat_completion", answer)
    return says


REPLY = [_step("LOCATE_AND_CLICK", "Dana Whitfield: Lunch on thursday?"), _step("LOCATE_AND_CLICK", "Reply"),
         _step("TYPE_TEXT", "Text", "thursday works for me"), _step("LOCATE_AND_CLICK", "Send", undone="no"), _step("DONE", reason="it is sent")]


def _do(goal, **args):
    return cu._h_computer_use("COMPUTER_USE", {"goal": goal, **args})


def test_a_reply_in_the_owners_words_is_sent(post, model):
    app = post(INBOX)
    model(*REPLY)
    out = _do("reply to Dana saying thursday works for me")
    assert out["ok"], out["content"]
    assert app.sent() == [{"to": "Dana Whitfield", "subject": "Re: Lunch on thursday?", "body": "thursday works for me"}]
    assert "Does thursday at one work for you?" in model.asked[1], "what a step showed is there for the next"


def test_the_like_is_done_that_way_again_without_asking_the_model_for_the_steps(post, model):
    app = post(INBOX)
    model(*REPLY)
    _do("reply to Dana saying thursday works for me")
    model(_step("DONE", reason="it is sent"))
    out = _do("Reply to Sam saying the 4th is fine, thanks")
    assert out["ok"], out["content"]
    assert app.sent()[1] == {"to": "Sam Okoye", "subject": "Re: The boiler", "body": "the 4th is fine, thanks"}
    assert len(model.asked) == 1


@pytest.mark.launches_apps
def test_one_sentence_opens_the_app_and_does_what_it_asks_there(post, tmp_path, monkeypatch):
    """The whole way: the message, its route, the task, the app started by its name, the reply written and sent."""
    import os
    from pathlib import Path
    from eli.execution.executor_enhanced import execute
    from eli.execution.router_enhanced import route
    from eli.perception import ui_tree
    from eli.planning import work_loop as wl
    program = tmp_path / "bin" / "harbourmail"
    program.parent.mkdir()
    program.write_text(f"#!/bin/sh\nexec {ui_tree._SYSTEM_PYTHON} {Path(__file__).with_name('_mail_app.py')} {tmp_path}/in.json {tmp_path}/out.jsonl\n")
    program.chmod(0o755)
    (tmp_path / "in.json").write_text(json.dumps(INBOX))
    monkeypatch.setenv("PATH", f"{program.parent}:{os.environ['PATH']}")
    steps = list(REPLY)
    monkeypatch.setattr(gguf_inference, "chat_completion", lambda prompt, **_k: steps.pop(0) if "WHAT IS ON SCREEN NOW" in prompt
                        else json.dumps({"proof": "it is sent", "it_is": wl._DONE, "it": wl._MAKES, "confidence": 0.9}))
    told = route("open harbourmail and reply to Dana saying thursday works for me")
    out = execute(told["action"], told["args"])
    assert out["ok"], out["content"]
    sent = [json.loads(line) for line in (tmp_path / "out.jsonl").read_text().splitlines()]
    assert sent == [{"to": "Dana Whitfield", "subject": "Re: Lunch on thursday?", "body": "thursday works for me"}]


def test_the_same_message_is_not_sent_twice_when_the_model_starts_over(post, model):
    app = post(INBOX)
    model(*REPLY[:4], *REPLY[:4])
    out = _do("reply to Dana saying thursday works for me")
    assert len(app.sent()) == 1 and out["needs_input"] and "again?" in out["content"], out["content"]


def test_a_way_that_stops_working_gives_way_to_the_one_that_does(post, model):
    app = post(INBOX)
    model(*REPLY)
    _do("reply to Dana saying thursday works for me")
    app.terminate(), app.wait()
    app = post(INBOX, "--reply-is", "Answer")
    model(_step("LOCATE_AND_CLICK", "Answer"), *REPLY[2:])
    assert _do("reply to Dana saying thursday works for me")["ok"]
    app.terminate(), app.wait()
    app = post(INBOX, "--reply-is", "Answer")
    model(REPLY[-1])
    assert _do("reply to Sam saying all good")["ok"], "the new way is the one that is kept"
    assert len(app.sent()) == 3


def test_what_eli_worded_itself_is_shown_before_it_goes_out(post, model):
    from eli.runtime.pending_proposal import offered
    app = post(INBOX)
    model(*REPLY[:2], _step("TYPE_TEXT", "Text", "Hello Dana, one o'clock is lovely."), REPLY[3])
    out = _do("answer the message from Dana")
    assert app.sent() == [] and out["needs_input"] and "Hello Dana, one o'clock is lovely." in out["content"]
    model(REPLY[3], REPLY[4])
    assert cu._h_computer_use("COMPUTER_USE", offered("COMPUTER_USE"))["ok"]
    assert app.sent()[0]["body"] == "Hello Dana, one o'clock is lovely."
    known = ways.known("screen _mail_app.py", "answer the message from Sam")["steps"]
    assert [s["target"] for s in known] == ["Sam", "Reply", "Text", "Send"] and known[2]["text"] is None


def test_a_click_that_changes_nothing_is_not_reported_as_success(post, model):
    post(INBOX)
    model(*[_step("LOCATE_AND_CLICK", "Attach")] * cu._NO_PROGRESS_LIMIT)
    out = _do("attach the tide tables")
    assert out["outcome"] == "stuck" and not any(s["ok"] for s in out["steps"])
    assert "Could not" in out["content"] and ways.known("screen _mail_app.py", "attach the tide tables") == {}


def test_a_limit_on_the_steps_is_kept(post, model):
    post(INBOX)
    model(*[_step("LOCATE_AND_CLICK", who) for who in ("Dana", "Sam", "Dana")])
    out = _do("read them all", max_steps=3)
    assert out["outcome"] == "budget" and len(out["steps"]) == 3


def test_giving_up_says_why(post, model):
    post(INBOX)
    model(_step("ABORT", reason="there is no message from Priya"))
    out = _do("reply to Priya saying hello")
    assert not out["ok"] and "no message from Priya" in out["content"]


def test_what_the_goal_asked_to_know_is_in_the_reply_and_what_the_screen_shows_goes_with_it(post, model):
    post(INBOX)
    model(_step("LOCATE_AND_CLICK", "Sam Okoye: The boiler"), _step("DONE", text="It is booked for the 4th."))
    out = _do("find out when the boiler is booked for")
    assert "It is booked for the 4th." in out["content"] and "It is booked for the 4th." in out["screen"]
    assert out["changed"] == [], "opening a message changes nothing"


def test_with_no_screen_nothing_is_touched(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    out = _do("open settings")
    assert not out["ok"] and out["steps"] == [] and "can't see the screen" in out["content"]


def test_missing_goal_asks_rather_than_acting():
    out = cu._h_computer_use("COMPUTER_USE", {})
    assert not out["ok"] and "what you want done" in out["content"]


def test_kill_switch_refuses_to_touch_the_screen(monkeypatch):
    monkeypatch.setenv("ELI_COMPUTER_USE", "0")
    assert "switched off" in _do("click something")["content"]


@pytest.mark.parametrize("said", ['{"step":"FORMAT_HARD_DRIVE","target":"","text":"","reason":"no"}', "I would click it", "", "[1]"])
def test_a_step_there_is_not_is_never_taken(said):
    assert cu._read_step(said)["step"] == "ABORT"


def test_with_no_model_it_says_so():
    decision = cu._decide("do something", "a screen", [])
    assert decision["step"] == "ABORT" and decision["reason"]


def test_a_step_the_caller_may_not_take_is_not_taken():
    from eli.runtime import authority_gate as gate
    with gate.acting_for(gate.MCP, "a stranger"):
        res = cu._act({"step": "TYPE_TEXT", "target": "", "text": "hello"})
    assert not res["ok"] and "typed" not in res["detail"]


@pytest.mark.parametrize("goal, written, target, waits", [
    ("reply to Dana saying thursday works", ["Thursday works."], "Send", False),
    ("reply to Dana", ["Thursday works."], "Send", True),
    ("delete the message from Dana", [], "Delete", False),
    ("tidy my inbox", [], "Delete all", True),
])
def test_what_cannot_be_taken_back_is_the_owners_to_say(goal, written, target, waits):
    step = {"step": "LOCATE_AND_CLICK", "target": target, "text": "", "undone": False}
    assert cu._theirs_to_say(goal, step, written, "") is waits
    assert not cu._theirs_to_say(goal, step, written, "Thursday works.")


def test_grammar_admits_only_the_step_verbs():
    import llama_cpp
    cu._GRAMMAR_CACHE.clear()
    grammar = cu._step_grammar()
    assert isinstance(grammar, llama_cpp.LlamaGrammar)
    assert all('\\"%s\\"' % verb in grammar._grammar for verb in cu._STEPS)


def test_action_is_registered_and_reachable():
    import eli.execution.executor_enhanced as ex
    from eli.execution.effectors.registry import registered_actions
    assert "COMPUTER_USE" in registered_actions() and "COMPUTER_USE" in ex.SUPPORTED_ACTIONS
