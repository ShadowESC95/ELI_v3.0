"""Someone following the coding agent while it works: each stage in words, the code as it is written, and their Stop."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

STAGE, WRITING, PIECE = "stage", "writing", "piece"   # a stage in words; a new version begins; the next piece of its code


class Watch:
    def __init__(self, told: Callable[[str, str], None]):
        self._told, self._code, self.stopped = told, False, False

    def stop(self) -> None:
        self.stopped = True

    def tell(self, kind: str, text: str = "") -> None:
        try:
            self._told(kind, text)
        except Exception:   # the page closed: the work goes on without it
            log.debug("nobody follows the coding agent any more", exc_info=True)

    def piece(self, text: str) -> bool:
        """The model's next words; True when it should write no more."""
        if self._code and text:
            self.tell(PIECE, text)
        return self.stopped


_NOW: "ContextVar[Optional[Watch]]" = ContextVar("eli_coding_watch", default=None)


@contextmanager
def watching(watch: Watch):
    token = _NOW.set(watch)
    try:
        yield watch
    finally:
        _NOW.reset(token)


def watched() -> Optional[Watch]:
    return _NOW.get()


def stage(words: str) -> None:
    if _NOW.get() is not None:
        _NOW.get().tell(STAGE, words)


@contextmanager
def writing(words: str):
    """What the model says in here is code."""
    watch = _NOW.get()
    if watch is None:
        yield
        return
    watch.tell(STAGE, words)
    watch.tell(WRITING)
    watch._code = True
    try:
        yield
    finally:
        watch._code = False
