"""What a weak model wrote is shown only when it is a reply (eli/cognition/reply_check.py).

ELI v3 3.0.179, run with a 2-bit file of a model with one billion active parameters, answered
"hey pal, what's up" with its reasoning about its own instructions ("Okay, let's break down what
the user is asking for..."), "what?" with a lone "-" (shown as an empty reply) and "hello??" with
"Hello,", and kept "</thought>\\n</dusc\\n</deduction>..." as the session's summary."""

from __future__ import annotations

import pytest

from eli.cognition import reply_check as rc


@pytest.mark.parametrize("text,asked,kind", [
    ("Okay, let's break down what the user is asking for. They're providing a specific format",
     "hey pal, what's up", rc.REASONING),
    ("The user wants a greeting in ELI's voice.", "hello", rc.REASONING),
    ("Let me analyze the request. The format requires a greeting.", "hi", rc.REASONING),
    ("-", "what?", rc.EMPTY),
    ("  \n ", "what?", rc.EMPTY),
    ("Hello,", "hello??", rc.CUT_SHORT),
    ("Hey! Not much. What are you working on?", "hey pal, what's up", None),
    ("Let's break it down: the rent is due Friday.", "when is rent due?", None),
    ("Let me think about the request you made earlier.", "remind me what I asked", None),
    ("The user's request under Article 15 is a right of access.", "what is the user's request in GDPR?", None),
    ("Hi!", "hi", None),
    ("Sure.", "ok", None),
])
def test_what_is_not_a_reply_is_named(text, asked, kind):
    assert rc.problem(text, asked) == kind


def test_a_reply_is_judged_by_its_first_sentence_or_its_first_lines():
    assert not rc.ready("Hello,") and not rc.ready("Hey! Not much")
    assert rc.ready("Okay, let's break down what the user is asking for. They")
    assert rc.ready("x" * rc.HEAD_CHARS)
    assert "held it back" in rc.held_back(rc.REASONING) and "nothing to say" in rc.held_back(rc.EMPTY)


def _engine(monkeypatch, streamed, again="", retried=""):
    """An engine whose model streams `streamed`, answers `again` when asked again without
    streaming, and whose full non-streamed reply is `retried`."""
    from eli.kernel.engine import CognitiveEngine
    from eli.kernel.stages import generation as gen_mod

    eng = CognitiveEngine()
    eng._gguf_available = True

    def _generate(*a, **k):
        if k.get("stream"):
            return iter([{"response": piece} for piece in streamed])
        return again

    monkeypatch.setattr(gen_mod.gguf_inference, "generate", _generate, raising=False)
    monkeypatch.setattr(gen_mod.gguf_inference, "is_cancel_requested", lambda: False)
    monkeypatch.setattr(eng, "_get_chat_response", lambda *a, **k: retried)
    return eng


@pytest.mark.parametrize("asked", ["hey pal, what's up", "tell me about tides"])
@pytest.mark.parametrize("streamed,retried,shown", [
    # the logged turns
    (["Okay, let's break down ", "what the user is asking for. ", "They're providing"], "Hey! Not much, you?",
     "Hey! Not much, you?"),
    (["-"], "", rc.held_back(rc.EMPTY)),
    (["Hello,"], "Hello! What's up?", "Hello! What's up?"),
    # asking again is no better: the first reply if it was only cut short, else the plain words
    (["Hello,"], "The user wants a greeting.", "Hello,"),
    (["Okay, let's break down what the user is asking for. "], "The user wants a greeting.",
     rc.held_back(rc.REASONING)),
    (["Okay, let's break down what the user is asking for. "], "", rc.held_back(rc.REASONING)),
    # a reply streams as before, and one shorter than a sentence is shown whole
    (["Hey! ", "Not much. ", "What are you ", "working on?"], "", "Hey! Not much. What are you working on?"),
    (["Hi"], "", "Hi"),
])
def test_the_stream_shows_only_a_reply(monkeypatch, asked, streamed, retried, shown):
    eng = _engine(monkeypatch, streamed, retried=retried)
    assert "".join(eng._stream_model_response(asked, "")) == shown


def test_a_bad_start_stops_the_model_instead_of_reading_it_to_the_end(monkeypatch):
    from eli.kernel.engine import CognitiveEngine
    from eli.kernel.stages import generation as gen_mod

    read = []

    def _generate(*a, **k):
        def pieces():
            for piece in ["Okay, let's break down ", "what the user is asking for. "] + ["more "] * 50:
                read.append(piece)
                yield {"response": piece}
        return pieces() if k.get("stream") else ""

    eng = CognitiveEngine()
    eng._gguf_available = True
    monkeypatch.setattr(gen_mod.gguf_inference, "generate", _generate, raising=False)
    monkeypatch.setattr(gen_mod.gguf_inference, "is_cancel_requested", lambda: False)
    monkeypatch.setattr(eng, "_get_chat_response", lambda *a, **k: "Fine, you?")
    assert "".join(eng._stream_model_response("tell me about tides", "")) == "Fine, you?"
    assert len(read) < 5


@pytest.mark.parametrize("summary,kept", [
    ("</thought>\n</dusc\n</deduction>\n" + "</deduction>\n" * 20, False),
    ("SUMMARY: The user and ELI talked about the rent being due on Friday.", True),
    ("Just some words with no section at all, long enough to pass a length check.", False),
])
def test_a_session_summary_is_kept_only_when_it_is_one(monkeypatch, summary, kept):
    from eli.runtime import profile_extractor as pe

    class _Broker:
        gguf_ready = True

        def infer(self, *a, **k):
            return summary

    assert bool(pe._llm_summarise_session("You: hi\nELI: hello", broker=_Broker())) == kept
