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
    # a section set out as a heading or in bold is one: "# SUMMARY" was dropped as having none of the note's sections
    ("# SUMMARY\nThe user and ELI talked about the rent being due on Friday.\n\n## Open threads\n- the lease", True),
    ("**Summary:** The user and ELI talked about the rent being due on Friday.", True),
])
def test_a_session_summary_is_kept_only_when_it_is_one(monkeypatch, summary, kept):
    from eli.runtime import profile_extractor as pe

    class _Broker:
        gguf_ready = True

        def infer(self, *a, **k):
            return summary

    note = pe._llm_summarise_session("User: hi\nELI: hello", broker=_Broker())
    assert bool(note) == kept
    if kept:
        assert note.startswith("SUMMARY: The user and ELI talked"), note


def test_markup_and_a_stated_end_of_working_are_not_a_reply():
    """A run of v3 with LFM2.5-8B-A1B (2026-12-05) showed "END OF THINKING", "<br>" and "</thought>" as whole
    replies: each had a word in it, so it counted as one."""
    from eli.cognition import reply_check as rc
    for nothing in ("END OF THINKING", "<br>", "</thought>", "Final answer:", "<|im_end|>", "&nbsp;"):
        assert rc.problem(nothing, "you alive?") == rc.EMPTY, nothing
    for reply in ("<b>Yes</b>, it ran.", "The answer is 4.", "Thinking about it, yes.", "End of the line for that idea."):
        assert rc.problem(reply, "you alive?") is None, reply


def test_a_reply_that_reads_the_prompt_back_is_never_served_as_one():
    """With LFM2.5-8B-A1B a reply came out as ELI's own prompt: section tags ("[CONTINUITY GUARD]"), a line of it
    with a word re-spelt, and "Use the name freely." Each was too short or not word for word to count as read
    back, and when every sentence was dropped the dropped text was served "so the reply is never empty"."""
    from eli.cognition import self_claims as sc
    from eli.cognition.reply_check import EMPTY, held_back
    prompt = ("[PROACTIVE AWARENESS]\n[frequent_behavior] Frequent behaviour: next media (×20) — offer to streamline\n"
              "[CONTINUITY GUARD]\nUse the name freely. Never pretend not to know it.\n[today 16:20] User: hello\n")
    reply = ("[PROACTIVE AWARENESS]\n[frequent_behavior] Frequent behavior: next media (×20) — offer to streamline\n\n"
             "[CONTINUITY GUARD]\n\nUse the name freely.\n\n[today 16:20]")
    served = "".join(sc.gate_stream([reply], instructions=prompt))
    assert "[" not in served and "freely" not in served
    assert served.strip() == held_back(EMPTY)
    # a reply of its own is untouched, and markup before it is not shown as a reply's start
    ok = "".join(sc.gate_stream(["<br>\nYes, I'm here and running fine.\n"], instructions=prompt))
    assert ok.strip() == "Yes, I'm here and running fine."


def test_a_reply_stitched_from_its_prompt_or_telling_of_the_conversation_is_not_served():
    """Seen with v2.5.43 on small models: a reply made of the profile's fragments joined up ("User manages the
    model settings; User is named Sam; …"), one that narrated its prompt ("It appears you are asking for a
    response to the user's greeting. Keep in mind that ELI is designed to respond naturally"), and one that
    copied the conversation's record ("[20:19] User: …"). None was a line of the prompt word for word."""
    from eli.cognition import self_claims as sc
    prompt = ("User profile:\nUser manages the model settings and switches between models often.\n"
              "User prefers direct answers over long explanations.\nUser is named Sam.\n"
              "Respond naturally and with continuity, in your own voice.\n"
              "[20:19] User: tell me more about the garden plan\n")
    stitched = ("Sam: User manages the model settings and switches between models often; "
                "User prefers direct answers over long explanations.")
    narrated = "It appears you are asking for a response to the user's greeting."
    third = "Keep in mind that ELI is designed to respond naturally."
    record = '[20:19] User: "tell me more about the garden plan"'
    for reply in (stitched, narrated, third, record):
        check = sc._Check("", prompt)
        assert check.why(reply), reply
    # a reply in its own voice is untouched, and so is one the message asks for in those terms
    for reply, asked in (("Head's fine. The model is loaded and answering.", "how's the head?"),
                         ("The user guide is in the docs folder.", "where is the user guide?"),
                         ("At 20:19 you asked about the garden plan.", "what did I ask earlier?")):
        check = sc._Check("", prompt)
        check._asked = asked
        assert not check.why(reply), reply


def test_a_record_line_that_says_what_was_done_is_a_report_not_a_copied_transcript():
    from eli.cognition import self_claims as sc
    check = sc._Check("", "")
    assert not check.why("- [today 18:34] “what has been going on?” -> CHAT (quick, 1 s): ok")
    assert check.why("[today 20:21]") and check.why("[today 20:498657")


def test_a_reply_opening_in_the_prompt_s_register_is_held_and_asked_again():
    """The start of a reply that reads out the profile ("User manages the model settings; User is named …") or
    speaks of ELI by name ("ELI is designed to respond naturally …") is the prompt, not a reply. A message that
    itself speaks of users or of ELI, as a word ("believe" is no mention of ELI), may have them in its answer."""
    from eli.cognition import reply_check as rc
    assert rc.problem("Sam: User manages the model settings; User prefers short answers.", "you ok?") == rc.REASONING
    assert rc.problem("ELI is designed to respond naturally and with continuity.", "I believe you're fine?") == rc.REASONING
    assert rc.problem("ELI is the assistant on this machine, and that's me.", "what is eli?") is None
    assert rc.problem("Each user prefers a different voice, so it is a setting.", "do users get their own voice?") is None
