"""What is asked about code: files or ELI's source to go through for errors, a failure to find the cause of, how ELI's parts
connect, and how its own code is doing. Remarks about code, and a router or an engine of the world, ask for none of them."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, FrozenSet, Optional

from eli.execution.routing._helpers import _mk

_CODE = (r"(?:code|codebase|repo|repository|files?|modules?|scripts?|functions?|"
         r"class(?:es)?(?!\s+(?!(?:for|in|and|with|to|of)\b)\w))")
_FAULTS = r"(?:issues?|errors?|bugs?|problems?|mistakes?|faults?)"
_GO_THROUGH = re.compile(
    rf"(?<!let me )(?<!\bi )\b(?:examine|review|inspect|scan|audit)\b[^.?!]*\b(?:{_CODE}|for\s+(?:errors?|bugs?))\b"
    r"|\b(?:examine|review|inspect|scan|audit|check)\b[^?!]*(?:\.py\b|\beli(?:[./]\w+)+)"
    rf"|\b(?:check|look\s+(?:at|over|through)|go\s+through)\b[^.?!]*\b{_CODE}\b[^.?!]*\b(?:{_FAULTS}|wrong|broken)\b", re.I)
_FAULTS_IN_IT = re.compile(
    rf"\b{_FAULTS}\s+(?:\w+\s+){{0,3}}?(?:with|in|inside|across|throughout|within)\s+(?:(?:the|my|your|our|any|these|those|that|this)\s+)?"
    rf"{_CODE}\b(?!\s+of\s+conduct)|\b{_CODE}\s+(?:\w+\s+){{0,2}}?{_FAULTS}\b|\.py\b", re.I)
_SAID_TO_BE_BROKEN = re.compile(rf"\W*(?:the|your|my|this|our)\s+{_CODE}\s+(?:has|have|is|are)\s+(?:\w+\s+){{0,2}}?(?:{_FAULTS}|broken|wrong)\W*", re.I)
_TO_CHANGE_IT = re.compile(r"\b(?:fix|repair|correct|patch|solve|resolve|debug|rewrite)\b", re.I)
_NO_SCAN = re.compile(r"^\W*how\s+(?:do|can|should|would|to)\b|\b(?:diff|differences?\s+between|changes\s+between|compare)\b", re.I)

_FAILURE_PASTED = re.compile(r"traceback \(most recent call last\)|^\s*failed\s+(?:\S+\.py|tests?/)", re.I | re.M)
_WHAT_CAUSES_IT = re.compile(r"\b(?:debug|diagnose|root[\s-]?cause|troubleshoot|what(?:'?s|\s+is)\s+(?:causing|wrong\s+with)"
                             r"|why\s+(?:is|does|did)\b[^.?!]{0,40}\b(?:fail|crash|break|error|except))\b", re.I)
_A_FAILURE = re.compile(r"\b(?:error|traceback|exception|failure|failing|crash(?:ed)?|stack\s*trace|pytest|assert(?:ion)?|bug)\b", re.I)
_IN_CODE = re.compile(r"\b[A-Z]\w*(?:Error|Exception|Warning)\b|\.py\b|\bline\s+\d+\b|File \"|\beli/|\bpytest\b|\btests?/\w"
                      r"|\b[Ss]tack\s*trace\b|\b[Tt]raceback\b")

_SOURCE_PART = r"(?:router|executor|engine|orchestrat(?:or|ion)|pipeline|hyde|reranker|agent\s*bus|gguf|vector\s*store|netguard)"
_ANY_PART = (rf"(?:{_SOURCE_PART}|inference|memory|plugins?|perception|planning|world|components?|modules?|subsystems?|internals?)")
_CONNECTS = re.compile(rf"\bhow\s+(?:are|do|does)\s+(?:the\s+|your\s+)*{_ANY_PART}\b.{{0,40}}\b(?:connect|talk|link|relate|reach|wire|depend|"
                       rf"feed|work\s+with)|\bwhat\s+does\s+(?:the\s+|your\s+)?{_ANY_PART}\b.{{0,20}}\bdepend\s+on\b", re.I)
_A_MAP = re.compile(r"\b(?:codebase|code\s+base|component|module|dependency)\s+(?:graph|map|diagram)\b(?!.*\b(?:my|our)\b)"
                    r"|\bmap\s+(?:out\s+)?your\s+code", re.I)

_ITS_STATE = re.compile(r"\b(?:audit|inspect|scan|check|verify|examine|wrong|broken|missing|status|health(?:y)?|state|holding\s+up)\b"
                        r"|\bhow(?:'?s|\s+is|\s+are)\b", re.I)
_ELIS_CODE = re.compile(r"\b(?:(?:the|your|eli'?s|this|own|whole|entire|full|how\s+is)\s+)(?:codebase|code\s+base|repo|repository)\b"
                        r"|\b(?:your|eli'?s)\s+(?:own\s+)?(?:project|code)\b", re.I)
_A_NAME = re.compile(r"\b(\w+)(\.py)?\b", re.I)


@lru_cache(maxsize=1)
def _modules() -> FrozenSet[str]:
    import eli
    return frozenset(p.stem.lower() for p in Path(eli.__file__).parent.rglob("*.py"))


def _names_a_module(said: str) -> bool:
    """Whether one of ELI's source files is named: "router.py", or without its ending when no word is spelt so."""
    return any((ending or "_" in name) and name.lower() in _modules() for name, ending in _A_NAME.findall(said))


def route_code_question(text: str) -> Optional[Dict[str, Any]]:
    """The report on code a message asks for; None when it asks for none."""
    from eli.execution.route_contracts import names_eli
    from eli.execution.routing.intents.self_report import _sentences_that_ask
    from eli.runtime import code_examiner
    raw = str(text or "")

    def told(action: str, args: Dict[str, Any], what: str) -> Dict[str, Any]:
        return _mk(action, args, 0.97, matched_by=f"parser.{what}", need_grounding=True, allow_chat_without_evidence=False,
                   task_family="grounded_audit")
    if _FAILURE_PASTED.search(raw) or (_WHAT_CAUSES_IT.search(raw) and _A_FAILURE.search(raw) and (names_eli(raw) or _IN_CODE.search(raw))):
        checked = {"verify": True} if re.search(r"\b(?:reproduce|verify|confirm)\b", raw, re.I) else {}
        return told("AUTOPILOT_DEBUG", {"error_text": raw, **checked}, "failure_to_debug")
    if code_examiner.is_recall_request(raw) and code_examiner.get_last_audit():
        return told("EXAMINE_CODE", {"request": raw}, "examined_before")
    asked = [raw] if _SAID_TO_BE_BROKEN.fullmatch(raw) else _sentences_that_ask(raw)
    for said in asked:
        parts = re.findall(rf"\b{_ANY_PART}\b", said, re.I)
        if _A_MAP.search(said) or (_CONNECTS.search(said) and (names_eli(raw) or (len(parts) > 1 and re.search(rf"\b{_SOURCE_PART}\b", said, re.I)))):
            return told("CODEBASE_GRAPH", {"question": said}, "code_graph")
        if not _NO_SCAN.search(said) and (_SAID_TO_BE_BROKEN.fullmatch(said) or _GO_THROUGH.search(said) or (_FAULTS_IN_IT.search(said) and not _TO_CHANGE_IT.search(said))):
            return told("EXAMINE_CODE", {"request": raw}, "examine_code")
    if any(_ITS_STATE.search(said) and (_ELIS_CODE.search(said) or _names_a_module(said)
                                        or (re.search(rf"\b{_SOURCE_PART}\b", said, re.I) and names_eli(said))) for said in asked):
        return told("RUNTIME_AUDIT", {"query": raw, "audit_depth": "codebase"}, "own_code")
    return None


__all__ = ["route_code_question"]
