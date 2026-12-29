"""The toolbar's Ollama selector: [● model ▼] [↻] [⚙]. Ollama is optional: it is asked nothing until the user makes it ELI's
provider, or asks here."""
from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QWidget

from eli.gui.widgets.ollama_setup import _BTN_STYLE, _StatusDot, _worker_relay, choose, look
from eli.integrations.ollama import client


class OllamaModelSelector(QWidget):
    """Emits model_changed(name) when the user picks a model."""

    model_changed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._models: List[str] = []
        self._setup_ui()
        _worker_relay().models_ready.connect(self._relayed_models)
        self._refresh_if_chosen()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_if_chosen)
        self._timer.start(30_000)

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(2)
        self._dot = _StatusDot(self)
        layout.addWidget(self._dot)
        lbl = QLabel("Ollama:")
        lbl.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        layout.addWidget(lbl)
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
                                ("⚙", self._open_setup, "Set up Ollama: start, stop, address, models")):
            button = QPushButton(text)
            button.setFixedWidth(24)
            button.setToolTip(tip)
            button.setStyleSheet(_BTN_STYLE)
            button.clicked.connect(lambda _=False, do=does: do())
            layout.addWidget(button)

    def _refresh_if_chosen(self):
        if client.ollama_chosen():
            self._refresh()
        elif not self._models:
            self._show(None, "Not in use")

    def _refresh(self):
        look(id(self))

    def _relayed_models(self, key: int, running: bool, models: list, active: object):
        if key == id(self):
            self._show(running, "No models installed" if running else "Ollama not running", list(models), str(active or ""))

    def _show(self, running: Optional[bool], otherwise: str, models: Optional[List[str]] = None, active: str = ""):
        self._dot.set_state(running)
        self._models = models or []
        restore = active or self._combo.currentText()
        self._combo.blockSignals(True)
        self._combo.clear()
        self._combo.addItems(self._models or [otherwise])
        self._combo.setCurrentIndex(self._combo.findText(restore) if self._models else 0)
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
