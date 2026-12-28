"""SELF_IMPROVE routed through the coding agent (decompose→solve→verify, propose-only)."""
from __future__ import annotations

import json
from unittest.mock import patch, MagicMock

import pytest

import eli.runtime.self_improvement as SI


@pytest.fixture(autouse=True)
def _jobs(monkeypatch):
    """Background submissions are recorded, not run: a real job would reach the coding agent
    after the test's patches are gone."""
    from eli.runtime import background_tasks
    submitted = []

    class _Queue:
        def submit(self, name, fn, *args, **kwargs):
            submitted.append(name)
            return len(submitted)

    monkeypatch.setattr(background_tasks, "get_background_tasks", lambda: _Queue())
    return submitted


def _fake_cr(solved=True, score=0.97):
    return MagicMock(solved=solved, score=score, plan={"approach": "targeted patch"},
                     message="solved", code="def f():\n    return 1\n", patch=None)


@pytest.fixture
def contained(monkeypatch):
    """Self-repair only runs model-written code where it can be contained; most tests are about
    what happens when it can."""
    import eli.coding.sandbox as SB
    monkeypatch.setattr(SB, "containment", lambda: {"contained": True, "notes": []}, raising=False)


@pytest.fixture
def fresh_engine(tmp_path):
    """An engine on its own agent database: self-repair steps are checkpointed there, so a step one
    test finished would be resumed, not run, in the next."""
    from eli.memory import Memory
    return SI.SelfImprovementEngine(memory=Memory(db_path=str(tmp_path / "agent.sqlite3"), db_type="agent"))


def _tb(rel, line=3, exc="KeyError: 'k'"):
    from eli.core.paths import source_root
    return (f'Traceback (most recent call last):\n  File "{source_root()}/{rel}", line {line}, in f\n'
            f"    x = d['k']\n{exc}")


def test_only_failures_with_a_traceback_into_eli_become_repair_steps_and_never_the_persons_words(fresh_engine):
    """The proactive loop ran the coding agent on the person's own complaints: note_turn_anomalies logs each one with
    the sentence as user_input, and the agent was told to 'fix the bug' in it. Only a failure with a traceback into
    ELI's source is a step, and its task is built from the action, its arguments and the error, never the person's
    words. Real failures, in the engine's own store."""
    eng = fresh_engine
    said = "you useless thing, that search was rubbish"
    eng.log_failure(said, error="anomaly (rejected): the person rejected the reply", context={"action": "WEB_SEARCH"})
    eng.log_failure(said, error="Low confidence", context={"intent": {"action": "CHAT"}})
    eng.log_failure(said, error="background job failed: boom")
    eng.log_failure(said, error=_tb("eli/core/dag.py"), context={"action": "SOME_ACTION", "args": {"n": 1}})
    eng.log_failure("do y", error=_tb("eli/coding/budget.py", exc="TypeError: bad"))
    picked = eng._repairable_failures(3)
    assert sorted(ev["file"] for _f, ev in picked) == ["eli/coding/budget.py", "eli/core/dag.py"]
    failure, ev = next(p for p in picked if p[1]["file"] == "eli/core/dag.py")
    task = eng._build_fix_task(failure, ev)
    assert said not in task and "rubbish" not in task
    assert "SOME_ACTION" in task and "KeyError" in task


@pytest.mark.parametrize("caught", [False, True])
def test_an_action_that_crashes_is_a_repair_step_at_the_line_that_crashed(caught):
    """The crash was recorded by its message alone ("too many values to unpack"), so no fault in an action was ever a
    repair step; the tests above write the traceback themselves. A real crash in ELI's code, through execute()."""
    from eli.execution import executor_enhanced as EX
    from eli.execution.effectors import registry
    from eli.runtime.evidence_ledger import recent_events
    name = f"A_TEST_ONLY_CRASH_{caught}".upper()

    def handler(a, args):
        try:
            return {"ok": True, "content": EX._format_cognition_status(None)}
        except Exception as e:
            if not caught:
                raise
            return registry.raised(a, e, "I couldn't read that.")

    registry.register(name, handler, offered=False)
    try:
        result = EX.execute(name, {"n": 1})
    finally:
        registry._HANDLERS.pop(name), registry._DECLARED.pop(name)
        registry._VERSION[0] += 1
    assert not result["ok"] and "traceback" not in result and "File " not in str(result)
    assert not any('File "' in str(e) for e in recent_events(limit=5))
    (failure, ev), = [(f, ev) for f, ev in SI.get_self_improvement()._repairable_failures(50) if ev["action"] == name]
    assert "NoneType" in failure["error"] and "Traceback" not in failure["error"], "the message people see stays short"
    assert ev["file"] == "eli/execution/executor_enhanced.py" and ev["args"] == {"n": 1}
    assert "report.get(" in (EX.Path(EX.__file__).read_text(encoding="utf-8").splitlines()[ev["line"] - 1])


def test_with_no_model_loaded_self_repair_proposes_nothing_and_keeps_no_step_finished(fresh_engine):
    """Every step ran with nothing behind it and was kept as finished, so a later run with a model skipped it."""
    eng = fresh_engine
    eng.log_failure("do x", error=_tb("eli/core/dag.py"))
    (failure, ev), = eng._repairable_failures(1)
    r = eng.propose_via_agent(max_items=1)
    assert r["ok"] and r["proposals"] == [] and r["reason"]
    assert eng._finished_step(eng._step_key(failure, ev)) is None


def test_a_finished_repair_step_is_kept_and_a_recurring_failure_is_a_new_step(fresh_engine):
    """Each failure is one step; a finished step is checkpointed, so a job a restart cut off redoes only what had not
    finished, and the same failure recurring is a new step. The engine's own checkpoints."""
    eng = fresh_engine
    eng.log_failure("do x", error=_tb("eli/core/dag.py"))
    eng.log_failure("do y", error=_tb("eli/coding/budget.py", exc="TypeError: bad"))
    steps = {ev["file"]: (f, ev) for f, ev in eng._repairable_failures(2)}
    done, waiting = steps["eli/core/dag.py"], steps["eli/coding/budget.py"]
    eng._finish_step(eng._step_key(*done), {"file": "eli/core/dag.py", "verified": True})
    assert eng._finished_step(eng._step_key(*done)) == {"file": "eli/core/dag.py", "verified": True}
    assert eng._finished_step(eng._step_key(*waiting)) is None
    eng.log_failure("do x", error=_tb("eli/core/dag.py"))
    again = next(f for f, ev in eng._repairable_failures(2) if ev["file"] == "eli/core/dag.py")
    assert again["occurrence_count"] > done[0]["occurrence_count"]
    assert eng._finished_step(eng._step_key(again, done[1])) is None


def test_background_work_marks_its_calls_and_gives_the_thread_its_mark_back():
    """A self-repair step run on its caller's thread left it marked background, and the same turn's later calls were
    capped, deferred or preempted; the broker's idle work run inside other background work cleared the mark."""
    from eli.cognition.gguf_inference import as_background, is_background_inference, set_background_inference
    from eli.cognition.inference_broker import _run_in_background
    set_background_inference(False)
    seen = []
    _run_in_background(lambda: seen.append(is_background_inference()))
    with as_background():
        seen.append(is_background_inference())
    assert seen == [True, True] and is_background_inference() is False
    set_background_inference(True)
    try:
        _run_in_background(lambda: None)
        assert is_background_inference() is True
    finally:
        set_background_inference(False)


def test_a_whole_file_fix_is_kept_for_approval_with_its_failure_and_the_file_is_untouched(fresh_engine, workspace):
    """The 'propose-only' loop wrote the agent's code into the failing file. A failure in a file small enough is
    asked for whole, and the fix is recorded, unchecked, with the failure it was made for; the file stays as it
    was until a yes."""
    from pathlib import Path
    from eli.coding.patches import propose_file_patch
    from eli.core.paths import source_root
    target = workspace / "calc.py"
    target.write_text("def add(a, b):\n    d = {}\n    return d['k']\n", encoding="utf-8")
    rel = target.relative_to(Path(source_root())).as_posix()
    before = target.read_text()
    eng = fresh_engine
    eng.log_failure("add two numbers", error=_tb(rel))
    (failure, ev), = eng._repairable_failures(1)
    assert ev["file"] == rel and ev.get("whole_file"), "the agent is asked for the whole file back"
    patch = propose_file_patch(SI._patch_root() / ev["file"], "def add(a, b):\n    return a + b\n")
    cid = eng.record_candidate({"file": patch["file"], "old": patch["old"], "new": patch["new"],
                                "description": "fix add", "failure_id": failure["id"]})
    assert target.read_text() == before and not list(workspace.glob("*.eli_bak*"))
    conn = eng.memory._get_connection()
    try:
        kept = conn.execute("SELECT failure_id FROM code_patches WHERE id = ?", (cid,)).fetchone()[0]
    finally:
        conn.close()
    assert kept == failure["id"], "the candidate names the failure it was made for"
    assert {c["id"]: c for c in eng.candidate_archive(limit=200)}.get(cid) is None, "no verdict until checked"


def test_nothing_runs_where_model_written_code_cannot_be_contained(monkeypatch):
    import eli.coding.sandbox as SB
    monkeypatch.setattr(SB, "containment", lambda: {"contained": False, "notes": ["no sandbox here"]},
                        raising=False)
    eng = SI.get_self_improvement()
    with patch.object(eng, "analyze_failures", return_value=[{"error": _tb("eli/core/dag.py")}]):
        with patch("eli.coding.agent.CodeAgent.solve", side_effect=AssertionError("must not run")):
            r = eng.propose_via_agent()
    assert r["ok"] and r["proposals"] == [] and "contained" in r["reason"]


def test_propose_via_agent_no_failures():
    eng = SI.get_self_improvement()
    with patch.object(eng, "analyze_failures", return_value=[]):
        r = eng.propose_via_agent()
    assert r["ok"] and r["proposals"] == [] and "no recent failure" in r.get("reason", "")


def test_build_fix_task_inlines_named_file():
    eng = SI.get_self_improvement()
    task = eng._build_fix_task({"error": 'File "eli/core/dag.py", line 1\nBoom', "user_input": "x"})
    assert "Fix the bug" in task and "eli/core/dag.py" in task
    assert "User input" not in task


def test_the_default_self_improve_never_starts_the_coding_agent():
    """'self improve' (mode analyze) ran analyze_and_improve(repair=True) inline: the coding agent,
    up to its 600 s budget, on the chat turn's thread."""
    from eli.execution.executor_enhanced import execute
    eng = SI.get_self_improvement()
    import uuid
    fails = [{"error": f"boom-{uuid.uuid4().hex[:8]}", "user_input": "do x"}]
    with patch.object(eng, "analyze_failures", return_value=fails):
        with patch.object(eng, "propose_via_agent", return_value={"ok": True, "proposals": []}) as spy:
            with patch("eli.cognition.gguf_inference.is_loaded", return_value=True):
                r = execute("SELF_IMPROVE", {})
    assert r["ok"], r
    assert not spy.called, "the coding agent must not run for analyze"


def test_self_improve_action_propose_mode_runs_inline_when_asked():
    from eli.execution.executor_enhanced import execute
    fails = [{"error": "boom", "user_input": "do x"}]
    eng = SI.get_self_improvement()
    with patch.object(eng, "analyze_failures", return_value=fails):
        with patch("eli.coding.agent.CodeAgent.solve", return_value=_fake_cr()):
            r = execute("SELF_IMPROVE", {"mode": "propose", "_no_background": True})
    assert r["ok"] and r.get("evidence_source") == "coding_agent"
    assert "fix proposals" in r["content"].lower()


def test_self_improve_action_propose_mode_is_backgrounded(_jobs):
    """propose mode returns at once with a job id, never runs inline: the coding agent fans out
    to tens of sequential 30-500 s model calls with nothing shown until it returns, and running
    it on the chat turn held the model for hours."""
    from eli.execution.executor_enhanced import execute
    r = execute("SELF_IMPROVE", {"mode": "propose"})
    assert r["ok"] and r.get("evidence_source") == "coding_agent"
    assert r.get("background") is True and r.get("job_id") == 1 and len(_jobs) == 1
    assert "background" in r["content"].lower()


def test_asking_for_it_now_keeps_it_in_the_turn(_jobs):
    from eli.execution.executor_enhanced import execute
    eng = SI.get_self_improvement()
    with patch.object(eng, "analyze_failures", return_value=[]):
        r = execute("SELF_IMPROVE", {"mode": "propose",
                                     "_raw_user_text": "propose fixes now, in the foreground"})
    assert not _jobs and r.get("background") is not True


def test_analyze_mode_never_invokes_the_coding_agent():
    """The regression guard for the 2-hour freeze.

    analyze_and_improve() used to call the coding agent whenever the model happened
    to be loaded, so a read-sounding 'analyze' detonated the full repair stack."""
    eng = SI.get_self_improvement()
    fails = [{"error": "boom", "user_input": "do x"}]
    with patch.object(eng, "analyze_failures", return_value=fails):
        with patch.object(eng, "propose_via_agent",
                          side_effect=AssertionError("coding agent must not run for analyze")):
            with patch("eli.cognition.gguf_inference.is_loaded", return_value=True):
                out = eng.analyze_and_improve()
    assert out["proposals_made"] == 0


def test_repair_opt_in_still_reaches_the_coding_agent():
    """repair=True still reaches the coding agent."""
    import uuid
    eng = SI.get_self_improvement()
    fails = [{"id": uuid.uuid4().int % 10**9, "error": f"boom-{uuid.uuid4().hex[:8]}", "user_input": "do x"}]
    with patch.object(eng, "analyze_failures", return_value=fails):
        with patch.object(eng, "propose_via_agent",
                          return_value={"ok": True, "proposals": []}) as spy:
            with patch("eli.cognition.gguf_inference.is_loaded", return_value=True):
                eng.analyze_and_improve(repair=True)
    assert spy.called, "repair=True must invoke the coding-agent proposer"


def test_self_improve_detects_propose_intent_from_text():
    from eli.execution.executor_enhanced import execute
    eng = SI.get_self_improvement()
    with patch.object(eng, "analyze_failures", return_value=[]):
        r = execute("SELF_IMPROVE",
                    {"_raw_user_text": "improve your code: propose verified fixes for the failing tests"})
    assert r["ok"] and r.get("evidence_source") == "coding_agent"


def test_the_routes_hand_the_words_to_the_executor():
    """The executor reads "propose" / "self fix" / "in the foreground" from the user's words;
    the routes passed none, so "improve yourself and propose verified fixes" only analysed."""
    from eli.execution.router_enhanced import route
    for text in ("improve yourself and propose verified fixes", "generate patch"):
        r = route(text)
        assert r["action"] == "SELF_IMPROVE" and (r["args"].get("_raw_user_text") == text or r["args"].get("mode") == "propose")


def test_engine_failures_go_to_the_one_failure_record(tmp_path, monkeypatch):
    """SelfImprovementEngine.log_failure kept a second store (error_tracking) that nothing but its
    own counter read; lessons looked there and found no action failures. One record, counted
    from it."""
    import sqlite3
    from eli.memory import Memory
    db = tmp_path / "agent.sqlite3"
    eng = SI.SelfImprovementEngine(memory=Memory(db_path=str(db), db_type="agent"))
    notices = []
    monkeypatch.setattr(SI, "_push_self_heal_notice", notices.append)
    monkeypatch.setattr(SI.SelfImprovementEngine, "_background_analyze", lambda self, *a, **k: None)
    for _ in range(5):
        eng.log_failure("REPORT_BUILDER build", error="KeyError: 'title'", context={"action": "REPORT_BUILD"})
    conn = sqlite3.connect(db)
    assert conn.execute("select occurrence_count from failures where error = ?", ("KeyError: 'title'",)).fetchone() == (5,)
    tables = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert "error_tracking" not in tables, "the second failure store is gone"
    assert notices and notices[-1]["count"] == 5


def test_a_database_made_before_loses_the_second_failure_store_and_no_prompt_counts_it(tmp_path):
    """Nothing writes error_tracking, and the prompt kept saying "error_tracking table: 0 entries"."""
    import inspect
    import sqlite3
    from eli.memory import Memory
    from eli.kernel.stages import prompt_assembly
    db = tmp_path / "agent.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE error_tracking (id INTEGER PRIMARY KEY, error_type TEXT, details TEXT)")
    conn.commit()
    conn.close()
    Memory(db_path=str(db), db_type="agent")
    tables = {r[0] for r in sqlite3.connect(db).execute("select name from sqlite_master where type='table'")}
    assert "error_tracking" not in tables and "failures" in tables
    assert "error_tracking" not in inspect.getsource(prompt_assembly)


def test_a_closed_self_repair_goal_is_not_reopened(contained):
    """Every pass upserted the selfrepair goal as active, reopening goals the work loop had closed."""
    import hashlib
    from eli.planning.goal_store import load_goals, upsert_goal
    eng = SI.get_self_improvement()
    closed_label, new_label = "SOME_ACTION: KeyError: 'closed'", "OTHER_ACTION: KeyError: 'new'"
    gid = "selfrepair_" + hashlib.sha1(closed_label.encode()).hexdigest()[:12]
    upsert_goal({"goal_id": gid, "title": "Self-repair: done already", "status": "done", "enabled": True,
                 "autonomy_mode": "proposal_only"})
    proposals = [{"failure": closed_label, "verified": False, "approach": "a", "candidate_id": 1, "file": "eli/x.py"},
                 {"failure": new_label, "verified": False, "approach": "b", "candidate_id": 2, "file": "eli/y.py"},
                 {"failure": "THIRD_ACTION: KeyError: 'none'", "verified": False, "approach": "c", "not_a_patch": "no change"}]
    with patch.object(eng, "propose_via_agent", return_value={"ok": True, "proposals": proposals}):
        made = eng._generate_and_persist_fix_proposals(max_items=2)
    goals = {g.goal_id: g for g in load_goals()}
    assert goals[gid].status == "done" and goals[gid].title == "Self-repair: done already"
    new_gid = "selfrepair_" + hashlib.sha1(new_label.encode()).hexdigest()[:12]
    assert goals[new_gid].status == "active" and made == 1, "a try that made no fix is no goal"
    assert not [g for g in goals.values() if "THIRD_ACTION" in g.title]


def test_an_action_that_fails_is_recorded_once_by_its_component_never_by_my_words(monkeypatch):
    """Every action failure went on the failure record twice: by the executor (the action and its
    arguments) and by the engine (the person's own sentence), which doubled every recurrence count
    and put their words where self-repair reads. One record, keyed by the action and its argument
    names; a low-confidence reading is keyed by the router stage, not the sentence."""
    import inspect
    from eli.execution import executor_enhanced as EX
    from eli.kernel import engine as E
    logged = []

    class _Mem:
        def log_failure(self, key, error="", **kw):
            logged.append((key, error, kw.get("context")))
    monkeypatch.setattr("eli.memory.get_agent_memory", lambda: _Mem())
    EX._action_post_dispatch("WRITE_NOTE", {"text": "the plumber comes on thursday", "title": "home"},
                             {"ok": False, "error": "disk is read-only"})
    assert [k for k, _e, _c in logged] == ["WRITE_NOTE (text, title)"]
    assert "plumber" not in logged[0][0] and logged[0][2]["args"]["text"], "the run is kept for repair, not as the key"
    src = inspect.getsource(E.CognitiveEngine._process_impl)
    assert "log_failure(\n                    user_input" not in src and "log_failure(user_input" not in src


def _engine_with_one_fix(tmp_path, monkeypatch):
    import eli.runtime.self_improvement as si_mod
    from eli.memory import Memory
    eng = SI.SelfImprovementEngine(memory=Memory(db_path=str(tmp_path / "agent.sqlite3"), db_type="agent"))
    target = tmp_path / "a_module.py"
    target.write_text("def f():\n    return 1\n")
    failure = {"error": "ValueError: f returned 1", "user_input": "F_ACTION (x)", "occurrence_count": 3}
    monkeypatch.setattr(eng, "analyze_failures", lambda *a, **k: [failure])
    monkeypatch.setattr(eng, "generate_code_patch", lambda failure: {
        "ok": True, "file": str(target), "old": "    return 1\n", "new": "    return 2\n",
        "description": "f returns the count"})
    monkeypatch.setattr("eli.runtime.failure_taxonomy.classify", lambda *a, **k: {})
    monkeypatch.setattr(si_mod, "get_self_improvement", lambda: eng)
    return eng, target


def test_fix_your_own_code_proposes_and_the_yes_is_to_exactly_what_was_shown(tmp_path, monkeypatch):
    """SELF_PATCH ran the patch cycle with writes on, unconfirmed; and a fix shown to the owner was
    never kept, so a yes could only have run the cycle again. Now each fix is kept whole as a
    candidate and listed with its change, nothing is applied, and the yes approves those candidates."""
    import eli.runtime.pending_proposal as pp
    from eli.execution.effectors.self_improve import _h_approve_candidate, _h_self_patch
    from eli.execution.router_enhanced import route
    eng, target = _engine_with_one_fix(tmp_path, monkeypatch)
    armed = []
    monkeypatch.setattr(pp, "set_pending_proposal", lambda command, summary="", **k: armed.append(command))
    out = _h_self_patch("SELF_PATCH", {})
    assert target.read_text() == "def f():\n    return 1\n", "nothing is applied before the yes"
    [cand] = eng.waiting_candidates()
    assert out["candidates"] == [cand["id"]] and cand["new"] == "    return 2\n" and cand["status"] == "proposed"
    assert "-    return 1" in out["content"] and "+    return 2" in out["content"]
    assert "none applied" in out["content"]
    assert armed == [f"approve candidates {cand['id']}"]
    routed = route(armed[0])
    assert routed["action"] == "APPROVE_CANDIDATE" and routed["args"]["candidate_ids"] == [cand["id"]]
    approved = []
    monkeypatch.setattr(eng, "approve_candidate", lambda cid: approved.append(cid) or {
        "ok": True, "applied": True, "message": f"Candidate {cid} applied"})
    res = _h_approve_candidate("APPROVE_CANDIDATE", routed["args"])
    assert approved == [cand["id"]] and res["ok"] is True


def test_a_declined_candidate_is_kept_and_never_applied_and_one_waiting_is_the_one_meant(tmp_path, monkeypatch):
    from eli.execution.effectors.self_improve import _h_approve_candidate
    from eli.execution.router_enhanced import route
    eng, target = _engine_with_one_fix(tmp_path, monkeypatch)
    cid = eng.record_candidate({"file": str(target), "old": "    return 1\n", "new": "    return 2\n",
                                "description": "f returns the count"})
    assert route("decline that fix")["args"] == {"decision": "decline"}
    assert route("apply the patch")["action"] == "APPROVE_CANDIDATE"
    res = _h_approve_candidate("APPROVE_CANDIDATE", {"decision": "decline"})
    assert res["ok"] is True and eng.waiting_candidates() == []
    import sqlite3
    status = sqlite3.connect(str(tmp_path / "agent.sqlite3")).execute(
        "select status from code_patches where id = ?", (cid,)).fetchone()
    assert status == ("declined",) and target.read_text() == "def f():\n    return 1\n"
    assert eng.approve_candidate(cid)["applied"] is False or eng.waiting_candidates() == []
    none_left = _h_approve_candidate("APPROVE_CANDIDATE", {})
    assert none_left["ok"] is False and none_left["error"] == "nothing_waiting"
    a = eng.record_candidate({"file": str(target), "old": "x", "new": "y", "description": "one"})
    b = eng.record_candidate({"file": str(target), "old": "x", "new": "z", "description": "two"})
    which = _h_approve_candidate("APPROVE_CANDIDATE", {})
    assert which["asked"] is True and f"#{a}" in which["content"] and f"#{b}" in which["content"]
    assert which["awaiting"]["command"] == "approve candidate {answer}"


def test_the_self_improve_panel_lists_the_waiting_candidates_and_approves_through_the_same_action(monkeypatch):
    """The window could not see or decide a fix candidate: approving one needed the chat. The panel
    lists the same candidates in the same words and its Approve and Decline run APPROVE_CANDIDATE."""
    import threading
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from eli.gui.main_window._mixins.self_improve import SelfImproveMixin
    from eli.gui.main_window._mixins.tabs import TabsMixin
    import eli.execution.executor_enhanced as EX
    waiting = [{"id": 7, "file": "eli/a.py", "description": "f returns the count", "old": "x = 1\n",
                "new": "x = 2\n", "status": "proposed", "verdict": None}]
    decided, said = [], []
    monkeypatch.setattr(SI, "get_self_improvement", lambda: SimpleNamespace(waiting_candidates=lambda: list(waiting)))
    monkeypatch.setattr(EX, "execute", lambda action, args=None: decided.append((action, args)) or {"content": "done"})

    class _Now(threading.Thread):
        def start(self):
            self.run()
    monkeypatch.setattr(threading, "Thread", _Now)

    class _Panel(SelfImproveMixin, TabsMixin):
        def __init__(self):
            self.self_improve_candidates_signal = SimpleNamespace(emit=self._update_candidates)
            self.self_improve_improvements_signal = SimpleNamespace(emit=said.append)
    panel = _Panel()
    widget = panel._build_self_improve_panel()
    assert panel.candidates_list.count() == 1 and "#7 eli/a.py" in panel.candidates_list.item(0).text()
    panel.candidates_list.setCurrentRow(0)
    assert "+x = 2" in panel.candidate_display.toPlainText()
    panel._si_approve_candidate()
    panel.candidates_list.setCurrentRow(0)
    panel._si_decline_candidate()
    assert decided == [("APPROVE_CANDIDATE", {"candidate_ids": [7], "decision": "approve"}),
                       ("APPROVE_CANDIDATE", {"candidate_ids": [7], "decision": "decline"})]
    assert widget is not None and said[0].startswith("Learned so far:") and said[1:] == ["done", "done"]


def test_a_failure_in_a_file_too_long_for_the_window_still_gets_a_fix_the_owner_can_say_yes_to(fresh_engine, contained, workspace, tmp_path, monkeypatch):
    """The agent was asked for a corrected implementation of the code around the line, which is no change to a file: a
    failure in the executor, the router or the engine never had a fix to approve, and the same two were tried each time."""
    from pathlib import Path
    from eli.cognition import gguf_inference as gi, inference_broker as ib
    from eli.core.paths import source_root
    from eli.runtime import code_examiner as CE
    target = workspace / "long.py"
    target.write_text("def pick(d):\n    return d['k']\n\n\n" + "# kite\n" * 200, encoding="utf-8")
    rel, before = target.relative_to(Path(source_root())).as_posix(), target.read_text()
    cut_short = [True]

    def model(prompt, **_):
        gi._bg_tls.held_back = "a person's turn took the model" if cut_short[0] else ""
        return "" if cut_short[0] else json.dumps({"old": "    return d['k']", "new": "    return d.get('k')", "description": "no fault"})
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    monkeypatch.setattr(CE, "_max_file_chars", lambda: 100)
    monkeypatch.setattr(ib, "model_ready", lambda: True)
    monkeypatch.setattr(ib.get_broker(), "infer", model)
    eng = fresh_engine
    eng.log_failure("pick a kite", error=_tb(rel), context={"action": "PICK_KITE"})
    (failure, ev), = eng._repairable_failures(5, unfinished=True)
    assert not ev["whole_file"] and eng._build_fix_task(failure, ev) == ""
    assert eng._generate_and_persist_fix_proposals() == 0 and eng._repairable_failures(5, unfinished=True), "cut short: tried again"
    cut_short[0] = False
    assert eng._generate_and_persist_fix_proposals() == 1
    (candidate,) = eng.waiting_candidates()
    assert (candidate["file"], candidate["old"], candidate["new"]) == (rel, "    return d['k']", "    return d.get('k')")
    assert target.read_text() == before, "nothing is changed before a yes"
    assert eng._repairable_failures(5, unfinished=True) == [], "it is finished with until it happens again"
