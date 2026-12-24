"""ELI's animated face renders every emotion and covers the whole palette."""
from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_every_palette_expression_has_a_face():
    from eli.cognition import emotion_palette as ep
    from eli.gui.widgets.eli_face import _FACES
    for tone in ep.list_tones():
        expr = ep.get_tone(tone)["expression"]
        assert expr in _FACES, f"palette tone {tone!r} → expression {expr!r} has no face"


def test_face_params_fallback_to_neutral():
    from eli.gui.widgets.eli_face import face_params, _FACES
    assert face_params("does-not-exist") == _FACES["neutral"]
    assert set(face_params("angry")) == {"brow", "slant", "eye", "curve", "open", "pupil"}


def test_face_widget_renders_all_expressions(_app):
    from PySide6.QtGui import QPixmap
    from eli.gui.widgets.eli_face import EliFaceWidget, _FACES
    f = EliFaceWidget(poll_tone=False, size=120)
    f.resize(120, 120)
    for expr in _FACES:
        f.set_expression(expr)
        f._tick(); f._tick()
        pm = QPixmap(120, 120)
        f.render(pm)
        assert not pm.isNull()
    assert f.current_expression() in _FACES


def test_face_polls_tone_when_enabled(_app, monkeypatch):
    import eli.cognition.tone_adaptor as ta
    from eli.gui.widgets.eli_face import EliFaceWidget
    monkeypatch.setattr(ta, "expression", lambda: "grinning")
    f = EliFaceWidget(poll_tone=False, size=100)
    f._poll_tone()
    assert f.current_expression() == "grinning"


def test_face_render_offscreen_smoke():
    """A couple of expressions drawn offscreen: paintEvent runs."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from eli.gui.widgets.eli_face import EliFaceWidget
    f = EliFaceWidget(poll_tone=False, size=100)
    f.resize(100, 100)
    for expr in ("grinning", "angry", "downcast"):
        f.set_expression(expr); f._tick()
        pm = QPixmap(100, 100); f.render(pm)
        assert not pm.isNull()
