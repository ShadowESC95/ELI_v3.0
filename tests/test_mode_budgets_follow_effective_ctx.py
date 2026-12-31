"""What each reasoning mode works with (eli/core/mode_budgets.py): ELI's own numbers follow the model and the context that
loaded; the user's own stay the user's. Two tables wrote them into the settings, one of them after every model load: a user's
numbers were gone at the next start, and the temperatures the Reasoning page showed never reached the model."""
import pytest

from eli.core import mode_budgets as mb, runtime_settings as rs
from eli.core.startup_hardware_optimizer import resize_reply_to_effective_ctx
from tests._state_env import state_env

SMALL, LARGE = 4096, 10384


@pytest.fixture(autouse=True)
def settings(tmp_path, monkeypatch):
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_MODEL_TIER", "small")
    from eli.cognition import gguf_inference as gi
    monkeypatch.setattr(gi, "current_context_limit", lambda: 0)
    return gi


def test_elis_numbers_follow_the_context():
    small, large = (mb.elis_own(ctx, 0, 0.7) for ctx in (SMALL, LARGE))
    assert (small["quick"]["max_tokens"], large["quick"]["max_tokens"]) == (2048, 5192)
    assert small["self_consistency"]["samples"] < large["self_consistency"]["samples"]
    assert small["tree_of_thoughts"]["branches"] < large["tree_of_thoughts"]["branches"]


@pytest.mark.parametrize("size, rounds", [("tiny", 1), ("small", 1), ("medium", 2), ("large", 3), ("frontier", 4)])
def test_a_bigger_model_works_its_best_branch_over_more_often(monkeypatch, size, rounds):
    monkeypatch.setenv("ELI_MODEL_TIER", size)
    assert mb.elis_own(LARGE, 0, 0.7)["tree_of_thoughts"]["depth"] == rounds


@pytest.mark.parametrize("size", ["small", "medium", "large", "frontier"])
def test_no_stage_is_given_more_than_a_reply_may_have_nor_an_answer_less(monkeypatch, size):
    monkeypatch.setenv("ELI_MODEL_TIER", size)
    numbers = mb.elis_own(12192, 6000, 0.7)
    assert numbers["quick"]["max_tokens"] == numbers["chain_of_thought"]["max_tokens"] == numbers["constitutional_ai"]["max_tokens"] == 6000
    assert all(v <= 6000 for mode in numbers.values() for k, v in mode.items() if k.startswith("max_tokens"))
    assert numbers["quick"]["passes"] == 1 and "samples" not in numbers["quick"], "Quick is quick by doing less"


def test_the_ceiling_is_set_for_the_context_that_loaded_and_only_that_is_saved():
    before = dict(rs.load_settings())
    assert resize_reply_to_effective_ctx(LARGE) == {"max_tokens": 5192, "max_tokens_auto": 5192}
    assert rs.load_settings()["max_tokens"] == 5192 and mb.KEY not in rs.load_settings()
    assert resize_reply_to_effective_ctx(LARGE) == {}, "nothing to write the second time"
    assert resize_reply_to_effective_ctx(2048)["max_tokens"] == 1024, "a load that had to take less"
    assert {k for k, v in rs.load_settings().items() if before.get(k) != v} <= {"max_tokens", "max_tokens_auto"}


@pytest.mark.parametrize("bad", [0, -1, None])
def test_an_unknown_context_changes_nothing(bad):
    assert resize_reply_to_effective_ctx(bad) == {}


def test_a_context_built_past_the_models_training_does_not_count(settings, monkeypatch):
    monkeypatch.setattr(settings, "current_context_limit", lambda: 8192)
    assert resize_reply_to_effective_ctx(LARGE)["max_tokens"] == 4096


@pytest.mark.parametrize("before", [{}, {"mode_presets_ctx": 60160, "max_tokens": 30080}, {"max_tokens": -1}])
def test_the_users_own_reply_length_stays_through_every_load(before):
    rs.save_settings(before)
    assert resize_reply_to_effective_ctx(LARGE)["max_tokens"] == 5192, "ELI's own number is replaced, an older release's too"
    rs.save_settings({"max_tokens": 900})
    assert resize_reply_to_effective_ctx(SMALL) == {} and rs.load_settings()["max_tokens"] == 900
    assert mb.users_reply_ceiling(rs.load_settings()) == 900
    rs.save_settings(mb.reply_setting(0, rs.load_settings()))
    assert mb.users_reply_ceiling(rs.load_settings()) == 0, "back to auto"
    assert resize_reply_to_effective_ctx(SMALL)["max_tokens"] == 2048


def test_the_users_own_numbers_stay_through_a_load_and_the_rest_goes_on_following():
    shown = mb.in_effect(n_ctx=SMALL)
    shown["constitutional_ai"]["temperature"] = 0.9
    shown["self_consistency"]["samples"] = 5
    assert mb.keep(shown, n_ctx=SMALL) == {"constitutional_ai": {"temperature": 0.9}, "self_consistency": {"samples": 5}}
    resize_reply_to_effective_ctx(LARGE)
    now = mb.in_effect(n_ctx=LARGE)
    assert now["constitutional_ai"]["temperature"] == 0.9 and now["self_consistency"]["samples"] == 5
    assert now["quick"]["max_tokens"] == 5192, "never chosen, so it follows the context"
    assert mb.keep(mb.for_now(n_ctx=LARGE), n_ctx=LARGE) == {} and mb.in_effect(n_ctx=LARGE) == mb.for_now(n_ctx=LARGE)


@pytest.mark.parametrize("name, mode, cooler", [("cot", "chain_of_thought", True), ("Constitutional", "constitutional_ai", True),
                                                ("quick", "quick", False), ("self-c", "self_consistency", False)])
def test_the_engine_works_with_what_the_page_shows(name, mode, cooler):
    from eli.kernel.engine import CognitiveEngine
    engine = CognitiveEngine.__new__(CognitiveEngine)
    profile, page = engine._mode_profile(name), mb.in_effect(n_ctx=engine._runtime_n_ctx())[mode]
    assert profile["mode"] == mode and {k: profile[k] for k in page} == page
    assert (profile["temperature"] < 0.7) is cooler
