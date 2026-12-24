"""DRAW_GRAPH: a diagram or a chart of what was asked, saved as a picture and shown in the reply."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from eli.execution.effectors.registry import register as _register
from eli.runtime import graphs

SYSTEM = (
    "You draw what is asked as one fenced block and nothing else.\n"
    "Things and how they connect (parts, steps, flows, trees, states, who reports to whom): a ```dot block, "
    "Graphviz DOT.\n"
    "Numbers (amounts over time, shares, counts): a ```chart block, JSON with \"kind\" (line, bar, area, "
    "scatter, pie or histogram), \"title\", \"x\" (the column across), \"y\" (the columns up) and \"rows\" "
    "(a list of objects, one per row)."
)


def draw_answer(answer: str, what: str, rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The picture of a model's answer, saved beside ELI's other pictures; with `rows`, a chart is of those."""
    found = graphs.fenced(answer)
    if not found:
        return {"ok": False, "content": "No graph came back to draw.", "answer": answer}
    lang, source = found[0]
    if rows and graphs.LANGS[lang] == "chart":
        spec = graphs.chart_spec(source)
        spec["rows"] = rows
        source = json.dumps(spec, indent=1)
    drawn = graphs.draw(lang, source)
    block = f"```{lang}\n{source.strip()}\n```"
    if not drawn.ok:
        missing = ({"reason": "missing_tools", "missing_tools": ["dot"], "packages": {"dot": "graphviz"}}
                   if drawn.error == graphs.missing_words() else {})
        return {"ok": False, "content": f"{drawn.error.splitlines()[0]}\n\n{block}", "error": drawn.error,
                "source": source, "lang": lang, **missing}
    from eli.tools.image_engine.image_engine.contracts import slug
    from eli.tools.image_engine.runtime_paths import image_outputs_dir
    stem = image_outputs_dir() / f"{slug(what, 'graph')}-{time.strftime('%Y%m%d-%H%M%S')}"
    png = stem.with_suffix(".png")
    png.write_bytes(drawn.data)
    stem.with_suffix(".dot" if graphs.LANGS[lang] == "diagram" else ".json").write_text(source, encoding="utf-8")
    if graphs.LANGS[lang] == "diagram":
        svg = graphs.draw_diagram(source, fmt="svg")
        if svg.ok:
            stem.with_suffix(".svg").write_bytes(svg.data)
    said = f"Saved as {png}.\n\n{block}"
    return {"ok": True, "path": str(png), "content": said, "response": said, "source": source, "lang": lang}


def _h_draw_graph(_a, args):
    what = str(args.get("what") or args.get("_raw_user_text") or "").strip()
    path = str(args.get("path") or "").strip()
    if not what:
        return {"ok": False, "content": "Say what to draw."}
    rows = None
    prompt = what
    if path:
        from eli.tools.image_engine.image_engine.plotting import load_records
        rows = load_records(data_file=Path(path).expanduser())
        if not rows:
            return {"ok": False, "content": f"No rows were found in {path}."}
        prompt += f"\n\nThe data's columns: {', '.join(rows[0])}; its {len(rows)} rows are filled in after."
    from eli.cognition import gguf_inference
    tried: set = set()
    while True:
        answer = gguf_inference.chat_completion(prompt, system=SYSTEM, temperature=0.2,
                                                max_tokens=gguf_inference.available_generation_tokens(prompt, SYSTEM))
        done = draw_answer(answer, what, rows)
        error = done.get("error")
        if done["ok"] or not error or error in tried or done.get("reason") == "missing_tools":
            return done
        tried.add(error)
        prompt = f"{what}\n\nThat was refused:\n{error}\n\nWrite it again, corrected."


_register("DRAW_GRAPH", _h_draw_graph, shown="always",
          about=("Generation (docs/code)", "Draw a diagram (Graphviz) or a chart of numbers, shown in the reply and saved",
                 ["draw a diagram of how the parts connect", "make a flowchart of the sign-up steps",
                  "graph these numbers: 3, 5, 8", "chart the sales in sales.csv"]),
          takes={"what": "what to draw, in the person's words", "path": "a CSV or JSON file to chart"},
          needs=("what",))
