"""An embedding model of a few kilobytes that llama.cpp really loads: one layer of random numbers over the 256 bytes, its
vectors the mean of its tokens'. `seed`, `width` and the file's name make another model of it; `pooling` 4 makes a reranker.
Its vectors carry a text's letters, not its meaning."""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np

_U32, _F32, _I32, _TEXT, _LIST = 4, 6, 5, 8, 9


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


def write(path: Path, *, seed: int = 1, width: int = 32, pooling: int = 1, context: int = 2048) -> Path:
    tokens = ["<unk>", "<s>", "</s>"] + [f"<0x{b:02X}>" for b in range(256)]
    meta = {"general.architecture": "llama", "general.name": path.stem, "general.alignment": 32,
            "llama.context_length": context, "llama.embedding_length": width, "llama.block_count": 1,
            "llama.feed_forward_length": 2 * width, "llama.attention.head_count": 2, "llama.attention.head_count_kv": 2,
            "llama.rope.dimension_count": width // 2, "llama.attention.layer_norm_rms_epsilon": 1e-5,
            "llama.pooling_type": pooling,
            "tokenizer.ggml.model": "llama", "tokenizer.ggml.tokens": tokens, "tokenizer.ggml.scores": [0.0] * len(tokens),
            "tokenizer.ggml.token_type": [2, 3, 3] + [6] * 256, "tokenizer.ggml.bos_token_id": 1,
            "tokenizer.ggml.eos_token_id": 2, "tokenizer.ggml.unknown_token_id": 0}
    random = np.random.default_rng(seed)
    shapes = {"token_embd.weight": (len(tokens), width), "output_norm.weight": (width,), "blk.0.attn_norm.weight": (width,),
              "blk.0.ffn_norm.weight": (width,), **{f"blk.0.attn_{x}.weight": (width, width) for x in ("q", "k", "v", "output")},
              "blk.0.ffn_gate.weight": (2 * width, width), "blk.0.ffn_up.weight": (2 * width, width),
              "blk.0.ffn_down.weight": (width, 2 * width)}
    held = {name: (np.ones(shape) if len(shape) == 1 else random.normal(0, 1 if "embd" in name else 0.05, shape)).astype("<f4")
            for name, shape in shapes.items()}
    head = b"GGUF" + struct.pack("<IQQ", 3, len(held), len(meta))
    head += b"".join(_text(k) + _value(v) for k, v in meta.items())
    at, body = 0, b""
    for name, numbers in held.items():
        head += _text(name) + struct.pack("<I", numbers.ndim) + b"".join(struct.pack("<Q", n) for n in reversed(numbers.shape))
        head += struct.pack("<IQ", 0, at)
        raw = numbers.tobytes()
        raw += b"\0" * (-len(raw) % 32)
        body += raw
        at += len(raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")   # swapped in as a download is: the one open now stays whole
    part.write_bytes(head + b"\0" * (-len(head) % 32) + body)
    return part.replace(path)


def use(monkeypatch, path: Path, **made):
    """Memory's embedder is now this one, as after choosing it and starting ELI again: gives the store that uses it."""
    from eli.memory import vector_store
    monkeypatch.setenv("ELI_EMBED_MODEL_PATH", str(write(path, **made)))
    if vector_store._store is not None:
        vector_store._store.close()
    monkeypatch.setattr(vector_store, "_store", None)
    return vector_store.get_vector_store()
