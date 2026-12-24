"""The model dropdown and the custom path must never disagree about what will load."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ELI_OFFLINE"] = "1"

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from eli.gui.panels.startup import StartupModelSelectionDialog as StartupModelDialog  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


# What the window sets for the load when OK is pressed or a choice changes (its _apply_env, the RAM
# and fit choices), kept to the test: the window's CPU choice on a machine with no GPU runtime set
# ELI_FORCE_GPU_LAYERS=0, and every later recommendation in the run came out at 0 layers.
_WINDOW_ENV = ("ELI_FORCE_CTX", "ELI_RAM_BUDGET_PERCENT", "ELI_FIT_PRIORITY", "ELI_GPU_DEVICES",
               "ELI_GGUF_TENSOR_SPLIT", "ELI_CTX_FRACTION", "ELI_TARGET_BATCH", "ELI_VRAM_RESERVE_MB",
               "ELI_FORCE_GPU_LAYERS", "ELI_MOE_EXPERT_OFFLOAD", "ELI_MODEL_TRAIN_CTX", "ELI_MODEL_PATH")


@pytest.fixture(autouse=True)
def _the_window_leaves_nothing_behind(monkeypatch, tmp_path):
    for name in _WINDOW_ENV:
        monkeypatch.setenv(name, os.environ.get(name, "unset"))
        if os.environ[name] == "unset":
            monkeypatch.delenv(name)
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    yield
    from eli.core import load_plan
    load_plan.set_choice_pending(False)       # a window a test made and never closed


def _dialog(models, path):
    return StartupModelDialog(models=models, current_provider="custom_gguf", current_model_path=path)


def test_a_saved_path_outside_the_scanned_list_is_shown_and_selected(app, tmp_path):
    other = tmp_path / "other.gguf"
    saved = tmp_path / "saved-model.gguf"
    other.write_bytes(b"x" * 10)
    saved.write_bytes(b"x" * 20)
    d = _dialog([{"source": "custom", "name": "other.gguf", "path": str(other), "size_gb": 0.1}], str(saved))
    assert d.gguf_combo.currentData() == str(saved)
    assert "saved-model.gguf" in d.gguf_combo.currentText()
    assert d.selected_model_path() == str(saved) == d.model_path_input.text()


def test_a_listed_path_selects_its_own_entry(app, tmp_path):
    a, b = tmp_path / "a.gguf", tmp_path / "b.gguf"
    for f in (a, b):
        f.write_bytes(b"x")
    d = _dialog([{"source": "custom", "name": n.name, "path": str(n), "size_gb": 0.1} for n in (a, b)], str(b))
    assert d.gguf_combo.currentData() == str(b) and d.gguf_combo.count() == 2


def test_choosing_another_entry_updates_the_path(app, tmp_path):
    a, b = tmp_path / "a.gguf", tmp_path / "b.gguf"
    for f in (a, b):
        f.write_bytes(b"x")
    d = _dialog([{"source": "custom", "name": n.name, "path": str(n), "size_gb": 0.1} for n in (a, b)], str(a))
    d.gguf_combo.setCurrentIndex(1)
    assert d.model_path_input.text() == str(b)


def test_dropdown_matches_the_path_even_when_is_file_check_fails(app, tmp_path):
    """Regression: the dropdown was observed showing a different (scanned,
    unrelated) model than the one that actually loaded — a live session's
    "Custom path" field correctly named the real model (and that model DID
    load) while the dropdown showed a completely different, smaller model
    that happened to also be on disk. Root cause: the fallback that lists an
    unscanned saved path was gated on Path(target).is_file(), which can
    transiently miss (observed at early AppImage startup) even for a path
    that resolves fine moments later — the dropdown then silently kept
    whatever the scan's first match was. The fallback must not depend on a
    live filesystem check succeeding at that exact instant."""
    scanned = tmp_path / "other-model.gguf"
    scanned.write_bytes(b"x" * 10)
    missing = tmp_path / "not-yet-visible.gguf"  # deliberately NOT created
    d = _dialog(
        [{"source": "custom", "name": "other-model.gguf", "path": str(scanned), "size_gb": 0.1}],
        str(missing),
    )
    assert d.gguf_combo.currentData() == str(missing), (
        "dropdown must name the same model as the path field, not silently "
        "fall back to the first scanned entry"
    )
    assert d.model_path_input.text() == str(missing)
    assert d.selected_model_path() == str(missing)


def test_a_browsed_model_is_what_the_list_shows(app, tmp_path, monkeypatch):
    """Browse set the path but left the list on the model before: "[custom] Qwen2.5-7B" over a Qwen3.6 path."""
    from PySide6.QtWidgets import QFileDialog
    listed, picked = tmp_path / "listed.gguf", tmp_path / "picked.gguf"
    listed.write_bytes(b"x" * 10)
    picked.write_bytes(b"x" * 20)
    d = _dialog([{"source": "custom", "name": "listed.gguf", "path": str(listed), "size_gb": 0.1}], str(listed))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(picked), "")))
    d._browse_gguf_file()
    assert d.gguf_combo.currentData() == str(picked) == d.model_path_input.text()


# ── the window stays live, and the choice is the user's ─────────────────────

def _settle(app, until, timeout=10.0):
    import time
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)
    return until()


def test_typing_a_path_reads_the_machine_off_the_windows_thread(app, tmp_path, monkeypatch):
    """Typing a path ran detect_hardware(force=True) and vram_holders() on the window's thread for
    every key: "chooser.py is not responding". They run once the typing stops, on a thread of their
    own, and the line is filled in when they return."""
    import threading
    from eli.core import hardware_profile as hp
    on_window_thread = []

    def _reading(*a, **k):
        on_window_thread.append(threading.current_thread() is threading.main_thread())
        return hp.HardwareProfile(ram_gb=32.0, available_ram_gb=24.0)
    monkeypatch.setattr(hp, "detect_hardware", _reading)
    monkeypatch.setattr(hp, "vram_holders", lambda *a, **k: [] if on_window_thread.append(
        threading.current_thread() is threading.main_thread()) is None else [])
    d = _dialog([], "")
    del on_window_thread[:]
    for i in range(1, 12):
        d.model_path_input.setText(str(tmp_path / ("m" * i)))
    assert on_window_thread == [], "the machine was read on the window's thread while typing"
    assert _settle(app, lambda: bool(on_window_thread) and "CPU" in d.hw_summary_label.text())
    assert not any(on_window_thread)
    d.reject()


def test_nothing_loads_the_saved_model_while_the_user_chooses(app):
    from eli.core import load_plan
    d = _dialog([], "")
    assert load_plan.choice_pending()
    d.reject()
    assert not load_plan.choice_pending()


def test_a_model_this_elis_llamacpp_cannot_run_is_said_before_ok_and_the_user_carries_on(app, tmp_path, monkeypatch):
    import eli.cognition.model_load_diagnostics as mld
    import eli.gui.panels.startup as st
    model = tmp_path / "new-arch.gguf"
    model.write_bytes(b"GGUF")
    monkeypatch.setattr(mld, "cannot_run", lambda p: "new-arch.gguf cannot run on this ELI")
    monkeypatch.setattr(st.StartupModelSelectionDialog, "_carry_on_without_loading", lambda self, why: False)
    d = _dialog([], str(model))
    d.accept()
    assert d.result() != d.DialogCode.Accepted and d.should_load_now(), "back to the window to choose another"
    monkeypatch.setattr(st.StartupModelSelectionDialog, "_carry_on_without_loading",
                        lambda self, why: (self.load_now_checkbox.setChecked(False), True)[1])
    d.show()
    d.accept()
    assert d.result() == d.DialogCode.Accepted and not d.should_load_now(), "carried on without loading it"


def test_each_other_job_has_its_own_model_and_what_no_job_uses_is_named(app, tmp_path, monkeypatch):
    """The start-up window offers the model of every job besides the conversation, through the Models page's own part
    (eli/gui/panels/model_jobs.py), read from each file's metadata whatever it is called: an embedding model is
    offered to memory, and a file no job reads is listed with why. Nothing is scanned until the section is opened."""
    from tests._state_env import state_env
    from tests.test_any_gguf import _gguf
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setenv("ELI_MODEL_DIRS", str(models))
    _gguf(models / "talker.gguf", {"general.architecture": "llama", "tokenizer.ggml.model": "gpt2"})
    finder = _gguf(models / "finder.gguf", {"general.architecture": "newbert", "tokenizer.ggml.model": "bert",
                                            "newbert.pooling_type": 1})
    _gguf(models / "clip-maker.gguf", {"general.architecture": "newvid",
                                       "config": '{"transformer": {"_class_name": "SomeTransformer3DModel"}}'})
    d = _dialog([], "")
    assert d.model_jobs is None
    d._jobs_toggle.setChecked(True)
    jobs = d.model_jobs
    at = jobs.embedder_combo.findData(str(finder.resolve()))
    assert at > 0
    jobs.embedder_combo.setCurrentIndex(at)
    assert jobs.chosen()["embedder_model_path"] == str(finder.resolve())
    unused = jobs.unused_note.text()
    assert "clip-maker.gguf" in unused and "ELI makes no video" in unused
    assert "talker.gguf" not in unused and "finder.gguf" not in unused


def test_a_chat_model_downloaded_in_the_window_is_the_one_it_loads(app, tmp_path, monkeypatch):
    """The start-up window offers every job's models to download (eli/gui/panels/model_catalogue), read when the
    section is first opened; a chat model downloaded there is listed and chosen, as the provider that loads it."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_WHISPER_MODEL_DIR", str(tmp_path / "whisper"))
    d = _dialog([], "")
    assert d.model_catalogue is None
    d._downloads_toggle.setChecked(True)
    assert d.model_catalogue is not None
    fetched = tmp_path / "fetched-chat.gguf"
    fetched.write_bytes(b"x" * 10)
    d.model_catalogue.downloaded.emit({"ok": True, "kind": "chat", "name": "fetched", "path": str(fetched)})
    assert d.selected_provider() == "bundled_gguf"
    assert d.gguf_combo.currentData() == str(fetched) and d.selected_model_path() == str(fetched)


def test_the_options_scroll_and_ok_and_cancel_stay_on_a_short_screen(app, tmp_path):
    """On a smaller monitor the last options and the buttons were below the bottom of the screen."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QAbstractSpinBox, QDialogButtonBox
    model = tmp_path / "a.gguf"
    model.write_bytes(b"x")
    d = _dialog([{"source": "custom", "name": "a.gguf", "path": str(model), "size_gb": 0.1}], str(model))
    room = (d.screen() or app.primaryScreen()).availableGeometry()
    assert d.height() <= room.height() and d.width() <= room.width()
    buttons = d.findChild(QDialogButtonBox)
    assert not d._options.isAncestorOf(buttons), "OK and Cancel are outside what scrolls"
    assert d._options.isAncestorOf(d.load_now_checkbox), "the last option scrolls into view"
    # the wheel over a box that was not clicked into scrolls the options and leaves the box's value
    box = next(b for b in d._options.widget().findChildren(QAbstractSpinBox) if b.isEnabled())
    before = box.value()
    wheel = QWheelEvent(QPointF(1, 1), QPointF(1, 1), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(box, wheel)
    assert box.value() == before


def test_a_process_ending_while_a_start_up_worker_runs_waits_for_it(tmp_path):
    """A test run on macOS passed every test, then aborted ("QThread: Destroyed while thread is still running"):
    the dialog's hardware probe was still running when the interpreter shut down and destroyed it. A process
    that ends while a start-up worker runs now waits for it, and ends cleanly."""
    import subprocess
    import sys
    from pathlib import Path
    child = tmp_path / "ends_early.py"
    child.write_text(
        "import time\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        "from eli.gui.panels import startup\n"
        "class Slow(startup.QThread):\n"
        "    finished_result = startup.pyqtSignal(int, str)\n"
        "    def run(self):\n"
        "        time.sleep(1)\n"
        "        print('worker finished', flush=True)\n"
        "        self.finished_result.emit(0, '')\n"
        "startup._run_worker(Slow(), lambda *a: None)\n"
        "print('main done', flush=True)\n", encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    repo = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, str(child)], cwd=repo, env={**env, "PYTHONPATH": str(repo)},
                          capture_output=True, text=True)
    assert done.returncode == 0, (done.returncode, done.stderr[-800:])
    assert done.stdout.splitlines()[-2:] == ["main done", "worker finished"], done.stdout

