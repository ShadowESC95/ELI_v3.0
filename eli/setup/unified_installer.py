"""One-click GUI installer — backend terminal work with OS-style progress and ELI wit."""
from __future__ import annotations

import os
import sys
import time
from typing import Dict, List, Optional

from eli.gui.branding import APP_NAME
from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QVBoxLayout,
)

from eli.setup.install_backend import (
    InstallProgress,
    install_script_path,
    run_install_streaming,
)
from eli.setup.install_messages import messages_for_phase, phase_label
from eli.setup.platform_profile import (
    InstallProfile,
    get_platform_info,
)
from eli.setup.status import (
    has_chat_model,
    has_venv,
    project_root,
    stage_checks,
    venv_python,
)
from eli.setup.terminal_installer import core_install_complete, launch, launch_module, pending_stages, run_stages
from eli.utils.log import get_logger

log = get_logger(__name__)

_WIZARD_QSS = """
QDialog { background: #16181d; }
QWidget { color: #cdd6e4; font-size: 13px; }
QLabel#title { font-size: 20px; font-weight: 700; color: #88c0d0; }
QLabel#stageDone { color: #a3be8c; }
QLabel#stageTodo { color: #ebcb8b; }
QPushButton {
    background: #262a32; color: #e5e9f0; border: 1px solid #363b47;
    border-radius: 8px; padding: 8px 18px; font-weight: 600;
}
QPushButton:hover { background: #2f343d; }
QPushButton#primary { background: #5e81ac; color: #eceff4; border: none; }
QPushButton#primary:hover { background: #6a8fbd; }
QProgressBar {
    background: #21242b; border: 1px solid #333844; border-radius: 7px; height: 14px;
}
QProgressBar::chunk { background: #5e81ac; border-radius: 6px; }
"""


class _SetupWorker(QThread):
    log = Signal(str)
    stage_done = Signal(str)
    finished_all = Signal(bool, str)

    def __init__(self, stages: List[str]):
        super().__init__()
        self._stages = stages

    def run(self) -> None:
        try:
            self.finished_all.emit(*run_stages(self._stages, said=self.log.emit, done=self.stage_done.emit))
        except Exception as exc:
            self.finished_all.emit(False, str(exc))


class _FadeMessageLabel(QLabel):
    """Rolling installer copy with opacity cross-fade."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWordWrap(True)
        self.setMinimumHeight(72)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(
            "color:#d8dee9;font-size:15px;font-weight:500;line-height:1.45;padding:12px 8px;"
        )
        self._pool: List[str] = []
        self._idx = 0
        self._opacity = 1.0
        self._effect = None
        if QGraphicsOpacityEffect is not None:
            self._effect = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(self._effect)
        self._timer = QTimer(self)
        self._timer.setInterval(4500)
        self._timer.timeout.connect(self._rotate)
        self._fade = QTimer(self)
        self._fade.setInterval(40)
        self._fade_step = -0.08
        self._fade.timeout.connect(self._tick_fade)

    def set_phase(self, phase: str) -> None:
        self._pool = messages_for_phase(phase)
        self._idx = 0
        self._show_current()

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._fade.stop()
        if self._effect:
            self._effect.setOpacity(1.0)

    def _show_current(self) -> None:
        if not self._pool:
            return
        self.setText(f"“{self._pool[self._idx % len(self._pool)]}”")
        if self._effect:
            self._effect.setOpacity(1.0)

    def _rotate(self) -> None:
        if len(self._pool) <= 1:
            return
        self._fade_step = -0.10
        self._fade.start()

    def _tick_fade(self) -> None:
        if self._effect is None:
            self._idx += 1
            self._show_current()
            self._fade.stop()
            return
        self._opacity += self._fade_step
        self._effect.setOpacity(max(0.0, min(1.0, self._opacity)))
        if self._opacity <= 0.0:
            self._idx += 1
            self._show_current()
            self._fade_step = 0.10
            self._opacity = 0.0
        elif self._opacity >= 1.0:
            self._fade.stop()
            self._opacity = 1.0
            self._effect.setOpacity(1.0)


class _InstallShellWorker(QThread):
    line = Signal(str)
    progress = Signal(object)
    finished_install = Signal(int, str)

    def run(self) -> None:
        root = project_root()
        try:
            code, log_path = run_install_streaming(
                root=root,
                on_line=lambda ln: self.line.emit(ln),
                on_progress=lambda p: self.progress.emit(p),
            )
            self.finished_install.emit(code, log_path)
        except Exception as exc:
            self.line.emit(f"[ERROR] {exc}")
            self.finished_install.emit(1, str(exc))


class UnifiedInstallWizard(QDialog):
    """Full one-click installer: install.sh backend + asset stages + launch."""

    def __init__(self, parent=None, *, launch_after: bool = True):
        super().__init__(parent)
        self._launch_after = launch_after
        self._root = project_root()
        self._platform = get_platform_info()
        self._headless_only = self._platform.profile == InstallProfile.ANDROID_HEADLESS
        self._started = time.monotonic()
        self._step_labels: Dict[str, QLabel] = {}
        self._install_worker: Optional[_InstallShellWorker] = None
        self._setup_worker: Optional[_SetupWorker] = None
        self._phase = "welcome"
        self._post_base = 85
        self._post_total = 1
        self._post_done = 0
        self._install_succeeded = False

        self.setWindowTitle("ELI Setup")
        self.setMinimumSize(720, 520)
        self.setStyleSheet(_WIZARD_QSS + """
            QLabel#subtitle { color: #aab3c5; font-size: 12px; }
            QLabel#statusBar { color: #81a1c1; font-size: 11px; }
            QLabel#timeLabel { color: #6f8098; font-size: 11px; }
            QFrame#divider { background: #2a2e38; max-height: 1px; }
        """)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(10)

        title = QLabel(f"{APP_NAME} — Setup")
        title.setObjectName("title")
        layout.addWidget(title)

        if self._headless_only:
            sub_text = (
                "Android / Termux — headless runtime only. No desktop GUI, no CUDA, "
                "no global screen control. CPU inference with a small model."
            )
        elif self._platform.profile == InstallProfile.WINDOWS_WOA:
            sub_text = (
                "Windows on ARM (Snapdragon) — unified installer. Adreno GPU uses "
                "shared memory; Vulkan offload is experimental on WoA."
            )
        else:
            sub_text = (
                "One-click install for every platform. Backend work runs here — "
                "no terminal juggling, no silent failures."
            )
        sub = QLabel(sub_text)
        sub.setObjectName("subtitle")
        sub.setWordWrap(True)
        layout.addWidget(sub)

        self._fade_msg = _FadeMessageLabel()
        layout.addWidget(self._fade_msg)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setFormat("%p% — %v / 100")
        layout.addWidget(self._progress)

        row = QHBoxLayout()
        self._status = QLabel("Preparing…")
        self._status.setObjectName("statusBar")
        self._status.setWordWrap(True)
        row.addWidget(self._status, stretch=1)
        self._elapsed = QLabel("Elapsed: 0:00")
        self._elapsed.setObjectName("timeLabel")
        row.addWidget(self._elapsed)
        layout.addLayout(row)

        div = QFrame()
        div.setObjectName("divider")
        div.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(div)

        for sid, label, done in stage_checks():
            row_lbl = QLabel(f"{'✓' if done else '○'}  {label}")
            row_lbl.setObjectName("stageDone" if done else "stageTodo")
            self._step_labels[sid] = row_lbl
            layout.addWidget(row_lbl)

        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(4000)
        self._log.setPlaceholderText("Install output appears here and in the terminal…")
        self._log.setStyleSheet(
            "color:#9aa5b5;font-size:10px;background:#12151c;border:1px solid #2a2e38;"
        )
        self._log.setMinimumHeight(140)
        layout.addWidget(self._log)

        btn_row = QHBoxLayout()
        self._launch_btn = QPushButton(
            "Run headless CLI" if self._headless_only else "Launch ELI"
        )
        self._launch_btn.setObjectName("primary")
        self._launch_btn.setEnabled(False)
        self._retry_btn = QPushButton("Retry install")
        self._retry_btn.setVisible(False)
        self._close_btn = QPushButton("Close")
        btn_row.addWidget(self._launch_btn)
        btn_row.addWidget(self._retry_btn)
        btn_row.addStretch()
        btn_row.addWidget(self._close_btn)
        layout.addLayout(btn_row)

        self._launch_btn.clicked.connect(self._launch_eli)
        self._retry_btn.clicked.connect(self._start_full_install)
        self._close_btn.clicked.connect(self.reject)

        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick_clock)

    def _tick_clock(self) -> None:
        secs = int(time.monotonic() - self._started)
        self._elapsed.setText(f"Elapsed: {secs // 60}:{secs % 60:02d}")

    def _refresh_steps(self) -> None:
        for sid, label, done in stage_checks():
            lbl = self._step_labels.get(sid)
            if lbl:
                lbl.setText(f"{'✓' if done else '○'}  {label}")
                lbl.setObjectName("stageDone" if done else "stageTodo")
                lbl.style().unpolish(lbl)
                lbl.style().polish(lbl)
        self._launch_btn.setEnabled(has_venv() and has_chat_model())

    def _set_phase(self, phase: str, pct: int, message: str = "") -> None:
        self._phase = phase
        self._progress.setValue(max(0, min(100, int(pct))))
        label = phase_label(phase)
        detail = message.strip() if message else label
        self._status.setText(f"{label}: {detail}")
        self._fade_msg.set_phase(phase)

    def run_auto(self) -> None:
        try:
            install_script_path(self._root)
        except FileNotFoundError as exc:
            QMessageBox.critical(self, "Installer missing", str(exc))
            self.reject()
            return

        self._started = time.monotonic()
        self._clock.start()
        self._fade_msg.set_phase("welcome")
        self._fade_msg.start()
        hw_msg = self._platform.label
        try:
            from eli.setup.hardware_policy import (
                apply_cpu_only_env,
                detect_accelerators,
                summarize_for_ui,
            )
            inv = detect_accelerators()
            apply_cpu_only_env(inv)
            hw_msg = f"{self._platform.label} — {summarize_for_ui(inv)}"
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        self._set_phase("welcome", 2, hw_msg)

        if has_venv() and core_install_complete(self._root):
            self._set_phase("core_install", 40, "Core install present — checking remaining stages")
            self._run_post_install_stages()
        else:
            self._start_full_install()

    def _start_full_install(self) -> None:
        self._retry_btn.setVisible(False)
        self._launch_btn.setEnabled(False)
        self._set_phase("core_install", 5, "Starting core installation…")
        self._install_worker = _InstallShellWorker()
        self._install_worker.line.connect(self._on_install_line)
        self._install_worker.progress.connect(self._on_install_progress)
        self._install_worker.finished_install.connect(self._on_install_finished)
        self._install_worker.start()

    def _on_install_line(self, line: str) -> None:
        clean = line.rstrip()
        if clean and sys.stdout.isatty():
            print(clean, flush=True)
        if clean:
            self._log.appendPlainText(clean)
            sb = self._log.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _on_install_progress(self, prog: InstallProgress) -> None:
        pct = prog.percent if prog.percent > 0 else self._progress.value()
        if prog.phase:
            self._set_phase(prog.phase, pct, prog.message or phase_label(prog.phase))
        elif prog.message:
            self._status.setText(prog.message)

    def _on_install_finished(self, code: int, log_path: str) -> None:
        self._refresh_steps()
        if code != 0:
            self._fade_msg.stop()
            self._retry_btn.setVisible(True)
            self._status.setText(f"Install failed (exit {code}). Log: {log_path}")
            QMessageBox.critical(
                self,
                "Install failed",
                f"Core installation did not complete.\n\nLog saved to:\n{log_path}\n\n"
                "Fix the reported error and click Retry install.",
            )
            return
        if not has_venv():
            self._fade_msg.stop()
            self._retry_btn.setVisible(True)
            QMessageBox.critical(
                self,
                "Environment missing",
                "Install reported success but .venv is missing.\n\n"
                f"See log: {log_path}",
            )
            return
        self._set_phase("assets_setup", 82, "Core install complete — finishing assets")
        self._run_post_install_stages()

    def _run_post_install_stages(self) -> None:
        stages = pending_stages()
        if not stages:
            self._on_all_finished(True, "Everything already set up.")
            return
        base_pct = 85
        self._setup_worker = _SetupWorker(stages)
        self._setup_worker.log.connect(
            lambda msg: self._status.setText(msg)
        )
        self._setup_worker.stage_done.connect(self._on_post_stage_done)
        self._setup_worker.finished_all.connect(self._on_all_finished)
        self._post_base = base_pct
        self._post_total = len(stages)
        self._post_done = 0
        self._setup_worker.start()

    def _on_post_stage_done(self, sid: str) -> None:
        self._post_done += 1
        pct = self._post_base + int(14 * self._post_done / max(1, self._post_total))
        self._set_phase(sid, pct, f"Completed: {sid.replace('_', ' ')}")
        self._refresh_steps()

    def _on_all_finished(self, ok: bool, message: str) -> None:
        self._clock.stop()
        self._fade_msg.stop()
        self._refresh_steps()
        if ok:
            self._install_succeeded = True
            self._set_phase("finish", 100, message)
            self._launch_btn.setEnabled(has_venv() and has_chat_model())
            if self._launch_after and has_chat_model():
                self._launch_eli()
        else:
            self._retry_btn.setVisible(True)
            self._status.setText(message)
            QMessageBox.warning(self, "Setup incomplete", message)

    def _launch_eli(self) -> None:
        if not venv_python().exists():
            QMessageBox.warning(self, "Not ready", "Python environment missing.")
            return
        launch(launch_module())
        self.accept()


def run_unified_installer(*, launch_after: bool = False) -> int:
    os.environ["ELI_SETUP_WIZARD"] = "1"
    QApplication.instance() or QApplication(sys.argv)
    dlg = UnifiedInstallWizard(launch_after=launch_after)
    dlg.run_auto()
    dlg.exec()
    root = project_root()
    ok = dlg._install_succeeded or core_install_complete(root)
    return 0 if ok else 1
