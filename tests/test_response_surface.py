"""User-visible response surface — coerce_user_visible / streaming coercer.

Guarantees the GUI/voice never receive a raw envelope dict or a `<generator object …>` repr — everything collapses to clean display text.
Pure, model-free. Runs in the normal suite.
"""
from __future__ import annotations

from eli.runtime import user_visible_response_surface as rs


def test_plain_string_passes_through():
    assert rs.coerce_user_visible("hello world") == "hello world"


def test_dict_prefers_response_field():
    assert rs.coerce_user_visible({"ok": True, "response": "the answer"}) == "the answer"


def test_dict_uses_content_when_no_response():
    assert rs.coerce_user_visible({"ok": True, "content": "from content"}) == "from content"


def test_dict_without_text_never_leaks_envelope():
    out = rs.coerce_user_visible({"ok": False, "action": "OPEN_APP"})
    assert "OPEN_APP" in out and out.startswith("No user-visible response")
    assert "{" not in out


def test_none_becomes_empty_string():
    assert rs.coerce_user_visible(None) == ""


def test_non_str_non_dict_stringified():
    assert rs.coerce_user_visible(42) == "42"


def test_generator_is_consumed_not_repr():
    def gen():
        yield "alpha "
        yield "beta"
    out = rs.coerce_user_visible(gen())
    assert isinstance(out, str)
    assert "generator object" not in out
    assert "alpha" in out and "beta" in out


