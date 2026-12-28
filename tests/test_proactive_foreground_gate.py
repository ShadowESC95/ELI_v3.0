"""The daemon's foreground gate must be re-read, never snapshotted per tick.

Each block the gate protects runs multi-minute LLM work, so a reading taken at
the top of a tick is stale by the time later guards consult it. Live on a
CPU-offloaded 27B, one user turn waited behind BOTH a 241s news synthesis and a
156s self-improvement pass that started from a single reading taken seconds
before the user typed. The in-flight abort can yield a generation already
running; only a fresh reading stops the NEXT one starting.
"""

import eli.cognition.inference_broker as ib
from eli.planning import proactive_daemon as pd


def test_gate_is_fail_open_when_the_broker_is_unavailable(monkeypatch):
    """A broken broker must not permanently silence the daemon."""
    import eli.cognition.inference_broker as br
    monkeypatch.setattr(br, "foreground_recently_active",
                        lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("down")))
    assert pd._foreground_busy() is False


def test_gate_is_re_read_at_every_guard(monkeypatch):
    calls = {"n": 0}
    import eli.cognition.inference_broker as br

    def _counting(window=30.0):
        calls["n"] += 1
        return False

    monkeypatch.setattr(br, "foreground_recently_active", _counting)
    for _ in range(3):
        pd._foreground_busy()
    assert calls["n"] == 3, "the gate memoised instead of re-reading"


def _broker(monkeypatch, state):
    import eli.cognition.inference_broker as br
    monkeypatch.setattr(br, "foreground_in_progress", lambda: state["busy"])
    monkeypatch.setattr(br, "seconds_since_foreground", lambda: state["since"])
    windows = []
    monkeypatch.setattr(br, "foreground_recently_active",
                        lambda window=30.0: windows.append(window) or state["since"] < window)
    return windows


def _sitting(pace, state, pauses):
    """The owner takes these pauses between turns: the daemon ticks through each one."""
    for pause in pauses:
        state["busy"] = True
        pace.observe()
        state["busy"], state["since"] = False, 0.0
        pace.observe()
        state["since"] = pause
        pace.observe()
    state["busy"] = True
    pace.observe()
    state["busy"] = False


def test_chores_wait_for_the_owners_usual_pause_not_a_fixed_45_s(monkeypatch):
    """At the owner's pace (about a minute and a half between commands) a fixed 45 s let the
    self-repair job start between commands every time."""
    state = {"busy": False, "since": 1e9}
    windows = _broker(monkeypatch, state)
    pace = ib.OwnerPace()
    monkeypatch.setattr(pd, "_PACE", pace)
    assert pace.usual() == ib.BASE_WINDOW_S, "nothing measured yet: the base wait"
    _sitting(pace, state, [80.0, 95.0, 70.0, 110.0, 3600.0])
    assert pace.gaps == [80.0, 95.0, 70.0, 110.0, 3600.0]
    assert pace.usual() == 110.0 and pace.longest() == 3600.0
    state["since"] = 60.0
    assert pd._foreground_busy() is True and windows[-1] == 110.0, "a chore started inside the owner's pause"
    state["since"] = 200.0
    assert pd._foreground_busy() is False


def test_a_job_of_many_model_calls_waits_until_the_owner_is_away(monkeypatch):
    state = {"busy": False, "since": 1e9}
    _broker(monkeypatch, state)
    pace = ib.OwnerPace()
    monkeypatch.setattr(pd, "_PACE", pace)
    _sitting(pace, state, [80.0, 300.0])
    state["since"] = 200.0
    assert pd._foreground_busy() is False and pd._owner_away() is False
    state["since"] = 301.0
    assert pd._owner_away() is True


def test_the_pace_is_the_brokers_and_every_background_wait_reads_it(monkeypatch):
    """The pace was the daemon's alone: the broker's default window and the model's background wait
    were each a fixed 30 s, so a chore the daemon held off still ran in the owner's pause."""
    assert pd._PACE is ib.owner_pace()
    pace = ib.OwnerPace()
    pace.gaps = [80.0, 95.0, 110.0]
    monkeypatch.setattr(ib, "_PACE", pace)
    monkeypatch.delenv("ELI_BG_DEFER_WINDOW", raising=False)
    assert ib.background_defer_window() == pace.usual() == 95.0
    monkeypatch.setattr(ib, "_fg_inflight", 0)
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    import time
    monkeypatch.setattr(ib, "_last_foreground_ts", time.monotonic() - 60.0)
    assert ib.foreground_recently_active() is True, "inside the owner's usual pause"
    monkeypatch.setattr(ib, "_last_foreground_ts", time.monotonic() - 120.0)
    assert ib.foreground_recently_active() is False
    monkeypatch.setenv("ELI_BG_DEFER_WINDOW", "0")
    assert ib.background_defer_window() == 0.0, "the setting still turns the wait off"


def test_eli_learns_from_what_is_new_once_the_owner_is_away_not_on_a_clock(monkeypatch, tmp_path):
    """The pass ran at the start and every 24 hours after; the daemon's own was tried on the tick after the owner spoke,
    when they are never away, and not again. What is new waits for the owner to be away, and is learned from once."""
    import time
    import eli.runtime.self_improvement as si
    from eli.cognition import inference_broker as ib, thoughts as th
    from eli.memory import Memory
    from eli.runtime import evidence_ledger as led
    monkeypatch.setattr(led, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    monkeypatch.setattr(th, "_default_db_path", lambda: tmp_path / "ledger.sqlite3")
    monkeypatch.setenv("ELI_GOAL_STORE", str(tmp_path / "goals.json"))
    agent, user = (Memory(db_path=str(tmp_path / f"{kind}.sqlite3"), db_type=kind) for kind in ("agent", "user"))
    monkeypatch.setattr(si, "_self_engine", si.SelfImprovementEngine(memory=agent))
    daemon = pd.ProactiveDaemon.__new__(pd.ProactiveDaemon)
    daemon.user_mem, daemon.db_path = user, agent.db_path

    def tick(quiet_for):
        monkeypatch.setattr(ib, "_last_foreground_ts", time.monotonic() - quiet_for)
        daemon._learn_when_away()
        assert ib.run_idle_work(60)
        return len(th.recent(50, kinds=["diagnosis"]))

    agent.log_failure("open the notes", error="KeyError: 'name'", context={"action": "OPEN_NOTES"})
    user.add_conversation_turn("user", "open the notes", session_id="s1")
    assert tick(1.0) == 0, "the owner is here"
    assert tick(100_000.0) == 1, "it was not dropped: they are away now"
    agent.log_failure("list the kites", error="TypeError: bad", context={"action": "LIST_KITES"})
    assert tick(100_000.0) == 1, "a failure seen once, with nothing said since, is nothing new"
    user.add_conversation_turn("user", "list the kites", session_id="s1")
    assert tick(100_000.0) == 2


def test_the_analysis_runs_when_there_is_something_new_not_on_a_clock(tmp_path):
    """It ran every ten minutes, the same readings over the same rows. New is a turn of the owner's or a failure that
    has started to come back; ELI's own reply, or a failure seen once more, is not."""
    import sqlite3
    user, agent = tmp_path / "user.sqlite3", tmp_path / "agent.sqlite3"
    with sqlite3.connect(user) as c:
        c.execute("CREATE TABLE conversation_turns (role TEXT, content TEXT)")
    with sqlite3.connect(agent) as c:
        c.execute("CREATE TABLE failures (error TEXT, occurrence_count INTEGER, source TEXT, status TEXT)")
    daemon = pd.ProactiveDaemon.__new__(pd.ProactiveDaemon)
    daemon.user_mem, daemon.db_path = type("M", (), {"db_path": str(user)})(), str(agent)

    def write(db, sql, *args):
        with sqlite3.connect(db) as c:
            c.execute(sql, args)
    before = daemon._material()
    write(user, "INSERT INTO conversation_turns VALUES ('assistant', 'Here is the kite forecast.')")
    write(agent, "INSERT INTO failures VALUES ('kite feed timed out', 1, '', 'open')")
    assert daemon._material() == before, "ELI's own reply and a failure seen once are nothing new"
    write(user, "INSERT INTO conversation_turns VALUES ('user', 'what about tomorrow?')")
    after_turn = daemon._material()
    assert after_turn != before
    write(agent, "UPDATE failures SET occurrence_count = 2")
    recurring = daemon._material()
    assert recurring != after_turn, "a failure that has started to come back is new"
    write(agent, "UPDATE failures SET occurrence_count = 3")
    assert daemon._material() == recurring, "the same failure once more is not"
