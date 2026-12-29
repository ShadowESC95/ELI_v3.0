"""The toolbar's Ollama: [Ollama: OFF] [model ▼] [↻] [⚙]. The switch starts and stops the server on this computer, and nothing
else in ELI starts it. Picking a model makes Ollama ELI's provider."""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QMessageBox, QPushButton, QWidget

from eli.gui import design
from eli.gui.widgets.ollama_setup import _BTN_STYLE, _worker_relay, choose, look, turn
from eli.integrations.ollama import client, server


class OllamaModelSelector(QWidget):
    model_changed = Signal(str)   # the user picked this model, or switched Ollama on with it in use
    switched_off = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._models: List[str] = []
        self._turning = False
        self._setup_ui()
        _worker_relay().models_ready.connect(self._relayed_models)
        _worker_relay().turned.connect(self._relayed_turn)
        self._refresh_here()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_here)
        self._timer.start(30_000)

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(2)
        self._switch = QPushButton("Ollama: OFF")
        self._switch.setCheckable(True)
        self._switch.setStyleSheet(design.switch())
        self._switch.clicked.connect(self._turn)
        layout.addWidget(self._switch)
        self._combo = QComboBox(self)
        self._combo.setMinimumWidth(160)
        self._combo.setToolTip("The Ollama model ELI answers with. Picking one makes Ollama ELI's provider.")
        self._combo.setStyleSheet("""
            QComboBox {
                background: #1e1e2e; color: #dbeafe; border: 1px solid #444;
                border-radius: 3px; padding: 2px 6px; font-size: 11px;
            }
            QComboBox::drop-down { border: none; }
            QComboBox QAbstractItemView {
                background: #1e1e2e; color: #dbeafe; selection-background-color: #313244;
            }
        """)
        self._combo.currentTextChanged.connect(self._on_selection_changed)
        layout.addWidget(self._combo)
        for text, does, tip in (("↻", self._refresh, "Ask Ollama for its models"),
                                ("⚙", self._open_setup, "Set up Ollama: its address and models")):
            button = QPushButton(text)
            button.setFixedWidth(24)
            button.setToolTip(tip)
            button.setStyleSheet(_BTN_STYLE)
            button.clicked.connect(lambda _=False, do=does: do())
            layout.addWidget(button)

    def _turn(self, on: bool):
        self._turning = True
        self._switch.setEnabled(False)
        self._switch.setText("Ollama: starting…" if on else "Ollama: stopping…")
        turn(id(self), on)

    def _relayed_turn(self, key: int, on: bool, why: str):
        """`key` tells a press here from one in the set-up window, where the reason is shown and a model still to be picked."""
        self._turning = self._turning and key != id(self)
        if not why and not on:
            self.switched_off.emit()
        elif key == id(self) and why:
            QMessageBox.information(self, "Ollama", why)
        elif key == id(self) and client.chosen_model():
            self.model_changed.emit(client.chosen_model())

    def _refresh_here(self):
        """Whether it runs, for the switch: asked of this computer, and of another one only while ELI uses it."""
        if not self._turning and (client.ollama_chosen() or server.is_local()):
            self._refresh()

    def _refresh(self):
        look(id(self))

    def _relayed_models(self, key: int, running: bool, models: list, active: object):
        if key == id(self) and not self._turning:
            self._show(running, list(models), str(active or ""))

    def _show(self, running: bool, models: List[str], active: str = ""):
        self._models = models
        self._switch.setEnabled(server.is_local())
        self._switch.setChecked(running)
        self._switch.setText("Ollama: ON" if running else "Ollama: OFF")
        self._switch.setToolTip(
            "Start Ollama. ELI never starts it by itself." if not running else
            "Stop Ollama. ELI started it and stops it when ELI closes." if server.is_ours() else
            "Stop Ollama. It was started outside ELI, so it stays on when ELI closes.")
        used = client.chosen_model() and active in models
        self._combo.blockSignals(True)
        self._combo.clear()
        self._combo.addItems([*([] if used else ["Choose a model" if models else "No models" if running else "Off"]), *models])
        self._combo.setCurrentIndex(self._combo.findText(active) if used else 0)
        self._combo.blockSignals(False)

    def _open_setup(self):
        taken = choose(self)
        if taken:
            self._use(taken[1])
        self._refresh()

    def _on_selection_changed(self, model: str):
        if model in self._models:
            self._use(model)

    def _use(self, model: str):
        client.set_active_model(model)
        self.model_changed.emit(model)

    def current_model(self) -> Optional[str]:
        text = self._combo.currentText()
        return text if text in self._models else None
