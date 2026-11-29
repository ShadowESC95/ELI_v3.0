"""Executor pure helpers — result normalisation, the fail-closed shell gate, and
the code-hygiene scanners.

These are the safely-testable, side-effect-free parts of the (very large) executor:
the response-shape contract the GUI/voice rely on, the security allowlist that must
never fail OPEN, and the scanners that catch merge markers / hardcoded user paths
(redistributable hygiene). The side-effecting action handlers (OPEN_APP, SHELL_EXEC,
…) are deliberately NOT exercised here — running them in a test could actually drive
the machine. Runs in the normal suite (no model, no subprocess side effects except a
whitelisted `echo`).
"""
from __future__ import annotations

import hashlib

import pytest

import eli.execution.executor_enhanced as ex

import eli.execution.effectors._base as gate


# --------------------------------------------------------------------------- #
# _normalize_result — the GUI/voice response-shape contract
# --------------------------------------------------------------------------- #
def test_normalize_non_dict_becomes_error_dict():
    r = ex._normalize_result("just a string")
    assert r["ok"] is False and r["error"] == "handler_returned_non_dict"
    assert r["content"] == "just a string" and r["response"] == "just a string"


def test_normalize_none():
    r = ex._normalize_result(None)
    assert r["ok"] is False and r["content"] == "" and r["response"] == ""


def test_normalize_mirrors_response_into_content():
    r = ex._normalize_result({"response": "hi"})
    assert r["content"] == "hi" and r["response"] == "hi"
    assert r["ok"] is False  # missing ok defaults to False


def test_normalize_mirrors_content_into_response():
    r = ex._normalize_result({"ok": True, "content": "yo"})
    assert r["response"] == "yo" and r["ok"] is True


def test_normalize_content_fallback_to_error():
    r = ex._normalize_result({"ok": False, "error": "boom"})
    assert r["content"] == "boom" and isinstance(r["response"], str)


# --------------------------------------------------------------------------- #
# _strip_ollama_artifacts
# --------------------------------------------------------------------------- #
def test_strip_artifacts():
    assert ex._strip_ollama_artifacts("hello<|end|>") == "hello"
    assert ex._strip_ollama_artifacts("  spaced   ") == "spaced"
    assert ex._strip_ollama_artifacts(None) == ""


# --------------------------------------------------------------------------- #
# _sha256_file
# --------------------------------------------------------------------------- #
def test_sha256_file_matches_hashlib(tmp_path):
    p = tmp_path / "f.bin"
    data = b"the quick brown fox" * 1000
    p.write_bytes(data)
    assert ex._sha256_file(p) == hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
# _shell_command_allowed_fallback — MUST fail closed (security)
# --------------------------------------------------------------------------- #
@pytest.fixture
def no_full_control(monkeypatch):
    monkeypatch.setattr(gate, "_full_control", lambda: False)


def test_shell_gate_fails_closed_by_default(no_full_control, monkeypatch):
    monkeypatch.delenv("ELI_ALLOWED_CMDS", raising=False)
    # No Full Control, no allowlist → NOTHING runs.
    assert gate._shell_command_allowed_fallback("ls") is False
    assert gate._shell_command_allowed_fallback("rm") is False


def test_shell_gate_honours_allowlist(no_full_control, monkeypatch):
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo ls")
    assert gate._shell_command_allowed_fallback("echo") is True
    assert gate._shell_command_allowed_fallback("ls") is True
    assert gate._shell_command_allowed_fallback("rm") is False  # not on the list


def test_shell_gate_wildcard(no_full_control, monkeypatch):
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "*")
    assert gate._shell_command_allowed_fallback("anything") is True


def test_shell_gate_full_control_bypasses(monkeypatch):
    monkeypatch.setattr(gate, "_full_control", lambda: True)
    monkeypatch.delenv("ELI_ALLOWED_CMDS", raising=False)
    assert gate._shell_command_allowed_fallback("rm") is True


# --------------------------------------------------------------------------- #
# _run — the gate blocks a disallowed command BEFORE it executes
# --------------------------------------------------------------------------- #
def test_run_blocks_disallowed_command(no_full_control, monkeypatch):
    monkeypatch.setattr(gate, "_get_security_manager", lambda: None)  # force fallback gate
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo")
    # 'rm' is not allowlisted → blocked, and crucially never executed.
    r = gate._run(["rm", "-rf", "/tmp/should-not-happen"])
    assert r["ok"] is False and "blocked by security policy" in r["stderr"]


def test_run_executes_allowlisted_command(no_full_control, monkeypatch):
    monkeypatch.setattr(gate, "_get_security_manager", lambda: None)
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo")
    r = gate._run(["echo", "hello-from-test"])
    assert r["ok"] is True and "hello-from-test" in r["stdout"]


# --------------------------------------------------------------------------- #
# Code-hygiene scanners (redistributable / merge safety)
# --------------------------------------------------------------------------- #
def test_scan_merge_markers_detects_conflicts():
    lines = ["ok line", "<<<<<<< HEAD", "mine", "=======", "theirs", ">>>>>>> branch"]
    issues = ex._scan_merge_markers(lines)
    assert len(issues) == 3
    assert all(i["type"] == "merge_marker" for i in issues)


def test_scan_merge_markers_clean_file():
    assert ex._scan_merge_markers(["def f():", "    return 1"]) == []


def test_scan_user_paths_flags_hardcoded_home():
    issues = ex._scan_user_specific_paths(['CONFIG = "/home/someone/secret/config.json"'])
    assert len(issues) == 1 and issues[0]["type"] == "hardcoded_user_path"


def test_scan_user_paths_skips_comments_and_clean():
    lines = ["# see /home/docs/readme", 'x = data_dir() / "config"']
    assert ex._scan_user_specific_paths(lines) == []


def test_scan_top_level_symbols_flags_syntax_error(tmp_path):
    from pathlib import Path
    issues = ex._scan_top_level_symbols(Path("bad.py"), "def broken(:\n  pass")
    assert any(i["type"] == "syntax_error" for i in issues)


def test_a_path_in_a_docstring_is_an_example_not_a_hardcoded_path(tmp_path):
    """RUNTIME_AUDIT reported "cannot open '/home/x/b.pdf'" and "Not a PDF: /home/x", both examples in
    docstrings, as hard-coded user paths, and ELI told its owner they were critical defects."""
    src = ('def f():\n'
           '    """Paths are taken out: "cannot open \'/tmp/a.txt\'" and\n'
           '    "cannot open \'/home/x/b.pdf\'" are one fault."""\n'
           '    return 1\n'
           'CONFIG = "/home/someone/secret/config.json"\n')
    path = tmp_path / "m.py"
    path.write_text(src)
    issues = ex._audit_python_file(path)["issues"]
    assert [(i["type"], i["line"]) for i in issues] == [("hardcoded_user_path", 5)]


def test_a_name_wrapped_in_its_own_value_is_not_defined_twice():
    """`execute = _eli_install_recording(execute)` wraps the one `execute`, as a decorator would."""
    from pathlib import Path
    src = ("def execute(a):\n    return a\n\n\ndef wrap(fn):\n    return fn\n\n\n"
           "execute = wrap(execute)\nexecute_action = execute\nexecute = 3\n")
    issues = ex._scan_top_level_symbols(Path("m.py"), src)
    assert [(i["type"], i["line"]) for i in issues] == [("duplicate_top_level_symbol", 11)]


def test_elis_own_core_files_audit_clean():
    """What the audit reports of ELI's source is read out to the owner as a defect: none may be an example."""
    found = [(e["path"], e["issues"]) for e in ex._runtime_audit_entries() if e["issues"]]
    assert found == []


def test_the_live_audit_reads_markers_and_examples_as_the_executor_does(tmp_path, monkeypatch):
    """The live audit counted every "# =======" banner as a merge conflict and docstring paths as defects."""
    from eli.runtime import live_introspection as li
    engine = tmp_path / "eli" / "kernel" / "engine.py"
    engine.parent.mkdir(parents=True)
    engine.write_text('# ============================================================\n'
                      'def f():\n    """Like \'/home/x/b.pdf\'."""\n    return 1\n')
    monkeypatch.setattr(li, "_root", lambda: tmp_path)
    entries = (li.build_report("RUNTIME_AUDIT").get("report") or {}).get("entries") or []
    mine = [e for e in entries if e["path"] == "eli/kernel/engine.py"]
    assert mine and mine[0]["issues"] == [] and mine[0]["status"] == "PASS"


def test_the_command_allowlist_is_read_as_it_is_now(no_full_control, monkeypatch):
    """The SecurityManager kept for effectors read ELI_ALLOWED_CMDS once: a command allowed later
    stayed blocked, and one taken off the list stayed allowed."""
    monkeypatch.setattr(gate, "_security_manager", None)
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo")
    assert gate._get_security_manager().is_command_allowed("printf") is False
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo,printf")
    assert gate._get_security_manager().is_command_allowed("printf") is True
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo")
    assert gate._get_security_manager().is_command_allowed("printf") is False


def test_the_executors_own_commands_are_held_to_the_allowlist_as_it_is_now(no_full_control, monkeypatch):
    """The executor kept a second SecurityManager that read ELI_ALLOWED_CMDS once, so a command the
    owner allowed later stayed blocked for the executor's own runs (and one taken off stayed
    allowed). It uses the one gate in effectors._base."""
    monkeypatch.setattr(gate, "_security_manager", None)
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo")
    assert ex._get_security_manager().is_command_allowed("printf") is False
    monkeypatch.setenv("ELI_ALLOWED_CMDS", "echo,printf")
    assert ex._get_security_manager().is_command_allowed("printf") is True
    assert ex._run(["printf", "allowed-now"])["stdout"] == "allowed-now"
