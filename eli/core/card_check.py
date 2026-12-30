"""Whether each graphics card here gives the answers the processor gives, found out once per engine build and card.

A card can load a model, take every layer and write nonsense, or end the program at its first word: AMD cards in Intel
Macs do both under Metal, and give gibberish through Vulkan with flash attention on. No list of cards is ever complete,
so the card is asked. A model of under a megabyte, made here from fixed random numbers and quantised the way chat
models are, runs on the processor and on each card, with and without flash attention, in a process of its own: a card
that ends the program ends that one. An answer may differ from the processor's by less than the quantising itself
changed it. What a card fails is not used; the rest of it, the other cards and the processor are.
"""
from __future__ import annotations

import ctypes
import functools
import hashlib
import json
import os
import platform
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from eli.utils.log import get_logger

log = get_logger(__name__)

RIGHT, WRONG, ENDED, UNKNOWN = "right", "wrong", "ended the program", "unknown"
PLAIN, FLASH = "plain", "flash"
_U32, _F32, _I32, _TEXT, _LIST = 4, 6, 5, 8, 9
_WIDTH, _LAYERS, _CONTEXT, _READ, _WRITTEN = 256, 2, 256, 96, 8

_lock = threading.Lock()
_known: Dict[str, Dict[str, Any]] = {}


# ── the test model ────────────────────────────────────────────────────────────────────────────────

def _text(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _value(v: Any) -> bytes:
    if isinstance(v, str):
        return struct.pack("<I", _TEXT) + _text(v)
    if isinstance(v, float):
        return struct.pack("<If", _F32, v)
    if isinstance(v, int):
        return struct.pack("<II", _U32, v)
    kind = {str: _TEXT, float: _F32, int: _I32}[type(v[0])]
    items = b"".join(_text(x) if kind == _TEXT else struct.pack("<f" if kind == _F32 else "<i", x) for x in v)
    return struct.pack("<IIQ", _LIST, kind, len(v)) + items


def write_model(path: Path) -> Path:
    """A llama of two layers over the 256 bytes, its weights fixed random numbers, as a GGUF file."""
    import numpy as np
    tokens = ["<unk>", "<s>", "</s>"] + [f"<0x{b:02X}>" for b in range(256)]
    meta = {"general.architecture": "llama", "general.name": path.stem, "general.alignment": 32,
            "llama.context_length": 2048, "llama.embedding_length": _WIDTH, "llama.block_count": _LAYERS,
            "llama.feed_forward_length": 2 * _WIDTH, "llama.attention.head_count": 8,
            "llama.attention.head_count_kv": 4, "llama.rope.dimension_count": _WIDTH // 8,
            "llama.attention.layer_norm_rms_epsilon": 1e-5, "tokenizer.ggml.model": "llama",
            "tokenizer.ggml.tokens": tokens, "tokenizer.ggml.scores": [0.0] * len(tokens),
            "tokenizer.ggml.token_type": [2, 3, 3] + [6] * 256, "tokenizer.ggml.bos_token_id": 1,
            "tokenizer.ggml.eos_token_id": 2, "tokenizer.ggml.unknown_token_id": 0}
    w = _WIDTH
    shapes = {"token_embd.weight": (len(tokens), w), "output_norm.weight": (w,), "output.weight": (len(tokens), w)}
    for n in range(_LAYERS):
        shapes.update({f"blk.{n}.attn_norm.weight": (w,), f"blk.{n}.ffn_norm.weight": (w,),
                       f"blk.{n}.attn_q.weight": (w, w), f"blk.{n}.attn_output.weight": (w, w),
                       f"blk.{n}.attn_k.weight": (w // 2, w), f"blk.{n}.attn_v.weight": (w // 2, w),
                       f"blk.{n}.ffn_gate.weight": (2 * w, w), f"blk.{n}.ffn_up.weight": (2 * w, w),
                       f"blk.{n}.ffn_down.weight": (w, 2 * w)})
    random = np.random.default_rng(1)
    head = b"GGUF" + struct.pack("<IQQ", 3, len(shapes), len(meta)) + b"".join(_text(k) + _value(v) for k, v in meta.items())
    at, body = 0, b""
    for name, shape in shapes.items():
        numbers = (np.ones(shape) if len(shape) == 1 else random.normal(0, 1 if "embd" in name else 0.08, shape)).astype("<f4")
        head += _text(name) + struct.pack("<I", len(shape)) + b"".join(struct.pack("<Q", n) for n in reversed(shape))
        head += struct.pack("<IQ", 0, at)
        raw = numbers.tobytes()
        raw += b"\0" * (-len(raw) % 32)
        body += raw
        at += len(raw)
    path.write_bytes(head + b"\0" * (-len(head) % 32) + body)
    return path


def _quantised(plain: Path, out: Path) -> Path:
    import llama_cpp
    p = llama_cpp.llama_model_quantize_default_params()
    p.ftype = llama_cpp.LLAMA_FTYPE_MOSTLY_Q4_K_M
    p.nthread = 1
    if llama_cpp.llama_model_quantize(str(plain).encode(), str(out).encode(), ctypes.byref(p)) != 0:
        raise RuntimeError("the engine could not quantise the test model")
    return out


def _answers(model: Path, *, card: Optional[int] = None, flash: bool = False):
    """What the model says after each word: a text read as one batch, then word by word (other kernels)."""
    import llama_cpp
    import numpy as np
    where = (dict(n_gpu_layers=0, offload_kqv=False, op_offload=False) if card is None else
             dict(n_gpu_layers=-1, main_gpu=card, split_mode=llama_cpp.LLAMA_SPLIT_MODE_NONE))
    llm = llama_cpp.Llama(model_path=str(model), n_ctx=_CONTEXT, n_batch=_READ, logits_all=True, flash_attn=flash,
                          verbose=False, **where)
    said = [int(t) for t in np.random.default_rng(2).integers(3, 259, _READ + _WRITTEN)]
    llm.eval(said[:_READ])
    for token in said[_READ:]:
        llm.eval([token])
    got = np.array(llm._scores[:len(said)], dtype="f8")
    llm.close()
    return got


def alike(a, b) -> float:
    """The least alike pair of two runs' answers: 1 the same, 0 unrelated, -1 when one holds no numbers."""
    import numpy as np
    if a.shape != b.shape or not (np.isfinite(a).all() and np.isfinite(b).all()):
        return -1.0
    a, b = a - a.mean(1, keepdims=True), b - b.mean(1, keepdims=True)
    size = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
    return float(((a * b).sum(1) / np.where(size == 0, 1, size)).min())


# ── the process that asks the cards ───────────────────────────────────────────────────────────────

def _say(**line: Any) -> None:
    print("card-check " + json.dumps(line), flush=True)


def main(pack: str = "", done: Sequence[str] = ()) -> int:
    """Run every card not in `done` ("0 plain"), each step said before it starts and when it is over."""
    from eli.core import gpu_pack_runtime, load_plan
    if pack:
        gpu_pack_runtime._import_gpu_pack_module().preload_native_libs(pack)
        sys.path.insert(0, pack)
        import llama_cpp  # noqa: F401 - before anything can choose the installed pack
    cards = load_plan.listed()
    _say(cards=[_name(c) for c in cards])
    if not cards:
        return 0
    with tempfile.TemporaryDirectory(prefix="eli-card-") as folder:
        plain = write_model(Path(folder) / "plain.gguf")
        small = _quantised(plain, Path(folder) / "small.gguf")
        right = _answers(small)
        least = alike(_answers(plain), right)
        for card in cards:
            for way in (PLAIN, FLASH):
                step = f"{card.index} {way}"
                if step in done:
                    continue
                _say(step=step)
                began = time.perf_counter()
                try:
                    near = alike(right, _answers(small, card=card.index, flash=way == FLASH))
                    _say(step=step, got=RIGHT if near > least else WRONG, alike=round(near, 5), least=round(least, 5),
                         s=round(time.perf_counter() - began, 2))
                except Exception as err:
                    # a model that could not be placed says nothing of the card's answers; a word it could not work out does
                    said = f"{type(err).__name__}: {err}"[:300]
                    _say(step=step, got=WRONG if "llama_decode" in said else UNKNOWN, why=said)
    return 0


# ── what is remembered ────────────────────────────────────────────────────────────────────────────

def _name(card: Any) -> str:
    return f"{card.name} {card.description}".strip()


def _file() -> Path:
    from eli.core.paths import get_paths
    return Path(get_paths().artifacts_dir) / "card_check.json"


@functools.lru_cache(maxsize=None)
def _key(package_dir: Path) -> str:
    """This engine build on this system: another build, or another version of the system or of its card driver, is
    asked again."""
    from eli.core.llama_cpu_compat import runtime_identity
    try:
        driver = Path("/proc/driver/nvidia/version").read_text(encoding="utf-8", errors="replace")
    except OSError:
        driver = ""
    return hashlib.sha1("|".join((runtime_identity(package_dir), platform.platform(), platform.version(), driver))
                        .encode()).hexdigest()


def _remembered(key: str) -> Dict[str, Any]:
    with _lock:
        if key not in _known:
            try:
                saved = json.loads(_file().read_text(encoding="utf-8"))
                _known[key] = dict(saved["cards"]) if saved.get("key") == key else {}
            except (OSError, ValueError, KeyError, TypeError):
                _known[key] = {}
        return _known[key]


def _remember(key: str, cards: Dict[str, Any]) -> None:
    with _lock:
        _known[key] = cards
    try:
        from eli.core.secure_io import secure_write_text
        secure_write_text(_file(), json.dumps({"key": key, "cards": cards}, indent=1))
    except OSError:
        log.debug("card_check: the result was not kept", exc_info=True)


def found(card: Any) -> Dict[str, str]:
    """{"plain": ..., "flash": ...} as this card did, {} when it was never asked."""
    try:
        import llama_cpp
        return _remembered(_key(Path(llama_cpp.__file__).parent)).get(_name(card)) or {}
    except Exception:
        log.debug("card_check: nothing is known of this card", exc_info=True)
        return {}


def fails(card: Any, way: str = PLAIN) -> bool:
    return found(card).get(way) in (WRONG, ENDED)


def why_not(card: Any) -> str:
    """Why a card is not used, in a sentence."""
    got = found(card).get(PLAIN)
    what = "ended the test" if got == ENDED else "gave other answers than the processor"
    return f"{card.description or card.name} is not used: in ELI's test on this computer it {what}"


# ── asking ────────────────────────────────────────────────────────────────────────────────────────

_CHILD = ("import sys; sys.path.insert(0, {root!r}); from eli.core import card_check; "
          "raise SystemExit(card_check.main({pack!r}, {done!r}))")


def ask(pack: str = "", *, timeout_s: float = 180.0, child: str = "") -> Dict[str, Dict[str, Any]]:
    """Ask every card now: the engine this process would use, or the pack in the folder `pack`. A process that ends in
    the middle of a step is started again for the steps after it, and that step is asked a second time first: a card
    with no memory left for a moment ends a program too."""
    root = str(Path(__file__).resolve().parents[2])
    cards: List[str] = []
    got: Dict[str, str] = {}
    ended: Dict[str, int] = {}
    until = time.monotonic() + timeout_s
    while True:
        code = (child or _CHILD).format(root=root, pack=str(pack), done=sorted(got))
        running, over, tail = "", False, ""
        try:
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, errors="replace",
                                 timeout=max(1.0, until - time.monotonic()), env=dict(os.environ))
            text, over, tail = out.stdout or "", out.returncode == 0, (out.stderr or "").strip()[-400:]
        except subprocess.TimeoutExpired as late:
            text = late.stdout or ""
            text = text.decode("utf-8", "replace") if isinstance(text, bytes) else text
        for line in text.splitlines():
            if not line.startswith("card-check "):
                continue
            said = json.loads(line.split(" ", 1)[1])
            cards = said.get("cards", cards)
            running = said["step"] if "step" in said and "got" not in said else ""
            if "got" in said:
                got[said["step"]] = said["got"]
            log.debug("[CARD] %s", line)
        if over or not running or time.monotonic() >= until:
            if not over:
                log.debug("[CARD] the test did not finish: %s", tail or f"no answer in {timeout_s:.0f} s")
            break
        ended[running] = ended.get(running, 0) + 1
        if ended[running] > 1:
            got[running] = ENDED
            log.debug("[CARD] step %s ended the test twice: %s", running, tail)
    return {name: {way: got.get(f"{i} {way}", UNKNOWN) for way in (PLAIN, FLASH)} for i, name in enumerate(cards)}


def ensure() -> None:
    """Ask the cards this engine sees when one of them was never asked with this build of it."""
    if (os.environ.get("ELI_CARD_CHECK", "1") or "1").strip().lower() in ("0", "false", "no", "off"):
        return
    from eli.core import load_plan
    cards = load_plan.listed()
    if not cards or all(found(c) for c in cards):
        return
    import llama_cpp
    log.info("[CARD] testing %s once, against the processor's answers", " and ".join(_name(c) for c in cards))
    began = time.monotonic()
    got = ask()
    _remember(_key(Path(llama_cpp.__file__).parent),
              {_name(c): got.get(_name(c)) or {PLAIN: UNKNOWN, FLASH: UNKNOWN} for c in cards})
    log.info("[CARD] %s (%.0f s)", "; ".join(f"{_name(c)}: {found(c)[PLAIN]}, with flash attention {found(c)[FLASH]}"
                                              for c in cards), time.monotonic() - began)


def pack_fails(pack: str | Path) -> str:
    """Why the GPU pack in this folder is no use here, "" when a card of it answers rightly or could not be asked. What
    is found is kept, so the first model that loads with the pack does not ask again."""
    got = ask(str(pack))
    _remember(_key(Path(pack) / "llama_cpp"), got)
    if not got or any(ways[PLAIN] in (RIGHT, UNKNOWN) for ways in got.values()):
        return ""
    return "; ".join(f"{name}: {ways[PLAIN]}" for name, ways in got.items())


if __name__ == "__main__":
    print(json.dumps(ask(), indent=1))
