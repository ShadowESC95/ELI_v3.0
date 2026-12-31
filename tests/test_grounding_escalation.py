"""Tiered grounding escalation: factual+low-grounding escalates/hedges; banter never does."""
import pytest
import eli.runtime.grounding_escalation as G
import eli.core.config as C


class _FakeBus:
    def __init__(self, g):
        self.grounding_confidence = g

    def to_context_block(self):
        return "EVIDENCE: Paul David Hewson"


class _FakeEngine:
    session_id = "s"
    user_id = "u"

    def _synthesize_answer(self, evidence, q, reasoning_mode=None, action=None):
        return f"Grounded answer from {action}."


def test_which_fact_is_asked_for():
    assert G.fact_asked("what is bonos real name")[1] is True
    assert G.fact_asked("who is bono") == ("external", True)
    assert G.fact_asked("what is the capital of france") == ("external", True)
    assert G.fact_asked("who are you")[0] == "local"
    assert G.fact_asked("what model are you running")[0] == "local"
    for t in ("how are you", "fuck off", "i hate techno", "play the next song",
              "what do you think of jazz", "love ya bud"):
        assert G.fact_asked(t) == ("", False), t


def test_advice_questions_are_not_checkable_facts():
    """Advice/how-to questions must never be classed external — else an offline turn
    refuses with 'net's off, can't verify' and an online turn web-searches them
    (user-reported: 'what is the best way to eat breakfast' was refused, then a junk
    web snippet 'Best Buy doesn't offer breakfast recommendations' was surfaced)."""
    for t in ("What is the best way to eat breakfast!",
              "what is the best way to eat lunch?",
              "what's the best way to learn guitar",
              "how should I structure my morning",
              "best way to cook rice",
              "how do I get better at chess",
              "how to make coffee",
              "what should I have for dinner",
              "tips for better sleep",
              "should I use tabs or spaces",
              "help me understand recursion"):
        assert G.fact_asked(t) == ("", False), t


def test_real_facts_still_external_despite_advice_gate():
    """The advice gate must not swallow genuine third-party facts."""
    for t in ("who is the president of France",
              "when was the Eiffel tower built",
              "what is the capital of Japan",
              "how old is Tom Hanks",
              "how many moons does Mars have",
              "who won the best actor oscar in 2020",
              "what is the population of Tokyo"):
        assert G.fact_asked(t) == ("external", True), t


def test_external_online_escalates_to_web(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    monkeypatch.setattr(
        E, "execute",
        lambda a, args=None: ({"web_grounded": True,
                               "results": [{"title": "Bono - Wikipedia",
                                            "body": "Paul David Hewson is the "
                                                    "real name of the singer bono."}],
                               "content": "Wiki: Bono's real name is Paul David Hewson"}
                              if a == "WEB_SEARCH" else {}))
    r = G.escalate(_FakeEngine(), "what is bonos real name",
                   {"action": "CHAT"}, _FakeBus(0.30))
    assert r is not None and r["meta"]["response_mode"] == "escalation_web"
    assert r["grounded"] is True


def test_offtopic_web_results_hedge_instead_of_confabulating(monkeypatch):
    """DuckDuckGo returning unrelated pages must NOT be synthesised into a confident
    non-answer — the 'Best Buy doesn't offer breakfast recommendations' failure.
    The turn hedges honestly, and says it searched (never 'want me to search?')."""
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    monkeypatch.setattr(
        E, "execute",
        lambda a, args=None: ({"web_grounded": True,
                               "results": [{"title": "Best Buy Official Online Store",
                                            "body": "Shop electronics, laptops and deals."}],
                               "content": "1. Best Buy Official Online Store — Shop electronics"}
                              if a == "WEB_SEARCH" else {}))
    r = G.escalate(_FakeEngine(), "who is the founder of Acme Dynamics Ltd",
                   {"action": "CHAT"}, _FakeBus(0.20))
    assert r is not None and r["meta"]["response_mode"] == "ungrounded_hedge"
    assert r["grounded"] is False
    assert "searched" in r["content"].lower()
    assert "want me to try a web search" not in r["content"].lower()


def test_web_relevance_floor_separates_junk_from_real():
    q = "who is the founder of Acme Dynamics"
    junk = [{"title": "Best Buy", "body": "Shop electronics and appliances today"}]
    real = [{"title": "Acme Dynamics", "body": "Acme Dynamics was founded by Jane Roe"}]
    assert G.web_evidence_relevance(q, junk) < G._web_relevance_floor()
    assert G.web_evidence_relevance(q, real) >= G._web_relevance_floor()
    assert G.web_evidence_relevance(q, junk + real) >= G._web_relevance_floor()
    assert G.web_evidence_relevance("", junk) == 1.0
    assert G.web_evidence_relevance(q, [1, None, "x"]) == 0.0


def test_executor_web_search_withholds_grounding_on_offtopic_results(monkeypatch):
    """The relevance gate also lives at the executor chokepoint, so a DIRECTLY routed
    WEB_SEARCH (not only the escalation ladder) can't be synthesised into a confident
    answer from unrelated pages. Off-topic → web_grounded withheld + honest message;
    on-topic (result echoes the query) → web_grounded True."""
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    import eli.plugins.web.plugin as WP

    monkeypatch.setattr(WP, "_web_search_results",
                        lambda q, max_results=5: [{"title": "Best Buy Official Online Store",
                                                   "body": "Shop electronics, laptops and deals.",
                                                   "href": "https://example.com/bestbuy"}])
    off = E.execute("WEB_SEARCH", {"query": "who founded Acme Dynamics Ltd"})
    assert off["ok"] is True
    assert not off.get("web_grounded")
    assert off.get("web_offtopic") is True
    assert "answers that" in off["response"].lower() and "guess" in off["response"].lower()

    monkeypatch.setattr(WP, "_web_search_results",
                        lambda q, max_results=5: [{"title": "Acme Dynamics",
                                                   "body": "Acme Dynamics was founded by Jane Roe in 1998.",
                                                   "href": "https://example.com/acme"}])
    on = E.execute("WEB_SEARCH", {"query": "who founded Acme Dynamics Ltd"})
    assert on["ok"] is True and on.get("web_grounded") is True
    assert on.get("results")


@pytest.mark.parametrize("asked", ["what is bonos real name", "In one sentence, what is a river?", "who wrote hamlet",
                                   "what's the capital of france", "how many legs does a spider have",
                                   "who won the world cup in 1966"])
def test_offline_what_does_not_change_is_answered(monkeypatch, asked):
    """Offline (ELI's default), "what is a river?" got "I won't guess at a fact I can't back up"."""
    monkeypatch.setattr(C, "network_allowed", lambda: False)
    assert G.escalate(_FakeEngine(), asked, {"action": "CHAT"}, _FakeBus(0.30)) is None


@pytest.mark.parametrize("asked", ["who won the match last night", "what is the latest news on the election",
                                   "what is the price of gold today", "who is the current prime minister of the uk",
                                   "when did the new season come out"])
def test_offline_what_changes_is_not_guessed(monkeypatch, asked):
    monkeypatch.setattr(C, "network_allowed", lambda: False)
    r = G.escalate(_FakeEngine(), asked, {"action": "CHAT"}, _FakeBus(0.30))
    assert r is not None and r["meta"]["response_mode"] == "ungrounded_hedge"
    assert r["grounded"] is False


def test_banter_never_escalates(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    assert G.escalate(_FakeEngine(), "how are you bud",
                      {"action": "CHAT"}, _FakeBus(0.20)) is None


def test_a_greeting_phrased_as_a_question_never_escalates(monkeypatch):
    """"Evening Eli, what is the story?" (an idiom for "how are things") was classed as an outside fact and
    searched on the web, while the engine had already classed the turn as a greeting."""
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    searched = []
    monkeypatch.setattr(E, "execute", lambda a, args=None: searched.append(a) or {"ok": True, "results": []})
    for q in ("Evening Eli, what is the story?", "hey, how are you?"):
        assert G.escalate(_FakeEngine(), q, {"action": "CHAT"}, _FakeBus(0.0), reasoning_mode="quick") is None, q
    assert not searched
    assert G.escalate(_FakeEngine(), "Hey Eli, what is the capital of France?", {"action": "CHAT"},
                      _FakeBus(0.0), reasoning_mode="quick") is not None
    assert searched == ["WEB_SEARCH"]


def test_already_grounded_no_escalation(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    assert G.escalate(_FakeEngine(), "what is bonos real name",
                      {"action": "CHAT"}, _FakeBus(0.80)) is None


def test_self_action_state_claim_hedges_when_ungrounded(monkeypatch):
    monkeypatch.setenv("ELI_GROUNDING_ESCALATION", "1")
    for q in ("did you not save your review/summary as a document?",
              "check job #4 please",
              "gone past the hour and a half mark on job #5, status report?",
              "where did you save it"):
        r = G.escalate(_FakeEngine(), q, {"action": "CHAT"}, _FakeBus(0.0),
                       reasoning_mode="quick", trace={})
        assert r is not None and not r.get("grounded"), q
        assert "invent" in (r.get("content") or "").lower(), q


def test_self_action_claim_not_hedged_when_grounded(monkeypatch):
    monkeypatch.setenv("ELI_GROUNDING_ESCALATION", "1")
    assert G.escalate(_FakeEngine(), "did you save the summary?", {"action": "CHAT"},
                      _FakeBus(0.85), reasoning_mode="quick", trace={}) is None


def test_self_action_regex_excludes_chitchat_and_capability():
    R = G._SELF_ACTION_STATE_RE
    for q in ("good morning eli", "thanks pal", "do you like coffee",
              "do you do that often", "play some music", "summarise that folder"):
        assert not R.search(q.lower()), q


def test_disabled_via_env(monkeypatch):
    monkeypatch.setenv("ELI_GROUNDING_ESCALATION", "0")
    assert G.escalate(_FakeEngine(), "what is bonos real name",
                      {"action": "CHAT"}, _FakeBus(0.10)) is None


def test_self_meta_questions_never_escalate(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    for t in [
        "what are you busy fixing",
        "you just mentioned above that you are fixing things how do you not know what you were doing",
        "what are you working on",
        "what do you mean",
        "why did you say that",
    ]:
        assert G.fact_asked(t) == ("", False), t
        assert G.escalate(_FakeEngine(), t, {"action": "CHAT"}, _FakeBus(0.20)) is None, t


def test_frustration_and_relational_vent_never_escalate(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    for t in [
        "What the hell are you talking about?!",
        "Eli, what is going on with you?",
        "What the hell is going on?!",
        "what is going on?!",
        "what's wrong with you",
        "what the hell is your problem",
        "what the hell do you mean",
    ]:
        assert G.fact_asked(t) == ("", False), t
        assert G.escalate(_FakeEngine(), t, {"action": "CHAT"}, _FakeBus(0.20)) is None, t
    assert G.fact_asked("what is going on in ukraine") == ("external", True)


def test_degenerate_answer_falls_through_to_hedge(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    monkeypatch.setattr(
        E, "execute",
        lambda a, args=None: ({"web_grounded": True, "results": [1], "content": "x"}
                              if a == "WEB_SEARCH" else {}))

    class _DashEngine(_FakeEngine):
        def _synthesize_answer(self, evidence, q, reasoning_mode=None, action=None):
            return "-"

    r = G.escalate(_DashEngine(), "what is bonos real name",
                   {"action": "CHAT"}, _FakeBus(0.30))
    assert r is not None and r["meta"]["response_mode"] == "ungrounded_hedge"
    assert G._is_degenerate("-") and G._is_degenerate(". . .") and not G._is_degenerate("Detroit")


def test_web_candidate_classic_question():
    assert G.fact_asked("is it a classic ? it is barely out a month...")[0] == "external"
    assert G.fact_asked("when did marlow at sea come out?")[0] == "external"


def test_web_candidate_escalates_on_very_low_grounding(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    monkeypatch.setattr(
        E, "execute",
        lambda a, args=None: ({"web_grounded": True,
                               "results": [{"title": "Marlow at Sea - Wikipedia",
                                            "body": "Released July 31, 2026 in the United States."}],
                               "content": "Wikipedia: released July 31, 2026"}
                              if a == "WEB_SEARCH" else {}))
    r = G.escalate(
        _FakeEngine(),
        "is marlow at sea a classic yet?",
        {"action": "CHAT"},
        _FakeBus(0.18),
        reasoning_mode="quick",
    )
    assert r is not None and r["meta"]["response_mode"] == "escalation_web"


def test_correction_turn_with_pop_culture_does_not_web_escalate(monkeypatch):
    """User correcting ELI's recency must not trigger a web lookup for the film."""
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    q = "marlow was today, can you not read a fucking timestamp?!"
    assert G.fact_asked(q) == ("", False)
    assert G.escalate(_FakeEngine(), q, {"action": "CHAT"}, _FakeBus(0.18)) is None


def test_rapport_and_watch_progress_not_web_candidate(monkeypatch):
    """Compliment + 'feeling fresh? season 3 episode 6 now' is chat, not a web lookup."""
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    q = ("Well, didn't see that coming, fair play, you have a seriously good memory "
         "pal. So you're feeling sharp then? Chapter 4 of the book now")
    assert G.fact_asked(q) == ("", False)
    assert G.escalate(_FakeEngine(), q, {"action": "CHAT"}, _FakeBus(0.26)) is None


def test_episode_recap_still_web_candidate():
    q = "what happened in season 3 episode 6 of blue harbor?"
    assert G.fact_asked(q)[0] == "external"


def test_a_question_about_this_conversation_is_never_an_outside_fact():
    """Live 2026-10-09: "can you tell me when that was?" about "that conversation" was classed an
    outside fact and sent to a web search."""
    for t in ("Looks like i was cross in that chat, can you tell me when that was? "
              "or is there a timestamp?",
              "Check the long reply further up and tell me what date it came from, a timestamp please?",
              "That is not the reply of yours that i meant!"):
        assert G.fact_asked(t) == ("", False), t
    assert G.fact_asked("what was the government response to the floods")[0] == "external"


def test_a_question_about_eli_is_never_a_web_lookup():
    """"show me what you are really like ... give it everything" was web-searched and answered with
    "I searched the web but couldn't find anything"."""
    from eli.runtime.grounding_escalation import fact_asked
    assert fact_asked("That is a feeble answer Eli, show me what you are really like when someone pushes "
                      "back. Go on, give it everything, finish it off") == ("", False)
    assert fact_asked("i wonder what your favourite film is") == ("", False)
    for said in ("which lines did you change", "how many memories have you got stored", "eli, what were you looking at?"):
        assert fact_asked(said) == ("local", True), said
    assert fact_asked("eli who is the governor of texas") == ("external", True), "its name only says who is spoken to"
    assert fact_asked("i am talking about the first one, when did marlow at sea come out?")[0] == "external"
    assert fact_asked("who is the president of france") == ("external", True)
    assert fact_asked("tell me who won the match last night") == ("external", True)


_PLAYING = [
    {"role": "user", "content": "whats playing?"},
    {"role": "assistant", "content": "▶ Playing: Harbour Lights: Undertow — firefox.instance_1_7."},
]


@pytest.mark.parametrize("asked", ["thoughts on the new one?", "im talking about the newest movie",
                                   "I mean the latest season"])
def test_the_newest_of_what_is_playing_is_looked_up(monkeypatch, asked):
    """With a film playing, "the new one" and "I'm talking about the newest movie" were answered
    from the model's training ("a statement, not a question"), and named a film years old."""
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    searched = []
    monkeypatch.setattr(E, "execute", lambda a, args=None: (searched.append((args or {}).get("query")) or {
        "web_grounded": True, "results": [{"title": "Harbour Lights newest film", "body": "Harbour Lights newest film opens."}],
        "content": "Harbour Lights newest film"}) if a == "WEB_SEARCH" else {})
    r = G.escalate(_FakeEngine(), asked, {"action": "CHAT"}, _FakeBus(0.18), reasoning_mode="quick",
                   recent_turns=_PLAYING)
    assert r is not None and searched, f"{asked!r} was not looked up"
    assert "harbour lights" in searched[0].lower(), searched


def test_saying_what_a_question_meant_is_not_telling_eli_something():
    assert G.clarifies_a_question("im talking about the newest movie")
    assert G.clarifies_a_question("no, I meant the one from last year")
    assert G.clarifies_a_question("I was asking about the sequel")
    assert not G.clarifies_a_question("I'm going to the shop")
    assert not G.clarifies_a_question("the corner bakery shuts at six")


def test_a_question_about_tonight_is_not_a_lookup_because_a_film_is_playing(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    searched = []
    monkeypatch.setattr(E, "execute", lambda a, args=None: searched.append(a) or {})
    G.escalate(_FakeEngine(), "what should I cook tonight?", {"action": "CHAT"}, _FakeBus(0.18),
               reasoning_mode="quick", recent_turns=_PLAYING)
    assert "WEB_SEARCH" not in searched


import time as _time

from eli.cognition import self_claims as _sc
from eli.kernel import request_context as _rc


@pytest.fixture()
def turn_after(monkeypatch):
    """A pipeline turn with the record of the turns before it."""
    tokens = []

    def start(said, *recorded):
        rows = [dict({"ts": _time.time() - 30, "ok": True, "outcome": "ok", "elapsed_ms": 900.0, "asked": ""}, **r)
                for r in recorded]
        monkeypatch.setattr(_sc, "recent_turn_rows", lambda *a, **k: list(rows))
        tokens.append(_rc.turn_facts_var.set({"user_input": said, "request_id": "req-test"}))
    yield start
    for t in reversed(tokens):
        _rc.turn_facts_var.reset(t)


def _no_web(monkeypatch):
    monkeypatch.setattr(C, "network_allowed", lambda: True)
    import eli.execution.executor_enhanced as E
    searched = []
    monkeypatch.setattr(E, "execute", lambda a, args=None: searched.append(a) or {
        "web_grounded": True, "results": [{"title": "Unrelated", "body": "nothing"}], "content": "x"})
    return searched


def test_a_question_about_what_was_just_read_is_not_a_web_search(monkeypatch, turn_after):
    searched = _no_web(monkeypatch)
    said = "can you analyse and summarise what this collection of files and folders are, please?"
    turn_after(said, {"action": "READ_FILE", "asked": "/home/someone/Desktop/project"})
    assert G.escalate(_FakeEngine(), said, {"action": "CHAT"}, _FakeBus(0.07), reasoning_mode="quick") is None
    assert "WEB_SEARCH" not in searched


def test_a_question_about_the_capture_that_just_failed_is_answered_from_the_record(monkeypatch, turn_after):
    searched = _no_web(monkeypatch)
    said = "i seen you take a screenshot, so what is the actual issue?"
    turn_after(said, {"action": "SCREEN_READ_ANALYZE", "ok": False, "outcome": "failed"})
    assert G.escalate(_FakeEngine(), said, {"action": "CHAT"}, _FakeBus(0.18), reasoning_mode="quick") is None
    assert "WEB_SEARCH" not in searched


def test_a_follow_up_on_a_local_question_stays_local(monkeypatch, turn_after):
    searched = _no_web(monkeypatch)
    said = "where are the timestamps, logs, and actions taken and results per line?"
    turn_after(said)
    recent = [{"role": "user", "content": "where are my results from job 1 ?!"},
              {"role": "assistant", "content": "The job wrote nothing yet."}]
    assert G.escalate(_FakeEngine(), said, {"action": "CHAT"}, _FakeBus(0.26), reasoning_mode="quick",
                      recent_turns=recent) is None
    assert "WEB_SEARCH" not in searched


def test_a_question_about_the_world_after_an_action_still_goes_out(monkeypatch, turn_after):
    searched = _no_web(monkeypatch)
    said = "who is the founder of Acme Dynamics Ltd"
    turn_after(said, {"action": "PLAY_MEDIA", "asked": "play harbour bells by orlo"})
    G.escalate(_FakeEngine(), said, {"action": "CHAT"}, _FakeBus(0.20), reasoning_mode="quick")
    assert "WEB_SEARCH" in searched


def test_the_hedge_in_the_models_words_adds_nothing_to_the_hedge(monkeypatch):
    """Live, the reworded hedge invented an evidence ledger at a made-up path."""
    _no_web(monkeypatch)

    class _Speaks(_FakeEngine):
        def _say_in_own_words(self, said, fact, reasoning_mode=None):
            return ("Looked it up and nothing out there answers it, so I won't guess. "
                    "Your records live in /…/evidence.jsonl and the Audit Trail is signed.")

    r = G.escalate(_Speaks(), "who is the founder of Acme Dynamics Ltd", {"action": "CHAT"}, _FakeBus(0.20))
    assert r["meta"]["response_mode"] == "ungrounded_hedge"
    assert r["content"] == "Looked it up and nothing out there answers it, so I won't guess."


def test_the_hedge_about_its_own_action_is_said_in_its_own_words_too(monkeypatch):
    class _Speaks(_FakeEngine):
        def _say_in_own_words(self, said, fact, reasoning_mode=None):
            return "I've got nothing that shows I saved it, so I won't say I did. Point me at the file."

    r = G.escalate(_Speaks(), "did you save the report to my desktop?", {"action": "CHAT"}, _FakeBus(0.0))
    assert r is not None and r["content"].startswith("I've got nothing that shows I saved it")


def test_what_a_reply_is_held_to_gives_way_once_replies_under_it_do_as_well(monkeypatch, tmp_path):
    """The lines were fixed numbers: however often replies under them proved right, each was looked up or declined. The
    escalation's own replies are marked, or they would speak for the replies it held back."""
    from eli.cognition import chat_grounding_gate as cgg, epistemics as ep
    from eli.kernel import request_context as rc
    from eli.runtime import evidence_ledger as led
    monkeypatch.setattr(led, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(C, "network_allowed", lambda: False)
    ep.forget_fits()

    def settled(prefix, right, grounding, path):
        for i in range(150):
            ep.assess(ep.ANSWER, 0.8, request_id=f"{prefix}{i}", features={"grounding": grounding, "reply_path": path})
            ep.settle(f"{prefix}{i}", i < right)

    def asked(question):
        facts = {}
        token = rc.turn_facts_var.set(facts)
        try:
            return G.escalate(_FakeEngine(), question, {"action": "CHAT"}, _FakeBus(0.1), reasoning_mode="quick"), facts
        finally:
            rc.turn_facts_var.reset(token)
    held, facts = asked("did you save the report to my desktop?")
    assert held["grounded"] is False and "confidence" not in held
    assert facts["reply_path"] == held["meta"]["response_mode"] != cgg.UNHEDGED_PATH
    settled("above", 135, 0.9, cgg.UNHEDGED_PATH)
    settled("declined", 138, 0.1, facts["reply_path"])
    assert asked("did you save the report to my desktop?")[0], "what became of declining says nothing of replying"
    settled("under", 138, 0.1, cgg.UNHEDGED_PATH)
    assert asked("did you save the report to my desktop?")[0] is None
    ep.forget_fits()


def test_a_question_first_read_as_an_action_is_answered_from_memory_like_any_other(monkeypatch):
    """"Where does my friend Petra live?" was read by a small model as SEARCH_NOTES; with nothing found it was answered as chat
    on what the notes search had brought, and ELI denied knowing Petra though the memory was there."""
    from eli.cognition import gguf_inference as gi
    from eli.memory import get_memory
    from tools.eval import eli_driver as D
    seen = []

    class _Model(D.StubModel):
        def __call__(self, prompt, *, grammar=None, stream=False, **_):
            seen.append(prompt)
            reads = grammar is not None and "intent resolver" in prompt
            return {"choices": [{"text": '{"action":"SEARCH_NOTES","args":{},"confidence":0.9}' if reads
                                 else "{}" if grammar is not None else "She lives in Ashby."}]}
    monkeypatch.setenv("ELI_MODEL_CHOOSES_ACTIONS", "1")
    monkeypatch.setattr(gi, "_llm", None)
    get_memory().store_memory("My friend Petra Calloway lives in Ashby and works as a baker", source="user")
    engine = D.start_engine(D.STUB, background=False)
    try:
        gi._llm = _Model(gi._llm.n_ctx())
        engine.process("where does my friend Petra Calloway live?")
    finally:
        engine.shutdown()
    assert any("intent resolver" in p for p in seen)
    assert "My friend Petra Calloway lives in Ashby" in max((p for p in seen if "intent resolver" not in p), key=len)
