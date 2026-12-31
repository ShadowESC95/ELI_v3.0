"""ELI Labs — Simulation / IDE tab. Shared preamble (Qt binding, plot paths, physics tables) lives in
eli.gui.labs._common."""
from __future__ import annotations
from eli.gui.labs._common import *  # noqa: F401,F403

from eli.gui.code_editor import FileRow, PyCodeEditor
from eli.gui.widgets.background import start


class _SimIDETab(QWidget):
    _STARTERS = {
        "Blank": "",
        "Hello World": 'print("Hello, World!")\n',
        "Matplotlib plot": (
            "import matplotlib.pyplot as plt\n"
            "import numpy as np\n\n"
            "x = np.linspace(0, 2 * np.pi, 400)\n"
            "y = np.sin(x)\n\n"
            "fig, ax = plt.subplots()\n"
            "ax.plot(x, y, label='sin(x)')\n"
            "ax.set_title('Sine wave')\n"
            "ax.set_xlabel('x')\n"
            "ax.set_ylabel('y')\n"
            "ax.legend()\n"
            "plt.tight_layout()\n"
            f"plt.savefig({_labs_plot_literal('plot')}, dpi=120)\n"
            "plt.show()\n"
            f"print('Plot saved to {_LABS_PLOT_FILES['plot']}')\n"
        ),
        "Physics: Projectile": (
            "import numpy as np\n"
            "import matplotlib.pyplot as plt\n\n"
            "g = 9.80665  # m/s²\n"
            "v0 = 50      # m/s initial speed\n"
            "angles = [15, 30, 45, 60, 75]  # degrees\n\n"
            "fig, ax = plt.subplots(figsize=(9, 5))\n"
            "for theta in angles:\n"
            "    rad = np.radians(theta)\n"
            "    t_flight = 2 * v0 * np.sin(rad) / g\n"
            "    t = np.linspace(0, t_flight, 300)\n"
            "    x = v0 * np.cos(rad) * t\n"
            "    y = v0 * np.sin(rad) * t - 0.5 * g * t**2\n"
            "    ax.plot(x, y, label=f'{theta}°')\n"
            "ax.set_title('Projectile trajectories (v₀ = 50 m/s)')\n"
            "ax.set_xlabel('Range (m)')\n"
            "ax.set_ylabel('Height (m)')\n"
            "ax.legend()\n"
            "ax.grid(True, alpha=0.3)\n"
            "plt.tight_layout()\n"
            f"plt.savefig({_labs_plot_literal('projectile')}, dpi=120)\n"
            "plt.show()\n"
            'print("Done.")\n'
        ),
        "Physics: Wave superposition": (
            "import numpy as np\n"
            "import matplotlib.pyplot as plt\n\n"
            "x = np.linspace(0, 4 * np.pi, 1000)\n"
            "y1 = np.sin(x)\n"
            "y2 = 0.5 * np.sin(2 * x + np.pi / 3)\n"
            "y3 = 0.3 * np.sin(3 * x)\n"
            "total = y1 + y2 + y3\n\n"
            "fig, axes = plt.subplots(4, 1, figsize=(10, 8), sharex=True)\n"
            "for ax, y, lbl in zip(axes, [y1, y2, y3, total],\n"
            "                      ['y₁=sin(x)', 'y₂=0.5sin(2x+π/3)', 'y₃=0.3sin(3x)', 'Superposition']):\n"
            "    ax.plot(x, y, linewidth=1.5)\n"
            "    ax.set_ylabel(lbl, fontsize=8)\n"
            "    ax.grid(True, alpha=0.3)\n"
            "plt.suptitle('Wave Superposition')\n"
            "plt.tight_layout()\n"
            f"plt.savefig({_labs_plot_literal('waves')}, dpi=120)\n"
            "plt.show()\n"
        ),
    }

    def __init__(self, eli_callback=None, parent=None):
        super().__init__(parent)
        self._eli = eli_callback
        self._build_ui()
        try:
            from eli.runtime.state_providers import register as _reg_state
            _reg_state("sim_ide_code", self._get_code, self._set_code)
        except Exception:
            pass

    def _build_ui(self):
        layout = QVBoxLayout(self)

        tb = QHBoxLayout()
        self._editor = PyCodeEditor()
        self._file = FileRow(self._editor)
        self._file.opened.connect(lambda _: self._clear_plots())
        tb.addWidget(self._file, 1)

        starter_combo = QComboBox()
        starter_combo.addItems(list(self._STARTERS))
        starter_combo.currentTextChanged.connect(self._load_starter)
        tb.addWidget(QLabel("Starter:"))
        tb.addWidget(starter_combo)

        self._run_btn = QPushButton("▶ Run")
        self._run_btn.setStyleSheet("background:#2d7d46;color:white;font-weight:bold;padding:4px 12px;")
        self._run_btn.setToolTip("Runs code with full process privileges — no sandbox. Only run code you trust.")
        self._run_btn.clicked.connect(self._run_code)
        tb.addWidget(self._run_btn)

        if self._eli:
            fix_btn = QPushButton("ELI: Fix errors")
            fix_btn.clicked.connect(self._ask_eli_fix)
            tb.addWidget(fix_btn)
            explain_btn = QPushButton("ELI: Explain")
            explain_btn.clicked.connect(self._ask_eli_explain)
            tb.addWidget(explain_btn)

        layout.addLayout(tb)

        v_splitter = QSplitter(Qt.Orientation.Vertical)
        layout.addWidget(v_splitter)

        h_splitter = QSplitter(Qt.Orientation.Horizontal)

        editor_widget = QWidget()
        ev = QVBoxLayout(editor_widget)
        ev.setContentsMargins(0, 0, 0, 0)

        ev.addWidget(self._editor)
        h_splitter.addWidget(editor_widget)

        plot_panel = QWidget()
        pv = QVBoxLayout(plot_panel)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.addWidget(QLabel("Plot Output"))

        if _MPL:
            self._fig = Figure(figsize=(5, 4), tight_layout=True)
            self._canvas = FigureCanvas(self._fig)
            self._canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            pv.addWidget(self._canvas)
            refresh_plot_btn = QPushButton(f"Refresh plot from {_LABS_PLOT_FILES['plot']}")
            refresh_plot_btn.clicked.connect(self._refresh_plot)
            pv.addWidget(refresh_plot_btn)
        else:
            pv.addWidget(QLabel("(matplotlib not available — install to see inline plots)"))
            self._canvas = None

        h_splitter.addWidget(plot_panel)
        h_splitter.setSizes([600, 400])
        v_splitter.addWidget(h_splitter)

        console_group = QGroupBox("Console")
        cv = QVBoxLayout(console_group)
        self._console = QTextEdit()
        self._console.setReadOnly(True)
        self._console.setFont(QFont("Courier New", 9))
        self._console.setMaximumHeight(180)
        cv.addWidget(self._console)
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self._console.clear)
        cv.addWidget(clear_btn)
        v_splitter.addWidget(console_group)
        v_splitter.setSizes([500, 200])

        if self._eli:
            self._eli_panel = QTextEdit()
            self._eli_panel.setReadOnly(True)
            self._eli_panel.setMaximumHeight(160)
            self._eli_panel.setPlaceholderText("ELI responses will appear here…")
            layout.addWidget(QLabel("ELI:"))
            layout.addWidget(self._eli_panel)

    def _get_code(self) -> str:
        return self._editor.toPlainText()

    def _set_code(self, text: str):
        self._editor.setPlainText(text)
        self._clear_plots()

    def open_file(self, path: Path):
        self._file.load(path)

    def _clear_plots(self):
        if _MPL and getattr(self, "_canvas", None) and getattr(self, "_fig", None):
            try:
                self._fig.clear()
                self._canvas.draw()
            except Exception:
                pass
        try:
            from pathlib import Path as _P
            for _pf in _LABS_PLOT_FILES.values():
                _fp = _P(_pf)
                if _fp.exists():
                    _fp.unlink(missing_ok=True)
        except Exception:
            pass

    def _load_starter(self, name: str):
        code = self._STARTERS.get(name, "")
        if code and not self._get_code().strip():
            self._set_code(code)

    def _run_code(self):
        code = self._get_code()
        if not code.strip():
            return
        self._console.clear()
        self._console.append("Running…\n")
        self._run_btn.setEnabled(False)
        cwd = str(self._file.path.parent if self._file.path else Path.home())
        start(lambda: self._ran(code, cwd), self._on_run_done)

    @staticmethod
    def _ran(code: str, cwd: str):
        try:
            done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, cwd=cwd)
        except subprocess.TimeoutExpired:
            return "", "Timeout: execution exceeded 60 s"
        return done.stdout, done.stderr

    def _on_run_done(self, came):
        self._run_btn.setEnabled(True)
        stdout, stderr = ("", came["__error__"]) if isinstance(came, dict) else came
        if stdout:
            self._console.append(stdout)
        if stderr:
            self._console.append(f"\n[stderr]\n{stderr}")
        self._refresh_plot()

    def _refresh_plot(self):
        if not _MPL or not self._canvas:
            return
        for path_candidate in _LABS_PLOT_FILES.values():
            p = Path(path_candidate)
            if p.exists():
                try:
                    img = matplotlib.image.imread(str(p))
                    self._fig.clear()
                    ax = self._fig.add_subplot(111)
                    ax.imshow(img)
                    ax.axis("off")
                    self._canvas.draw()
                    return
                except Exception:
                    pass

    def _ask_eli_fix(self):
        code = self._get_code().strip()
        stderr = self._console.toPlainText().strip()
        if not self._eli:
            return
        if not code and not stderr:
            self._set_eli_panel("Write some code first, then click Fix.")
            return
        prompt = (f"Fix the following Python code. Errors:\n```\n{stderr[-500:]}\n```\n\n"
                  f"Code:\n```python\n{code[:3000]}\n```\n\nReturn only the corrected code.")
        self._run_eli(prompt)

    def _ask_eli_explain(self):
        code = self._get_code().strip()
        if not self._eli:
            return
        if not code:
            self._set_eli_panel("Write some code first, then click Explain.")
            return
        prompt = f"Explain what this Python code does, step by step:\n```python\n{code[:3000]}\n```"
        self._run_eli(prompt)

    def _run_eli(self, prompt: str):
        start(lambda: self._eli(prompt), self._set_eli_panel)

    def _set_eli_panel(self, text):
        if isinstance(text, dict) and "__error__" in text:
            text = f"[ELI error: {text['__error__']}]"
        if hasattr(self, "_eli_panel"):
            self._eli_panel.setPlainText(str(text))

