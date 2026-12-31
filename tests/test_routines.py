"""What ELI may put forward to do by itself: found in what the user asks for, or in what it knows about them, asked
about once, and run at its cue when they say yes. Real stores, no model."""
from __future__ import annotations

import sqlite3
import time
from datetime import datetime, timedelta

import pytest

import eli.planning.habits as H
from eli.memory.memory import Memory
from eli.planning import routines as R


@pytest.fixture
def mem(monkeypatch, tmp_path):
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path))
    kept = Memory(db_path=str(tmp_path / "user.sqlite3"))
    monkeypatch.setattr("eli.memory.get_memory", lambda *a, **k: kept)
    monkeypatch.setattr(H, "get_memory", lambda *a, **k: kept)
    return kept


def _said(mem, words, when, session, action=None, args=None, by="router"):
    """One message of the user's at `when`, and the request it was when it was one."""
    mem.add_conversation_turn("user", words, session_id=session)
    if action:
        mem.log_habit_event("command_result", {"action": action, "args": args or {}, "ok": True, "matched_by": by,
                                               "source": "cognitive_engine"})
    c = sqlite3.connect(mem.db_path)
    c.execute("UPDATE conversation_turns SET timestamp = ?, ts = ? WHERE id = (SELECT MAX(id) FROM conversation_turns)", (when, when))
    if action:
        c.execute("UPDATE habit_events SET timestamp = ?, ts = ? WHERE id = (SELECT MAX(id) FROM habit_events)", (when + 2, when + 2))
    c.commit()
    c.close()


def _days_back(n, hour, minute=0):
    return (datetime.now() - timedelta(days=n)).replace(hour=hour, minute=minute, second=0, microsecond=0)


def test_a_request_of_most_working_days_is_put_forward_for_those_days_in_the_users_own_words(mem):
    """Only an app opened at one clock time was ever found: nobody was offered anything they ask ELI for."""
    for n in range(1, 22):
        at = _days_back(n, 8, 30 + n % 5)
        _said(mem, "hello there", at.replace(hour=13).timestamp(), f"noon{n}")
        if at.weekday() < 5:
            _said(mem, "What's the weather in Lisbon?", at.timestamp(), f"m{n}", "GET_WEATHER", {"location": "Lisbon"})
    assert H.detect_habits()["suggested"] == 1
    rule, = mem.get_habit_rules(enabled_only=False)
    assert rule["command"] == "What's the weather in Lisbon" and rule["days"] == [0, 1, 2, 3, 4] and not rule["enabled"]
    assert rule["hour"] == 8 and rule["minute"] % 5 == 0 and "weekdays you used ELI" in rule["why"]
    offer = H.next_offer(mem)
    assert "on weekdays at 08:3" in offer["suggestion"] and rule["command"] in offer["suggestion"] and "You did it on" in offer["suggestion"]
    assert H.detect_habits()["suggested"] == 0 and H.next_offer(mem) is None, "asked about once"


def test_what_is_asked_for_after_every_start_is_put_forward_for_the_start(mem):
    for n in range(1, 9):
        at = _days_back(n, 7 + n, 10)
        _said(mem, "hello", at.timestamp(), f"s{n}")
        _said(mem, "play the news", (at + timedelta(minutes=3)).timestamp(), f"s{n}", "NEWS_FETCH")
    found, = R.find(mem.get_habit_events(days=30), mem.get_recent_conversation(limit=None, role="user"), bar=0.5,
                    min_days=3, min_uses=3, is_noise=lambda a: False)
    request, routine = found
    assert request.command == "play the news" and routine.trigger == R.AT_START
    assert routine.why() == "you asked for it 8 of the last 8 times you started"
    assert R.when_in_words({"trigger": routine.trigger}) == "whenever ELI starts"


def test_a_yes_is_never_taken_for_the_words_of_a_request():
    turns = [{"content": "yes", "timestamp": 10.0}]
    assert R.asked_as(turns, "GET_WEATHER", 12.0) == "" and R.asked_as(turns, "GET_WEATHER", 12.0, "llm_intent") == ""


def test_words_that_ask_for_nothing_eli_does_are_not_put_forward():
    assert R.asks_for("What's the weather in Lisbon?", {"GET_WEATHER"})
    assert R.asks_for("Teach me five Spanish words for travelling", set())
    assert not R.asks_for("What do you want to learn Spanish for?", {"GET_WEATHER"})


def test_an_unusual_time_does_not_make_a_routine(mem):
    for n in range(1, 25):
        _said(mem, "hello", _days_back(n, 12).timestamp(), f"h{n}")
    for n in (2, 9, 16):
        _said(mem, "What's the weather in Lisbon?", _days_back(n, 9).timestamp(), f"w{n}", "GET_WEATHER", {"location": "Lisbon"})
    found = R.find(mem.get_habit_events(days=30), mem.get_recent_conversation(limit=None, role="user"), bar=0.5,
                   min_days=3, min_uses=3, is_noise=lambda a: False)
    assert all(routine.weekdays and len(routine.weekdays) == 1 for _, routine in found), "3 of 24 days is no daily routine"


def test_a_late_start_still_runs_what_was_due_a_little_earlier(mem):
    """A rule ran only in its very minute: ELI opened at 08:01 lost the 08:00 one for the day."""
    from eli.planning.habits_scheduler import slot_today
    from eli.planning.routine_stats import CLUSTER_GAP_MIN
    now = datetime.now()
    due = slot_today({"hour": 8, "minute": 0, "days": [now.weekday()]})
    assert (due.hour, due.minute) == (8, 0) and CLUSTER_GAP_MIN > 1
    assert slot_today({"hour": 8, "minute": 0, "days": [(now.weekday() + 1) % 7]}) is None
    assert slot_today({"hour": 0, "minute": 0, "trigger": R.AT_START}) is None


def test_the_users_goal_is_read_from_talk_and_a_none_beyond_is_only_what_follows():
    from eli.runtime import profile_extractor as PE
    kinds = {said: next((k for pattern, k in PE._FACT_ROUTES if __import__("re").search(pattern, said.lower())), "")
             for said in ("User wants to learn Spanish before May.", "User is saving for a sailing boat.",
                          "User's goal is to run a marathon.", "User wants to be called Sam.", "User wants short answers.")}
    assert [k == "goal.stated" for k in kinds.values()] == [True, True, True, False, False], kinds
    assert PE._NOTHING_BUT.sub("", "None explicitly stated beyond gaming (strategy games)") == "gaming (strategy games)"
    assert PE._NOTHING_BUT.sub("", "Nothing. The user works on a boat.") == "Nothing. The user works on a boat."


def test_questions_about_goals_that_are_over_leave_the_queue_and_the_attention_list(monkeypatch, tmp_path):
    """35 of the 36 questions waiting for one owner were about goals long over, beside 307 lines asking for attention."""
    from eli.planning import attention_queue as aq, goal_tick as gt, proposal_queue as pq
    from eli.planning.goal_store import load_goals, update_goal, upsert_goal
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    monkeypatch.setenv("ELI_PROPOSAL_QUEUE_PATH", str(tmp_path / "proposals.jsonl"))
    from eli.planning.goal_models import GoalSpec
    for g in ("tides", "boats"):
        upsert_goal(GoalSpec(goal_id=g, title=g, objective=f"do {g}"))
    for goal in load_goals():
        assert gt.ask(goal)["ok"]
        aq.append_attention("goal_tick", f"Waiting for your yes: {goal.title}", metadata={"goal_id": goal.goal_id},
                            about=f"goal:{goal.goal_id}")
        aq.append_attention("goal_tick", f"Waiting for your yes: {goal.title}", metadata={"goal_id": goal.goal_id},
                            about=f"goal:{goal.goal_id}")
    assert len(gt.pending_goal_proposals()) == 2 and aq.recent_attention()["count"] == 2, "each is said once"
    update_goal("tides", lambda g: setattr(g, "status", "stopped"))
    gt.settle_over()
    assert [p["goal_id"] for p in gt.pending_goal_proposals()] == ["boats"] and len(pq.read_records()) == 1
    assert [i["title"] for i in aq.recent_attention()["items"]] == ["Waiting for your yes: boats"]
