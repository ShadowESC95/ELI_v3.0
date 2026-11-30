"""Session-end continuity: in-depth LLM session summary, recent-sessions digest,
and preference-weighted recall (the user's 3-part memory upgrade)."""
import sqlite3
import time
from pathlib import Path

from eli.runtime import profile_extractor as pe
from eli.cognition import persona_updater as pu


def _seed_turns(db: Path):
    pe.ensure_profile_tables(db)
    con = sqlite3.connect(str(db))
    con.execute(
        "CREATE TABLE IF NOT EXISTS conversation_turns("
        "id INTEGER PRIMARY KEY, session_id TEXT, user_id TEXT, role TEXT, "
        "content TEXT, ts REAL, timestamp REAL)"
    )
    now = time.time()
    turns = [
        ("s1", "u1", "user", "I'm building the Atlas weather-station rig, build 06", now - 100),
        ("s1", "u1", "assistant", "Build 06 is the approved baseline", now - 90),
        ("s1", "u1", "user", "I prefer in-depth answers; remind me to file the report", now - 80),
    ]
    for s, u, r, c, t in turns:
        con.execute(
            "INSERT INTO conversation_turns(session_id,user_id,role,content,ts,timestamp)"
            " VALUES (?,?,?,?,?,?)", (s, u, r, c, t, t))
    con.commit()
    con.close()


class _FakeBroker:
    gguf_ready = True

    def __init__(self, text):
        self._text = text

    def infer(self, prompt, system="", max_tokens=512, temperature=0.7, top_p=0.9, retry=True, **kwargs):
        return self._text


# ---- Piece 1: LLM session summary -----------------------------------------

def test_llm_session_summary_written(tmp_path):
    db = tmp_path / "user.sqlite3"
    _seed_turns(db)
    broker = _FakeBroker(
        "SUMMARY: User is building Atlas build 06 and wants the report filed.\n"
        "OPEN THREADS: file the report.\nUSER PREFERENCES: in-depth answers.")
    r = pe.write_llm_session_summary(db_path=db, session_id="s1", broker=broker)
    assert r["inserted"] and r["llm"] and r["source"] == "session_end"

    con = sqlite3.connect(str(db))
    row = con.execute(
        "SELECT summary, content, source FROM session_summaries WHERE session_id='s1'"
    ).fetchone()
    con.close()
    assert "Atlas" in row[0]
    assert "OPEN THREADS" in row[1]      # full sectioned text kept in content
    assert row[2] == "session_end"


def test_degenerate_summary_falls_back_to_heuristic(tmp_path):
    db = tmp_path / "user.sqlite3"
    _seed_turns(db)
    r = pe.write_llm_session_summary(db_path=db, session_id="s1", broker=_FakeBroker("-"))
    assert r["inserted"] and not r["llm"]
    assert r["source"] == "session_end_heuristic"


def test_summary_survives_shutdown_already_signalled(tmp_path):
    """closeEvent aborts any stale in-flight generation before calling shutdown()
    — the summary call must still go through, not get caught by that same flag."""
    from eli.cognition import gguf_inference as gi

    class _ShutdownAwareBroker:
        gguf_ready = True

        def infer(self, prompt, system="", max_tokens=512, temperature=0.7,
                  top_p=0.9, retry=True, **kwargs):
            if gi._should_abort_generation(background=False):
                return ""
            return "SUMMARY: Atlas build 06 progress.\nOPEN THREADS: file the report."

    db = tmp_path / "user.sqlite3"
    _seed_turns(db)
    gi.signal_shutdown()
    try:
        r = pe.write_llm_session_summary(db_path=db, session_id="s1", broker=_ShutdownAwareBroker())
    finally:
        gi.clear_shutdown()
    assert r["inserted"] and r["llm"]

    # Any OTHER caller (not wrapped in allow_one_call_during_shutdown) still aborts.
    gi.signal_shutdown()
    try:
        assert gi._should_abort_generation(background=False) is True
    finally:
        gi.clear_shutdown()


def test_session_summary_is_idempotent(tmp_path):
    db = tmp_path / "user.sqlite3"
    _seed_turns(db)
    for _ in range(3):
        pe.write_llm_session_summary(db_path=db, session_id="s1", broker=_FakeBroker("SUMMARY: ok thing happened here."))
    con = sqlite3.connect(str(db))
    n = con.execute(
        "SELECT COUNT(*) FROM session_summaries WHERE session_id='s1' "
        "AND source IN ('session_end','session_end_heuristic')").fetchone()[0]
    con.close()
    assert n == 1   # replaced, not accumulated


# ---- Piece 2: recent-sessions digest --------------------------------------

def test_digest_prefers_session_summaries(tmp_path):
    db = tmp_path / "user.sqlite3"
    pe.ensure_profile_tables(db)
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, text TEXT, tags TEXT)")
    now = time.time()
    con.execute("INSERT INTO session_summaries(session_id,summary,content,source,ended_at,timestamp,ts)"
                " VALUES('s1','Atlas build 06 progress','full',?,?,?,?)", ("session_end", now - 10, now - 10, now - 10))
    con.execute("INSERT INTO session_summaries(session_id,summary,content,source,ended_at,timestamp,ts)"
                " VALUES('s2','Beacon module iteration 3','full',?,?,?,?)", ("session_end", now, now, now))
    con.execute("INSERT INTO memories(text,tags) VALUES('an old short session narrative line','session_summary')")
    con.commit()
    con.close()

    class M:
        db_path = str(db)
    out = pu._get_session_narrative(M(), limit=3)
    assert any("Beacon module" in o for o in out) and any("Atlas" in o for o in out)
    assert out[0].startswith("Beacon")                     # newest first
    assert not any("old short session" in o for o in out)  # not the memories fallback


def test_digest_falls_back_to_memories_when_table_empty(tmp_path):
    db = tmp_path / "user.sqlite3"
    pe.ensure_profile_tables(db)
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE IF NOT EXISTS memories(id INTEGER PRIMARY KEY, text TEXT, tags TEXT)")
    con.execute("INSERT INTO memories(text,tags) VALUES('a sufficiently long old session narrative for continuity','session_summary,continuity')")
    con.commit()
    con.close()

    class M:
        db_path = str(db)
    out = pu._get_session_narrative(M(), limit=3)
    assert out and "old session narrative" in out[0]


# ---- The note at the close: bounded, or written later from the stored turns ----

_NOTE = ("SUMMARY: The user is building the Atlas rig and wants the report filed.\n"
         "OPEN THREADS: file the report.\nUSER PREFERENCES: in-depth answers.")


def _at_close(monkeypatch, tmp_path, model, rates):
    """Turns stored, `model` loaded, its measured speed `rates` (seconds per prompt token, per written
    token; None: not measured), and the list of notes still to write in tmp_path."""
    from tests._standin_model import install
    from eli.cognition import inference_broker as ib
    db = tmp_path / "user.sqlite3"
    _seed_turns(db)
    monkeypatch.setattr(pe, "_user_db", lambda: db)
    monkeypatch.setattr(pe, "_pending_path", lambda: tmp_path / "pending.json")
    monkeypatch.setattr(pe, "_loaded_model_key", lambda: "standin.gguf|1")
    monkeypatch.setattr(ib, "measured_seconds_per_token", lambda: rates)
    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic() - 3600)   # the owner is away
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    monkeypatch.setattr(ib.owner_pace(), "gaps", [])          # no pause of the owner's measured yet this run
    install(monkeypatch, model)
    return db


def _source(db):
    con = sqlite3.connect(str(db))
    row = con.execute("SELECT source FROM session_summaries WHERE session_id='s1'").fetchone()
    con.close()
    return row[0] if row else None


def test_the_note_at_the_close_is_held_to_the_time_its_measured_speed_gives(monkeypatch, tmp_path):
    from tests._standin_model import SlowModel
    from eli.cognition import inference_broker as ib
    model = SlowModel(reply=_NOTE, reply_tokens=10)
    db = _at_close(monkeypatch, tmp_path, model, (0.0001, 0.001))
    r = pe.write_llm_session_summary(session_id="s1", at_close=True)
    assert r["llm"] and not r["deferred"] and _source(db) == "session_end"
    bound = ib.predicted_seconds(model.calls[0]["prompt_tokens"], pe.SUMMARY_BUDGET_TOKENS)
    assert len(model.calls) == 1 and model.calls[0]["time_bound"] is not None
    assert model.calls[0]["time_bound"] - model.calls[0]["start"] <= bound + 0.01
    assert pe.pending_session_summaries() == []


def test_a_note_longer_than_the_owners_pause_is_written_later_from_the_stored_turns(monkeypatch, tmp_path):
    """On a slow load the note held the close for 145 s. At its measured speed this one needs longer
    than the owner's usual pause: the close does not wait for it, the heuristic summary stands for
    now, and at a later pause, with a model loaded and the owner away, the note is written from the
    session's stored turns in its place."""
    from tests._standin_model import SlowModel
    from eli.cognition import inference_broker as ib
    model = SlowModel(reply=_NOTE, reply_tokens=10)
    db = _at_close(monkeypatch, tmp_path, model, (0.01, 1.0))
    r = pe.write_llm_session_summary(session_id="s1", at_close=True)
    assert not r["llm"] and "longer than the owner's usual pause" in r["deferred"]
    assert model.calls == [] and _source(db) == "session_end_heuristic"
    assert [p["session_id"] for p in pe.pending_session_summaries()] == ["s1"]
    monkeypatch.setattr(ib, "background_turn", lambda window=None: "a turn is using the model")
    assert pe.write_pending_session_summaries() == {"written": 0, "left": 1, "why": "a turn is using the model"}
    assert model.calls == []
    monkeypatch.setattr(ib, "background_turn", lambda window=None: "")
    assert pe.write_pending_session_summaries()["written"] == 1
    assert model.calls[0]["bg"] and model.calls[0]["tokens"] == 10, "its whole note, as ELI's own work"
    assert _source(db) == "session_end" and pe.pending_session_summaries() == []


def test_a_note_that_runs_past_its_time_is_stopped_and_written_later(monkeypatch, tmp_path):
    from tests._standin_model import SlowModel
    import time
    model = SlowModel(reply=_NOTE, reply_tokens=400, decode_s=0.01)     # slower than it measured
    db = _at_close(monkeypatch, tmp_path, model, (0.00001, 0.0002))
    started = time.monotonic()
    r = pe.write_llm_session_summary(session_id="s1", at_close=True)
    assert time.monotonic() - started < 1.0, "stopped at its bound, not after the whole budget"
    assert model.calls[0]["stopped"] and "ran past the time it was given" in r["deferred"]
    assert _source(db) == "session_end_heuristic" and pe.pending_session_summaries()[0]["session_id"] == "s1"


def test_a_close_during_a_model_load_does_not_wait_for_it(monkeypatch, tmp_path):
    from tests._standin_model import SlowModel
    from eli.cognition import inference_broker as ib
    model = SlowModel(reply=_NOTE, reply_tokens=10)
    _at_close(monkeypatch, tmp_path, model, (0.0001, 0.001))
    monkeypatch.setattr(ib, "_model_load_in_progress", lambda: True)
    r = pe.write_llm_session_summary(session_id="s1", at_close=True)
    assert r["deferred"] == "a model was being loaded" and model.calls == []


def test_a_model_whose_window_cannot_hold_the_note_writes_none(monkeypatch, tmp_path):
    """A 1024-token model had the note's prompt cut to fit and answered with no note."""
    from tests._standin_model import SlowModel
    from eli.cognition import inference_broker as ib
    model = SlowModel(reply=_NOTE, reply_tokens=10, n_ctx=1024)
    _at_close(monkeypatch, tmp_path, model, (0.0001, 0.001))
    monkeypatch.setattr(pe, "_build_transcript", lambda rows, max_chars=6000: "User: hello there\n" * 120)
    r = pe.write_llm_session_summary(session_id="s1", at_close=True)
    assert "window (1024 tokens) cannot hold" in r["deferred"] and model.calls == []
    monkeypatch.setattr(ib, "background_turn", lambda window=None: "")
    assert pe.write_pending_session_summaries()["left"] == 1 and model.calls == [], "not with this model later either"


def test_a_model_that_answered_with_no_note_is_not_asked_again(monkeypatch, tmp_path):
    """A model writing "</thought>\\n</thought>..." for the note: it is not kept, and that model is not
    asked for it again; another model is."""
    from tests._standin_model import SlowModel
    from eli.cognition import inference_broker as ib
    model = SlowModel(reply="</thought>\n</thought>\n</thought><br>\n", reply_tokens=10)
    db = _at_close(monkeypatch, tmp_path, model, (0.0001, 0.001))
    r = pe.write_llm_session_summary(session_id="s1", at_close=True)
    assert not r["llm"] and "none of the note's sections" in r["deferred"]
    assert pe.pending_session_summaries()[0]["model"] == "standin.gguf|1" and _source(db) == "session_end_heuristic"
    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic() - 3600)   # the next launch, owner away
    monkeypatch.setattr(ib, "background_turn", lambda window=None: "")
    assert pe.write_pending_session_summaries()["left"] == 1 and len(model.calls) == 1, "not asked again"
    model.reply = _NOTE
    monkeypatch.setattr(pe, "_loaded_model_key", lambda: "another.gguf|2")
    assert pe.write_pending_session_summaries()["written"] == 1 and _source(db) == "session_end"
