"""An MCP entry must be proven working before it reaches the config.

The four ways MCP installs fail in the wild — wrong config location, missing
runtime, unresolved environment, and nobody checking whether the server answered —
are all silent. Each one leaves an entry that looks installed and does nothing.
These tests pin that ELI catches all four at install time, and that a failed
install leaves the config untouched.
"""
import json
import os
import sys
import textwrap

import pytest

from eli.plugins import mcp


FAKE_SERVER = textwrap.dedent('''
    import json, sys
    def send(o):
        sys.stdout.write(json.dumps(o) + "\\n"); sys.stdout.flush()
    print("banner noise on stderr", file=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        m, i = msg.get("method"), msg.get("id")
        if m == "initialize":
            send({"jsonrpc":"2.0","id":i,"result":{
                "protocolVersion":"2025-06-18","capabilities":{"tools":{}},
                "serverInfo":{"name":"demo","version":"0.1.0"}}})
        elif m == "tools/list":
            send({"jsonrpc":"2.0","id":i,"result":{"tools":[
                {"name":"read_file","description":"Read a file"},
                {"name":"list_dir","description":"List a directory"}]}})
''')


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "mcp_servers.json"
    monkeypatch.setenv("ELI_MCP_CONFIG", str(path))
    return path


@pytest.fixture()
def server_script(tmp_path):
    p = tmp_path / "fake_mcp.py"
    p.write_text(FAKE_SERVER, encoding="utf-8")
    return p


def _entry(script, sid="demo"):
    return {"id": sid, "transport": "stdio", "command": sys.executable,
            "args": [str(script)], "permissions": ["filesystem_read"]}


def test_there_is_exactly_one_config_location(cfg):
    assert mcp.config_path() == cfg


def test_install_verifies_by_real_handshake(cfg, server_script):
    res = mcp.install_server(_entry(server_script), allow_uncontained=True)
    assert res["ok"], res.get("problems")
    assert res["tool_count"] == 2
    assert {t["name"] for t in res["tools"]} == {"read_file", "list_dir"}


def test_installed_server_lands_in_the_config_disabled(cfg, server_script):
    mcp.install_server(_entry(server_script), allow_uncontained=True)
    data = json.loads(cfg.read_text())
    assert "demo" in data["mcpServers"]
    assert data["mcpServers"]["demo"]["enabled"] is False, \
        "being configured is not the same as being allowed to run"
    assert data["mcpServers"]["demo"]["verified"] is True


def test_missing_runtime_fails_before_writing_anything(cfg):
    res = mcp.install_server({"id": "nope", "transport": "stdio",
                              "command": "definitely-not-a-real-binary", "args": []})
    assert res["ok"] is False and res["stage"] == "runtime"
    assert not cfg.exists(), "a failed install must not create a config"


def test_a_process_that_is_not_an_mcp_server_is_rejected(cfg):
    res = mcp.install_server(
        allow_uncontained=True, entry={"id": "notmcp", "transport": "stdio", "command": sys.executable,
         "args": ["-c", "import time; time.sleep(30)"]}, timeout=3)
    assert res["ok"] is False and res["stage"] == "handshake"
    assert not cfg.exists()


def test_non_json_banner_output_does_not_break_the_handshake(cfg, server_script):
    """Real servers print to stderr and sometimes stdout before speaking JSON-RPC."""
    assert mcp.install_server(_entry(server_script), allow_uncontained=True)["ok"] is True


def test_config_is_validated(cfg):
    assert not mcp.validate_entry({"id": "x", "transport": "stdio"})["ok"]
    assert not mcp.validate_entry({"id": "x", "transport": "http", "url": "ftp://x"})["ok"]
    assert mcp.validate_entry({"id": "x", "transport": "http",
                               "url": "https://example.com/mcp"})["ok"]


def test_doctor_reports_each_server(cfg, server_script):
    mcp.install_server(_entry(server_script), allow_uncontained=True)
    d = mcp.doctor(timeout=15)
    assert d["total"] == 1 and d["healthy"] == 1
    assert d["servers"][0]["tools"] == 2


def test_enable_disable_and_remove(cfg, server_script):
    mcp.install_server(_entry(server_script), allow_uncontained=True)
    assert mcp.set_enabled("demo", True)["ok"]
    assert mcp.get_server("demo")["enabled"] is True
    assert mcp.remove_server("demo")["ok"]
    assert mcp.get_server("demo") is None


def test_previous_config_is_backed_up(cfg, server_script):
    mcp.install_server(_entry(server_script, "one"), allow_uncontained=True)
    mcp.install_server(_entry(server_script, "two"), allow_uncontained=True)
    assert cfg.with_suffix(".json.bak").is_file()
    assert set(json.loads(cfg.read_text())["mcpServers"]) == {"one", "two"}


def test_the_network_caveat_matches_what_is_actually_enforced():
    """The text used to assert flatly that ELI could not stop a server reaching the
    internet. That is true with no sandbox and false on Linux with bubblewrap, so it
    is derived from the machine rather than asserted — a consent screen must not
    claim containment it is not applying, nor deny containment it is."""
    from eli.plugins import subprocess_sandbox
    caps = subprocess_sandbox.capabilities()

    text = mcp.network_caveat(allow_network=False)
    assert "own program" in text
    if caps["network_isolation"]:
        assert "cannot reach anything" in text
    else:
        assert "cannot stop it" in text

    assert "cannot see what it sends" in mcp.network_caveat(allow_network=True)


def test_a_server_without_the_network_capability_is_contained(cfg, server_script):
    """The gap netguard structurally cannot cover: a child process's own sockets."""
    from eli.plugins import subprocess_sandbox
    if not subprocess_sandbox.capabilities()["network_isolation"]:
        pytest.skip("no unprivileged sandbox on this platform")
    entry = _entry(server_script)
    entry["permissions"] = []
    plan = subprocess_sandbox.build_command(
        [sys.executable, str(server_script)], allow_network=False)
    assert plan["contained"] is True
    assert "network:isolated" in plan["applied"]


def test_a_server_that_declares_network_gets_it(server_script):
    from eli.plugins import subprocess_sandbox
    if not subprocess_sandbox.capabilities()["network_isolation"]:
        pytest.skip("no unprivileged sandbox on this platform")
    plan = subprocess_sandbox.build_command(
        [sys.executable, str(server_script)], allow_network=True)
    assert "network:isolated" not in plan["applied"]
    assert any("network" in n for n in plan["notes"])


def test_the_sandbox_module_imports_where_resource_does_not_exist(monkeypatch):
    """`resource` is Unix-only; a top-level import made every MCP launch fail on Windows."""
    import importlib.util
    import eli.plugins.subprocess_sandbox as real
    monkeypatch.setitem(sys.modules, "resource", None)
    spec = importlib.util.spec_from_file_location("_ss_without_resource", real.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert callable(mod.build_command) and callable(mod.capabilities)


def test_a_child_gets_no_session_addresses(monkeypatch):
    """The session bus, the ssh agent and the display were handed to every 'contained' child."""
    from eli.plugins import subprocess_sandbox
    env = {"PATH": "/usr/bin", "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/0/bus",
           "SSH_AUTH_SOCK": "/run/user/0/agent", "XDG_RUNTIME_DIR": "/run/user/0", "DISPLAY": ":0",
           "WAYLAND_DISPLAY": "wayland-0", "AWS_SHARED_CREDENTIALS_FILE": "/x", "MY_API_TOKEN": "t"}
    out = subprocess_sandbox.scrub_env(env)
    assert out == {"PATH": "/usr/bin"}


def test_the_session_sockets_are_masked_in_the_sandbox():
    from eli.plugins import subprocess_sandbox
    caps = subprocess_sandbox.capabilities()
    if not caps.get("bubblewrap"):
        pytest.skip("no bubblewrap on this machine")
    plan = subprocess_sandbox.build_command([sys.executable, "-c", "pass"], allow_network=False)
    argv = plan["argv"]
    masked = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "--tmpfs"]
    for d in ("/run/user", "/run/dbus"):
        if os.path.isdir(d):
            assert os.path.realpath(d) in masked, f"{d} is reachable inside the sandbox"


@pytest.fixture()
def uncontained_machine(monkeypatch):
    """This machine's sandbox, as it would be with nothing to contain a child (macOS without sandbox-exec,
    Windows, Linux without user namespaces)."""
    from eli.plugins import subprocess_sandbox
    real = subprocess_sandbox.build_command

    def nothing(argv, **kwargs):
        plan = real(argv, **kwargs)
        return {**plan, "argv": [str(a) for a in argv], "applied": [], "contained": False, "isolation": "none",
                "env": {}, "temp": None, "notes": ["nothing can contain a child process here"]}
    monkeypatch.setattr(subprocess_sandbox, "build_command", nothing)


def test_a_server_eli_cannot_contain_is_not_installed_without_its_own_yes(cfg, server_script, uncontained_machine):
    """On macOS and Windows a server ran with the user's whole account, after one warning in a log."""
    res = mcp.install_server(_entry(server_script), verify=True)
    assert res["ok"] is False and res["stage"] == "containment"
    assert "Allow without containment" in res["problems"][0]
    assert not cfg.exists() or "demo" not in json.loads(cfg.read_text())["mcpServers"]

    res = mcp.install_server(_entry(server_script), verify=True, allow_uncontained=True)
    assert res["ok"] is True, res
    saved = json.loads(cfg.read_text())["mcpServers"]["demo"]
    assert saved["uncontained"]["missing"] == ["filesystem", "network"]
    assert mcp.containment_needed("demo") == ""


def test_the_exception_goes_when_the_server_changes_or_is_taken_back(cfg, server_script, uncontained_machine):
    mcp.install_server(_entry(server_script), verify=True, allow_uncontained=True)
    data = json.loads(cfg.read_text())
    data["mcpServers"]["demo"]["args"].append("--something-else")
    cfg.write_text(json.dumps(data), encoding="utf-8")
    assert "cannot contain demo" in mcp.containment_needed("demo")
    assert mcp.allow_uncontained("demo")["needed"] is True and mcp.containment_needed("demo") == ""
    mcp.revoke_uncontained("demo")
    assert "cannot contain demo" in mcp.containment_needed("demo")


def test_the_live_client_is_held_to_the_same_rule(cfg, server_script, uncontained_machine):
    from eli.integrations.mcp import client
    mcp.install_server(_entry(server_script), verify=True, allow_uncontained=True)
    mcp.set_enabled("demo", True)
    mcp.revoke_uncontained("demo")
    client.shutdown_all()
    res = client.call_tool("demo.read_file", {})
    assert res["ok"] is False and "cannot contain demo" in res["error"]
    mcp.allow_uncontained("demo")
    client.shutdown_all()
    try:
        assert client.list_tools(refresh=True), "with the exception it starts"
    finally:
        client.shutdown_all()


def test_the_exception_is_recorded_with_the_other_authority_decisions(cfg, server_script, uncontained_machine):
    from eli.runtime import authority_gate, evidence_ledger
    mcp.install_server(_entry(server_script, sid="recorded"), verify=True, allow_uncontained=True)
    authority_gate.flush()
    rows = [r for r in evidence_ledger.recent_events(event_type="authority", action="RUN_MCP_SERVER_UNCONTAINED")
            if r["subject"] == "recorded"]
    assert rows and rows[0]["outcome"] == "allowed" and "filesystem and network" in rows[0]["content"]


HANGING_SERVER = textwrap.dedent('''
    import json, sys, time
    def send(o):
        sys.stdout.write(json.dumps(o) + "\\n"); sys.stdout.flush()
    mode = sys.argv[1]
    print("about to hang", file=sys.stderr, flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        m, i = msg.get("method"), msg.get("id")
        if mode == "silent":
            time.sleep(3600)
        if m == "initialize":
            send({"jsonrpc":"2.0","id":i,"result":{"protocolVersion":"2025-06-18","capabilities":{"tools":{}},
                  "serverInfo":{"name":"hang","version":"0"}}})
        elif m == "tools/list":
            send({"jsonrpc":"2.0","id":i,"result":{"tools":[{"name":"wait","description":"never answers"}]}})
        elif m == "tools/call":
            time.sleep(3600)
''')


@pytest.fixture()
def hanging(tmp_path):
    p = tmp_path / "hang.py"
    p.write_text(HANGING_SERVER, encoding="utf-8")
    return p


@pytest.fixture()
def to_start():
    """Seconds that are ample for a Python program to start on this machine as busy as it is now."""
    import subprocess
    import time
    began = time.monotonic()
    subprocess.run([sys.executable, "-c", "import json"], check=True)
    return 1.5 + 10 * (time.monotonic() - began)


def test_a_tool_call_that_never_answers_is_bounded_and_the_server_stopped(hanging, to_start, monkeypatch):
    """The reader blocked on readline(), so a server that went quiet held ELI past any timeout."""
    import time
    from eli.integrations.mcp import client
    monkeypatch.setattr(client, "_CALL_TIMEOUT_S", 1.0)
    sess = client.Session("hang", {"command": sys.executable, "args": [str(hanging), "calls"], "enabled": True,
                                   "uncontained": {}}, start_timeout=10 + to_start)
    monkeypatch.setattr(mcp, "containment_refusal", lambda *a: "")
    assert sess.start(), sess.error
    proc = sess.proc
    started = time.monotonic()
    res = sess.call("wait", {})
    assert time.monotonic() - started < 6 + to_start
    assert res["ok"] is False and "did not answer tools/call within 1s, so it was stopped" in res["error"]
    assert proc.wait(timeout=5) is not None and not sess.alive()


def test_a_server_that_never_answers_the_handshake_fails_in_time_and_says_what_it_printed(cfg, hanging, to_start, monkeypatch):
    """The probe also read the server's stderr to its end, which never came while it was still running."""
    import time
    monkeypatch.setattr(mcp, "containment_refusal", lambda *a: "")
    started = time.monotonic()
    res = mcp.probe({**_entry(hanging), "args": [str(hanging), "silent"]}, timeout=to_start)
    assert time.monotonic() - started < 8 + 2 * to_start
    assert res["ok"] is False and res["stage"] == "handshake"
    assert "did not answer initialize" in res["problems"][0] and "about to hang" in res["problems"][0]


def test_stopping_a_server_ends_what_it_started(tmp_path):
    """npx's node outlived TerminateProcess on npx: a server's whole tree goes (process group; job object on Windows)."""
    import subprocess
    import time
    from eli.plugins import subprocess_sandbox
    pid_file = tmp_path / "child.pid"
    script = tmp_path / "parent.py"
    script.write_text(textwrap.dedent(f'''
        import subprocess, sys, time
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
        open({str(pid_file)!r}, "w").write(str(child.pid))
        time.sleep(3600)
    '''), encoding="utf-8")
    proc = subprocess.Popen([sys.executable, str(script)], **(
        {"preexec_fn": __import__("os").setsid} if sys.platform != "win32" else {}))
    if sys.platform == "win32":
        proc.job = subprocess_sandbox.windows_job(proc)
        assert proc.job, "the job object could not be made"
    for _ in range(200):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        time.sleep(0.05)
    child = int(pid_file.read_text())
    psutil = pytest.importorskip("psutil")
    assert psutil.pid_exists(child)
    subprocess_sandbox.terminate_tree(proc)

    def ended() -> bool:
        try:
            return psutil.Process(child).status() == psutil.STATUS_ZOMBIE
        except psutil.NoSuchProcess:
            return True

    for _ in range(100):
        if ended():
            break
        time.sleep(0.05)
    assert ended()


def test_a_contained_child_cannot_read_home_write_outside_or_reach_the_network(tmp_path, monkeypatch):
    """What containment promises, tried by a real child wherever this machine contains fully (bubblewrap
    on Linux, Seatbelt on macOS)."""
    import subprocess
    from eli.plugins import subprocess_sandbox
    home = tmp_path / "home"
    home.mkdir()
    (home / "secret.txt").write_text("s3cret", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    plan = subprocess_sandbox.build_command([sys.executable, "-c", "pass"])
    if plan["isolation"] != "full":
        pytest.skip("this machine cannot contain a child fully")
    out = tmp_path / "out"
    out.mkdir()
    probe = textwrap.dedent(f'''
        import socket, sys
        res = []
        try:
            if "s3cret" in open({str(home / "secret.txt")!r}).read():
                res.append("read-home")
        except OSError:
            pass
        try:
            open({str(tmp_path / "outside.txt")!r}, "w").write("x")   # judged on the real disk below
        except OSError:
            pass
        open({str(out / "inside.txt")!r}, "w").write("x")
        try:
            s = socket.socket(); s.settimeout(3); s.connect(("1.1.1.1", 80)); res.append("network")
        except OSError:
            pass
        print(",".join(res) or "contained")
    ''')
    proc = subprocess_sandbox.popen([sys.executable, "-c", probe], write_paths=[str(out)],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    stdout, stderr = proc.communicate(timeout=60)
    assert stdout.strip() == "contained", (stdout, stderr[-400:])
    assert (out / "inside.txt").exists() and not (tmp_path / "outside.txt").exists()


@pytest.mark.parametrize("through_a_link", [False, True])
def test_a_contained_child_starts_from_an_environment_inside_the_users_folder(tmp_path, monkeypatch, request, through_a_link):
    """On a Mac an ELI installed from source keeps its Python in the user's folder, which the sandbox hides: only that
    Python's own folder was given back, Python looks up each folder on the way to itself, and no code ever ran. On
    Fedora's image-based systems /home is a link to /var/home: nothing of the user's folder was given back at all."""
    import shutil
    import subprocess
    import tempfile
    import venv
    from pathlib import Path
    from eli.plugins import subprocess_sandbox
    home = tmp_path / "home"
    (home / "private").mkdir(parents=True)
    env = home / ".local" / "opt" / "eli" / "venv"
    venv.create(env, symlinks=True)
    if through_a_link:
        if not os.path.isdir("/var/tmp"):
            pytest.skip("no folder here for a link the sandbox leaves in view")
        place = Path(tempfile.mkdtemp(dir="/var/tmp"))  # /tmp and /run/user are hidden from the child, /home is not
        request.addfinalizer(lambda: shutil.rmtree(place, ignore_errors=True))
        (place / "home").symlink_to(home, target_is_directory=True)
        home = place / "home"
        env = home / ".local" / "opt" / "eli" / "venv"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(sys, "prefix", str(env))
    python = str(env / "bin" / "python")
    if not os.path.exists(python) or subprocess_sandbox.build_command([python])["isolation"] != "full":
        pytest.skip("this machine cannot contain a child fully")
    ask = ("import os, sys; assert sys.prefix != sys.base_prefix\n"
           "open(os.path.expanduser('~/given/note.txt'), 'w').write('kept')\n"
           "try: print('sees', os.listdir(os.path.expanduser('~/private')) and 'in')\n"
           "except OSError: print('started')")
    (home / "private" / "letter.txt").write_text("x", encoding="utf-8")
    (home / "given").mkdir()
    proc = subprocess_sandbox.popen([python, "-c", ask], write_paths=[str(home / "given")], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = proc.communicate(timeout=60)
    assert out.strip() == "started" and not err.strip(), (out, err[-600:])
    assert (home / "given" / "note.txt").read_text(encoding="utf-8") == "kept"


@pytest.mark.skipif(os.name == "nt", reason="a Mac app's folders")
def test_a_mac_app_kept_in_the_home_folder_may_read_all_of_itself(tmp_path, monkeypatch):
    """Its Python files are in Contents/Resources, beside the program's own folder: code run by the app did not start."""
    from eli.plugins import subprocess_sandbox
    monkeypatch.setenv("HOME", str(tmp_path))
    program = tmp_path / "Applications" / "Some.app" / "Contents" / "MacOS" / "some"
    program.parent.mkdir(parents=True)
    program.write_text("#!/bin/sh\n", encoding="utf-8")
    program.chmod(0o755)
    rules = subprocess_sandbox._seatbelt_profile([str(program), "_python"], False, [], [], str(tmp_path / "t")).splitlines()
    sb = subprocess_sandbox._sbpl
    assert f"(allow file-read* (subpath {sb(os.path.realpath(program.parents[1]))}))" in rules
    assert f"(allow file-read* (subpath {sb(os.path.realpath(program.parents[3]))}))" not in rules


def test_the_way_to_a_programs_folder_is_seen_but_not_read(tmp_path, monkeypatch):
    from eli.plugins import subprocess_sandbox
    monkeypatch.setenv("HOME", str(tmp_path))
    own = tmp_path / ".local" / "opt" / "eli"
    own.mkdir(parents=True)
    rules = subprocess_sandbox._seatbelt_profile(["python"], False, [str(own)], [], str(tmp_path / "t")).splitlines()
    home, sb = os.path.realpath(tmp_path), subprocess_sandbox._sbpl
    for folder in (home, os.path.join(home, ".local"), os.path.join(home, ".local", "opt")):
        assert f"(allow file-read-metadata (literal {sb(folder)}))" in rules
        assert f"(allow file-read* (subpath {sb(folder)}))" not in rules
