"""What a model loads with on this machine, and where each part of it goes, measured before it loads.

llama.cpp can simulate a load (`no_alloc`, llama-cpp-python 0.3.35 and later): it builds the model and a
context the way a real load would and, without allocating anything, logs which device each layer and
each cache goes to and how large every compute buffer is. The planner asks it about the operator's
settings and, when they don't fit the memory each GPU has free now, about smaller ones in the order the
fit profile gives — Balanced: GPU layers, then batch, then context; Max GPU: context first; Max context:
layers to the processor first — and keeps the largest that fits every device.

Several GPUs: the layers are shared out so each card keeps the same share of what it can hold after its
own compute buffers and its headroom (tensor_split), rather than one card being filled to the brim while
the other has room.

When the simulation puts more on a card than the prediction from the measured costs did (a large
output head, its logits buffer), what that card took beyond the prediction is counted against it and the
layers are shared out again, before any batch, layer or context is given up.

Headroom: what each card is left with free beyond the load: the larger of llama.cpp's own compute-buffer
figure for it and what llama.cpp was measured taking there after a load of this model, as it worked
through the first prompts (its temporary buffers; `watch_headroom`, `note_headroom`). A measurement is
kept per card, model and configuration (layers on the card, batch, context), the latest replacing the
one before, and stands only for a load no larger than the one measured: a reading with one layer on a
card never stands for thirty. A value the operator sets (ELI_VRAM_RESERVE_MB) is used as given.
Flash attention is used wherever llama.cpp says this model and device support it.

A mixture-of-experts model that doesn't fit keeps the experts of its first layers in RAM: as few of them
as the GPUs need (moe_offload "auto"), or every layer's when the user chose "all". Under Max GPU with a
context nobody typed, experts on the GPUs come before context: the fewest experts in RAM the smallest
context ELI's prompt needs allows, then the largest context that keeps that few. A typed context is
kept, and the plan's notes say how many layers' experts it keeps in RAM. On the processor alone, the
context is the largest that fits the RAM budget by the same simulation.

Nothing is loaded while the user is choosing a model in the start-up window (`set_choice_pending`).

An older llama.cpp has no simulation: the same search runs on the file's own tensor sizes and the KV size
it records (eli/core/gguf_sizes.py) with the compute buffers estimated, and the plan says it is an
estimate.
"""
from __future__ import annotations

import contextlib
import ctypes
import math
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

MIB = 1024 * 1024
_TYPE_GPU, _TYPE_IGPU = 1, 2          # enum ggml_backend_dev_type
# Layer split only: a row split spreads every layer over the GPUs, which the log does not show per device.
_SPLIT_MODES = {"none": 0, "layer": 1}


# ── devices ──────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Device:
    index: int            # position in llama.cpp's device list for a model: its place in tensor_split
    name: str             # "CUDA0", "Vulkan1", "MTL0"
    description: str      # "NVIDIA GeForce RTX 2060 SUPER"
    free_mb: int
    total_mb: int
    integrated: bool


_libs_lock = threading.Lock()
_libs: Dict[str, Any] = {}


# The libggml functions the device list calls, and the CPU buffer type eli/core/moe_offload.py hands
# llama.cpp, as ggml-backend.h declares them: name -> (library, return type, argument types).
# llama-cpp-python binds none of them; tests/test_llama_runtime_pin.py holds these to the installed headers.
GGML_FUNCTIONS = {
    "ggml_backend_dev_count": ("ggml", ctypes.c_size_t, []),
    "ggml_backend_dev_get": ("ggml", ctypes.c_void_p, [ctypes.c_size_t]),
    "ggml_backend_dev_name": ("ggml-base", ctypes.c_char_p, [ctypes.c_void_p]),
    "ggml_backend_dev_description": ("ggml-base", ctypes.c_char_p, [ctypes.c_void_p]),
    "ggml_backend_dev_type": ("ggml-base", ctypes.c_int, [ctypes.c_void_p]),
    "ggml_backend_dev_memory": ("ggml-base", None, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                                                    ctypes.POINTER(ctypes.c_size_t)]),
    "ggml_backend_cpu_buffer_type": ("ggml-base", ctypes.c_void_p, []),
}


def _ggml():
    """GGML_FUNCTIONS, from the libggml and libggml-base llama.cpp itself uses (attributes by name).

    A packaged app and a wheel hold copies of each library under several file names (libggml.so,
    .so.1, .so.1.1.1), and libggml-base.so opened by name is another copy than the .so.1 libllama is
    linked with, with a device registry of its own. With its backends linked in that copy registered
    the same devices; with backends that are libraries of their own (the packaged apps for Linux and
    Windows) only libllama's registry has them loaded, and the copy saw no device at all. So the
    functions are taken through libllama, whose own dependencies dlsym searches; on Windows, where a
    DLL exports only its own functions, from ggml.dll and ggml-base.dll, which Windows loads once each
    by name."""
    import types
    from llama_cpp import llama_cpp as lc
    from llama_cpp import _ctypes_extensions as ext
    libdir = Path(lc.__file__).resolve().parent / "lib"
    key = str(libdir)
    with _libs_lock:
        if key in _libs:
            return _libs[key]
        by_name: Dict[str, Any] = {}
        found = {}
        for fn, (lib, restype, argtypes) in GGML_FUNCTIONS.items():
            try:
                func = lc._lib[fn]
            except AttributeError:
                if lib not in by_name:
                    by_name[lib] = ext.load_shared_library(lib, libdir)
                func = by_name[lib][fn]
            func.restype, func.argtypes = restype, argtypes
            found[fn] = func
        _libs[key] = types.SimpleNamespace(**found)
        return _libs[key]


def _runtime_ready() -> bool:
    """llama_cpp can be asked about devices: imported, after the GPU pack had its chance to load
    (importing it first would pin the bundled processor-only build)."""
    if "llama_cpp" not in sys.modules:
        try:
            from eli.core.gpu_pack_runtime import try_activate_gpu_pack
            try_activate_gpu_pack(verify=False)
        except Exception:
            log.debug("load_plan: GPU pack activation skipped", exc_info=True)
    try:
        import llama_cpp
    except Exception:
        log.debug("load_plan: llama_cpp not importable", exc_info=True)
        return False
    # a stand-in (tests mock the native library) is not llama.cpp: calling it with real pointers crashes
    from unittest.mock import Mock
    return not isinstance(llama_cpp, Mock) and not isinstance(getattr(llama_cpp, "llama_cpp", None), Mock)


def devices() -> List[Device]:
    """The GPUs llama.cpp loads a model onto, in its order, with what each has free now: the discrete
    ones, the integrated ones only when there is no discrete one (llama.cpp's own rule). [] when the
    runtime has no GPU backend or cannot be asked."""
    if not _runtime_ready():
        return []
    try:
        ggml = _ggml()
        found: List[Tuple[int, str, str, int, int]] = []
        for i in range(int(ggml.ggml_backend_dev_count())):
            dev = ggml.ggml_backend_dev_get(i)
            kind = int(ggml.ggml_backend_dev_type(dev))
            if kind not in (_TYPE_GPU, _TYPE_IGPU):
                continue
            free, total = ctypes.c_size_t(0), ctypes.c_size_t(0)
            ggml.ggml_backend_dev_memory(dev, ctypes.byref(free), ctypes.byref(total))
            found.append((kind, (ggml.ggml_backend_dev_name(dev) or b"").decode("utf-8", "replace"),
                          (ggml.ggml_backend_dev_description(dev) or b"").decode("utf-8", "replace"),
                          int(free.value // MIB), int(total.value // MIB)))
    except Exception:
        log.debug("load_plan: llama.cpp device list unavailable", exc_info=True)
        return []
    chosen = [f for f in found if f[0] == _TYPE_GPU] or [f for f in found if f[0] == _TYPE_IGPU]
    return [Device(i, name, desc, free, total, kind == _TYPE_IGPU)
            for i, (kind, name, desc, free, total) in enumerate(chosen)]


# ── the user choosing a model ───────────────────────────────────────────────────────────────────

_CHOOSING = threading.Event()


def set_choice_pending(pending: bool) -> None:
    """The start-up window opened (True) or closed (False). While the user chooses which model loads,
    no caller loads the saved one (gguf_inference.load_model): one launch loaded the saved model
    before the user had chosen, and the choice then waited for it."""
    (_CHOOSING.set if pending else _CHOOSING.clear)()


def choice_pending() -> bool:
    return _CHOOSING.is_set()


# ── request and plan ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Request:
    model_path: str
    n_ctx: int = 0                       # 0: auto for this model on this machine
    n_gpu_layers: Optional[int] = None   # None or -1: as many as fit; a number is a ceiling, never exceeded
    n_batch: int = 0                     # 0: the batch setting's default
    n_threads: int = 0                   # 0: the physical performance cores
    cache_type_k: str = ""
    cache_type_v: str = ""
    use_mmap: bool = True
    use_mlock: bool = False
    fit_priority: str = ""               # "": the setting (hardware_profile.fit_priority)
    tensor_split: str = ""               # "": shared out by measurement; else the operator's weights
    gpu_devices: str = ""                # "": every GPU; else the ones to use ("0,1")
    split_mode: str = ""                 # "" or "layer"; "none": the main GPU alone
    main_gpu: int = 0
    cpu_only: bool = False               # compute mode CPU: no GPU at all, not even for compute
    # planned as the cards will be once the model loaded now is closed, as a switch closes it first
    # (the start-up window's plan while another model is loaded)
    as_if_unloaded: bool = False
    batch_typed: bool = False            # the user set the batch (Settings, ELI_GGUF_N_BATCH): kept as set


def experts_in_ram_words(n: int, of: int = 0) -> str:
    """How many layers' experts stay in RAM, said against the model's own count of layers with experts:
    a looped model (Inkling 2 Mini: 24 layers stored, its middle 12 run three times, 48 in llama.cpp's
    count) was said to keep "the experts of the first 24 layers" in RAM, which read as half of 48 and
    was every one of them."""
    n, of = int(n or 0), int(of or 0)
    if of and n >= of:
        return "every layer's experts"
    return f"experts of {n} of {of} layers" if of else f"experts of the first {n} layers"


@dataclass
class Plan:
    model_path: str
    n_ctx: int
    n_gpu_layers: int                    # llama.cpp's count: blocks + 1 is every layer and the head
    n_batch: int
    n_threads: int
    cache_type_k: str
    cache_type_v: str
    flash_attn: bool
    split_mode: int
    main_gpu: int
    tensor_split: Optional[List[float]]
    experts_in_ram: Optional[int]        # leading layers whose expert tensors stay in RAM; None: none
    blocks: int
    devices: List[Device] = field(default_factory=list)
    use_mb: Dict[int, float] = field(default_factory=dict)    # planned use per device index
    host_mb: float = 0.0
    measured: bool = False
    use_mmap: bool = True
    use_mlock: bool = False
    cpu_only: bool = False
    notes: List[str] = field(default_factory=list)
    asked: Dict[str, int] = field(default_factory=dict)   # what the search started from
    cannot_open: bool = False            # llama.cpp cannot open the file: the first note says why
    cannot_fit: bool = False             # no placement fits the memory free now: the last note says why
    expert_layers: int = 0               # layers with experts in the file (0: not known)
    reads_from_disk: bool = False        # more of the model stays in RAM than is free: a note says so
    op_offload: Optional[bool] = None    # llama.cpp's own default when None; False: see plan()
    n_ubatch: Optional[int] = None       # the batch as one micro-batch (_fewer_expert_copies); else llama-cpp-python's

    @property
    def layers_on_gpu(self) -> int:
        """Transformer blocks on a GPU (the output head not counted)."""
        if self.n_gpu_layers < 0:                 # -1: every layer
            return self.blocks
        return max(0, min(self.blocks, self.n_gpu_layers - (1 if self.n_gpu_layers > self.blocks else 0)))

    def llama_kwargs(self) -> Dict[str, Any]:
        from eli.core.gguf_sizes import llama_cache_args
        kw: Dict[str, Any] = dict(
            model_path=self.model_path, n_ctx=int(self.n_ctx), n_gpu_layers=int(self.n_gpu_layers),
            n_batch=int(self.n_batch),           # llama-cpp-python sets the micro-batch to min(batch, its own)
            n_threads=int(self.n_threads), n_threads_batch=int(self.n_threads),
            use_mmap=bool(self.use_mmap), use_mlock=bool(self.use_mlock), verbose=False)
        kw.update(llama_cache_args(self.cache_type_k, self.cache_type_v))
        if self.n_ubatch:
            kw["n_ubatch"] = int(self.n_ubatch)
        if self.flash_attn:
            kw["flash_attn"] = True
        if self.cpu_only:
            # no device at all: llama.cpp otherwise still sends large batches to a GPU for compute
            kw.update(n_gpu_layers=0, split_mode=_SPLIT_MODES["none"], main_gpu=-1,
                      offload_kqv=False, op_offload=False)
            return kw
        kw["split_mode"] = int(self.split_mode)
        kw["main_gpu"] = int(self.main_gpu)
        if self.tensor_split:
            kw["tensor_split"] = [float(x) for x in self.tensor_split]
        if self.op_offload is not None:
            kw["op_offload"] = bool(self.op_offload)
        return kw

    def describe(self) -> str:
        """One line: what loads and where."""
        if self.cpu_only or self.n_gpu_layers <= 0 or not self.devices:
            where = "on the processor"
        else:
            parts = []
            for d in self.devices:
                if self.tensor_split and self.tensor_split[d.index] <= 0:
                    continue
                used = self.use_mb.get(d.index)
                parts.append(f"{d.name} {d.description}: uses {used:.0f} of {d.free_mb:.0f} MB free"
                             if used is not None else f"{d.name} {d.description}")
            where = (f"{self.layers_on_gpu}/{self.blocks} layers on GPU"
                     + (" + output" if self.n_gpu_layers > self.blocks else "")
                     + (f" ({'; '.join(parts)})" if parts else ""))
        experts = (f", {experts_in_ram_words(self.experts_in_ram, self.expert_layers)} in RAM"
                   if self.experts_in_ram else "")
        kv = self.cache_type_k or "f16"
        return (f"ctx={self.n_ctx} batch={self.n_batch} {where}{experts}, KV {kv}, "
                f"flash attention {'on' if self.flash_attn else 'off'}, "
                f"{'measured' if self.measured else 'estimated'}")




# ── headroom: what a card needs free after the load ─────────────────────────────────────────────

_headroom_lock = threading.Lock()
_watch: Dict[str, Any] = {}


def _headroom_file() -> Path:
    from eli.core.paths import data_dir
    return Path(data_dir()) / "runtime" / "gpu_headroom.json"


def _card(dev: Device) -> str:
    """A card's identity across runs and machines' device order: its name and size."""
    return f"{dev.description or dev.name}|{int(round(dev.total_mb))}"


def _headroom_table() -> Dict[str, Any]:
    import json
    try:
        return json.loads(_headroom_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def _config_key(layers: int, batch: int, ctx: int) -> str:
    return f"{int(layers)}/{int(batch)}/{int(ctx)}"


def measured_headroom(dev: Device, model_path: str = "", n_batch: int = 0, *, n_ctx: int = 0,
                      layers: int = 0) -> Optional[float]:
    """MiB llama.cpp took on this card after a load of this model at least as large as this one: as
    many layers on the card or more, a batch and a context as large or larger. Its working buffers
    grow with each, so a smaller load's reading never stands for a larger one (one taken with a
    single layer on the card had stood for thirty, and the context then failed to fit). None when
    no such load was measured; a reading of another model never stands for this one. With no model
    named: the most measured on this card after any load (hardware_profile.vram_reserve_mb, the
    machine as a whole)."""
    models = _headroom_table().get(_card(dev)) or {}
    if not model_path:
        every = [float(e.get("mb") or 0.0) for seen in models.values() if isinstance(seen, dict)
                 for e in ([seen] if "mb" in seen else seen.values()) if isinstance(e, dict)]
        return max(every) if every else None
    seen = models.get(Path(str(model_path)).name) or {}
    got = [float(e.get("mb") or 0.0) for e in seen.values()
           if isinstance(e, dict) and "layers" in e
           and int(e.get("layers") or 0) >= int(layers) and int(e.get("batch") or 0) >= int(n_batch)
           and int(e.get("ctx") or 0) >= int(n_ctx)]
    return max(got) if got else None


def headroom_mb(dev: Device, model_path: str, n_batch: int, compute_mb: float, *, n_ctx: int = 0,
                layers: int = 0) -> float:
    """What the plan leaves free on a card: the operator's own figure, else the larger of llama.cpp's
    compute-buffer figure for this card and load, what a comparable load was measured taking, and what
    a load took on this card beyond its plan while llama.cpp built it (watching_the_load)."""
    raw = (os.environ.get("ELI_VRAM_RESERVE_MB") or "").strip()
    if raw.isdigit() and int(raw) > 0:
        return float(raw)
    got = measured_headroom(dev, model_path, n_batch, n_ctx=n_ctx, layers=layers)
    return max(float(compute_mb), float(got or 0.0), taken_while_loading(dev))


# What a load takes on a card beyond its plan while llama.cpp builds it: its runtime's own memory and
# what it uploads through, given back after the first batch. The runtime's, not the model's: kept per card.
_WHILE_LOADING = "while loading"
_LOAD_SAMPLE_S = 0.05        # how often the cards are read while a load runs
_cards_loaded: set = set()   # cards a load in this process has used: a later load finds the runtime there


def taken_while_loading(dev: Device) -> float:
    """MiB a model's load last took on this card beyond its plan, on the card's first load in a process."""
    seen = (_headroom_table().get(_card(dev)) or {}).get(_WHILE_LOADING) or {}
    return float(seen.get("mb") or 0.0) if isinstance(seen, dict) else 0.0


@contextlib.contextmanager
def watching_the_load(plan: "Plan"):
    """Measure what each card gives up beyond the plan while `plan` loads, and keep it for the card:
    every later plan leaves it free (headroom_mb). A 27B planned with 481 MB spare on its first card
    took 403 MB more than planned there while it loaded, and with a little less free at the time it ran
    out of VRAM after seven minutes; the reading taken after a load never saw it, as the memory was back
    after the first batch. Kept from a card's first load in this process, and only from a load that
    finished."""
    cards = [d for d in (plan.devices or []) if float(plan.use_mb.get(d.index, 0.0) or 0.0) > 0
             and _card(d) not in _cards_loaded]
    if plan.cpu_only or int(plan.n_gpu_layers or 0) == 0 or not cards:
        yield
        return
    try:
        before = {d.index: float(d.free_mb) for d in devices()}
    except Exception:
        log.debug("[LOAD_PLAN] the cards could not be read before the load", exc_info=True)
        yield
        return
    lowest = dict(before)
    stop = threading.Event()

    def _read() -> None:
        try:
            for d in devices():
                if d.index in lowest:
                    lowest[d.index] = min(lowest[d.index], float(d.free_mb))
        except Exception:
            log.debug("[LOAD_PLAN] the cards could not be read during the load", exc_info=True)

    def _sample() -> None:
        while not stop.wait(_LOAD_SAMPLE_S):
            _read()

    watcher = threading.Thread(target=_sample, name="eli-load-watch", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        stop.set()
        watcher.join()
    import json
    with _headroom_lock:
        table = _headroom_table()
        for d in cards:
            if d.index in before and d.index in lowest:
                beyond = max(0.0, before[d.index] - lowest[d.index] - float(plan.use_mb.get(d.index, 0.0)))
                table.setdefault(_card(d), {})[_WHILE_LOADING] = {"mb": round(beyond, 1)}
                _cards_loaded.add(_card(d))
        try:
            from eli.core.secure_io import secure_write_text
            secure_write_text(_headroom_file(), json.dumps(table, indent=1))
        except Exception:
            log.debug("[LOAD_PLAN] what the load took was not recorded", exc_info=True)


def watch_headroom(plan: "Plan") -> None:
    """Start measuring a load: each card's free memory now, right after it."""
    with _headroom_lock:
        _watch.clear()
        if plan.cpu_only or plan.n_gpu_layers <= 0 or not plan.devices:
            return
        try:
            after = {d.index: d.free_mb for d in devices()}
        except Exception:
            log.debug("headroom watch could not read the cards", exc_info=True)
            return
        everything = plan.blocks + 1 if plan.n_gpu_layers < 0 else min(int(plan.n_gpu_layers), plan.blocks + 1)
        layers = {d.index: (int(plan.tensor_split[d.index]) if plan.tensor_split
                            and d.index < len(plan.tensor_split) else everything) for d in plan.devices}
        _watch.update(model=Path(plan.model_path).name, batch=int(plan.n_batch), ctx=int(plan.n_ctx), calls=0,
                      after_load=after, cards={d.index: d for d in plan.devices}, layers=layers, peak={})


def note_headroom() -> None:
    """After a generation call: what each card gave up since the load, the most over this load's first
    calls, kept for this card, model and configuration in place of what was kept for it before (a
    reading that only ever grew kept one odd load's figure for good). Read over the first calls after
    a load only, so memory another program takes later is not put down to ELI."""
    import json
    with _headroom_lock:
        if not _watch or _watch["calls"] >= len(_watch["cards"]) + 2:
            return
        _watch["calls"] += 1
        try:
            now = {d.index: d.free_mb for d in devices()}
        except Exception:
            return
        table = _headroom_table()
        changed = False
        for idx, dev in _watch["cards"].items():
            if idx not in now or idx not in _watch["after_load"]:
                continue
            grown = max(0.0, float(_watch["after_load"][idx]) - float(now[idx]), _watch["peak"].get(idx, 0.0))
            _watch["peak"][idx] = grown
            layers = int(_watch["layers"].get(idx, 0))
            models = table.setdefault(_card(dev), {})
            seen = models.get(_watch["model"])
            if not isinstance(seen, dict) or "mb" in seen:      # the old one-figure-per-model form
                seen = models[_watch["model"]] = {}
            key = _config_key(layers, _watch["batch"], _watch["ctx"])
            entry = {"mb": round(grown, 1), "layers": layers, "batch": _watch["batch"], "ctx": _watch["ctx"]}
            if seen.get(key) != entry:
                seen[key] = entry
                changed = True
        if changed:
            try:
                path = _headroom_file()
                # a temporary file of its own for each writer, then moved into place
                from eli.core.secure_io import secure_write_text
                secure_write_text(path, json.dumps(table, indent=1))
            except Exception:
                log.debug("headroom not recorded", exc_info=True)


# ── a headset on the cards: what its programs hold, kept free for them ──────────────────────────
#
# ELI VR and the runtime that drives the headset (Monado, WiVRn, SteamVR...) draw on the same card
# llama.cpp loads onto, and take more as they go: a room's textures, the desktop's layer, the
# compositor's swapchains. A plan made from what was free before they started left them nothing:
# the first reply then failed inside CUDA and took ELI with it. So what they hold on each card is
# measured while a body is in ELI's rooms, the most seen is kept, and a plan made while a body is
# here or on its way leaves that much free on the card. Nothing about their size is assumed: 0 is
# kept until they have been measured on this machine.

# Programs that draw a headset's view, and ELI VR itself. Named so what they hold can be told
# apart from a browser's or a game's; a name says nothing about size.
XR_PROGRAMS = ("monado", "wivrn", "vrcompositor", "vrserver", "vrmonitor", "vrstartup", "steamvr", "alvr",
               "wayvr", "envision", "godot", "eli_vr", "eli-vr", "eli vr", "elivr")

_xr_lock = threading.Lock()
_xr_sampled_at = 0.0


def _xr_file() -> Path:
    from eli.core.paths import data_dir
    return Path(data_dir()) / "runtime" / "gpu_xr.json"


def _xr_table() -> Dict[str, Any]:
    import json
    try:
        return json.loads(_xr_file().read_text(encoding="utf-8"))
    except Exception:
        return {}


def is_xr_program(name: str) -> bool:
    low = str(name or "").lower()
    return any(tag in low for tag in XR_PROGRAMS)


def _smi_cards() -> List[Dict[str, Any]]:
    from eli.core.hardware_profile import _nvidia_cards
    return _nvidia_cards() or []


def smi_index(dev: Device, cards: Optional[Sequence[Dict[str, Any]]] = None) -> Optional[int]:
    """Which nvidia-smi card a llama.cpp device is: the one with its name, by place among the cards
    like it (CUDA and nvidia-smi both number cards of one kind by bus). None for a card nvidia-smi
    does not list (another vendor)."""
    cards = _smi_cards() if cards is None else cards
    alike_smi = [int(c["index"]) for c in cards if str(c.get("name")) == dev.description]
    alike_dev = [d for d in devices() if d.description == dev.description] if alike_smi else []
    place = next((k for k, d in enumerate(alike_dev) if d.index == dev.index), None)
    if place is not None and place < len(alike_smi):
        return alike_smi[place]
    # an NVIDIA card whose name nvidia-smi spells differently: by position; another vendor's: none
    if not alike_smi and dev.name.upper().startswith("CUDA") and dev.index < len(cards):
        return int(dev.index)
    return None


def xr_footprint_now() -> Dict[int, float]:
    """MiB a headset's programs hold on each card now, by nvidia-smi index."""
    from eli.core.hardware_profile import vram_holders
    out: Dict[int, float] = {}
    for h in vram_holders():
        if not is_xr_program(h.get("name")):
            continue
        for index, mb in (h.get("gpus") or {}).items():
            out[int(index)] = out.get(int(index), 0.0) + float(mb or 0.0)
    return out


def body_wanted() -> bool:
    """Whether a headset is here or on its way: a body is in ELI's rooms (eli/world/embodiment.py),
    or ELI started a bundle that brings one (eli/bundles)."""
    try:
        from eli.world import embodiment
        if embodiment.present():
            return True
    except ImportError:
        log.debug("embodiment not asked", exc_info=True)
    try:
        from eli import bundles
        return bool(bundles.body_expected())
    except ImportError:
        return False


def note_xr_footprint(force: bool = False) -> Dict[str, float]:
    """Measure what a headset's programs hold on each card and keep the most seen on each, for the
    next plan. Sampled no more often than a scene stays fresh (embodiment.FRESH_SECONDS) unless
    forced. Returns the peaks kept, by card."""
    global _xr_sampled_at
    import json
    import time as _time
    with _xr_lock:
        try:
            from eli.world.embodiment import FRESH_SECONDS as interval
        except Exception:
            interval = 0.0
        now = _time.monotonic()
        if not force and now - _xr_sampled_at < interval:
            return {}
        _xr_sampled_at = now
        cards = _smi_cards()
        held = xr_footprint_now() if cards else {}
        if not held:
            return {}
        table = _xr_table()
        changed = False
        # kept by the card as the headroom table knows it, the llama.cpp device matched to its
        # nvidia-smi card (smi_index); a card llama.cpp cannot load onto is not planned for
        for dev in devices():
            index = smi_index(dev, cards)
            if index is None:
                continue
            mb = float(held.get(int(index), 0.0))
            key = _card(dev)
            if mb > float((table.get(key) or {}).get("mb") or 0.0):
                table[key] = {"mb": round(mb, 1), "when": _time.time()}
                changed = True
        if changed:
            try:
                path = _xr_file()
                # a temporary file of its own for each writer, then moved into place
                from eli.core.secure_io import secure_write_text
                secure_write_text(path, json.dumps(table, indent=1))
            except OSError:
                log.debug("the headset's footprint was not recorded", exc_info=True)
        return {k: float(v.get("mb") or 0.0) for k, v in table.items()}


def xr_reserve_mb(dev: Device) -> float:
    """MiB to leave free on this card for a headset's programs: the most they were measured holding
    on it, less what they hold now, while a body is here or on its way. 0 with no body, and 0 until
    they have been measured on this card."""
    if not body_wanted():
        return 0.0
    peak = float((_xr_table().get(_card(dev)) or {}).get("mb") or 0.0)
    if peak <= 0.0:
        return 0.0
    index = smi_index(dev, _smi_cards())
    if index is None:
        return 0.0
    return max(0.0, peak - float(xr_footprint_now().get(int(index), 0.0)))


# ── measuring a configuration ────────────────────────────────────────────────────────────────────

@dataclass
class Footprint:
    ok: bool
    error: str = ""
    unreadable: bool = False           # llama.cpp could not open the model at all: no setting helps
    per_device: Dict[str, float] = field(default_factory=dict)   # GPU name -> MiB
    host_weights_mb: float = 0.0       # weights left on the processor (file-mapped, experts in RAM)
    host_kv_mb: float = 0.0
    host_compute_mb: float = 0.0
    flash_attn: Optional[bool] = None
    layer_dev: Dict[int, str] = field(default_factory=dict)      # unit (block; `blocks` = head) -> device
    layer_kv_mb: Dict[int, float] = field(default_factory=dict)  # block -> KV MiB at this context
    compute: Dict[str, float] = field(default_factory=dict)      # buffer name -> MiB

    @property
    def host_mb(self) -> float:
        return self.host_weights_mb + self.host_kv_mb + self.host_compute_mb


_ASSIGN = re.compile(r"load_tensors: layer\s+(\d+) assigned to device (\S+?),")
_CACHE_DEV = re.compile(r"(?:llama_kv_cache|llama_memory_recurrent)[:,] layer\s+(\d+): dev = (\S+)")
_CACHE_SIZE = re.compile(r"(?:llama_kv_cache|llama_memory_recurrent): size =\s*([\d.]+) MiB \(\s*\d+ cells,\s*(\d+) layers")
_COMPUTE = re.compile(r"\s(\S+) compute buffer size =\s*([\d.]+) MiB")
_FA_RESOLVED = re.compile(r"Flash Attention (enabled|not supported)")
_FA_PARAM = re.compile(r"flash_attn\s*=\s*(\w+)")


def parse_footprint(lines: Sequence[str], weights, gpu_names: Sequence[str], *,
                    experts_in_ram: Optional[int] = None) -> Footprint:
    """What llama.cpp's log of a (simulated) load says each device holds, in MiB: its layers' weights
    (from the file's tensor table), their caches (each cache's size shared over its layers) and its
    compute buffers. Anything not on a GPU in `gpu_names` is host memory."""
    fp = Footprint(ok=True)
    pending: List[Tuple[int, str]] = []
    for line in "".join(str(x) for x in lines).splitlines():
        m = _ASSIGN.search(line)
        if m:
            fp.layer_dev[int(m.group(1))] = m.group(2)
            continue
        m = _CACHE_DEV.search(line)
        if m:
            pending.append((int(m.group(1)), m.group(2)))
            continue
        m = _CACHE_SIZE.search(line)
        if m:
            each = float(m.group(1)) / max(1, int(m.group(2)))
            for il, dev in pending:
                fp.layer_kv_mb[il] = fp.layer_kv_mb.get(il, 0.0) + each
                if dev in gpu_names:
                    fp.per_device[dev] = fp.per_device.get(dev, 0.0) + each
                else:
                    fp.host_kv_mb += each
            pending = []
            continue
        m = _COMPUTE.search(line)
        if m:
            name, mb = m.group(1), float(m.group(2))
            fp.compute[name] = fp.compute.get(name, 0.0) + mb
            if name in gpu_names:
                fp.per_device[name] = fp.per_device.get(name, 0.0) + mb
            else:
                fp.host_compute_mb += mb
            continue
        m = _FA_RESOLVED.search(line)
        if m:
            fp.flash_attn = m.group(1) == "enabled"
            continue
        m = _FA_PARAM.search(line)
        if m and fp.flash_attn is None and m.group(1) in ("enabled", "disabled"):
            fp.flash_attn = m.group(1) == "enabled"
    if weights is not None:
        for unit, dev in fp.layer_dev.items():
            on_gpu = dev in gpu_names
            mb = _unit_weight_mb(weights, unit, experts_in_ram if on_gpu else None)
            if on_gpu:
                fp.per_device[dev] = fp.per_device.get(dev, 0.0) + mb
                if experts_in_ram is not None and unit < min(experts_in_ram, weights.blocks):
                    fp.host_weights_mb += weights.expert_bytes[unit] / MIB
            else:
                fp.host_weights_mb += mb
    return fp


def _unit_weight_mb(weights, unit: int, experts_in_ram: Optional[int]) -> float:
    """Weights of one unit where it is assigned: a block (without its experts when they stay in RAM)
    or, at index `blocks`, the output head."""
    if unit >= weights.blocks:
        return weights.output_bytes / MIB
    experts = 0 if (experts_in_ram is not None and unit < experts_in_ram) else weights.expert_bytes[unit]
    return (weights.block_bytes[unit] + experts) / MIB


_simulate_lock = threading.Lock()


# How many simulations a search runs between progress lines in the log.
_SIMS_PER_NOTE = 10


class PlanningStopped(Exception):
    """The plan is given up between simulations: ELI is shutting down, or a newer choice is planned."""


_planning = threading.local()


@contextlib.contextmanager
def stop_when(superseded: Callable[[], bool]):
    """While this thread plans, stop at the next simulation once `superseded()` is true: the start-up
    window plans again 0.6 s after each change of its choices, and every earlier plan ran to its end,
    four or five at once on one llama.cpp, minutes of simulations for plans no one would see."""
    before = getattr(_planning, "superseded", None)
    _planning.superseded = superseded
    try:
        yield
    finally:
        _planning.superseded = before


def _stop_if_shutting_down() -> None:
    """Each simulation takes a second or more on a large model, and a search can run dozens: closed
    mid-plan, ELI went on simulating Inkling 2 Mini with its window gone, its process past the close
    and a stop signal. The search stops at the next simulation once shutdown is signalled, or once the
    plan it is for is superseded (stop_when)."""
    from eli.cognition.gguf_inference import is_shutting_down
    if is_shutting_down():
        raise PlanningStopped("ELI is shutting down")
    superseded = getattr(_planning, "superseded", None)
    if superseded is not None and superseded():
        raise PlanningStopped("a newer choice is being planned")


def simulation_supported() -> bool:
    """Whether this llama.cpp can simulate a load (llama_model_params.no_alloc; 0.3.35 has it)."""
    if not _runtime_ready():
        return False
    try:
        from llama_cpp import llama_cpp as lc
        return "no_alloc" in {f[0] for f in lc.llama_model_params._fields_}
    except Exception:
        return False


def simulate(model_path: str, *, n_ctx: int, n_batch: int, n_gpu_layers: int, split_mode: int,
             main_gpu: int, tensor_split: Optional[Sequence[float]], type_k: Optional[int],
             type_v: Optional[int], flash_attn: Optional[bool], experts_in_ram: Optional[int],
             weights, gpu_names: Sequence[str], op_offload: Optional[bool] = None,
             n_ubatch: Optional[int] = None) -> Footprint:
    """A load of these settings, simulated by llama.cpp: nothing is allocated. flash_attn None lets
    llama.cpp decide, as a real load asking for it would be told; op_offload None leaves llama.cpp's
    own default."""
    from llama_cpp import llama_cpp as lc
    from eli.cognition.model_load_diagnostics import capture_llama_log
    from eli.core import moe_offload
    mp = lc.llama_model_default_params()
    mp.n_gpu_layers = int(n_gpu_layers)
    mp.split_mode = int(split_mode)
    mp.main_gpu = int(main_gpu)
    keep = []
    if tensor_split:
        size = int(lc.llama_max_devices())
        vals = [float(v) for v in list(tensor_split)[:size]] + [0.0] * max(0, size - len(tensor_split))
        arr = (ctypes.c_float * size)(*vals)
        keep.append(arr)
        mp.tensor_split = arr
    mp.no_alloc = True
    if "load_mode" in {f[0] for f in type(mp)._fields_} and hasattr(lc, "LLAMA_LOAD_MODE_NONE"):
        mp.load_mode = lc.LLAMA_LOAD_MODE_NONE
    if experts_in_ram is not None:
        mp.tensor_buft_overrides = ctypes.cast(moe_offload.override_table(experts_in_ram), ctypes.c_void_p)
        moe_offload.apply_zero_copy(mp)
    cp = lc.llama_context_default_params()
    cp.n_ctx = int(n_ctx)
    cp.n_batch = int(n_batch)
    cp.n_ubatch = int(n_ubatch) if n_ubatch else int(min(n_batch, cp.n_ubatch))   # as the load will have it
    cp.n_seq_max = 1
    if op_offload is not None and "op_offload" in {f[0] for f in type(cp)._fields_}:
        cp.op_offload = bool(op_offload)
    cp.flash_attn_type = (lc.LLAMA_FLASH_ATTN_TYPE_AUTO if flash_attn is None
                          else lc.LLAMA_FLASH_ATTN_TYPE_ENABLED if flash_attn
                          else lc.LLAMA_FLASH_ATTN_TYPE_DISABLED)
    if type_k is not None:
        cp.type_k = int(type_k)
    if type_v is not None:
        cp.type_v = int(type_v)
    ok = False
    with _simulate_lock, capture_llama_log() as lines:
        model = lc.llama_model_load_from_file(str(model_path).encode("utf-8"), mp)
        if model:
            try:
                ctx = lc.llama_init_from_model(model, cp)
                ok = bool(ctx)
                if ctx:
                    lc.llama_free(ctx)
            finally:
                lc.llama_model_free(model)
    if not ok:
        err = next((ln.strip() for ln in reversed(lines) if "error" in ln.lower() or "fail" in ln.lower()),
                   "llama.cpp could not build this configuration")
        return Footprint(ok=False, error=err, unreadable=not model)
    return parse_footprint(lines, weights, gpu_names, experts_in_ram=experts_in_ram)


# ── shares ───────────────────────────────────────────────────────────────────────────────────────

def layer_devices(n_units: int, n_gpu_layers: int, counts: Sequence[int]) -> Dict[int, int]:
    """llama.cpp's assignment: the last `n_gpu_layers` units (blocks, then the head) go to the GPUs in
    device order, `counts[d]` of them to device d (tensor_split given as these counts)."""
    act = min(int(n_gpu_layers), n_units)
    out: Dict[int, int] = {}
    unit = n_units - act
    for d, c in enumerate(counts):
        for _ in range(int(c)):
            if unit < n_units:
                out[unit] = d
                unit += 1
    return out


def balanced_counts(unit_mb: Sequence[float], n_gpu_layers: int, room: Sequence[float],
                    usable: Sequence[bool]) -> Optional[List[int]]:
    """Units per device for the last `n_gpu_layers` units, in device order, so every device fills the
    same share of its room (MiB after its compute buffers and the reserve). None when they don't fit."""
    n_units = len(unit_mb)
    act = min(int(n_gpu_layers), n_units)
    if act <= 0:
        return [0] * len(room)
    costs = list(unit_mb[n_units - act:])
    devs = [d for d in range(len(room)) if usable[d] and room[d] > 0]

    def fill(share: float) -> Optional[List[int]]:
        counts = [0] * len(room)
        i = 0
        for d in devs:
            cap, used = room[d] * share, 0.0
            while i < act and used + costs[i] <= cap:
                used += costs[i]
                counts[d] += 1
                i += 1
        return counts if i >= act else None

    if not devs or fill(1.0) is None:
        return None
    lo, hi = 0.0, 1.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if fill(mid) is None:
            lo = mid
        else:
            hi = mid
    return fill(hi)


@dataclass
class _Costs:
    """Every unit's cost at one context, from one measurement (or the file): what predicts other layer
    counts and shares without simulating each."""
    weights_mb: List[float]            # per unit on a GPU (blocks, then the head)
    kv_mb: List[float]                 # per block at `ctx`
    ctx: int
    compute_mb: Dict[int, float]       # per device index
    host_compute_mb: float
    flash_attn: Optional[bool]
    kv: Tuple[str, str] = ("", "")
    batch: int = 0

    def unit_mb(self, ctx: int) -> List[float]:
        scale = float(ctx) / float(max(1, self.ctx))
        kv = [k * scale for k in self.kv_mb] + [0.0]
        return [w + k for w, k in zip(self.weights_mb, kv)]

    def with_experts(self, weights, experts_in_ram: Optional[int]) -> "_Costs":
        return replace(self, weights_mb=_unit_weights(weights, experts_in_ram))


def _unit_weights(weights, experts_in_ram: Optional[int]) -> List[float]:
    return [_unit_weight_mb(weights, u, experts_in_ram) for u in range(weights.blocks + 1)]


def _predict(costs: _Costs, ctx: int, n_gpu_layers: int, counts: Sequence[int]) -> Dict[int, float]:
    units = costs.unit_mb(ctx)
    use = {d: float(costs.compute_mb.get(d, 0.0)) for d in range(len(counts)) if counts[d] > 0}
    for unit, d in layer_devices(len(units), n_gpu_layers, counts).items():
        use[d] = use.get(d, 0.0) + units[unit]
    return use


# ── the planner ──────────────────────────────────────────────────────────────────────────────────

def _parse_list(raw: Any, kind=float) -> List[Any]:
    out = []
    for part in str(raw or "").replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                out.append(kind(part))
            except ValueError:
                return []
    return out


def _threads(requested: int) -> int:
    if int(requested or 0) > 0:
        return int(requested)
    from eli.core.hardware_profile import recommend_cpu_threads
    return int(recommend_cpu_threads())


class _Search:
    """The configurations tried for one plan, measured (or estimated) and remembered as they are."""

    def __init__(self, req: Request, devs: List[Device], weights, *, measure: bool):
        from eli.core.hardware_profile import cpu_ram_budget_mb, detect_hardware
        self.req = req
        self.devs = devs
        self.weights = weights
        self.measure = measure
        self.op_offload: Optional[bool] = None   # llama.cpp's default until plan() turns it off
        self.ubatch_is_batch = False             # each batch one micro-batch (_fewer_expert_copies)
        self.blocks = int(weights.blocks)
        self.units = self.blocks + 1
        # the layers whose experts can be kept in RAM: past them (a pass repeating a block) there are none,
        # and keeping "more" changes nothing but costs a simulation each
        self.expert_blocks = int(getattr(weights, "expert_slots", 0) or 0) or self.blocks
        self.names = [d.name for d in devs]
        chosen = set(_parse_list(req.gpu_devices, int)) if str(req.gpu_devices or "").strip() else None
        self.split_mode = _SPLIT_MODES.get(str(req.split_mode or "layer").strip().lower(), _SPLIT_MODES["layer"])
        self.main_gpu = max(0, min(len(devs) - 1, int(req.main_gpu or 0)))
        if self.split_mode == _SPLIT_MODES["none"]:
            chosen = {self.main_gpu}
        self.usable = [chosen is None or d.index in chosen for d in devs]
        self.free = [float(d.free_mb) for d in devs]
        self.xr = [xr_reserve_mb(d) for d in devs]          # kept free for a headset's programs
        self.fixed = _parse_list(req.tensor_split) if str(req.tensor_split or "").strip() else None
        self.free_ram_mb = float(detect_hardware().available_ram_gb) * 1024.0
        self.ram_mb = float(cpu_ram_budget_mb(self.free_ram_mb / 1024.0))
        self.notes: List[str] = []
        self.tried = 0
        self.started = time.monotonic()
        self.unreadable = ""
        self._costs: Dict[tuple, Optional[_Costs]] = {}
        self._verified: Dict[tuple, Optional[dict]] = {}
        # MiB each card took in a simulation beyond the prediction, per (ctx, batch, KV) measured
        self._extra: Dict[tuple, List[float]] = {}

    def _split_for(self, n_gpu_layers: int, room: Optional[List[float]] = None) -> List[int]:
        """A share: by the operator's weights, else by room (free memory before the first measurement)."""
        weights = list(self.fixed or room or self.free) + [0.0] * len(self.devs)
        weights = [w if self.usable[i] else 0.0 for i, w in enumerate(weights[:len(self.devs)])]
        act = min(n_gpu_layers, self.units)
        total = sum(weights) or 1.0
        raw = [act * w / total for w in weights]
        counts = [int(math.floor(x)) for x in raw]
        for d in sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)[:act - sum(counts)]:
            counts[d] += 1
        return counts

    def _sim(self, ctx, batch, layers, counts, kv, experts, flash) -> Footprint:
        from eli.core.gguf_sizes import _GGML_TYPE_ID, effective_cache_type
        _stop_if_shutting_down()
        self.tried += 1
        if self.tried % _SIMS_PER_NOTE == 0:
            # a long search is said as it goes, not only at its end: silent, it read as a hang
            log.info("[LOAD_PLAN] %d configurations simulated so far (%.0f s)", self.tried,
                     time.monotonic() - self.started)
        tk, tv = effective_cache_type(kv[0]), effective_cache_type(kv[1] or kv[0])
        return simulate(self.req.model_path, n_ctx=ctx, n_batch=batch, n_gpu_layers=layers,
                        split_mode=self.split_mode, main_gpu=self.main_gpu,
                        tensor_split=[float(c) for c in counts] if len(self.devs) > 1 else None,
                        type_k=_GGML_TYPE_ID[tk] if tk != "f16" else None,
                        type_v=_GGML_TYPE_ID[tv] if tv != "f16" else None,
                        flash_attn=flash, experts_in_ram=experts, weights=self.weights, gpu_names=self.names,
                        op_offload=self.op_offload, n_ubatch=batch if self.ubatch_is_batch else None)

    def costs(self, ctx: int, batch: int, kv: Tuple[str, str], experts: Optional[int]) -> Optional[_Costs]:
        """Every unit's cost at this context, batch and cache type. The caches do not depend on where the
        experts are; the compute buffers do, so they are measured as planned: with every expert on the
        cards, or with the experts in RAM. Measured once with them on the cards, Inkling 2 Mini at a
        30,000 context showed 7.1 GB of compute buffer on the first card, against 0.4 GB with them in RAM:
        that card got no layer, no expert went to a GPU and the batch was cut to 64. A placement with
        only some layers' experts in RAM is predicted from the in-RAM figure and confirmed by its own
        simulation, which counts what a card takes beyond it (`_extra`)."""
        in_ram = experts is not None
        key = (ctx, batch, kv, in_ram)
        if key not in self._costs:
            self._costs[key] = self._measure_costs(ctx, batch, kv, self.expert_blocks if in_ram else None) \
                if self.measure else self._estimate_costs(ctx, batch, kv)
        got = self._costs[key]
        return got.with_experts(self.weights, experts) if got is not None else None

    def _measure_costs(self, ctx, batch, kv, experts: Optional[int] = None) -> Optional[_Costs]:
        if self.unreadable:
            return None
        fp = self._sim(ctx, batch, self.units, self._split_for(self.units), kv, experts, None)
        if fp.unreadable:
            self.unreadable = fp.error
            return None
        if not fp.ok:
            self.notes.append(f"llama.cpp cannot build ctx={ctx} batch={batch} KV {kv[0] or 'f16'}: {fp.error}")
            return None
        return _Costs(_unit_weights(self.weights, None), [fp.layer_kv_mb.get(b, 0.0) for b in range(self.blocks)],
                      ctx, {d.index: fp.compute.get(d.name, 0.0) for d in self.devs}, fp.host_compute_mb,
                      fp.flash_attn, kv, batch)

    def _estimate_costs(self, ctx, batch, kv) -> _Costs:
        from eli.core import gguf_sizes
        from eli.core.hardware_profile import _CUDA_OVERHEAD_MB, _compute_graph_reserve_mb
        per_token = gguf_sizes.kv_bytes_per_layer(self.req.model_path, kv[0], kv[1]) or [0.0] * self.blocks
        compute = float(_compute_graph_reserve_mb(ctx, batch) + _CUDA_OVERHEAD_MB)
        return _Costs(_unit_weights(self.weights, None), [b * ctx / MIB for b in per_token], ctx,
                      {d.index: compute for d in self.devs}, 0.0, bool(kv[0]), kv, batch)

    def room(self, costs: _Costs, batch: int, ctx: int = 0, counts: Optional[Sequence[int]] = None) -> List[float]:
        """MiB each card can give this load: free now, less its headroom (headroom_mb, for the layers
        `counts` puts on it; not yet shared out, for any number of them) and what a headset's programs
        will yet take on it (xr_reserve_mb)."""
        return [max(0.0, self.free[d] - headroom_mb(dev, self.req.model_path, batch, costs.compute_mb.get(d, 0.0),
                                                    n_ctx=ctx or costs.ctx,
                                                    layers=int(counts[d]) if counts else 0)
                    - self.xr[d])
                for d, dev in enumerate(self.devs)]

    def counts_for(self, costs: _Costs, ctx: int, layers: int, batch: int) -> Optional[List[int]]:
        room = self.room(costs, batch, ctx)
        extra = self._extra.get((costs.ctx, costs.batch, costs.kv)) or [0.0] * len(self.devs)
        if self.fixed:
            counts = self._split_for(layers, room)
            use = _predict(costs, ctx, layers, counts)
            return counts if all(use[d] + extra[d] <= room[d] for d in use) else None
        room = [max(0.0, room[d] - costs.compute_mb.get(d, 0.0) - extra[d]) for d in range(len(self.devs))]
        return balanced_counts(costs.unit_mb(ctx), layers, room, self.usable)

    def fits(self, ctx: int, batch: int, layers: int, kv: Tuple[str, str], experts: Optional[int]) -> Optional[dict]:
        """This configuration with its best share, as llama.cpp builds it, when it fits every device.

        When the simulation puts more on a card than the prediction did, what the card took beyond it
        is counted against that card (`_extra`) and the layers are shared out again, once for each
        card at most, before the configuration is given up: a Phi-4 load cut its batch from 256 to 64
        for a card that was full while the other had 2.6 GB free."""
        key = (ctx, batch, layers, kv, experts)
        if key in self._verified:
            return self._verified[key]
        out = None
        costs = self.costs(ctx, batch, kv, experts)
        shared: set = set()
        for _ in range(len(self.devs) + 1):
            counts = self.counts_for(costs, ctx, layers, batch) if costs is not None else None
            if counts is None or tuple(counts) in shared:
                break
            shared.add(tuple(counts))
            if not self.measure:
                out = dict(ctx=ctx, batch=batch, layers=layers, kv=kv, experts=experts, counts=counts,
                           flash=bool(costs.flash_attn), use=_predict(costs, ctx, layers, counts), host=0.0)
                break
            fp = self._sim(ctx, batch, layers, counts, kv, experts, costs.flash_attn)
            use = {d.index: fp.per_device.get(d.name, 0.0) for d in self.devs if d.name in fp.per_device}
            room = self.room(costs, batch, ctx, counts)
            host_ok = fp.host_kv_mb + fp.host_compute_mb <= self.ram_mb
            if fp.ok and host_ok and all(use[d] <= room[d] for d in use):
                out = dict(ctx=ctx, batch=batch, layers=layers, kv=kv, experts=experts, counts=counts,
                           flash=bool(fp.flash_attn if fp.flash_attn is not None else costs.flash_attn),
                           use=use, host=fp.host_mb, host_weights=fp.host_weights_mb)
                break
            if not fp.ok or not host_ok or self.fixed or sum(1 for u in self.usable if u) < 2:
                break
            predicted = _predict(costs, ctx, layers, counts)
            extra = self._extra.setdefault((costs.ctx, costs.batch, costs.kv), [0.0] * len(self.devs))
            grew = False
            for d in use:
                beyond = float(use[d]) - float(predicted.get(d, 0.0))
                if beyond > extra[d]:
                    extra[d], grew = beyond, True
            if not grew:
                break
        self._verified[key] = out
        return out

    def most_layers(self, ctx, batch, kv, experts, lo, hi) -> Optional[dict]:
        """The most GPU layers in [lo, hi] that fit: predicted, then confirmed. A prediction that does not
        confirm is searched below by halves, a simulation each: walked down a layer at a time, a model whose
        prediction was far off (Inkling 2 Mini's 49 units) took minutes of simulations with nothing said."""
        costs = self.costs(ctx, batch, kv, experts)
        if costs is None or hi < lo:
            return None
        a, b, good = lo, hi, None
        while a <= b:
            mid = (a + b) // 2
            if self.counts_for(costs, ctx, mid, batch) is not None:
                good, a = mid, mid + 1
            else:
                b = mid - 1
        if good is None:
            return None
        got = self.fits(ctx, batch, good, kv, experts)
        if got is not None:
            return got
        best, a, b = None, lo, good - 1          # fewer layers take less on the cards: the most that fit
        while a <= b:
            mid = (a + b) // 2
            fit = self.fits(ctx, batch, mid, kv, experts)
            if fit is not None:
                best, a = fit, mid + 1
            else:
                b = mid - 1
        return best

    def fewest_experts(self, ctx, batch, kv) -> Optional[dict]:
        """Every layer on the GPUs with the experts of as few leading layers as possible in RAM: predicted,
        then confirmed, and a prediction that does not confirm searched above by halves (more experts in
        RAM take less on the cards), a simulation each."""
        most = self.expert_blocks
        costs = self.costs(ctx, batch, kv, most)
        if costs is None or self.counts_for(costs, ctx, self.units, batch) is None:
            return None
        lo, hi, good = 1, most, most
        while lo <= hi:
            mid = (lo + hi) // 2
            if self.counts_for(costs.with_experts(self.weights, mid), ctx, self.units, batch) is not None:
                good, hi = mid, mid - 1
            else:
                lo = mid + 1
        got = self.fits(ctx, batch, self.units, kv, good)
        if got is not None:
            return got
        best, a, b = None, good + 1, most
        while a <= b:
            mid = (a + b) // 2
            fit = self.fits(ctx, batch, self.units, kv, mid)
            if fit is not None:
                best, b = fit, mid - 1
            else:
                a = mid + 1
        return best


_plans_lock = threading.Lock()
_plans: Dict[tuple, Plan] = {}


def _request_key(req: Request) -> Optional[tuple]:
    """The request as the search reads it: each choice resolved as _plan resolves it (a setting left to
    its default and the same value given outright are one question; every card ticked is every card),
    the model file as it is on disk and the expert-offload choice. as_if_unloaded is left out: the
    memory is what _still_planned checks. The start-up window's preview, the hardware tuner, the voice's
    room on the cards and the load each built the same question their own way, and each searched."""
    from eli.core import moe_offload
    from eli.core.gguf_sizes import cache_setting
    from eli.core.hardware_profile import fit_priority as _priority_setting, normalize_fit_priority
    if not req.model_path or not os.path.isfile(req.model_path):
        return None                               # no file to plan for: nothing to reuse
    try:
        st = os.stat(req.model_path)
        layers = None if req.n_gpu_layers is None or int(req.n_gpu_layers) < 0 else int(req.n_gpu_layers)
        cards = tuple(sorted(set(_parse_list(req.gpu_devices, int)))) if str(req.gpu_devices or "").strip() else ()
        if cards and cards == tuple(sorted(d.index for d in devices())):
            cards = ()
        return (str(req.model_path), st.st_size, st.st_mtime_ns, int(req.n_ctx or 0), layers,
                max(32, int(req.n_batch or 0) or _default_batch()), _threads(req.n_threads),
                cache_setting(req.cache_type_k), cache_setting(req.cache_type_v or req.cache_type_k),
                bool(req.use_mmap), bool(req.use_mlock),
                normalize_fit_priority(req.fit_priority or _priority_setting()),
                tuple(_parse_list(req.tensor_split)), cards, str(req.split_mode or "layer").strip().lower(),
                int(req.main_gpu or 0), bool(req.cpu_only), moe_offload.mode(), bool(req.batch_typed))
    except Exception:
        log.debug("[LOAD_PLAN] the request could not be keyed for reuse", exc_info=True)
        return None


def _still_planned(p: Plan) -> bool:
    """Whether a plan made for the same request stands for the memory free now: on every card free
    memory has moved by less than the spare room the plan left there. Less would not fit it, and more
    could fit a larger one, so either way it is planned again."""
    fit = getattr(p, "_fit", None)
    if not fit:
        return False
    try:
        now = {d.name: float(d.free_mb) for d in devices()}
    except Exception:
        log.debug("[LOAD_PLAN] the cards could not be read to reuse a plan", exc_info=True)
        return False
    if set(now) != set(fit):
        return False
    return all(abs(now[name] - free) <= spare for name, (free, spare) in fit.items())


def forget_plans() -> None:
    """Drop every plan kept for reuse: a load that failed shows its plan did not hold, and the next
    one is searched again."""
    with _plans_lock:
        _plans.clear()


def plan(req: Request) -> Optional[Plan]:
    """What to load this request with on this machine now, or None when the model file cannot be read
    (the caller then hands the request to llama.cpp as it is). The start-up window's preview, the
    hardware tuner and the load each ask for the same request in turn: a plan made for it that still
    stands (_still_planned) is used again rather than simulated again, about 40 s for Inkling 2 Mini."""
    key = _request_key(req)
    if key is not None:
        with _plans_lock:
            made = _plans.get(key)
        if made is not None and _still_planned(made):
            log.info("[LOAD_PLAN] the plan made for this request still fits the memory free now: used again")
            return replace(made, notes=list(made.notes))
    if key is not None:
        # said when a search starts, with what it is for: two searches for one question show as two lines alike
        log.info("[LOAD_PLAN] planning %s: context %s, batch %s, GPU layers %s, %s", Path(req.model_path).name,
                 key[3] or "auto", key[5], "as many as fit" if key[4] is None else key[4], key[11])
    p = _plan(req)
    if key is not None and p is not None and getattr(p, "_fit", None):
        with _plans_lock:
            _plans[key] = p
    return p


def _llama_ubatch() -> int:
    """llama.cpp's micro-batch when it is given none (llama_context_default_params): a batch above it is
    still read in micro-batches of it, and its experts copied once for each."""
    from llama_cpp import llama_cpp as lc
    return int(lc.llama_context_default_params().n_ubatch)


def _turn_seconds() -> Optional[Tuple[float, float]]:
    """Seconds a reply's prompt took to read and its words to write on this machine, the medians of the
    model calls ELI's turn record holds (orchestrator_audit_ledger, read by self_claims._timings_in);
    None before any was recorded."""
    try:
        import statistics
        from eli.runtime import orchestrator_audit_ledger as oal
        from eli.cognition.self_claims import _timings_in
        timing = _timings_in("\n".join(str(r.get("outcome") or "") for r in oal.recent_turns(40)))
        read, wrote = timing.get("prompt") or [], timing.get("generation") or []
        return (statistics.median(read), statistics.median(wrote)) if read and wrote else None
    except Exception:
        log.debug("[LOAD_PLAN] the turn record's timings could not be read", exc_info=True)
        return None


def _fewer_expert_copies(s: "_Search", chosen: dict, moe_mode: str, ceiling: int,
                         seconds: Tuple[float, float]) -> dict:
    """With experts kept in RAM, llama.cpp copies them to the cards once for every micro-batch of a prompt
    (op offload): 12,000 tokens at batch 256 were 47 copies of 18 layers' experts, 58 s of a 68 s turn on
    two 8 GB cards. A larger batch, as one micro-batch, makes fewer copies, but its working buffer can keep
    more layers' experts in RAM, which the processor runs for every token of a reply. Each doubling of a
    batch nobody set is weighed by the turn it makes on this machine: the prompt's measured seconds scaled
    by the bytes copied per micro-batch and the number of micro-batches, the reply's by the experts left in
    RAM; the batch with the shortest turn is kept (the reply's share is counted at its most), never one that
    leaves more of the model in RAM than the RAM free."""
    read, wrote = seconds

    def in_ram(fit: dict) -> float:
        n = s.expert_blocks if moe_mode == "all" else int(fit.get("experts") or 0)
        return float(sum(s.weights.expert_bytes[:n]))

    base, micro = in_ram(chosen), float(min(int(chosen["batch"]), _llama_ubatch()))

    def turn(fit: dict, b: int) -> float:
        share = in_ram(fit) / base
        return read * share * micro / float(b) + wrote * share

    best, shortest = chosen, read + wrote
    s.ubatch_is_batch = True
    b = int(chosen["batch"]) * 2
    while b <= int(chosen["ctx"]):
        fit = (s.fits(chosen["ctx"], b, ceiling, chosen["kv"], s.expert_blocks) if moe_mode == "all"
               else s.fewest_experts(chosen["ctx"], b, chosen["kv"]))
        # never more of the model left in RAM than the RAM free (or than the batch asked already left):
        # what it cannot hold is read from the disk at every pass, and every reply is minutes
        if fit is None or turn(fit, b) >= shortest or float(fit.get("host_weights") or 0.0) > max(
                s.free_ram_mb, float(chosen.get("host_weights") or 0.0)):
            break
        best, shortest = fit, turn(fit, b)
        b *= 2
    s.ubatch_is_batch = best is not chosen
    return best


def _plan(req: Request) -> Optional[Plan]:
    from eli.core import gguf_sizes, moe_offload
    from eli.core.gguf_sizes import cache_setting
    from eli.core.hardware_profile import fit_priority as _priority_setting, normalize_fit_priority
    weights = gguf_sizes.weights(req.model_path)
    if weights is None:
        return None
    kv0 = (cache_setting(req.cache_type_k), cache_setting(req.cache_type_v or req.cache_type_k))
    threads = _threads(req.n_threads)
    devs = [] if req.cpu_only else devices()
    if req.as_if_unloaded and devs:
        held = held_by_loaded_model()
        devs = [replace(d, free_mb=min(d.total_mb, d.free_mb + int(held.get(d.index, 0)))) for d in devs]
    if not devs or (req.n_gpu_layers is not None and int(req.n_gpu_layers) == 0):
        return _cpu_plan(req, weights, kv0, threads, devs)
    s = _Search(req, devs, weights, measure=simulation_supported())
    kept = [f"{s.xr[i]:.0f} MB on {d.name}" for i, d in enumerate(devs) if s.xr[i] > 0]
    if kept:
        s.notes.append("keeps " + ", ".join(kept) + " free for the headset's runtime, the most it was "
                       "measured holding there")
    if not any(s.usable):
        return _cpu_plan(req, weights, kv0, threads, devs)
    ctx_typed = int(req.n_ctx or 0) > 0             # 0 is auto: a context nobody typed
    ctx = _within_training(req.model_path, int(req.n_ctx or 0) or _auto_ctx(req.model_path, devs, s), s.notes)
    batch = max(32, int(req.n_batch or 0) or _default_batch())
    # -1 (llama.cpp's "every layer"), or a count at or above the block count, means every layer:
    # llama.cpp counts the output head as one more, and 42 asked of a 42-block model would leave
    # block 0 on the processor
    asked_layers = None if req.n_gpu_layers is None else int(req.n_gpu_layers)
    ceiling = s.units if asked_layers is None or asked_layers < 0 or asked_layers >= s.blocks else asked_layers
    priority = normalize_fit_priority(req.fit_priority or _priority_setting())
    moe_mode = moe_offload.mode() if weights.experts_total > 0 else "off"
    experts_all = s.expert_blocks if moe_mode != "off" else None
    batches = [b for b in (batch, batch // 2, batch // 4) if b >= 64] or [batch]
    kvs = [kv0] + ([("q8_0", "q8_0")] if not kv0[0] else [])   # quantize only when memory limits ctx
    floor = min(ceiling, int(math.ceil(s.units * 0.25)))

    def whole(c, b, kv):
        """Every asked-for layer on the GPUs: as asked, else with experts kept in RAM (the fewest the
        memory requires; every layer's only when the user chose "all")."""
        if moe_mode == "all":
            return s.fits(c, b, ceiling, kv, s.expert_blocks)
        got = s.fits(c, b, ceiling, kv, None)
        if got is None and moe_mode == "auto" and ceiling >= s.units:
            got = s.fewest_experts(c, b, kv)
        return got

    # Max GPU, a mixture-of-experts model, a context nobody typed: experts on the GPUs come before
    # context. At the model's whole trained length a 35B model kept the experts of 33 of 40 layers in
    # RAM; the context gives way, down to what ELI's own prompt needs (prompt_floor_tokens).
    moe_trade = moe_mode == "auto" and ceiling >= s.units
    floor_ctx = min(ctx, max(_CTX_GRAIN, _prompt_floor())) if moe_trade else ctx
    experts_first = priority == "max_gpu" and moe_trade and not ctx_typed and floor_ctx < ctx

    def first(b, kv):
        if not experts_first:
            return whole(ctx, b, kv)
        got = s.fits(ctx, b, s.units, kv, None)
        if got is not None:
            return got
        least = s.fewest_experts(floor_ctx, b, kv)
        if least is None:
            return None
        most = _largest_ctx(lambda c, _kv: s.fits(c, b, s.units, kv, least["experts"]), ctx, [kv], lo=floor_ctx)
        return most if most is not None and most["ctx"] >= least["ctx"] else least

    steps: List[Callable[[], Optional[dict]]] = [lambda: first(batch, kv0)]
    if priority == "max_gpu":
        steps += [lambda kv=kv, b=b: first(b, kv) for kv in kvs for b in batches]
        steps += [lambda: _largest_ctx(lambda c, kv: whole(c, batches[-1], kv), ctx, kvs)]
        steps += [lambda: _largest_ctx(lambda c, kv: s.most_layers(c, batches[-1], kv, experts_all, 0, ceiling),
                                       ctx, kvs)]
    elif priority == "max_ctx":
        steps += [lambda kv=kv, b=b: s.most_layers(ctx, b, kv, experts_all, 0, ceiling) for kv in kvs for b in batches]
        steps += [lambda: _largest_ctx(lambda c, kv: s.most_layers(c, batches[-1], kv, experts_all, 0, ceiling),
                                       ctx, kvs)]
    else:
        steps += [lambda b=b: s.most_layers(ctx, b, kv0, experts_all, floor, ceiling) for b in batches]
        steps += [lambda kv=kv: whole(ctx, batches[-1], kv) for kv in kvs[1:]]
        steps += [lambda kv=kv: s.most_layers(ctx, batches[-1], kv, experts_all, 0, ceiling) for kv in kvs]
        steps += [lambda: _largest_ctx(lambda c, kv: s.most_layers(c, batches[-1], kv, experts_all, 0, ceiling),
                                       ctx, kvs)]
    def search() -> Optional[dict]:
        for step in steps:
            found = step()
            if found is not None or s.unreadable:
                return found
        return None

    chosen = search()
    if chosen is None and not s.unreadable and s.measure and experts_all is not None:
        # With experts in RAM, llama.cpp's op offload keeps room on a card to copy them there for each
        # long prompt: Inkling 2 Mini's first card needed 13 GB of compute buffer with every expert in RAM
        # and 0.5 GB without op offload, so no placement fit. The cost measurement assumes the buffers do
        # not depend on where the experts are, which holds with op offload off; the search runs again so.
        # The experts' work on a long prompt then stays on the processor, where they are, as zero-copy
        # already keeps them (moe_offload.apply_zero_copy).
        s.op_offload = False
        s._verified.clear()
        s._costs.clear()
        s._extra.clear()
        chosen = search()
        if chosen is not None:
            s.notes.append("op offload off: with experts in RAM, copying them to the cards for each long "
                           "prompt needed more than the cards have free, so that work stays on the processor")
    seconds = None
    if chosen is not None and chosen.get("experts") and not req.batch_typed and s.op_offload is not False \
            and moe_mode in ("auto", "all") and not s.unreadable:
        seconds = _turn_seconds()
    if seconds is not None:
        grown_from = int(chosen["batch"])
        chosen = _fewer_expert_copies(s, chosen, moe_mode, ceiling, seconds)
        if int(chosen["batch"]) > grown_from:
            kept = s.expert_blocks if moe_mode == "all" else int(chosen.get("experts") or 0)
            s.notes.append(
                f"batch {int(chosen['batch'])} rather than {grown_from}: {experts_in_ram_words(kept, s.expert_blocks)} stay in RAM "
                f"and are copied to the cards once for each batch of a prompt ({sum(s.weights.expert_bytes[:kept]) / 2 ** 30:.1f} GB "
                f"each), and replies here have taken {seconds[0]:.0f} s to read their prompt and {seconds[1]:.0f} s "
                f"to write, so fewer copies make the shorter turn. A batch set in Settings is kept as set")
    if s.unreadable:
        # no setting changes it; why, from a build of the model that reads no weights
        from eli.cognition.model_load_diagnostics import cannot_run
        p = as_asked(req)
        p.notes = [cannot_run(req.model_path) or f"llama.cpp cannot open this model: {s.unreadable}"]
        p.cannot_open = True
        return p
    if chosen is None:
        s.notes.append("no GPU placement fits the memory free now")
        return _cpu_plan(req, weights, kv0, threads, devs, notes=s.notes)
    counts = chosen["counts"]
    in_use = [d for d in range(len(devs)) if counts[d] > 0]
    p = Plan(model_path=req.model_path, n_ctx=int(chosen["ctx"]), n_gpu_layers=int(chosen["layers"]),
             n_batch=int(chosen["batch"]), n_threads=threads, cache_type_k=chosen["kv"][0],
             cache_type_v=chosen["kv"][1], flash_attn=bool(chosen["flash"]), split_mode=s.split_mode,
             main_gpu=in_use[0] if s.split_mode == _SPLIT_MODES["none"] and in_use else s.main_gpu,
             tensor_split=[float(c) for c in counts] if len(devs) > 1 else None,
             experts_in_ram=chosen["experts"], blocks=s.blocks, devices=devs,
             use_mb={int(k): float(v) for k, v in chosen["use"].items()}, host_mb=float(chosen["host"]),
             measured=s.measure, use_mmap=req.use_mmap, use_mlock=req.use_mlock, notes=s.notes,
             op_offload=s.op_offload, n_ubatch=int(chosen["batch"]) if s.ubatch_is_batch else None,
             expert_layers=int(s.expert_blocks or 0))
    p.asked = {"n_ctx": ctx, "n_gpu_layers": ceiling, "n_batch": batch}
    if not s.fixed and len(in_use) > 1:
        # Said, because the layer counts read as a lopsided split: Qwen3.6-35B-A3B went 29 and 12 on two equal
        # cards, each near full, and the owner, who had left the split on automatic, was told they chose it.
        held = ", ".join(f"{devs[d].name} {int(counts[d])} layers ({p.use_mb.get(devs[d].index, 0.0):.0f} of "
                         f"{devs[d].free_mb:.0f} MB free)" for d in in_use)
        light = (f"; with {experts_in_ram_words(p.experts_in_ram, p.expert_layers)} in RAM, the first layers weigh less "
                 f"on a card, so the card that holds them holds more of them" if p.experts_in_ram else "")
        p.notes.append(f"automatic split, each card filled to its free memory: {held}{light}")
    if s.fixed and p.experts_in_ram:
        # A manual split shares layers, and the experts kept in RAM are the first layers': on two cards at
        # 50/50 the first card held 1.4 GB of 6 GB free while the experts of 29 layers sat in RAM.
        costs = s.costs(p.n_ctx, p.n_batch, chosen["kv"], p.experts_in_ram)
        room = s.room(costs, p.n_batch) if costs is not None else []
        one_layer = max(weights.expert_bytes or [0]) / MIB
        idle = [devs[d].name for d in range(min(len(room), len(devs)))
                if counts[d] > 0 and one_layer and room[d] - p.use_mb.get(devs[d].index, 0.0) >= one_layer]
        if idle:
            p.notes.append(f"the manual split leaves room on {', '.join(idle)} while "
                           f"{experts_in_ram_words(p.experts_in_ram, p.expert_layers)} stay in RAM; Auto split fills each card")
    if p.experts_in_ram and moe_mode == "all":
        p.notes.append(f"the experts of every layer are kept in RAM, as chosen (Expert offload: all experts in "
                       f"RAM); Auto keeps only as many as the GPUs' free memory requires")
    elif p.experts_in_ram and ctx_typed and floor_ctx < p.n_ctx:
        least = s.fewest_experts(floor_ctx, p.n_batch, chosen["kv"])
        if least is not None and int(least["experts"]) < int(p.experts_in_ram):
            p.notes.append(f"the context you set ({p.n_ctx} tokens) keeps "
                           f"{experts_in_ram_words(p.experts_in_ram, p.expert_layers)} in RAM; at {least['ctx']} "
                           f"tokens, {experts_in_ram_words(int(least['experts']), p.expert_layers)}. With the "
                           f"context on auto, Max GPU puts experts on the GPUs before context")
    elif p.experts_in_ram and experts_first and p.n_ctx < ctx:
        p.notes.append(f"context {p.n_ctx} rather than {ctx}: Max GPU keeps experts on the GPUs before context "
                       f"({experts_in_ram_words(p.experts_in_ram, p.expert_layers)} stay in RAM)")
    asked = (ctx, ceiling, batch, kv0[0])
    if (p.n_ctx, p.n_gpu_layers, p.n_batch, p.cache_type_k) == asked and p.experts_in_ram is None:
        p.notes.append("your settings fit as asked")
    else:
        p.notes.append(f"asked ctx={ctx} gpu_layers={'all' if ceiling >= s.units else ceiling} "
                       f"batch={batch} KV {kv0[0] or 'f16'}; the most that fits now is shown above")
    p.notes.append(f"{s.tried} configurations {'simulated by llama.cpp' if s.measure else 'estimated from the file'}")
    in_ram = float(chosen.get("host_weights") or 0.0)
    if in_ram > s.free_ram_mb:
        # The weights left in RAM are mapped from the file: what RAM cannot hold is read from the disk
        # again at every pass over it. Inkling 2 Mini Q8_0 loaded with 22.7 GB of experts in RAM and
        # 9.5 GB free, and its first reply was not out after four minutes; nothing had said it would be so.
        p.reads_from_disk = True
        what = f" ({experts_in_ram_words(p.experts_in_ram, p.expert_layers)})" if p.experts_in_ram else ""
        p.notes.append(
            f"{in_ram / 1024:.1f} GB of this model stays in RAM{what} and {s.free_ram_mb / 1024:.1f} GB of RAM is "
            f"free: the rest is read from the disk again for every reply, so replies will be very slow. A "
            f"smaller quantisation of the model fits in memory" + (
                "; so does a shorter context, which leaves the GPUs room for more of the experts"
                if p.experts_in_ram and ctx_typed else ""))
    if s.measure:
        # what the plan left spare on each card, for _still_planned: the room the search measured, less use
        costs = s.costs(p.n_ctx, p.n_batch, chosen["kv"], p.experts_in_ram)
        if costs is not None:
            room = s.room(costs, p.n_batch, p.n_ctx, counts)
            p._fit = {d.name: (float(s.free[i]), max(0.0, float(room[i]) - p.use_mb.get(d.index, 0.0)))
                      for i, d in enumerate(devs)}
    return p


def held_by_loaded_model() -> Dict[int, float]:
    """MiB the model loaded in this process holds on each card, by device index, as its plan put
    it there; {} with none loaded (or the loader not imported: nothing is loaded then)."""
    gi = sys.modules.get("eli.cognition.gguf_inference")
    if gi is None or getattr(gi, "_llm", None) is None:
        return {}
    report = getattr(gi, "_ELI_EFFECTIVE_RUNTIME_REPORT", None) or {}
    return {int(d.get("index", -1)): float(d.get("planned_mb") or 0.0)
            for d in ((report.get("load_plan") or {}).get("devices") or [])}


def _within_training(model_path: str, ctx: int, notes: List[str]) -> int:
    """The context asked for, no longer than the model was trained on (startup_hardware_optimizer.
    trained_ctx; unread: as asked). llama.cpp builds a cache for whatever is asked and nothing here
    asks it to stretch the model's positions, so the model attends no further than its training:
    past that the cache held memory for tokens the model is never given."""
    try:
        from eli.core.startup_hardware_optimizer import trained_ctx
        trained = int(trained_ctx(model_path) or 0)
    except Exception:
        log.debug("trained context unavailable for the plan", exc_info=True)
        trained = 0
    if trained > 0 and int(ctx) > trained:
        notes.append(f"asked ctx={ctx} is past the {trained} tokens the model was trained on: "
                     f"it loads at {trained}")
        return trained
    return int(ctx)


# Contexts are tried on this grain (llama.cpp rounds a context to a multiple of 256; a coarser grain keeps
# the search short), and nothing smaller is planned.
_CTX_GRAIN = 2048


def _prompt_floor() -> int:
    """The context ELI's own prompt needs (startup_hardware_optimizer.prompt_floor_tokens); 0 unread."""
    try:
        from eli.core.startup_hardware_optimizer import prompt_floor_tokens
        return int(prompt_floor_tokens() or 0)
    except Exception:
        log.debug("load_plan: ELI's prompt size unavailable", exc_info=True)
        return 0


def _largest_ctx(try_ctx: Callable[[int, Tuple[str, str]], Optional[dict]], ctx: int,
                 kvs: Sequence[Tuple[str, str]], grain: int = _CTX_GRAIN, lo: int = 0) -> Optional[dict]:
    """The largest context below `ctx` and not below `lo`, on the grain, for which `try_ctx` finds a fit."""
    bottom = max(1, -(-int(lo) // grain))
    for kv in kvs:
        a, b, best = bottom, max(1, (ctx - 1) // grain), None
        while a <= b:
            mid = (a + b) // 2
            got = try_ctx(mid * grain, kv)
            if got is not None:
                best, a = got, mid + 1
            else:
                b = mid - 1
        if best is not None:
            return best
    return None


def _auto_ctx(model_path: str, devs: List[Device], s: _Search) -> int:
    """hardware_profile.auto_ctx_target over the GPUs in use."""
    from eli.core.hardware_profile import auto_ctx_target, detect_hardware
    from eli.core.mem_units import file_size_gib
    free = int(sum(d.free_mb for d, ok in zip(devs, s.usable) if ok))
    hw = detect_hardware()
    return int(auto_ctx_target(model_path, file_size_gib(model_path), free_vram_mb=free,
                               available_ram_gb=float(hw.available_ram_gb), use_gpu=True))


def _cpu_host_mb(req: Request, weights, kv0, devs, ctx: int, batch: int) -> Optional[float]:
    """What a load on the processor alone takes in RAM at this context (weights, cache and buffers),
    simulated by llama.cpp; None when it cannot be simulated."""
    from eli.core.gguf_sizes import _GGML_TYPE_ID, effective_cache_type
    _stop_if_shutting_down()
    tk, tv = effective_cache_type(kv0[0]), effective_cache_type(kv0[1] or kv0[0])
    fp = simulate(req.model_path, n_ctx=ctx, n_batch=batch, n_gpu_layers=0, split_mode=_SPLIT_MODES["none"],
                  main_gpu=0 if devs else -1, tensor_split=None,
                  type_k=_GGML_TYPE_ID[tk] if tk != "f16" else None,
                  type_v=_GGML_TYPE_ID[tv] if tv != "f16" else None,
                  flash_attn=bool(kv0[0]), experts_in_ram=None, weights=weights,
                  gpu_names=[d.name for d in devs])
    return fp.host_mb if fp.ok else None


def _measured_cpu_ctx(req: Request, weights, kv0, devs, target: int, batch: int,
                      ram_mb: float) -> Optional[int]:
    """The largest context up to `target` whose processor-side weights, cache and buffers fit `ram_mb`,
    from llama.cpp's simulation at the target and at half of it (the cache grows in step with the
    context), confirmed by one more. None when llama.cpp cannot simulate here or nothing fits."""
    if not simulation_supported() or target < 2:
        return None

    def host(ctx: int) -> Optional[float]:
        return _cpu_host_mb(req, weights, kv0, devs, ctx, batch)

    half = target // 2
    hi, lo = host(target), host(half)
    if hi is None or lo is None:
        return None
    if hi <= ram_mb:
        return target
    per_token = (hi - lo) / (target - half)
    ctx = min(target, int(half + (ram_mb - lo) / per_token)) if per_token > 0 else 0
    for _ in range(3):                        # a cache that stops growing (sliding window) can bend the line
        if ctx < 1:
            return None
        used = host(ctx)
        if used is None:
            return None
        if used <= ram_mb:
            return ctx
        ctx = int(ctx * ram_mb / used)
    return None


def _cpu_plan(req: Request, weights, kv0, threads, devs, notes=None) -> Plan:
    from eli.core.hardware_profile import auto_ctx_target, cpu_ram_budget_mb, cpu_ram_fit_config, detect_hardware
    from eli.core.mem_units import file_size_gib
    hw = detect_hardware()
    size_gb = file_size_gib(req.model_path)
    notes = list(notes or [])
    target = _within_training(req.model_path, int(req.n_ctx or 0) or int(
        auto_ctx_target(req.model_path, size_gb, free_vram_mb=0, available_ram_gb=float(hw.available_ram_gb),
                        use_gpu=False)), notes)
    batch = int(req.n_batch or 0) or _default_batch()
    ctx = _measured_cpu_ctx(req, weights, kv0, devs, target, batch,
                            float(cpu_ram_budget_mb(float(hw.available_ram_gb))))
    measured = ctx is not None
    if not measured:
        ctx, batch = cpu_ram_fit_config(size_gb, float(hw.available_ram_gb), user_ctx=target, user_batch=batch,
                                        model_path=req.model_path, kv_quantized=bool(kv0[0]))
    p = Plan(model_path=req.model_path, n_ctx=int(ctx), n_gpu_layers=0, n_batch=int(batch), n_threads=threads,
             cache_type_k=kv0[0], cache_type_v=kv0[1], flash_attn=bool(kv0[0]),
             split_mode=_SPLIT_MODES["none"], main_gpu=0, tensor_split=None, experts_in_ram=None,
             blocks=int(weights.blocks), devices=list(devs), measured=measured, use_mmap=req.use_mmap,
             use_mlock=req.use_mlock, cpu_only=bool(req.cpu_only), notes=notes)
    p.asked = {"n_ctx": target, "n_gpu_layers": 0 if req.n_gpu_layers is None else int(req.n_gpu_layers),
               "n_batch": int(req.n_batch or 0) or _default_batch()}
    p.notes.append(f"on the processor: ctx={p.n_ctx} batch={p.n_batch} for "
                   f"{hw.available_ram_gb:.1f} GB of free RAM" + (" (measured by llama.cpp)" if measured else ""))
    if not measured and simulation_supported():
        # Nothing fitted the RAM ELI may use: if even the smallest context ELI's prompt needs takes more
        # than the RAM free, the load can only run out of memory (Inkling 2 Mini Q8_0, 26 GB, was tried
        # twice for seven minutes with 10.9 GB free). It is said instead, with what it needs.
        small = min(target, max(_CTX_GRAIN, _prompt_floor()))
        need = _cpu_host_mb(req, weights, kv0, devs, small, batch)
        free = float(hw.available_ram_gb) * 1024.0
        if need is not None and need > free:
            cards = sum(float(d.free_mb) for d in devs)
            p.cannot_fit = True
            p.notes.append(
                f"{Path(req.model_path).name} does not fit in the memory free now: on the processor it needs "
                f"{need / 1024:.1f} GB of RAM at a {small}-token context and {free / 1024:.1f} GB is free"
                + (f", and no share of it fits the {cards / 1024:.1f} GB free on the cards with the rest in RAM"
                   if devs else "")
                + ". Closing programs that use RAM or a smaller quantisation of the model makes room.")
    return p


def on_processor(req: Request) -> Plan:
    """The request on the processor alone, sized to the RAM free now."""
    from eli.core import gguf_sizes
    from eli.core.gguf_sizes import cache_setting
    weights = gguf_sizes.weights(req.model_path)
    kv0 = (cache_setting(req.cache_type_k), cache_setting(req.cache_type_v or req.cache_type_k))
    if weights is None:
        p = as_asked(replace(req, n_gpu_layers=0))
        return p
    return _cpu_plan(req, weights, kv0, _threads(req.n_threads), [])


def _default_batch() -> int:
    """The batch setting's own default (runtime_settings.DEFAULTS), for a request that names none."""
    from eli.core.runtime_settings import DEFAULTS
    return int(DEFAULTS["batch_size"])


def as_asked(req: Request) -> Plan:
    """The request handed to llama.cpp as it is: for a file whose tensor table cannot be read."""
    layers = -1 if req.n_gpu_layers is None else int(req.n_gpu_layers)      # -1: every layer
    notes = ["the model file's tensor table could not be read: loading the settings as given"]
    ctx = _within_training(req.model_path, int(req.n_ctx or 0) or 2048, notes)
    p = Plan(model_path=req.model_path, n_ctx=ctx, n_gpu_layers=0 if req.cpu_only else layers,
             n_batch=int(req.n_batch or 0) or _default_batch(), n_threads=_threads(req.n_threads),
             cache_type_k=req.cache_type_k, cache_type_v=req.cache_type_v or req.cache_type_k,
             flash_attn=bool(req.cache_type_k), split_mode=_SPLIT_MODES["layer"], main_gpu=int(req.main_gpu or 0),
             tensor_split=_parse_list(req.tensor_split) or None, experts_in_ram=None, blocks=0,
             use_mmap=req.use_mmap, use_mlock=req.use_mlock, cpu_only=bool(req.cpu_only),
             notes=notes)
    p.asked = {"n_ctx": ctx, "n_gpu_layers": layers, "n_batch": p.n_batch}
    return p
