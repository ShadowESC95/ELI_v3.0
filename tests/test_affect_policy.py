"""How the user feels changes what ELI does: frustration shortens and stops hedging, a low mood holds ELI's own
initiative, one read changes nothing, and crisis stays with the crisis path. Real reads through the real stores."""
from __future__ import annotations

import time

import pytest

from eli.cognition import affect_policy as ap, emotion_timeline as et, tone_adaptor


@pytest.fixture(autouse=True)
def fresh_reads():
    def clear():
        conn = et._connect()
        try:
            et._ensure(conn)
            conn.execute("DELETE FROM emotion_events")
            conn.commit()
        finally:
            conn.close()
    clear()
    tone_adaptor.note_user_text("")
    yield
    clear()
    tone_adaptor.note_user_text("")


def _said(words: str) -> None:
    tone_adaptor.note_user_text(words)


def _reads(emotion: str, n: int, *, confidence: float = 0.9) -> None:
    """n reads of `emotion`, five minutes apart, the last a minute ago."""
    for i in range(n):
        assert et.record(emotion, confidence=confidence, source="text", user_text=f"read {i}")
    conn = et._connect()
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM emotion_events ORDER BY id").fetchall()]
        now = time.time()
        for back, rid in enumerate(reversed(ids)):
            conn.execute("UPDATE emotion_events SET ts = ? WHERE id = ?", (now - 60.0 - 300.0 * back, rid))
        conn.commit()
    finally:
        conn.close()


def test_neutral_changes_nothing():
    _said("what time is the train tomorrow")
    assert not ap.current_policy().active


def test_one_read_changes_nothing():
    _said("this is so annoying")
    p = ap.current_policy()
    assert not p.active and p.reason == "no confident read"


def test_frustration_held_over_reads_shortens_stops_hedging_and_holds_initiative():
    _reads("angry", 4)
    _said("this is infuriating")
    p = ap.current_policy()
    assert p.prefer_brevity and p.prefer_certainty and p.defer_proactive
    assert p.offer_to_take_over, "a mood held over several reads is a pattern"
    assert ap.should_defer_proactive() == (True, p.reason)
    directive = ap.directive()
    assert "briefly" in directive.lower() and "angry" not in directive.lower()


def test_a_low_mood_holds_initiative_without_offering_to_take_over():
    _reads("sad", 4)
    _said("i'm heartbroken")
    p = ap.current_policy()
    assert p.defer_proactive and p.prefer_brevity and not p.offer_to_take_over


def test_a_good_mood_holds_nothing_back():
    _reads("joyful", 4)
    _said("this made my day")
    assert ap.current_policy().defer_proactive is False
    assert ap.directive() == ""


def test_a_voice_read_as_hopeless_is_the_crisis_paths():
    from eli.perception import voice_profile
    voice_profile.set_last_tone({"ok": True, "emotion": "hopeless", "emotion_confidence": 0.9})
    try:
        p = ap.current_policy()
    finally:
        voice_profile.set_last_tone({})
    assert not p.active and "crisis" in p.reason


def test_a_standing_mood_is_named_by_one_table_for_the_tone_and_the_policy():
    for sign, emotion in et.STATE_AS_EMOTION.items():
        assert et.valence_of(emotion) == sign
        assert emotion in tone_adaptor._RESPONSE_POLICY
    assert et.STATE_AS_EMOTION["negative"] in ap._FRUSTRATED
