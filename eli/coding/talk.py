"""Talking with ELI about a piece of code: what the model is asked, and its answer told apart into words and code while it
is still being written."""
from __future__ import annotations

import re
from typing import List, Tuple

WORDS, CODE = "words", "code"
_FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")


class Reader:
    """Pieces of an answer in, (WORDS | CODE, text) out. A line that may be a fence waits until it is whole."""

    def __init__(self):
        self._line, self._fence, self._let_go = "", "", False
        self.blocks = 0         # code blocks opened
        self.open = False       # inside one

    def feed(self, piece: str) -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        for part in re.findall(r"[^\n]*\n|[^\n]+", piece):
            self._line += part
            if part.endswith("\n"):
                self._whole_line(out)
            elif self._let_go or self._line.lstrip()[:1] not in ("", "`", "~"):
                self._give(out)
        return out

    def end(self) -> List[Tuple[str, str]]:
        out: List[Tuple[str, str]] = []
        if self._line:
            self._whole_line(out)
        return out

    def _give(self, out) -> None:
        out.append((CODE if self.open else WORDS, self._line))
        self._line, self._let_go = "", True

    def _whole_line(self, out) -> None:
        mark = None if self._let_go else _FENCE.match(self._line)
        if mark and not self.open:
            self.open, self._fence, self.blocks, self._line = True, mark.group(1), self.blocks + 1, ""
        elif mark and mark.group(1).startswith(self._fence) and not self._line.strip().strip(self._fence[0]):
            self.open, self._line = False, ""
        elif self._line:
            self._give(out)
        self._let_go = False


def ask(request: str, *, code: str, language: str, part: str = "", ran: str = "", said: str = "", change: bool = False) -> str:
    """What the model is asked. `part` is what is marked in the code, `ran` what its last run gave, `said` the talk so far."""
    asked = [f"You and the user work on {language} code together, side by side in ELI's Coding page."]
    if said:
        asked.append(f"What was said so far:\n{said}")
    asked.append(f"The code in the editor:\n```{language}\n{code}\n```" if code.strip() else "The editor is still empty.")
    if part:
        asked.append(f"The part the user has marked, which is what they mean:\n```{language}\n{part}\n```")
    if ran:
        asked.append(f"What its last run gave:\n{ran}")
    asked.append(f"The user: {request}")
    if change:
        what = "the marked part as it should be" if part else "the whole file as it should be"
        asked.append(f"Do that. Say in a sentence or two what you do, then write {what} in one ```{language} block, complete, "
                     "with nothing left out or shortened. Nothing after the block.")
    else:
        asked.append("Answer them. Do not write the file again.")
    return "\n\n".join(asked)
