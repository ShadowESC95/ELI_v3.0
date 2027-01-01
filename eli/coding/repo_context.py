"""The project's own code a coding task is about, for the coding agent to write against: the imports of the files it names
and the functions and classes it names, from the map of ELI's code (eli/body/source.py)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import List

_ELI_ROOT = Path(__file__).resolve().parents[1]
_PROJECT_ROOT = _ELI_ROOT.parent

_IMPORT_RE = re.compile(r"\s*(?:import\s|from\s[\w.]+\simport\s)")
_STOP = {
    "the", "and", "for", "with", "that", "this", "code", "file", "files", "function",
    "method", "class", "fix", "fixing", "add", "make", "write", "python", "please",
    "into", "from", "your", "you", "should", "would", "could", "have", "need", "want",
    "task", "test", "tests", "error", "errors", "bug", "issue", "using", "return",
}


def _imports_of(src: str, limit: int = 40) -> str:
    lines = [l for l in src.splitlines() if _IMPORT_RE.match(l)]
    return "\n".join(lines[:limit])


def _named_files(task: str) -> List[Path]:
    try:
        from eli.runtime.code_examiner import _extract_named_paths
        return [p for p in _extract_named_paths(task)
                if p.exists() and p.suffix == ".py"][:4]
    except Exception:
        return []


def _symbol_terms(task: str) -> List[str]:
    """What the task may name in the code, the words written as code is first: "parse_window" before "please"."""
    said = [t for t in dict.fromkeys(re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", task or "")) if t.lower() not in _STOP]
    return sorted(said, key=lambda t: not ("_" in t or re.search(r"[a-z][A-Z]", t) or f"{t}(" in task))[:8]


def gather_repo_context(task: str, *, max_chars: int = 4000, def_lines: int = 30) -> str:
    """Return a bounded block of relevant existing project code for `task` (or "")."""
    from eli.body.source import Source
    blocks: List[str] = []
    for p in _named_files(task):
        imps = _imports_of(p.read_text(encoding="utf-8", errors="ignore"))
        rel = p.relative_to(_PROJECT_ROOT).as_posix()
        blocks.append(f"# {rel} (imports)\n{imps}" if imps else f"# {rel}")
    source = Source()
    for place in source.defined(_symbol_terms(task)).values():
        if sum(len(b) for b in blocks) > max_chars:
            break
        blocks.append(f"# {place[0]}\n{source.lines(place, def_lines)}")
    return "\n\n".join(blocks).strip()[:max_chars]
