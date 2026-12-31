"""The Hardware Tuning tab must report the same figures as the terminal.

The tab showed only the TUNER's output: a recommendation computed before the
model loads. The load then plans against what is free on every card — all of it
printed to the terminal as [LOAD_PLAN] lines, and none of it reaching the tab.
So a launch showed "ctx=4096" in the panel while the session ran at 8192.

Rather than recompute anything for the panel (a second source of truth that can
drift), the dock subscribes to the lines ELI already writes.
"""
from tests._live_gui import live_gui_source
import logging
import pathlib

SRC = pathlib.Path(__file__).resolve().parents[1] / "eli" / "gui" / "panels" / "hardware_dock.py"


def _relay_namespace():
    """Load the relay without importing PySide6 (mocked in this suite)."""
    src = SRC.read_text(encoding="utf-8")
    i = src.index("HARDWARE_LOG_MARKERS = (")
    j = src.index("class HardwareTuningDock(QDockWidget):")
    ns = {"logging": logging}
    exec(src[i:j], ns)
    return ns


class _Signal:
    def __init__(self):
        self.sent = []

    def emit(self, msg):
        self.sent.append(msg)


class _Dock:
    def __init__(self):
        self.log_line = _Signal()


def _drive(messages):
    ns = _relay_namespace()
    dock = _Dock()
    relay = ns["HardwareTuningLogRelay"](dock)
    lg = logging.getLogger("eli.test.hw_relay")
    lg.handlers = [relay]
    lg.setLevel(logging.DEBUG)
    lg.propagate = False
    for m in messages:
        lg.debug(m)
    return dock.log_line.sent


REAL_TERMINAL_LINES = [
    "[STARTUP_DIALOG][HW_OPT] regenerated profile ctx=50000 gpu_layers=43 batch=128 "
    "gpu=NVIDIA GeForce RTX 2060 SUPER ×2 free_vram=13991MB",
    "[LOAD_PLAN] your settings fit as asked",
    "[LOAD_PLAN] 2 configurations simulated by llama.cpp",
    "[LOAD_PLAN] gemma-4-E4B-it-Q8_0.gguf: ctx=50000 batch=128 42/42 layers on GPU + output "
    "(CUDA0 NVIDIA GeForce RTX 2060 SUPER: uses 3241 of 6330 MB free; CUDA1 NVIDIA GeForce RTX 2060 SUPER: "
    "uses 3831 of 7689 MB free), KV q8_0, flash attention on, measured",
    "[LOAD_PLAN] reply ceiling set for usable ctx=50000: ['max_tokens', 'max_tokens_auto']",
    "[GUI][LOAD] reply ceiling not set: no model loaded",
    "[HW_AUTHORITY] advisory (not enforced): n_ctx 50000 > recommended 40960",
]


def test_every_hardware_line_reaches_the_dock():
    assert _drive(REAL_TERMINAL_LINES) == REAL_TERMINAL_LINES


def test_what_loaded_is_shown():
    """The plan line says what actually loads and where — the single most important figure the tab
    was missing."""
    sent = _drive(REAL_TERMINAL_LINES)
    assert any("layers on GPU" in m and "measured" in m for m in sent)


def test_unrelated_logging_is_not_dumped_into_the_tab():
    noise = ["[COGNITIVE] Habit scheduler started",
             "[MEMORY] Fetched 9 conversation turns",
             "[ROUTER] explicit priority pipeline installed",
             "[PROACTIVE] autonomy tick: code_changed=False"]
    assert _drive(noise) == []


def test_a_broken_record_does_not_take_the_app_down():
    """A logging handler that raises breaks whatever was logging."""
    ns = _relay_namespace()
    relay = ns["HardwareTuningLogRelay"](None)
    rec = logging.LogRecord("eli.x", logging.DEBUG, __file__, 1, "[GUI][LOAD] x", None, None)
    relay.emit(rec)
    relay._dock = object()
    relay.emit(rec)


def test_the_relay_is_scoped_to_eli_not_the_root_logger():
    """Attaching to root would format every record in the process — including
    third-party libraries — just to substring-match it."""
    src = live_gui_source()
    i = src.index("def _install_hardware_log_relay")
    body = src[i:src.index("\n    def ", i + 10)]
    code = "\n".join(l for l in body.splitlines() if not l.strip().startswith("#"))
    assert 'getLogger("eli")' in code
    assert "getLogger()" not in code


def test_the_relay_does_not_raise_the_log_level():
    """Forcing DEBUG would add console noise the operator did not ask for; if the
    lines are absent from the terminal they should be absent from the tab too."""
    src = live_gui_source()
    i = src.index("def _install_hardware_log_relay")
    body = src[i:src.index("\n    def ", i + 10)]
    code = "\n".join(l for l in body.splitlines() if not l.strip().startswith("#"))
    assert "setLevel" not in code


def test_the_relay_is_installed_once():
    src = live_gui_source()
    i = src.index("def _install_hardware_log_relay")
    body = src[i:src.index("\n    def ", i + 10)]
    assert "_hardware_log_relay" in body and "is not None:" in body


def test_hardware_probe_runs_off_the_gui_thread_without_freezing():
    """detect_hardware() is uncached and shells out to nvidia-smi/lspci with multi-second timeouts;
    run inline it froze the window ("Not Responding") for a few seconds at the start of every load.
    run_pumping (eli/gui/off_thread.py, shared by the main window and the start-up window) runs it on
    a worker thread and pumps the event loop meanwhile, so the GUI stays live and the result still
    comes back on the caller's thread. The module imports no Qt binding."""
    import time as _time
    from eli.gui.off_thread import run_pumping

    class _FakeApp:
        def __init__(self):
            self.pumped = 0

        def processEvents(self):
            self.pumped += 1

    app = _FakeApp()

    def _slow_probe():
        _time.sleep(0.08)
        return {"ctx": 8192}

    out = run_pumping(_slow_probe, app)
    assert out == {"ctx": 8192}
    assert app.pumped > 0, "the event loop was not pumped while the probe ran"

    assert run_pumping(lambda: 7, None) == 7

    import pytest
    with pytest.raises(ValueError):
        run_pumping(lambda: (_ for _ in ()).throw(ValueError("boom")), app)


def test_the_startup_window_prepares_the_load_off_its_thread():
    """Start loaded speech recognition and read the cards on the window's thread: "Not Responding". The load is not planned
    here as well: a plan made while the model before still held the cards capped the loader's."""
    import inspect
    from eli.gui.panels.startup import StartupWindow, _prepare_load
    body = inspect.getsource(_prepare_load)
    assert "preload_model" in body and "plan(" not in body and "recommend" not in body
    accept = inspect.getsource(StartupWindow.accept)
    assert "self._beside(_prepare_load, path)" in accept and "self._beside(cannot_run, path)" in accept
