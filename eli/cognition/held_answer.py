"""An answer held to a grammar, likeliest tokens first.

llama.cpp holds every token of the vocabulary against the grammar at each step: with 150,000 of them and the grammar of ELI's
actions, 1.8 s of processor time for one short answer. Only the likeliest that the grammar admits can be written (one at
temperature 0, else top_k), so they are looked for among the likeliest of all, and in the whole vocabulary only when the grammar
admits too few of those. The answer is the same one."""
from __future__ import annotations

import ctypes
import math
import weakref
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from eli.utils.log import get_logger

log = get_logger(__name__)


class LikeliestFirst:
    """The logits processor of one answer: it leaves the tokens that can be written next, `count` of them or all there are."""

    def __init__(self, llm: Any, grammar: Any, count: int, repeat_penalty: float) -> None:
        import llama_cpp
        self._cpp = llama_cpp
        self._held = llama_cpp.llama_sampler_init_grammar(
            llm._model.vocab, grammar._grammar.encode("utf-8"), grammar._root.encode("utf-8"))
        if not self._held:
            raise ValueError("llama.cpp did not read the grammar")
        weakref.finalize(self, llama_cpp.llama_sampler_free, self._held)
        self._count, self._repeat, self._back = count, float(repeat_penalty or 1.0), int(llm.last_n_tokens_size)
        self._start = self._read = None
        self.written: List[Tuple[int, float]] = []   # each token and the log of the chance the model gave it, among all

    def __call__(self, ids: Any, scores: Any) -> Any:
        if self._start is None:
            self._start = self._read = len(ids)
        for token in ids[self._read:]:
            self._cpp.llama_sampler_accept(self._held, int(token))
        self._read = len(ids)
        logits = np.array(scores, dtype=np.float32)
        if self._repeat != 1.0 and self._back:   # as llama.cpp does after this to what is left
            seen = np.unique(np.asarray(ids[self._start:][-self._back:], dtype=np.intp))
            logits[seen] = np.where(logits[seen] <= 0, logits[seen] * self._repeat, logits[seen] / self._repeat)
        can = self._can_be_written(logits)
        left = np.full_like(logits, -np.inf)
        left[can] = np.asarray(scores)[can]
        if self._count == 1 and len(can):
            all_of_them = np.asarray(scores, dtype=np.float64)
            top = all_of_them.max()
            self.written.append((int(can[0]), float(all_of_them[can[0]] - top - np.log(np.exp(all_of_them - top).sum()))))
        return left

    def _can_be_written(self, logits: np.ndarray) -> np.ndarray:
        every = len(logits)
        for few in (self._count, max(self._count, math.isqrt(every)), every):
            ids = np.arange(every) if few >= every else np.array([logits.argmax()]) if few == 1 else np.argpartition(logits, every - few)[every - few:]
            admitted = self._admitted(ids, logits[ids])
            can = np.isfinite(admitted)
            if can.sum() >= self._count or few >= every:
                break
        if self._count == 1 and can.any():
            can &= admitted == admitted.max()
        return ids[can]

    def _admitted(self, ids: np.ndarray, logits: np.ndarray) -> np.ndarray:
        """These tokens' logits, -inf for those the grammar does not admit next."""
        cpp = self._cpp
        rows = (cpp.llama_token_data * len(ids))()
        table = np.frombuffer(rows, dtype=np.dtype([("id", np.int32), ("logit", np.float32), ("p", np.float32)]))
        table["id"], table["logit"] = ids, logits
        given = cpp.llama_token_data_array(data=ctypes.cast(rows, ctypes.POINTER(cpp.llama_token_data)), size=len(ids), selected=-1, sorted=False)
        cpp.llama_sampler_apply(self._held, ctypes.byref(given))
        return table["logit"].copy()


def chance_of(written: Sequence[Tuple[bytes, float]], value: str) -> Optional[float]:
    """The chance the model gave `value`, a quoted value of an answer it wrote in these pieces; None when it is not there."""
    said, name = b"".join(piece for piece, _ in written), str(value).encode("utf-8")
    start = said.rfind(b'"' + name + b'"') + 1
    if not start or not name:
        return None
    at, logs = 0, 0.0
    for piece, log_chance in written:
        if at < start + len(name) and at + len(piece) > start:
            logs += log_chance
        at += len(piece)
    return math.exp(min(0.0, logs))


def held_to(llm: Any, grammar: Any, temperature: Any, top_k: Any, repeat_penalty: Any) -> Dict[str, Any]:
    """What to call `llm` with so that its answer keeps to `grammar`: likeliest tokens first, or llama.cpp's own way for a
    model that is not llama.cpp's here, or when any token may be drawn (no top_k)."""
    count = 1 if temperature == 0 else int(top_k or 0)
    if grammar is None or count < 1 or getattr(getattr(llm, "_model", None), "vocab", None) is None:
        return {"grammar": grammar}
    try:
        from llama_cpp import LogitsProcessorList
        return {"grammar": None, "logits_processor": LogitsProcessorList([LikeliestFirst(llm, grammar, count, repeat_penalty)])}
    except (AttributeError, ImportError, ValueError):
        log.debug("the grammar is held by llama.cpp", exc_info=True)
        return {"grammar": grammar}
