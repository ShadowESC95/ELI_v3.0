"""Graphs drawn from a reply's ```dot or ```chart block: diagrams by Graphviz's `dot` (EPL-1.0, run as its own
program with file loading off), charts by the plotter."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


LANGS = {"dot": "diagram", "graphviz": "diagram", "gv": "diagram", "chart": "chart"}
FENCE = re.compile(r"```[ \t]*(dot|graphviz|gv|chart)[ \t]*\r?\n(.*?)```", re.S | re.I)
FORMATS = ("png", "svg")

_found: Dict[str, str] = {}
_lock = threading.Lock()


@dataclass
class Drawn:
    ok: bool
    data: bytes = b""
    error: str = ""


def dot_program() -> str:
    with _lock:
        if "dot" in _found:
            return _found["dot"]
    from eli.integrations.media.media_deps import resolve_binary
    path = resolve_binary("dot")
    if path:
        try:
            said = subprocess.run([path, "-V"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            if "graphviz" not in (said.stderr + said.stdout).lower():
                path = ""
        except OSError:
            path = ""
    with _lock:
        _found["dot"] = path
    return path


def forget() -> None:
    with _lock:
        _found.clear()


def missing_words() -> str:
    if sys.platform == "darwin":
        how = "brew install graphviz"
    elif os.name == "nt":
        how = "winget install Graphviz.Graphviz"
    else:
        how = "the system's package manager (the package is graphviz)"
    return f"Graphviz is not installed here, so the graph cannot be drawn. Install it with {how}, then ask again."


def _safe_env() -> Dict[str, str]:
    env = dict(os.environ)
    env["SERVER_NAME"] = "eli"            # Graphviz then reads no file a graph names
    env.pop("GV_FILE_PATH", None)
    return env


def draw_diagram(source: str, *, fmt: str = "png", dpi: Optional[float] = None) -> Drawn:
    if fmt not in FORMATS:
        raise ValueError(f"a picture is one of {FORMATS}")
    dot = dot_program()
    if not dot:
        return Drawn(False, error=missing_words())
    cmd = [dot, f"-T{fmt}"] + ([f"-Gdpi={dpi:g}"] if dpi and fmt == "png" else [])
    with tempfile.TemporaryDirectory(prefix="eli-graph-") as here:
        done = subprocess.run(cmd, input=str(source or "").encode("utf-8"), capture_output=True,
                              env=_safe_env(), cwd=here)
    said = done.stderr.decode("utf-8", "replace").strip()
    if done.returncode != 0 or not done.stdout:
        return Drawn(False, error=said or f"dot stopped with code {done.returncode}")
    return Drawn(True, data=done.stdout, error=said)


def chart_spec(text: str) -> Dict[str, Any]:
    """{"kind": line|bar|area|scatter|pie|histogram, "title", "x", "y", "rows"}"""
    spec = json.loads(str(text or ""))
    if not isinstance(spec, dict) or not isinstance(spec.get("rows"), list) or not spec["rows"]:
        raise ValueError('a chart is a JSON object with its "rows"')
    return spec


def draw_chart(spec: Dict[str, Any], *, dpi: Optional[float] = None) -> Drawn:
    from eli.tools.image_engine.image_engine.plotting import generate_plot
    request = {k: v for k, v in spec.items() if k != "rows"}
    if isinstance(request.get("y"), list):
        request["y"] = ",".join(str(c) for c in request["y"])
    if dpi:
        request["dpi"] = dpi
    try:
        with tempfile.TemporaryDirectory(prefix="eli-chart-") as here:
            out = Path(here) / "chart.png"
            generate_plot(request, out, data=list(spec["rows"]))
            return Drawn(True, data=out.read_bytes())
    except Exception as e:
        return Drawn(False, error=f"{type(e).__name__}: {e}")


def draw(lang: str, text: str, *, fmt: str = "png", dpi: Optional[float] = None) -> Drawn:
    kind = LANGS.get(str(lang or "").lower())
    if kind == "diagram":
        return draw_diagram(text, fmt=fmt, dpi=dpi)
    if kind == "chart":
        if fmt != "png":
            return Drawn(False, error="a chart is drawn as a PNG")
        try:
            spec = chart_spec(text)
        except ValueError as e:
            return Drawn(False, error=str(e))
        return draw_chart(spec, dpi=dpi)
    return Drawn(False, error=f"no graph is written in {lang!r}")


def fenced(text: str) -> List[Tuple[str, str]]:
    return [(m.group(1).lower(), m.group(2)) for m in FENCE.finditer(str(text or ""))]


__all__ = ["Drawn", "FENCE", "FORMATS", "LANGS", "chart_spec", "dot_program", "draw", "draw_chart", "draw_diagram",
           "fenced", "forget", "missing_words"]
