"""Ollama in the window: the toolbar's selector and the set-up window, and results crossing from worker threads.

Split out of test_gui_offscreen.py, where an unrelated widget test once started a real
Piper voice download and stopped the file partway. These need a real PySide6 and event
loop, offscreen.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from eli.gui.widgets.ollama_model_selector import OllamaModelSelector  # noqa: E402
from eli.gui.widgets.ollama_setup import OllamaSetupDialog  # noqa: E402
from eli.integrations.ollama import client, server  # noqa: E402
from tests._an_ollama import EMBEDS, MODEL  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app



def _drive(qapp, predicate, timeout_ms=8000, step_ms=50):
    """Spin the real Qt event loop until predicate() is true or we time out."""
    from PySide6.QtCore import QDeadlineTimer, QEventLoop
    deadline = QDeadlineTimer(timeout_ms)
    while not deadline.hasExpired():
        qapp.processEvents(QEventLoop.AllEvents, step_ms)
        if predicate():
            return True
    return predicate()


@pytest.fixture
def an_ollama(qapp, tmp_path, monkeypatch):
    """A server answering as Ollama does (tests/_an_ollama.py), chosen as ELI's provider, its settings in a folder of
    their own."""
    from eli.core.runtime_settings import update_settings
    from tests._an_ollama import AnOllama
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    for name in ("OLLAMA_HOST", "OLLAMA_MODEL", "ELI_CHAT_MODEL", "ELI_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ELI_OLLAMA_AUTOSTART", "0")
    ollama = AnOllama()
    update_settings(provider="ollama", ollama_host=ollama.host, ollama_model=MODEL)
    yield ollama
    ollama.close()


def _shown(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def test_the_toolbar_lists_the_models_and_the_one_in_use(qapp, an_ollama):
    """Models fetched off-thread must reach the combo on the GUI thread."""
    w = OllamaModelSelector()
    assert _drive(qapp, lambda: MODEL in _shown(w._combo)), "the worker's result did not reach the GUI thread"
    assert w.current_model() == MODEL


def test_the_toolbar_asks_nothing_until_ollama_is_chosen(qapp, an_ollama):
    from eli.core.runtime_settings import update_settings
    update_settings(provider="bundled_gguf")
    w = OllamaModelSelector()
    assert _shown(w._combo) == ["Not in use"] and w.current_model() is None
    _drive(qapp, lambda: False, timeout_ms=300)
    assert an_ollama.asked == []
    w._refresh()
    assert _drive(qapp, lambda: MODEL in _shown(w._combo)), "asked when the user asks"


def test_the_toolbar_says_when_it_does_not_run(qapp, an_ollama):
    an_ollama.close()
    w = OllamaModelSelector()
    assert _drive(qapp, lambda: _shown(w._combo) == ["Ollama not running"])
    assert w.current_model() is None


def test_picking_a_model_makes_it_the_one_in_use(qapp, an_ollama):
    w = OllamaModelSelector()
    assert _drive(qapp, lambda: MODEL in _shown(w._combo))
    picked = []
    w.model_changed.connect(picked.append)
    w._combo.setCurrentText(EMBEDS)
    assert picked == [EMBEDS] and client.get_active_model() == EMBEDS


def test_a_selector_dropped_mid_fetch_is_not_destroyed_on_the_worker(qapp, an_ollama):
    """The worker used to hold the selector; dropping the selector while a fetch ran left the
    worker with its last reference, so the widget and its timer were destroyed on that thread
    ("Timers cannot be stopped from another thread"), and the next test's event loop crashed."""
    import gc
    import threading
    before = {t.ident for t in threading.enumerate()}
    w = OllamaModelSelector()
    del w
    gc.collect()
    for t in [t for t in threading.enumerate() if t.ident not in before]:
        t.join(timeout=5)
    later = OllamaModelSelector()
    assert _drive(qapp, lambda: MODEL in _shown(later._combo))


def test_set_up_shows_it_running_and_downloads_a_model(qapp, an_ollama):
    window = OllamaSetupDialog()
    assert _drive(qapp, lambda: window._running)
    assert an_ollama.host in window._state.text() and window._switch.text() == "Stop"
    assert window.selected_model() == MODEL
    window._popular.setEditText(EMBEDS)
    window._download()
    assert _drive(qapp, lambda: window._pull_dialog is None and window.selected_model() == EMBEDS)
    assert ("/api/pull", {"name": EMBEDS, "stream": True}) in an_ollama.asked


def test_cancel_stops_a_download_and_says_nothing_more(qapp, an_ollama):
    from PySide6.QtWidgets import QPushButton
    an_ollama.hold = True
    window = OllamaSetupDialog()
    assert _drive(qapp, lambda: window._running)
    window._popular.setEditText(EMBEDS)
    window._download()
    assert _drive(qapp, lambda: "/api/pull" in an_ollama.paths())
    window._pull_dialog.findChild(QPushButton).click()
    assert _drive(qapp, lambda: an_ollama.dropped.is_set() and window._pull_dialog is None)
    assert window.selected_model() == MODEL and not window._refused


def test_set_up_says_how_to_get_it_when_nothing_answers(qapp, an_ollama):
    an_ollama.close()
    window = OllamaSetupDialog()
    assert _drive(qapp, lambda: window._state.text() != "Looking…")
    assert not window._running and window._switch.text() == "Start"
    assert window._state.text() == server.no_answer() and window._switch.isEnabled() is server.is_installed()
    window._host.setText("192.0.2.10")
    client.set_active_host("192.0.2.10")
    window._relayed_models(id(window), False, [], server.no_answer())
    assert "192.0.2.10" in window._state.text() and not window._switch.isEnabled()
