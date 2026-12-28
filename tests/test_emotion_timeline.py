"""How the user has been feeling: reads kept in the real store (the sandbox's user.sqlite3), dated as written, and
the mood they add up to, raised once."""
import time

import pytest

from eli.cognition import emotion_timeline as et
from eli.perception import voice_profile


def _clear():
    conn = et._connect()
    try:
        et._ensure(conn)
        conn.execute("DELETE FROM emotion_events")
        conn.commit()
    finally:
        conn.close()
    et._last_turn = ""
    et._raised_path().unlink(missing_ok=True)


@pytest.fixture(autouse=True)
def clean_slate():
    _clear()
    voice_profile.set_last_tone({})
    yield
    _clear()


def _date_reads(gap_s=300.0):
    """Every read five minutes after the one before, the last a minute ago, in the order written."""
    conn = et._connect()
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM emotion_events ORDER BY id").fetchall()]
        now = time.time()
        for back, rid in enumerate(reversed(ids)):
            conn.execute("UPDATE emotion_events SET ts = ? WHERE id = ?", (now - 60.0 - gap_s * back, rid))
        conn.commit()
    finally:
        conn.close()


def _seed(emotion, n, *, user_id="u1", confidence=0.8, action="", prefix="turn"):
    for i in range(n):
        assert et.record(emotion, expressed="calm", confidence=confidence, source="text",
                         user_text=f"{prefix}-{emotion}-{i}", user_id=user_id, eli_prior_action=action)
    _date_reads()


def test_record_and_read_back():
    assert et.record("irritated", expressed="calm", confidence=0.7, source="text",
                     user_text="the printer jammed again", user_id="u1")
    rows = et.recent(limit=5, user_id="u1")
    assert [(r["detected"], r["valence"], r["user_text"]) for r in rows] == [
        ("irritated", "negative", "the printer jammed again")]


def test_one_read_is_kept_per_turn():
    from eli.kernel import request_context
    token = request_context.request_id_var.set("turn-1")
    try:
        assert et.record("sad", user_text="the same words", user_id="u1", confidence=0.8)
        assert not et.record("sad", user_text="the same words", user_id="u1", confidence=0.8)
    finally:
        request_context.request_id_var.reset(token)
    assert len(et.recent(user_id="u1")) == 1


def test_an_empty_read_is_not_kept():
    assert not et.record("", user_text="x", user_id="u1")
    assert et.recent(user_id="u1") == []


def test_reads_come_back_newest_first_and_each_users_own():
    _seed("happy", 2, user_id="alice")
    _seed("sad", 3, user_id="bob")
    assert [r["detected"] for r in et.recent(user_id="alice")] == ["happy", "happy"]
    assert len(et.recent(user_id="bob")) == 3


@pytest.mark.parametrize("emotion,expected", [
    ("sad", "negative"), ("angry", "negative"), ("irritated", "negative"),
    ("happy", "positive"), ("joyful", "positive"), ("ecstatic", "positive"),
    ("neutral", "neutral"), ("calm", "neutral"), ("professional", "neutral"),
    ("something_unknown", "neutral"),
])
def test_valence_classification(emotion, expected):
    assert et.valence_of(emotion) == expected


def test_one_bad_sentence_is_not_a_mood():
    _seed("calm", 4)
    _seed("irritated", 1, prefix="later")
    a = et.assess(user_id="u1")
    assert a["state"] == "neutral" and a["affect"]["valence"] < 0
    assert not a["should_checkin"] and "no mood" in a["reason"]


@pytest.mark.parametrize("emotion,state", [("irritated", "negative"), ("joyful", "positive")])
def test_a_mood_held_over_reads_is_raised(emotion, state):
    _seed(emotion, 3)
    a = et.assess(user_id="u1")
    assert a["state"] == state and a["run_length"] == 3 and a["dominant"] == emotion
    assert a["should_checkin"] and "±" in a["reason"]
    assert a["affect"]["reads"] == 3 and 0 < a["confidence"] <= 1


def test_reads_the_reader_was_unsure_of_raise_nothing():
    _seed("irritated", 3, confidence=0.3)
    assert not et.assess(user_id="u1")["should_checkin"]


def test_calm_reads_raise_nothing():
    _seed("calm", 5)
    assert not et.assess(user_id="u1")["should_checkin"]


def test_a_mood_is_raised_once_and_a_new_one_is_raised_again():
    _seed("irritated", 3)
    block = et.evidence_block(user_id="u1")
    assert block and "measured" in block
    again = et.assess(user_id="u1")
    assert not again["should_checkin"] and again["reason"] == "already raised"
    assert et.evidence_block(user_id="u1") == ""
    _seed("joyful", 6, prefix="later")
    turned = et.assess(user_id="u1")
    assert turned["state"] == "positive" and turned["should_checkin"]


def test_no_reads_is_said_not_guessed():
    a = et.assess(user_id="u1")
    assert not a["should_checkin"] and a["reason"] == "no reads"


def test_when_the_mood_turned_and_what_eli_had_just_done_are_kept():
    _seed("calm", 4, action="TIME")
    assert et.record("angry", confidence=0.8, user_text="that is the wrong song", user_id="u1",
                     eli_prior_action="PLAY_MEDIA")
    _seed("angry", 2, prefix="after")
    a = et.assess(user_id="u1")
    assert a["state"] == "negative" and a["transition"] == {"from": "neutral", "to": "negative"}
    assert a["trigger_action"] == "PLAY_MEDIA" and a["trigger_text"] == "that is the wrong song"
    facts = et.facts(a)
    assert any("PLAY_MEDIA" in f for f in facts) and any("wrong song" in f for f in facts)


def test_a_low_mood_is_unusual_for_someone_usually_calm_and_not_for_someone_usually_low():
    _seed("calm", 12, user_id="calm-one")
    _seed("angry", 3, user_id="calm-one", prefix="later")
    assert et.assess(user_id="calm-one")["unusual"]
    _clear()
    _seed("sad", 12, user_id="low-one")
    _seed("angry", 3, user_id="low-one", prefix="later")
    low = et.assess(user_id="low-one")
    assert low["state"] == "negative" and not low["unusual"]


def test_the_trend_is_this_conversations_reads_oldest_first():
    for i, emotion in enumerate(["calm", "irritated", "angry"]):
        et.record(emotion, user_text=f"t{i}", user_id="u1", session_id="talk-a", confidence=0.8)
    et.record("joyful", user_text="elsewhere", user_id="u1", session_id="talk-b", confidence=0.8)
    _date_reads()
    assert et.trend_line(user_id="u1", session_id="talk-a") == \
        "[Recent emotional read of the user, oldest→newest: calm → irritated → angry.]"


def test_the_trend_says_nothing_for_calm_or_a_single_read():
    _seed("neutral", 3)
    assert et.trend_line(user_id="u1", session_id="") == ""
    _clear()
    et.record("angry", user_text="one", user_id="u1", session_id="talk-a", confidence=0.8)
    assert et.trend_line(user_id="u1", session_id="talk-a") == ""


def test_turned_off_it_keeps_and_raises_nothing(monkeypatch):
    monkeypatch.setenv("ELI_EMOTION_MEMORY", "0")
    assert not et.enabled()
    assert not et.record("angry", user_text="off", user_id="u1")
    assert et.recent(user_id="u1") == []
    assert et.assess(user_id="u1")["reason"] == "disabled"


def _reads(labels, *, confidence=0.8, gap_s=60.0, now=None, arousal=None):
    """Reads `gap_s` apart, the last one at `now`, as a turn assesses right after its read."""
    import time as _t
    now = now if now is not None else _t.time()
    return [{"ts": now - gap_s * (len(labels) - 1 - i), "valence": v, "detected": v, "confidence": confidence,
             "arousal": arousal} for i, v in enumerate(labels)]


def test_one_read_is_a_spike_three_are_a_state_and_the_filter_says_how_sure():
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    one = af.estimate(rows=_reads(["negative"], now=now), now=now)
    three = af.estimate(rows=_reads(["negative"] * 3, now=now), now=now)
    assert one.label == "neutral" and abs(one.valence) < af.STATE_MIN
    assert three.label == "negative" and three.valence < -af.STATE_MIN and three.valence / three.var_valence ** 0.5 <= -af.Z_SIG
    assert three.var_valence < one.var_valence, "more reads, less doubt"
    assert 0.9 < three.confidence <= 1.0 and three.run_length == 3


def test_reads_the_reader_was_unsure_of_move_the_state_less():
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    sure = af.estimate(rows=_reads(["negative"] * 4, confidence=0.9, now=now), now=now)
    unsure = af.estimate(rows=_reads(["negative"] * 4, confidence=0.3, now=now), now=now)
    assert sure.valence < unsure.valence < 0 and unsure.label == "neutral"


def test_the_state_fades_toward_neutral_when_nothing_is_heard():
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    rows = _reads(["negative"] * 3, gap_s=600.0, now=now)
    then = af.estimate(rows=rows, now=now)
    later = af.estimate(rows=rows, now=now + 6 * 3600.0)
    assert then.label == "negative" and later.label == "neutral" and abs(later.valence) < abs(then.valence)
    assert later.var_valence > then.var_valence, "doubt grows back while nothing is heard"


def test_arousal_is_read_from_the_voice_only_and_missing_reads_are_simply_not_observed():
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    rows = _reads(["positive"] * 3, now=now, arousal=0.8)
    rows[1]["arousal"] = None
    state = af.estimate(rows=rows, now=now)
    assert state.arousal > 0.3 and state.var_arousal < af.FLOOR_PRIOR
    assert af.estimate(rows=_reads(["positive"] * 3, now=now), now=now).arousal == 0.0


def test_the_time_constant_and_the_wander_are_this_users_own():
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    turning = af.estimate(rows=_reads(["negative"] * 4 + ["positive"] * 4 + ["negative"] * 4, gap_s=120.0, now=now), now=now)
    steady = af.estimate(rows=_reads(["negative"] * 12, gap_s=1800.0, now=now), now=now)
    assert (turning.tau_minutes, turning.q_scale) != (steady.tau_minutes, steady.q_scale)
    assert turning.tau_minutes <= steady.tau_minutes and steady.q_scale <= turning.q_scale
    assert af.identify(af.observations(_reads(["negative"] * 2, now=now))) == \
        (af.TAU_GRID_MINUTES[len(af.TAU_GRID_MINUTES) // 2], af.Q_GRID[len(af.Q_GRID) // 2]), "too few reads to tell"


def test_a_mood_that_turns_after_a_long_calm_is_seen_within_a_few_reads():
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    state = af.estimate(rows=_reads(["neutral"] * 22 + ["negative"] * 3, gap_s=300.0, now=now), now=now)
    assert state.label == "negative" and state.run_length == 3


def test_the_assessment_carries_the_state_and_still_gates_a_checkin():
    _seed("irritated", 3)
    out = et.assess(user_id="u1")
    assert out["state"] == "negative" and out["should_checkin"] and out["run_length"] == 3
    assert out["affect"]["valence"] < 0 and out["affect"]["reads"] == 3 and 0 < out["confidence"] <= 1
    assert "±" in out["reason"]


def _mixed(spec, *, gap_s=120.0, now):
    """Reads from [(label, confidence), ...], `gap_s` apart, the last at `now`."""
    return [{"ts": now - gap_s * (len(spec) - 1 - i), "valence": v, "detected": v, "confidence": c,
             "arousal": None} for i, (v, c) in enumerate(spec)]


def test_turns_with_nothing_read_do_not_pin_the_state_to_neutral():
    """A turn with no sign is kept as neutral at sureness 0. Its noise was the smallest there is,
    so twenty such turns made eight angry reads in a row barely move the state."""
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    rows = _mixed([("neutral", 0.0)] * 20 + [("negative", 0.7)] * 8, now=now)
    state = af.estimate(rows=rows, now=now)
    assert state.label == "negative" and state.reads == 8
    alone = af.estimate(rows=rows[20:], now=now)
    assert abs(state.valence - alone.valence) < 1e-9, "a turn with nothing read is no observation"


def test_a_read_the_reader_was_barely_sure_of_says_little():
    """Read as seeing the state whole, a read at sureness 0.1 had the noise of one at 0.9 (c(1 − c)):
    twenty barely-sure neutral reads held off two sure angry ones that alone make a state."""
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    two = [("negative", 0.8)] * 2
    assert af.estimate(rows=_mixed(two, now=now), now=now).label == "negative"
    after_weak = af.estimate(rows=_mixed([("neutral", 0.1)] * 20 + two, now=now), now=now)
    after_sure = af.estimate(rows=_mixed([("neutral", 0.9)] * 20 + two, now=now), now=now)
    assert after_weak.label == "negative"
    assert abs(after_sure.valence) < abs(after_weak.valence), "sure neutral reads say more than unsure ones"


def test_one_sure_read_after_many_barely_sure_ones_is_still_a_spike():
    """The reads' noise floor was half the variance of successive reads counted by number: twenty
    barely-sure neutral reads (each observes 0) measured it as almost nothing, so one sure angry read
    after them was a mood where alone it is a spike. Each difference now counts as far as its reads
    see the state, and two sure reads after the weak ones still make the state."""
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    weak = [("neutral", 0.1)] * 20
    for sure in (0.7, 0.8, 0.9):
        for gap in (60.0, 120.0, 300.0):
            alone = af.estimate(rows=_mixed([("negative", sure)], gap_s=gap, now=now), now=now)
            after = af.estimate(rows=_mixed(weak + [("negative", sure)], gap_s=gap, now=now), now=now)
            assert alone.label == "neutral"
            assert after.label == "neutral", (sure, gap, after.valence, after.var_valence)
    assert af.estimate(rows=_mixed(weak + [("negative", 0.8)] * 2, now=now), now=now).label == "negative"
    obs = af.observations(_mixed(weak, now=now))
    assert af._spreads(obs)["floor_v"] > af.FLOOR_PRIOR / 2, "reads that barely see the state measure little"
    sure_obs = af.observations(_mixed([("neutral", 0.9)] * 20, now=now))
    assert af._spreads(sure_obs)["floor_v"] < af.FLOOR_PRIOR / 10, "reads that see it measure it"


def test_reads_with_no_noise_left_are_weighed_without_dividing_by_nothing():
    """A floor measured as none, with reads sure to the full at one moment, leaves a read nothing to
    weigh; the filter keeps the state it has."""
    from eli.cognition import affect_state as af
    now = 1_700_000_000.0
    rows = [{"ts": now, "valence": "negative", "detected": "negative", "confidence": 1.0, "arousal": 0.5}
            for _ in range(4)]
    state = af.estimate(rows=rows, now=now)
    assert state.label == "negative" and state.reads == 4


def test_a_turn_with_no_sign_is_kept_as_nothing_read_not_as_the_standing_mood():
    """With nothing read the tone falls back to the affect state; recorded as a read, the state was
    fed its own output and stayed negative for every calm turn after."""
    from eli.cognition import tone_adaptor as ta
    _seed("angry", 3, confidence=0.7)
    assert et.assess(user_id="u1")["state"] == "negative"
    for i in range(10):
        ta.build_situation_brief(f"the bus timetable for stop {i}", user_id="u1", include_voice_cue=False)
    newest = et.recent(limit=10, user_id="u1")
    assert len(newest) == 10
    assert all(r["detected"] == "neutral" and float(r["confidence"]) == 0.0 for r in newest)
    from eli.cognition import affect_state as af
    assert af.estimate(user_id="u1").reads == 3, "the three reads are all the state rests on"


def test_looking_makes_no_store(tmp_path, monkeypatch):
    """The world's thread reads the mood from the first event on: the empty file that left stood where ELI's memory was about to be made."""
    from eli.core.paths import user_db_path
    from tests._state_env import state_env
    for name, value in state_env(tmp_path / "new").items():
        monkeypatch.setenv(name, value)
    assert et.recent() == [] and not user_db_path().exists()
