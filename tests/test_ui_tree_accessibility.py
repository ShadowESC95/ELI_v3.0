"""Locks on the accessibility-tree UI targeting backend (Phase 1, Linux/AT-SPI).

Before this, `locate_on_screen` was OCR-only: screenshot → pytesseract → fuzzy text
match → click a coordinate. That is blind to what makes a UI a UI. Verified live on a
GNOME desktop, searching "Files" returns BOTH:

    push button 'Files'          at (2837,2195)
    label 'Files' [disabled]     at (2837,2072)

OCR sees identical pixels for those two and would click either with equal confidence.
The accessibility tree ranks the button first and reports the label as disabled.

The backend is a STRATEGY, not a replacement — coverage in the wild is uneven (GTK
good, Electron often needs --force-renderer-accessibility, some Qt apps expose almost
nothing), so OCR remains the fallback and every entry point degrades to an empty
result rather than raising. These tests must therefore pass on a headless CI runner
with no AT-SPI at all, which is why the live-desktop ones skip rather than fail.
"""
import pytest

from eli.perception import ui_tree


def _live() -> bool:
    return ui_tree.available()


# ── degradation: the whole point is that this is safe to call anywhere ──────


def test_reason_is_populated_exactly_when_unavailable():
    if ui_tree.available():
        assert ui_tree.unavailable_reason() == ""
    else:
        assert ui_tree.unavailable_reason().strip(), "unavailable with no explanation"


@pytest.mark.parametrize("q", ["", "   ", None])
def test_empty_queries_return_nothing_rather_than_raising(q):
    assert ui_tree.find(q) == []


def test_invoke_rejects_a_match_with_no_node():
    r = ui_tree.invoke({"text": "x"})
    assert r["ok"] is False and r["error"]


def test_invoke_never_raises_on_junk():
    for junk in (None, {}, {"_node": None}, "not a dict"):
        r = ui_tree.invoke(junk)
        assert r["ok"] is False


# ── scoring / ranking contract ──────────────────────────────────────────────
def test_exact_name_outranks_partial():
    assert ui_tree._score("Save", "Save") > ui_tree._score("Save", "Save As…")


def test_scoring_is_case_and_space_insensitive():
    assert ui_tree._score("save as", "  Save   As  ") == 1.0


def test_unrelated_names_score_low():
    assert ui_tree._score("Save", "Zoom Out") < 0.5


def test_actionable_roles_exclude_static_text():
    """The live case: a `label` reading "Files" is not the Files button."""
    assert "label" not in ui_tree.ACTIONABLE_ROLES
    assert "push button" in ui_tree.ACTIONABLE_ROLES


def test_walk_is_bounded():
    """An accessibility tree can expose every DOM node in a browser, and this runs on
    a user-facing 'click X' path."""
    assert 0 < ui_tree._MAX_NODES <= 20000
    assert 0 < ui_tree._MAX_DEPTH <= 64


# ── serialisation: live handles must never leak into a result ───────────────
def test_public_matches_strips_the_live_node_handle():
    boxes = [{"text": "a", "cx": 1, "cy": 2, "_node": object()}]
    out = ui_tree.public_matches(boxes)
    assert "_node" not in out[0]
    assert out[0]["text"] == "a"


def test_public_matches_handles_empty():
    assert ui_tree.public_matches([]) == []
    assert ui_tree.public_matches(None) == []


def test_describe_is_safe_on_junk():
    assert ui_tree.describe(None) == ""
    assert isinstance(ui_tree.describe({"role": "button", "text": "Go"}), str)


def test_describe_flags_disabled():
    assert "disabled" in ui_tree.describe(
        {"role": "push button", "text": "Save", "enabled": False, "cx": 1, "cy": 2})


# ── live desktop (skipped where AT-SPI is absent, e.g. CI) ──────────────────


@pytest.mark.skipif(not _live(), reason="no AT-SPI on this machine")
def test_live_matches_carry_geometry_and_state():
    hits = ui_tree.find("", actionable_only=False) or ui_tree.find("e", actionable_only=False,
                                                                   min_score=0.0, max_matches=3)
    for b in hits[:3]:
        for key in ("text", "x", "y", "w", "h", "cx", "cy", "role", "enabled"):
            assert key in b, f"missing {key}"
        assert b["w"] > 0 and b["h"] > 0


# ── the system's PyGObject is taken only when it is built for this Python ───

def _gi_folder(base, *names):
    gi_dir = base / "gi"
    gi_dir.mkdir(parents=True)
    for name in names:
        (gi_dir / name).write_bytes(b"")
    return str(base)


def test_a_system_pygobject_built_for_another_python_is_not_added(tmp_path, monkeypatch):
    """/usr/lib/python3/dist-packages was added with no version check: the bundle's Python failed on
    the system 3.14's compiled gi part and kept a foreign folder on its path."""
    import sys
    other = f"{sys.version_info.major}{sys.version_info.minor + 2}"
    foreign = _gi_folder(tmp_path / "dist-packages", f"_gi.cpython-{other}-x86_64-linux-gnu.so")
    monkeypatch.setattr(ui_tree, "_system_gi_bases", lambda: (foreign,))
    assert ui_tree._system_gi_path() is None
    assert f"built for Python {sys.version_info.major}.{sys.version_info.minor + 2}" in ui_tree._SYSTEM_GI_NOTE


def test_a_system_pygobject_for_this_python_is_used(tmp_path, monkeypatch):
    from importlib.machinery import EXTENSION_SUFFIXES
    mine = _gi_folder(tmp_path / "site-packages", f"_gi{EXTENSION_SUFFIXES[0]}")
    monkeypatch.setattr(ui_tree, "_system_gi_bases", lambda: (mine,))
    assert ui_tree._system_gi_path() == mine


def test_a_frozen_build_never_takes_the_systems_pygobject(tmp_path, monkeypatch):
    from importlib.machinery import EXTENSION_SUFFIXES
    mine = _gi_folder(tmp_path / "site-packages", f"_gi{EXTENSION_SUFFIXES[0]}")
    monkeypatch.setattr(ui_tree, "_system_gi_bases", lambda: (mine,))
    monkeypatch.setattr("eli.core.paths.is_frozen", lambda: True)
    assert ui_tree._system_gi_path() is None


def test_elis_own_window_is_never_what_is_clicked(monkeypatch):
    """"press the play button" clicked 'Play' in ELI's own chat, and "no you did not!" the words "you did not"."""
    import os
    from eli.perception import screen_locator

    class _App:
        def __init__(self, pid):
            self.pid = pid

        def get_process_id(self):
            return self.pid

    class _Desktop:
        apps = [_App(os.getpid()), _App(os.getpid() + 1)]

        def get_child_count(self):
            return len(self.apps)

        def get_child_at_index(self, i):
            return self.apps[i]

    class _Atspi:
        def get_desktop(self, _n):
            return _Desktop()

    monkeypatch.setattr(ui_tree, "_atspi", lambda: _Atspi())
    monkeypatch.setattr(ui_tree, "_walk", lambda app, q, out, seen: out.append(
        {"text": "Play", "role": "push button", "score": 1.0, "pid": app.pid}))
    assert [b["pid"] for b in ui_tree.find("Play")] == [os.getpid() + 1]

    def word(text, x, y, block, n):
        return {"text": text, "x": x, "y": y, "w": 40, "h": 20, "conf": 90, "page": 1, "block": block, "paragraph": 1,
                "line": 1, "word": n}
    chat = [word(w, 1800 + 50 * n, 1480, 1, n) for n, w in enumerate("press the play button".split())]
    page = [word("Play", 400, 300, 2, 0)]
    monkeypatch.setattr("eli.runtime.shell_followup.said_in_talk", lambda *roles: ["press the play button"])

    def located(boxes):
        found = screen_locator._find_matches("Play", boxes)
        return screen_locator._without_this_conversation({"ok": bool(found), "matches": found, "boxes": boxes,
                                                           "best": found[0] if found else None}, "Play")
    assert located(chat + page)["best"]["cx"] == 420
    assert not located(chat)["ok"], "the only 'Play' on screen is in the conversation"
    from eli.execution.effectors import screen
    monkeypatch.setattr("eli.perception.screen_locator.locate_on_screen", lambda query, click=False: located(chat))
    said = screen._h_screen_locate("SCREEN_LOCATE", {"query": "Play", "click": True})["content"]
    assert "this conversation's own text" in said, "the reason was replaced by a plain 'Could not find'"

    # said as the player's control ("press play"), the player is told when the screen has nothing to click
    told = []
    monkeypatch.setattr(screen, "_execute_impl", lambda action, args: told.append((action, args)) or {
        "ok": True, "player": "a player", "content": "▶ Playing — a player (Harbour Lights)"})
    out = screen._h_screen_locate("SCREEN_LOCATE", {"query": "Play", "click": True, "or_player": True})
    assert told == [("MEDIA_CONTROL", {"command": "play"})]
    assert out["ok"] and out["player"] == "a player" and "no 'Play' on the screen" in out["content"]
    assert "Harbour Lights" in out["content"]
    told.clear()
    screen._h_screen_locate("SCREEN_LOCATE", {"query": "Play", "click": True})
    screen._h_screen_locate("SCREEN_LOCATE", {"query": "Submit", "click": True, "or_player": True})
    assert told == [], "a click not said as a player's control, or on no control of one, never reaches the player"
