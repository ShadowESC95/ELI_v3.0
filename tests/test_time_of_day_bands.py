"""The stated time bands and the actual ones must never drift apart.

At 00:21 ELI opened with "Morning, Alex." It was not hallucinating: part_of_day()
had only three bands, so `hour < 12` returned "morning" for every hour after
midnight, and context_synthesiser handed that to the model as authoritative fact
under "Do not guess the time or the part of day". The prose said the same thing.
The bands the prompt states are now read from part_of_day's own table, and checked against it.
"""
import re
import time

from eli.runtime.reflection import clock_line, part_of_day, report_label


def _at(hour: int) -> float:
    return time.mktime(time.struct_time((2026, 8, 25, hour, 30, 0, 1, 237, -1)))


def test_after_midnight_is_night_not_morning():
    for h in (0, 1, 2, 3, 4):
        assert part_of_day(_at(h)) == "night", f"{h:02d}:30 reported as morning again"


def test_bands_cover_every_hour_and_wrap():
    seen = {h: part_of_day(_at(h)) for h in range(24)}
    assert seen[5] == "morning" and seen[11] == "morning"
    assert seen[12] == "afternoon" and seen[16] == "afternoon"
    assert seen[17] == "evening" and seen[20] == "evening"
    assert seen[21] == "night" and seen[23] == "night"
    assert set(seen.values()) == {"night", "morning", "afternoon", "evening"}


def test_the_clock_every_prompt_carries_states_the_real_bands():
    """The bands the model is told to trust, read from the line it is given, against part_of_day at every hour."""
    line = clock_line(_at(1))
    assert "(night;" in line and "Tuesday 25 August 2026, 01:30" in line
    stated = {name: (int(a), int(b)) for name, a, b in re.findall(r"(night|morning|afternoon|evening) (\d{2}):00-(\d{2}):00", line)}
    assert set(stated) == {"night", "morning", "afternoon", "evening"}, line
    for h in range(24):
        said = next(name for name, (start, end) in stated.items()
                    if (start <= h < end) or (start > end and (h >= start or h < end)))
        assert said == part_of_day(_at(h)), f"{h:02d}:00: the line says {said}, part_of_day says {part_of_day(_at(h))}"


def test_one_clock_in_a_reply_prompt():
    """The brief and the closing lines each stated the time, in different words; a small model got both."""
    from eli.cognition.context_synthesiser import build_persona_handoff
    brief = build_persona_handoff("where does my sister work?")["assembled_context"]
    assert "CURRENT TIME" not in brief and "where does my sister work?" not in brief


def test_report_label_follows_the_clock():
    assert report_label(_at(2)).lower().startswith("night")
    assert report_label(_at(9)).lower().startswith("morning")
