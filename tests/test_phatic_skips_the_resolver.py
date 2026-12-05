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
import pytest

from eli.kernel.engine import _is_brief_phatic_prompt as phatic


# ── the utterances that were paying 46 seconds ─────────────────────────────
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


# ── and the ones that must still reach the router ──────────────────────────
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


# ── and no generation is spent on one ──────────────────────────────────────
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
    r = route_intent("notice any changes recently?", context=[])
    assert r.get("action") != "SELF_REPORT", r
    from eli.kernel.engine import _phatic_rapport_style_rule as rule

    text = rule()
    assert "2" in text and "4" in text  # 2–4 sentences
    assert "telegraphic" in text.lower() or "parrot" in text.lower()
    assert "functioning as intended" in text


def test_phatic_generation_budget_allows_personality():
    from eli.kernel.engine import _phatic_generation_budget

    assert _phatic_generation_budget() >= 128
