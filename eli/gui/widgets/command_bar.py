"""The bar over the message box that lists the commands waiting for the owner, with Run and Dismiss.

What waits, and what may be run, is eli.runtime.shell_followup's: the bar shows it and passes the owner's word on."""
from __future__ import annotations

from typing import Any, Dict, List

from eli.gui import design
from eli.gui.qt_compat import QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, Qt, pyqtSignal


class CommandBar(QFrame):
    run = pyqtSignal(str)             # what the owner says by pressing Run
    dismissed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.commands: List[Dict[str, Any]] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.PlainText)        # a command is shown as it is, never as markup
        self.text.setWordWrap(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.text, 1)
        self.run_btn = QPushButton("Run")
        self.run_btn.setStyleSheet(design.button("send"))
        self.run_btn.clicked.connect(self._run)
        row.addWidget(self.run_btn)
        self.dismiss_btn = QPushButton("Dismiss")
        self.dismiss_btn.setStyleSheet(design.button("plain"))
        self.dismiss_btn.clicked.connect(self._dismiss)
        row.addWidget(self.dismiss_btn)
        self.hide()

    def refresh(self) -> None:
        """Show the commands that wait now, or nothing."""
        from eli.runtime import shell_followup
        self.commands = shell_followup.on_the_desktop(shell_followup.waiting)
        self.text.setText("\n".join(c["command"] + (f"    ({c['why']})" if c.get("why") else "") for c in self.commands))
        self.setVisible(bool(self.commands))

    def _run(self) -> None:
        from eli.execution.shell_gate import CONFIRM
        shown = [c["command"] for c in self.commands]
        self.refresh()
        if not self.commands or [c["command"] for c in self.commands] != shown:
            return                       # they changed since the bar was drawn: it shows the new ones, to be read first
        serious = [c for c in self.commands if c.get("class") == CONFIRM]
        if serious and not self._confirmed(serious):
            return
        self.hide()
        self.run.emit("I confirm: run the commands" if serious else "run the commands")

    def _confirmed(self, commands: List[Dict[str, Any]]) -> bool:
        asked = "\n\n".join(f"{c['command']}\n{c['why']}" for c in commands)
        box = QMessageBox(QMessageBox.Icon.Warning, "Run this?", asked,
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, self)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def _dismiss(self) -> None:
        from eli.runtime import shell_followup
        shell_followup.on_the_desktop(shell_followup.dismiss)
        self.refresh()
        self.dismissed.emit()
