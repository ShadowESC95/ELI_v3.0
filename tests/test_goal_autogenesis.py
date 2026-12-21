"""Goal autogenesis: ELI turns its own signals into governed goals.

Closes the autonomy gap where the goal store was always empty (create_goal was
operator-only) so the scheduler/goal-tick ticked nothing. Goals are proposal_only,
deduped by a stable id, capped, and thresholded.
"""
import importlib

import pytest


def _fresh(monkeypatch, tmp_path):
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    # Reimport so the store path picks up the env each time.
    import eli.planning.goal_store as gs
    importlib.reload(gs)
    import eli.planning.goal_autogenesis as ga
    importlib.reload(ga)
    return ga, gs


def _errors(*names, count=30):
    return [{"type": "recurring_error", "error": n, "count": count} for n in names]


def test_autogenesis_creates_governed_goals_from_signals(monkeypatch, tmp_path):
    ga, gs = _fresh(monkeypatch, tmp_path)
    patterns = [
        {"type": "recurring_error", "error": "LoRA build_job failed", "count": 30},
        {"type": "recurring_error", "error": "index rebuild timed out", "count": 6},
        {"type": "time_habit", "error": "x"},                              # not error → filtered
        {"type": "frequent_behavior", "behavior": "OPEN_NEWS", "count": 90},  # the habit offer's
    ]
    created = ga.propose_goals_from_signals(patterns)
    goals = gs.load_goals()
    assert len(created) == len(goals) == 1, "one suggestion of a kind at a time"
    # All governed (proposal_only) — never silent execution.
    assert all(g.autonomy_mode == "proposal_only" for g in goals)
    assert all(ga.AUTO_TAG in g.tags for g in goals)
    assert "LoRA build_job failed" in goals[0].objective, "the strongest signal first"


def test_a_world_model_reading_makes_no_goal_and_one_it_made_is_retired(monkeypatch, tmp_path):
    """Live: "[GOAL_AUTOGENESIS] new goal auto_world_… — Address: self improve", made from the world
    model's autonomy pressure and reflection depth, which name nothing to address."""
    ga, gs = _fresh(monkeypatch, tmp_path)
    assert not hasattr(ga, "_candidates_from_world")
    from eli.planning.goal_models import GoalSpec
    gs.upsert_goal(GoalSpec.from_any({"goal_id": "auto_world_0123456789ab", "title": "Address: self improve",
                                      "objective": "autonomy_pressure=0.67 reflection_depth=0.99", "priority": 0.83,
                                      "cadence_sec": 3600, "autonomy_mode": "proposal_only",
                                      "tags": [ga.AUTO_TAG, "world_driven"], "enabled": True, "status": "active"}))
    assert ga.propose_goals_from_signals([]) == []
    old = {g.goal_id: g for g in gs.load_goals()}["auto_world_0123456789ab"]
    assert old.status == "retired" and "nothing observed" in old.metadata["retired_because"]


def test_autogenesis_is_idempotent(monkeypatch, tmp_path):
    ga, gs = _fresh(monkeypatch, tmp_path)
    first = ga.propose_goals_from_signals(_errors("LoRA build_job failed"))
    second = ga.propose_goals_from_signals(_errors("LoRA build_job failed"))
    assert len(first) == 1
    assert len(second) == 0          # same signal must not spawn a duplicate goal
    assert len(gs.load_goals()) == 1


def test_a_finding_about_its_own_code_is_a_goal_that_a_yes_carries_out(monkeypatch, tmp_path):
    """A goal to refactor carried no action: the owner's yes to it ended in "given up"."""
    ga, gs = _fresh(monkeypatch, tmp_path)
    (gid,) = ga.propose_goals_from_signals(improvements=[
        {"file": "r.py", "path": "/eli/r.py", "type": "long_function", "function": "tiny", "lines": 120, "suggestion": "split tiny"},
        {"file": "engine.py", "path": "/eli/kernel/engine.py", "type": "long_function", "function": "process", "lines": 450, "suggestion": "split process"},
        {"file": "x.py", "path": "/eli/x.py", "type": "todos", "count": 900},                 # noise → out
    ])
    (goal,) = gs.load_goals()
    assert "self_improve" in goal.tags and goal.autonomy_mode == "proposal_only"
    from eli.planning.goal_execution import plan_goal
    plan = plan_goal(goal)
    assert plan["action"] == "EXAMINE_CODE" and plan["args"]["request"] == "examine /eli/kernel/engine.py: split process"


def test_every_suggestion_carries_what_serves_it(monkeypatch, tmp_path):
    ga, _gs = _fresh(monkeypatch, tmp_path)
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    candidates = ga._candidates_from_patterns(_errors("x")) + ga._candidates_from_improvements(
        [{"type": t, "file": "a.py"} for t in ("long_function", "duplicate_code")])
    assert {c["kind"] for c in candidates} == set(ga._OBSERVED_KINDS)
    assert all(c["route"]["action"] in SUPPORTED_ACTIONS for c in candidates)


def test_a_suggestion_turned_down_makes_room_and_does_not_come_back(monkeypatch, tmp_path):
    ga, gs = _fresh(monkeypatch, tmp_path)
    from eli.planning.work_loop import answer
    signals = _errors("the first failure", count=40) + _errors("the second failure", count=30)
    (first,) = ga.propose_goals_from_signals(signals)
    assert ga.propose_goals_from_signals(signals) == [], "one at a time"
    gs.update_goal(first, lambda g: answer(g, False))
    (second,) = ga.propose_goals_from_signals(signals)
    assert second != first
    gs.update_goal(second, lambda g: answer(g, False))
    assert ga.propose_goals_from_signals(signals) == []


def test_a_goal_whose_signal_has_gone_is_retired_and_frees_its_place(monkeypatch, tmp_path):
    ga, gs = _fresh(monkeypatch, tmp_path)
    (old,) = ga.propose_goals_from_signals(_errors("old failure"))
    new = _errors("new failure", count=40)
    assert ga.propose_goals_from_signals(new) == [], "the old signal is still within its cadence"
    import time as _time
    later = _time.time() + 7201                            # past the failure goals' own cadence
    monkeypatch.setattr(_time, "time", lambda: later)
    (created,) = ga.propose_goals_from_signals(new)
    by_id = {g.goal_id: g for g in gs.load_goals()}
    assert by_id[old].status == "retired" and by_id[old].metadata["retired_because"] and by_id[created].status == "active"


def test_a_goal_whose_signal_keeps_coming_stays(monkeypatch, tmp_path):
    ga, gs = _fresh(monkeypatch, tmp_path)
    patterns = _errors("LoRA build_job failed")
    (gid,) = ga.propose_goals_from_signals(patterns)
    import time as _time
    later = _time.time() + 7201
    monkeypatch.setattr(_time, "time", lambda: later)
    ga.propose_goals_from_signals(patterns)
    assert {g.goal_id: g.status for g in gs.load_goals()}[gid] == "active"


def test_a_goal_the_work_finished_no_longer_holds_a_place(monkeypatch, tmp_path):
    ga, gs = _fresh(monkeypatch, tmp_path)
    patterns = _errors("a failure")
    ga.propose_goals_from_signals(patterns)
    goal = gs.load_goals()[0]
    from eli.planning import work_loop
    work_loop._persist(goal, {"status": "done", "steps": [], "attempts": 1})
    assert {g.goal_id: g.status for g in gs.load_goals()}[goal.goal_id] == "done"
    assert len(ga.propose_goals_from_signals(patterns + _errors("a new failure", count=40))) == 1


def test_a_failure_goal_says_what_serves_it(monkeypatch, tmp_path):
    """Its objective is ELI's words about its own failure record, never something to read as a request:
    the goal carries its route (the coding agent's proposals), and the planner takes that."""
    ga, gs = _fresh(monkeypatch, tmp_path)
    ga.propose_goals_from_signals(_errors("index rebuild timed out"))
    goal = gs.load_goals()[0]
    assert goal.metadata["route"] == {"action": "SELF_IMPROVE", "args": {"mode": "propose"}}
    from eli.planning.goal_execution import plan_goal
    monkeypatch.setattr("eli.cognition.llm_intent.next_step", lambda *a, **k: pytest.fail("resolver asked"))
    assert plan_goal(goal)["action"] == "SELF_IMPROVE"


def test_the_persons_own_words_are_never_a_recurring_failure(monkeypatch, tmp_path):
    """Turns that went wrong without anything raising are noted with the person's words (source
    'anomaly'). Read as recurring errors, an angry sentence of the owner's became a goal to fix. Every recurring
    error goes on, the most frequent first: the three latest of ten left out the one that came most often."""
    import sqlite3
    from eli.planning.proactive_daemon import ProactiveDaemon
    db = tmp_path / "agent.sqlite3"
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE failures (id INTEGER PRIMARY KEY, error TEXT, occurrence_count INTEGER, status TEXT, "
                "source TEXT, last_seen REAL, timestamp REAL, ts REAL)")
    import time
    now = time.time()
    con.execute("INSERT INTO failures (error, occurrence_count, status, source, last_seen) VALUES (?,?,?,?,?)",
                ("anomaly (rejected): the person rejected the reply to the turn before", 9, "open", "anomaly", now))
    for error, count, ago in (("index rebuild timed out", 6, 30), ("export broke", 4, 20), ("voice died", 3, 10),
                              ("search failed", 2, 0)):
        con.execute("INSERT INTO failures (error, occurrence_count, status, source, last_seen) VALUES (?,?,?,?,?)",
                    (error, count, "open", "manual", now - ago))
    con.commit()
    con.close()
    from types import SimpleNamespace
    user_db = tmp_path / "user.sqlite3"
    ucon = sqlite3.connect(str(user_db))
    ucon.execute("CREATE TABLE conversation_turns (timestamp REAL, content TEXT, role TEXT)")
    ucon.execute("INSERT INTO conversation_turns VALUES (?, 'tell me about rivers', 'user')", (now,))
    ucon.commit()
    ucon.close()
    daemon = object.__new__(ProactiveDaemon)
    daemon.db_path = db
    daemon.user_mem = SimpleNamespace(db_path=str(user_db))
    daemon.agent_mem = SimpleNamespace(db_path=str(db))
    errors = [p["error"] for p in daemon.analyze_user_patterns() if p.get("type") == "recurring_error"]
    assert errors == ["index rebuild timed out", "export broke", "voice died", "search failed"]
