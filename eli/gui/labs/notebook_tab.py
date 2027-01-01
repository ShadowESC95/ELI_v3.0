"""ELI Labs — Notebook tab.
Shared preamble (Qt binding, plot paths, physics tables) lives in eli.gui.labs._common."""
from __future__ import annotations
from eli.gui.labs._common import *  # noqa: F401,F403


class _NotebookTab(QWidget):
    """The notes of each project (eli/memory/projects.py)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._projects: Dict[str, str] = {}
        self._current: Optional[str] = None
        self._load()
        self._build_ui()

    def _build_ui(self):
        layout = QHBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter)

        left = QWidget()
        lv = QVBoxLayout(left)
        lv.addWidget(QLabel("Projects"))
        self._project_list = QListWidget()
        self._project_list.currentTextChanged.connect(self._on_project_selected)
        lv.addWidget(self._project_list)
        btn_row = QHBoxLayout()
        new_btn = QPushButton("+ New")
        new_btn.clicked.connect(self._new_project)
        btn_row.addWidget(new_btn)
        del_btn = QPushButton("Delete")
        del_btn.clicked.connect(self._delete_project)
        btn_row.addWidget(del_btn)
        lv.addLayout(btn_row)
        splitter.addWidget(left)

        right = QWidget()
        rv = QVBoxLayout(right)
        self._note_title = QLabel("Select or create a project")
        self._note_title.setStyleSheet("font-weight:bold;font-size:14px;padding:4px;")
        rv.addWidget(self._note_title)
        self._note_editor = QTextEdit()
        self._note_editor.setPlaceholderText("Write your project notes here…")
        rv.addWidget(self._note_editor)
        save_btn = QPushButton("Save")
        save_btn.clicked.connect(self._save)
        rv.addWidget(save_btn)
        splitter.addWidget(right)
        splitter.setSizes([200, 600])

        self._refresh_list()

    def _refresh_list(self):
        self._project_list.clear()
        for name in sorted(self._projects):
            self._project_list.addItem(name)

    def _on_project_selected(self, name: str):
        self._save()
        self._load()
        self._current = None
        if name in self._projects:
            self._note_editor.setPlainText(self._projects[name])
            self._note_title.setText(name)
            self._current = name

    def _new_project(self):
        name, ok = QInputDialog.getText(self, "New Project", "Project name:")
        if ok and name.strip():
            from eli.memory import projects
            name = " ".join(name.split())
            self._save()
            projects.keep(name)
            self._load()
            self._refresh_list()
            items = self._project_list.findItems(name, Qt.MatchFlag.MatchExactly)
            if items:
                self._project_list.setCurrentItem(items[0])

    def _delete_project(self):
        item = self._project_list.currentItem()
        if not item:
            return
        name = item.text()
        reply = QMessageBox.question(self, "Delete", f"Delete project '{name}'?",
                                     QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            from eli.memory import projects
            self._current = None
            projects.drop(name)
            self._load()
            self._note_editor.clear()
            self._note_title.setText("Select or create a project")
            self._refresh_list()

    def _save(self):
        """Keep the open project's notes, when they were changed here."""
        if not self._current:
            return
        notes = self._note_editor.toPlainText()
        if notes == self._projects.get(self._current):
            return
        from eli.memory import projects
        try:
            projects.keep(self._current, notes=notes)
            self._projects[self._current] = notes
        except Exception as ex:
            QMessageBox.warning(self, "Notebook", f"The notes could not be saved: {ex}")
            log.warning("notes of %r not saved", self._current, exc_info=True)

    def hideEvent(self, event):
        self._save()
        super().hideEvent(event)

    def _load(self):
        from eli.memory import projects
        self._projects = {name: p["notes"] for name, p in projects.kept().items()}
