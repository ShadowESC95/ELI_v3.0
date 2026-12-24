#!/usr/bin/env python3
"""Build a polished PDF of capabilities_and_actions.md, matching the user-manual style.

The capabilities doc is pure markdown tables (no diagrams) and uses only DejaVu-covered
glyphs (curly quotes, middot, arrow, em-dash), so this is a straight pandoc + xelatex
render: a title page, an auto table of contents, and the tables wrapped via longtable.
The source .md's own H1 is dropped (pandoc --title renders it) to avoid a duplicate.

Run:  .venv/bin/python blueprints/build_capabilities_pdf.py
"""
import re, subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "capabilities_and_actions.md"
BUILD_MD = HERE / "_capabilities_pdf_build.md"
OUT_PDF = HERE / "capabilities_and_actions.pdf"


def _weight_tables(text: str) -> str:
    CAP, FLOOR, WRAP = 42, 4, 40

    def _plain(cell):
        t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
        return t.replace("`", "").replace("**", "").replace("*", "")

    def _cells(line, n):
        parts = [c.strip() for c in line.strip().strip("|").split("|")]
        return (parts + [""] * n)[:n]

    def _is_row(line):
        s = line.strip()
        return s.startswith("|") and s.endswith("|") and s.count("|") >= 2

    def _is_sep(line):
        return _is_row(line) and set(line.strip()) <= set("|-: ")

    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        if i + 1 < len(lines) and _is_row(lines[i]) and _is_sep(lines[i + 1]):
            sep = lines[i + 1]
            ncols = sep.strip().count("|") - 1
            j = i + 2
            body = []
            while j < len(lines) and _is_row(lines[j]) and not _is_sep(lines[j]):
                body.append(lines[j]); j += 1
            if ncols in (4, 5, 6, 7):
                widths = [FLOOR] * ncols
                raw_max = 0
                for row in [lines[i]] + body:
                    for c, cell in enumerate(_cells(row, ncols)):
                        p = _plain(cell)
                        raw_max = max(raw_max, len(p))
                        longest = max((len(tok) for tok in p.split()), default=0)
                        widths[c] = max(widths[c], min(longest, CAP))
                if raw_max <= WRAP:
                    out.append(lines[i]); i += 1
                    continue
                aligns = ["c" if s.startswith(":") and s.endswith(":") else
                          "r" if s.endswith(":") else "l" if s.startswith(":") else "d"
                          for s in _cells(sep, ncols)]
                new = "|"
                for c in range(ncols):
                    d = "-" * max(widths[c], 3)
                    new += ({"c": f":{d}:", "r": f"{d}:", "l": f":{d}"}.get(aligns[c], d)) + "|"
                out.append(lines[i]); out.append(new); out.extend(body)
                i = j
                continue
        out.append(lines[i]); i += 1
    return "\n".join(out)


def main() -> int:
    text = SRC.read_text(encoding="utf-8")
    text = re.sub(r"^# ELI — Capabilities & Actions.*\n", "", text, count=1, flags=re.M)
    text = re.sub(r"^\*Auto-generated.*\n", "", text, count=1, flags=re.M)

    text = _weight_tables(text)
    BUILD_MD.write_text(text, encoding="utf-8")

    subtitle = "Every routable action + representative activation phrases"
    cmd = [
        "pandoc", str(BUILD_MD), "-o", str(OUT_PDF),
        "--pdf-engine=xelatex", "--toc", "--toc-depth=2",
        "-V", "geometry:margin=1.6cm",
        "-V", "mainfont=DejaVu Sans", "-V", "monofont=DejaVu Sans Mono",
        "-V", "fontsize=10pt", "-V", "colorlinks=true", "-V", "linkcolor=blue",
        "-V", "title=ELI — Capabilities and Actions",
        "-V", f"subtitle={subtitle}",
    ]
    print("Running pandoc -> xelatex ...")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("pandoc FAILED:\n", r.stderr[-2500:])
        return 1
    BUILD_MD.unlink(missing_ok=True)
    print(f"\n✅ PDF built: {OUT_PDF}  ({OUT_PDF.stat().st_size/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
