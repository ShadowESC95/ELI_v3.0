"""Live session report (2026-10-02): a sarcastic aside followed by a real question
("..., post that letter to the council will you? What is the news headline
about the comet?") split into two sub-questions
(engine.py's multi-question splitter). The first segment is a sarcastic aside,
not a real question, but it still passed the word-count gate, got routed
independently, and landed on a low-confidence identity/memory-dump fallback —
which then got silently concatenated in front of the real news answer.

Fix: each segment's result dict is checked for `confidence`; anything below
0.5 is dropped instead of joined into the final response.
"""
from eli.kernel.engine import CognitiveEngine

COMPOUND = (
    "What is the quickest way to send a recorded letter to the county council "
    "these days? What is the news headline about the comet that passed last "
    "week?"
)


def _engine_with_scripted_segments(responses):
    """Real engine, real splitter logic for the top-level call; recursive
    self.process() calls for each sub-question return the scripted dicts."""
    eng = CognitiveEngine()
    real_process = eng.process
    state = {"n": 0}

    def fake_process(user_input, *a, **kw):
        state["n"] += 1
        if state["n"] == 1:
            return real_process(user_input, *a, **kw)
        return responses[state["n"] - 2]

    eng.process = fake_process
    return eng


def test_low_confidence_segment_is_dropped_not_concatenated():
    eng = _engine_with_scripted_segments([
        {"response": "Personal memory summary from active local DB: ...",
         "confidence": 0.2},
        {"response": "The comet passed closest to the sun last Tuesday.",
         "confidence": 0.95},
    ])
    out = eng.process(COMPOUND, stream=False)
    assert "Personal memory summary" not in out
    assert "The comet passed" in out


def test_both_high_confidence_segments_are_both_kept():
    eng = _engine_with_scripted_segments([
        {"response": "A recorded letter is the quickest way to reach the council.",
         "confidence": 0.9},
        {"response": "The comet passed closest to the sun last Tuesday.",
         "confidence": 0.95},
    ])
    out = eng.process(COMPOUND, stream=False)
    assert "recorded letter" in out
    assert "The comet passed" in out


def test_missing_confidence_is_not_treated_as_low():
    """Not every handler reports confidence — absence must not suppress a
    legitimate answer."""
    eng = _engine_with_scripted_segments([
        {"response": "No confidence field here."},
        {"response": "The comet passed closest to the sun last Tuesday.",
         "confidence": 0.95},
    ])
    out = eng.process(COMPOUND, stream=False)
    assert "No confidence field here" in out
    assert "The comet passed" in out


def test_both_low_confidence_falls_through_to_normal_single_pass():
    """If every segment gets dropped, the splitter must not return an empty
    string — it falls through to the normal, single-query path below it."""
    eng = _engine_with_scripted_segments([
        {"response": "garbage", "confidence": 0.1},
        {"response": "also garbage", "confidence": 0.2},
    ])
    out = eng.process(COMPOUND, stream=False)
    assert out != "garbage\n\nalso garbage"


def test_an_action_that_ran_is_never_dropped_for_the_agent_buss_figure():
    """The figure on an action's reply is the agent bus's retrieval aggregate, nothing about whether
    the action worked: a started background job's notice was dropped at 0.29 and never shown."""
    eng = _engine_with_scripted_segments([
        {"ok": True, "action": "EXAMINE_CODE", "confidence": 0.288,
         "response": "That's started in the background as job #1; ask to check job 1 for the result."},
        {"response": "The comet passed closest to the sun last Tuesday.", "confidence": 0.95},
    ])
    out = eng.process(COMPOUND, stream=False)
    assert "job #1" in out and "The comet passed" in out


def test_an_action_that_failed_says_so_and_is_kept():
    eng = _engine_with_scripted_segments([
        {"ok": False, "action": "OPEN_APP", "confidence": 0.1, "response": "The mail app is not installed."},
        {"response": "The comet passed closest to the sun last Tuesday.", "confidence": 0.95},
    ])
    out = eng.process(COMPOUND, stream=False)
    assert "not installed" in out and "The comet passed" in out


def test_questions_about_elis_own_doing_are_answered_together_and_others_one_by_one():
    """Which messages are split was a list of phrases: "did you even" held a message whole and "did you check"
    did not, and "what the hell" held two questions about heat pumps together. A message is answered whole when
    it is one talk about ELI itself, by the readers every other check about ELI uses."""
    from eli.kernel.engine import _separate_questions
    about_eli = ("Did you check the spreadsheet with the allotment rota I sent over this morning before you answered? "
                 "Have you been telling me the rota was saved when nothing was written anywhere at all?")
    complaint = ("Why did you put the wrong album on again when I asked for the live recording from the festival? "
                 "Are you even listening to the names of the records I say to you every evening?")
    two_topics = ("What the hell is an air source heat pump and how much does one cost to run in a small terraced house? "
                  "What is the best time of year to have one fitted before the weather turns cold?")
    assert _separate_questions(about_eli) == [] and _separate_questions(complaint) == []
    assert [s.split()[:2] for s in _separate_questions(two_topics)] == [["What", "the"], ["What", "is"]]
