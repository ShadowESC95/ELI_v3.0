"""The window ELI starts with: what its lists show is what loads, its checks are asked, and leaving it leaves nothing behind."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ELI_OFFLINE"] = "1"

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from eli.gui.panels.load_fit import _ENV  # noqa: E402
from eli.gui.panels.startup import StartupWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _the_window_leaves_nothing_behind(monkeypatch, tmp_path):
    from tests._state_env import state_env
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    for name in (*_ENV, "ELI_MODEL_PATH"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    yield
    for w in QApplication.topLevelWidgets():
        if isinstance(w, StartupWindow):
            w.fit.put_back()   # a window left open plans on, over the next test's choices
    from eli.core import load_plan
    load_plan.set_choice_pending(False)


def _file(folder, name, size=10):
    made = folder / f"{name}.gguf"
    made.write_bytes(b"x" * size)
    return made


def _window(*models, path="", **settings):
    listed = {m.stem: m for m in models}
    return StartupWindow({"model_path": str(path), **settings} if path else settings, listed)


def _settle(app, until, timeout=10.0):
    end = time.monotonic() + timeout
    while not until() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)
    return until()


@pytest.mark.parametrize("there", [True, False], ids=["on disk", "not visible yet"])
def test_a_saved_model_outside_the_folders_read_is_listed_and_chosen(app, tmp_path, there):
    """A session loaded the saved model while the list named another: an unlisted path was only shown when a file check
    happened to succeed at that instant."""
    other, saved = _file(tmp_path, "other"), tmp_path / "saved-model.gguf"
    if there:
        saved.write_bytes(b"x" * 20)
    w = _window(other, path=saved)
    assert w.choice.models.currentText() == "saved-model" and w.choice.models.count() == 2
    assert w.choice.model_path() == str(saved) == w.fit.model_path == w.choice.state()["model_path"]


def test_a_listed_model_is_chosen_once_and_another_one_changes_what_is_fitted(app, tmp_path):
    a, b = _file(tmp_path, "a"), _file(tmp_path, "b")
    w = _window(a, b, path=b)
    assert w.choice.models.currentText() == "b" and w.choice.models.count() == 2
    w.choice.models.setCurrentIndex(0)
    assert w.choice.model_path() == str(a) == w.fit.model_path


def test_a_browsed_model_is_what_the_list_shows(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    listed, picked = _file(tmp_path, "listed"), _file(tmp_path, "picked", 20)
    w = _window(listed, path=listed)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: (str(picked), "")))
    w.choice.browse()
    assert w.choice.models.currentText() == "picked" and w.choice.model_path() == str(picked)


def test_the_two_steps_and_ollama_which_needs_only_the_first(app, tmp_path):
    a = _file(tmp_path, "a")
    w = _window(a, path=a, ollama_model="some-model")
    assert w.pages.currentWidget() is w.choice and w.next.isEnabled() and w.start.isEnabled() and w.back.isHidden()
    w.next.click()
    assert w.pages.currentWidget() is w.fit and w.next.isHidden() and not w.back.isHidden()
    w.back.click()
    assert w.pages.currentWidget() is w.choice
    w.choice.source.choose("ollama")
    assert w.choice.state()["provider"] == "ollama" and not w.step.isEnabled() and w.next.isHidden() and w.start.isEnabled()
    w.choice.source.choose("here")
    assert w.choice.state()["provider"] == "custom_gguf" and w.step.isEnabled()


def test_a_computer_with_no_model_opens_on_the_download_list(app):
    w = _window()
    assert w.choice.source.currentData() == "download" and w.choice.note.text().startswith("Welcome")
    assert not w.start.isEnabled() and not w.next.isEnabled() and w.cancel.isEnabled()


def test_a_chat_model_downloaded_in_the_window_is_the_one_it_loads(app, tmp_path):
    fetched, w = _file(tmp_path, "fetched"), _window()
    w.choice.catalogue.downloaded.emit({"ok": True, "kind": "chat", "name": "fetched", "path": str(fetched)})
    assert w.choice.source.currentData() == "here" and w.choice.model_path() == str(fetched)
    assert w.start.isEnabled() and w.next.isEnabled()


def test_the_machine_is_read_beside_the_window(app, tmp_path, monkeypatch):
    """Reading the graphics cards on the window's thread left it "not responding"."""
    import threading

    from eli.core import hardware_profile as hp
    on_window_thread = []

    def reading(*_a, **_k):
        on_window_thread.append(threading.current_thread() is threading.main_thread())
        return hp.HardwareProfile(ram_gb=32.0, available_ram_gb=24.0, cpu_threads=8)
    monkeypatch.setattr(hp, "detect_hardware", reading)
    a = _file(tmp_path, "a")
    w = _window(a, path=a)
    del on_window_thread[:]
    w.show()
    assert _settle(app, lambda: "8 processor threads" in w.fit.machine.about.text())
    assert on_window_thread and not any(on_window_thread)
    w.reject()


def test_nothing_loads_the_saved_model_while_the_user_chooses(app, tmp_path):
    from eli.core import load_plan
    a = _file(tmp_path, "a")
    w = _window(a, path=a)
    assert load_plan.choice_pending()
    w.reject()
    assert not load_plan.choice_pending()


def test_leaving_the_window_undoes_what_it_tried(app, tmp_path):
    """Cancel left the figures of the last preview in the environment, and the next load used them."""
    a = _file(tmp_path, "a")
    os.environ["ELI_RAM_BUDGET_PERCENT"] = "50"
    w = _window(a, path=a)
    w.fit.ctx.setValue(4096)
    w.fit.ram.setValue(70)
    w.fit.put()
    assert (os.environ["ELI_FORCE_CTX"], os.environ["ELI_RAM_BUDGET_PERCENT"]) == ("4096", "70")
    w.reject()
    assert "ELI_FORCE_CTX" not in os.environ and os.environ["ELI_RAM_BUDGET_PERCENT"] == "50"


def test_a_model_this_elis_engine_cannot_run_is_said_and_the_user_decides(app, tmp_path, monkeypatch):
    """The window's checks were never asked: its accept was replaced by a function that skipped them."""
    from tests.test_any_gguf import _gguf
    model = _gguf(tmp_path / "new-arch.gguf", {"general.architecture": "an_engine_nobody_wrote", "tokenizer.ggml.model": "gpt2"})
    from eli.cognition.model_load_diagnostics import cannot_run
    if not cannot_run(str(model)):
        pytest.skip("the engine here cannot say which models it runs")
    asked = []

    def answers(words):
        def shown(box):
            asked.append(box.text())
            next(b for b in box.buttons() if b.text() == words).click()
        monkeypatch.setattr(QMessageBox, "exec", shown)
    w = _window(model, path=model)
    w.show()
    answers("Choose another model")
    w.accept()
    assert w.isVisible() and w.load_now.isChecked() and "new-arch" in asked[-1]
    answers("Carry on without loading it")
    w.accept()
    assert w.result() == w.DialogCode.Accepted and not w.load_now.isChecked() and len(asked) == 2


def test_ollama_that_does_not_run_keeps_the_window_open(app, monkeypatch, tmp_path):
    from eli.integrations.ollama import server
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[-1]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    a = _file(tmp_path, "a")
    w = _window(a, path=a, provider="ollama", ollama_host="http://127.0.0.1:9", ollama_model="some-model")
    w.show()
    w.accept()
    assert w.isVisible() and (told or (server.is_local() and server.is_installed()))
    w.load_now.setChecked(False)
    w.accept()
    assert w.result() == w.DialogCode.Accepted, "nothing is to be loaded now"
    from eli.core.runtime_settings import load_settings
    assert (load_settings()["provider"], load_settings()["ollama_model"]) == ("ollama", "some-model")


def test_what_is_chosen_is_kept(app, tmp_path):
    a = _file(tmp_path, "a")
    w = _window(a, path=a)
    w.load_now.setChecked(False)
    w.fit.ctx.setValue(8192)
    w.fit.fit_priority.choose("max_ctx")
    w.choice.voice.choose("kokoro")
    w.show()
    w.accept()
    from eli.core.runtime_settings import load_settings
    s = load_settings()
    assert w.result() == w.DialogCode.Accepted and s["model_path"] == str(a) and s["tts_engine"] == "kokoro"
    assert (s["n_ctx_model"], s["fit_priority"], s["compute_mode"]) == ("a.gguf", "max_ctx", "auto")
    assert os.environ["ELI_FORCE_CTX"] == "8192" and os.environ["ELI_MODEL_PATH"] == str(a)


def test_cards_read_after_the_window_was_left_change_nothing(app, tmp_path):
    """"Not now" while the cards were still being read: the tried settings came back when the reading arrived."""
    a = _file(tmp_path, "a")
    w = _window(a, path=a)
    w.fit.fit_priority.choose("max_ctx")
    w.reject()
    w.fit._show_cards([{"index": 0, "name": "A card", "free_mb": 4096, "total_mb": 8192, "usable": True}])
    assert not _settle(app, lambda: "ELI_FIT_PRIORITY" in os.environ, timeout=2 * w.fit._timer.interval() / 1000)


def test_a_context_typed_for_one_model_is_not_the_next_ones(app, tmp_path):
    """n_ctx is saved with the model it was typed for (n_ctx_model): the same file elsewhere is the same model."""
    from eli.core.runtime_settings import update_settings
    update_settings(n_ctx=12192, n_ctx_model="/before/a.gguf")
    a, b = _file(tmp_path, "a"), _file(tmp_path, "b")
    w = _window(a, b, path=b)
    assert w.fit.ctx.value() == 0
    w.choice.models.setCurrentIndex(0)
    assert w.fit.ctx.value() == 12192
    w.choice.models.setCurrentIndex(1)
    assert w.fit.ctx.value() == 0
    w.reject()
    update_settings(n_ctx=12192, n_ctx_model="")
    assert _window(a, path=a).fit.ctx.value() == 0, "kept for no model it can name"
    os.environ["ELI_FORCE_CTX"] = "8192"
    assert _window(b, path=b).fit.ctx.value() == 8192


def test_each_other_job_has_its_own_model_and_what_no_job_uses_is_named(app, tmp_path, monkeypatch):
    """Read from each file's metadata whatever it is called, when the part of the page is opened."""
    from tests.test_any_gguf import _gguf
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setenv("ELI_MODEL_DIRS", str(models))
    talker = _gguf(models / "talker.gguf", {"general.architecture": "llama", "tokenizer.ggml.model": "gpt2"})
    finder = _gguf(models / "finder.gguf", {"general.architecture": "newbert", "tokenizer.ggml.model": "bert",
                                            "newbert.pooling_type": 1})
    _gguf(models / "clip-maker.gguf", {"general.architecture": "newvid",
                                       "config": '{"transformer": {"_class_name": "SomeTransformer3DModel"}}'})
    w = _window(talker, path=talker)
    assert w.choice.jobs is None and "embedder_model_path" not in w.choice.state()
    w.choice.more.button.click()
    jobs = w.choice.jobs
    at = jobs.embedder_combo.findData(str(finder.resolve()))
    assert at > 0
    jobs.embedder_combo.setCurrentIndex(at)
    assert w.choice.state()["embedder_model_path"] == str(finder.resolve())
    unused = jobs.unused_note.text()
    assert "clip-maker.gguf" in unused and "ELI makes no video" in unused
    assert "talker.gguf" not in unused and "finder.gguf" not in unused


def test_a_folder_is_added_and_taken_off_again(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QLabel, QPushButton
    mine = tmp_path / "mine"
    mine.mkdir()
    from tests.test_any_gguf import _gguf
    found = _gguf(mine / "found.gguf", {"general.architecture": "llama", "tokenizer.ggml.model": "gpt2"})
    a = _file(tmp_path, "a")
    w = _window(a, path=a)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(mine)))
    w.choice.folders.button.click()
    w.choice._add_folder()
    assert _settle(app, lambda: w.choice.models.findData(str(found)) >= 0)
    assert w.choice.model_path() == str(a), "what was chosen stays"
    assert str(mine) in [x.text() for x in w.choice.folders.inside.findChildren(QLabel)]
    next(b for b in w.choice.folders.inside.findChildren(QPushButton) if b.text() == "Remove").click()
    assert str(mine) not in [x.text() for x in w.choice.folders.inside.findChildren(QLabel)]


def test_the_page_scrolls_and_its_buttons_stay_on_a_short_screen(app, tmp_path):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    a = _file(tmp_path, "a")
    w = _window(a, path=a)
    room = (w.screen() or app.primaryScreen()).availableGeometry()
    assert w.height() <= room.height() and w.width() <= room.width()
    assert not any(page.isAncestorOf(b) for page in (w.choice, w.fit) for b in (w.start, w.next, w.back, w.cancel, w.load_now))
    before = w.fit.ram.value()
    app.sendEvent(w.fit.ram, QWheelEvent(QPointF(1, 1), QPointF(1, 1), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                                         Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
    assert w.fit.ram.value() == before, "the wheel over a number scrolls the page"


def test_a_process_ending_while_slow_work_runs_waits_for_it(tmp_path):
    """macOS aborted at exit: "QThread: Destroyed while thread is still running"."""
    import subprocess
    import sys
    from pathlib import Path
    child = tmp_path / "ends_early.py"
    child.write_text(
        "import time\n"
        "from PySide6.QtWidgets import QApplication\n"
        "app = QApplication([])\n"
        "from eli.gui.widgets import background\n"
        "def slow():\n"
        "    time.sleep(1)\n"
        "    print('worker finished', flush=True)\n"
        "background.start(slow, print)\n"
        "print('main done', flush=True)\n", encoding="utf-8")
    repo = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, str(child)], cwd=repo, capture_output=True, text=True,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(repo)})
    assert done.returncode == 0, (done.returncode, done.stderr[-800:])
    assert done.stdout.splitlines()[-2:] == ["main done", "worker finished"], done.stdout
