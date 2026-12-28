"""A step that needs an earlier one is left out when that one did not work, what needs what is read from the commands'
words, and no model is asked."""
import time

import pytest

from eli.execution.command_dependency_graph import dependencies
from eli.execution.executor_enhanced import execute
from eli.kernel import request_context as rc


@pytest.fixture(autouse=True)
def isolated_log(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_COMMAND_SEQUENCE_LOG", str(tmp_path / "seq.json"))


@pytest.mark.parametrize("commands, needs", [
    (["open the report", "print it"], {1: [0]}),
    (["find my lease", "send that to Sam", "set a timer for 5 minutes"], {1: [0]}),
    (["make a folder called plans", "go there", "save the file in that folder"], {1: [0], 2: [1]}),
    (["open spotify", "pause the film"], {}),
    (["close steam", "open steam"], {}),
    (["turn off the lamp", "what time is it"], {}),
    (["turn off the lamp", "check if it is raining"], {}),
    (["play some jazz", "what is on this week"], {}),
    (["open the browser", "write a note saying water it on friday"], {}),
    (["what is the weather"], {}),
])
def test_only_a_command_that_points_back_needs_another(commands, needs):
    assert dependencies(commands) == needs


def test_commands_do_not_wait_for_the_model(monkeypatch):
    """Two commands took 85 s: a model call decided whether they depended on each other, behind ELI's own background call."""
    from eli.cognition import gguf_inference
    monkeypatch.setattr(gguf_inference, "_safe_invoke_llm", lambda *a, **k: pytest.fail("a model call to order commands"))
    monkeypatch.setattr(gguf_inference, "is_loaded", lambda: True)
    started = time.monotonic()
    out = execute("MULTI_COMMAND", {"commands": ["what time is it", "what day is it"], "raw": "the time and the day"})
    assert out["ok"] and out["content"].count("•") == 2
    assert out["meta"]["dependencies"] == {} and time.monotonic() - started < 20


def test_a_step_that_failed_holds_back_only_what_points_at_it(tmp_path):
    missing = tmp_path / "gone.txt"
    cmds = [f"read {missing}", "summarise it", "what time is it"]
    out = execute("MULTI_COMMAND", {"commands": cmds, "raw": "three chained commands"})
    read, summary, clock = out["content"].split("\n\n• ")
    assert out["ok"] is False and f'Not done: it needed "{cmds[0]}", which did not work.' in summary
    assert "Not done" not in clock
    from eli.execution.command_sequence_log import start_or_resume
    assert 1 not in start_or_resume("three chained commands", cmds)["done_ok"]


def test_it_in_a_later_command_is_what_the_one_before_it_was_about(tmp_path):
    plan = tmp_path / "plan.txt"
    plan.write_text("Paint the shed on Saturday.")
    token = rc.turn_facts_var.set({"last_command": {"action": "OPEN_APP", "args": {"name": "calculator"}}})
    try:
        execute("MULTI_COMMAND", {"commands": [f"read {plan}", "what time is it"], "raw": "read it and the time"})
        steps = rc.turn_facts_var.get()
        assert steps["last_command"]["action"] != "OPEN_APP" and [s["words"] for s in steps["steps"]][0] == f"read {plan}"
        out = execute("MULTI_COMMAND", {"commands": [f"read {plan}", "read it again"], "raw": "read it twice"})
    finally:
        rc.turn_facts_var.reset(token)
    assert out["content"].count("Paint the shed on Saturday.") == 2
