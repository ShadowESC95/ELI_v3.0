"""ELI Labs — LabsTab container (hosts every sub-tab). Shared preamble (Qt binding, plot paths,
physics tables) lives in eli.gui.labs._common."""
from __future__ import annotations
from eli.gui.labs._common import *  # noqa: F401,F403

from eli.gui.labs.notebook_tab import _NotebookTab
from eli.gui.labs.jupyter_tab import _JupyterTab
from eli.gui.labs.calculator_tab import _CalculatorTab
from eli.gui.labs.physics_tab import _PhysicsTab
from eli.gui.labs.file_chat_tab import _FileChatTab
from eli.gui.labs.workspaces_tab import _WorkspacesTab
from eli.gui.labs.sim_ide_tab import _SimIDETab


class LabsTab(QWidget):
    """Tools to work with: a notebook, sums, physics, a file to ask about, workspaces, a Python bench and training."""

    def __init__(self, parent_window=None):
        super().__init__(parent_window)
        self._parent = parent_window
        self._build_ui()

    def _eli_ask(self, prompt: str) -> str:
        """What a Labs tool asks the model (eli/gui/main_window ChromeIoMixin._labs_generate). It
        took the window's chat entry first, which ran each internal prompt, file contents and
        test output included, through the router as if the user had typed it."""
        generate = getattr(self._parent, "_labs_generate", None)
        if not callable(generate):
            return "(ELI not connected)"
        return generate(prompt) or ""

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        hdr = QLabel("⚗️  Labs")
        hdr.setStyleSheet(
            "font-size:13px;font-weight:bold;padding:4px 8px;"
            "background:#0a1019;color:#e0e6f0;"
        )
        layout.addWidget(hdr)

        self._inner_tabs = QTabWidget()
        self._inner_tabs.setTabPosition(QTabWidget.TabPosition.North)
        layout.addWidget(self._inner_tabs)

        self._notebook_tab = _NotebookTab()
        self._inner_tabs.addTab(self._notebook_tab, "📓 Notebook")

        self._jupyter_tab = _JupyterTab()
        self._inner_tabs.addTab(self._jupyter_tab, "📓 Jupyter")

        self._calc_tab = _CalculatorTab()
        self._inner_tabs.addTab(self._calc_tab, "🧮 Calculator")

        self._physics_tab = _PhysicsTab()
        self._inner_tabs.addTab(self._physics_tab, "⚛️  Physics")

        self._file_chat_tab = _FileChatTab(eli_callback=self._eli_ask)
        self._inner_tabs.addTab(self._file_chat_tab, "📂 File Chat")

        self._workspaces_tab = _WorkspacesTab()
        self._inner_tabs.addTab(self._workspaces_tab, "🖥️  Workspaces")

        self._sim_ide_tab = _SimIDETab(eli_callback=self._eli_ask)
        self._inner_tabs.addTab(self._sim_ide_tab, "🔬 Sim / IDE")

        try:
            from eli.gui.tabs.training_tab import TrainingTab
            self._training_tab = TrainingTab(parent_window=self._parent)
            self._inner_tabs.addTab(self._training_tab, "🎓 Training")
        except Exception as _train_err:
            log.debug(f"[Labs] Training sub-tab unavailable: {_train_err}")
