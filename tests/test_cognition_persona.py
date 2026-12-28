"""Tests for eli.cognition.persona — ~80 tests."""
from __future__ import annotations

from pathlib import Path


from eli.cognition.persona import get_persona


def test_persona_txt_exists():
    persona_path = Path(__file__).parents[1] / "eli" / "cognition" / "persona.txt"
    assert persona_path.exists(), "persona.txt not found"


def test_get_persona_text_not_empty():
    assert get_persona().strip()

def test_get_persona_text_contains_eli():
    assert "eli" in get_persona().lower()


def _get_persona():
    persona_path = Path(__file__).parents[1] / "eli" / "cognition" / "persona.txt"
    if persona_path.exists():
        return persona_path.read_text(encoding="utf-8")
    return ""

def test_persona_uses_english():
    text = _get_persona()
    if text:
        common = {"the", "is", "and", "a", "to", "of", "in", "you"}
        words = set(text.lower().split())
        overlap = words & common
        assert len(overlap) >= 3


def test_sanitizer_aligns_with_persona_no_of_course():
    from eli.cognition.output_governor import sanitize_assistant_text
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


def test_the_overlay_is_what_eli_likes_dislikes_and_holds_strongest_first(tmp_path):
    """The overlay held usage counts, daemon notes and ELI's own telemetry, read into every prompt as its persona."""
    import sqlite3
    import time
    from eli.cognition import persona, stance_store
    from eli.cognition.persona_updater import write_positions
    from eli.memory import get_memory
    mem = get_memory()
    now = time.time()
    conn = sqlite3.connect(mem.db_path)
    cur = conn.cursor()
    stance_store.ensure_tables(cur)
    said = {"tide tables": ("I like a tide table more than any forecast.", 1, 6),
            "fog horns": ("I cannot stand a fog horn at night.", -1, 4),
            "lighthouse keepers": ("A lighthouse keeper's log is history worth keeping.", 0, 3),
            "harbour wall": ("I could not read the harbour wall camera this turn.", None, 5),
            "sea shanties": ("I like a sea shanty sung badly.", 1, 1)}
    for topic, (position, valence, times) in said.items():
        for k in range(times):
            stance_store.record_stance(cur, topic, position, now=now - 86400 * (times - k))
        sid = cur.execute("SELECT id FROM eli_stances WHERE position = ?", (position,)).fetchone()[0]
        stance_store.set_valence(cur, sid, valence)
    stance_store.record_stance(cur, "rope knots", "I hold that a bowline beats every other knot.", now=now)
    conn.commit()
    conn.close()

    assert write_positions(mem) is True
    text = persona.read_auto_persona()
    assert text.splitlines() == ["## What you like", "- I like a tide table more than any forecast.", "",
                                 "## What you dislike", "- I cannot stand a fog horn at night.", "",
                                 "## What you hold", "- A lighthouse keeper's log is history worth keeping."]
    assert "sea shanty" not in text, "argued once, a week ago: below the retrieval threshold"
    assert "harbour wall" not in text and "bowline" not in text, "no position, and not yet judged"
    assert write_positions(mem) is False, "unchanged, not written again"
    assert persona.get_persona().endswith(text)
