"""Memory must not be the first thing sacrificed to fit the window."""
from eli.cognition.context_budget import (
    memory_char_budget, output_reserve_tokens, trim_memory_context, is_recall_question,
)

CTX = (
    "Verified stored memories (2 found):\n  - [2026-09-01] alpha fact\n  - [2026-09-02] beta fact\n\n"
    "Reranked evidence:\n"
    + "\n".join(f"{i:02d}. [conversation] hit number {i} " + "x" * 120 for i in range(1, 9))
    + "\n\nRecent turns:\n"
    + "\n".join(f"User: turn {i} " + "y" * 60 for i in range(1, 7))
)


def test_the_logged_case_no_longer_hits_the_floor():
    old = max(400, int(12280 * 3.5 * 0.8) - 11000 - 13000 - 4912 * 4)
    new = memory_char_budget(12280, 24000, 4912)
    assert old == 400
    assert new > 2500


def test_reserve_scales_with_the_window_and_never_exceeds_the_request():
    assert output_reserve_tokens(4912, 12280) == 12280 * 13 // 100
    assert output_reserve_tokens(300, 12280) == 300
    assert output_reserve_tokens(4912, 2048) == 2048 * 13 // 100
    assert output_reserve_tokens(4912, 1024) == 256, "and never less than an answer needs"
    assert output_reserve_tokens(-1, 12280) == 12280 * 13 // 100


def test_what_recall_found_keeps_a_third_of_the_window_whatever_the_question_is_worded_like():
    """"where does my friend Petra live?" kept 400 of the 5,093 characters recall had found on a 4,096-token model, beside
    4,000 when the word "history" stood anywhere in the prompt: ELI said it knew nothing of her."""
    assert memory_char_budget(12280, 40000, 4912, wanted_chars=5199) == min(5199, int(12280 * 3.5 * 0.8) * 33 // 100)
    assert memory_char_budget(4096, 9000, 819, wanted_chars=5093) == int(4096 * 3.5 * 0.8) * 33 // 100
    assert memory_char_budget(4096, 90000, 819, wanted_chars=90) == 400, "nothing is held for evidence there is not"
    assert memory_char_budget(131072, 9000, 819, wanted_chars=5093) > 200000, "a wide window has room anyway"


def test_trim_keeps_the_best_ranked_lines_not_the_tail():
    out = trim_memory_context(CTX, 900)
    assert "hit number 1 " in out and "hit number 2 " in out
    assert "hit number 8" not in out
    assert len(out) <= 900 + 40


def test_trim_keeps_the_newest_turns():
    out = trim_memory_context(CTX, 1300)
    assert "turn 6" in out
    assert "turn 1 " not in out


def test_verified_block_survives_first():
    out = trim_memory_context(CTX, 420)
    assert "alpha fact" in out


def test_short_context_is_untouched():
    assert trim_memory_context("Recent turns:\nUser: hi", 4000) == "Recent turns:\nUser: hi"


def test_a_header_is_never_left_alone():
    out = trim_memory_context(CTX, 500)
    for header in ("Reranked evidence:", "Recent turns:"):
        if header in out:
            after = out.split(header, 1)[1].lstrip("\n")
            assert after and not after.startswith(("Verified", "Reranked", "Recent"))


def test_recall_question_detection():
    assert is_recall_question("What movies/series was i watching the past week or two?")
    assert is_recall_question("remember our recent conversations?")
    assert not is_recall_question("open spotify")
