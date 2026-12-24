"""Markdown tables sized for the PDFs: each column's share of the page follows how much text it holds, so
pandoc wraps long cells instead of running them off the page. Shared by the blueprint, manual and capabilities builders."""
import re


def weight_tables(text: str) -> str:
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
