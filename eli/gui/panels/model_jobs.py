"""The model each of ELI's jobs uses besides the conversation, a row for each, for the start-up window and Settings ▸ Models
alike: vision (a model with its projector) and the quick glance, image generation, speech to text and memory's embedder;
and what the model folders hold that no job uses, with why. What a file is comes from its own metadata
(model_load_diagnostics.model_kind), whatever it is called."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from eli.gui.widgets import background
from eli.gui.widgets.rows import Chooser, button, field, row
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


def size_of(path) -> str:
    """A model file's size, every part of it; empty when it is not there."""
    try:
        from eli.core.gguf_sizes import model_bytes
        from eli.core.mem_units import bytes_to_gib
        return f"{bytes_to_gib(model_bytes(path)):.2f} GB"
    except (ImportError, OSError, ValueError):
        return ""


class ModelJobs(QWidget):
    """`load(settings)` shows what is set, `chosen()` is what to save."""

    image_model_chosen = Signal(str)

    def __init__(self):
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        self._picks: Dict[str, Tuple[str, str]] = {"vision": ("", ""), "fast": ("", "")}
        self._stt = self._embedder = self._image = ""
        self.vision_combo, self.fast_combo, self.image_combo = Chooser(), Chooser(), Chooser()
        self.stt_combo, self.embedder_combo = Chooser(), Chooser()
        for combo, job in ((self.vision_combo, "vision"), (self.fast_combo, "fast")):
            combo.activated.connect(lambda _i, c=combo, j=job: self._picks.__setitem__(j, tuple(c.currentData() or ("", ""))))
        self.image_combo.activated.connect(lambda _i: self._image_chosen(str(self.image_combo.currentData() or "")))
        self.server_address = field(hint="http://127.0.0.1:8880")
        seeing = row("Seeing", "", self.vision_combo, button("Browse…", lambda: self._browse_vision("vision")))
        memory = row("Memory", "", self.embedder_combo)
        served = row("Your own speech server", "Optional: a program of yours that runs any other voice or speech recognition model and "
                     "takes OpenAI's speech calls. What ELI says or hears through it goes to that address and nowhere else.",
                     self.server_address, button("Find its models", self._find_speech_server))
        unused = row("Files no job uses", "")
        named = os.environ.get("ELI_WHISPER_MODEL", "").strip()
        self.vision_note, self.embedder_note = seeing.about, memory.about
        self.server_note, self.unused_note = served.about, unused.about
        self._unused = unused
        for one in (seeing,
                    row("A quick glance", "A smaller model that says at once what is on the screen.", self.fast_combo,
                        button("Browse…", lambda: self._browse_vision("fast"))),
                    row("Drawing", "Makes the pictures you ask for.", self.image_combo, button("Browse…", self._browse_image)),
                    row("Hearing", (f"ELI_WHISPER_MODEL in the environment names {named}, which is used instead. " if named else "")
                        + "Turns speech into text, from the next thing you say. Larger ones hear better and take longer.",
                        self.stt_combo), memory, served, unused):
            column.addWidget(one)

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
        for combo, auto, job in ((self.vision_combo, "Automatic: the largest here", "vision"),
                                 (self.fast_combo, "Automatic: the smallest here", "fast")):
            pick = self._picks[job]
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(auto, ("", ""))
            for base, proj, _bytes in pairs:
                combo.addItem(f"{Path(base).name} + {Path(proj).name}  ({size_of(base)})", (str(base), str(proj)))
            index = 0
            if pick[0]:
                index = next((i for i in range(combo.count()) if (combo.itemData(i) or ("", ""))[0] == pick[0]), -1)
                if index < 0:
                    combo.addItem(Path(pick[0]).name + (f" + {Path(pick[1]).name}" if pick[1] else "  (no projector)"),
                                  pick)
                    index = combo.count() - 1
            combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self._say(self.vision_note, "Describes pictures and what is on the screen." if pairs else
                  "None here yet. Choose one under Download; a file of your own needs its projector (mmproj) beside it.")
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
            self._say(self.vision_note, f"No projector (mmproj) beside {Path(path).name}: seeing needs one to run.")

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
        self.image_combo.addItem("None: simple drawings", "")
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
        self.stt_combo.addItem("Automatic", "")
        for m in models:
            self.stt_combo.addItem(m["name"] if m.get("on_disk") else f"{m['name']} (not downloaded)",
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
        self._say(self.server_note, "Looking…")
        background.start(speech_server.look, self._speech_server_found)

    def _speech_server_found(self, found: Dict[str, List[str]]) -> None:
        voices, hears = found.get("voices") or [], found.get("hears") or []
        self._say(self.server_note, found.get("__error__") or
            speech_server.last_error() or "No address." if not (voices or hears) else
            f"{len(voices)} voice(s), offered with ELI's own; {len(hears)} speech recognition model(s), offered under Hearing.")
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
        self.embedder_combo.addItem(f"Automatic: {Path(in_use).name or 'none found'}", "")
        for path in found:
            self.embedder_combo.addItem(f"{path.name}  ({size_of(path)})", str(path))
        if current and self.embedder_combo.findData(current) < 0:
            self.embedder_combo.addItem(Path(current).name, current)
        index = self.embedder_combo.findData(current) if current else 0
        self.embedder_combo.setCurrentIndex(index if index >= 0 else 0)
        self.embedder_combo.blockSignals(False)
        env = os.environ.get("ELI_EMBED_MODEL_PATH", "").strip()
        self._say(self.embedder_note, (f"ELI_EMBED_MODEL_PATH in the environment names {Path(env).name}, which is used instead. "
                                       if env else "")
                  + "Finds what you told ELI before. Another one is used from the next start, when memory's index is made again.")

    def _refresh_unused(self, kinds: Dict[str, List[Path]], paired: set) -> None:
        from eli.cognition.model_load_diagnostics import KINDS
        lines = []
        for kind, why in _NO_JOB.items():
            for path in kinds.get(kind, []):
                if kind == "projector" and str(path.resolve()) in paired:
                    continue
                lines.append(f"{path.name}: {KINDS[kind].split(':')[0].split(', not a')[0]}; {why}.")
        self._say(self.unused_note, "\n".join(lines))
        self._unused.setVisible(bool(lines))

    @staticmethod
    def _say(about: Any, text: str) -> None:
        about.setText(text)
        about.setVisible(bool(text))


__all__ = ["ModelJobs"]
