"""Router memory-runtime intents: when a question about what ELI has been doing is about development work, when one is about memory's machinery rather than what is remembered, and when the memory-runtime route lock triggers. The router keeps the rules that use them."""
from __future__ import annotations

import re


def _not_about_the_machinery(text) -> bool:
    """"how does it feel to have a working memory, haha?" is said to someone, and a block of pasted
    text that mentions memory is not asking how it works. Both got the database dump."""
    said = str(text or "")
    return (len([ln for ln in said.splitlines() if ln.strip()]) >= 4
            or bool(re.search(r"\bhow\s+(?:does|do|did)\s+(?:it|that|this|you)\s+feel\b", said, re.I)))


def _not_asking_about_the_memory_machinery(text) -> bool:
    """What rules out an answer about how the memory works: the remembered content asked for, the
    machinery not meant, or the last answer disputed. "Thats not right, there must be an error with
    your memory database" got the subsystem's internals, from both memory-runtime rules."""
    from eli.cognition.correction_patterns import is_answer_correction
    raw = str(text or "")
    return bool(_asks_for_remembered_content(raw.lower()) or _not_about_the_machinery(raw)
                or is_answer_correction(raw))


_RECALL_CONTENT_RE = re.compile(
    r"\bwhat\s+(?:was|were|is|are)\s+(?:the\s+)?[^.?!]{0,90}?\b(?:i|we)\s+(?:gave|told|said|mentioned|stored|saved|asked\s+you\s+to\s+remember)\b"
    r"|\bwithout\s+me\s+restating\b|\bwhat\s+did\s+i\s+(?:tell|give|ask)\s+you\b", re.I)


_MEMORY_MACHINERY_RE = re.compile(
    r"\b(?:files?|db|databases?|sqlite|tables?|schema|functions?|internally|architecture|pipeline|faiss|fts5?|vectors?|runtime)\b", re.I)


def _asks_for_remembered_content(low: str) -> bool:
    """Asks what was said or stored (the content), not how memory works. Recall it before explaining anything."""
    return bool(_RECALL_CONTENT_RE.search(low) and not _MEMORY_MACHINERY_RE.search(low))
