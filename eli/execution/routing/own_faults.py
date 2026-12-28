"""A question about what goes wrong in ELI's own work: the last failure, the record of them, which of its commands can be
relied on, and what keeps a model from loading or answering."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk

_LAST = re.compile(r"\b(?:what\s+(?:was|is)|show(?:\s+me)?|explain|describe)\s+(?:(?:the|your)\s+)?(?:last|latest|most\s+recent)\s+"
                   r"(?:executor\s+)?failure\b", re.I)
_LOG = re.compile(r"\b(?:what\s+(?:are|have\s+been|were)|show|list|get|give\s+me)\s+(?:me\s+)?(?:(?:the|all|any|recent|latest|last|most|\d+)\s+)*"
                  r"(?:executor\s+)?failures?\s*(?:(?:so\s+far|today|lately|recently|again|please|now)\s*)*[?.!]*$"
                  r"|^\W*what(?:'?s|\s+has|\s+have)?\s+failed\b(?!\s+(?:in|at|on|during|with)\b)|\bfailure\s+log\b", re.I)
_FAILED = re.compile(r"\b(?:failures?|failed|tripping\s+(?:you\s+)?up)\b", re.I)
_RELIED_ON = re.compile(r"\b(?:work(?:ed|s|ing)?|fail(?:ed|s|ing)?|failures?|unreliable|reliable|reliability|succeed(?:ed|s)?|broken|"
                        r"prove[dn]|successful(?:ly)?|go(?:es|ing)?\s+wrong|went\s+wrong)\b", re.I)
_COMMANDS = r"(?:actions?|commands?|tools?|abilit(?:y|ies)|capabilit(?:y|ies)|skills?|functions?|features?)"
_ELIS_COMMANDS = re.compile(rf"\b(?:your|you|eli'?s?)\b.{{0,40}}\b{_COMMANDS}\b"
                            rf"|\b{_COMMANDS}\b.{{0,30}}\b(?:of\s+yours|you\s+(?:have|run|ran|use|tried))\b"
                            rf"|\b(?:what|which)\b.{{0,20}}\b{_COMMANDS}\s+(?:have|has)\s+(?:been\s+)?(?:performed|prove[dn]|run|ran|used|tested|worked|succeeded)\b"
                            r"(?!\s+(?:to\s+(?!be\b|succe|work\b|run\b)|for|in|by|at)\b)", re.I)
_HOW_ONE_WORKS = re.compile(r"\b(?:last|previous|that|this)\s+(?:response|reply|answer|turn)\b|\bhow\s+do\s+(?:you|your)\b", re.I)
_MODEL_FAULT = re.compile(r"\bgguf\s+(?:errors?|fail\w*)\b|\bempty\s+response\b|\breturned\s+empty\b|\bunknown\s+model\s+architecture\b"
                          r"|\banaly[sz]e\b[^?.!]*\bgguf\b", re.I)
_WILL_NOT_RUN = re.compile(r"\b(?:won'?t|will\s+not|doesn'?t|does\s+not|didn'?t|did\s+not|can'?t|cannot|couldn'?t|not|fail(?:s|ed|ing)?\s+to|"
                           r"refus(?:es|ed|ing)\s+to)\s+(?:[\w.-]+\s+){0,4}?(?:load|start|run|work)(?:ed|ing)?\b", re.I)
_THE_MODEL = re.compile(r"\b(?:the|your|this|that|my|a)\s+(?:\w+\s+)?(?:model|gguf)\b|\bmodel\s+(?:not|won'?t)\b", re.I)
_INFERENCE_FAULT = re.compile(r"\b(?:inference|gguf|llama(?:\.cpp)?)\s+(?:issues?|problems?)\b|\b(?:prompt|context)\s+overflow", re.I)


def _loads_by_name(said: str) -> bool:
    """Whether loading is asked about a model by its name: other verbs are not enough, a name may be a word ("command")."""
    from eli.cognition.correction_patterns import _model_names
    low = said.lower()
    return bool(re.search(r"\bload(?:ed|ing)?\b", low)) and any(re.search(rf"\b{re.escape(name)}\b", low) for name in _model_names())


def route_own_faults_question(text: str) -> Optional[Dict[str, Any]]:
    """The report on a fault of ELI's own that a message asks for; None when it asks for none. Read in the sentences that
    ask: prose that mentions a failure, and a question about what ELI meant by one, ask for no report."""
    from eli.execution.route_contracts import names_eli
    from eli.execution.routing.command_parser import asks_what_eli_meant
    from eli.execution.routing.intents.self_report import _pm_asks_something, _sentences_that_ask
    raw = " ".join(str(text or "").split())
    if asks_what_eli_meant(raw):
        return None

    def told(action: str, **args: Any) -> Dict[str, Any]:
        return _mk(action, {"question": raw, **args}, 0.99, matched_by="parser.own_faults", need_grounding=True,
                   allow_chat_without_evidence=False, task_family="grounded_audit")
    for said in _sentences_that_ask(raw):
        if _LAST.search(said):
            return told("EXPLAIN_LAST_FAILURE")
        if _MODEL_FAULT.search(said) or (_WILL_NOT_RUN.search(said) and (_THE_MODEL.search(said) or _loads_by_name(said))):
            return told("EXPLAIN_GGUF_DIAGNOSTICS")
        if _INFERENCE_FAULT.search(said):
            return told("EXPLAIN_COGNITION_RUNTIME", diagnostic_focus="inference_runtime")
        if (_RELIED_ON.search(said) and _ELIS_COMMANDS.search(said) and _pm_asks_something(said) and not _HOW_ONE_WORKS.search(said)):
            return told("EXPLAIN_FAILURE_LOG", scope="outcomes")
        if _LOG.search(said) or (_FAILED.search(said) and _pm_asks_something(said) and names_eli(said)):
            return told("EXPLAIN_FAILURE_LOG", limit=50)
    return None


__all__ = ["route_own_faults_question"]
