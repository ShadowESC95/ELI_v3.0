"""Slow work beside the window: a function on a thread of its own, and what came of it handed to a widget on the window's
thread, the only one that may touch a widget."""
from __future__ import annotations

import atexit
from typing import Any, Callable, List, Optional

from PySide6.QtCore import QThread, Signal

from eli.utils.log import get_logger

log = get_logger(__name__)

_RUNNING: List["Worker"] = []


class Worker(QThread):
    done = Signal(object)
    told = Signal(object)

    def __init__(self, fn: Callable[..., Any], telling: bool):
        super().__init__()
        self._fn, self._telling = fn, telling

    def run(self) -> None:
        try:
            came = self._fn(self.told.emit) if self._telling else self._fn()
        except Exception as exc:   # noqa: BLE001 - the widget says it
            log.debug("work beside the window failed", exc_info=True)
            came = {"__error__": str(exc)}
        self.done.emit(came)


def start(fn: Callable[..., Any], on_done: Callable[[Any], None], on_told: Optional[Callable[[Any], None]] = None) -> Worker:
    """Run `fn` on a thread of its own. `on_done`, a method of a widget, gets its result, or {"__error__": why}; with
    `on_told`, `fn` is given a function whose argument reaches that method while the work runs."""
    _RUNNING[:] = [w for w in _RUNNING if w.isRunning()]
    worker = Worker(fn, on_told is not None)
    worker.done.connect(on_done)
    if on_told is not None:
        worker.told.connect(on_told)
    _RUNNING.append(worker)   # a QThread let go while it runs ends the program
    worker.start()
    return worker


@atexit.register
def _wait() -> None:
    for worker in list(_RUNNING):
        worker.wait()
