"""Silence stderr written by C extensions, at the file-descriptor level.

llama.cpp, PortAudio/ALSA and JACK write straight to fd 2 from C, below anything ``sys.stderr``
controls. Wrap only the narrowest call that prints a known, harmless banner, never one whose
stderr may carry a real diagnosis.
"""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager

from eli.utils.log import get_logger

log = get_logger(__name__)


@contextmanager
def quiet_native_stderr(enabled: bool = True):
    """Redirect fd 2 to os.devnull for the duration of the block.

    Restores the original descriptor even if the body raises. A failure to
    redirect is never fatal: the worst case is the noise the caller wanted gone.
    """
    if not enabled:
        yield
        return

    saved = devnull = None
    try:
        sys.stderr.flush()
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    try:
        saved = os.dup(2)
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 2)
    except Exception:
        # Could not swap the descriptor — carry on unsilenced rather than fail.
        log.debug("native stderr suppression unavailable", exc_info=True)
        _close(saved, devnull)
        yield
        return

    try:
        yield
    finally:
        try:
            os.dup2(saved, 2)
        except Exception:
            log.debug("native stderr restore failed", exc_info=True)
        _close(saved, devnull)


def _close(*fds) -> None:
    for fd in fds:
        if fd is None:
            continue
        try:
            os.close(fd)
        except Exception:
            log.debug("suppressed exception", exc_info=True)
