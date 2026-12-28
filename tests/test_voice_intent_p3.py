"""What is said over ELI's voice (perception/voice_intent), on the one voice itself."""
from __future__ import annotations

import pytest

from eli.perception.tts_router import one_voice
from eli.perception.voice_intent import classify_partial_transcript, on_partial_transcript


@pytest.mark.parametrize("said, silenced", [("stop talking please", True), ("wait", True), ("what is the weather today", False)])
def test_telling_eli_to_stop_silences_it(said, silenced):
    stopped = []
    turn = one_voice().take(stop=lambda: stopped.append(True))
    waiting = one_voice().take()
    try:
        intent = on_partial_transcript(said, is_final=True)
        assert intent.should_barge_in is silenced
        assert bool(stopped) is silenced and turn.cut.is_set() is silenced and waiting.cut.is_set() is silenced
        assert one_voice().pending() == (0 if silenced else 2)
    finally:
        one_voice().done(turn)
        one_voice().done(waiting)


def test_barge_in_detected_on_partial():
    intent = classify_partial_transcript("stop wait", is_final=False)
    assert intent.should_barge_in is True and intent.intent == "barge_in"
