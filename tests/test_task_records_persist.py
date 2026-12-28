"""Work in progress survives the conversation: constraints, decisions, finished steps and open questions."""
import pytest

from eli.planning import goal_store as gs


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "goal_store_path", lambda: tmp_path / "goals.json")


def test_a_task_is_a_goal_the_scheduler_does_not_tick():
    t = gs.open_task("Rebuild the tuner", "fit ctx before layers", ["keep ctx"])
    assert gs.due_goals() == [] and gs.open_task("rebuild the tuner").goal_id == t.goal_id


def test_events_land_on_the_task_and_questions_can_be_closed():
    t = gs.open_task("Rebuild the tuner")
    for kind, text in (("decision", "we use the joint planner"), ("step_done", "clamp fixed"), ("question", "does mmap page in"),
                       ("artifact", "tests/test_fit.py"), ("constraint", "must not shrink ctx")):
        assert gs.record_task_event(t.goal_id, kind, text)
    gs.record_task_event(t.goal_id, "question_resolved", "does mmap page in")
    brief = gs.task_brief()
    assert "Rebuild the tuner" in brief and "clamp fixed" in brief and "must not shrink ctx" in brief and "does mmap" not in brief


def test_a_restart_still_has_the_brief():
    t = gs.open_task("Ship the release")
    gs.record_task_event(t.goal_id, "question", "who signs the checksums")
    assert "who signs the checksums" in gs.task_brief()


def test_clear_phrasings_start_and_extend_a_task():
    assert gs.capture_task_events("Let's work on the memory benchmark for the release") == 0
    assert gs.current_task().title.startswith("memory benchmark")
    assert gs.capture_task_events("We decided to keep the scenarios deterministic and offline") == 1
    assert gs.capture_task_events("We still need to add a knowledge update scenario") == 1
    assert "keep the scenarios deterministic" in gs.task_brief() and "add a knowledge update" in gs.task_brief()


def test_chatter_and_questions_add_nothing():
    gs.open_task("Anything")
    assert gs.capture_task_events("haha that is funny") == 0
    assert gs.capture_task_events("did we decide to use the joint planner?") == 0


def test_a_task_stays_in_mind_the_longer_the_more_was_done_in_it():
    from time import time
    gs.open_task("Old work")
    kite = gs.open_task("Kite")
    for n in range(8):
        gs.record_task_event(kite.goal_id, "decision", f"decision {n}")
    gs.record_task_event(kite.goal_id, "question", "who signs it")
    at = {days: [g.title for g in gs.tasks_in_mind(now=time() + days * 86400)] for days in (0.1, 10, 400)}
    assert at == {0.1: ["Kite", "Old work"], 10: ["Kite"], 400: []}
    said = gs.task_brief(now=time() + 10 * 86400)
    assert "decision 7" in said and "decision 6" not in said and "who signs it" in said
    assert "decision 0" in gs.task_brief_for(gs.find_task("the kite"))


def test_find_task_recovers_what_the_passive_brief_drops():
    t = gs.open_task("ORBIT project", "build the ORBIT ingestion pipeline")
    gs.record_task_event(t.goal_id, "decision", "use SQLite for the staging store")
    with gs.editing() as goals:
        for g in goals:
            if g.goal_id == t.goal_id:
                g.updated_at = g.created_at = g.created_at - 30 * 86400

    assert gs.current_task() is None
    assert gs.task_brief() == ""
    found = gs.find_task("continue the orbit project")
    assert found is not None and found.goal_id == t.goal_id
    assert "use SQLite" in gs.task_brief_for(found)


def test_find_task_returns_none_for_no_match():
    gs.open_task("Something else entirely")
    assert gs.find_task("a totally unrelated query with no overlap") is None
    assert gs.find_task("") is None


def test_open_task_notifies_world_close_task_notifies_world(monkeypatch):
    calls = []
    import eli.world.local_world_bridge as bridge
    monkeypatch.setattr(bridge, "append_event", lambda *a, **k: calls.append((a, k)))

    t = gs.open_task("Bridge test project")
    assert calls and calls[0][0][0] == "task_opened"
    assert calls[0][0][3]["goal_id"] == t.goal_id

    ok = gs.close_task(t.goal_id)
    assert ok is True
    assert calls[-1][0][0] == "task_closed"
    assert calls[-1][0][3]["goal_id"] == t.goal_id
    goals = gs.load_goals()
    assert any(g.goal_id == t.goal_id and g.status == "done" for g in goals)


@pytest.mark.parametrize("said, closed", [
    ("I've finished the harbour survey project", True),
    ("the harbour survey is finally done", True),
    ("we have completed the whole harbour survey", True),
    ("I finished the drawings for the harbour survey", False),
    ("the harbour survey drawings are done", False),
    ("the dishwasher is finally done", False),
    ("is the harbour survey project finished?", False),
])
def test_a_task_said_to_be_finished_is_closed_and_a_step_of_it_is_not(said, closed):
    task = gs.open_task("harbour survey project")
    gs.open_task("Kitchen shelves")
    gs.capture_task_events(said)
    assert {g.goal_id: g.status for g in gs.load_goals()}[task.goal_id] == ("done" if closed else "active")
    assert (gs.find_task("harbour survey") is None) == closed
    assert gs.find_task("kitchen shelves") is not None


def test_close_task_is_a_no_op_for_unknown_or_already_closed(monkeypatch):
    import eli.world.local_world_bridge as bridge
    monkeypatch.setattr(bridge, "append_event", lambda *a, **k: None)
    assert gs.close_task("no-such-goal-id") is False
    t = gs.open_task("Twice closed")
    assert gs.close_task(t.goal_id) is True
    assert gs.close_task(t.goal_id) is False


def test_writers_on_many_threads_lose_nothing():
    """goals.json was read-modify-written with no lock by the daemon and the user's turns, through
    one shared goals.json.tmp: task decisions were lost and a partial file wiped every goal."""
    import threading
    task = gs.open_task("Write the quarterly summary")
    others = [gs.upsert_goal({"title": f"goal {i}", "goal_id": f"g{i}"}) for i in range(4)]

    def decide(n):
        for i in range(10):
            gs.record_task_event(task.goal_id, "decision", f"decision {n}-{i}")

    def tick(goal):
        for _ in range(10):
            gs.mark_goal_tick(goal.goal_id)

    threads = [threading.Thread(target=decide, args=(n,)) for n in range(3)]
    threads += [threading.Thread(target=tick, args=(g,)) for g in others]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    stored = {g.goal_id: g for g in gs.load_goals()}
    assert len(stored[task.goal_id].metadata["decisions"]) == 30, "decisions were lost"
    assert all(stored[g.goal_id].last_tick_at > 0 for g in others)


def test_an_unreadable_store_is_kept_and_not_written_over(tmp_path):
    path = tmp_path / "goals.json"
    path.write_text('[{"title": "keep me", "goal_id": "g1"}', encoding="utf-8")
    assert gs.load_goals() == []
    with pytest.raises(gs.GoalStoreUnreadable):
        gs.upsert_goal({"title": "a new goal"})
    assert path.read_text(encoding="utf-8") == '[{"title": "keep me", "goal_id": "g1"}', "written over"
    assert list(tmp_path.glob("goals.json.unreadable-*")), "no copy kept aside"
