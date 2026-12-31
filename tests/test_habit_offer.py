"""Tests for the proactive habit-offer flow: ELI proposes a detected habit
(disabled) and only activates it on the user's yes. Plus the 00:00 timestamp fix.

Deterministic — no model, no daemon; uses a temp artifacts dir + temp DB.
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

import eli.planning.habits as H
from eli.planning.habits import _extract_hour_minute
from eli.memory.memory import Memory
import shutil


@pytest.fixture
def tmp_artifacts(monkeypatch, tmp_path):
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path))
    yield tmp_path


@pytest.fixture
def tmp_memory(monkeypatch):
    db = tempfile.mktemp(suffix=".sqlite3")
    m = Memory(db_path=db)
    import eli.memory as mem_pkg
    monkeypatch.setattr(mem_pkg, "get_memory", lambda: m)
    yield m
    Path(db).unlink(missing_ok=True)


@pytest.mark.parametrize("ts,expected", [
    (None, None), ("", None), (0, None), (0.0, None), ("0", None),
    (1000, (10, 0)), (1305, (13, 5)),
])
def test_extract_hour_minute_skips_degenerate(ts, expected):
    assert _extract_hour_minute(ts) == expected


def test_real_unix_timestamp_parses():
    hm = _extract_hour_minute(1780759925)
    assert hm is not None and 0 <= hm[0] <= 23 and 0 <= hm[1] <= 59


def test_the_habit_offer_is_kept_open_with_what_it_offers(tmp_artifacts):
    from eli.runtime import pending_proposal as pp
    assert H.habit_offered() is None
    H.offer_habit(7, "Open spotify at 09:00", 9, 0, "spotify")
    p = H.habit_offered()
    assert p and p["rule_id"] == 7 and p["hour"] == 9 and p["command"] == "spotify"
    pp.withdraw("CONFIRM_HABIT")
    assert H.habit_offered() is None


def test_offered_tracking(tmp_artifacts):
    assert not H.was_offered(42)
    H.mark_offered(42)
    assert H.was_offered(42)


@pytest.mark.parametrize("reply,action", [
    ("yes", "CONFIRM_HABIT"), ("sure, add it", "CONFIRM_HABIT"), ("add the habit", "CONFIRM_HABIT"),
    ("sounds good", "CONFIRM_HABIT"), ("no thanks", "DECLINE_HABIT"), ("not now", "DECLINE_HABIT"),
    ("dismiss", "DECLINE_HABIT"),
])
def test_an_answer_to_the_habit_offer_runs_with_the_habit_offered(tmp_artifacts, reply, action):
    from eli.execution.router_enhanced import route
    assert route(reply)["action"] not in ("CONFIRM_HABIT", "DECLINE_HABIT"), "nothing offered: not an answer"
    H.offer_habit(1, "Open spotify at 09:00", 9, 0, "spotify")
    routed = route(reply)
    assert routed["action"] == action and routed["args"]["rule_id"] == 1 and routed["args"]["command"] == "spotify"
    assert H.habit_offered() is None, "answered, the offer is closed"


@pytest.mark.parametrize("sentence", [
    "you do not know my name?",
    "what do you do with the data you collect?",
    "sure but first tell me what habits you have detected so far",
])
def test_a_message_that_is_not_an_answer_leaves_the_habit_offer_open(tmp_artifacts, sentence):
    """A yes put off until a question is answered first ("sure but first ...") left nothing open: the stage closed
    the offer on any message that began with a yes word, so the "ok, add it" after the answer had nothing to add."""
    from eli.execution.router_enhanced import route
    H.offer_habit(1, "Open spotify at 09:00", 9, 0, "spotify")
    assert route(sentence)["action"] not in ("CONFIRM_HABIT", "DECLINE_HABIT")
    assert H.habit_offered() is not None
    assert route("ok, add it")["action"] == "CONFIRM_HABIT"


def test_confirm_habit_enables_rule(tmp_artifacts, tmp_memory):
    from eli.execution import executor_enhanced as EX
    from eli.execution.router_enhanced import route
    rid = tmp_memory.add_habit_rule("Open spotify at 09:00", "spotify", 9, 0, None, enabled=False)
    H.offer_habit(rid, "Open spotify at 09:00", 9, 0, "spotify")
    routed = route("yes")
    res = EX.execute(routed["action"], routed["args"])
    assert res["ok"]
    rule = {r["id"]: r for r in tmp_memory.get_habit_rules(enabled_only=False)}[rid]
    assert rule["enabled"]
    assert H.habit_offered() is None


def test_a_declined_habit_is_kept_disabled_and_not_offered_again(tmp_artifacts, tmp_memory):
    """Live: "no" deleted the suggestion, the next detection made the same rule under a new id that had
    never been offered, and ELI asked again the next session."""
    from eli.execution import executor_enhanced as EX
    from eli.execution.router_enhanced import route
    rid = tmp_memory.add_habit_rule("Open spotify at 09:00", "spotify", 9, 0, None, enabled=False)
    H.offer_habit(rid, "Open spotify at 09:00", 9, 0, "spotify")
    H.mark_offered(rid)
    routed = route("no")
    res = EX.execute(routed["action"], routed["args"])
    assert res["ok"] and routed["action"] == "DECLINE_HABIT"
    rules = {r["id"]: r for r in tmp_memory.get_habit_rules(enabled_only=False)}
    assert rid in rules and not rules[rid]["enabled"] and H.was_offered(rid)
    assert H.habit_offered() is None


def test_a_routine_change_is_recorded_once_however_much_was_noted_since(tmp_memory):
    """It looked for its own record among the 200 newest observations of every kind: past them, the same change was
    recorded again."""
    said = "Open spotify moved from 09:00 to 10:00."
    H._note_routine_change(tmp_memory, "moved", "spotify", "spotify", said)
    for n in range(201):
        tmp_memory.add_observation("runtime", f"note {n}")
    H._note_routine_change(tmp_memory, "moved", "spotify", "spotify", said)
    assert len(tmp_memory.get_recent_observations(limit=None, category="routine_change")) == 1


def test_confirm_with_no_pending_is_graceful(tmp_artifacts, tmp_memory):
    from eli.execution import executor_enhanced as EX
    res = EX.execute("CONFIRM_HABIT", {"message": "yes"})
    assert res["ok"]
    assert "no habit offer" in res["content"].lower()


def test_purge_invalid_habit_rules_drops_legacy_rows(tmp_memory):
    conn = tmp_memory._get_connection()
    conn.execute(
        "INSERT INTO habit_rules (name, command, hour, minute, enabled) "
        "VALUES (?, ?, NULL, NULL, 0)", ("firefox", "firefox"))
    conn.execute(
        "INSERT INTO habit_rules (name, command, hour, minute, enabled) "
        "VALUES (?, ?, NULL, NULL, 0)", ("spotify", "spotify"))
    conn.commit(); conn.close()
    tmp_memory.add_habit_rule("Open firefox at 13:05", "firefox", 13, 5, None, enabled=False)

    deleted = tmp_memory.purge_invalid_habit_rules()
    assert deleted == 2
    names = {r["name"] for r in tmp_memory.get_habit_rules(enabled_only=False)}
    assert names == {"Open firefox at 13:05"}


def test_purge_keeps_user_authored_rule_with_real_time(tmp_memory):
    tmp_memory.add_habit_rule("firefox", "firefox", 9, 30, None, enabled=True)
    assert tmp_memory.purge_invalid_habit_rules() == 0
    assert len(tmp_memory.get_habit_rules(enabled_only=False)) == 1


def _uses(mem, action, ok, n, days_ago=0.0):
    import sqlite3
    import time
    for _ in range(n):
        mem.log_habit_event("command_result", {"action": action, "args": {}, "ok": ok, "source": "cognitive_engine"})
    if days_ago:
        when = time.time() - days_ago * 86400.0
        c = sqlite3.connect(mem.db_path)
        c.execute("UPDATE habit_events SET timestamp = ?, ts = ? WHERE id IN (SELECT id FROM habit_events "
                  "ORDER BY id DESC LIMIT ?)", (when, when, n))
        c.commit()
        c.close()


def test_a_frequent_behaviour_counts_the_uses_that_worked_lately(tmp_path):
    """The all-time tally of every request, failed or not, grew "play media x31" to x57 during a run
    of failed plays, and ELI offered to streamline it."""
    mem = Memory(db_path=tmp_path / "user.sqlite3")
    _uses(mem, "PLAY_MEDIA", False, 20)
    _uses(mem, "PLAY_MEDIA", True, 2)
    _uses(mem, "TAKE_SCREENSHOT", True, 9)
    _uses(mem, "OPEN_NEWS", True, 30, days_ago=10 * mem.adaptive_half_life())
    found = {h["name"]: h for h in mem.get_detected_habits(min_count=3, limit=10)}
    assert set(found) == {"TAKE_SCREENSHOT"}, found
    assert found["TAKE_SCREENSHOT"]["count"] == 9 and found["TAKE_SCREENSHOT"]["failed"] == 0
    loose = {h["name"]: h for h in mem.get_detected_habits(min_count=1, limit=10)}
    assert loose["PLAY_MEDIA"]["count"] == 2 and loose["PLAY_MEDIA"]["failed"] == 20
    assert "OPEN_NEWS" not in loose, "uses long past the user's own window still counted"


def test_a_use_whose_target_was_not_there_is_no_failure_of_the_action(tmp_path):
    """"open app failed 9 of its 11 recent uses": the nine were "commands yourself", "thank you" and paths read as apps."""
    mem = Memory(db_path=tmp_path / "user.sqlite3")
    _uses(mem, "OPEN_APP", True, 2)
    for name in ("commands yourself", "thank you"):
        mem.log_habit_event("command_result", {"action": "OPEN_APP", "args": {"name": name}, "ok": False, "found": False,
                                               "source": "cognitive_engine"})
    found = {h["name"]: h for h in mem.get_detected_habits(min_count=1, limit=10)}
    assert found["OPEN_APP"]["count"] == 2 and found["OPEN_APP"]["failed"] == 0


def test_an_app_that_is_not_here_is_said_to_be_not_here(monkeypatch):
    from eli.system import portable_app_control as pac
    monkeypatch.setattr(pac, "_system", lambda: "linux")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(pac, "_app_running", lambda *a, **k: False)
    out = pac.open_app("commands yourself")
    assert out["ok"] is False and out["found"] is False and "No app called commands yourself is installed" in out["content"]
    from eli.execution.effectors.system_open import _h_open_file_system
    assert _h_open_file_system("OPEN_FILE_SYSTEM", {"path": "a folder that is not here"})["found"] is False


class _Rules:
    """A memory whose habit rules were offered and answered: `answers` maps rule id -> enabled."""

    def __init__(self, answers, habits=()):
        self.answers, self.habits = dict(answers), list(habits)

    def get_habit_rules(self, enabled_only=False):
        return [{"id": rid, "enabled": on} for rid, on in self.answers.items()]

    def get_detected_habits(self, min_count=3, limit=10):
        return [h for h in self.habits if h["count"] >= min_count][:limit]


@pytest.mark.parametrize("answers,bar", [({}, 8), ({1: False, 2: False, 3: False}, 32),
                                         ({1: True, 2: True, 3: True}, 2), ({1: True, 2: False}, 8)])
def test_the_offer_bar_follows_how_the_owner_answered_earlier_offers(tmp_artifacts, answers, bar):
    """It was a fixed 8 uses whatever the owner had said to ELI's offers before."""
    for rid in answers:
        H.mark_offered(rid)
    assert H.offer_threshold(_Rules(answers)) == bar


def test_the_offer_still_waiting_is_not_counted_as_an_answer(tmp_artifacts):
    for rid in (1, 2):
        H.mark_offered(rid)
    H.offer_habit(2, "Open the news at 08:00", 8, 0, "open the news")
    assert H.offer_answers(_Rules({1: True, 2: False})) == (1, 0)


def test_an_action_that_fails_more_than_it_works_goes_to_repair_not_to_an_offer(tmp_artifacts):
    """A run of failed plays was offered to be 'streamlined'."""
    from eli.planning.goal_autogenesis import _candidates_from_patterns
    from eli.planning.proactive_daemon import ProactiveDaemon
    for rid in (1, 2, 3):
        H.mark_offered(rid)
    daemon = ProactiveDaemon.__new__(ProactiveDaemon)
    daemon.user_mem = _Rules({1: True, 2: True, 3: True}, habits=[
        {"name": "PLAY_MEDIA", "count": 9, "failed": 20}, {"name": "SCREENSHOT", "count": 9, "failed": 1},
        {"name": "OPEN_NEWS", "count": 3, "failed": 0}, {"name": "TIME", "count": 1, "failed": 0}])
    found = daemon._frequent_behaviour_patterns()
    assert [(p["type"], p.get("behavior") or p.get("error")) for p in found] == [
        ("recurring_error", "PLAY_MEDIA fails more often than it works"),
        ("frequent_behavior", "SCREENSHOT"), ("frequent_behavior", "OPEN_NEWS")]
    goals = _candidates_from_patterns(found + [{"type": "recurring_error", "error": "x", "count": 1}])
    kinds = sorted((g["kind"], g["key"]) for g in goals)
    assert ("recurring_error", "PLAY_MEDIA fails more often than it works") in kinds
    assert {kind for kind, _ in kinds} == {"recurring_error"}, "a frequent action is the habit offer's, not a goal"


def test_every_habit_of_the_window_is_weighed_not_the_first_five(tmp_artifacts):
    """The daemon read the five most used habits only: a sixth that failed more often than it worked
    never reached repair, and a sixth past the offer bar was never offered."""
    from eli.planning.proactive_daemon import ProactiveDaemon
    for rid in (1, 2, 3):
        H.mark_offered(rid)
    daemon = ProactiveDaemon.__new__(ProactiveDaemon)
    used = [{"name": f"OPEN_APP_{n}", "count": 40 - n, "failed": 0} for n in range(5)]
    daemon.user_mem = _Rules({1: True, 2: True, 3: True}, habits=used + [
        {"name": "SET_TIMER", "count": 3, "failed": 9}, {"name": "OPEN_NEWS", "count": 2, "failed": 0}])
    found = {(p["type"], p.get("behavior") or p.get("error")) for p in daemon._frequent_behaviour_patterns()}
    assert ("recurring_error", "SET_TIMER fails more often than it works") in found
    assert ("frequent_behavior", "OPEN_NEWS") in found
