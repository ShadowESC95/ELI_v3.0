"""Every executed action is recorded in the evidence ledger (names of args, not values)."""
import pytest

from eli.execution import executor_enhanced as EX
from eli.runtime import evidence_ledger as led


@pytest.fixture
def ledger(tmp_path, monkeypatch):
    db = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: db)
    monkeypatch.delenv("ELI_LEDGER_TOOL_EVENTS", raising=False)
    return db


def _events(db):
    return [e for e in led.recent_events(limit=50, db_path=db) if e.get("event_type") == "tool_execution"]


def test_an_executed_action_is_recorded(ledger):
    EX._record_tool_execution("WRITE_NOTE", {"text": "secret plan", "title": "t"}, {"ok": True, "response": "Wrote note"})
    (ev,) = _events(ledger)
    assert ev["action"] == "WRITE_NOTE" and ev["outcome"] == "ok"


def test_argument_values_are_never_stored(ledger):
    EX._record_tool_execution("WRITE_NOTE", {"text": "secret plan"}, {"ok": True})
    import json
    assert "secret plan" not in json.dumps(_events(ledger))
    assert _events(ledger)[0]["subject"] == "text"


def test_a_failure_is_recorded_as_failed(ledger):
    EX._record_tool_execution("OPEN_APP", {"app": "x"}, {"ok": False, "response": "not found"})
    assert _events(ledger)[0]["outcome"] == "failed"


def test_a_play_that_played_nothing_is_a_failure(ledger):
    EX._record_tool_execution("PLAY_MEDIA", {"query": "x"}, {"ok": True, "played": False, "search_only": True})
    assert _events(ledger)[0]["outcome"] == "failed"


def test_chat_and_the_off_switch_record_nothing(ledger, monkeypatch):
    EX._record_tool_execution("CHAT", {}, {"ok": True})
    monkeypatch.setenv("ELI_LEDGER_TOOL_EVENTS", "0")
    EX._record_tool_execution("TIME", {}, {"ok": True})
    assert _events(ledger) == []


def test_execute_itself_records_the_call(ledger):
    EX.execute("TIME", {})
    assert any(e["action"] == "TIME" for e in _events(ledger))


def _runs_of(db, action):
    return [e for e in led.recent_events(limit=50, db_path=db)
            if e.get("event_type") in ("tool_execution", "executor_action") and e.get("action") == action]


def test_a_run_answered_above_the_base_is_recorded_once_and_is_on_the_turn(ledger, monkeypatch):
    from eli.kernel import request_context as rc
    monkeypatch.setattr(EX, "_ELI_EXECUTOR_CANONICAL_BASE",
                        lambda action, args=None, *a, **k: {"ok": True, "action": action, "response": "Tiled 2 windows."})
    facts = {}
    token = rc.turn_facts_var.set(facts)
    try:
        out = EX.execute("TILE_WINDOWS", {})
    finally:
        rc.turn_facts_var.reset(token)
    assert out["ok"] is True
    kinds = sorted(e["event_type"] for e in _runs_of(ledger, "TILE_WINDOWS"))
    assert kinds == ["executor_action", "tool_execution"]
    assert facts.get("executed_actions") == ["TILE_WINDOWS"]


def test_a_layer_handing_the_same_run_back_to_execute_is_still_one_run(ledger, monkeypatch):
    calls = []

    def layer(action, args=None, *a, **k):
        calls.append(action)
        if len(calls) == 1:
            return EX.execute(action, args)
        return {"ok": True, "action": action, "response": "Tiled."}

    monkeypatch.setattr(EX, "_ELI_EXECUTOR_CANONICAL_BASE", layer)
    EX.execute("TILE_WINDOWS", {"layout": "grid"})
    assert len(calls) == 2
    assert sorted(e["event_type"] for e in _runs_of(ledger, "TILE_WINDOWS")) == ["executor_action", "tool_execution"]


def test_a_run_through_the_base_is_recorded_once(ledger):
    EX.execute("TIME", {})
    assert sorted(e["event_type"] for e in _runs_of(ledger, "TIME")) == ["executor_action", "tool_execution"]


def test_what_each_run_said_is_on_the_turn(ledger, monkeypatch):
    """A claim about the state a run left ("shuffle is off now") is held to what the run said; the
    turn kept only the action names, so the check had nothing to read."""
    from eli.kernel import request_context as rc
    said = {"TILE_WINDOWS": {"ok": True, "action": "TILE_WINDOWS", "response": "Tiled 2 windows."},
            "PLAY_MEDIA": {"ok": True, "action": "PLAY_MEDIA", "played": False, "content": "Opened the search only."}}
    monkeypatch.setattr(EX, "_ELI_EXECUTOR_CANONICAL_BASE", lambda action, args=None, *a, **k: dict(said[action]))
    facts = {}
    token = rc.turn_facts_var.set(facts)
    try:
        EX.execute("TILE_WINDOWS", {})
        EX.execute("PLAY_MEDIA", {"query": "a song"})
    finally:
        rc.turn_facts_var.reset(token)
    assert facts["action_results"] == [
        {"action": "TILE_WINDOWS", "ok": True, "outcome": "ok", "said": "Tiled 2 windows."},
        {"action": "PLAY_MEDIA", "ok": False, "outcome": "failed", "said": "Opened the search only."}]


def test_what_a_play_was_about_comes_back_from_the_record_as_fields(ledger):
    """"What did I listen to" read the tracks back out of each reply's sentences ('Playing: Artist —
    Title', quoted search words, "couldn't confirm"), so a change of wording dropped them. The record
    of each run hands back the fields the media result carried."""
    import time
    track = {"source": "spotify", "query": "lantern song", "title": "Lantern Song",
             "artist": "The Quiet Fields", "confirmed": True}
    EX._action_post_dispatch("PLAY_MEDIA", {"query": "lantern song", "target": "spotify"},
                             {"ok": True, "played": True, "content": "Playing it.", "track": track})
    EX._action_post_dispatch("PAUSE_MEDIA", {}, {"ok": True, "content": "Paused"})
    rows = led.actions_between(0, time.time() + 1)
    by_action = {r["action"]: r for r in rows}
    assert by_action["PLAY_MEDIA"]["track"] == track
    assert "track" not in by_action["PAUSE_MEDIA"], "an action about no track has none"


def test_a_turn_is_shown_only_the_runs_of_whoever_asks(ledger, tmp_path, monkeypatch):
    """A member asking what ELI did, how it knows something or how a run went was shown the owner's runs as well,
    and the action log, asked with no user, gave every user's."""
    import time
    from eli.kernel import request_context as rc
    from eli.runtime import api_users
    monkeypatch.setenv("ELI_API_USERS_FILE", str(tmp_path / "api_users.json"))
    assert api_users.add_user("member-b", role="member")["ok"]

    def as_(who, then):
        token = rc.user_id_var.set(who)
        try:
            return then()
        finally:
            rc.user_id_var.reset(token)

    for who, query in (("a-test-owner", "kestrel nests"), ("member-b", "lantern festival"), ("", "tide tables")):
        as_(who, lambda q=query: EX._action_post_dispatch("WEB_SEARCH", {"query": q, "topic": q}, {"ok": True, "content": f"found {q}"}))

    def seen(who):
        return as_(who, lambda: (
            sorted(e["subject"] for e in led.recent_events(limit=10, mine=True, db_path=ledger)),
            sorted(e["subject"] for e in led.status_evidence("what did you do")["recent_runtime_events"]),
            sorted(r["content"] for r in led.actions_between(0, time.time() + 1))))

    assert seen("member-b") == (["lantern festival"], ["lantern festival"], ["found lantern festival"])
    owner = (["kestrel nests", "tide tables"], ["kestrel nests", "tide tables"], ["found kestrel nests", "found tide tables"])
    assert seen("a-test-owner") == owner and seen("") == owner
    assert [e["subject"] for e in led.recent_events(limit=10, user_id="member-b", db_path=ledger)] == ["lantern festival"]
