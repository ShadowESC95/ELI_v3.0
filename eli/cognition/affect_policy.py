"""Where how the user feels changes what ELI does, not only how it sounds: four named switches, set from the
mood the reads add up to (affect_state) and the last read's word for it. Nothing below the significance point
changes anything, and crisis is the crisis guard's."""
from __future__ import annotations

import math
from dataclasses import dataclass, asdict
from typing import Any, Dict

from eli.cognition.epistemics import Z_SIG
from eli.utils.log import get_logger

log = get_logger(__name__)

_MIN_CONFIDENCE = math.erf(Z_SIG / math.sqrt(2.0))

_FRUSTRATED = {"angry", "irritated", "frustrated", "annoyed"}
_LOW = {"sad", "tired", "exhausted", "down", "low"}
_CRISIS = {"despairing", "hopeless", "suicidal"}


@dataclass(frozen=True)
class AffectPolicy:
    """What ELI should *do* differently right now."""
    prefer_brevity: bool = False
    defer_proactive: bool = False
    offer_to_take_over: bool = False
    prefer_certainty: bool = False
    detected: str = "neutral"
    confidence: float = 0.0
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def active(self) -> bool:
        return (self.prefer_brevity or self.defer_proactive
                or self.offer_to_take_over or self.prefer_certainty)


_NEUTRAL = AffectPolicy(reason="no confident read")


def _read() -> tuple[str, float]:
    try:
        from eli.cognition import tone_adaptor
        cur = tone_adaptor.current_tone() or {}
        return str(cur.get("detected") or "neutral").lower(), float(cur.get("confidence") or 0.0)
    except Exception:
        log.debug("affect_policy: tone read unavailable", exc_info=True)
        return "neutral", 0.0


def _state(user_id: str = "") -> tuple[str, float, int]:
    """The mood's label, the chance it is meant and how many reads it has held over; ("", 0.0, 0) unread."""
    try:
        from eli.cognition.affect_state import estimate
        affect = estimate(user_id)
        return str(affect.label or ""), float(affect.confidence or 0.0), int(affect.run_length)
    except (ImportError, OSError, ValueError) as failure:
        log.debug("affect_policy: state unavailable: %s", failure)
        return "", 0.0, 0


def current_policy(user_id: str = "") -> AffectPolicy:
    """The switches the user's mood sets: the state behind the reads, named by the last read's word."""
    detected, confidence = _read()
    if detected in _CRISIS:
        return AffectPolicy(detected=detected, confidence=confidence,
                            reason="crisis handling owns this state")
    label, state_confidence, run = _state(user_id)
    if label == "neutral" and state_confidence < _MIN_CONFIDENCE:
        label = ""
    if label:
        from eli.cognition.emotion_timeline import STATE_AS_EMOTION, valence_of
        if label != "neutral" and valence_of(detected) != label:
            detected = STATE_AS_EMOTION.get(label, detected)
        confidence = state_confidence if label != "neutral" else min(confidence, state_confidence)
    if confidence < _MIN_CONFIDENCE or detected in ("neutral", "") or label == "neutral":
        return _NEUTRAL
    if detected in _FRUSTRATED:
        return AffectPolicy(
            prefer_brevity=True,
            defer_proactive=True,
            prefer_certainty=True,
            offer_to_take_over=run >= 2,
            detected=detected, confidence=confidence,
            reason=(f"{detected} at {confidence:.2f}"
                    + (f"; held over {run} reads" if run >= 2 else "")),
        )

    if detected in _LOW:
        return AffectPolicy(
            defer_proactive=True,
            prefer_brevity=True,
            detected=detected, confidence=confidence,
            reason=f"{detected} at {confidence:.2f} — holding non-urgent initiative",
        )

    return AffectPolicy(detected=detected, confidence=confidence,
                        reason="no behavioural change for this state")


def should_defer_proactive(user_id: str = "") -> tuple[bool, str]:
    """Whether to hold ELI's own initiative now, and why."""
    p = current_policy(user_id)
    return p.defer_proactive, p.reason


def directive() -> str:
    """The switches as an instruction for the prompt; empty when none is on."""
    p = current_policy()
    if not p.active:
        return ""
    parts = []
    if p.prefer_brevity:
        parts.append("Answer directly and briefly — no preamble, no hedging, no restating the question.")
    if p.prefer_certainty:
        parts.append("Do not speculate; if you are not sure, check or say you don't know.")
    if p.offer_to_take_over:
        parts.append("This has failed more than once — offer to do it yourself rather than explaining again.")
    return " ".join(parts)
