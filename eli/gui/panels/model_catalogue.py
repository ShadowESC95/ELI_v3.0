"""Every model in ELI's catalogue for each of its jobs, found and downloaded in one place: the conversation, vision,
memory's embedder and speech to text. The start-up window and Settings ▸ Models show it. The chat, vision and embedder
models are eli.core.model_download's, by the hardware tiers (this computer's first), each with its size, licence and where
it would run here; the speech models are every one faster-whisper knows. One too big for this computer is shown, not
offered."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QProgressBar, QVBoxLayout, QWidget

from eli.gui import design
from eli.gui.widgets import background
from eli.gui.widgets.rows import Choice, Rows, button, heading, row
from eli.utils.log import get_logger

log = get_logger(__name__)

KINDS = {"chat": "Conversation", "vision": "Seeing", "embedder": "Memory", "speech": "Hearing"}


def _speech_options() -> List[Dict[str, Any]]:
    """The speech models as the list takes them, the one ELI hears with now recommended."""
    from eli.core.mem_units import bytes_to_gib
    from eli.perception import local_whisper_stt as stt
    from eli.runtime.model_licences import MODELS
    now = stt._model_settings()[0]
    licence = MODELS["faster-whisper"].licence
    return [{"recommended": m["name"] == now, "here": bool(m["on_disk"]),
             "size": f"{bytes_to_gib(m['mb'] * 2 ** 20):.1f} GiB" if m["on_disk"] else "",
             "entry": {"key": m["name"], "name": m["name"], "licence": licence}} for m in stt.available_models()]


def offers() -> Dict[str, List[Dict[str, Any]]]:
    """What each job can have, by kind: model_download's options, each with whether it is on this computer."""
    from eli.core.model_download import embedder_options, machine, on_disk, options
    mach = machine()
    out = {"chat": options(mach), "vision": options(mach, "vision"), "embedder": embedder_options()}
    for offered in out.values():
        for o in offered:
            o["here"] = on_disk(o["entry"]) is not None
    return {**out, "speech": _speech_options()}


def download(kind: str, key: str, progress: Optional[Callable[[int, int], None]] = None) -> Dict[str, Any]:
    """One model of `kind` fetched: {"ok", "name", "path", "error"}. A speech model becomes the one ELI hears with;
    an embedder or a vision model the one it uses (model_download.download_model saves that); a chat model is chosen
    where models are loaded."""
    if kind == "speech":
        from eli.perception.local_whisper_stt import download_speech_model
        return download_speech_model(key)
    from eli.core.model_download import download_model, get_entry
    entry = get_entry(key)
    if not entry:
        return {"ok": False, "name": key, "error": f"{key} is not in the catalogue"}
    res = dict(download_model(entry, progress_cb=progress))
    res.setdefault("name", entry.get("name") or key)
    if res.get("ok") and res.get("path") and not Path(str(res["path"])).is_file():
        res.update(ok=False, error=f"{res['path']} is not on disk after the download: check the free space and "
                                   "any virus scanner, then download again (it resumes)")
    return res


class ModelCatalogue(QWidget):
    """The jobs, a search, and a row for each model with its Download or Use button; one is fetched at a time and the
    others wait their turn. `downloaded(result)` is sent when one ends well ({"kind", "name", "path", ...}), for the
    window holding this to list it. What there is, is read when it is first shown, beside the window."""

    downloaded = Signal(dict)

    def __init__(self):
        super().__init__()
        self._offers: Optional[Dict[str, List[Dict[str, Any]]]] = None
        self._waiting: List[Tuple[str, str]] = []
        self._bar: Optional[QProgressBar] = None
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        top = QHBoxLayout()
        self.kind = Choice([(name, kind) for kind, name in KINDS.items()])
        self.kind.currentIndexChanged.connect(self._list)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._list)
        top.addWidget(self.kind)
        top.addWidget(self.search, 1)
        column.addLayout(top)
        self.rows = Rows("Reading this computer…")
        column.addWidget(self.rows, 1)
        self.status = QLabel("A download is the only time ELI goes online for a model. It resumes where it stopped.")
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color: {design.MUTED};")
        column.addWidget(self.status)
        self.rows.show_rows([])

    def showEvent(self, event):
        super().showEvent(event)
        if self._offers is None:
            self._offers = {}
            background.start(offers, self._read)

    def _read(self, found: Dict[str, Any]) -> None:
        why = found.pop("__error__", "")
        self._offers = found
        self.rows.empty = (f"The list of models could not be read ({why}). A .gguf file can still be chosen with Browse."
                           if why else "No model by that name.")
        self._list()

    def _list(self, *_: Any) -> None:
        from eli.core.model_download import tier_label
        kind, wanted, made, tier = self.kind.currentData(), self.search.text().strip().lower(), [], None
        for o in (self._offers or {}).get(kind, []):
            name = str(o["entry"].get("name") or o["entry"].get("key"))
            if not all(word in f"{name} {o['entry'].get('key')}".lower() for word in wanted.split()):
                continue
            if o.get("tier") and o["tier"] != tier:
                made.append(heading("For this computer" if tier is None and not wanted else f"For {tier_label(o['tier'])}"))
                tier = o["tier"]
            made.append(self._row(kind, name, o))
        self.rows.show_rows(made)

    def _row(self, kind: str, name: str, o: Dict[str, Any]) -> QWidget:
        from eli.core.model_download import ROLES, _fmt_size_gib
        entry, key = o["entry"], str(o["entry"].get("key"))
        about = [ROLES.get(o.get("role", ""), ""), o["size"] if "size" in o else _fmt_size_gib(entry.get("size_gb")),
                 o.get("words") or "", str(entry.get("licence") or "")]
        detail = ", ".join(x for x in about if x) + (f"\n{entry['note']}" if entry.get("note") else "")
        badge, colour = ("Recommended", design.GOOD) if o["recommended"] else ("", design.BRAND_A)
        if (kind, key) in self._waiting:
            control: QWidget = QLabel("Waiting…")
            if self._waiting[0] == (kind, key):
                control = self._bar = QProgressBar()
                control.setRange(0, 0)
                control.setFixedWidth(control.fontMetrics().averageCharWidth() * 24)
        elif o.get("here"):
            control = button("Use", lambda: self.start(kind, key), tip="It is on this computer.")
        else:
            control = button("Download", lambda: self.start(kind, key), "send" if o["recommended"] else "plain")
        if o.get("placement") == "too_big":
            badge, colour = "Too big for this computer", design.WARN
            control.setEnabled(False)
        return row(name, detail, control, badge=badge, colour=colour)

    def start(self, kind: str, key: str) -> None:
        if (kind, key) in self._waiting:
            return
        self._waiting.append((kind, key))
        if len(self._waiting) == 1:
            self._next()
        self._list()

    def _next(self) -> None:
        kind, key = self._waiting[0]

        def fetch(tell: Callable[[Any], None]) -> Dict[str, Any]:
            return download(kind, key, lambda done, total: tell(1000 * done // total) if total else None)
        background.start(fetch, self._ended, self._so_far)

    def _so_far(self, thousandths: int) -> None:
        if self._bar is not None:
            self._bar.setRange(0, 1000)
            self._bar.setValue(int(min(1000, thousandths)))

    def _ended(self, res: Dict[str, Any]) -> None:
        kind, key = self._waiting.pop(0)
        self._bar, name = None, res.get("name") or key
        if res.get("ok"):
            size = res.get("size_gib_actual")
            self.status.setText(f"{name} is {'in use' if kind != 'chat' else 'ready to load'}"
                                + (f" ({size:.2f} GiB, in {Path(str(res['path'])).parent})" if size and res.get("path") else "") + ".")
            for o in (self._offers or {}).get(kind, []):
                o["here"] = o["here"] or str(o["entry"].get("key")) == key
            self.downloaded.emit({**res, "kind": kind})
        else:
            self.status.setText(f"{name}: {res.get('error') or res.get('__error__') or 'the download did not finish'}")
        if self._waiting:
            self._next()
        self._list()
