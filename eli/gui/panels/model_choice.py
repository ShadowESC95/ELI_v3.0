"""Which models ELI uses: the conversation's, from this computer or from Ollama, ELI's voice, the models of its other jobs,
the download list and the folders it looks in. The start-up window's first step and Settings ▸ Models are this page."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QApplication, QFileDialog, QLabel, QMessageBox, QStackedWidget, QVBoxLayout, QWidget)

from eli.gui import design
from eli.gui.off_thread import run_pumping
from eli.gui.panels.model_catalogue import ModelCatalogue
from eli.gui.panels.model_jobs import ModelJobs, size_of
from eli.gui.widgets import background
from eli.gui.widgets.rows import Choice, Chooser, Fold, QuietWheel, Rows, button, field, row
from eli.utils.log import get_logger

log = get_logger(__name__)

HERE, FETCH, OLLAMA = "here", "download", "ollama"
WELCOME = ("Welcome. ELI runs on this computer alone: no cloud and no account. It needs one model to talk with. The one "
           "recommended for this computer is marked below; what it remembers with and speaks with is set up by itself.")


def _ollama_names(host: str) -> list:
    """The models Ollama holds, [] when it is off."""
    from eli.integrations.ollama import client
    try:
        client.set_active_host(host)
        return sorted(client.installed(host))
    except ConnectionError:   # it is off, as it is for everyone who does not use it
        return []
    except Exception:   # noqa: BLE001 - Ollama's set-up window says what is wrong
        log.debug("[OLLAMA] models not listed", exc_info=True)
        return []


def suited() -> str:
    """The model of those on this computer that its hardware runs best, "" when there is none."""
    from eli.core.hardware_profile import detect_hardware, discover_models, recommend
    found = discover_models()
    return str(recommend(detect_hardware(), found).model_path or found[0]["path"]) if found else ""


def _support_files() -> Dict[str, Any]:
    """What ELI remembers and speaks with, fetched where it is missing: {what: why not} of those that could not be."""
    from eli.core.model_download import download_aux
    from eli.core.netguard import allow_network
    from eli.runtime.voice_assets import ensure_voice_assets
    failed: Dict[str, Any] = {}
    with allow_network("firstboot-support-assets"):
        for got in download_aux(required_only=True):
            if not got.get("ok"):
                failed["memory"] = got.get("error")
        voice = ensure_voice_assets()
    for what, name in (("kokoro", "its voice"), ("whisper", "hearing")):
        if not (voice.get(what) or {}).get("ok"):
            failed[name] = (voice.get(what) or {}).get("error") or "missing"
    from eli.perception import qwen3_runtime
    qwen3_runtime.make_if_room(background=True)
    return failed


class ModelChoice(QWidget):
    """`show_state(settings)` shows what is set and `state()` is what to save, by the settings' own names. `changed` is sent
    when another model, or another place for it, is chosen. `models` (name -> file) are read beside the window when they are
    not given."""

    changed = Signal()
    image_model_chosen = Signal(str)

    def __init__(self, settings: Dict[str, Any], models: Optional[Dict[str, Path]] = None):
        super().__init__()
        self.jobs: Optional[ModelJobs] = None
        self._listed, self._support_wanted, self._settings = models is not None, False, dict(settings or {})
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {design.SUBTLE};")
        self.note.setVisible(False)
        column.addWidget(self.note)
        self.source = Choice([("On this computer", HERE), ("Download", FETCH), ("Ollama", OLLAMA)])
        column.addWidget(self.source)
        self.pages = QStackedWidget()
        column.addWidget(self.pages, 1)

        self.models = Chooser()
        self.model = row("Talking and thinking", "", self.models, button("Browse…", self.browse),
                         button("Suggest one", self.suggest, tip="The one here that suits this computer best."))
        self.voice = Choice([("Automatic", "auto"), ("Kokoro", "kokoro"), ("Natural", "natural")])
        self.more = Fold("Models for ELI's other work: seeing, drawing, hearing and memory", self._other_jobs)
        self.folders = Fold("Folders ELI looks for models in", self._folder_rows)
        self.here = Rows()
        self.here.show_rows([
            self.model,
            row("ELI's voice", "Kokoro speaks on every computer and leaves the graphics card to the model. Natural sounds more human, "
                "speaks ten languages and copies voices; it needs a graphics card with room beside the model, and 2.5 to 4.5 GB "
                "fetched once. Automatic uses it only where there is that room.", self.voice), self.more, self.folders])
        self._wheel = QuietWheel(self.here)
        self._wheel.watch(self.here.widget())
        self.pages.addWidget(self.here)

        self.catalogue = ModelCatalogue()
        self.catalogue.downloaded.connect(self._downloaded)
        self.pages.addWidget(self.catalogue)

        self.host = field()
        self.ollama_models = Chooser()
        self.ollama_models.setEditable(True)
        there = Rows()
        there.show_rows([
            row("Ollama's model", "Ollama is a program of its own that ELI can use in place of its own engine. It starts only when you say "
                "so, and ELI stops it again when ELI closes.", self.ollama_models, button("Set up Ollama…", self._set_up_ollama)),
            row("Where Ollama is", "This computer, or another one on your network: its name or address is enough.", self.host)])
        self.pages.addWidget(there)

        self.show_state(self._settings)
        if models is not None:
            self._list_models(models)
            if not self.model_path() and not self.uses_ollama():
                self._first_run() if not models else self.suggest()
        self.models.currentIndexChanged.connect(self._model_changed)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.ollama_models.editTextChanged.connect(lambda _t: self.changed.emit())
        self._source_changed()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._listed:
            self.look_again()
        if self._support_wanted:
            self._support_wanted = False
            background.start(_support_files, self._support_ready)

    def show_state(self, settings: Dict[str, Any]) -> None:
        from eli.core.runtime_settings import DEFAULTS
        self._settings = dict(settings or {})
        s = self._settings
        engine = str(s.get("tts_engine") or "auto").lower()
        self.voice.choose({"piper": "kokoro"}.get(engine, engine))
        self.host.setText(str(s.get("ollama_host") or DEFAULTS["ollama_host"]))
        self.ollama_models.setEditText(str(s.get("ollama_model") or ""))
        path = str(s.get("model_path") or s.get("custom_model_path") or s.get("bundled_model_path") or "")
        if path:
            self.choose(path)
        self.source.choose(OLLAMA if s.get("provider") == "ollama" else HERE)
        if self.jobs is not None:
            self.jobs.load(s)
        self._say_model()

    def state(self) -> Dict[str, Any]:
        from eli.integrations.ollama.client import normalise_host
        path = self.model_path()
        return {"provider": "ollama" if self.uses_ollama() else "custom_gguf", "model_path": path, "custom_model_path": path,
                "ollama_host": normalise_host(self.host.text()), "ollama_model": self.ollama_model(),
                "tts_engine": str(self.voice.currentData()), **(self.jobs.chosen() if self.jobs is not None else {})}

    def save(self) -> None:
        from eli.core.runtime_settings import update_settings
        update_settings(**self.state())
        self.use_voice()

    def use_voice(self) -> None:
        """Natural chosen here speaks with its own first voice, unless the user has chosen one of its voices already."""
        if self.voice.currentData() != "natural":
            return
        from eli.perception.tts_router import get_active_voice, set_active_voice
        from eli.perception.tts_xtts import CLONE_PREFIX, NATURAL_PREFIX, _DEFAULT_NATURAL
        if not str(get_active_voice()).startswith((NATURAL_PREFIX, CLONE_PREFIX)):
            set_active_voice(NATURAL_PREFIX + _DEFAULT_NATURAL)

    def say(self, text: str) -> None:
        """One line above everything."""
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def _first_run(self) -> None:
        self.say(WELCOME)
        self.source.choose(FETCH)
        self._support_wanted = True

    def _source_changed(self, *_: Any) -> None:
        self.pages.setCurrentIndex(self.source.currentIndex())
        if self.uses_ollama() and self.ollama_models.count() == 0 and self.isVisible():
            self._list_ollama()
        self.changed.emit()

    def _model_changed(self, *_: Any) -> None:
        self._say_model()
        self.changed.emit()

    def _say_model(self) -> None:
        path = self.model_path()
        place = str(Path(path).parent).replace(str(Path.home()), "~", 1)
        self.model.about.setText(f"{size_of(path) or 'Not found'}, in {place}" if path else
                                 "No model chosen yet. Download shows the ones that suit this computer.")
        self.model.about.setVisible(True)

    def model_path(self) -> str:
        return str(self.models.currentData() or "")

    def uses_ollama(self) -> bool:
        return self.source.currentData() == OLLAMA

    def look_again(self) -> None:
        """The models in the folders, read beside the window."""
        from eli.core.model_folders import chat_models
        self._listed = True
        background.start(chat_models, self._list_models)

    def _list_models(self, models: Dict[str, Path]) -> None:
        if "__error__" in models:
            self.say(f"The model folders could not be read: {models['__error__']}")
            return
        chosen = self.model_path()
        self.models.blockSignals(True)
        self.models.clear()
        for name, path in models.items():
            self.models.addItem(name, str(path))
        self.models.setCurrentIndex(-1)
        if chosen:
            self.choose(chosen)
        self.models.blockSignals(False)
        self._say_model()

    def choose(self, path: str) -> None:
        """The model at `path`, listed when it was not: whatever the list shows is what loads."""
        def real(p: Any) -> str:
            try:
                return str(Path(str(p)).expanduser().resolve())
            except (OSError, RuntimeError):
                return str(p)
        at = next((i for i in range(self.models.count()) if real(self.models.itemData(i)) == real(path)), -1)
        if at < 0:
            self.models.addItem(Path(path).stem, str(path))
            at = self.models.count() - 1
        self.models.setCurrentIndex(at)
        self._say_model()

    def browse(self) -> None:
        from eli.core.model_folders import remember_folder_of
        from eli.core.paths import models_dir
        path, _ = QFileDialog.getOpenFileName(self, "Choose a model", str(models_dir()), "GGUF models (*.gguf);;All files (*)")
        if path:
            self.choose(path)
            if remember_folder_of(path):
                self._folders_changed()

    def suggest(self) -> None:
        self.model.about.setText("Looking which one suits this computer best…")
        background.start(suited, self._suggested)

    def _suggested(self, path: Any) -> None:
        if isinstance(path, str) and path:
            self.choose(path)
            self.model.about.setText(f"Suits this computer best of the models here. {self.model.about.text()}")
        else:
            self._say_model()

    def _other_jobs(self) -> QWidget:
        self.jobs = ModelJobs()
        self.jobs.load(self._settings)
        self.jobs.image_model_chosen.connect(self.image_model_chosen)
        self._wheel.watch(self.jobs)
        return self.jobs

    def _folder_rows(self) -> QWidget:
        """Every folder searched; one the user named can be taken off again."""
        import os

        from eli.core.model_folders import ENV, model_folders, named_model_folders
        by_shell = {str(Path(p).expanduser()) for p in (os.environ.get(ENV) or "").split(os.pathsep) if p.strip()}
        named = {str(p) for p in named_model_folders()} - by_shell
        made = QWidget()
        column = QVBoxLayout(made)
        column.setContentsMargins(0, 0, 0, 0)
        for folder in map(str, model_folders()):
            mine: List[QWidget] = [button("Remove", lambda f=folder: self._forget_folder(f),
                                          tip="ELI stops looking there; the files stay.")] if folder in named else []
            column.addWidget(row(folder, "You named this one." if folder in named else f"Named by {ENV}." if folder in by_shell else
                                 "ELI's own, or the folder of a model in use.", *mine))
        column.addWidget(row("Another folder", "Models already on this computer are used where they are; nothing is copied.",
                             button("Add folder…", self._add_folder), button("Look again", self._folders_changed)))
        return made

    def _folders_changed(self) -> None:
        self.look_again()
        self.folders.make_again()
        if self.jobs is not None:
            self.jobs.refresh()

    def _add_folder(self) -> None:
        from eli.core.model_folders import add_model_folder
        folder = QFileDialog.getExistingDirectory(self, "Add a folder with models", str(Path.home()))
        if not folder:
            return
        try:
            add_model_folder(folder)
        except (OSError, ValueError) as why:
            QMessageBox.warning(self, "Model folders", str(why))
            return
        self._folders_changed()

    def _forget_folder(self, folder: str) -> None:
        from eli.core.model_folders import remove_model_folder
        remove_model_folder(folder)
        self._folders_changed()

    def _downloaded(self, res: Dict[str, Any]) -> None:
        """A chat model fetched is the one ELI loads; another job's shows in that job's list."""
        if res.get("kind") == "chat" and res.get("path"):
            self.choose(str(res["path"]))
            self.source.choose(HERE)
        elif self.jobs is not None:
            self.jobs.refresh()

    def _support_ready(self, failed: Dict[str, Any]) -> None:
        self.say(WELCOME.rsplit(";", 1)[0] + (
            ". What it remembers with and speaks with is ready." if not failed else
            ". Not fetched yet, ELI tries again at its next start: " + "; ".join(
                f"{what.replace('__error__', 'its support files')} ({why})" for what, why in failed.items()) + "."))

    def _list_ollama(self) -> None:
        named = self.ollama_model()
        names = run_pumping(_ollama_names, QApplication.instance(), self.host.text())
        self.ollama_models.clear()
        self.ollama_models.addItems(names)
        self.ollama_models.lineEdit().setPlaceholderText("" if names else "Ollama is off or has no models")
        if named:
            self.ollama_models.setEditText(named)

    def _set_up_ollama(self) -> None:
        from eli.gui.widgets.ollama_setup import choose
        taken = choose(self, host=self.host.text(), model=self.ollama_model())
        if taken:
            self.host.setText(taken[0])
            self._list_ollama()
            self.ollama_models.setEditText(taken[1])

    def ollama_model(self) -> str:
        return self.ollama_models.currentText().strip()

    def ollama_runs(self) -> bool:
        """Whether Ollama runs. It is started only when the user says so."""
        from eli.integrations.ollama import client, server
        client.set_active_host(self.host.text())
        app = QApplication.instance()
        if run_pumping(client.is_running, app):
            return True
        if server.is_local() and server.is_installed():
            yes = QMessageBox.StandardButton.Yes
            if QMessageBox.question(self, "Ollama is off", "Start Ollama now? ELI stops it again when ELI closes.") != yes:
                return False
            if run_pumping(server.start, app):
                return True
        QMessageBox.information(self, "Ollama", server.no_answer())
        return False
