"""Which commands of one message need an earlier one to have worked, read from their words: one that points back ("open
the report and print it") needs the one before it. The rest run whatever became of the others."""
from __future__ import annotations

import re
from typing import Dict, List

_POINTS_BACK = re.compile(
    r"(?<!\bis\s)(?<!\bwas\s)(?<!\bif\s)\bit\b(?!'|\s+(?:is|was|will|rains?)\b)|\bthem\b|\b(?:go|in|from|to|over|up|down)\s+there\b"
    r"|\b(?:that|this|those|these)\b(?=\s*(?:$|[,.;!?])|\s+(?:to|in|into|on|onto|with|at|for|from|up|down|out|off|again|please|as|and)\b)"
    r"|\b(?:that|this|the)\s+(?:same\s+)?(?:one|file|folder|page|result|output)\b", re.I)
_SAID = re.compile(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d|\b(?:saying|that\s+says|to\s+say|reminding\s+me|remind\s+me)\b.*", re.I | re.S)


def dependencies(commands: List[str]) -> Dict[int, List[int]]:
    """index -> the indices it needs; a command that points back at nothing before it is not in it."""
    found = {}
    for i, command in enumerate(commands[1:], start=1):
        if _POINTS_BACK.search(_SAID.sub(" ", str(command or ""))):
            found[i] = [i - 1]
    return found
