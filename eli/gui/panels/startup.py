"""The window ELI starts with, in two steps: which models (model_choice), then how the one chosen fits this computer
(load_fit). A computer with no model yet opens it on the download list."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict

from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QHBoxLayout, QMessageBox, QStackedWidget, QVBoxLayout)

from eli.gui.off_thread import run_pumping
from eli.gui.panels.load_fit import LoadFit
from eli.gui.panels.model_choice import ModelChoice
from eli.gui.widgets.rows import Choice, button
from eli.utils.log import get_logger

log = get_logger(__name__)


def _prepare_load(model_path: str) -> None:
    """Speech recognition takes its place on the graphics card before the model is planned around it. The load itself is
    planned once, by the loader (eli/core/load_plan), after the model loaded now is closed."""
    try:
        from eli.perception.local_whisper_stt import preload_model
        preload_model()
    except Exception:
        log.debug("[STARTUP] speech recognition not loaded beforehand", exc_info=True)
    os.environ["ELI_MODEL_PATH"] = model_path


class StartupWindow(QDialog):
    """`settings`: what is set now; `models`: the chat models here (name -> file)."""

    def __init__(self, settings: Dict[str, Any], models: Dict[str, Path], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Start ELI")
        from eli.core import load_plan
        load_plan.set_choice_pending(True)
        self._busy = False
        self.choice = ModelChoice(settings, models)
        self.fit = LoadFit()

        column = QVBoxLayout(self)
        column.setContentsMargins(18, 16, 18, 14)
        column.setSpacing(14)
        self.step = Choice([("1   Your models", 0), ("2   Fit to this computer", 1)])
        column.addWidget(self.step)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.choice)
        self.pages.addWidget(self.fit)
        column.addWidget(self.pages, 1)

        self.load_now = QCheckBox("Load the model now")
        self.load_now.setChecked(True)
        self.cancel = button("Not now", self.reject)
        self.back = button("Back", lambda: self.step.setCurrentIndex(0))
        self.start = button("Start", self.accept, tip="Loads the model with the settings of step 2 as they are.")
        self.next = button("Next", lambda: self.step.setCurrentIndex(1), "send")
        across = QHBoxLayout()
        across.addWidget(self.load_now)
        across.addStretch(1)
        for one in (self.cancel, self.back, self.start, self.next):
            one.setAutoDefault(False)
            across.addWidget(one)
        column.addLayout(across)

        self.step.currentIndexChanged.connect(self._show_step)
        self.choice.changed.connect(self._chosen)
        self.finished.connect(self._ended)
        self._chosen()
        self._fit_the_screen()

    def _fit_the_screen(self) -> None:
        letters, screen = self.fontMetrics(), (self.screen() or QApplication.primaryScreen())
        room = screen.availableGeometry() if screen is not None else None
        wide, high = letters.averageCharWidth() * 145, letters.lineSpacing() * 42
        self.resize(min(wide, room.width()) if room else wide, min(high, room.height()) if room else high)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_read", False):
            self._read = True
            self.fit.read_machine()

    def _chosen(self) -> None:
        self.fit.plan_for("" if self.choice.uses_ollama() else self.choice.model_path())
        self._show_step()

    def _show_step(self, *_) -> None:
        """Ollama fits its models to the computer itself: there is no second step then."""
        ollama, second = self.choice.uses_ollama(), self.step.currentIndex() == 1
        if ollama and second:
            self.step.setCurrentIndex(0)
            return
        self.step.setEnabled(not ollama and bool(self.choice.model_path()))
        self.pages.setCurrentIndex(int(second))
        self.back.setVisible(second)
        self.next.setVisible(not second and not ollama)
        self.next.setEnabled(bool(self.choice.model_path()))
        self.start.setEnabled(bool(self.choice.ollama_model() if ollama else self.choice.model_path()))
        from eli.gui import design
        self.start.setStyleSheet(design.button("send" if second or ollama else "plain"))

    def _carry_on_without_loading(self, why: str) -> bool:
        """Tell the user this model cannot run here; True when they carry on without loading it, False to choose
        another."""
        box = QMessageBox(QMessageBox.Icon.Warning, "This model cannot run on this ELI", why, parent=self)
        other = box.addButton("Choose another model", QMessageBox.ButtonRole.RejectRole)
        box.addButton("Carry on without loading it", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(other)
        box.exec()
        if box.clickedButton() is other:
            return False
        self.load_now.setChecked(False)
        return True

    def _beside(self, fn, *args):
        """Slow work beside the window, with its buttons off meanwhile."""
        self._busy = True
        self.setEnabled(False)
        try:
            return run_pumping(fn, QApplication.instance(), *args)
        finally:
            self.setEnabled(True)
            self._busy = False

    def accept(self) -> None:
        if self._busy:
            return
        path = self.choice.model_path()
        if self.choice.uses_ollama():
            if not self.choice.ollama_model() or (self.load_now.isChecked() and not self.choice.ollama_runs()):
                return
        elif not path:
            return
        elif self.load_now.isChecked():
            from eli.cognition.model_load_diagnostics import cannot_run
            why = self._beside(cannot_run, path)
            if why and not self._carry_on_without_loading(why):
                return
        self.choice.save()
        if self.choice.uses_ollama():
            self.fit.put_back()
        else:
            self.fit.save()
            self._beside(_prepare_load, path)
        if self.isVisible():
            super().accept()

    def _ended(self, result: int) -> None:
        if result != QDialog.DialogCode.Accepted:
            self.fit.put_back()
        from eli.core import load_plan
        load_plan.set_choice_pending(False)
