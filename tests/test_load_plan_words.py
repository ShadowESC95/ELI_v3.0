"""A load plan said to a person (eli/core/load_plan_words): where the model runs, what it reads at once, what would be faster."""
import pytest

from eli.core.load_plan import Device, Plan
from eli.core.load_plan_words import say, words_in


def _plan(**kw):
    cards = [Device(i, f"CUDA{i}", "A Card", 6144, 8192, False) for i in range(kw.pop("cards", 1))]
    base = dict(model_path="/m/a.gguf", n_ctx=8192, n_gpu_layers=-1, n_batch=512, n_threads=6, cache_type_k="f16",
                cache_type_v="f16", flash_attn=True, split_mode=1, main_gpu=0, tensor_split=None, experts_in_ram=None, blocks=32,
                devices=cards, use_mb={d.index: 3072 for d in cards})
    return Plan(**{**base, **kw})


@pytest.mark.parametrize("plan, headline, line", [
    (_plan(), "Fits whole on your graphics card", "The fastest way"),
    (_plan(cards=2), "Fits whole on your 2 graphics cards", "The fastest way"),
    (_plan(n_gpu_layers=10, host_mb=2048), "Runs partly on your graphics card, partly on the processor", "of its 32 layers fit"),
    (_plan(experts_in_ram=20, host_mb=9000), "Runs on your graphics card, with part of the model in memory", "slower"),
    (_plan(cpu_only=True, n_gpu_layers=0), "Runs on the processor", "No graphics card takes part"),
    (_plan(n_gpu_layers=0), "Runs on the processor", "does not fit beside what the graphics card holds"),
], ids=["whole", "two cards", "partly", "experts", "processor", "no room"])
def test_where_it_runs(plan, headline, line):
    said = say(plan, 20.0)
    assert said.headline == headline and line in " ".join(said.lines) and said.good
    assert plan.describe() in said.technical and plan.describe() not in " ".join([said.headline, *said.lines])


def test_what_each_card_and_the_memory_hold():
    said = say(_plan(cards=2, n_gpu_layers=10, host_mb=2048), 20.0)
    assert said.holds == [("A Card (1)", 3.0, 6.0), ("A Card (2)", 3.0, 6.0), ("Memory", 2.0, 20.0)]


def test_less_than_was_asked_for_is_said_with_what_would_be_faster():
    said = " ".join(say(_plan(n_ctx=8192, asked={"n_ctx": 40000}, faster_ctx=4096)).lines)
    assert "You asked for 40,000 tokens; this is the most that fits." in said
    assert "Reading less at once (4,096 tokens)" in said and "replies faster" in said


def test_a_model_that_cannot_be_loaded_says_why():
    said = say(_plan(cannot_fit=True, notes=["first try", "it needs 40 GB and 20 GB are free"]))
    assert not said.good and said.lines == ["It needs 40 GB and 20 GB are free"]


def test_reading_from_the_disk_is_a_warning():
    said = say(_plan(reads_from_disk=True))
    assert not said.good and "very slow" in " ".join(said.lines)


def test_words_are_a_round_figure():
    assert words_in(0) == 0 and words_in(8192) == round(words_in(8192), -2) and 4000 < words_in(8192) < 6500
