#!/usr/bin/env python3
"""Refresh the line counts the living docs quote for eli/.

Run from the repo root after a release: python tools/refresh_doc_metrics.py
Updates eli/ totals, per-file size tables and sizes written next to a file's name.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# folders inside the tree that are not documents (any dot-folder too)
SKIP_DIRS = {"models", "node_modules", "build", "clearbuild"}


def _loc_stats() -> dict:
    py_files = list((ROOT / "eli").rglob("*.py"))
    loc = 0
    for f in py_files:
        try:
            loc += sum(1 for _ in open(f, encoding="utf-8", errors="replace"))
        except OSError:
            pass
    return {"loc": loc, "py_files": len(py_files)}


_TOTAL_LINES = re.compile(r"(?<![\d,])\d{3},\d{3}(?=(?:\*\*)? (?:LOC|lines))")
_TOTAL_FILES = re.compile(r"(?<![\d,])\d{3}(?=(?:\*\*)? (?:Python files|modules|files)\b)")
_ROW = re.compile(r"^(\| `)([\w/.]+\.py)(` \| )([\d,]+)( \|)", re.M)
# Living docs only: logs, diffs and comparisons are dated snapshots whose numbers must stay as written.
_LIVING = {"architecture.md", "architecture_ascii.md", "project_overview.md", "what_eli_is.md",
           "what_eli_can_do.md", "ARCHITECTURE_MAP.md", "README.md"}
_NOT_ELI_TOTAL = re.compile(r"v3|sibling|Tracked Python|tests?/|swallow", re.I)


def _refresh_totals(text: str, loc: dict) -> str:
    """Totals for eli/ by pattern, so they can't go stale waiting on last release's literal."""
    out = []
    for line in text.split("\n"):
        if not _NOT_ELI_TOTAL.search(line) and re.search(r"`eli/?`|eli/|Python|LOC", line):
            line = _TOTAL_LINES.sub(f"{loc['loc']:,}", line)
            line = _TOTAL_FILES.sub(str(loc["py_files"]), line)
        out.append(line)
    return "\n".join(out)


def _lines_of(name: str):
    """The line count of the one file a doc names (a path from the repository root or from eli/, or a file
    name only one file under eli/ has), else None."""
    cands = [c for c in (ROOT / name, ROOT / "eli" / name) if c.is_file()][:1] if "/" in name \
        else list((ROOT / "eli").rglob(name))
    if len(cands) != 1 or not cands[0].is_file():
        return None
    with open(cands[0], encoding="utf-8", errors="replace") as fh:
        return sum(1 for _ in fh)


def _written_like(n: int, written: str) -> str:
    """n as the figure it replaces was written: 5.3k, 5,774 or 5774."""
    if written.endswith("k"):
        return f"{n / 1000:.1f}k"
    return f"{n:,}" if "," in written else str(n)


def _refresh_file_rows(text: str) -> str:
    """'| `path.py` | 4301 |' rows carry the file's real line count."""
    def _row(m: "re.Match[str]") -> str:
        n = _lines_of(m.group(2))
        return m.group(0) if n is None else f"{m.group(1)}{m.group(2)}{m.group(3)}{_written_like(n, m.group(4))}{m.group(5)}"
    return _ROW.sub(_row, text)


# a size written after a file's name: "`api/server.py` (5,774 lines", "`memory.py` (5.7k)", or a table cell
_NAMED = re.compile(r"(`(?P<path>[\w/]+\.py)`\s*(?:\|\s*\*\*|\())(?P<n>\d{1,3}(?:,\d{3})+|\d+\.\dk|\d{4,})(?=[\s)*,:])")


def _refresh_named_sizes(text: str) -> str:
    def _named(m: "re.Match[str]") -> str:
        n = _lines_of(m.group("path"))
        return m.group(0) if n is None else m.group(1) + _written_like(n, m.group("n"))
    return _NAMED.sub(_named, text)


def refresh_file(path: Path) -> bool:
    parts = path.resolve().relative_to(ROOT).parts[:-1] if path.resolve().is_relative_to(ROOT) else ()
    if any(d.startswith(".") or d in SKIP_DIRS for d in parts):
        return False
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    orig = text
    if path.suffix == ".md":
        if path.name in _LIVING:
            text = _refresh_named_sizes(_refresh_totals(text, _loc_stats()))
        if "SILENT_EXCEPTION" not in path.name and path.name in _LIVING | {"capability_catalogue.md", "learning.md", "memory.md", "perception.md", "gui.md"}:      # there the column is a handler count, not lines
            text = _refresh_file_rows(text)
    if text != orig:
        path.write_text(text, encoding="utf-8")
        return True
    return False


def main() -> int:
    changed = [path.relative_to(ROOT) for path in sorted(ROOT.glob("**/*.md")) if refresh_file(path)]
    print(f"eli/: {_loc_stats()}")
    print(f"Updated {len(changed)} files:")
    for p in changed:
        print(f"  - {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
