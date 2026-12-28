from __future__ import annotations

import pytest


def test_the_order_of_the_stages():
    """The first stage with an answer wins, so the order is part of what they do."""
    from eli.execution.routing.intents import INTENT_STAGES

    assert [name for name, _ in INTENT_STAGES] == [
        "world_held",
        "self_report",
        "world_games",
        "world_models",
        "command_parser_tail",
    ]


def test_every_stage_has_the_same_signature():
    import inspect

    from eli.execution.routing.intents import INTENT_STAGES

    for name, fn in INTENT_STAGES:
        params = list(inspect.signature(fn).parameters)
        assert params == ["text", "raw", "low", "text_l"], f"{name} takes {params}"


def test_stages_pass_by_returning_none():
    """A stage that matches nothing must return None so the next one runs."""
    from eli.execution.routing.intents import INTENT_STAGES

    for name, fn in INTENT_STAGES:
        assert fn("zzzq", "zzzq", "zzzq", "zzzq") is None, \
            f"{name} claimed a nonsense input"


@pytest.mark.parametrize("stage_name,text,action", [
    ("self_report", "you are not running mistral", "RUNTIME_STATUS"),
    ("world_games", "set up a catch game in your room", "PLAY_GAME"),
    ("world_models", "fetch a model of a pine tree", "FETCH_MODEL"),
])
def test_each_stage_is_reachable_and_owns_its_intent(stage_name, text, action):
    """Every stage is actually reached through route() — an unreachable stage
    would mean an earlier guard swallowed its whole family."""
    import eli.execution.router_enhanced as R
    from eli.execution.routing.intents import INTENT_STAGES

    stage = dict(INTENT_STAGES)[stage_name]
    direct = stage(text, text, text.lower(), text.lower())
    assert direct is not None, f"{stage_name} did not claim {text!r}"
    assert direct["action"] == action

    via_route = R._route_core(text)
    assert via_route["action"] == action


def test_intents_do_not_import_the_router_back():
    """The stages are leaves: importing router_enhanced from them would make the
    package a cycle and defeat the extraction."""
    import ast
    from pathlib import Path

    import eli.execution.routing.intents as pkg

    for path in Path(pkg.__file__).parent.glob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            mod = None
            if isinstance(node, ast.ImportFrom):
                mod = node.module or ""
            elif isinstance(node, ast.Import):
                mod = ",".join(a.name for a in node.names)
            if mod and "router_enhanced" in mod:
                pytest.fail(f"{path.name} imports the router back: {mod}")


def test_a_subject_without_a_verb_asks_for_nothing():
    from eli.execution.router_enhanced import route

    for text in ("voice", "please accent", "voice now"):
        assert route(text)["action"] in ("CHAT", "NOOP"), text


def test_the_clipboard_and_the_shell_are_read_before_the_stages():
    from eli.execution.router_enhanced import route

    assert route("copy buy milk to the clipboard")["args"]["text"] == "buy milk"
    assert route("copy your last reply to the clipboard")["args"] == {"referent": "last_reply"}
    for said, cmd in (("bash script.sh", "bash script.sh"), ("$ git status", "git status"), ("`make test`", "make test")):
        got = route(said)
        assert (got["action"], got["args"]["cmd"]) == ("SHELL_EXEC", cmd), said


def test_execute_runs_only_a_command():
    """"execute these fixes now" (said to have ELI carry out what it proposed) ran "these fixes" in the shell, and
    "Execute the fix for ..." ran "the": what follows "execute" is a command only when it starts with one."""
    from eli.execution.effectors.shell import runnable
    from eli.execution.router_enhanced import route
    for words in ("these fixes now", "the fix for the hardcoded capability list.", "the backend completion hook patch"):
        assert not runnable(words), words
        said = f"execute {words}"
        assert route(said).get("action") != "SHELL_EXEC", said
    for cmd in ("echo hi", "./build.sh", "cd /tmp", "FOO=1 echo hi", "sudo echo hi"):
        assert runnable(cmd), cmd
    assert route("execute `make test`")["args"]["cmd"] == "make test"
