"""The sentinel that distinguishes "pass" from "route() returns None".

A stage returning ``None`` means "try the next one"; ``ROUTE_NONE`` makes route() return ``None``
at once, leaving the utterance unrouted for the priority pipeline's own fallback.
"""
from __future__ import annotations


class _RouteNone:
    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "ROUTE_NONE"

    def __bool__(self) -> bool:
        return False


ROUTE_NONE = _RouteNone()

__all__ = ["ROUTE_NONE"]
