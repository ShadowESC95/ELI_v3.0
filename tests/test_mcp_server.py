"""ELI as an MCP server: protocol behaviour, control gating, launch config, clean stdout."""
import io
import json
import subprocess
import sys

import pytest

from eli.integrations.mcp import server as srv


@pytest.fixture(autouse=True)
def _no_control(monkeypatch):
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    monkeypatch.setattr("eli.runtime.authority_gate.mcp_grants", lambda: {"categories": [], "actions": []})


def _grant(monkeypatch, categories=(), actions=()):
    monkeypatch.setattr("eli.runtime.authority_gate.mcp_grants",
                        lambda: {"categories": list(categories), "actions": [a.upper() for a in actions]})


def _open():
    from eli.execution.effectors.registry import Declared
    return set(Declared("open"))


def _rpc(method, params=None, id_=1):
    return srv.handle({"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}})


def test_initialize_reports_tool_capability():
    reply = srv.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2024-11-05"}})
    assert reply["id"] == 1
    assert "tools" in reply["result"]["capabilities"]
    assert reply["result"]["serverInfo"]["name"] == "ELI" and reply["result"]["protocolVersion"]


def test_notifications_get_no_reply():
    assert srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_unknown_method_is_a_proper_jsonrpc_error():
    reply = srv.handle({"jsonrpc": "2.0", "id": 7, "method": "does/not/exist"})
    assert reply["error"]["code"] == -32601


def test_tools_list_exposes_real_actions(monkeypatch):
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    reply = srv.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    names = {t["name"] for t in reply["result"]["tools"]}
    # every open action is a real one (the list cannot rot into names the executor lacks)
    assert _open() <= set(SUPPORTED_ACTIONS)
    assert names == _open()
    assert all("inputSchema" in t for t in reply["result"]["tools"])


def test_control_actions_are_withheld_by_default(monkeypatch):
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    exposed = set(srv._exposed_actions())
    assert "COMPUTER_USE" not in exposed, "must not hand out the mouse by default"
    assert not any(a.startswith(("SHELL", "SELF_")) for a in exposed)
    # what a list of prefixes to withhold never named: it changes things, runs other actions,
    # or reads what is the user's own
    for action in ("PLUGIN_INSTALL", "PLUGIN_UNINSTALL", "FIX_FILE", "CONFIRM_CODE_FIX",
                   "MEMORY_FORGET", "CLEAR_CHAT_HISTORY", "PERSONA_LOCK_SET", "PERSONA_LOCK_CLEAR",
                   "MCP_CALL", "SEQUENCE", "MULTI_COMMAND", "READ_FILE", "LIST_DIR", "GET_CLIPBOARD",
                   "SCREENSHOT", "SCREEN_READ_ANALYZE", "LISTEN_FOR_COMMAND", "DICTATE",
                   "MEMORY_RECALL", "PERSONAL_MEMORY_SUMMARY", "OPEN_APP", "CLOSE_APP",
                   "CREATE_FILE", "CREATE_FOLDER", "LORA_TRAIN", "TRAIN_VOICE", "WAKE_TRAIN"):
        assert action in SUPPORTED_ACTIONS, action
        assert action not in exposed, action
    # and every action not on the open list is withheld, whatever it is named
    assert exposed == set(SUPPORTED_ACTIONS) & _open()


def test_a_sequence_cannot_carry_a_withheld_action_through(monkeypatch):
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    called = []
    import eli.execution.executor_enhanced as ex
    monkeypatch.setattr(ex, "execute", lambda *a, **k: called.append(a) or {"ok": True})
    for name, arguments in (("SEQUENCE", {"steps": [{"action": "RUN_CMD", "args": {"cmd": "id"}}]}),
                            ("MULTI_COMMAND", {"text": "run id and then read my notes"})):
        reply = srv.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                   "params": {"name": name, "arguments": arguments}})
        assert reply["result"]["isError"] is True
    assert called == [], "a composite action must never reach the executor without the opt-in"


def test_a_granted_category_is_offered_but_not_its_owner_only_actions(monkeypatch):
    """The opt-in handed a client every action at once; the owner now grants categories, and an action ELI
    takes only from the owner's own words comes with no category, only by name."""
    from eli.execution.effectors.registry import facets_of
    category = facets_of("OPEN_APP")["about"][0]
    _grant(monkeypatch, categories=[category])
    exposed = set(srv._exposed_actions())
    assert "OPEN_APP" in exposed
    for action in exposed - _open():
        held = facets_of(action)
        assert held["about"][0] == category and not held.get("explicit"), action
    # an action in no category (the mouse-and-screen agent) comes by name only
    assert not facets_of("COMPUTER_USE").get("about") and "COMPUTER_USE" not in exposed
    assert facets_of("MEMORY_FORGET").get("explicit"), "an action only the owner's own words may ask for"
    _grant(monkeypatch, categories=[facets_of("MEMORY_FORGET")["about"][0]])
    assert "MEMORY_FORGET" not in set(srv._exposed_actions())
    _grant(monkeypatch, actions=["MEMORY_FORGET"])
    assert "MEMORY_FORGET" in set(srv._exposed_actions())


def test_the_old_switch_grants_nothing_and_zero_takes_every_grant_away(monkeypatch):
    from eli.runtime import authority_gate as gate
    monkeypatch.undo()
    monkeypatch.setattr("eli.core.runtime_settings.load_settings",
                        lambda: {"mcp_expose_control": True, "mcp_grants": {"actions": ["OPEN_APP"]}})
    monkeypatch.setenv("ELI_MCP_ALLOW_CONTROL", "1")
    assert gate.mcp_grants() == {"categories": [], "actions": ["OPEN_APP"]}
    assert "COMPUTER_USE" not in set(srv._exposed_actions())
    monkeypatch.setenv("ELI_MCP_ALLOW_CONTROL", "0")
    assert gate.mcp_grants() == {"categories": [], "actions": []}
    assert "OPEN_APP" not in set(srv._exposed_actions())


def test_a_granted_sequence_cannot_carry_an_ungranted_step(monkeypatch):
    """Only the top action was checked, so a client allowed SEQUENCE ran any step inside it. Every step is
    asked of the authority gate as the MCP client's."""
    from eli.execution.effectors import registry
    ran = []
    monkeypatch.setitem(registry._HANDLERS, "TEST_MARK", lambda a, args: ran.append(a) or {"ok": True})
    monkeypatch.setattr("eli.execution.executor_enhanced.SUPPORTED_ACTIONS",
                        set(__import__("eli.execution.executor_enhanced", fromlist=["x"]).SUPPORTED_ACTIONS)
                        | {"TEST_MARK"}, raising=False)
    steps = {"steps": [{"action": "TEST_MARK", "args": {}}]}
    _grant(monkeypatch, actions=["SEQUENCE"])
    srv.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "SEQUENCE", "arguments": steps}})
    assert ran == [], "a step the client was not granted never runs"
    _grant(monkeypatch, actions=["SEQUENCE", "TEST_MARK"])
    srv.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "SEQUENCE", "arguments": steps}})
    assert ran == ["TEST_MARK"]


def test_calling_a_withheld_action_is_refused_not_executed(monkeypatch):
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    called = []
    import eli.execution.executor_enhanced as ex
    monkeypatch.setattr(ex, "execute", lambda *a, **k: called.append(a))
    reply = srv.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": "COMPUTER_USE", "arguments": {"goal": "x"}}})
    assert reply["result"]["isError"] is True
    assert called == [], "a withheld action must never reach the executor"


def test_failing_action_is_reported_as_an_error_not_a_success(monkeypatch):
    import eli.execution.executor_enhanced as ex
    monkeypatch.setattr(ex, "execute",
                        lambda *a, **k: {"ok": False, "content": "disk was unreadable"})
    monkeypatch.setattr(srv, "_exposed_actions", lambda: ["DATE"])
    reply = srv.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                               "params": {"name": "DATE", "arguments": {}}})
    assert reply["result"]["isError"] is True
    assert "disk was unreadable" in reply["result"]["content"][0]["text"]


def test_serve_loop_ignores_junk_and_answers_json(monkeypatch):
    stdin = io.StringIO('not json at all\n'
                        '{"jsonrpc":"2.0","id":9,"method":"ping"}\n')
    stdout = io.StringIO()
    srv.serve(stdin=stdin, stdout=stdout)
    replies = [json.loads(l) for l in stdout.getvalue().splitlines() if l.strip()]
    assert len(replies) == 1 and replies[0]["id"] == 9


def test_control_actions_appear_only_when_granted(monkeypatch):
    monkeypatch.setattr("eli.execution.executor_enhanced.SUPPORTED_ACTIONS",
                        {"TIME", "SHELL_RUN"}, raising=False)
    assert "SHELL_RUN" not in {t["name"] for t in _rpc("tools/list")["result"]["tools"]}
    _grant(monkeypatch, actions=["SHELL_RUN"])
    assert "SHELL_RUN" in {t["name"] for t in _rpc("tools/list")["result"]["tools"]}


def test_an_exposed_action_runs_and_returns_text(monkeypatch):
    monkeypatch.setattr("eli.execution.executor_enhanced.SUPPORTED_ACTIONS", {"TIME"}, raising=False)
    monkeypatch.setattr("eli.execution.executor_enhanced.execute",
                        lambda action, args: {"ok": True, "content": "It is noon."})
    r = _rpc("tools/call", {"name": "TIME", "arguments": {}})["result"]
    assert r["isError"] is False and r["content"][0]["text"] == "It is noon."


def test_connection_config_for_a_source_install(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    entry = srv.connection_config()["mcpServers"]["eli"]
    assert entry["command"] == sys.executable
    assert entry["args"] == ["-m", "eli.integrations.mcp.server"] and "env" not in entry


def test_connection_config_for_the_appimage(monkeypatch):
    monkeypatch.setenv("APPIMAGE", "/opt/ELI.AppImage")
    entry = srv.connection_config()["mcpServers"]["eli"]
    assert entry["command"] == "/opt/ELI.AppImage" and entry["args"] == ["--mcp-server"]


def test_the_launch_config_carries_no_grant():
    """What a client may run is the owner's grants, never something its own config says."""
    assert "env" not in srv.connection_config()["mcpServers"]["eli"]


def test_a_real_process_keeps_stdout_pure_protocol():
    """Importing the executor prints banners and native libs write to fd 1; none of it
    may reach the protocol stream."""
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    # The licence off in the child as tests/conftest.py turns it off here, in code: no copy of ELI
    # reads a switch from the environment, and the child's trial would read this account's records.
    server = ("from eli.licensing import activation; activation._OVERRIDES['ELI_LICENSE_BYPASS'] = '1'; "
              "import runpy, sys; sys.argv = ['eli', '--mcp-server']; runpy.run_module('eli', run_name='__main__')")
    out = subprocess.run(
        [sys.executable, "-c", server],
        input="\n".join(json.dumps(m) for m in msgs) + "\n",
        capture_output=True, text=True, timeout=120,
    )
    lines = [l for l in out.stdout.splitlines() if l.strip()]
    assert len(lines) == 2
    replies = [json.loads(l) for l in lines]
    assert replies[0]["id"] == 1 and replies[1]["result"]["tools"]


def test_the_server_acts_as_mcp_while_it_serves_and_not_after(monkeypatch):
    """main() made every later action in the process an MCP client's: a test that ran it left the whole
    suite refused as one."""
    from eli.runtime import authority_gate as gate
    seen = []
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(srv.os, "dup", lambda fd: (_ for _ in ()).throw(OSError("not in a test")))
    monkeypatch.setattr("eli.licensing.launch_gate.launch_allowed", lambda **k: True)
    monkeypatch.setattr(srv, "serve", lambda stdout=None: seen.append(gate.caller()[0]) or 0)
    assert srv.main() == 0 and seen == [gate.MCP]
    assert gate.caller()[0] == gate.OWNER
