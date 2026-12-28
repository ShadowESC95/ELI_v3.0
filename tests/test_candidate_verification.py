"""A candidate repair is tried on a copy of the tree and compared with the untouched tree; only a verified fix can be adopted."""
import sqlite3
import time
import textwrap

import pytest

import eli.runtime.self_improvement as si


@pytest.fixture()
def project(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    (root / "eli").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "eli" / "__init__.py").write_text("")
    (root / "eli" / "calc.py").write_text("def add(a, b):\n    return a - b\n\n\ndef neg(a):\n    return -a\n")
    (root / "tests" / "test_calc.py").write_text(textwrap.dedent("""
        from eli.calc import add, neg
        def test_add():
            assert add(2, 3) == 5
        def test_neg():
            assert neg(2) == -2
    """))
    (root / "pytest.ini").write_text("[pytest]\n")
    monkeypatch.setattr(si, "_patch_root", lambda: root)
    monkeypatch.setattr(si, "_smoke_import_module", lambda dotted, timeout=30.0: (True, "ok"))
    monkeypatch.setattr(si, "_dotted_module_for_path", lambda p: "eli.calc")
    return root


def _engine(tmp_path):
    e = si.SelfImprovementEngine.__new__(si.SelfImprovementEngine)
    db = tmp_path / "agent.sqlite3"
    e.memory = type("M", (), {"_get_connection": lambda s: sqlite3.connect(db)})()
    e.log_improvement = lambda *a, **k: None
    return e


def test_a_fix_is_verified_without_touching_the_real_tree(project, tmp_path):
    res = _engine(tmp_path).verify_in_workspace({"file": "eli/calc.py", "old": "a - b", "new": "a + b"})
    assert res["verdict"] == "fixed" and "tests/test_calc.py::test_add" in res["baseline"]["failed"] and res["candidate"]["failed"] == []
    assert not list((project / "artifacts" / "self_improve").iterdir())


def test_a_change_that_breaks_something_that_passed_is_a_regression(project, tmp_path):
    res = _engine(tmp_path).verify_in_workspace({"file": "eli/calc.py", "old": "return -a", "new": "return a"})
    assert res["verdict"] == "regression" and "tests/test_calc.py::test_neg" in res["candidate"]["failed"]


def test_no_matching_tests_is_inconclusive_not_a_pass(project, tmp_path):
    (project / "tests" / "test_calc.py").write_text("def test_other():\n    assert True\n")
    res = _engine(tmp_path).verify_in_workspace({"file": "eli/calc.py", "old": "a - b", "new": "a + b"}, tests=["tests/", "-k", "nothing_matches"])
    assert res["verdict"] == "inconclusive"


def test_a_candidate_cannot_change_the_tests_or_the_evaluator(project, tmp_path):
    for target in ("tests/test_calc.py", "tools/eval/memory_bench.py", "eli/runtime/lessons.py"):
        (project / target).parent.mkdir(parents=True, exist_ok=True)
        (project / target).write_text("x = 1\n")
        res = _engine(tmp_path).verify_in_workspace({"file": target, "old": "x = 1", "new": "x = 2"})
        assert res["verdict"] == "rejected" and "protected" in res["reason"]


def test_a_text_that_is_not_in_the_file_or_does_not_parse_is_rejected(project, tmp_path):
    e = _engine(tmp_path)
    assert e.verify_in_workspace({"file": "eli/calc.py", "old": "no such text", "new": "x"})["verdict"] == "rejected"
    assert e.verify_in_workspace({"file": "eli/calc.py", "old": "a - b", "new": "a +"})["verdict"] == "rejected"


def test_the_archive_keeps_every_candidate_and_only_a_verified_fix_is_adopted(project, tmp_path):
    e = _engine(tmp_path)
    bad = e.propose_candidate({"file": "eli/calc.py", "old": "return -a", "new": "return a", "description": "bad idea"}, hypothesis="neg is wrong")
    good = e.propose_candidate({"file": "eli/calc.py", "old": "a - b", "new": "a + b", "description": "fix add"}, hypothesis="add subtracts")
    assert (bad["status"], good["status"]) == ("rejected", "verified")
    assert e.adopt_candidate(bad["candidate_id"])["applied"] is False
    res = e.adopt_candidate(good["candidate_id"])
    assert res["applied"] and "a + b" in (project / "eli" / "calc.py").read_text()
    conn = e.memory._get_connection()
    archive = {r[0]: dict(zip(("status", "verdict", "hypothesis"), r[1:]))
               for r in conn.execute("SELECT id, status, verdict, hypothesis FROM code_patches").fetchall()}
    conn.close()
    assert archive[good["candidate_id"]]["status"] == "probationary" and archive[bad["candidate_id"]]["verdict"] == "regression"
    assert archive[good["candidate_id"]]["hypothesis"] == "add subtracts"


def test_a_failure_capsule_carries_what_is_needed_to_look_again():
    cap = si.failure_capsule("GPU_STATUS", {"question": "temp"}, {"ok": False, "error": "nvidia-smi not found"}, request_id="req-1")
    assert cap["action"] == "GPU_STATUS" and cap["args"] == {"question": "temp"} and "nvidia-smi" in cap["error"]
    assert cap["classification"] and cap["python"] and cap["request_id"] == "req-1"
    cmd = si.capsule_reproducer(cap)
    assert cmd and cmd[0] and "GPU_STATUS" in cmd[-1]
    assert si.capsule_reproducer({"action": "SHELL_EXEC", "args": {"cmd": "rm -rf /"}}) is None


def test_the_autonomous_path_applies_only_a_demonstrated_fix(project, tmp_path, monkeypatch):
    e = _engine(tmp_path)
    unproven = e.apply_autonomously({"file": "eli/calc.py", "old": "def neg(a):\n    return -a", "new": "def neg(a):\n    return -a  # tidy", "description": "cosmetic"})
    assert unproven["applied"] is False and unproven["verdict"] == "unchanged" and "tidy" not in (project / "eli" / "calc.py").read_text()
    proven = e.apply_autonomously({"file": "eli/calc.py", "old": "a - b", "new": "a + b", "description": "fix add"})
    assert proven["applied"] and "a + b" in (project / "eli" / "calc.py").read_text()


def test_the_unproven_switch_restores_the_old_behaviour(project, tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_SELFPATCH_UNPROVEN", "1")
    monkeypatch.setattr(si, "_run_targeted_tests", lambda path, timeout=120.0: (False, True, "no matching tests"))
    e = _engine(tmp_path)
    assert e.apply_autonomously({"file": "eli/calc.py", "old": "return -a", "new": "return -a  # x", "description": "d"})["applied"]


def test_failures_are_read_when_the_shell_forces_colour(tmp_path, monkeypatch):
    """FORCE_COLOR in the user's shell put colour codes inside every "FAILED tests/..." line, the
    parse found none, and a candidate that broke a test read as "unchanged"."""
    import sys
    monkeypatch.setenv("FORCE_COLOR", "3")
    shows = ("import os, sys; print('colour' if os.environ.get('FORCE_COLOR') else 'plain'); "
             "print('\\x1b[31mFAILED\\x1b[0m tests/a.py::\\x1b[1mt\\x1b[0m - x'); sys.exit(1)")
    res = si._run_cmd([sys.executable, "-c", shows], tmp_path, 30)
    assert res["failed"] == ["tests/a.py::t"]
    assert "plain" in res["tail"] and "\x1b" not in res["tail"]


@pytest.fixture()
def ledger(tmp_path, monkeypatch):
    from eli.runtime import action_outcomes, evidence_ledger
    monkeypatch.setattr(evidence_ledger, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    action_outcomes.forget()
    yield evidence_ledger
    action_outcomes.forget()


def _on_probation(e, tmp_path, *, failed_action=""):
    if failed_action:
        conn = e.memory._get_connection()
        si._ensure_failure_tables(conn)
        fid = conn.execute("INSERT INTO failures (user_input, context) VALUES ('add it up', ?)",
                           ('{"action": "%s"}' % failed_action,)).lastrowid
        conn.commit()
        conn.close()
    patch = {"file": "eli/calc.py", "old": "a - b", "new": "a + b", "description": "fix add", **({"failure_id": fid} if failed_action else {})}
    pid = e.propose_candidate(patch, hypothesis="add subtracts")["candidate_id"]
    assert e.adopt_candidate(pid)["applied"]
    started = time.time() - 86400.0
    conn = sqlite3.connect(tmp_path / "agent.sqlite3")
    conn.execute("UPDATE code_patches SET probation_started = ? WHERE id = ?", (started, pid))
    conn.commit()
    conn.close()
    return pid, started


def _ran(ledger, action, ok, ts):
    ledger.record_event("executor_action", source="executor.post_dispatch", action=action, content="done",
                        payload={"args": {}, "result": {"ok": ok}}, outcome="ok" if ok else "failed", timestamp=ts)


def _status(tmp_path, pid):
    return sqlite3.connect(tmp_path / "agent.sqlite3").execute("SELECT status FROM code_patches WHERE id = ?", (pid,)).fetchone()[0]


def test_a_patch_whose_actions_do_worse_after_it_is_undone_and_a_later_edit_kept(project, tmp_path, ledger):
    e = _engine(tmp_path)
    pid, started = _on_probation(e, tmp_path, failed_action="SUM")
    assert _status(tmp_path, pid) == "probationary"
    assert e.apply_code_patch({"file": "eli/calc.py", "old": "return -a", "new": "return 0 - a", "description": "later"}, verify=False)["applied"]
    for i in range(8):
        _ran(ledger, "SUM", True, started - 3600.0 * (i + 1))
        _ran(ledger, "SUM", False, started + 3600.0 * (i + 1))
        _ran(ledger, "OTHER", True, started + 3600.0 * (i + 1))
    e._check_probationary_patches()
    assert _status(tmp_path, pid) == "rolled_back"
    text = (project / "eli" / "calc.py").read_text()
    assert "a - b" in text and "0 - a" in text


def test_a_patch_shown_no_worse_is_adopted_and_one_not_yet_shown_either_way_stays_on_probation(project, tmp_path, ledger):
    e = _engine(tmp_path)
    pid, started = _on_probation(e, tmp_path)
    for i in range(3):
        _ran(ledger, "SUM", True, started - 3600.0 * (i + 1))
        _ran(ledger, "SUM", True, started + 3600.0 * (i + 1))
    e._check_probationary_patches()
    assert _status(tmp_path, pid) == "probationary", "three runs a side settle nothing, however long it has been"
    for i in range(3, 30):
        _ran(ledger, "SUM", True, started - 3600.0 * (i + 1))
        _ran(ledger, "SUM", True, started + 1800.0 * (i + 1))
    from eli.runtime import action_outcomes
    action_outcomes.forget()
    e._check_probationary_patches()
    assert _status(tmp_path, pid) == "adopted"
    assert "a + b" in (project / "eli" / "calc.py").read_text()
