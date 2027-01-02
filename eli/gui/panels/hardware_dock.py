"""The Hardware Tuning dock: what the tuner chose and, live, the lines ELI writes to its log while a model is loaded."""
from __future__ import annotations

import logging
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDockWidget, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from eli.gui import design

HARDWARE_LOG_MARKERS = (
    "[STARTUP_DIALOG][HW_OPT]",
    "[GUI][LOAD]",
    "[LOAD_PLAN]",
    "[HW_AUTHORITY]",
)


class HardwareTuningLogRelay(logging.Handler):
    """Forward ELI's hardware/load log records into the Hardware Tuning dock: a handler, so the tab and
    the terminal cannot drift apart. Emits through the dock's signal, as the records come from
    worker threads."""

    def __init__(self, dock: "HardwareTuningDock"):
        super().__init__(level=logging.DEBUG)
        self._dock = dock

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
        except Exception:
            return
        if not any(marker in msg for marker in HARDWARE_LOG_MARKERS):
            return
        dock = self._dock
        if dock is None:
            return
        try:
            dock.log_line.emit(msg)
        except RuntimeError:
            self._dock = None
            try:
                logging.getLogger("eli").removeHandler(self)
            except Exception:
                logging.getLogger(__name__).debug("suppressed exception", exc_info=True)
        except Exception:
            logging.getLogger(__name__).debug("suppressed exception", exc_info=True)


class HardwareTuningDock(QDockWidget):
    log_line = Signal(str)

    def __init__(self, parent=None):
        super().__init__("Hardware Tuning", parent)
        self.log_line.connect(self.append_log)
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea
            | Qt.DockWidgetArea.RightDockWidgetArea
            | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.status_label = QLabel("Idle")
        self.status_label.setStyleSheet(f"font-weight: 700; color: {design.BRAND_A};")
        layout.addWidget(self.status_label)

        self.summary_label = QLabel("No tuning run yet.")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Hardware tuning logs appear here.")
        layout.addWidget(self.log_view, stretch=1)

        self.setWidget(root)

    def set_status(self, text: str):
        self.status_label.setText(str(text or ""))

    def set_summary(self, text: str):
        self.summary_label.setText(str(text or ""))

    def append_log(self, text: str):
        self.log_view.appendPlainText(f"[{datetime.now():%H:%M:%S}] {text}")
