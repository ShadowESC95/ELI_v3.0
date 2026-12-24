"""Graphs ELI draws: diagrams by the Graphviz installed on the machine, charts by its plotter, and a plain
answer that names the program when Graphviz is not there."""
from __future__ import annotations

import json

import pytest

from eli.execution.effectors.drawing import draw_answer
from eli.runtime import graphs
from eli.utils.programs import find_program


@pytest.fixture()
def graphviz():
    graphs.forget()
    if not find_program("dot"):
        pytest.skip("needs Graphviz")
    yield
    graphs.forget()


def test_a_diagram_is_drawn_as_png_and_svg(graphviz):
    png = graphs.draw_diagram("digraph { kettle -> tea }")
    svg = graphs.draw_diagram("digraph { kettle -> tea }", fmt="svg")
    assert png.ok and png.data.startswith(b"\x89PNG\r\n\x1a\n")
    assert svg.ok and b"<svg" in svg.data and b"kettle" in svg.data


def test_a_broken_diagram_is_refused_in_graphvizs_own_words(graphviz):
    drawn = graphs.draw_diagram("digraph { kettle -> }")
    assert not drawn.ok and drawn.error and drawn.error != graphs.missing_words()


def test_a_diagram_cannot_read_a_file_it_names(graphviz, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("not for the picture", encoding="utf-8")
    drawn = graphs.draw_diagram(f'digraph {{ a [image="{secret}"]; a -> b }}', fmt="svg")
    assert "file loading is disabled" in drawn.error
    assert b"not for the picture" not in drawn.data


def test_a_drawn_reply_is_saved_with_its_source_and_picture(graphviz):
    said = draw_answer("Here:\n```dot\ndigraph { seed -> sprout -> tree }\n```", "how a tree grows")
    assert said["ok"], said
    from pathlib import Path
    png = Path(said["path"])
    assert png.read_bytes().startswith(b"\x89PNG")
    assert "sprout" in png.with_suffix(".dot").read_text(encoding="utf-8")
    assert png.with_suffix(".svg").exists()


def test_a_chart_of_given_rows_is_drawn_from_those_rows():
    spec = {"kind": "bar", "title": "jars", "x": "month", "y": ["jars"], "rows": [{"month": "x", "jars": 0}]}
    rows = [{"month": "May", "jars": 3}, {"month": "June", "jars": 7}]
    said = draw_answer(f"```chart\n{json.dumps(spec)}\n```", "jars of jam", rows)
    assert said["ok"], said
    assert json.loads(said["source"])["rows"] == rows


def test_without_graphviz_the_answer_names_the_program_for_the_install_offer(nothing_found):
    graphs.forget()
    if find_program("dot"):
        pytest.skip("Graphviz is installed where ELI always looks (the system's own program folders)")
    try:
        said = draw_answer("```dot\ndigraph { a -> b }\n```", "a to b")
    finally:
        graphs.forget()
    assert not said["ok"] and said["content"].startswith(graphs.missing_words())
    assert (said["reason"], said["missing_tools"], said["packages"]) == ("missing_tools", ["dot"], {"dot": "graphviz"})
