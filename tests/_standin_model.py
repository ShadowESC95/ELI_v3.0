"""A stand-in for a loaded GGUF model, at speeds a test chooses, for timing ELI's own use of the model.

It reads a prompt in chunks of n_batch tokens and writes one token at a time. Like llama.cpp, it reads
ELI's abort (gguf_inference._should_abort_generation, the abort callback) between prompt chunks and the
stopping criteria at each token it writes. Every call is recorded: whether it was background work, when
it started, when its first token came, and whether it was stopped.
"""
from __future__ import annotations

import time

from eli.cognition import gguf_inference as gi


class SlowModel:
    def __init__(self, *, prefill_s: float = 0.0, decode_s: float = 0.0, reply: str = "", reply_tokens: int = 1,
                 n_ctx: int = 8192, n_batch: int = 64):
        self.prefill_s, self.decode_s = prefill_s, decode_s
        self.reply, self.reply_tokens = reply, reply_tokens
        self._n_ctx, self.n_batch = n_ctx, n_batch
        self.calls: list = []
        self.n_tokens = 0
        self._input_ids = [0] * n_ctx

    def n_ctx(self) -> int:
        return self._n_ctx

    def tokenize(self, b, add_bos=False, special=True):
        return list(range(len(b) // 4 + 1))

    def detokenize(self, toks):
        return b"x" * len(toks)

    def reset(self):
        self.n_tokens = 0

    def close(self):
        pass

    def __call__(self, prompt, max_tokens=64, stopping_criteria=None, stream=False, **kw):
        n = len(prompt) // 4 + 1
        rec = {"bg": gi.is_background_inference(), "start": time.monotonic(), "prompt_tokens": n,
               "stopped": False, "tokens": 0, "time_bound": getattr(gi._bg_tls, "deadline", None)}
        self.calls.append(rec)
        done = 0
        while done < n:
            if gi._should_abort_generation(gi.is_background_inference()):
                rec["stopped"] = True
                raise RuntimeError("llama_decode returned 2")
            step = min(self.n_batch, n - done)
            time.sleep(step * self.prefill_s)
            done += step
        rec["first_token"] = time.monotonic()
        ids: list = []
        for _ in range(min(int(max_tokens or 1), self.reply_tokens)):
            if stopping_criteria is not None and any(c(ids, None) for c in stopping_criteria):
                rec["stopped"] = True
                break
            time.sleep(self.decode_s)
            ids.append(1)
        rec["tokens"] = len(ids)
        text = self.reply if not rec["stopped"] else self.reply[: len(ids)]
        return {"choices": [{"text": text}], "usage": {"completion_tokens": len(ids)}}


def install(monkeypatch, model: SlowModel, *, loaded_ago: float = 3600.0) -> SlowModel:
    """`model` as the loaded model, loaded `loaded_ago` seconds ago, with the chat format of a plain
    family (no model file to read one from)."""
    monkeypatch.setattr(gi, "_llm", model)
    monkeypatch.setattr(gi, "_live_runtime_params", {"ts": time.time() - loaded_ago}, raising=False)
    monkeypatch.setattr(gi, "_resolve_family_for_loaded", lambda path=None: "chatml")
    monkeypatch.setattr(gi, "get_model_path", lambda: None)
    monkeypatch.setattr(gi, "loaded_model_path", lambda: None)
    return model
