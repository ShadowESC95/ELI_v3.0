"""Shutdown aborts in-flight inference so teardown never blocks on a long native call.

Regression for the 20-30 min shutdown hang: a background self-improvement/codegen call
sat in a single multi-minute native llm() call holding the shared lock, so unload_model()
blocked. signal_shutdown() installs a cooperative abort on EVERY generation (foreground
and background) and the broker short-circuits new calls.
"""
import eli.cognition.gguf_inference as gi


def test_shutdown_signal_roundtrip():
    gi.clear_shutdown()
    assert gi.is_shutting_down() is False
    gi.signal_shutdown()
    assert gi.is_shutting_down() is True
    gi.clear_shutdown()
    assert gi.is_shutting_down() is False


def test_shutdown_aborts_every_call():
    gi.clear_shutdown()
    gi._FG_PRIORITY.clear()
    try:
        gi.signal_shutdown()
        assert gi._should_abort_generation(background=True) is True
        assert gi._should_abort_generation(background=False) is True
    finally:
        gi.clear_shutdown()


def test_fg_priority_preempts_background_only_not_foreground():
    # A waiting foreground turn preempts BACKGROUND work but never aborts foreground work.
    gi.clear_shutdown()
    gi._FG_PRIORITY.set()
    try:
        assert gi._should_abort_generation(background=False) is False  # foreground runs
        assert gi._should_abort_generation(background=True) is True    # background yields
    finally:
        gi._FG_PRIORITY.clear()


def test_no_abort_when_idle():
    gi.clear_shutdown()
    gi._FG_PRIORITY.clear()
    assert gi._should_abort_generation(background=True) is False
    assert gi._should_abort_generation(background=False) is False


def test_broker_short_circuits_new_calls_during_shutdown():
    from eli.cognition.inference_broker import get_broker
    broker = get_broker()
    if broker is None or not getattr(broker, "gguf_ready", False):
        import pytest
        pytest.skip("no broker/model loaded")
    gi.signal_shutdown()
    try:
        assert broker.infer("hello", system="x", max_tokens=8) == ""
    finally:
        gi.clear_shutdown()


def test_a_call_that_waited_through_the_shutdown_signal_does_not_decode():
    """A background check waited for the model while ELI shut down; unload_model() held the lock and
    freed the model, the waiting call took the lock next and decoded on it: llama_decode returned 2
    and the process died (SIGSEGV), seen on a real model at the end of the replay. A call that gets
    the lock after the signal now gives up without decoding; with no shutdown the same call decodes."""
    import threading
    import time
    calls = []

    class StandInModel:
        def n_ctx(self):
            return 4096

        def __call__(self, prompt, **_kw):
            calls.append(prompt)
            return {"choices": [{"text": "decoded"}]}

    kw = dict(temperature=0.0, max_tokens=8, top_p=1.0, top_k=1, repeat_penalty=1.0, stop=None,
              stream=False, grammar=None)
    gi.clear_shutdown()
    gi._FG_PRIORITY.clear()
    out = {}
    gi._LLM_CALL_LOCK.acquire()            # held, as unload_model() holds it while it frees the model
    waiter = threading.Thread(target=lambda: out.setdefault("r", gi._safe_invoke_llm(StandInModel(), "hello", **kw)))
    try:
        waiter.start()
        time.sleep(0.2)
        gi.signal_shutdown()
    finally:
        gi._LLM_CALL_LOCK.release()
    waiter.join(10)
    gi.clear_shutdown()
    assert not waiter.is_alive()
    assert calls == [] and out["r"]["choices"][0]["text"] == "", "it decoded on a model being unloaded"
    assert gi._safe_invoke_llm(StandInModel(), "hello", **kw)["choices"][0]["text"] == "decoded"
    assert calls == ["hello"]


def test_the_close_is_prompt_on_a_slow_model(monkeypatch, tmp_path):
    """Measured on the owner's 3.0.172/3.0.173 sessions: a background call that had waited out the
    conversation ended 502 s (401 s) in, up to 22 calls came back empty, and the session summary took
    145 s on a slow load before the abort was even signalled. Here, on a slow stand-in model, with a
    background call decoding, ELI's action-trust quiz waiting for the owner's pause as before, ten
    readings waiting for that pause and six turns to summarise: the close stops the decode, starts no
    model call, and leaves the note (longer than the owner's usual pause at this model's measured
    speed) to be written from the stored turns. Before this change the same close took 61 s with the
    window's abort, and longer without it."""
    import sqlite3
    import threading
    import time
    from tests._standin_model import SlowModel, install
    from eli.cognition import inference_broker as ib
    from eli.kernel.stages import lifecycle
    from eli.runtime import profile_extractor as pe

    model = install(monkeypatch, SlowModel(prefill_s=0.002, decode_s=0.2, reply_tokens=300, n_batch=512,
                                           reply="SUMMARY: rivers and bridges.\nOPEN THREADS: the trip."))
    monkeypatch.setattr(ib, "measured_seconds_per_token", lambda: (model.prefill_s, model.decode_s))
    db = tmp_path / "user.sqlite3"
    pe.ensure_profile_tables(db)
    con = sqlite3.connect(str(db))
    con.execute("CREATE TABLE IF NOT EXISTS conversation_turns (id INTEGER PRIMARY KEY, session_id TEXT, "
                "user_id TEXT, role TEXT, content TEXT, ts REAL, timestamp REAL)")
    for i in range(6):
        con.execute("INSERT INTO conversation_turns (session_id, user_id, role, content, ts, timestamp) "
                    "VALUES ('s-close', 'u-close', ?, ?, ?, ?)",
                    ("user" if i % 2 == 0 else "assistant", f"turn {i} about rivers", time.time() - 60 + i,
                     time.time() - 60 + i))
    con.commit()
    con.close()
    monkeypatch.setattr(pe, "_user_db", lambda: db)
    monkeypatch.setattr(pe, "_pending_path", lambda: tmp_path / "pending.json")
    monkeypatch.setattr(lifecycle, "_eli_test_mode", lambda: False)
    monkeypatch.setattr(lifecycle, "_ELI_NATIVE_TEARDOWN_DONE", True)
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    monkeypatch.setattr(ib.owner_pace(), "gaps", [])          # no pause of the owner's measured yet this run
    gi.clear_shutdown()

    def call(job):
        gi.set_background_inference(True)
        gi.set_job_inference(job)
        gi.chat_completion("classify this " * 600, system="You are ELI's intent resolver.", max_tokens=200)

    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic() - 3600)    # the owner was away ...
    decoding = threading.Thread(target=call, args=(False,), daemon=True)
    decoding.start()
    deadline = time.monotonic() + 10
    while not model.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    ib.stamp_foreground_activity()                                                # ... and has just typed
    waiting = threading.Thread(target=call, args=(True,), daemon=True)
    waiting.start()
    for i in range(10):
        ib.when_idle(lambda i=i: gi.chat_completion(f"what did message {i} say " * 40, system="judge", max_tokens=44))

    class _Engine(lifecycle.LifecycleMixin):
        memory = None
        _engagement = None
        session_id, user_id = "s-close", "u-close"

        def _all_working_memories(self):
            return []

    before = len(model.calls)
    try:
        started = time.monotonic()
        _Engine().shutdown()
        took = time.monotonic() - started
        decoding.join(10)
        waiting.join(10)
    finally:
        gi.clear_shutdown()
    one_note = (model.calls[0]["prompt_tokens"] * model.prefill_s + model.reply_tokens * model.decode_s)
    assert took < one_note / 10, f"the close took {took:.2f} s; one note on this model takes {one_note:.0f} s"
    assert len(model.calls) == before and model.calls[0]["stopped"], "the decode was stopped, nothing new began"
    assert not decoding.is_alive() and not waiting.is_alive()
    assert [p["session_id"] for p in pe.pending_session_summaries()] == ["s-close"]


def test_planning_stops_at_the_next_simulation_once_shutdown_is_signalled(monkeypatch):
    """Closed while the planner simulated Inkling 2 Mini, ELI went on simulating, a second or more each,
    with its window gone: the search now stops at the next simulation."""
    import pytest
    from eli.core import load_plan
    gi.clear_shutdown()
    try:
        gi.signal_shutdown()
        with pytest.raises(load_plan.PlanningStopped):
            load_plan._stop_if_shutting_down()
    finally:
        gi.clear_shutdown()
    load_plan._stop_if_shutting_down()          # not shutting down: no stop


def test_a_stop_signal_ends_eli_after_its_shutdown():
    """SIGTERM ran ELI's shutdown and then left the process running: the handler passed the signal on
    only to a Python handler, and SIGTERM's default is not one. It now ends the process, as the default
    does, once the shutdown has run."""
    import signal
    import subprocess
    import sys
    import textwrap
    if not hasattr(signal, "SIGKILL"):
        import pytest
        pytest.skip("POSIX signals")
    child = textwrap.dedent("""
        import os, signal, sys, time
        from eli.kernel.engine import install_shutdown_signals
        class Engine:
            def shutdown(self):
                sys.stdout.write("shutdown ran\\n"); sys.stdout.flush()
        install_shutdown_signals(Engine())
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(30)
        sys.stdout.write("still running\\n")
    """)
    out = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, timeout=60)
    assert "shutdown ran" in out.stdout and "still running" not in out.stdout
    assert out.returncode == -signal.SIGTERM


def test_ctrl_c_with_a_window_open_ends_its_loop_without_a_traceback():
    """Ctrl+C in the terminal ran the shutdown, then Python's handler raised KeyboardInterrupt inside
    whichever Qt callback was running: "Error calling Python override of QObject::eventFilter()" and a
    traceback as ELI's last words. The event loop is ended instead, and ELI exits after it."""
    import os
    import signal
    import subprocess
    import sys
    import textwrap
    if not hasattr(signal, "SIGKILL"):
        import pytest
        pytest.skip("POSIX signals")
    child = textwrap.dedent("""
        import os, signal, sys
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        from eli.kernel.engine import install_shutdown_signals
        class Engine:
            def shutdown(self):
                sys.stdout.write("shutdown ran\\n"); sys.stdout.flush()
        app = QApplication([])
        install_shutdown_signals(Engine())
        tick = QTimer(); tick.timeout.connect(lambda: None); tick.start(20)   # Python runs: signals are seen
        QTimer.singleShot(200, lambda: os.kill(os.getpid(), signal.SIGINT))
        QTimer.singleShot(20000, lambda: (sys.stdout.write("never quit\\n"), app.quit()))
        app.exec()
        sys.stdout.write("loop ended\\n")
    """)
    out = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True, timeout=120,
                         env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert "shutdown ran" in out.stdout and "loop ended" in out.stdout and "never quit" not in out.stdout, out.stderr
    assert out.returncode == 0
    assert "KeyboardInterrupt" not in out.stderr and "Traceback" not in out.stderr, out.stderr
