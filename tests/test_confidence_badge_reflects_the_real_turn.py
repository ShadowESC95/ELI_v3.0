"""The badge's figure and the chance beside it are the turn's own, and every reply to the user is
assessed once under its turn's id, so the next message settles the reply, the memories shown to it and
the claims it used, whichever path gave it."""
from __future__ import annotations

import contextvars

from eli.kernel.engine import CognitiveEngine


def _in_turn(eng, request_id, said, body):
    from eli.kernel import request_context as rc
    facts = {"request_id": request_id, "user_input": said}

    def run():
        rc.request_id_var.set(request_id)
        rc.turn_facts_var.set(facts)
        body(facts)
    contextvars.copy_context().run(run)
    return facts


def test_a_reply_is_assessed_once_its_memories_settle_with_it_and_the_turn_end_leaves_it_alone(tmp_path, monkeypatch):
    from eli.cognition import epistemics as ep
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    ep.forget_fits()
    eng = CognitiveEngine()
    said, reply = "how long does the kettle take", "About ninety seconds on the big ring."

    def turn(facts):
        ep.assess_many(ep.RECALL, [("recall:req-k:7", 0.6, {"overlap": 0.5})])
        eng._publish_last_response_meta({"request_id": "req-stale"}, action="CHAT", result_action="CHAT",
                                        response=reply, user_input=said)
        eng._finalize_turn_backstop(facts, reply, None)
    _in_turn(eng, "req-k", said, turn)
    meta = eng._last_request_meta
    assert meta["request_id"] == "req-k", "the turn's own id, not one a trace carried over"
    assert meta["confidence"] is not None and meta["probability"] is not None, "the turn end must not wipe the figure"
    import sqlite3
    given = sqlite3.connect(ledger).execute("SELECT request_id FROM runtime_events WHERE event_type = 'answer_assessed'").fetchall()
    assert given == [("req-k",)], "one figure for the reply, though two paths published it"
    eng._settle_recall_outcome("thanks, spot on", "user")
    assert [r["request_id"] for r in ep.settled(ep.ANSWER, db_path=ledger)] == ["req-k"]
    assert [(r["request_id"], r["y"]) for r in ep.settled(ep.RECALL, db_path=ledger)] == [("recall:req-k:7", 1.0)]


def test_a_reply_no_path_published_is_assessed_at_the_turn_end_and_an_action_is_not_an_answer(tmp_path, monkeypatch):
    from eli.cognition import epistemics as ep
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    ep.forget_fits()
    eng = CognitiveEngine()
    _in_turn(eng, "req-b", "what is a tide table", lambda f: eng._finalize_turn_backstop(f, "A list of high and low water times.", None))
    assert eng._pending_assessment == "req-b" and eng._last_request_meta["probability"] is not None
    eng._settle_recall_outcome("no, that's wrong", "user")
    assert [(r["request_id"], r["y"]) for r in ep.settled(ep.ANSWER, db_path=ledger)] == [("req-b", 0.0)]
    _in_turn(eng, "req-o", "open the calculator", lambda f: eng._publish_last_response_meta(
        {}, action="OPEN_APP", result_action="OPEN_APP", response="opened"))
    assert eng._last_request_meta["probability"] is None and eng._pending_assessment is None
    assert eng._last_request_meta["confidence"] is None, "an action that never ran here has no figure to give"
    assert eng._last_request_meta["grounding_confidence"] is None, "no evidence was asked for: not a grounding of nothing"


def test_the_orchestrator_reply_is_figured_like_any_other_and_the_bus_figure_is_kept_beside_it(tmp_path, monkeypatch):
    from eli.cognition.agent_bus import DispatchResult
    from eli.runtime import evidence_ledger as led
    monkeypatch.setattr(led, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    eng = CognitiveEngine()
    eng._last_bus_result = DispatchResult(intent_action="CHAT", intent_confidence=0.7, aggregated_confidence=0.49,
                                          grounding_confidence=0.6, agents_used=["memory"])
    eng._last_orchestrator_trace = {}
    _in_turn(eng, "req-w", "what happened this week", lambda f: eng._publish_orchestrator_turn_meta(
        "what happened this week", "You fixed the shed door on Tuesday."))
    meta = eng._last_request_meta
    assert meta["aggregated_confidence"] == 0.49 and meta["confidence"] != 0.49
    assert meta["probability"] is not None and meta["agents_used"] == ["memory"]


def test_the_badge_carries_the_chance_the_reply_is_right_and_the_next_turn_settles_it(tmp_path, monkeypatch):
    """An even chance until something is settled; "thanks" on the next turn settles this one as right, and
    the next reply about the same thing starts from that."""
    from eli.cognition import epistemics as ep
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    eng = CognitiveEngine()
    eng._publish_last_response_meta({"request_id": "req-1"}, action="CHAT", result_action="CHAT",
                                    response="the kettle takes ninety seconds", user_input="how long does the kettle take")
    meta = eng._last_request_meta
    assert meta["probability"] == meta["confidence"] == 0.5 and meta["calibration"]["n"] == 0
    assert eng._pending_assessment == "req-1"
    eng._settle_recall_outcome("thanks, perfect", "user")
    assert [(s, y) for s, y, _ in ep.outcomes(db_path=ledger)] == [(0.5, 1.0)]
    assert eng._pending_assessment is None
    eng._publish_last_response_meta({"request_id": "req-1b"}, action="CHAT", result_action="CHAT",
                                    response="about ninety seconds", user_input="how long does the kettle take")
    assert eng._last_request_meta["probability"] > 0.6 and eng._last_request_meta["calibration"]["n"] == 1
    eng._publish_last_response_meta({"request_id": "req-2"}, action="OPEN_APP", result_action="OPEN_APP",
                                    response="opened")
    assert eng._last_request_meta["probability"] is None, "an action's chance of working is the ledger's own"


def test_a_reply_is_no_surer_than_the_claims_it_rests_on_and_they_are_settled_with_it(tmp_path, monkeypatch):
    """The claims about the user a reply used go into its assessment as features (how many, the least
    and the mean chance), and the next turn settles them: an endorsement settles them all right; a
    correction settles wrong only the claim its words speak of."""
    import pytest
    from eli.cognition import epistemics as ep
    from eli.kernel.request_context import turn_facts_var
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    eng = CognitiveEngine()
    used = {"7": {"p": 0.75, "relation": "work_schedule", "value": "nights", "request_id": ep.claim_request_id(7, "req-c")},
            "8": {"p": 0.6, "relation": "lives_in", "value": "Berlin", "request_id": ep.claim_request_id(8, "req-c")}}
    for v in used.values():
        ep.assess(ep.CLAIM, v["p"], request_id=v["request_id"], class_="user_said")
    seen = {}
    real_assess = ep.assess

    def spy(kind, score, **kw):
        if kind == ep.ANSWER:
            seen["features"] = dict(kw.get("features") or {})
        return real_assess(kind, score, **kw)

    monkeypatch.setattr(ep, "assess", spy)
    token = turn_facts_var.set({"request_id": "req-c", "claims_used": used})
    try:
        eng._publish_last_response_meta({"request_id": "req-c"}, action="CHAT", result_action="CHAT",
                                        response="you work nights and live in Berlin")
    finally:
        turn_facts_var.reset(token)
    f = seen["features"]
    assert f["claims_used"] == 2 and f["claims_min_p"] == pytest.approx(0.6) and f["claims_mean_p"] == pytest.approx(0.675)
    assert [c["id"] for c in eng._pending_claims] == ["7", "8"]
    eng._settle_recall_outcome("no, I live in Lisbon now", "user")
    pairs = ep._ledger().assessment_pairs("claim", since=0, assessed_type="claim_assessed", outcome_type="claim_outcome")
    settled = {p[0]["request_id"]: p[1]["outcome"] for p in pairs}
    assert settled == {ep.claim_request_id(8, "req-c"): "failed"}, "the schedule claim is left open"
    assert eng._pending_claims is None


def test_only_the_same_users_next_message_in_that_conversation_settles_a_reply(tmp_path, monkeypatch):
    """The figures waiting for the next message were plain attributes on the one engine, so another
    session's or another API member's next turn settled the previous person's reply, and a correction
    from one user filed the other's question as its surprise."""
    from eli.cognition import epistemics as ep
    from eli.kernel import request_context as rc
    from eli.memory import salience
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    noted = []
    monkeypatch.setattr(salience, "note_surprise", lambda kind, magnitude, **k: noted.append(k) or {})
    eng = CognitiveEngine()

    def as_user(user, session, fn, *a):
        tokens = (rc.user_id_var.set(user), rc.session_id_var.set(session))
        try:
            return fn(*a)
        finally:
            rc.session_id_var.reset(tokens[1])
            rc.user_id_var.reset(tokens[0])

    def publish():
        token = rc.turn_facts_var.set({"request_id": "req-a", "user_input": "when is the ferry on sunday"})
        try:
            eng._publish_last_response_meta({"request_id": "req-a"}, action="CHAT", result_action="CHAT",
                                            response="the ferry leaves at nine",
                                            user_input="when is the ferry on sunday")
        finally:
            rc.turn_facts_var.reset(token)

    as_user("member-a", "s1", publish)
    as_user("member-b", "s2", eng._settle_recall_outcome, "no, that's not what I asked", "api:member-b")
    as_user("member-b", "s1", eng._settle_recall_outcome, "no, that's not what I asked", "api:member-b")
    assert ep.outcomes(db_path=ledger) == [] and noted == [], "another user's correction settled A's reply"
    assert as_user("member-a", "s1", lambda: eng._pending_assessment) == "req-a"
    as_user("member-a", "s1", eng._settle_recall_outcome, "no, that's not what I asked", "api:member-a")
    assert [(s, y) for s, y, _ in ep.outcomes(db_path=ledger)] == [(0.5, 0.0)]
    assert as_user("member-a", "s1", lambda: eng._pending_assessment) is None
    as_user("member-a", "s1", eng._settle_recall_outcome, "no, that's not what I asked", "api:member-a")
    assert len(ep.outcomes(db_path=ledger)) == 1, "settled once"


def test_a_sub_question_of_a_split_message_does_not_settle_the_last_reply(tmp_path, monkeypatch):
    from eli.cognition import epistemics as ep
    from eli.kernel import request_context as rc
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    eng = CognitiveEngine()
    eng._publish_last_response_meta({"request_id": "req-n"}, action="CHAT", result_action="CHAT",
                                    response="it is low tide at six")
    token = rc.turn_facts_var.set({"request_id": "req-sub", "parent_request_id": "req-parent"})
    try:
        eng._settle_recall_outcome("no, that's wrong", "user")
    finally:
        rc.turn_facts_var.reset(token)
    assert ep.outcomes(db_path=ledger) == [] and eng._pending_assessment == "req-n"


_INVENTED = "The lights are off now. My media control has an estimated 18% success rate lately. Anything else?"


def test_a_written_answer_gets_the_claim_check_before_it_is_shown():
    """The orchestrator's non-streamed answer reached the screen unchecked; the check at storage then
    changed only the stored copy, so the dropped sentence stayed on the screen."""
    eng = CognitiveEngine()
    eng._last_orchestrator_trace = {}
    result = eng._shown_orchestrator_result(
        "turn the lights off", {"ok": True, "action": "CHAT", "response": _INVENTED, "trace": {}}, stream=False)
    assert "18% success rate" not in result["response"] and "lights are off" in result["response"]


def test_a_re_chunked_stream_gets_the_live_claim_check_and_is_stored_as_shown():
    eng = CognitiveEngine()
    eng._last_orchestrator_trace = {}
    out = {}

    def turn(facts):
        chunks = (_INVENTED[i:i + 9] for i in range(0, len(_INVENTED), 9))
        out["shown"] = "".join(eng._shown_orchestrator_result("turn the lights off", chunks, stream=True))
    _in_turn(eng, "req-s", "turn the lights off", turn)
    shown = out["shown"]
    assert "18% success rate" not in shown and "lights are off" in shown
    assert eng._last_request_meta["response_text"] == shown.strip()


def _ledger_of(tmp_path, monkeypatch):
    from eli.cognition import epistemics as ep
    from eli.runtime import evidence_ledger as led
    ledger = tmp_path / "ledger.sqlite3"
    monkeypatch.setattr(led, "_default_db_path", lambda: ledger)
    ep.forget_fits()
    return ep


def _answered(eng, n, said, reply, verdict):
    _in_turn(eng, f"past-{n}", said, lambda f: eng._publish_last_response_meta(
        {}, action="CHAT", result_action="CHAT", response=reply, user_input=said))
    eng._settle_recall_outcome(verdict, "user")


def test_what_became_of_replies_about_a_subject_is_the_chance_the_next_one_starts_from(tmp_path, monkeypatch):
    """Corrected about ferries and thanked about bread: a new question about the ferry starts under a new one
    about bread, and what has never come up sits between them."""
    ep = _ledger_of(tmp_path, monkeypatch)
    eng = CognitiveEngine()
    for i, day in enumerate(("monday", "tuesday", "friday")):
        _answered(eng, f"f{i}", f"when does the island ferry leave on {day}", "At nine.", "no, that's wrong")
        _answered(eng, f"b{i}", f"how long should rye bread prove on {day}", "Two hours.", "thanks, spot on")
    ferry = ep.experience("when does the island ferry leave on sunday", class_="chat")
    bread = ep.experience("how long should rye bread prove on sunday", class_="chat")
    other = ep.experience("who painted the harbour mural", class_="chat")
    assert ferry[0] < 0.4 < other[0] < 0.6 < bread[0] and ferry[1] > 1 and other[1] == 0


def test_a_reply_is_not_surer_for_being_long(tmp_path, monkeypatch):
    """The hand-made index gave a long wrong answer 0.84 and the right word alone 0.63."""
    _ledger_of(tmp_path, monkeypatch)
    eng = CognitiveEngine()
    asked = "what is the capital of australia"
    long = eng._reply_figure(asked, "The capital of Australia is Sydney, which became the seat of government in 1901, as visitors know.")
    assert long.p == eng._reply_figure(asked, "Canberra.").p


def test_learned_context_moves_the_figure_only_once_outcomes_show_it_matters(tmp_path, monkeypatch):
    """How likely the shown memories are of use is no sign of anything until replies that rested on unlikely
    ones have proved wrong and those on likely ones right; then it tells the next two apart."""
    ep = _ledger_of(tmp_path, monkeypatch)
    from eli.kernel import request_context as rc
    eng = CognitiveEngine()

    def chance(recall_p):
        out = {}
        facts = {"request_id": "now", "recall_p": recall_p}

        def run():
            rc.turn_facts_var.set(facts)
            out["p"] = eng._reply_figure("where is the spare key", "Under the green pot.").p
        contextvars.copy_context().run(run)
        return out["p"]
    assert chance(0.9) == chance(0.2)
    for i in range(12):
        for recall_p, right in ((0.9, True), (0.2, False)):
            rid = f"r{i}-{recall_p}"
            ep.assess(ep.ANSWER, 0.5, request_id=rid, class_="chat", features={"recall_p": recall_p, "about": [f"w{i}"]})
            ep.settle(rid, right)
    assert chance(0.9) > 0.7 and chance(0.2) < 0.3


class _Model(CognitiveEngine):
    """The engine with the model's words given: what the reasoning loop does with them is its own."""

    def says(self, *replies):
        self.replies, self.asked = list(replies), []
        return self

    def _get_chat_response(self, prompt, *a, **k):
        self.asked.append(str(prompt))
        return self.replies.pop(0)


def _looped(eng, said, mode="quick", context="notes on the harbour"):
    out = {}
    _in_turn(eng, "loop", said, lambda f: out.update(eng._run_chat_reasoning_loop_inner(said, context, {"action": "CHAT"}, mode, trace={})))
    return out


def test_the_loop_gives_an_answer_that_can_stand_and_asks_when_the_record_says_it_is_likely_wrong(tmp_path, monkeypatch):
    _ledger_of(tmp_path, monkeypatch)
    eng = _Model().says("At nine.")
    asked = "when does the island ferry leave on sunday"
    first = _looped(eng, asked)
    assert first["response"] == "At nine." and first["clarified"] is False and len(eng.asked) == 1
    for i, day in enumerate(("monday", "tuesday", "friday")):
        _answered(eng, i, f"when does the island ferry leave on {day}", "At nine.", "no, that's wrong")
    eng.says("At nine.", "Which island's ferry do you mean?")
    after = _looped(eng, asked)
    assert after["clarified"] is True and after["response"] == "Which island's ferry do you mean?"
    assert "more likely wrong than right" in eng.asked[-1]
    eng.says("At nine.", "I cannot say.")
    kept = _looped(eng, asked)
    assert kept["clarified"] is False and kept["response"] == "At nine.", "no usable question: its answer, not a set line"


def test_a_fault_on_a_reply_s_face_is_named_and_a_greeting_returned_is_none():
    eng = CognitiveEngine()
    assert eng._reply_fault("what is a tide table", "") == "it is empty"
    assert eng._reply_fault("what is a tide table", "What is a tide table?") == "it only gives the question back"
    assert "having read none" in eng._reply_fault("what is the exact path of your runtime file", "It is where it should be.")
    assert eng._reply_fault("what is the exact path of your runtime file", "It is where it should be.", grounded=True) == ""
    assert eng._reply_fault("good morning", "Good morning!") == ""
    assert eng._reply_fault("what is the capital of australia", "Canberra.") == ""


def test_the_vote_of_one_turn_is_not_read_into_the_next(tmp_path, monkeypatch):
    """The samples' agreement was kept on the engine: after one self-consistency turn every later reply was
    figured with that turn's vote."""
    ep = _ledger_of(tmp_path, monkeypatch)
    eng = CognitiveEngine()
    _in_turn(eng, "voted", "pick one", lambda f: (eng._self_consistency_majority(["Nine.", "Nine.", "Ten."]),
                                                  eng._publish_last_response_meta({}, response="Nine.", user_input="pick one")))
    _in_turn(eng, "after", "and the ferry", lambda f: eng._publish_last_response_meta({}, response="At six.", user_input="and the ferry"))
    for rid in ("voted", "after"):
        ep.settle(rid, True)
    seen = {r["request_id"]: r["features"]["agreement"] for r in ep.settled(ep.ANSWER)}
    assert round(seen["voted"], 2) == 0.67 and seen["after"] is None
