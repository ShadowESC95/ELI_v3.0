"""The model each of ELI's jobs uses besides the conversation, chosen in one place for the start-up window and the
Models page alike: vision (a model with its projector) and the quick glance, image generation, speech to text and
memory's embedder; and what the model folders hold that no job uses, with why. What a file is comes from its own
metadata (model_load_diagnostics.model_kind), whatever it is called."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from eli.gui.panels._qt import *  # noqa: F401,F403
from eli.integrations import speech_server
from eli.utils.log import get_logger

log = get_logger(__name__)

_NO_JOB = {
    "draft": "ELI decodes without a draft model",
    "video": "ELI makes no video",
    "speech": "ELI speaks with its own voices and hears with its speech-to-text models",
    "image": "image generation reads diffusers models, not GGUF image models",
    "vector": "memory's embedder reads text, and this has no tokenizer",
    "decision": "it scores options, it does not turn text into vectors for memory",
    "media": "no job of ELI's reads it",
    "projector": "no vision model beside it to pair it with",
}
_NOTE = "color:#8aa4c8;font-size:11px;"


def _size(path) -> str:
    try:
        from eli.core.gguf_sizes import model_bytes
        from eli.core.mem_units import bytes_to_gib
        return f"{bytes_to_gib(model_bytes(path)):.2f} GB"
    except (ImportError, OSError, ValueError):
        return ""


def _note(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(_NOTE)
    return label


class _Looking(QThread):
    found = Signal(dict)

    def run(self) -> None:
        self.found.emit(speech_server.look())


class ModelJobs(QWidget):
    """The choices, each in a section `card(layout, title)` makes and labelled by `label(text)`: the Models page passes
    its own cards, the start-up window its own. `load(settings)` shows what is set, `chosen()` is what to save."""

    image_model_chosen = Signal(str)

    def __init__(self, card: Callable[[Any, str], QFormLayout], label: Callable[[str], QWidget], parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        self._picks: Dict[str, Tuple[str, str]] = {"vision": ("", ""), "fast": ("", "")}
        self._stt = ""
        self._embedder = ""
        self._image = ""

        form = card(box, "VISION — DESCRIBING IMAGES AND THE SCREEN")
        self.vision_combo, self.fast_combo = QComboBox(), QComboBox()
        for combo, job in ((self.vision_combo, "vision"), (self.fast_combo, "fast")):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            combo.activated.connect(lambda _i, c=combo, j=job: self._picks.__setitem__(j, tuple(c.currentData() or ("", ""))))
        form.addRow(label("Model"), self.vision_combo)
        form.addRow(label("Quick glance"), self.fast_combo)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for text, job in (("Browse model…", "vision"), ("Browse quick-glance model…", "fast")):
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, j=job: self._browse_vision(j))
            buttons.addWidget(button)
        buttons.addStretch()
        form.addRow("", buttons)
        self.vision_note = _note()
        form.addRow("", self.vision_note)

        form = card(box, "IMAGE GENERATION")
        self.image_combo = QComboBox()
        self.image_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.image_combo.activated.connect(lambda _i: self._image_chosen(str(self.image_combo.currentData() or "")))
        form.addRow(label("Model"), self.image_combo)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_image)
        detect = QPushButton("Detect")
        detect.clicked.connect(lambda: self.refresh_images())
        buttons.addWidget(browse)
        buttons.addWidget(detect)
        buttons.addStretch()
        form.addRow("", buttons)

        form = card(box, "SPEECH TO TEXT")
        self.stt_combo = QComboBox()
        self.stt_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        form.addRow(label("Model"), self.stt_combo)
        form.addRow("", _note("Takes effect at the next transcription. A model not on this computer is fetched under "
                              "Download models ▸ Speech to text. ELI_WHISPER_MODEL in the environment overrides this."))

        form = card(box, "YOUR OWN SPEECH SERVER")
        self.server_address = QLineEdit()
        self.server_address.setPlaceholderText("http://127.0.0.1:8880")
        form.addRow(label("Address"), self.server_address)
        find = QPushButton("Find its models")
        find.clicked.connect(self._find_speech_server)
        buttons = QHBoxLayout()
        buttons.addWidget(find)
        buttons.addStretch()
        form.addRow("", buttons)
        self.server_note = _note("Optional: a program of yours that runs any other voice or speech recognition model and takes OpenAI's "
                                 "speech calls. Its voices join ELI's, its recognition models the list above. What it says or hears "
                                 "for ELI goes to that address and nowhere else.")
        form.addRow("", self.server_note)

        form = card(box, "MEMORY EMBEDDER")
        self.embedder_combo = QComboBox()
        self.embedder_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        form.addRow(label("Model"), self.embedder_combo)
        self.embedder_note = _note()
        form.addRow("", self.embedder_note)

        form = card(box, "IN THE MODEL FOLDERS, USED BY NO JOB")
        self.unused_note = _note()
        self.unused_note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("", self.unused_note)

    def load(self, settings: Dict[str, Any]) -> None:
        s = settings or {}
        self._picks = {"vision": (str(s.get("vision_model_path") or ""), str(s.get("vision_mmproj_path") or "")),
                       "fast": (str(s.get("vision_fast_model_path") or ""), str(s.get("vision_fast_mmproj_path") or ""))}
        self._stt = str(s.get("stt_model") or "")
        self.server_address.setText(str(s.get("speech_server") or ""))
        self._embedder = str(s.get("embedder_model_path") or "")
        self._image = str(s.get("image_model_path") or "")
        self.refresh()

    def chosen(self) -> Dict[str, str]:
        return {"vision_model_path": self._picks["vision"][0], "vision_mmproj_path": self._picks["vision"][1],
                "vision_fast_model_path": self._picks["fast"][0], "vision_fast_mmproj_path": self._picks["fast"][1],
                "stt_model": str(self.stt_combo.currentData() or ""),
                "speech_server": self.server_address.text().strip(),
                "embedder_model_path": str(self.embedder_combo.currentData() or ""),
                "image_model_path": self._image}

    def refresh(self) -> None:
        """Every list from the model folders as they are now, keeping what is chosen."""
        try:
            from eli.core.model_folders import models_by_kind
            kinds = models_by_kind()
        except Exception as ex:
            log.debug("[GUI] model folders not scanned by kind: %s", ex, exc_info=True)
            kinds = {}
        pairs = self._refresh_vision()
        self.refresh_images()
        self._refresh_stt()
        self._refresh_embedders(kinds.get("embedding", []))
        self._refresh_unused(kinds, {str(Path(p).resolve()) for _b, p, _s in pairs})

    def _refresh_vision(self) -> List[tuple]:
        try:
            from eli.perception.vision import discovered_pairs, rescan
            rescan()
            pairs = list(discovered_pairs())
        except Exception as ex:
            log.debug("[GUI] vision pair scan failed: %s", ex, exc_info=True)
            pairs = []
        for combo, auto, job in ((self.vision_combo, "Auto — the largest pair found", "vision"),
                                 (self.fast_combo, "Auto — the smallest pair found", "fast")):
            pick = self._picks[job]
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(auto, ("", ""))
            for base, proj, _bytes in pairs:
                combo.addItem(f"{Path(base).name} + {Path(proj).name}  ({_size(base)})", (str(base), str(proj)))
            index = 0
            if pick[0]:
                index = next((i for i in range(combo.count()) if (combo.itemData(i) or ("", ""))[0] == pick[0]), -1)
                if index < 0:
                    combo.addItem(Path(pick[0]).name + (f" + {Path(pick[1]).name}" if pick[1] else "  (no projector)"),
                                  pick)
                    index = combo.count() - 1
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.vision_note.setText(
            f"{len(pairs)} vision model(s) with a projector found in the model folders." if pairs else
            "No vision model with a projector found. A vision GGUF needs its projector (mmproj) beside it: put both "
            "in a model folder.")
        return pairs

    def _browse_vision(self, job: str) -> None:
        """A vision GGUF chosen by file; the projector found beside it comes with it, and its folder joins the model
        folders."""
        path, _ = QFileDialog.getOpenFileName(self, "Choose a vision model", "", "GGUF Files (*.gguf);;All Files (*)")
        if not path:
            return
        projector = ""
        try:
            from eli.perception.vision import _discover_vl_pairs
            projector = next((str(p) for b, p, _s in _discover_vl_pairs(Path(path).parent)
                              if Path(b).resolve() == Path(path).resolve()), "")
        except (ImportError, OSError, ValueError) as ex:
            log.debug("[GUI] projector lookup failed: %s", ex, exc_info=True)
        self._picks[job] = (path, projector)
        try:
            from eli.core.model_folders import remember_folder_of
            remember_folder_of(path)
        except (ImportError, OSError, ValueError) as ex:
            log.debug("[GUI] folder not remembered: %s", ex, exc_info=True)
        self.refresh()
        if not projector:
            self.vision_note.setText(f"No projector (mmproj) found beside {Path(path).name}; vision needs one to run.")

    def refresh_images(self, chosen: str = "") -> None:
        """The image models the image engine reads (diffusers checkpoints and folders), keeping `chosen` or the one set."""
        if chosen:
            self._image = chosen
        try:
            from eli.tools.image_engine import discover_local_image_models
            paths = [str(p) for p in discover_local_image_models()]
        except Exception as ex:
            log.debug("[GUI] image model scan failed: %s", ex, exc_info=True)
            paths = []
        self.image_combo.blockSignals(True)
        self.image_combo.clear()
        self.image_combo.addItem("— none (procedural rendering) —", "")
        for path in paths:
            self.image_combo.addItem(Path(path).name or path, path)
        if self._image and self.image_combo.findData(self._image) < 0:
            self.image_combo.addItem(Path(self._image).name or self._image, self._image)
        index = self.image_combo.findData(self._image) if self._image else 0
        self.image_combo.setCurrentIndex(index if index >= 0 else 0)
        self.image_combo.blockSignals(False)

    def _image_chosen(self, path: str) -> None:
        self._image = path
        self.image_model_chosen.emit(path)

    def _browse_image(self) -> None:
        start = self._image or ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose a diffusion model file", start,
                                              "Model Files (*.safetensors *.ckpt);;All Files (*)")
        path = path or QFileDialog.getExistingDirectory(self, "Choose a diffusion model folder", start)
        if not path:
            return
        try:
            from eli.core.model_folders import remember_folder_of
            remember_folder_of(path)
        except (ImportError, OSError, ValueError) as ex:
            log.debug("[GUI] folder not remembered: %s", ex, exc_info=True)
        self.refresh_images(path)
        self._image_chosen(path)

    def _refresh_stt(self) -> None:
        try:
            from eli.perception.local_whisper_stt import available_models
            models = available_models()
        except Exception as ex:
            log.debug("[GUI] speech model list failed: %s", ex, exc_info=True)
            models = []
        current = self.stt_combo.currentData() or self._stt
        self.stt_combo.blockSignals(True)
        self.stt_combo.clear()
        self.stt_combo.addItem("— ELI's default —", "")
        for m in models:
            self.stt_combo.addItem(f"{m['name']}   ({'on this computer' if m.get('on_disk') else 'not on this computer'})",
                                   m["name"])
        for name in speech_server.hearing_models():
            self.stt_combo.addItem(speech_server.label(name), name)
        if current and self.stt_combo.findData(current) < 0:
            self.stt_combo.addItem(speech_server.label(current) if current.startswith(speech_server.PREFIX) else current, current)
        index = self.stt_combo.findData(current) if current else -1
        self.stt_combo.setCurrentIndex(index if index >= 0 else 0)
        self.stt_combo.blockSignals(False)

    def _find_speech_server(self) -> None:
        """Save the address and list what answers there. It is asked on a thread of its own: another computer may be off."""
        from eli.core.runtime_settings import update_settings
        update_settings(speech_server=self.server_address.text().strip())
        self.server_note.setText("Looking…")
        self._looking = _Looking(self)
        self._looking.found.connect(self._speech_server_found)
        self._looking.start()

    def _speech_server_found(self, found: Dict[str, List[str]]) -> None:
        voices, hears = found.get("voices") or [], found.get("hears") or []
        self.server_note.setText(
            speech_server.last_error() or "No address." if not (voices or hears) else
            f"{len(voices)} voice(s), chosen under Voice ▸ TTS; {len(hears)} speech recognition model(s), chosen above.")
        self._refresh_stt()

    def _refresh_embedders(self, found: List[Path]) -> None:
        try:
            from eli.memory.vector_store import resolve_embedder_path
            in_use = resolve_embedder_path()
        except Exception as ex:
            log.debug("[GUI] embedder path unavailable: %s", ex, exc_info=True)
            in_use = ""
        current = str(self.embedder_combo.currentData() or "") or self._embedder
        self.embedder_combo.blockSignals(True)
        self.embedder_combo.clear()
        self.embedder_combo.addItem(f"— ELI's default ({Path(in_use).name or 'not found'}) —", "")
        for path in found:
            self.embedder_combo.addItem(f"{path.name}  ({_size(path)})", str(path))
        if current and self.embedder_combo.findData(current) < 0:
            self.embedder_combo.addItem(Path(current).name, current)
        index = self.embedder_combo.findData(current) if current else 0
        self.embedder_combo.setCurrentIndex(index if index >= 0 else 0)
        self.embedder_combo.blockSignals(False)
        env = os.environ.get("ELI_EMBED_MODEL_PATH", "").strip()
        self.embedder_note.setText(
            (f"ELI_EMBED_MODEL_PATH in the environment names {Path(env).name}, which is used instead. " if env else "")
            + "Another embedder takes effect at the next start: memory's index is rebuilt for it then, from the "
              "memory database.")

    def _refresh_unused(self, kinds: Dict[str, List[Path]], paired: set) -> None:
        from eli.cognition.model_load_diagnostics import KINDS
        lines = []
        for kind, why in _NO_JOB.items():
            for path in kinds.get(kind, []):
                if kind == "projector" and str(path.resolve()) in paired:
                    continue
                lines.append(f"{path.name}: {KINDS[kind].split(':')[0].split(', not a')[0]}; {why}.")
        self.unused_note.setText("\n".join(lines) or "Nothing: every model file found has a job.")


__all__ = ["ModelJobs"]
