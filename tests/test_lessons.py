"""Lessons expire, are checked against what happens next, and are retired when they do not help."""
import json
import sqlite3
import time

import pytest

from eli.cognition.inference_broker import run_idle_work
from eli.runtime import lessons

DAY = 86400.0


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.executescript(lessons._SCHEMA)
    return c


def _make(conn, now=1000.0, **kw):
    return lessons.propose("SCREENSHOT", "SCREENSHOT failed with: no display", ["3 occurrences"],
                           "Check a display is available before SCREENSHOT", now=now, conn=conn, **kw)


def test_the_same_trigger_adds_evidence_not_a_second_lesson(conn):
    a = _make(conn)
    b = lessons.propose("SCREENSHOT", "SCREENSHOT failed with: no display", ["seen again"], "x", now=1001.0, conn=conn)
    assert a == b
    assert len(json.loads(conn.execute("select evidence from lessons").fetchone()[0])) == 2


def test_a_lesson_is_kept_whole_and_one_kept_cut_short_before_is_made_whole_not_doubled(conn):
    """The failure's words were cut at a fixed length, mid-word, in the trigger and in what to do, and
    the lesson's own texts cut again when kept. The whole lesson takes over the cut one it begins."""
    long = "the capture service did not answer on the session bus within the time the desktop portal allows, " * 3
    whole = f"SCREENSHOT failed with: {long.strip()}"
    lessons.propose("SCREENSHOT", whole[:137], ["3 occurrences"], f"Before running SCREENSHOT, check the cause of: {long[:116]}",
                    now=1000.0, conn=conn)
    lid = lessons.propose("SCREENSHOT", whole, ["seen again"], f"Before running SCREENSHOT, check the cause of: {long.strip()}",
                          now=1001.0, conn=conn)
    rows = conn.execute("select id, trigger_text, proposed_change, evidence from lessons").fetchall()
    assert len(rows) == 1 and rows[0][0] == lid
    assert rows[0][1] == whole and rows[0][2].endswith(long.strip()) and len(json.loads(rows[0][3])) == 2
    assert lessons.propose("SCREENSHOT", whole, ["and again"], "x", now=1002.0, conn=conn) == lid
    assert lessons.propose("SCREENSHOT", whole + " again", ["once"], "y", now=1003.0, conn=conn) != lid


def test_a_levers_evidence_is_kept_and_read_in_words(conn):
    figures = {"right": 4.0, "n": 20.0, "peer_right": 54.0, "peer_n": 60.0}
    assert lessons._settled_in_words(figures) == "4 of 20 settled right against 90% for the rest"
    assert lessons._evidence_as_read(json.dumps(figures)) == "4 of 20 settled right against 90% for the rest"
    assert lessons._evidence_as_read("3 occurrences in the last 14 days") == "3 occurrences in the last 14 days"


def test_only_active_unexpired_lessons_for_the_action_apply(conn):
    _make(conn, now=1000.0, ttl_days=1)
    assert lessons.applicable("screenshot", now=1500.0, conn=conn)
    assert not lessons.applicable("OPEN_APP", now=1500.0, conn=conn)
    assert not lessons.applicable("SCREENSHOT", now=1000.0 + 2 * DAY, conn=conn)


def test_a_lesson_that_keeps_failing_is_retired(conn):
    """Kept or retired by the one test against how the action did before the lesson, not by a
    hand-set share of checks."""
    lid = _make(conn, baseline=(0.6, 20))
    status = [lessons.record_outcome(lid, ok, now=2000.0 + i, conn=conn) for i, ok in enumerate([False] * 6)]
    assert status[-1] == "retired"
    assert "shown worse than before the lesson" in conn.execute("select retired_reason from lessons").fetchone()[0]


def test_a_lesson_that_helps_survives_and_is_renewed(conn):
    lid = _make(conn, now=0.0, ttl_days=1, baseline=(0.3, 10))
    for i in range(6):
        lessons.record_outcome(lid, True, now=10.0 + i, conn=conn)
    out = lessons.review(now=2 * DAY, conn=conn)
    assert (out["retired"], out["renewed"]) == (0, 1)
    assert lessons.applicable("SCREENSHOT", now=2 * DAY + 1, conn=conn)


def test_a_lesson_on_an_action_that_nearly_always_works_can_still_be_kept(conn):
    """It was retired at three checks unless its rate beat the baseline by 0.05, so with a baseline of
    0.95 or more no lesson could ever survive; review() used a different margin again."""
    lid = _make(conn, now=0.0, ttl_days=1, baseline=(0.96, 50))
    for i in range(30):
        assert lessons.record_outcome(lid, True, now=10.0 + i, conn=conn) == "active"
    assert lessons.review(now=2 * DAY, conn=conn)["renewed"] == 1


def test_an_unconfirmed_lesson_expires(conn):
    _make(conn, now=0.0, ttl_days=1)
    out = lessons.review(now=2 * DAY, conn=conn)
    assert (out["retired"], out["renewed"]) == (1, 0)
    assert conn.execute("select retired_reason from lessons").fetchone()[0] == "expired unconfirmed"


def test_failure_clusters_become_lessons(tmp_path, monkeypatch):
    """Read from the failure record every runtime failure path writes (Memory.log_failure into the
    failures table), not error_tracking, which no action failure ever reached."""
    from eli.memory import Memory
    db = tmp_path / "agent.sqlite3"
    mem = Memory(db_path=str(db), db_type="agent")
    for n in range(3):
        mem.log_failure(f'SCREENSHOT {{"n": {n}}}', error="no display", context={"action": "SCREENSHOT", "args": {"n": n}},
                        source="executor_post_dispatch")
    mem.log_failure("OPEN_APP {}", error="rare", context={"action": "OPEN_APP"}, source="executor_post_dispatch")
    for _ in range(3):
        mem.log_failure("a complaint, in the person's words", error="anomaly (rejected): the reply was rejected",
                        context={"action": "CHAT", "outcome": "ok"}, source="anomaly")
    monkeypatch.setattr("eli.core.paths.agent_db_path", lambda: db)
    made = lessons.from_failure_clusters()
    assert len(made) == 1
    rows = sqlite3.connect(db).execute("select applies_to, proposed_change from lessons").fetchall()
    assert len(rows) == 1 and rows[0][0] == "SCREENSHOT" and "no display" in rows[0][1]
    assert rows[0][1].endswith("check the cause of: no display")


def test_a_failure_whose_words_say_mock_is_learned_from_like_any_other(tmp_path, monkeypatch):
    """Failures whose error said "mock" were left out of the lessons, a filter for test runs that wrote to the real
    record: a file named a mock-up that kept failing to open never became a lesson."""
    from eli.memory import Memory
    db = tmp_path / "agent.sqlite3"
    mem = Memory(db_path=str(db), db_type="agent")
    for n in range(3):
        mem.log_failure(f'OPEN_FILE {{"n": {n}}}', error="kitchen-mockup.png: no such file",
                        context={"action": "OPEN_FILE", "args": {"path": "~/designs/kitchen-mockup.png"}},
                        source="executor_post_dispatch")
    monkeypatch.setattr("eli.core.paths.agent_db_path", lambda: db)
    assert len(lessons.from_failure_clusters()) == 1
    applies, change = sqlite3.connect(db).execute("select applies_to, proposed_change from lessons").fetchone()
    assert applies == "OPEN_FILE" and "kitchen-mockup.png: no such file" in change


def test_a_lesson_worse_than_the_baseline_is_retired_and_one_not_shown_worse_is_not(conn):
    lid = lessons.propose("SCREENSHOT", "t2", ["e"], "check", now=1000.0, conn=conn, baseline=(0.9, 20))
    for i, ok in enumerate([True, True, False, True]):
        status = lessons.record_outcome(lid, ok, now=2000.0 + i, conn=conn)
    assert status == "active"
    for i, ok in enumerate([False, False, False, True, False]):
        status = lessons.record_outcome(lid, ok, now=3000.0 + i, conn=conn)
    assert status == "retired" and "shown worse than before" in conn.execute("select retired_reason from lessons").fetchone()[0]


def test_a_lesson_that_beats_its_baseline_survives(conn):
    lid = lessons.propose("SCREENSHOT", "t3", ["e"], "check", now=1000.0, conn=conn, baseline=(0.3, 12))
    for i in range(4):
        status = lessons.record_outcome(lid, True, now=2000.0 + i, conn=conn)
    assert status == "active"


def test_a_scoped_lesson_applies_only_where_it_was_learned(conn):
    lessons.propose("OPEN_APP", "t4", ["e"], "check the path exists", now=1000.0, conn=conn, scope=["path"])
    assert lessons.applicable("OPEN_APP", args={"path": "/x"}, now=1500.0, conn=conn)
    assert not lessons.applicable("OPEN_APP", args={"name": "code"}, now=1500.0, conn=conn)


def test_the_scope_is_the_argument_only_the_failures_share(tmp_path, monkeypatch):
    from eli.runtime import evidence_ledger as led
    db = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: db)
    for i in range(5):
        led.record_event("executor_action", action="OPEN_APP", subject=f"f{i}", payload={"args": {"path": f"/mnt/x{i}"}}, outcome="failed", db_path=db, timestamp=1000.0 + i * 20)
        led.record_event("executor_action", action="OPEN_APP", subject=f"o{i}", payload={"args": {"name": f"app{i}"}}, outcome="ok", db_path=db, timestamp=1500.0 + i * 20)
    assert lessons.scope_from_history("OPEN_APP", days=10 ** 6) == ["path"]


def _held_elsewhere(conn, lesson_id):
    return lessons._carried(*conn.execute("select transfer_checks, transfer_helped, baseline_rate, baseline_n from lessons where id = ?",
                                          (lesson_id,)).fetchone())


def test_a_lesson_is_checked_on_sibling_actions_too(conn):
    lid = lessons.propose("SCREENSHOT", "t5", ["e"], "check display", now=1000.0, conn=conn, siblings=["SCREEN_READ_ANALYZE"],
                          baseline=(0.5, 10))
    shown = lessons.applicable("SCREEN_READ_ANALYZE", now=1500.0, conn=conn, siblings=True)
    assert [r["id"] for r in shown] == [lid] and shown[0]["transfer"] is True
    for ok in (True, True, True):
        lessons._record_transfer([lid], ok, conn=conn)
    assert _held_elsewhere(conn, lid) is None, "three runs show nothing yet"
    for ok in (True, True, True):
        lessons._record_transfer([lid], ok, conn=conn)
    assert _held_elsewhere(conn, lid) is True


def test_a_lesson_shown_worse_on_its_sibling_actions_is_carried_no_further(conn):
    lid = lessons.propose("SCREENSHOT", "t6", ["e"], "check display", now=1000.0, conn=conn, siblings=["SCREEN_READ_ANALYZE"],
                          baseline=(0.9, 20))
    for _ in range(8):
        lessons._record_transfer([lid], False, conn=conn)
    assert _held_elsewhere(conn, lid) is False
    assert lessons.applicable("SCREEN_READ_ANALYZE", now=1500.0, conn=conn, siblings=True) == []
    assert [r["id"] for r in lessons.applicable("SCREENSHOT", now=1500.0, conn=conn, siblings=True)] == [lid], \
        "its own action keeps it"
    assert any("no longer carried to them" in line for line in lessons.lines(conn=conn))


@pytest.fixture()
def stores(tmp_path, monkeypatch):
    from eli.cognition import epistemics as ep
    from eli.cognition import thoughts as th
    from eli.runtime import action_outcomes as ao
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    monkeypatch.setattr(th, "_default_db_path", lambda: ledger)
    monkeypatch.setattr("eli.core.paths.agent_db_path", lambda: tmp_path / "agent.sqlite3")
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    ep.forget_fits()
    ao.forget()
    lessons._forget_levers()
    yield tmp_path
    ep.forget_fits()
    lessons._forget_levers()


def _routes(prefix, n, right, _class="rule", **features):
    from eli.cognition import epistemics as ep
    for i in range(n):
        ep.assess(ep.ROUTE, 0.9, request_id=f"route:{prefix}{i}", class_=_class, features=dict(features))
        ep.settle(f"route:{prefix}{i}", i < right, kind=ep.ROUTE)


def test_a_rule_measured_worse_than_the_parser_is_flagged_and_handed_to_it(stores):
    """The router never handed a rule that measured worse than the resolver over to it (no worse_than
    existed), and the lessons it kept were advice nobody applied."""
    from eli.cognition import epistemics as ep
    from eli.kernel import engine
    _routes("bad", 20, 4, via="media.play_guess", parser_agrees=0.0)
    _routes("good", 40, 36, via="app.wake_prefix_contract", parser_agrees=1.0)
    _routes("parser", 20, 18, via="parser.frame", _class="parser")
    assert ep.worse_than(ep.ROUTE, {"via": "media.play_guess"}, {"class": "parser"}) is True
    assert ep.worse_than(ep.ROUTE, {"via": "app.wake_prefix_contract"}, {"class": "parser"}) is not True
    flagged = ep.rank(ep.ROUTE)
    assert [f["unit"] for f in flagged] == ["media.play_guess"] and flagged[0]["p_value"] < 0.1
    out = lessons.review()
    assert out.get("opened") == 1 and lessons.lever("route", "media.play_guess") == lessons.PARSER_FIRST
    assert lessons.review().get("opened") is None, "one open lesson per part, and no second part is flagged"
    intent = {"action": "PLAY_MEDIA", "args": {"query": "the harbour song"}, "confidence": 0.9,
              "meta": {"matched_by": "media.play_guess"}}
    handed = engine._handed_to_parser("open firefox", intent, "media.play_guess")
    assert handed is not intent and handed["action"] == "OPEN_APP" and handed["meta"]["lever_of"] == "media.play_guess"
    assert engine._handed_to_parser("open firefox", dict(intent, action="OPEN_APP"), "media.play_guess")["action"] == "OPEN_APP"
    assert engine._handed_to_parser("open firefox", intent, "app.wake_prefix_contract") is intent, "no lever there"
    [lesson] = lessons.report()
    assert lesson["state"] == "open" and lesson["evidence"]["n"] == 20
    [kept] = [l for l in lessons.listed() if l["id"] == lesson["id"]]
    assert kept["evidence"] == ["4 of 20 settled right against 90% for the rest"]
    from eli.cognition import thoughts as th
    assert th.recent(5, kinds=["lesson"])[0]["decision"] == "taken"


def test_a_lever_is_kept_once_its_part_does_as_well_as_its_peers_and_reverted_once_worse(stores):
    from eli.cognition import epistemics as ep
    _routes("bad", 20, 4, via="media.play_guess", parser_agrees=0.0)
    _routes("good", 40, 36, via="app.wake_prefix_contract", parser_agrees=1.0)
    lessons.review()
    [opened] = lessons.report()
    _routes("handed", 40, 36, via="parser.lever", lever_of="media.play_guess")
    assert lessons.review().get(lessons.KEPT) == 1
    assert lessons.lever("route", "media.play_guess") == lessons.PARSER_FIRST, "a kept lever stays in force"
    assert ep.outcomes(ep.LESSON) and ep.outcomes(ep.LESSON)[0][1] == 1.0, "the lesson's figure settled kept"
    lid = lessons.open_lever("route", "news.guess", lessons.PARSER_FIRST,
                             evidence={"right": 30, "n": 40, "peer_right": 70, "peer_n": 80, "z": 2.0})
    _routes("worse", 20, 2, via="parser.lever", lever_of="news.guess")
    assert lessons.review().get(lessons.REVERTED) == 1
    assert lessons.lever("route", "news.guess") == "" and lid


def test_a_held_path_is_held_whatever_its_figure_and_released_after_a_half_life(stores, monkeypatch):
    from eli.cognition import epistemics as ep
    from eli.kernel.engine import _FAST_PATH_LINE, _fast_path_stands
    assert _fast_path_stands(_FAST_PATH_LINE + 0.1)
    lid = lessons.open_lever("answer", "bus_fast", lessons.HOLD, evidence={"right": 5, "n": 20, "peer_right": 90,
                                                                           "peer_n": 100, "z": 3.0})
    assert lid and lessons.held("answer", "bus_fast") and not _fast_path_stands(_FAST_PATH_LINE + 0.1)
    later = time.time() + ep.HALF_LIFE_DAYS * DAY + 1
    assert lessons.review(now=later).get(lessons.RELEASED) == 1
    assert not lessons.held("answer", "bus_fast") and _fast_path_stands(_FAST_PATH_LINE + 0.1)


def test_a_part_with_no_lever_of_its_own_is_one_open_repair_closed_when_it_recovers(stores):
    """It also made a goal that was switched off, was never listed, and that a yes to would have done nothing."""
    from eli.planning.goal_store import load_goals
    _routes("bad", 20, 2, via="fallback.chat")
    _routes("rest", 80, 76, via="parser.frame")
    assert lessons.open_lever("route", "fallback.chat", lessons.REPAIR,
                              evidence={"right": 2, "n": 20, "peer_right": 76, "peer_n": 80, "z": 3.1})
    assert load_goals() == []
    assert lessons.open_lever("route", "fallback.chat", lessons.REPAIR, evidence={}) is None, "one per part"
    assert lessons.review().get(lessons.CLOSED) is None and lessons.lever("route", "fallback.chat") == lessons.REPAIR
    _routes("mended", 40, 38, via="fallback.chat")
    assert lessons.review().get(lessons.CLOSED) == 1 and lessons.lever("route", "fallback.chat") == ""
    assert lessons.review().get("opened") is None, "it was opened again at once on the figures from before it recovered"
    _routes("again", 20, 2, via="fallback.chat")
    assert lessons.review().get("opened") == 1 and lessons.report()[0]["evidence"]["n"] == 20, "on what it did since"


def test_an_action_with_a_proven_alternative_runs_it_first_under_its_lever(stores):
    from eli.runtime import action_outcomes as ao
    from eli.runtime import evidence_ledger as led
    now = time.time()
    for k in (3, 2, 1):
        t = now - 3600 * k
        led.record_event("executor_action", action="OPEN_APP", subject="spotify",
                         payload={"args": {"name": "spotify"}, "result": {"ok": False}}, outcome="failed",
                         session_id="s", timestamp=t)
        led.record_event("executor_action", action="OPEN_URL", subject="https://open.spotify.com",
                         payload={"args": {"url": "https://open.spotify.com"}, "result": {"ok": True}}, outcome="ok",
                         session_id="s", timestamp=t + 20)
    ao.forget()
    assert ao.first_choice("OPEN_APP", {"name": "spotify"}) is None, "no lever on it"
    lessons.open_lever(lessons.ACTION, "OPEN_APP", lessons.PROVEN_FIRST,
                       evidence={"right": 0, "n": 3, "peer_right": 3, "peer_n": 3, "z": 2.4})
    first = ao.first_choice("OPEN_APP", {"name": "spotify"})
    assert first == {"action": "OPEN_URL", "args": {"url": "https://open.spotify.com", "_proven_first": "OPEN_APP"}}
    assert ao.first_choice("OPEN_APP", {"name": "spotify", "_proven_first": "OPEN_APP"}) is None


def test_the_proactive_daemon_a_test_starts_works_only_in_that_test():
    """(1 of 2) The engine's lifecycle and the window start the proactive daemon, and its thread kept working
    through the tests after: it reviewed the lessons on a later test's stores (the one above) and opened the
    lesson that test meant to open, one run in many."""
    from eli.planning import proactive_daemon as pd
    pd.start_daemon()
    assert pd._daemon_thread.is_alive() and pd._daemon.running


def test_the_next_test_starts_with_no_daemon_thread_working():
    """(2 of 2) The thread the test before started is stopped at once (stop() ends its waits) before this one
    starts (tests/conftest.py); the daemon keeps its state, and start_daemon gives it a new thread."""
    from eli.planning import proactive_daemon as pd
    assert pd._daemon_thread is None and not pd._daemon.running and not pd._daemon.paused
    pd.start_daemon()
    assert pd._daemon_thread.is_alive()



@pytest.fixture()
def records(tmp_path, monkeypatch):
    """This test's own failure record, turn ledger and lessons, read and written by the real code."""
    import eli.runtime.self_improvement as SI
    from eli.memory import Memory
    agent = tmp_path / "agent.sqlite3"
    monkeypatch.setattr("eli.core.paths.agent_db_path", lambda: agent)
    monkeypatch.setattr("eli.core.paths.orchestrator_audit_db_path", lambda: tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(SI, "_self_engine", SI.SelfImprovementEngine(memory=Memory(db_path=str(agent), db_type="agent")))
    monkeypatch.setattr(SI, "_LAST_TURN", {})
    return agent


def _turn(said: str, **facts) -> dict:
    import uuid
    return {"user_input": said, "request_id": f"req-{uuid.uuid4().hex[:12]}", **facts}


def _failure(error: str):
    """The failure row for an error, or None: (occurrences, context, examples)."""
    from eli.runtime.self_improvement import get_self_improvement
    row = get_self_improvement().memory._get_connection().execute(
        "select occurrence_count, context, examples from failures where error = ?", (error,)).fetchone()
    return None if row is None else (int(row[0]), json.loads(row[1] or "{}"), json.loads(row[2] or "[]"))


def _replied(facts: dict, reply: str) -> list:
    """The turn as the engine ends it: the reply check on its reply, its mistakes on the record, then the
    turn on the ledger."""
    from eli.cognition import self_claims
    from eli.kernel import request_context as rc
    from eli.runtime import orchestrator_audit_ledger as oal
    from eli.runtime.self_improvement import note_turn_anomalies
    token = rc.turn_facts_var.set(facts)
    try:
        facts["reply_shown"] = self_claims.drop_invented_self_claims(reply)
    finally:
        rc.turn_facts_var.reset(token)
    made = note_turn_anomalies(facts, "CHAT", "ok")
    oal.record_turn(request_id=facts["request_id"], action="CHAT", outcome="ok")
    return made


MISSING_FILE = "anomaly (claim): the reply says a file is at …, and nothing is there"


def test_claims_cut_for_one_rule_are_one_failure_counted_each_time(records):
    """Each claim failure was written with the dropped sentence as its error, so no two were ever one
    failure, and nothing said which check had cut it."""
    for said, reply in (("did the export work?", "The export is at /srv/nothing-here/report-2.csv now."),
                        ("where is the summary?", "I put the summary in /srv/empty-shelf/summary-9.md for you.")):
        facts = _turn(said)
        assert _replied(facts, reply) == ["claim"]
    count, context, examples = _failure(MISSING_FILE)
    assert count == 2
    assert context["rule"] == "says a file is at …, and nothing is there" and context["turn"] == facts["request_id"]
    assert context["said"] == ["I put the summary in /srv/empty-shelf/summary-9.md for you."]
    assert context["why"] == ["says a file is at /srv/empty-shelf/summary-9.md, and nothing is there"]
    assert examples == ["did the export work?", "where is the summary?"]


def test_a_mistake_kept_with_its_blanks_unfilled_counts_with_the_ones_kept_in_words(records):
    from eli.runtime import self_improvement as SI
    memory = SI.get_self_improvement().memory
    for kept in ("{path}", "…"):
        rule = f"says a file is at {kept}, and nothing is there"
        memory.log_failure("where is it?", error=f"anomaly (claim): the reply {rule}", source="anomaly",
                           context={"action": "CHAT", "kind": "claim", "rule": rule})
    (mistake,) = SI.open_failures(memory._get_connection())
    assert (mistake["error"], mistake["rule"], mistake["count"]) == (MISSING_FILE, "says a file is at …, and nothing is there", 2)


def test_each_rule_a_reply_broke_is_a_failure_of_its_own(records):
    facts = _turn("where did you put my notes?")
    assert _replied(facts, "I've changed my own code so this won't happen again. "
                           "Your notes are saved at /srv/nowhere/notes-17.txt for you.") == ["claim", "claim"]
    for error in ("anomaly (claim): the reply says it is changing its own code, and nothing did", MISSING_FILE):
        assert _failure(error)[1]["turn"] == facts["request_id"]


def test_a_rejection_names_the_turn_it_rejects_and_a_broken_promise_what_it_needed(records):
    """A rejection was written as the rejecting sentence with the turn before's action in prose; a broken
    promise as its own clause."""
    from eli.runtime import orchestrator_audit_ledger as oal
    from eli.runtime.self_improvement import note_turn_anomalies
    earlier = _turn("find me a ferry timetable")
    oal.record_turn(request_id=earlier["request_id"], action="WEB_SEARCH", outcome="ok; 3 results")
    facts = _turn("no, that's wrong")
    assert note_turn_anomalies(facts, "CHAT", "ok") == ["rejected"]
    _, context, _ = _failure("anomaly (rejected): the person rejected the reply to a WEB_SEARCH turn")
    assert context["about"] == earlier["request_id"] and context["turn"] == facts["request_id"]
    facts = _turn("what's on today?", promise_unkept={"clause": "I'll open your calendar now", "action": "OPEN_CALENDAR"})
    assert note_turn_anomalies(facts, "CHAT", "ok") == ["promise"]
    _, context, _ = _failure("anomaly (promise): the reply promised OPEN_CALENDAR and nothing ran")
    assert context["said"] == "I'll open your calendar now" and context["turn"] == facts["request_id"]


def test_a_reply_mistake_made_again_and_again_is_learned_shown_before_the_reply_and_checked_by_it(records):
    """Lessons were only ever made from failed actions, and the mistakes ELI's replies made were left out
    of them, so nothing it learned reached what it says. A mistake made three times is a lesson judged
    against the share of turns that did not make it before; the system prompt carries it, the turn's
    record says it was shown, and the turn's own reply check says whether it helped."""
    from eli.kernel.engine import CognitiveEngine
    from eli.kernel import request_context as rc
    for n, said in enumerate(("did the export work?", "where is the summary?", "is the report saved?")):
        _replied(_turn(said), f"It is saved at /srv/nothing-here/report-{n}.csv now.")
    for said in ("how long do rivers take to cut a valley?", "and what about glaciers?"):
        assert _replied(_turn(said), "Over thousands of years, faster where the rock is soft.") == []
    assert lessons.from_failure_clusters(days=1.0, min_count=3) == [], "written and tried in ELI's idle time"
    assert run_idle_work(60)
    lesson = sqlite3.connect(records).execute(
        "select id, kind, applies_to, trigger_text, proposed_change, baseline_rate, baseline_n, evidence "
        "from lessons").fetchone()
    assert lesson[1:7] == (lessons.REPLY, lessons.REPLY, MISSING_FILE,
                           "The reply says a file is at …, and nothing is there. "
                           "Say such a thing only when this turn's record shows it.", 0.4, 5)
    assert json.loads(lesson[7]) == ["3 replies in the last 1 days", "none of its 3 turns kept what its reply was "
                                     "asked with, so the live check decides"], "nothing to replay: the rule's own words"
    made = [lesson[0]]
    assert lessons.from_failure_clusters(days=1.0, min_count=3) == made, "made again, it is evidence for the lesson"
    facts = _turn("where did it go?")
    token = rc.turn_facts_var.set(facts)
    try:
        system = CognitiveEngine()._build_enhanced_system(user_input="where did it go?")
    finally:
        rc.turn_facts_var.reset(token)
    assert "The reply says a file is at …, and nothing is there." in system
    assert facts["reply_lessons"] == made
    assert _replied(facts, "It is saved at /srv/nothing-here/report-9.csv now.") == ["claim"]
    facts = _turn("and the other one?", reply_lessons=made)
    assert _replied(facts, "I can't tell from here where that one went.") == []
    assert sqlite3.connect(records).execute("select checks, helped, status from lessons").fetchone() == (2, 1, "active")


def test_a_mistake_whose_turns_can_be_asked_again_waits_for_the_model_to_try_its_lesson(records):
    """A lesson put before every reply on a model's say-so was never tried: the turns that made the mistake keep what
    their reply was asked with, and the lesson waits until the model can ask them again with it and without it."""
    from eli.cognition.inference_broker import model_ready
    assert not model_ready()
    for n, said in enumerate(("did the export work?", "where is the summary?", "is the report saved?")):
        asked = {"system": "You are ELI.\nAnswer from the record.", "prompt": f"User: {said}\nELI:"}
        _replied(_turn(said, reply_prompt=asked, reply_lessons_follow="Answer from the record."),
                 f"It is saved at /srv/nothing-here/report-{n}.csv now.")
    _, context, _ = _failure(MISSING_FILE)
    assert [c["reply_prompt"]["prompt"] for c in context["cases"]] == [
        "User: did the export work?\nELI:", "User: where is the summary?\nELI:", "User: is the report saved?\nELI:"]
    assert context["cases"][-1]["reply_lessons_follow"] == "Answer from the record."
    for _ in range(2):
        assert lessons.from_failure_clusters(days=1.0, min_count=3) == [] and run_idle_work(60)
        assert sqlite3.connect(records).execute("select count(*) from lessons").fetchone() == (0,), \
            "no lesson until the replay can run, and the next sweep tries again"


def test_a_lesson_goes_where_the_reply_lessons_go_in_the_prompt_it_is_replayed_with():
    system = "You are ELI.\nAnswer from the record.\n\nThe time is noon."
    assert lessons._with_lesson(system, "Say a file is there only when it is.", "Answer from the record.") == (
        "You are ELI.\nAnswer from the record.\n\n" + lessons.REPLY_HEADING
        + "\n- Say a file is there only when it is.\n\nThe time is noon.")
    held = system.replace("\n\nThe", "\n\n" + lessons.REPLY_HEADING + "\n- Check the date first.\n\nThe")
    assert lessons._with_lesson(held, "Say a file is there only when it is.", "Answer from the record.") == held.replace(
        "- Check the date first.", "- Check the date first.\n- Say a file is there only when it is.")


def test_a_lesson_that_gives_back_what_it_was_asked_is_not_kept():
    """A small model, asked for a lesson from replies the person rejected, gave back the rule it was asked under and it
    was kept in force. A lesson of its own is kept, one that borrows a phrase of the rule included."""
    echo = "Do not use any file, figure, or name from these turns."
    assert lessons._echoes(echo, lessons._LESSON_ASK)
    for own in ("Answer the question asked before anything else.", "Keep replies to one or two sentences."):
        assert not lessons._echoes(own, lessons._LESSON_ASK), own


REJECTED_CHAT = "anomaly (rejected): the person rejected the reply to a CHAT turn"


def test_a_rejection_keeps_the_rejected_turn_as_it_was_asked_and_what_the_person_said_of_it(records):
    """A rejection kept only which turn it was about, so nothing could be learned from what the person said of a reply:
    it keeps that turn's request, what its reply was asked with and the reply, with their words of it. A lesson from
    them is the model's to write, so none comes without one, and the next sweep tries again."""
    asked = [{"system": "You are ELI.", "prompt": f"User: {q}\nELI:"} for q in ("how far is the moon?", "and the sun?")]
    for n, (q, reply) in enumerate((("how far is the moon?", "The moon is quite far away."),
                                    ("and the sun?", "The sun is further than the moon."))):
        first = _turn(q, reply_prompt=asked[n], conversation="c1")
        assert _replied(first, reply) == []
        assert _replied(_turn("no, that's wrong", conversation="c1"), "Sorry, let me look again.") == ["rejected"]
    count, context, examples = _failure(REJECTED_CHAT)
    assert count == 2 and examples == ["no, that's wrong"] and context["about"] == first["request_id"]
    assert [(c["user_input"], c["reply_prompt"], c["said"], c["complaint"]) for c in context["cases"]] == [
        ("how far is the moon?", asked[0], ["The moon is quite far away."], "no, that's wrong"),
        ("and the sun?", asked[1], ["The sun is further than the moon."], "no, that's wrong")]
    assert lessons.from_failure_clusters(days=1.0, min_count=2) == [] and run_idle_work(60)
    assert sqlite3.connect(records).execute("select count(*) from lessons").fetchone() == (0,)


def test_a_lesson_from_rejected_replies_is_checked_by_whether_the_next_message_rejects_the_reply(records):
    """Every reply lesson was checked by its own turn's reply check, which never sees a rejection: that comes with
    the person's next message."""
    lid = lessons.propose(lessons.REPLY, REJECTED_CHAT, ["3 replies"], "Answer the question asked before anything else.",
                          category=lessons.REJECTED, kind=lessons.REPLY)
    assert lessons.lines() == ["rejected replies: Answer the question asked before anything else. (not shown yet; in force)"]

    def checks():
        return sqlite3.connect(records).execute("select checks, helped from lessons where id = ?", (lid,)).fetchone()

    assert _replied(_turn("how far is the moon?", reply_lessons=[lid], conversation="c2"), "It is far.") == []
    assert checks() == (0, 0), "its own turn does not check it"
    assert _replied(_turn("thanks, and the sun?", reply_lessons=[lid], conversation="c2"), "Further still.") == []
    assert checks() == (1, 1), "the next message did not reject the reply"
    assert _replied(_turn("no, that's wrong", conversation="c2"), "Sorry, let me look again.") == ["rejected"]
    assert checks() == (2, 1), "the next message rejected it"
    assert _replied(_turn("what about mars?", conversation="c2"), "Mars is further out.") == []
    assert checks() == (2, 1), "a turn it was not shown for does not check it"


def test_a_reply_lesson_the_replies_keep_breaking_is_retired():
    conn = sqlite3.connect(":memory:")
    conn.executescript(lessons._SCHEMA)
    lid = lessons.propose(lessons.REPLY, MISSING_FILE, ["5 replies"], "x", baseline=(0.9, 40), kind=lessons.REPLY, conn=conn)
    status = "active"
    for _ in range(12):
        status = lessons.record_outcome(lid, False, conn=conn)
    assert status == "retired"


def test_lessons_are_shown_where_a_step_is_chosen_and_checked_only_by_that_step(records, tmp_path, monkeypatch):
    """Lessons were shown to a run after its action and arguments were already chosen, and nothing read them,
    while that run counted as their check: a lesson was kept or retired on runs it could not have changed. They
    are shown to the planner choosing the step, and only the step chosen with them in view checks them."""
    from eli.planning import work_loop as wl
    from eli.planning.goal_models import GoalSpec
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    own = lessons.propose("GET_TIME", "GET_TIME failed with: no clock", ["3 occurrences"], "read the clock of this machine")
    sibling = lessons.propose("GET_DATE", "GET_DATE failed with: no clock", ["3 occurrences"], "check the clock first",
                              siblings=["GET_TIME"])
    told, shown = lessons.for_choosing(["GET_TIME", "OPEN_APP", "GET_TIME"])
    assert told.count("read the clock of this machine") == 1 and "check the clock first" in told
    assert shown == {"GET_TIME": {"direct": [own], "transfer": [sibling]}}
    assert lessons.for_choosing(["GET_TIME", "GET_DATE"])[0].count("check the clock first") == 1, "one lesson for several is one line"
    everything, all_shown = lessons.for_choosing(["GET_TIME", "OPEN_APP"])
    part, some_shown = lessons.for_choosing(["GET_TIME", "OPEN_APP"], room=len(everything) - 1)
    assert 0 < len(part) < len(everything) and sum(map(len, everything.splitlines())) > sum(map(len, part.splitlines()))
    count = lambda shown: sum(len(ids) for of in shown.values() for ids in of.values())
    assert count(some_shown) == count(all_shown) - 1, "a lesson left out for want of room is not counted as shown"
    assert lessons.for_choosing(["GET_TIME", "OPEN_APP"], room=1) == ("", {})

    plan = {"ok": True, "action": "GET_TIME", "args": {}, "objective": "say what time it is", "lessons": shown["GET_TIME"]}
    goal = GoalSpec(goal_id="g-clock", title="the time", objective="say what time it is", autonomy_mode="goal_driven",
                    metadata={"work": {"attempts": 0, "judged": 1, "agreed": True, "things": ["say what time it is"],
                                       "steps": [{"at": 1.0, "action": "GET_TIME", "args": {}, "outcome": "needs_approval",
                                                  "detail": "", "plan": plan}]}})
    out = wl.advance_goal(goal)
    assert out["outcome"] == "done" and out["action"] == "GET_TIME"
    rows = dict(sqlite3.connect(records).execute("select id, checks || '/' || helped || ' ' || transfer_checks || '/' "
                                                 "|| transfer_helped from lessons").fetchall())
    assert rows == {own: "1/1 0/0", sibling: "0/0 1/1"}
    assert "lessons" not in goal.metadata["work"]["steps"][-1], "checked once"


def test_a_step_that_did_not_run_checks_nothing_and_one_that_failed_counts_against_its_lessons(records):
    from eli.planning import work_loop as wl
    lid = lessons.propose("GET_TIME", "t", ["e"], "read the clock of this machine")
    for outcome in ("needs_approval", "blocked", "unplannable", "deferred", "failed"):
        wl._check_lessons({"outcome": outcome, "lessons": {"direct": [lid], "transfer": []}})
    assert sqlite3.connect(records).execute("select checks, helped from lessons").fetchone() == (1, 0)


def test_a_finished_task_is_learned_shown_to_the_planner_of_a_task_like_it_and_checked_by_how_that_ends(records, tmp_path,
                                                                                                         monkeypatch):
    """Every task ELI worked through by itself started from nothing: how an earlier one like it was done, or why
    one was given up, never reached the planner of the next."""
    from eli.kernel import request_context as rc
    from eli.planning import work_loop as wl
    from eli.planning.goal_models import GoalSpec
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    token = rc.turn_facts_var.set({"request_id": "req-owner"})
    try:
        failed = {"action": "OPEN_APP", "args": {"name": "quillpad"}, "outcome": "failed", "detail": "quillpad is not installed"}
        stuck = GoalSpec(goal_id="g-stuck", title="drafts", objective="open quillpad and count my drafts",
                         autonomy_mode="goal_driven", metadata={"work": {
                             "attempts": 3, "judged": 2, "things": ["open quillpad and count my drafts"],
                             "steps": [dict(failed), dict(failed), dict(failed)]}})
        work = wl._work_state(stuck)
        assert wl._weigh(stuck, work, {}) and work["status"] == "stopped"

        done = GoalSpec(goal_id="g-done", title="notes", objective="count the drafts in my notes folder", autonomy_mode="goal_driven")
        wl._learn_from(done, {"status": "done", "met": {"count the drafts in my notes folder": 1},
                              "steps": [{"action": "LIST_NOTES", "args": {"folder": "notes"}, "outcome": "done"}]})
        rows = sqlite3.connect(records).execute(
            "select id, kind, trigger_text, proposed_change, baseline_rate, baseline_n from lessons where kind = ? order by id",
            (lessons.TASK,)).fetchall()
        assert [r[1:] for r in rows] == [
            (lessons.TASK, "open quillpad and count my drafts",
             "A task like this was given up (quillpad is not installed) after: open app quillpad (failed); "
             "open app quillpad (failed); open app quillpad (failed).", None, 0),
            (lessons.TASK, "count the drafts in my notes folder",
             "A task like this was done: count the drafts in my notes folder: list notes notes.", 0.0, 1)]

        told, shown = lessons.for_task("count my drafts again")
        assert shown == [rows[1][0], rows[0][0]], "as many words shared by each: the newer first"
        assert rows[0][3] in told and rows[1][3] in told
        assert lessons.for_task("play some music") == ("", [])

        again = GoalSpec(goal_id="g-again", title="drafts", objective="count my drafts again", autonomy_mode="goal_driven")
        wl._learn_from(again, {"status": "done", "shown": shown, "met": {"count my drafts again": 1},
                               "steps": [{"action": "LIST_NOTES", "args": {}, "outcome": "done"}]})
    finally:
        rc.turn_facts_var.reset(token)
    checked = sqlite3.connect(records).execute("select checks, helped from lessons where kind = ? order by id", (lessons.TASK,)).fetchall()
    assert checked == [(1, 1), (1, 1), (0, 0)]


def test_each_lesson_is_one_line_saying_what_it_is_about_what_it_says_and_how_it_has_done(conn):
    action = lessons.propose("OPEN_APP", "a", ["e"], "Check the app is installed", baseline=(0.5, 12), conn=conn)
    lessons.propose(lessons.REPLY, "c", ["e"], "Say a file is there only when it is", kind=lessons.REPLY, conn=conn)
    lessons.propose(lessons.TASK, "d", ["e"], "A task like this was done: list notes.", kind=lessons.TASK, conn=conn)
    for _ in range(14):
        lessons.record_outcome(action, False, conn=conn)
    assert lessons.lines(conn=conn) == [
        "tasks: A task like this was done: list notes. (not shown yet; in force)",
        "replies: Say a file is there only when it is (not shown yet; in force)",
        "open app: Check the app is installed (shown 5 times, right 0; before it 50% of 12; retired: shown worse than "
        "before the lesson: 0 of 5 checks against 50% of 12 runs)"]


def test_lessons_held_back_are_still_learned_and_judged_but_shown_nowhere(records, monkeypatch):
    """The learning comparison (tools/eval/run_eval.py --target learning) runs a copy of ELI with what it learns held
    back: learned, kept and judged as ever, and put before no reply, no step and no task."""
    from eli.kernel.engine import CognitiveEngine
    monkeypatch.setenv("ELI_LESSONS", "0")
    for n, said in enumerate(("did the export work?", "where is the summary?", "is the report saved?")):
        _replied(_turn(said), f"It is saved at /srv/nothing-here/report-{n}.csv now.")
    lessons.from_failure_clusters(days=1.0, min_count=3)
    assert run_idle_work(60)
    reply = [r[0] for r in sqlite3.connect(records).execute("select id from lessons where kind = ?", (lessons.REPLY,))]
    step = lessons.propose("GET_TIME", "t", ["e"], "read the clock of this machine")
    task = lessons.from_finished_task("count my drafts", True, ["count my drafts: list notes"])
    assert len(reply) == 1 and step and task
    assert lessons.reply_brief() == ("", []) and lessons.for_choosing(["GET_TIME"]) == ("", {})
    assert lessons.for_task("count my drafts again") == ("", [])
    assert "The reply says a file is at" not in CognitiveEngine()._build_enhanced_system(user_input="where did it go?")
    lessons.record_outcome(step, True)
    assert sqlite3.connect(records).execute("select checks from lessons where id = ?", (step,)).fetchone() == (1,)
    monkeypatch.setenv("ELI_LESSONS", "1")
    assert lessons.for_choosing(["GET_TIME"])[1] == {"GET_TIME": {"direct": [step], "transfer": []}}


def test_a_mistake_kept_a_row_for_each_sentence_is_one_and_closed_once_the_turns_show_it_stopped(records, stores, tmp_path):
    """A version before put the turn's words in the error, so each was a row seen once: no mistake was ever made three
    times, and none was closed when it stopped. Only what a check can still find gives a lesson."""
    import time
    from eli.cognition import thoughts as th
    from eli.runtime import orchestrator_audit_ledger as oal, self_improvement as SI
    si = SI.get_self_improvement()
    conn, start = si.memory._get_connection(), time.time() - 5000.0

    def turn(at):
        rid = _turn("x")["request_id"]
        oal.record_turn(request_id=rid, action="CHAT", outcome="ok")
        with sqlite3.connect(tmp_path / "ledger.sqlite3") as ledger:
            ledger.execute("UPDATE orchestrator_audit SET ts = ? WHERE request_id = ?", (start + at, rid))
    for n in range(20):
        if n % 4 == 0:
            rid = si.memory.log_failure(f"question {n}", source="anomaly", context={"action": "CHAT", "outcome": "ok"},
                                        error=f"anomaly (claim): the reply said what the record does not back: kite {'abcde'[n // 4]}")
            conn.execute("UPDATE failures SET first_seen = ?, last_seen = ? WHERE id = ?", (start + n, start + n, rid))
            conn.commit()
            th.record("diagnosis", f"kite {n}", ref=SI._diagnosis_ref(rid))
        turn(n + 0.5)
    (mistake,) = SI.open_failures(conn)
    assert (mistake["count"], mistake["kind"], len(mistake["ids"])) == (5, "claim", 5)
    assert mistake["error"] == "anomaly (claim): the reply said what the record does not back"
    assert lessons.from_failure_clusters(days=1.0, min_count=3) == [] and run_idle_work(60)
    assert lessons.listed() == [], "no turn of it was kept to learn from"
    assert si.close_stopped() == [], "a few clean turns show nothing"
    for n in range(20, 40):
        turn(n + 0.5)
    assert si.close_stopped() == [mistake["error"]] and SI.open_failures(conn) == []
    left = th.recent(20, kinds=["diagnosis"])
    assert {(t["status"], t["outcome"]) for t in left} == {("settled", "dropped")}
    assert "not once in the 23 turns since" in left[0]["how"]


def test_a_self_repair_with_no_fix_waiting_is_given_up_and_counts_against_no_task(records, stores):
    """Goals were made for tries that gave no fix: nothing could be done about them, and they stayed active for good."""
    from eli.planning import goal_store, work_loop
    from eli.planning.goal_models import GoalSpec
    from eli.runtime import self_improvement as SI
    si = SI.get_self_improvement()
    fix = si.record_candidate({"file": "eli/x.py", "old": "a", "new": "b", "description": "use get"})
    answered = si.record_candidate({"file": "eli/y.py", "old": "a", "new": "b", "description": "wait"})
    assert si.decline_candidate(answered)["ok"]
    for name, route in (("empty", {}), ("waits", {"candidate_ids": [fix]}), ("answered", {"candidate_ids": [answered]})):
        goal_store.upsert_goal(GoalSpec(title=f"Self-repair: {name}", goal_id=f"selfrepair_{name}", metadata={
            "route": {"action": "APPROVE_CANDIDATE", "args": route}} if route else {}))
    goal_store.upsert_goal(GoalSpec(title="Repair action PLAY_KITE", goal_id="goal_old", enabled=False, status="proposed",
                                    tags=["repair", "lesson"], metadata={"lesson_id": 3}))
    goal_store.upsert_goal(GoalSpec(title="sort the kites", goal_id="mine", status="done", metadata={"work": {"status": "done"}}))
    si.analyze_and_improve()
    goals = {g.goal_id: g for g in goal_store.load_goals()}
    assert {n: goals[f"selfrepair_{n}"].status for n in ("empty", "waits", "answered")} == {
        "empty": "stopped", "waits": "active", "answered": "stopped"}
    assert goals["goal_old"].status == "stopped", "one made beside a lesson, which nobody could act on"
    assert "given up: no fix was made that could be applied" in work_loop.report(goals["selfrepair_empty"])
    assert work_loop._done_share("") == (1.0, 1), "how the owner's tasks end is not measured on ELI's own"
