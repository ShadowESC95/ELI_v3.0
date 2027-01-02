"""The documents' diagrams are drawn in their PDFs: the user manual printed eleven of them as their source, cut off at
the page's edge."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILTER = ROOT / "scripts" / "pandoc_pdf_diagrams.lua"
WITH = [p for p in sorted([*ROOT.glob("blueprints/**/*.md"), *ROOT.glob("docs/**/*.md")])
        if "```mermaid" in p.read_text(encoding="utf-8")]

pytestmark = pytest.mark.skipif(not (shutil.which("pandoc") and shutil.which("dot")), reason="pandoc or Graphviz is not here")


@pytest.mark.parametrize("document", WITH, ids=lambda p: p.name)
def test_every_diagram_of_a_document_is_drawn(document, tmp_path):
    sources = re.findall(r"```mermaid\n.*?```", document.read_text(encoding="utf-8"), re.S)
    page = tmp_path / "diagrams.md"
    page.write_text("\n\n".join(sources), encoding="utf-8")
    made = subprocess.run(["pandoc", str(page), "-t", "json", f"--lua-filter={FILTER}"], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    kinds = [block["t"] for block in json.loads(made.stdout)["blocks"]]
    assert len(kinds) == len(sources) and "CodeBlock" not in kinds, (kinds, made.stderr)


def test_what_cannot_be_read_stops_the_build(tmp_path):
    page = tmp_path / "page.md"
    page.write_text("```mermaid\nflowchart TD\n    A[One] ==> B[Two]\n```\n", encoding="utf-8")
    made = subprocess.run(["pandoc", str(page), "-t", "json", f"--lua-filter={FILTER}"], capture_output=True, text=True)
    assert made.returncode and "not read" in made.stderr
