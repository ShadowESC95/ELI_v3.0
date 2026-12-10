"""What a GGUF model costs in memory, read from the file and corrected by what llama.cpp reports.

The weights per layer come from the file's tensor table and the KV cache per token from its
attention metadata; the first time a model loads, llama.cpp's own KV report replaces the estimate,
recorded per model file (record_load_report).
"""
from __future__ import annotations

import json
import os
import re
import struct
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Any, Dict, Iterable, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

MIB = 1024 * 1024

# Bytes per element of each cache type, from ggml's block layouts (a q4_0 block holds 32 values
# in 18 bytes). Format facts, not tuning.
_BYTES_PER_ELEMENT = {
    "f32": 4.0, "f16": 2.0, "bf16": 2.0,
    "q8_0": 34 / 32, "q5_1": 24 / 32, "q5_0": 22 / 32,
    "q4_1": 20 / 32, "q4_0": 18 / 32, "iq4_nl": 18 / 32,
}

_EXPERTS = re.compile(r"blk\.\d+\.ffn_(up|down|gate|gate_up)_exps")
_BLOCK = re.compile(r"blk\.(\d+)\.")
# tensors llama.cpp keeps on the CPU whatever the layer count (embedding lookups)
_INPUT = re.compile(r"(^|\.)(token_embd|per_layer_token_embd|token_types|position_embd)\.")

_SCALAR = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 6: "<f", 7: "<?",
           10: "<Q", 11: "<q", 12: "<d"}

# The fixed start of every GGUF file: magic, version, tensor count, metadata count.
_HEADER_BYTES = struct.calcsize("<4sIQQ")
_lock = threading.Lock()
_header_cache: Dict[Tuple[str, int, int], Optional["_Header"]] = {}


def bytes_per_element(cache_type: Optional[str]) -> float:
    return _BYTES_PER_ELEMENT.get(str(cache_type or "f16").strip().lower() or "f16", 2.0)


# The one quantized KV cache ELI loads: q8_0 answered word for word as fp16 did; q4_0 and q5_1 changed the answers.
QUANTIZED_CACHE = "q8_0"


def effective_cache_type(cache_type: Optional[str]) -> str:
    """The cache type that loads when this one is asked for: itself for the 16-bit default and
    the unquantized types, q8_0 for any quantized type. Every fit sizes for this, and llama.cpp
    is given this, so what is planned is what loads."""
    t = str(cache_type or "").strip().lower()
    if t in ("f32", "bf16"):
        return t
    return QUANTIZED_CACHE if t in _BYTES_PER_ELEMENT and t != "f16" else "f16"


def cache_setting(stored: Any) -> str:
    """A stored `cache_type_k` / `cache_type_v` as the loaders, the fits and the settings page
    read it: "" for the default, else the type that loads. A q4_0 an earlier tuner wrote reads
    as q8_0."""
    return effective_cache_type(stored) if str(stored or "").strip() else ""


# ggml's ids for those types (enum ggml_type in ggml.h): what llama.cpp is given.
_GGML_TYPE_ID = {"f32": 0, "f16": 1, "q4_0": 2, "q4_1": 3, "q5_0": 6, "q5_1": 7, "q8_0": 8,
                 "iq4_nl": 20, "bf16": 30}


def llama_cache_args(cache_type_k: Optional[str], cache_type_v: Optional[str] = None) -> Dict[str, Any]:
    """The arguments llama-cpp-python takes for a KV cache of these types: `type_k` and `type_v`
    (ggml type ids) and, for a quantized type, `flash_attn`, without which llama.cpp refuses one.
    {} for the 16-bit default, or a type bytes_per_element does not know either. A quantized type
    is given as the one ELI loads (effective_cache_type); `cache_type_k` as a keyword does nothing."""
    k = effective_cache_type(cache_type_k)
    v = effective_cache_type(cache_type_v or cache_type_k)
    args: Dict[str, Any] = {}
    for name, ctype in (("type_k", k), ("type_v", v)):
        if ctype != "f16":
            args[name] = _GGML_TYPE_ID[ctype]
    if QUANTIZED_CACHE in (k, v):
        args["flash_attn"] = True
    return args


_KV_TYPES = re.compile(r"llama_kv_cache:.*?K\s*\((\w+)\).*?V\s*\((\w+)\)")


def loaded_cache_types(log_lines: Iterable[str]) -> Optional[Tuple[str, str]]:
    """(K type, V type) of the cache llama.cpp says it made, from a load's log; None when it
    did not say."""
    found = _KV_TYPES.findall("".join(str(x) for x in (log_lines or [])))
    return (found[-1][0].lower(), found[-1][1].lower()) if found else None


@dataclass(frozen=True)
class _Header:
    meta: Dict[str, Any]
    tensors: Dict[str, int]          # name -> bytes
    elements: Dict[str, int] = field(default_factory=dict)   # name -> values (its shape multiplied out)


def _string(f) -> str:
    n = struct.unpack("<Q", f.read(8))[0]
    return f.read(n).decode("utf-8", "replace")


def _value(f, vtype: int):
    if vtype == 8:
        return _string(f)
    if vtype == 9:
        etype = struct.unpack("<I", f.read(4))[0]
        n = struct.unpack("<Q", f.read(8))[0]
        if etype == 8:
            for _ in range(n):
                _string(f)
            return None
        fmt = _SCALAR[etype]
        size = struct.calcsize(fmt)
        raw = f.read(size * n)
        return [struct.unpack_from(fmt, raw, i * size)[0] for i in range(n)]
    fmt = _SCALAR[vtype]
    return struct.unpack(fmt, f.read(struct.calcsize(fmt)))[0]


_PART = re.compile(r"^(.*)-(\d{5})-of-(\d{5})\.gguf$", re.I)


def model_parts(model_path) -> List[Path]:
    """Every file of a model, in order. Large GGUFs ship as name-00001-of-00004.gguf, and llama.cpp
    loads them all from the first; one that is not split is its own only part."""
    path = Path(str(model_path))
    m = _PART.match(path.name)
    if not m:
        return [path]
    return [path.with_name(f"{m.group(1)}-{i:05d}-of-{m.group(3)}.gguf") for i in range(1, int(m.group(3)) + 1)]


def is_later_part(model_path) -> bool:
    """A file past the first of a split model: part of a model, not one to choose."""
    m = _PART.match(Path(str(model_path)).name)
    return bool(m) and int(m.group(2)) > 1


def first_part(model_path) -> Path:
    return model_parts(model_path)[0]


def missing_parts(model_path) -> List[str]:
    return [p.name for p in model_parts(model_path) if not p.exists()]


def model_bytes(model_path) -> int:
    """The size of the whole model, all its parts."""
    return sum(p.stat().st_size for p in model_parts(model_path) if p.exists())


def _read_header(path: str) -> Optional[_Header]:
    head = _read_one_header(path)
    if head is not None and is_later_part(path) is False:
        for part in model_parts(path)[1:]:
            if part.exists():
                later = _read_one_header(str(part))
                if later is not None:
                    head.tensors.update(later.tensors)
                    head.elements.update(later.elements)
    return head


def _read_one_header(path: str) -> Optional[_Header]:
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            return None
        if struct.unpack("<I", f.read(4))[0] > 0xFFFF:       # a big-endian file: not for this machine
            return None
        n_tensors = struct.unpack("<Q", f.read(8))[0]
        n_kv = struct.unpack("<Q", f.read(8))[0]
        meta: Dict[str, Any] = {}
        for _ in range(n_kv):
            key = _string(f)
            vtype = struct.unpack("<I", f.read(4))[0]
            val = _value(f, vtype)
            if val is not None:
                meta[key] = val
        offsets = []
        elements: Dict[str, int] = {}
        for _ in range(n_tensors):
            name = _string(f)
            dims = struct.unpack("<I", f.read(4))[0]
            count = 1
            for size in struct.unpack(f"<{dims}Q", f.read(8 * dims)):
                count *= int(size)
            elements[name] = count
            f.read(4)                                        # type
            offsets.append((struct.unpack("<Q", f.read(8))[0], name))
        align = int(meta.get("general.alignment", 32) or 32)
        here = f.tell()
        data_start = here + (-here % align)
    data_bytes = os.path.getsize(path) - data_start
    offsets.sort()
    tensors = {}
    for i, (offset, name) in enumerate(offsets):
        end = offsets[i + 1][0] if i + 1 < len(offsets) else data_bytes
        tensors[name] = max(0, end - offset)
    return _Header(meta, tensors, elements)


def _header(path) -> Optional[_Header]:
    try:
        p = str(Path(path).expanduser().resolve())
        st = os.stat(p)
    except (OSError, TypeError, ValueError):
        return None
    key = (p, st.st_size, int(st.st_mtime))
    with _lock:
        if key in _header_cache:
            return _header_cache[key]
    if st.st_size < _HEADER_BYTES:
        # shorter than a GGUF's fixed start (a stub another program left): not opened, and remembered
        log.debug("gguf_sizes: not a GGUF model (%d bytes, shorter than a GGUF header): %s", st.st_size, p)
        with _lock:
            _header_cache[key] = None
        return None
    try:
        head = _read_header(p)
    except (struct.error, EOFError, UnicodeDecodeError, ValueError, OverflowError, MemoryError, KeyError) as failure:
        # a stub, a cut-off download or a type this reader does not know: one line, not a traceback per scan
        log.debug("gguf_sizes: not a whole GGUF header (%s: %s): %s", type(failure).__name__, failure, p)
        head = None
    except Exception:
        log.debug("gguf_sizes: header unreadable for %s", p, exc_info=True)
        head = None
    with _lock:
        _header_cache[key] = head
    return head


def header_meta(path) -> Dict[str, Any]:
    """The GGUF header's metadata, as the one reader of GGUF files read it ({} when it is not a whole GGUF)."""
    head = _header(path)
    return dict(head.meta) if head is not None else {}


# ── weights ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Weights:
    blocks: int
    block_bytes: Tuple[int, ...]     # per block, without expert tensors
    expert_bytes: Tuple[int, ...]    # per block, expert tensors only
    output_bytes: int                # output head: on the GPU once every block is
    input_bytes: int                 # embedding lookups: always on the CPU

    @property
    def experts_total(self) -> int:
        return sum(self.expert_bytes)

    @property
    def expert_slots(self) -> int:
        """The leading layer slots that hold expert tensors: every block's in a mixture of experts, the
        blocks' only (not the passes that repeat them) in a model that runs blocks again."""
        held = [i for i, b in enumerate(self.expert_bytes) if b > 0]
        return held[-1] + 1 if held else 0

    @property
    def resident_total(self) -> int:
        """Everything but the experts: what expert offload keeps on the GPU at full offload."""
        return sum(self.block_bytes) + self.output_bytes

    def gpu_bytes(self, n_gpu_layers: int, *, experts_in_ram) -> int:
        """Weight bytes llama.cpp places on the GPU for this layer count: the last n blocks, plus
        the output head when n exceeds the block count. `experts_in_ram`: True when every block's
        expert tensors stay in RAM, a number when those of the first that many blocks do (the load
        plan keeps as few as the GPUs need), False or 0 when none do."""
        n = max(0, int(n_gpu_layers))
        on_gpu = range(max(0, self.blocks - n), self.blocks)
        total = sum(self.block_bytes[i] for i in on_gpu)
        kept = self.blocks if experts_in_ram is True else int(experts_in_ram or 0)
        total += sum(self.expert_bytes[i] for i in on_gpu if i >= kept)
        if n > self.blocks:
            total += self.output_bytes
        return total


def layer_slots(meta: Dict[str, Any]) -> List[int]:
    """llama.cpp's layer slots, each as the weight block it runs: one slot per block, and for a model
    that runs some blocks more than once (`<arch>.loop.start`, `.end`, `.count`: Inkling 2) a slot for
    every further pass, after the blocks, as llama.cpp lays them out (layer_phys in its
    src/models/inkling2-loop.cpp). A repeated pass shares its block's weights and keeps a cache of its
    own; llama.cpp counts and places the slots, so Inkling 2 Mini's 24 blocks are 48 layers to it."""
    arch = str(meta.get("general.architecture") or "")
    blocks = int(meta.get(f"{arch}.block_count") or 0)
    start = int(meta.get(f"{arch}.loop.start") or 0)
    end = int(meta.get(f"{arch}.loop.end") or 0)
    passes = int(meta.get(f"{arch}.loop.count") or 0)
    slots = list(range(max(0, blocks)))
    if 0 < start < end <= blocks and passes > 1:
        slots += [start + i % (end - start) for i in range((passes - 1) * (end - start))]
    return slots


def weights(model_path) -> Optional[Weights]:
    """The weight bytes of each of llama.cpp's layer slots (layer_slots): a slot that repeats a block
    holds none of its own."""
    head = _header(model_path)
    if head is None:
        return None
    arch = str(head.meta.get("general.architecture") or "")
    blocks = int(head.meta.get(f"{arch}.block_count") or 0)
    if blocks <= 0:
        return None
    block = [0] * blocks
    experts = [0] * blocks
    output = inputs = 0
    for name, size in head.tensors.items():
        m = _BLOCK.match(name)
        if m and int(m.group(1)) < blocks:
            (experts if _EXPERTS.match(name) else block)[int(m.group(1))] += size
        elif _INPUT.search(name):
            inputs += size
        else:
            output += size
    if "output.weight" not in head.tensors:
        # tied embeddings: llama.cpp gives the output layer its own copy of token_embd
        output += int(head.tensors.get("token_embd.weight") or 0)
    # The last nextn_predict_layers blocks (MTP drafting) load only when asked for, which ELI never does: not counted.
    nextn = int(head.meta.get(f"{arch}.nextn_predict_layers") or 0)
    for b in range(max(0, blocks - nextn), blocks):
        block[b] = experts[b] = 0
    slots = layer_slots(head.meta)
    block += [0] * (len(slots) - blocks)
    experts += [0] * (len(slots) - blocks)
    return Weights(len(slots), tuple(block), tuple(experts), output, inputs)


# ── what the model is ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ModelFacts:
    """What a model file says it is, from its header and tensor table: counted, never guessed."""
    architecture: str
    blocks: int
    parameters: int                  # every value in every tensor
    expert_parameters: int           # the values of the expert tensors (0: not a mixture of experts)
    experts: int                     # experts per layer (0: not a mixture of experts)
    experts_used: int                # experts each token goes through
    trained_ctx: int                 # the context length it was trained on (0: not said)
    name: str = ""

    @property
    def is_moe(self) -> bool:
        """A mixture of experts: more than one expert per layer, or an architecture named as one."""
        return self.experts > 1 or "moe" in self.architecture.lower()

    @property
    def active_parameters(self) -> int:
        """The values one token goes through: everything but the experts, and of the experts the
        share each token uses (experts_used of experts). Shared experts are not expert tensors here
        (llama.cpp names them `_shexp`) and count whole, like every other tensor."""
        if self.experts <= 0 or self.experts_used <= 0 or not self.expert_parameters:
            return self.parameters
        return int(round(self.parameters - self.expert_parameters
                         + self.expert_parameters * min(self.experts_used, self.experts) / self.experts))


def model_facts(model_path) -> Optional[ModelFacts]:
    """The model file's own account of itself, or None when its header cannot be read. A header without its tensor
    table (a file cut short) still says what it is; its parameters are then 0."""
    head = _header(model_path)
    if head is None:
        return None
    arch = str(head.meta.get("general.architecture") or "")

    def _int(key: str) -> int:
        for said in (f"{arch}.{key}", key):        # a key without its architecture, as some converters wrote it
            try:
                value = int(head.meta.get(said) or 0)
            except (TypeError, ValueError):
                value = 0
            if value > 0:
                return value
        return 0
    return ModelFacts(
        architecture=arch, blocks=_int("block_count"), parameters=sum(head.elements.values()),
        expert_parameters=sum(n for name, n in head.elements.items() if _EXPERTS.match(name)),
        experts=_int("expert_count"), experts_used=_int("expert_used_count"),
        trained_ctx=_int("context_length"), name=str(head.meta.get("general.name") or ""))


# ── KV cache ─────────────────────────────────────────────────────────────────

def _per_layer(value, blocks: int):
    if isinstance(value, list):
        return [int(v) for v in value[:blocks]] + [0] * max(0, blocks - len(value))
    return [int(value or 0)] * blocks


def _estimated_kv_elements(meta: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """(K, V) cache elements per token from the attention metadata, or None.

    Errs large where the rules are unsure (a sliding-window layer is counted at full size), since
    an underestimate is what runs out of memory. The first load replaces it with the real figure."""
    per_layer = _estimated_kv_elements_per_layer(meta)
    if not per_layer:
        return None
    k, v = sum(x[0] for x in per_layer), sum(x[1] for x in per_layer)
    return (k, v) if k > 0 else None


def _estimated_kv_elements_per_layer(meta: Dict[str, Any]) -> Optional[list]:
    """(K, V) cache elements per token of each block, from the attention metadata, or None."""
    arch = str(meta.get("general.architecture") or "")
    p = f"{arch}."
    blocks = int(meta.get(p + "block_count") or 0)
    heads = meta.get(p + "attention.head_count")
    embd = int(meta.get(p + "embedding_length") or 0)
    if blocks <= 0:
        return None
    if heads in (None, 0, []):
        # no head counts: full multi-head attention is the most a layer of this width can cache
        return [(embd, embd)] * blocks if embd > 0 else None
    n_head = _per_layer(heads, blocks)
    n_head_kv = _per_layer(meta.get(p + "attention.head_count_kv", heads), blocks)
    head_dim = embd // max(1, max(n_head)) if embd else 0
    key_len = max(int(meta.get(p + "attention.key_length") or head_dim),
                  int(meta.get(p + "attention.key_length_swa") or 0))
    val_len = max(int(meta.get(p + "attention.value_length") or key_len),
                  int(meta.get(p + "attention.value_length_swa") or 0))
    lora = int(meta.get(p + "attention.kv_lora_rank") or 0)
    if lora:                         # multi-head latent attention caches the compressed form
        key_len = lora + int(meta.get(p + "rope.dimension_count") or 0)
        val_len = lora
        n_head_kv = [1 if h else 0 for h in n_head_kv]
    interval = int(meta.get(p + "full_attention_interval") or 0)
    if interval > 1:                 # hybrid: the other layers keep a fixed-size recurrent state
        n_head_kv = [h if (i + 1) % interval == 0 else 0 for i, h in enumerate(n_head_kv)]
    shared = int(meta.get(p + "attention.shared_kv_layers") or 0)
    if 0 < shared < blocks:          # these layers reuse an earlier layer's cache
        n_head_kv = n_head_kv[:blocks - shared] + [0] * shared
    if sum(n_head_kv) <= 0 or key_len <= 0:
        return None
    per_block = [(h * key_len, h * val_len) for h in n_head_kv]
    return [per_block[b] for b in layer_slots(meta)]       # a repeated pass caches as its block does


def _record_path() -> Path:
    from eli.core.paths import get_paths
    path = Path(get_paths().artifacts_dir) / "runtime" / "model_sizes.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _model_key(model_path) -> Optional[str]:
    try:
        p = Path(model_path).expanduser()
        return f"{p.name}|{p.stat().st_size}"
    except (OSError, TypeError, ValueError):
        return None


def _records() -> Dict[str, Any]:
    try:
        data = json.loads(_record_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def kv_elements_per_token(model_path) -> Optional[Tuple[int, int, str]]:
    """(K, V, source) cache elements per token: "measured" by a load on this machine, else
    "estimated" from the file. None when neither is available."""
    key = _model_key(model_path)
    if key:
        got = _records().get(key) or {}
        if int(got.get("kv_k_elements") or 0) > 0:
            return int(got["kv_k_elements"]), int(got.get("kv_v_elements") or 0), "measured"
    head = _header(model_path)
    est = _estimated_kv_elements(head.meta) if head else None
    return (est[0], est[1], "estimated") if est else None


def kv_bytes_per_token(model_path, cache_type_k: Optional[str] = None,
                       cache_type_v: Optional[str] = None) -> Optional[float]:
    got = kv_elements_per_token(model_path)
    if not got:
        return None
    k, v, _source = got
    return (k * bytes_per_element(effective_cache_type(cache_type_k))
            + v * bytes_per_element(effective_cache_type(cache_type_v or cache_type_k)))


def kv_bytes_per_layer(model_path, cache_type_k: Optional[str] = None,
                       cache_type_v: Optional[str] = None) -> Optional[list]:
    """KV cache bytes per token of each block: the file's per-layer layout, scaled to the measured
    total when a load on this machine has recorded one (kv_elements_per_token). None when unknown."""
    head = _header(model_path)
    per_layer = _estimated_kv_elements_per_layer(head.meta) if head else None
    total = kv_elements_per_token(model_path)
    if not per_layer or not total:
        return None
    est_k = sum(x[0] for x in per_layer) or 1
    est_v = sum(x[1] for x in per_layer) or 1
    bk = bytes_per_element(effective_cache_type(cache_type_k))
    bv = bytes_per_element(effective_cache_type(cache_type_v or cache_type_k))
    return [k * total[0] / est_k * bk + v * total[1] / est_v * bv for k, v in per_layer]


_KV_LINE = re.compile(
    r"llama_kv_cache:\s*size\s*=\s*[\d.]+\s*MiB\s*\(\s*(\d+)\s*cells.*?"
    r"K\s*\((\w+)\):\s*([\d.]+)\s*MiB,\s*V\s*\((\w+)\):\s*([\d.]+)\s*MiB")


def record_load_report(model_path, log_lines: Iterable[str]) -> Optional[Tuple[int, int]]:
    """Read llama.cpp's KV report from a load's log and keep it for this model file.

    llama.cpp prints one line per cache (a model with sliding-window layers has two); each gives
    its cell count and the K and V bytes with their types, so elements per token follow exactly
    whatever cache type that load used."""
    k = v = 0.0
    for line in "".join(str(x) for x in (log_lines or [])).splitlines():
        m = _KV_LINE.search(line)
        if not m:
            continue
        cells = max(1, int(m.group(1)))
        k += float(m.group(3)) * MIB / cells / bytes_per_element(m.group(2))
        v += float(m.group(5)) * MIB / cells / bytes_per_element(m.group(4))
    key = _model_key(model_path)
    if k <= 0 or not key:
        return None
    measured = (int(round(k)), int(round(v)))
    try:
        records = _records()
        records[key] = {**(records.get(key) or {}),
                        "kv_k_elements": measured[0], "kv_v_elements": measured[1]}
        _record_path().write_text(json.dumps(records, indent=2), encoding="utf-8")
    except Exception:
        log.debug("gguf_sizes: could not keep the measured KV size", exc_info=True)
    return measured
