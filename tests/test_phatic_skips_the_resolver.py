"""Locks on a greeting not paying for an intent-classification generation.

From a live 2.2.3 session on a 20.71GB model with 9 GPU layers:

    user> hey buddy, you better now?
    [GGUF][TIMING] prompt_tokens=1162  nonstream_call_total=45.898s
    llm_intent: grammar-constrained decode over manifest actions
    [COGNITIVE][TIMING] route=46.884s

Forty-six seconds of inference to conclude "CHAT". The deterministic router
answers the same question in 0.002s when a rule matches, and a phatic fast-path
already existed to skip the resolver entirely — it just did not recognise the
utterance. Two gaps:

  * the casual patterns matched "how'S the x" but not "how IS the x", although
    the normalisation step above them accepts both;
  * "you ok" was in the phrase set while "are you ok" and "you better now" were
    not, so the natural forms each cost a full generation.

The risk in widening this is swallowing a real request, so the state check is
anchored end to end as pronoun + state adjective + optional temporal tail. There
is no verb-plus-object slot for a command to hide in, and the existing technical
-subject guard ("how's the GPU" is a real question, "how's the head" is a hello)
is extended to the same forms rather than bypassed.
"""
import math

import pytest

from tests.test_ollama_host import an_ollama  # noqa: F401 - the fixture

from eli.kernel.engine import _is_brief_phatic_prompt as phatic


@pytest.mark.parametrize("text", [
    "hey buddy, you better now?",
    "are you ok?",
    "you better now?",
    "you alright now?",
    "r you good?",
    "hey buddy, how is the head?",
    "how is the head",
    "are you back to normal",
    "you any better?",
    "you any better",
    "you sorted yet?",
    "hey bud. good morning",
    "hey bud, good morning",
    "Afternoon Eli, how's tricks?",
    "how's tricks",
])
def test_conversational_check_ins_skip_the_resolver(text):
    assert phatic(text)


def test_the_forms_that_already_worked_still_do():
    for text in ("hey, what's up?", "hi", "how are you", "good morning", "thanks"):
        assert phatic(text), text


@pytest.mark.parametrize("text", [
    "fix the router bug in engine.py",
    "open spotify",
    "you should fix the parser",
    "are you able to read this file",
    "show me the test results",
    "what did you find",
    "remember that I prefer thorough answers",
])
def test_real_requests_are_not_swallowed(text):
    assert not phatic(text)


@pytest.mark.parametrize("subject", [
    "gpu", "cpu", "memory", "database", "disk", "network", "tests", "model", "index",
])
def test_technical_subjects_stay_substantive(subject):
    """"How's the head" is a hello; "how's the GPU" is a real question that must
    keep its evidence gathering. The guard has to cover BOTH phrasings."""
    assert not phatic(f"how's the {subject}")
    assert not phatic(f"how is the {subject}")


def test_the_state_check_cannot_carry_an_object():
    """Anchored end-to-end: anything after the state word other than a temporal
    tail means it is not a bare check-in."""
    assert not phatic("you good to open the file")
    assert not phatic("are you ok with deleting that")
    assert not phatic("you better fix the parser")


def test_the_resolver_is_skipped_when_the_prompt_is_phatic(monkeypatch):
    """A greeting the rules leave to chat is read as talk by the router (command_parser.read_as_talk) and
    the engine takes the router's answer, so the resolver is never asked. The engine's own fast path
    sent every greeting to chat before the router: "what's new?" never reached the news there, while
    route() gave the news."""
    import eli.cognition.llm_intent as llm_intent
    from eli.kernel.engine import CognitiveEngine
    asked = []
    monkeypatch.setattr(llm_intent, "parse_cached", lambda *a, **k: asked.append(a))
    ce = CognitiveEngine.__new__(CognitiveEngine)
    for text in ("hey buddy, you better now?", "how's tricks", "you sorted yet?"):
        intent = ce._parse_intent(text, [])
        assert intent.get("action") == "CHAT", (text, intent)
        assert (intent.get("meta") or {}).get("matched_by") == "parser.talk", (text, intent)
    assert not asked


@pytest.mark.parametrize("said", ["what's new?", "thanks", "How is the codebase?"])
def test_the_engine_routes_a_greeting_shaped_request_as_route_does(said):
    """The engine's greeting fast path took these before the router: "what's new?" was chat in the
    engine and the news through route()."""
    from eli.execution.router_enhanced import route
    from eli.kernel.engine import CognitiveEngine
    ce = CognitiveEngine.__new__(CognitiveEngine)
    assert ce._parse_intent(said, [])["action"] == route(said)["action"]


def test_compound_phatic_beats_self_report_router():
    """Greeting + casual 'notice changes recently' must stay CHAT, not SELF_REPORT."""
    from eli.kernel.engine import CognitiveEngine, _is_brief_phatic_prompt as phatic
    text = "hey pal, you good? notice any changes recently?"
    assert phatic(text)
    ce = CognitiveEngine.__new__(CognitiveEngine)
    intent = ce._parse_intent(text, [])
    assert intent.get("action") == "CHAT"
    assert (intent.get("meta") or {}).get("matched_by") == "parser.talk"


def test_casual_notice_changes_recently_not_self_report():
    from eli.execution.router_enhanced import route_intent
    r = route_intent("notice any changes recently?")
    assert r.get("action") != "SELF_REPORT", r
    from eli.kernel.engine import _phatic_rapport_style_rule as rule

    text = rule()
    assert "2" in text and "4" in text
    assert "telegraphic" in text.lower() or "parrot" in text.lower()
    assert "functioning as intended" in text


def test_phatic_generation_budget_allows_personality():
    from eli.kernel.stages._common import _phatic_generation_budget

    assert _phatic_generation_budget() >= 128


def test_what_no_rule_reads_is_the_models_to_read_however_it_is_worded(an_ollama, monkeypatch):
    """"poke me in a quarter of an hour" starts with no command's verb, so a word rule called it talk and no model, however
    good, was asked. A greeting and what is plainly told still ask none, nor does a model that has not shown it can choose."""
    from eli.cognition import llm_intent
    from eli.kernel.engine import CognitiveEngine
    from tests.test_ollama_host import _load, _use
    _use(an_ollama)
    _load()
    llm_intent._cache.clear()
    ce = CognitiveEngine.__new__(CognitiveEngine)
    ce.memory = None
    said = "poke me in a quarter of an hour"
    an_ollama.says = ['{"action": "SET_TIMER", "args": {"duration": 15, "unit": "minutes"}, "confidence": 0.9}']
    monkeypatch.setenv("ELI_MODEL_CHOOSES_ACTIONS", "0")
    asked = an_ollama.paths().count("/api/generate")
    assert ce._parse_intent(said, [])["action"] == "CHAT"
    monkeypatch.setenv("ELI_MODEL_CHOOSES_ACTIONS", "1")
    for talk in ("morning eli, how are you?", "it was a long day at work"):
        assert ce._parse_intent(talk, [])["action"] == "CHAT"
    assert an_ollama.paths().count("/api/generate") == asked
    got = ce._parse_intent(said, [])
    assert got["action"] == "SET_TIMER" and got["confidence"] > 0.9
    assert an_ollama.paths().count("/api/generate") == asked + 1


def test_a_reading_more_likely_wrong_than_not_is_not_carried_out(an_ollama, monkeypatch):
    """The model writes that it is 95% sure of a wrong reading as of a right one. The chance it gave the action's name says
    more, and what became of its earlier readings puts that right."""
    from eli.cognition import epistemics, llm_intent
    from eli.kernel.engine import CognitiveEngine
    from tests.test_ollama_host import _load, _use
    _use(an_ollama)
    _load()
    monkeypatch.setenv("ELI_MODEL_CHOOSES_ACTIONS", "1")
    ce = CognitiveEngine.__new__(CognitiveEngine)
    ce.memory = None
    an_ollama.says = ['{"action": "SET_TIMER", ', '"args": {"duration": 15}, "confidence": 0.95}']

    def read(chance):
        llm_intent._cache.clear()
        an_ollama.sure = math.log(chance)
        return ce._parse_intent("poke me in a quarter of an hour", [])
    assert read(0.3)["action"] == "CHAT"
    got = read(0.7)
    assert got["action"] == "SET_TIMER" and abs(got["confidence"] - 0.7) < 0.01, "with no outcomes yet, the chance itself"
    for n in range(12):
        epistemics.assess(epistemics.ROUTE, 0.7 if n % 2 else 0.99, request_id=f"route:r{n}", class_="llm_intent",
                          features={"stage_rank": 3, "parser_agrees": None})
        epistemics.settle(f"route:r{n}", n % 2 == 0, kind=epistemics.ROUTE)
    epistemics.forget_fits()
    assert read(0.7)["action"] == "CHAT" and read(0.99)["action"] == "SET_TIMER", "readings this unsure turned out wrong"
