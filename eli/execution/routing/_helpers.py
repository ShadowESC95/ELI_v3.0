"""Router helper utilities — path/URL/int extraction + normalisation.

Pure leaf helpers lifted from router_enhanced.py (v3 modularisation). No router
back-references; imported back so the dispatch is unchanged.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)


def _mk(
    action: str,
    args: Optional[Dict[str, Any]] = None,
    confidence: float = 0.7,
    *,
    matched_by: Optional[str] = None,
    entities: Optional[Dict[str, Any]] = None,
    need_grounding: Optional[bool] = None,
    required_capabilities: Optional[List[str]] = None,
    allow_chat_without_evidence: Optional[bool] = None,
    task_family: Optional[str] = None,
    meta_extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Canonical route object with debug/planner metadata.

    `meta_extra` merges caller-supplied keys into meta for contracts that carry
    fields with no dedicated parameter (response_contract, requires_plan, …).
    The named parameters win, so a caller cannot quietly redefine matched_by.
    """
    out = {
        "action": action,
        "args": args or {},
        "confidence": float(max(0.0, min(1.0, confidence))),
    }
    meta: Dict[str, Any] = dict(meta_extra or {})
    if matched_by:
        meta["matched_by"] = matched_by
    if entities:
        meta["entities"] = entities
    if need_grounding is not None:
        meta["need_grounding"] = bool(need_grounding)
    if required_capabilities:
        meta["required_capabilities"] = list(required_capabilities)
    if allow_chat_without_evidence is not None:
        meta["allow_chat_without_evidence"] = bool(allow_chat_without_evidence)
    if task_family:
        meta["task_family"] = task_family
    if meta:
        out["meta"] = meta
    return out


def _normalize_text(text: str) -> Tuple[str, str]:
    """
    Returns (raw_clean, low_clean)
    Removes weird whitespace/control chars that can break regexes.
    """
    raw = (text or "")
    raw = raw.replace("\u200b", " ").replace("\ufeff", " ")
    raw = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", raw)
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw, raw.lower()


def _is_likely_url(s: str) -> bool:
    """
    Detects URLs and bare domains (google.com, www.x.y, foo.io/bar).
    Avoids false positives for local files when possible.
    """
    s = s.strip().lower()
    if not s:
        return False

    if s.startswith(("http://", "https://", "www.")):
        return True

    m = re.match(r"^(?:[a-z0-9-]+\.)+(?P<tld>[a-z]{2,24})(?:[:/].*)?$", s)
    if m:
        from eli.execution.portable_intent_contract import _FILE_EXTENSIONS
        return m.group("tld") not in _FILE_EXTENSIONS

    return False


def _normalize_url(s: str) -> str:
    s = s.strip()
    if s.lower().startswith(("http://", "https://")):
        return s
    if s.lower().startswith("www."):
        return f"https://{s}"
    if _is_likely_url(s):
        return f"https://{s}"
    return s


_NEGATORS = ("not", "n't", "never", "aint", "ain't", "isnt", "isn't", "wasnt", "wasn't",
             "dont", "don't", "stop", "no")


def _tone_is_negated(low: str, tone: str) -> bool:
    """True when the emotion word is being DENIED rather than requested.

    "i am not sad" must never set the tone to sad. Without this, ELI's own
    proactive check-in ("you've been reading more sad lately") provoked a reply
    containing the word, that reply was parsed as an order to BE sad, the sad
    reading was recorded, and the check-in fired again — a loop that escalated
    sad×3 to sad×7 in one session, each round telling the user they seemed sad
    because they had just said they were not.

    Scans a short window before the tone word rather than the whole sentence, so
    "not really working, sound cheerful" still sets cheerful.
    """
    from eli.cognition.emotion_palette import resolve_tone as _rt
    words = re.findall(r"[a-z']+", low)
    for i, w in enumerate(words):
        try:
            if _rt(w) != tone:
                continue
        except Exception:
            continue
        window = words[max(0, i - 4):i]
        if any(n in window or any(x.endswith("n't") for x in window) for n in _NEGATORS):
            return True
    return False


__all__ = ['_mk', '_normalize_text', '_is_likely_url', '_normalize_url']
