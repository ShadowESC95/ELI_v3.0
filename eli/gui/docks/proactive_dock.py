"""
Proactive Dock GUI
Separate channel for proactive cognition.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDockWidget, QTextEdit, QVBoxLayout, QWidget



class ProactiveDock(QDockWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ELI Proactive")
        self.setAllowedAreas(
            Qt.DockWidgetArea.LeftDockWidgetArea |
            Qt.DockWidgetArea.RightDockWidgetArea
        )
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.tts_toggle = QCheckBox("Read aloud visible proactive messages")
        self.tts_toggle.setChecked(False)
        layout.addWidget(self.text)
        layout.addWidget(self.tts_toggle)
        self.setWidget(widget)

    def post_message(self, msg: str):
        self.text.append(msg)
