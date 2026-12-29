"""Ollama's set-up window, the one the toolbar, the Models page and the start-up window open: whether Ollama runs, starting and
stopping it, its address, the model ELI uses, and downloading models. Ollama is asked everything off the GUI thread."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Optional, Tuple

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressDialog, QPushButton,
    QVBoxLayout,
)

from eli.integrations.ollama import client, server

log = logging.getLogger(__name__)

_BTN_STYLE = (
    "QPushButton { background: #313244; color: #dbeafe; border: 1px solid #444; "
    "border-radius: 3px; font-size: 13px; padding: 0 4px; } "
    "QPushButton:hover { background: #45475a; }"
)


class _StatusDot(QLabel):
    """Tiny colored circle indicating Ollama running state."""

    def __init__(self, parent=None):
        super().__init__("●", parent)
        self.setFixedWidth(16)
        self.set_state(None)

    def set_state(self, running: Optional[bool]):
        if running is True:
            self.setStyleSheet("color: #44ff88; font-size: 10px;")
            self.setToolTip("Ollama running")
        elif running is False:
            self.setStyleSheet("color: #ff4444; font-size: 10px;")
            self.setToolTip("Ollama is off")
        else:
            self.setStyleSheet("color: #888888; font-size: 10px;")
            self.setToolTip("Looking…")


class _WorkerRelay(QObject):
    """Where worker threads report: the relay lives for the process, on the GUI thread, so a worker
    never holds a selector's last reference; each selector takes only the results tagged with its id."""
    models_ready = Signal(object, bool, list, object)
    turned = Signal(object, bool, str)
    pull_progress = Signal(object, str, int)
    pull_done = Signal(object, dict)


_relay: Optional[_WorkerRelay] = None


def _worker_relay() -> _WorkerRelay:
    global _relay
    if _relay is None:
        _relay = _WorkerRelay()
    return _relay


def look(key: int, first: Optional[Callable[[], Any]] = None) -> None:
    """Off the GUI thread: do `first` (start it, stop it), then report whether Ollama runs, its models, and the one in use
    or why it does not answer."""
    def _run() -> None:
        try:
            if first is not None:
                first()
            models, running, said = sorted(client.installed()), True, client.get_active_model()
        except Exception:   # noqa: BLE001 - the user is shown why
            log.debug("[OLLAMA] not answering", exc_info=True)
            models, running, said = [], False, server.no_answer()
        _worker_relay().models_ready.emit(key, running, models, said)
    threading.Thread(target=_run, name="ollama-look", daemon=True).start()


def turn(key: int, on: bool) -> None:
    """The user's press of a switch: Ollama started or stopped, and looked at again. `turned` says why it was not."""
    def _do() -> None:
        why = "" if on and server.start() else server.no_answer() if on else str(server.stop().get("error") or "")
        _worker_relay().turned.emit(key, on, why)
    look(key, _do)


class _PullCancelled(Exception):
    """Cancel was pressed in the download's progress window."""


class OllamaSetupDialog(QDialog):
    def __init__(self, parent=None, *, host: str = "", model: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Ollama")
        self._wanted = model
        self._running = False
        self._refused = ""
        self._pull_dialog: Optional[QProgressDialog] = None
        self._pull_name = ""
        self._pull_cancel = threading.Event()
        relay = _worker_relay()
        relay.models_ready.connect(self._relayed_models)
        relay.turned.connect(self._relayed_turn)
        relay.pull_progress.connect(self._pull_progress)
        relay.pull_done.connect(self._pull_done)
        self._host_before = client.get_active_host()
        self._build_ui(host or self._host_before)
        self._ask()

    def _button(self, text: str, does: Callable[[], None], tip: str = "") -> QPushButton:
        made = QPushButton(text)
        made.setStyleSheet(_BTN_STYLE)
        made.setToolTip(tip)
        made.setAutoDefault(False)
        made.clicked.connect(lambda _=False: does())
        return made

    def _build_ui(self, host: str) -> None:
        layout = QVBoxLayout(self)
        about = QLabel("Optional. ELI runs its own GGUF models by itself. With Ollama, a model Ollama holds answers instead, "
                       "everywhere in ELI. ELI starts Ollama only when you press Start, and stops what it started when it "
                       "closes.")
        about.setWordWrap(True)
        layout.addWidget(about)

        row = QHBoxLayout()
        self._dot = _StatusDot(self)
        row.addWidget(self._dot)
        self._state = QLabel("Looking…")
        self._state.setWordWrap(True)
        self._state.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self._state, 1)
        self._switch = self._button("Start", self._start_or_stop)
        row.addWidget(self._switch)
        layout.addLayout(row)

        form = QFormLayout()
        self._host = QLineEdit(host)
        self._host.setToolTip("Where Ollama answers: this computer (localhost:11434), or another one on your network "
                              "(192.168.1.5:11434).")
        self._host.editingFinished.connect(self._ask)
        form.addRow("Address", self._host)
        models = QHBoxLayout()
        self._model_combo = QComboBox()
        models.addWidget(self._model_combo, 1)
        models.addWidget(self._button("↻", self._ask, "Ask Ollama again"))
        form.addRow("Model", models)
        pull = QHBoxLayout()
        self._popular = QComboBox()
        self._popular.setEditable(True)
        self._popular.addItems(["", *client.POPULAR_OLLAMA_MODELS])
        self._popular.setToolTip("Choose one, or type any name from ollama.com/library")
        pull.addWidget(self._popular, 1)
        pull.addWidget(self._button("Download", self._download))
        form.addRow("Get a model", pull)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Use this model")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        foot = QHBoxLayout()
        foot.addWidget(self._button("Open models folder", self._open_folder))
        foot.addStretch()
        foot.addWidget(buttons)
        layout.addLayout(foot)

    def selected_host(self) -> str:
        return client.normalise_host(self._host.text())

    def selected_model(self) -> str:
        return self._model_combo.currentText().strip()

    def _ask(self, does: Callable[..., None] = look, *how: Any) -> None:
        client.set_active_host(self.selected_host())
        self._switch.setEnabled(False)
        does(id(self), *how)

    def _start_or_stop(self) -> None:
        self._refused = ""
        self._state.setText("Stopping…" if self._running else "Starting…")
        self._ask(turn, not self._running)

    def _relayed_turn(self, key: int, on: bool, why: str) -> None:
        if key == id(self):
            self._refused = why

    def _relayed_models(self, key: int, running: bool, models: list, said: object) -> None:
        if key != id(self):
            return
        self._running = running
        self._dot.set_state(running)
        self._state.setText(self._refused or (
            f"Running at {client.get_active_host()}{'' if server.is_ours() else ', started outside ELI'}" if running else str(said)))
        self._switch.setText("Stop" if running else "Start")
        self._switch.setEnabled(server.is_local() and (running or server.is_installed()))
        chosen = self._wanted or self.selected_model() or str(said if running and said else "")
        self._model_combo.clear()
        self._model_combo.addItems(models)
        self._model_combo.setCurrentIndex(max(0, self._model_combo.findText(chosen)))
        if models:
            self._wanted = ""

    def _open_folder(self) -> None:
        if not client.open_models_folder():
            QMessageBox.information(self, "Models folder", str(client.ollama_models_dir()))

    def _download(self) -> None:
        model = self._popular.currentText().strip()
        if not model:
            return
        client.set_active_host(self.selected_host())
        progress = QProgressDialog(f"Downloading {model}…", "Cancel", 0, 100, self)
        progress.setWindowTitle("Ollama")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        cancel = threading.Event()
        progress.canceled.connect(cancel.set)
        self._pull_dialog, self._pull_name, self._pull_cancel = progress, model, cancel
        relay, key = _worker_relay(), id(self)

        def _progress(status, pct):
            if cancel.is_set():
                raise _PullCancelled()
            relay.pull_progress.emit(key, str(status or ""), int(pct or 0))

        client.pull_model_async(model, progress_cb=_progress,
                                done_cb=lambda got: relay.pull_done.emit(key, dict(got or {}, cancelled=cancel.is_set())))

    def _pull_progress(self, key: int, status: str, pct: int) -> None:
        if key == id(self) and self._pull_dialog is not None and not self._pull_cancel.is_set():
            self._pull_dialog.setLabelText(f"{status}\n{pct}%")
            self._pull_dialog.setValue(min(99, pct))   # at its maximum the window closes itself between two parts

    def _pull_done(self, key: int, result: dict) -> None:
        if key != id(self):
            return
        if self._pull_dialog is not None:
            self._pull_dialog.close()
        self._pull_dialog = None
        if result.get("cancelled"):
            return
        if result.get("ok"):
            self._wanted = self._pull_name if ":" in self._pull_name else f"{self._pull_name}:latest"
        else:
            self._refused = f"{self._pull_name} was not downloaded: {result.get('error') or 'Ollama gave no reason'}"
        self._ask()


def choose(parent=None, *, host: str = "", model: str = "") -> Optional[Tuple[str, str]]:
    """Open the set-up window: the address and the model when the user took one, else None."""
    window = OllamaSetupDialog(parent, host=host, model=model)
    taken = window.exec() == QDialog.DialogCode.Accepted and bool(window.selected_model())
    client.set_active_host(window.selected_host() if taken else window._host_before)
    window.deleteLater()
    return (window.selected_host(), window.selected_model()) if taken else None
