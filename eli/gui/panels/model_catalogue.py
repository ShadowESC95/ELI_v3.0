"""Every model in ELI's catalogue for each of its jobs, chosen and downloaded in one place: the conversation, vision,
memory's embedder and speech to text. The packaged app's first launch, the first-boot wizard, the start-up window and
Settings ▸ Models all show it. The chat, vision and embedder models are eli.core.model_download's, by the hardware
tiers (this computer's first) and their roles, each with its size, licence and where it would run here; the speech
models are every one faster-whisper knows. One too big for this computer is shown, not offered; the recommended one,
or the speech model set, is chosen in each tab."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from eli.gui.panels._qt import *  # noqa: F401,F403
from eli.utils.log import get_logger

log = get_logger(__name__)

KINDS = {"chat": "Chat model", "vision": "Vision (images and the screen)", "embedder": "Memory (embedder)",
         "speech": "Speech to text"}
_COLUMNS = ["Model", "Size", "Licence", "On this computer"]


def _speech_options() -> list:
    """The speech models as the tabs take them: every one faster-whisper knows, the one set recommended."""
    from eli.core.mem_units import bytes_to_gib
    from eli.perception import local_whisper_stt as stt
    from eli.runtime.model_licences import MODELS
    now = stt._model_settings()[0]
    licence = MODELS["faster-whisper"].licence
    return [{"role": "", "recommended": m["name"] == now, "placement": "",
             "size": f"{bytes_to_gib(m['mb'] * 2 ** 20):.1f} GiB" if m["on_disk"] else "",
             "words": "on this computer" if m["on_disk"] else "downloaded when chosen",
             "entry": {"key": m["name"], "name": m["name"], "licence": licence}}
            for m in stt.available_models()]


def _tree(offered: list, none_label: str = ""):
    from eli.core.model_download import ROLES, _fmt_size_gib, tier_label
    tree = QTreeWidget()
    tree.setHeaderLabels(_COLUMNS)
    tree.setRootIsDecorated(False)
    chosen, groups = None, {}
    if none_label:
        chosen = QTreeWidgetItem(tree, [none_label, "", "", ""])
        chosen.setData(0, Qt.ItemDataRole.UserRole, "")
    for o in offered:
        e, tier = o["entry"], o.get("tier", "")
        parent = tree
        if tier:
            parent = groups.get(tier)
            if parent is None:
                parent = groups[tier] = QTreeWidgetItem(tree, [f"For {tier_label(tier)}"])
                parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                parent.setFirstColumnSpanned(True)
                parent.setExpanded(True)
        role = ROLES.get(o["role"], o["role"])
        label = (f"{role}: " if role else "") + str(e.get("name") or e.get("key"))
        size = o["size"] if "size" in o else _fmt_size_gib(e.get("size_gb"))
        item = QTreeWidgetItem(parent, [label + ("  (recommended)" if o["recommended"] else ""), size,
                                        str(e.get("licence") or ""), o.get("words") or ""])
        item.setData(0, Qt.ItemDataRole.UserRole, e.get("key"))
        item.setToolTip(0, str(e.get("note") or ""))
        if o.get("placement") == "too_big":
            item.setFlags(Qt.ItemFlag.NoItemFlags)
        if o["recommended"]:
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            chosen = item
    for col in range(len(_COLUMNS)):
        tree.resizeColumnToContents(col)
    if chosen is not None:
        tree.setCurrentItem(chosen)
    return tree


def catalogue_tabs(mach: Optional[Dict[str, float]] = None) -> Tuple[Any, Dict[str, Any]]:
    """The tabs, one for each job, and their lists by kind (KINDS)."""
    from eli.core.model_download import embedder_options, machine, options
    mach = mach or machine()
    trees = {"chat": _tree(options(mach)), "vision": _tree(options(mach, "vision"), "No vision model"),
             "embedder": _tree(embedder_options()), "speech": _tree(_speech_options())}
    tabs = QTabWidget()
    for kind, tree in trees.items():
        tabs.addTab(tree, KINDS[kind])
    return tabs, trees


def chosen_key(tree) -> str:
    item = tree.currentItem()
    return str(item.data(0, Qt.ItemDataRole.UserRole) or "") if item is not None else ""


def chosen_keys(trees: Dict[str, Any]) -> Dict[str, str]:
    """What each tab has chosen, by kind; a tab with nothing chosen (No vision model) is left out."""
    return {kind: key for kind, key in ((k, chosen_key(t)) for k, t in trees.items()) if key}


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
        # never "downloaded" without the file on disk (a full disk or a virus scanner took it)
        res.update(ok=False, error=f"{res['path']} is not on disk after the download: check the free space and "
                                   "any virus scanner, then download again (it resumes)")
    return res


class _DownloadThread(QThread):
    progress = pyqtSignal(int)          # thousandths; Qt's int signals are 32-bit, a byte count overflows them
    finished_result = pyqtSignal(dict)

    def __init__(self, kind: str, key: str, parent=None):
        super().__init__(parent)
        self._kind, self._key = kind, key

    def run(self):
        def cb(done: int, total: int) -> None:
            if total > 0:
                self.progress.emit(int(min(1000, 1000 * done // total)))
        try:
            res = download(self._kind, self._key, cb)
        except Exception as exc:   # noqa: BLE001 - said in the panel, never ends the window
            log.warning("model download failed", exc_info=True)
            res = {"ok": False, "name": self._key, "error": str(exc)}
        self.finished_result.emit({**res, "kind": self._kind})


class ModelCatalogue(QWidget):
    """The tabs with a Download button for the model chosen in the tab shown, its progress and what came of it.
    `downloaded(result)` is sent when a download ends well ({"kind", "name", "path", ...}), for the window holding
    it to list the new model. The lists are read when it is first shown: they read the hardware and the speech
    library, and a window that holds it opens as fast as before."""

    downloaded = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        intro = QLabel("Choose a model in a tab and download it: every model says where it would run on this "
                       "computer, and the recommended one is chosen. A download is the only time ELI goes online "
                       "for it, and it resumes where it stopped.")
        intro.setWordWrap(True)
        box.addWidget(intro)
        self._intro, self._box = intro, box
        self.tabs, self.trees = None, {}
        row = QHBoxLayout()
        self.button = QPushButton("Download")
        self.button.clicked.connect(self.start)
        row.addWidget(self.button)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        row.addWidget(self.progress, stretch=1)
        box.addLayout(row)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        box.addWidget(self.status)
        self._thread: Optional[_DownloadThread] = None
        self._sync()

    def showEvent(self, event):
        if self.tabs is None:
            self._read_lists()
        super().showEvent(event)

    def _read_lists(self) -> None:
        try:
            self.tabs, self.trees = catalogue_tabs()
        except Exception as exc:   # noqa: BLE001 - the window still opens, and says why the list is missing
            log.warning("model catalogue unavailable", exc_info=True)
            self.tabs, self.trees = QTabWidget(), {}
            self._intro.setText(f"The model catalogue could not be read ({exc}); a .gguf can still be chosen by file.")
        self._box.insertWidget(1, self.tabs, stretch=1)
        self.tabs.currentChanged.connect(self._sync)
        for tree in self.trees.values():
            tree.currentItemChanged.connect(lambda *_: self._sync())
        self._sync()

    def _shown(self) -> Tuple[str, str]:
        if self.tabs is None:
            return "", ""
        kind = next((k for k, t in self.trees.items() if t is self.tabs.currentWidget()), "")
        return kind, chosen_key(self.trees[kind]) if kind else ""

    def _sync(self, *_):
        kind, key = self._shown()
        busy = self._thread is not None and self._thread.isRunning()
        self.button.setEnabled(bool(key) and not busy)
        self.button.setText(f"Download {key}" if key else "Download")

    def start(self) -> None:
        kind, key = self._shown()
        if not key or (self._thread is not None and self._thread.isRunning()):
            return
        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self.status.setText(f"Downloading {key} …")
        self._thread = _DownloadThread(kind, key, self)
        self._thread.progress.connect(self._on_progress)
        self._thread.finished_result.connect(self._on_done)
        self._thread.start()
        self._sync()

    def _on_progress(self, thousandths: int) -> None:
        self.progress.setRange(0, 1000)
        self.progress.setValue(thousandths)

    def _on_done(self, res: Dict[str, Any]) -> None:
        self.progress.setVisible(False)
        name = res.get("name") or ""
        if res.get("ok"):
            size = res.get("size_gib_actual")
            where = (f" ({size:.2f} GiB)" if isinstance(size, (int, float)) and size else "") + (
                f" in {res['path']}" if res.get("path") else "")
            self.status.setText(f"✓ {name} {'was already here' if res.get('already_present') else 'downloaded'}{where}.")
            self.downloaded.emit(res)
            if res.get("kind") == "speech":
                self._refresh_speech()
        else:
            self.status.setText(f"✗ {name}: {res.get('error') or 'the download did not finish'}")
        self._sync()

    def _refresh_speech(self) -> None:
        """The speech list again, so the model just fetched says it is on this computer."""
        old = self.trees.get("speech")
        if old is None:
            return
        index = self.tabs.indexOf(old)
        self.tabs.removeTab(index)
        old.deleteLater()
        tree = _tree(_speech_options())
        self.tabs.insertTab(index, tree, KINDS["speech"])
        self.tabs.setCurrentIndex(index)
        tree.currentItemChanged.connect(lambda *_: self._sync())
        self.trees["speech"] = tree
