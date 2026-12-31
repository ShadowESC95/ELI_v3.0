"""The engine for this computer's graphics card, as the window ELI starts with shows it: whether one is in use, and the button
that fetches, updates or switches it on."""
from __future__ import annotations

import sys
from typing import Any, Callable, Dict, List, Tuple

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from eli.core.gpu_pack_runtime import _import_gpu_pack_module as _import_eli_gpu_pack
from eli.gui.widgets import background
from eli.gui.widgets.rows import button, row
from eli.utils.log import get_logger

log = get_logger(__name__)


def _install(argv: List[str], tell: Callable[[str], None]) -> Tuple[int, str]:
    """The installer run with `argv`, its progress told as it goes: (0, "") or (0, what to do) when it worked, else its code
    and why."""
    gp = _import_eli_gpu_pack()
    code = int(gp.install(argv, tell) or 0)
    if code:
        return code, str(gp.last_failure() or "The download or its test did not finish.")
    if not gp.activate_gpu_pack_runtime(gp._eli_root() / "runtime" / "gpu", verify=True):
        return 0, "Installed. Restart ELI once: this session already started its engine without it."
    return 0, ""


def _gpu_pack_state() -> Dict[str, Any]:
    """What the row says: {"text", "verb" ("" for no button), "vulkan" (the kind this card takes), "works"}. The cheap
    gpu_pack_looks_installed() comes first: starting the pack to ask it takes up to 180 s."""
    from eli.core.hardware_profile import _llama_gpu_offload_available
    from eli.core.llama_cpu_compat import gpu_pack_blocked
    gp = _import_eli_gpu_pack()
    vulkan = gp.pack_backend_for() != "cuda"
    dest = gp._eli_root() / "runtime" / "gpu"
    old, blocked = gp.outdated_pack(dest), gpu_pack_blocked()
    here = gp.gpu_pack_looks_installed(dest) or gp.gpu_pack_operational(dest)
    works = bool(_llama_gpu_offload_available())
    if works:
        text, verb = "In use: ELI runs models on your graphics card.", "Reinstall" if here else ""
    elif blocked:
        text, verb = blocked, ""
    elif gp.pack_switched_off_by_cpu_choice():
        text, verb = "Installed, but switched off by an earlier \"Use CPU only\". Nothing needs downloading.", "Enable"
    elif old:
        text, verb = (f"Made for an earlier ELI (llama.cpp {old}); this one runs {gp.bundled_runtime_version()}, so the "
                      "graphics card is not used until it is updated."), "Update"
    elif (dest / "llama_cpp").is_dir():
        text, verb = "Installed, but it does not use the graphics card here.", "Install again"
    else:
        text, verb = "Not installed. ELI works without it, on the processor, and slower.", "Install"
    return {"text": text, "verb": verb, "vulkan": vulkan, "works": works and here}


def _install_question(label: str, *, reinstall: bool) -> str:
    """What the confirm dialog says. For a pack that already works, that it works, and why the
    GPU may still look unused: live, a working pack was downloaded again while another program
    held most of the card."""
    if not reinstall:
        return (f"Download and install the {label} GPU acceleration pack now?\n\n"
                "It is downloaded again only when an ELI update moves to a newer llama.cpp. "
                "ELI stays on CPU if verification fails.")
    text = (f"The {label} GPU pack is installed and was verified on this machine. Reinstalling "
            "downloads it again and does not change how much of the GPU ELI can use.")
    try:
        from eli.core.hardware_profile import describe_vram_holders, get_live_gpu_telemetry, vram_holders
        g = get_live_gpu_telemetry()
        held = describe_vram_holders(vram_holders(), total_mb=g.get("total_mb"))
        if g.get("free_mb") is not None and g.get("total_mb"):
            text += (f"\n\nRight now {int(g['free_mb'])} MB of this card's {int(g['total_mb'])} MB "
                     "is free" + (f"; other programs hold: {held}." if held else "."))
    except Exception:
        log.debug("VRAM reading for the reinstall question failed", exc_info=True)
    return text + "\n\nReinstall anyway?"


def _enable_switched_off_pack(parent) -> bool:
    """A verified pack kept off only by an earlier "Use CPU only" is switched on again, not downloaded again. True when
    handled."""
    try:
        gp = _import_eli_gpu_pack()
        if not gp.pack_switched_off_by_cpu_choice() or not gp.enable_installed_pack():
            return False
    except Exception:
        log.debug("gpu pack enable check failed", exc_info=True)
        return False
    QMessageBox.information(
        parent, "Graphics engine switched on",
        "The GPU pack is already installed and verified. An earlier \"Use CPU only\" "
        "choice was keeping it off, so nothing needs downloading.\n\n"
        "It's switched back on. Restart ELI once to load it.")
    return True


class GpuPackRow(QWidget):
    """`changed` is sent when an install has ended, well or not."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        self._busy = False
        self._state: Dict[str, Any] = {}
        self.button = button("Install", self.install)
        holder = QWidget()
        QHBoxLayout(holder).addWidget(self.button)
        self.row = row("Graphics engine", "Looking…", holder)
        self.button.hide()
        column.addWidget(self.row)
        self.setVisible(sys.platform != "darwin")   # a Mac's engine is inside the app

    def look(self) -> None:
        if sys.platform != "darwin" and not self._busy:
            background.start(_gpu_pack_state, self._show)

    def _show(self, state: Dict[str, Any]) -> None:
        if "__error__" in state:
            state = {"text": f"It could not be told whether one is installed ({state['__error__']}).", "verb": ""}
        self._state = state
        self.row.about.setText(self._state["text"])
        self.button.setText(self._state["verb"])
        self.button.setVisible(bool(self._state["verb"]))

    def install(self) -> None:
        if self._busy:
            return
        if _enable_switched_off_pack(self):
            self.look()
            return
        again, vulkan = bool(self._state.get("works")), bool(self._state.get("vulkan"))
        label = "Vulkan" if vulkan else "CUDA"
        yes = QMessageBox.StandardButton.Yes
        if QMessageBox.question(self, "Graphics engine", _install_question(label, reinstall=again)) != yes:
            return
        self._busy = True
        self.button.setEnabled(False)
        self.row.about.setText("Fetching the engine for your graphics card…")
        argv = (["--force"] if again else []) + (["--vulkan"] if vulkan else [])
        background.start(lambda tell: _install(argv, tell), self._ended, self.row.about.setText)

    def _ended(self, came: Any) -> None:
        code, said = came if isinstance(came, tuple) else (1, came["__error__"])
        self._busy = False
        self.button.setEnabled(True)
        if code == 0 and not said:
            from eli.core.runtime_settings import load_settings, update_settings
            if str((load_settings() or {}).get("compute_mode") or "auto") == "cpu":
                update_settings(compute_mode="auto")
        if said:
            self.row.about.setText(said if code == 0 else f"It could not be installed: {said} ELI runs on the processor.")
        else:
            self.look()
        self.changed.emit()
