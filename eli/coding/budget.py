"""Shared wall-clock budget for the coding agent.

`Deadline` is one absolute instant shared by every loop in a solve (tree search, DAG nodes,
critique passes): pass it down the call chain and check it before each model call. It also
reports expiry while the runtime shuts down, so the same check stops the loops then.
"""
from __future__ import annotations

import logging
import time
from typing import Optional

log = logging.getLogger(__name__)

DEFAULT_SOLVE_BUDGET_S = 600.0


def _shutting_down() -> bool:
    try:
        from eli.cognition.gguf_inference import is_shutting_down
        return bool(is_shutting_down())
    except Exception:
        return False


def _stopped() -> bool:
    from eli.coding.watch import watched
    return watched() is not None and watched().stopped


def why_stopped() -> str:
    return "shutdown" if _shutting_down() else "stopped by the user" if _stopped() else "its time was up"


class Deadline:
    """An absolute wall-clock deadline, safe to share across threads.

    `Deadline(None)` never expires on time alone but still expires at shutdown.
    """

    __slots__ = ("expires_at", "_label", "_fired")

    def __init__(self, budget_s: Optional[float] = DEFAULT_SOLVE_BUDGET_S,
                 *, label: str = "coding") -> None:
        self.expires_at: Optional[float] = (
            time.monotonic() + float(budget_s) if budget_s and budget_s > 0 else None
        )
        self._label = str(label)
        self._fired = False

    @classmethod
    def coerce(cls, value: "Deadline | float | None",
               *, label: str = "coding") -> "Deadline":
        """Accept a Deadline, a raw budget in seconds, or None."""
        if isinstance(value, cls):
            return value
        if isinstance(value, (int, float)):
            return cls(float(value), label=label)
        return cls(None, label=label)

    def remaining(self) -> float:
        if self.expires_at is None:
            return float("inf")
        return max(0.0, self.expires_at - time.monotonic())

    def expired(self) -> bool:
        if _shutting_down() or _stopped():
            return True
        return self.expires_at is not None and time.monotonic() >= self.expires_at

    def check(self, stage: str = "") -> bool:
        """True when work should stop. Logs the first expiry only."""
        if not self.expired():
            return False
        if not self._fired:
            self._fired = True
            reason = why_stopped()
            log.info("[CODING][DEADLINE] %s halted at %s (%s)",
                     self._label, stage or "?", reason)
        return True

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        rem = self.remaining()
        rem_s = "inf" if rem == float("inf") else f"{rem:.0f}s"
        return f"<Deadline {self._label} remaining={rem_s}>"
