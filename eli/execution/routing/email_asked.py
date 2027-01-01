"""An email to be written: whom it is to, what it should say, and where it opens. ELI fills it in and the user sends it."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from eli.execution.routing._helpers import _mk
from eli.runtime.command_splitter import sentences

_MAIL = r"(?:e-?mail|mail)"
_WRITES = re.compile(rf"^(?:write|draft|compose|send|create|start|prepare|type|do)\s+(?:me\s+|up\s+)?(?:(?:an?|the|my|another)\s+)?(?:[\w-]+\s+){{0,2}}?{_MAIL}\b(?P<rest>.*)$", re.I | re.S)
_MAILS = re.compile(rf"^{_MAIL}\s+(?P<rest>(?!(?:me|us|it|this|that|these|those|them|to)\b)\S.*)$", re.I | re.S)
_TO = re.compile(r"^\s*(?:(?:to|for)\s+)?(?P<to>.+?)(?=\s+(?:saying|that|to\s+(?:say|tell|ask|let)|telling|asking|about|regarding|and\s+(?:say|tell|ask)|with\s+the\s+subject)\b|\s*[:,]|$)", re.I | re.S)
_SAYS = re.compile(r"(?:(?:^|\s|,)(?=[a-z])|(?=:))(?P<how>saying|(?<=[.!]\s)(?:say|tell|ask)|that(?:\s+says)?|to\s+(?:say|tell|ask|let)|telling|asking|about|regarding|and\s+(?:say|tell|ask)|:)(?:\s+(?:him|her|them)\b)?(?:\s+that\b)?[\s:]*(?P<what>.+)$", re.I | re.S)
_SITE = re.compile(r"\s+(?:in|on|with|using|from|through)\s+(?:my\s+)?(?P<site>gmail|outlook|yahoo)(?:\s+mail)?\b", re.I)
_SUBJECT = re.compile(r"\s*,?\s*(?:with\s+(?:the\s+)?)?subject\s*(?:line)?\s*:?\s*[\"“](?P<subject>[^\"”]+)[\"”]", re.I)
_MORE = re.compile(r"\battach(?:ed|ment|ing)?\b|\b(?:each|every)\s+(?:day|morning|week)|\btemplate\b|\b(?:script|program|function|app|regex|parser|server)\b", re.I)


def email_to_write(told: str) -> Optional[Dict[str, Any]]:
    """The route for an email to write, or None: one with a file on it, or a program about emails, is another thing."""
    said = _SITE.search(told)
    plain = told[:said.start()] + told[said.end():] if said else told
    subject = _SUBJECT.search(plain)
    plain = plain[:subject.start()] + plain[subject.end():] if subject else plain
    hit = _WRITES.match(plain) or _MAILS.match(plain)
    if not hit or _MORE.search(plain):
        return None
    rest = hit["rest"].strip()
    what = _SAYS.search(f" {rest}")
    whom = (sentences(rest) or [""])[0].rstrip(".!")
    to = _TO.match(whom) if re.match(r"(?:to|for)\s", rest, re.I) or hit.re is _MAILS else None
    if hit.re is _MAILS and not what and "@" not in rest or rest and not (to or what):
        return None
    args: Dict[str, Any] = {}
    if to and (name := re.sub(r"^(?:the|my)\s+", "", to["to"].strip(" .,!"), flags=re.I)):
        args["to"] = name
    if what:
        words = what["what"].strip()
        quoted = re.fullmatch(r"[\"“](.+)[\"”][.!]?", words, re.S)
        if quoted or what["how"] == ":":
            args["body"] = quoted[1] if quoted else words
        else:
            args["about"] = words if what["how"].lower() not in ("to ask", "asking", "and ask") else f"ask {words}"
    if subject:
        args["subject"] = subject["subject"]
    if said:
        args["site"] = said["site"].lower()
    return _mk("WRITE_EMAIL", args, 0.92, matched_by="parser.write_email", entities=dict(args))
