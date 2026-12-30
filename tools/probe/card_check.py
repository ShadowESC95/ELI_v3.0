"""Does this computer's graphics card give the answers its processor gives?

A card can load a model, take every layer and write nonsense: AMD cards in Intel Macs do under Metal, and under
Vulkan with flash attention. No list of cards can be complete, so the card is asked: a model of half a megabyte,
made here from fixed random numbers in the quantisation most people use, is run on the processor and on the card.
"""
from __future__ import annotations

import ctypes
import json
import struct
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

_U32, _F32, _I32, _TEXT, _LIST = 4, 6, 5, 8, 9
WIDTH, LAYERS, CONTEXT = 256, 2, 256
SAME = 0.99   # how alike two answers must be; the rounding of different kernels leaves them above it


def _text(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("<Q", len(raw)) + raw


def _value(v) -> bytes:
    if isinstance(v, str):
        return struct.pack("<I", _TEXT) + _text(v)
    if isinstance(v, float):
        return struct.pack("<If", _F32, v)
    if isinstance(v, int):
        return struct.pack("<II", _U32, v)
    kind = {str: _TEXT, float: _F32, int: _I32}[type(v[0])]
    items = b"".join(_text(x) if kind == _TEXT else struct.pack("<f" if kind == _F32 else "<i", x) for x in v)
    return struct.pack("<IIQ", _LIST, kind, len(v)) + items


def write(path: Path) -> Path:
    tokens = ["<unk>", "<s>", "</s>"] + [f"<0x{b:02X}>" for b in range(256)]
    meta = {"general.architecture": "llama", "general.name": path.stem, "general.alignment": 32,
            "llama.context_length": 2048, "llama.embedding_length": WIDTH, "llama.block_count": LAYERS,
            "llama.feed_forward_length": 2 * WIDTH, "llama.attention.head_count": 8, "llama.attention.head_count_kv": 4,
            "llama.rope.dimension_count": WIDTH // 8, "llama.attention.layer_norm_rms_epsilon": 1e-5,
            "tokenizer.ggml.model": "llama", "tokenizer.ggml.tokens": tokens, "tokenizer.ggml.scores": [0.0] * len(tokens),
            "tokenizer.ggml.token_type": [2, 3, 3] + [6] * 256, "tokenizer.ggml.bos_token_id": 1,
            "tokenizer.ggml.eos_token_id": 2, "tokenizer.ggml.unknown_token_id": 0}
    random = np.random.default_rng(1)
    shapes = {"token_embd.weight": (len(tokens), WIDTH), "output_norm.weight": (WIDTH,), "output.weight": (len(tokens), WIDTH)}
    for n in range(LAYERS):
        shapes |= {f"blk.{n}.attn_norm.weight": (WIDTH,), f"blk.{n}.ffn_norm.weight": (WIDTH,),
                   f"blk.{n}.attn_q.weight": (WIDTH, WIDTH), f"blk.{n}.attn_output.weight": (WIDTH, WIDTH),
                   f"blk.{n}.attn_k.weight": (WIDTH // 2, WIDTH), f"blk.{n}.attn_v.weight": (WIDTH // 2, WIDTH),
                   f"blk.{n}.ffn_gate.weight": (2 * WIDTH, WIDTH), f"blk.{n}.ffn_up.weight": (2 * WIDTH, WIDTH),
                   f"blk.{n}.ffn_down.weight": (WIDTH, 2 * WIDTH)}
    held = {name: (np.ones(shape) if len(shape) == 1 else random.normal(0, 1 if "embd" in name else 0.08, shape)).astype("<f4")
            for name, shape in shapes.items()}
    head = b"GGUF" + struct.pack("<IQQ", 3, len(held), len(meta)) + b"".join(_text(k) + _value(v) for k, v in meta.items())
    at, body = 0, b""
    for name, numbers in held.items():
        head += _text(name) + struct.pack("<I", numbers.ndim) + b"".join(struct.pack("<Q", n) for n in reversed(numbers.shape))
        head += struct.pack("<IQ", 0, at)
        raw = numbers.tobytes()
        raw += b"\0" * (-len(raw) % 32)
        body += raw
        at += len(raw)
    path.write_bytes(head + b"\0" * (-len(head) % 32) + body)
    return path


def quantised(plain: Path, out: Path) -> Path:
    import llama_cpp
    p = llama_cpp.llama_model_quantize_default_params()
    p.ftype = llama_cpp.LLAMA_FTYPE_MOSTLY_Q4_K_M
    p.nthread = 2
    if llama_cpp.llama_model_quantize(str(plain).encode(), str(out).encode(), ctypes.byref(p)) != 0:
        raise RuntimeError("the engine could not make the test model")
    return out


def answers(model: Path, layers: int, flash: bool) -> tuple[np.ndarray, float]:
    """What the model says after each word: read as one batch, then word by word (other kernels)."""
    import llama_cpp
    started = time.perf_counter()
    llm = llama_cpp.Llama(model_path=str(model), n_ctx=CONTEXT, n_batch=128, n_gpu_layers=layers, logits_all=True,
                          offload_kqv=layers != 0, op_offload=layers != 0, flash_attn=flash, verbose=False)
    asked = [int(t) for t in np.random.default_rng(2).integers(3, 259, 104)]
    llm.eval(asked[:96])
    for token in asked[96:]:
        llm.eval([token])
    said = np.array(llm._scores[:len(asked)], dtype="f8")
    llm.close()
    return said, time.perf_counter() - started


def alike(a: np.ndarray, b: np.ndarray) -> float:
    """The least alike pair of answers: 1 the same, 0 unrelated, -1 when one holds no numbers."""
    if a.shape != b.shape or not np.isfinite(b).all():
        return -1.0
    a, b = a - a.mean(1, keepdims=True), b - b.mean(1, keepdims=True)
    size = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
    return float(((a * b).sum(1) / np.where(size == 0, 1, size)).min())


def main() -> int:
    import llama_cpp
    out = {"engine": llama_cpp.__version__, "can_use_a_card": bool(llama_cpp.llama_supports_gpu_offload())}
    with tempfile.TemporaryDirectory() as folder:
        model = quantised(write(Path(folder) / "plain.gguf"), Path(folder) / "small.gguf")
        out["model_bytes"] = model.stat().st_size
        right, out["processor_s"] = answers(model, 0, False)
        print(json.dumps(out), flush=True)
        for name, flash in (("card", False), ("card_flash", True)):
            said, took = answers(model, -1, flash)
            out[name] = {"alike": round(alike(right, said), 5), "right": alike(right, said) > SAME, "s": round(took, 2)}
            print(json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
