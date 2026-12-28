"""Background generation does not start while a conversation is live: it would take the one model the next message needs."""
from eli.cognition import gguf_inference as gi
from eli.cognition import inference_broker as ib


class _Llm:
    calls = 0

    def __call__(self, prompt, **kw):
        _Llm.calls += 1
        return {"choices": [{"text": "generated"}]}

    def tokenize(self, b, add_bos=False):
        return list(range(len(b) // 4 + 1))


def _invoke(stream=False):
    return gi._safe_invoke_llm(_Llm(), "hello", temperature=0.1, max_tokens=16, top_p=0.9, top_k=40,
                               repeat_penalty=1.0, stop=None, stream=stream, grammar=None)


def test_background_work_waits_while_a_conversation_is_active(monkeypatch):
    _Llm.calls = 0
    monkeypatch.setattr(ib, "foreground_recently_active", lambda window=30.0: True)
    gi.set_background_inference(True)
    try:
        assert _invoke()["choices"][0]["text"] == ""
        assert list(_invoke(stream=True)) == []
    finally:
        gi.set_background_inference(False)
    assert _Llm.calls == 0


def test_background_work_runs_when_idle_and_the_conversation_is_never_deferred(monkeypatch):
    _Llm.calls = 0
    monkeypatch.setattr(ib, "foreground_recently_active", lambda window=30.0: False)
    gi.set_background_inference(True)
    try:
        assert _invoke()["choices"][0]["text"] == "generated"
    finally:
        gi.set_background_inference(False)
    monkeypatch.setattr(ib, "foreground_recently_active", lambda window=30.0: True)
    assert _invoke()["choices"][0]["text"] == "generated"


def test_the_window_can_be_turned_off(monkeypatch):
    _Llm.calls = 0
    monkeypatch.setenv("ELI_BG_DEFER_WINDOW", "0")
    monkeypatch.setattr(ib, "foreground_recently_active", lambda window=30.0: True)
    gi.set_background_inference(True)
    try:
        assert _invoke()["choices"][0]["text"] == "generated"
    finally:
        gi.set_background_inference(False)


def test_a_long_reply_in_progress_keeps_background_work_waiting(monkeypatch):
    """45 s into a 78 s streamed reply the daemon judged the model free and started an insight call."""
    from eli.cognition import inference_broker as ib
    started = ib.foreground_call_started()
    try:
        monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic() - 3600)
        monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
        assert ib.foreground_recently_active(30.0)
    finally:
        ib.foreground_call_finished(started)
    assert not ib.foreground_in_progress()


def test_the_users_turn_waiting_to_embed_makes_a_background_generation_yield():
    """A typed "close settings" waited 92 s before routing: storing it embeds the text, the embedder
    shares llama.cpp's lock with the model, and a news synthesis held that lock for its whole 109 s
    call. Only generations raised foreground priority, so the synthesis was never asked to yield."""
    import contextvars
    import threading
    import time
    from types import SimpleNamespace
    from eli.kernel import request_context
    from eli.memory.vector_store import VectorStore
    from eli.runtime.native_locks import LLAMA_CPP_NATIVE_LOCK

    holding, yielded = threading.Event(), threading.Event()

    def background_generation():
        gi.set_background_inference(True)
        with LLAMA_CPP_NATIVE_LOCK:
            holding.set()
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if gi._should_abort_generation(gi.is_background_inference()):
                    yielded.set()
                    return
                time.sleep(0.01)

    store = object.__new__(VectorStore)
    store._embed_lock = threading.Lock()
    store._embedder = SimpleNamespace(embed=lambda text: [1.0, 0.0, 0.0])

    def users_turn():
        request_context.turn_facts_var.set({"request_id": "req-test", "autonomous": False})
        return store._embed("close settings")

    bg = threading.Thread(target=background_generation, daemon=True)
    bg.start()
    assert holding.wait(5)
    started = time.monotonic()
    vec = contextvars.copy_context().run(users_turn)
    assert vec is not None and yielded.is_set()
    assert time.monotonic() - started < 5, "the user's turn waited for the background generation"
    bg.join(5)


def test_the_model_lock_is_given_back_by_whoever_ends_the_call(caplog):
    """A call that starts on one thread can end on another (a web server reads a stream's pieces
    from any pool thread). An owner-bound lock refused that release, and stayed held for good."""
    import logging
    import threading
    from eli.runtime.native_locks import CallLock
    lock = CallLock()
    taken = threading.Thread(target=lock.acquire)
    taken.start()
    taken.join()
    assert lock.acquire(timeout=0.05) is False, "held by the call, not by this thread"
    with caplog.at_level(logging.ERROR, logger="eli.runtime.native_locks"):
        lock.release()
    assert any("did not take it" in r.getMessage() for r in caplog.records), "said, not swallowed"
    assert lock.acquire(timeout=1) is True
    assert lock.acquire(blocking=False) is True and lock._is_owned(), "a call inside a call"
    lock.release()
    lock.release()
    assert not lock.locked()
    import pytest
    with pytest.raises(RuntimeError):
        lock.release()


def test_background_work_waiting_on_the_lock_never_preempts_another_background_job():
    from eli.kernel import request_context
    from eli.runtime.native_locks import FOREGROUND_WAITING, hold_llama_lock
    assert not request_context.in_user_turn()
    with hold_llama_lock(foreground=request_context.in_user_turn()):
        assert not FOREGROUND_WAITING.is_set()


def test_a_turn_that_never_uses_the_model_still_holds_background_work_back(monkeypatch):
    """A news synthesis started between two typed commands (open settings, close settings): only
    model calls counted as activity, and neither command used the model."""
    from eli.kernel.engine import CognitiveEngine
    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic() - 3600)
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    assert not ib.foreground_recently_active(30.0)
    monkeypatch.setattr(CognitiveEngine, "_process_impl", lambda self, *a, **k: "Closed settings.")
    assert object.__new__(CognitiveEngine).process("close settings") == "Closed settings."
    assert ib.foreground_recently_active(30.0)


def test_a_job_someone_asked_for_waits_and_is_not_told_nothing(monkeypatch):
    """A job is started by a message, so a conversation is always live when it begins: every model
    call of a folder summary came back "" and the job finished in 4 s with a blank summary."""
    _Llm.calls = 0
    busy = [True, True, False]
    monkeypatch.setattr(ib, "foreground_recently_active", lambda window=30.0: busy.pop(0) if busy else False)
    waits = []
    monkeypatch.setattr(gi, "_wait_or_shutdown", lambda s: waits.append(s) or False)
    gi.set_background_inference(True)
    gi.set_job_inference(True)
    try:
        assert _invoke()["choices"][0]["text"] == "generated"
        assert _Llm.calls == 1
    finally:
        gi.set_job_inference(False)
        gi.set_background_inference(False)
    window = ib._effective_window(ib.background_defer_window())
    assert len(waits) == 2 and all(1.0 < w <= window for w in waits)


def test_work_waiting_for_the_owners_pause_runs_when_the_caller_says_the_owner_is_away(monkeypatch):
    """The model's reading of what the user's message said of the last reply waits for the owner's
    pause (when_idle). A caller that knows nobody is waiting (the replay, whose turns are minutes apart
    on its own clock) gives it that pause: the work runs there and then, its background model call goes
    ahead, and it is not run a second time by the worker."""
    _Llm.calls = 0
    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic())
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    ran = []

    def _judge():
        ran.append(ib.foreground_recently_active())
        ran.append(_invoke()["choices"][0]["text"])

    ib.when_idle(_judge)
    assert ran == [] and ib.foreground_recently_active(), "the owner may still be typing: it waits"
    assert ib.run_idle_work(timeout=30.0) is True
    assert ran == [False, "generated"] and _Llm.calls == 1
    assert ib.foreground_recently_active(), "only the work handed over saw the owner away"
    assert ib.run_idle_work(timeout=1.0) is True and ran == [False, "generated"], "nothing runs twice"


def test_closing_stops_the_model_first_and_drops_what_waits_for_the_owners_pause(monkeypatch):
    """At a close the abort came only after the session summary: a background call that had waited out
    the owner's conversation (502 s) ended there, and the readings waiting for the owner's pause were
    then run, each coming back empty in a thousandth of a second (22 of them in one session), or each a
    model call when ELI was closed without the window. Now the model is stopped first, the readings are
    dropped (the word cues' reading of each stands, and the log says so), and only then is the summary
    written, as the one call allowed at the close."""
    import logging
    from eli.kernel.stages import lifecycle
    order = []
    monkeypatch.setattr(lifecycle, "_eli_test_mode", lambda: False)
    monkeypatch.setattr(lifecycle, "_ELI_NATIVE_TEARDOWN_DONE", True)
    monkeypatch.setattr("eli.runtime.profile_extractor.write_llm_session_summary",
                        lambda **k: order.append(("summary", k.get("at_close"))) or {})
    monkeypatch.setattr(gi, "signal_shutdown", lambda: order.append("stop"))
    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic())
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    for _ in range(3):
        ib.when_idle(lambda: order.append("reading"))

    class _Engine(lifecycle.LifecycleMixin):
        memory = None
        _engagement = None

        def _all_working_memories(self):
            return []

    seen = []
    handler = logging.Handler()
    handler.emit = lambda record: seen.append(record.getMessage())
    lifecycle.log.addHandler(handler)
    try:
        _Engine().shutdown()
    finally:
        lifecycle.log.removeHandler(handler)
    assert order == ["stop", ("summary", True)]
    assert any("3 model reading(s)" in m and "word cues' readings stand" in m for m in seen)
    assert ib.run_idle_work(timeout=1.0) is True and "reading" not in order, "dropped, not run later either"


def test_nothing_starts_until_the_owner_has_been_quiet_since_the_model_they_chose_loaded(monkeypatch):
    """At every launch ELI's own work went to the model the moment it was up: five 3,000-token resolver
    calls before the owner had typed, and a model switch waited behind one for 43 s. The model the
    owner loads counts on the activity clock as a turn just ended: ELI's own work waits their usual
    pause after it, says why, and goes ahead once it is over."""
    _Llm.calls = 0
    monkeypatch.setattr(ib, "_last_foreground_ts", 0.0)
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    monkeypatch.setattr(gi, "_llm", _Llm())
    monkeypatch.setattr(gi, "_live_runtime_params", {"ts": ib._time.time()}, raising=False)
    assert ib.foreground_recently_active() and "finishing its load" in ib.background_turn()
    gi.set_background_inference(True)
    try:
        assert _invoke()["choices"][0]["text"] == "" and _Llm.calls == 0
        assert "finishing its load" in gi.last_call_held_back()
        monkeypatch.setattr(gi, "_live_runtime_params", {"ts": ib._time.time() - 2 * ib._effective_window(
            ib.background_defer_window())}, raising=False)
        assert ib.background_turn() == ""
        assert _invoke()["choices"][0]["text"] == "generated" and _Llm.calls == 1
        assert gi.last_call_held_back() == ""
    finally:
        gi.set_background_inference(False)
    monkeypatch.setattr(gi, "_llm", None)
    assert ib.background_turn() == "no model is loaded", "ELI's own work never loads one"


def test_a_person_waiting_is_counted_until_the_last_of_them_has_the_model():
    """Each waiter set one flag and cleared it: an embedding of the message that got the lock cleared it
    while the turn's own call still waited, and a background call took the model in between."""
    from eli.runtime.native_locks import FOREGROUND_WAITING, foreground_waiting
    with foreground_waiting():
        with foreground_waiting():
            assert FOREGROUND_WAITING.is_set()
        assert FOREGROUND_WAITING.is_set(), "one waiter is still waiting"
        assert ib.foreground_recently_active(0.0) and gi._should_abort_generation(background=True)
    assert not FOREGROUND_WAITING.is_set()
    assert not gi._should_abort_generation(background=True)


def test_a_background_call_that_waited_behind_a_turn_gives_the_model_back(monkeypatch):
    """Waiting for the lock behind a turn, a background call took it the moment the turn gave it back and
    started a decode the owner's next message then had to stop. It gives the model straight back."""
    import threading
    import time
    _Llm.calls = 0
    monkeypatch.setattr(ib, "_last_foreground_ts", ib._time.monotonic() - 3600)
    monkeypatch.setattr(ib, "_last_foreground_duration", 0.0)
    out = {}

    def background():
        gi.set_background_inference(True)
        try:
            out["text"] = _invoke()["choices"][0]["text"]
            out["why"] = gi.last_call_held_back()
        finally:
            gi.set_background_inference(False)

    gi._LLM_CALL_LOCK.acquire()
    try:
        waiter = threading.Thread(target=background)
        waiter.start()
        time.sleep(0.2)
        ib.stamp_foreground_activity()
    finally:
        gi._LLM_CALL_LOCK.release()
    waiter.join(10)
    assert out == {"text": "", "why": out["why"]} and "owner was active" in out["why"] and _Llm.calls == 0
    assert not gi._LLM_CALL_LOCK.locked(), "nothing is left holding the model"


class _StoppedLlm(_Llm):
    """Stopped by ELI's own abort the way llama.cpp is: the abort callback, read during the prompt."""

    def __call__(self, prompt, **kw):
        if gi._should_abort_generation(gi.is_background_inference()):
            raise RuntimeError("llama_decode returned 2")
        return super().__call__(prompt, **kw)


def test_a_background_call_a_turn_stops_is_one_quiet_line_and_no_flag_is_left_behind(monkeypatch, caplog):
    """A turn stopping the resolver's background call left a traceback in the log ("grammar decode failed
    ... llama_decode returned 2"); the calls after it came back empty in a thousandth of a second, said
    by nothing. The stopped call comes back empty with one line saying why, no traceback; and the next
    call on that thread is not decided by the flags the stopped one left."""
    import logging
    _Llm.calls = 0
    monkeypatch.setenv("ELI_BG_DEFER_WINDOW", "0")
    gi.set_background_inference(True)
    try:
        with caplog.at_level(logging.DEBUG, logger="eli.cognition.gguf_inference"):
            gi._FG_PRIORITY.set()
            try:
                assert gi._safe_invoke_llm(_StoppedLlm(), "hello", temperature=0.1, max_tokens=16, top_p=0.9,
                                           top_k=40, repeat_penalty=1.0, stop=None, stream=False,
                                           grammar=None)["choices"][0]["text"] == ""
            finally:
                gi._FG_PRIORITY.clear()
        assert gi.last_call_held_back() == "a person's turn took the model"
        said = [r for r in caplog.records if "call not answered" in r.getMessage()]
        assert len(said) == 1 and not said[0].exc_info
        assert not any(r.exc_info for r in caplog.records), "no traceback"
        assert _invoke()["choices"][0]["text"] == "generated" and gi.last_call_held_back() == ""
        assert not getattr(gi._bg_tls, "cut_short", False)
    finally:
        gi.set_background_inference(False)


def test_a_background_job_waiting_for_the_owner_holds_nothing_the_owner_needs(monkeypatch):
    """Hand-off notes were waiting for the owner to pause with the broker's own lock taken, so every turn that asked
    the model through the broker waited out that pause: 58 to 81 s before "pause the film" ran."""
    import threading
    import time
    monkeypatch.setattr(gi, "_llm", _Llm())
    monkeypatch.setattr(gi, "is_loaded", lambda: True)
    monkeypatch.setenv("ELI_BG_DEFER_WINDOW", "600")
    broker = ib.InferenceBroker()
    ib.stamp_foreground_activity()
    waiting = threading.Event()
    monkeypatch.setattr(gi, "_wait_or_shutdown", lambda seconds: waiting.set() or gi._SHUTDOWN.wait(min(seconds, 0.05)))

    def note_writer():
        gi.set_job_inference(True)
        broker.infer("write the note", background=True)

    threading.Thread(target=note_writer, daemon=True).start()
    assert waiting.wait(10), "the job is waiting for the owner's pause"
    answers = []
    turn = threading.Thread(target=lambda: answers.append(broker.infer("the owner's question")), daemon=True)
    turn.start()
    turn.join(10)
    gi._SHUTDOWN.set()
    try:
        assert answers == ["generated"]
    finally:
        gi._SHUTDOWN.clear()


def test_a_message_kept_while_a_reply_is_written_is_indexed_after_it(monkeypatch):
    """"resume", sent while ELI was writing, waited 27 s to be read: what to remember of it was embedded first, and
    the embedder waits for the model."""
    import threading
    import time
    from types import SimpleNamespace
    import faiss
    from eli.kernel import request_context
    from eli.memory.vector_store import VectorStore
    from eli.runtime.native_locks import LLAMA_CPP_NATIVE_LOCK
    store = object.__new__(VectorStore)
    store._lock, store._embed_lock = threading.RLock(), threading.RLock()
    store._embedder = SimpleNamespace(embed=lambda text, role="query": [1.0, 0.0, 0.0])
    store._index, store._meta, store._entry_cap, store._adds_since_save = faiss.IndexFlatIP(3), [], 0, 0
    writing, written = threading.Event(), threading.Event()

    def reply():
        with LLAMA_CPP_NATIVE_LOCK:
            writing.set()
            written.wait(20)

    threading.Thread(target=reply, daemon=True).start()
    assert writing.wait(5)
    token = request_context.turn_facts_var.set({"request_id": "req-test", "autonomous": False})
    try:
        started = time.monotonic()
        assert store.add("the lamp is in the hall", {"user_id": "a"}) and store.add("the shed is green", {"user_id": "a"})
        assert time.monotonic() - started < 2 and store.ntotal == 0
    finally:
        request_context.turn_facts_var.reset(token)
        written.set()
    deadline = time.monotonic() + 10
    while store.ntotal < 2 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert [m["text"] for m in store._meta] == ["the lamp is in the hall", "the shed is green"] and not store._waiting
    assert store.add("indexed at once when the model is free", {"user_id": "a"}) and store.ntotal == 3
