"""Tests for eli.cognition.persona — ~80 tests."""
from __future__ import annotations

from pathlib import Path


# ── Import guard ──────────────────────────────────────────────────────────

from eli.cognition.persona import get_persona


# ── Persona file ──────────────────────────────────────────────────────────

def test_persona_txt_exists():
    persona_path = Path(__file__).parents[1] / "eli" / "cognition" / "persona.txt"
    assert persona_path.exists(), "persona.txt not found"


# ── get_persona ──────────────────────────────────────────────────────────


def test_get_persona_text_not_empty():
    assert get_persona().strip()

def test_get_persona_text_contains_eli():
    assert "eli" in get_persona().lower()


# ── Persona content validation ────────────────────────────────────────────

def _get_persona():
    persona_path = Path(__file__).parents[1] / "eli" / "cognition" / "persona.txt"
    if persona_path.exists():
        return persona_path.read_text(encoding="utf-8")
    return ""

def test_persona_uses_english():
    text = _get_persona()
    if text:
        # Basic check — should have common English words
        common = {"the", "is", "and", "a", "to", "of", "in", "you"}
        words = set(text.lower().split())
        overlap = words & common
        assert len(overlap) >= 3


# ── Response sanitizer alignment with persona ────────────────────────────

def test_sanitizer_aligns_with_persona_no_of_course():
    from eli.cognition.output_governor import sanitize_assistant_text
    # If persona says don't use "Of course", sanitizer should strip it
    result = sanitize_assistant_text("Of course, let me help you.")
    assert "Of course" not in result

def test_sanitizer_aligns_with_persona_no_great_question():
    from eli.cognition.output_governor import sanitize_assistant_text
    result = sanitize_assistant_text("Great question! The answer is yes.")
    assert "Great question" not in result

def test_sanitizer_aligns_with_persona_no_short_answer():
    from eli.cognition.output_governor import sanitize_assistant_text
    result = sanitize_assistant_text("Short answer: yes, that's correct.")
    assert "Short answer:" not in result

def test_sanitizer_preserves_dry_tone():
    from eli.cognition.output_governor import sanitize_assistant_text
    text = "Incorrect. The value is 42, not 43."
    result = sanitize_assistant_text(text)
    assert "Incorrect" in result
    assert "42" in result


def test_the_persona_and_the_live_lines_give_one_stance_on_elis_world():
    """The persona and the live VR lines both treat ELI's rooms as a real place, not a metaphor."""
    from eli.world import embodiment
    embodiment.forget()
    embodiment.report({"surface": "eli_vr", "session": "s-1", "room": "workshop", "room_name": "Workshop",
                       "headset": True})
    try:
        assert "real 3D place" in embodiment.context_block()
    finally:
        embodiment.forget()
    persona = (Path(__file__).parents[1] / "eli" / "cognition" / "persona.txt").read_text(encoding="utf-8")
    assert "real 3D place" in persona and "body of light" in persona
    assert "metaphor/visualisation" not in persona and "pretend it's literally real" not in persona
    assert "on record" in persona, "the visits the memory holds are the ones to answer from"


# ── Overlay hygiene ───────────────────────────────────────────────────────

def test_hygiene_dedups_prunes_and_writes_the_overlay_the_way_a_refresh_does(tmp_path, monkeypatch):
    from eli.cognition import persona, persona_hygiene
    from eli.cognition.persona_updater import _dedup_lines
    overlay = tmp_path / "persona.auto.txt"
    monkeypatch.setenv("ELI_PERSONA_AUTO_PATH", str(overlay))
    overlay.write_text(
        "# Auto-updated persona overlay\n\n"
        "## Habits (Auto-Updated)\n- Opens the editor first\n- opens the editor first\n- Checks the weather\n\n"
        "## Runtime Patterns (Auto-Updated)\n- proactive daemon started\n- this: pipe_12\n",
        encoding="utf-8")
    assert persona.auto_path() == overlay
    result = persona_hygiene.clean_auto_persona()
    assert result["changed"] is True and result["sections"] == 2
    text = overlay.read_text(encoding="utf-8")
    habits, patterns = text.split("## Runtime Patterns (Auto-Updated)")
    # one of a repeated line is kept (the later), in the order it had
    assert [l for l in habits.splitlines() if l.startswith("- ")] == ["- opens the editor first", "- Checks the weather"]
    # a section left empty carries the mark every overlay refresh writes, not a second spelling of it
    assert patterns.strip() == "- none" and "(none)" not in text
    persona.update_auto_sections({"Habits (Auto-Updated)": ["opens the editor first", "Checks the weather"],
                                  "Runtime Patterns (Auto-Updated)": []})
    assert overlay.read_text(encoding="utf-8") == text, "hygiene and a refresh write the same file"
    assert _dedup_lines(["a", "B", "b ", "A"]) == ["b ", "A"]
    assert persona_hygiene.clean_auto_persona()["changed"] is False, "a clean overlay is left alone"
