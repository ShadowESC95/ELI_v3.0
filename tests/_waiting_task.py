"""A task of ELI's in a goal store and a proposal queue of the test's own, and that task waiting for the owner's
yes to one step: the setup every surface that lists or answers ELI's own work is tested on."""
from __future__ import annotations


def queue_and_goals(tmp_path, monkeypatch):
    """The goal store and the queue in `tmp_path`, holding one task, "g1". ELI goes on with it in the owner's pauses only
    where the test turns that on: that work outlives the test and took a step of the next one's task."""
    from eli.planning import goal_store
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    monkeypatch.setenv("ELI_PROPOSAL_QUEUE_PATH", str(tmp_path / "queue.jsonl"))
    monkeypatch.setenv("ELI_PROPOSAL_ARCHIVE_PATH", str(tmp_path / "archive.jsonl"))
    monkeypatch.setenv("ELI_AUTONOMY_TICK", "0")
    monkeypatch.setattr("eli.core.full_control.is_full_control", lambda: False)
    goal_store.upsert_goal({"goal_id": "g1", "title": "Tidy the notes folder", "objective": "move old notes",
                            "cadence_sec": 60})
    return goal_store


def waiting_on(goal_store, action, args):
    """The task, with a step the gate has asked the owner about."""
    from eli.planning import goal_tick, work_loop
    plan = {"ok": True, "action": action, "args": args, "confidence": 0.95}
    goal_store.update_goal("g1", lambda g: (setattr(g, "autonomy_mode", "goal_driven"), g.metadata.update(work={"steps": [
        {"action": action, "args": args, "outcome": "needs_approval", "detail": "asked", "plan": plan}]})))
    goal_tick.governed_goal_tick(now=10_000.0)
    goal = next(g for g in goal_store.load_goals() if g.goal_id == "g1")
    assert work_loop.step_waiting(goal) == plan
    return goal
