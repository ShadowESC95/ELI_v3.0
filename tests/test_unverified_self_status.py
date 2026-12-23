"""ELI doesn't state its own internals or hardware state without having checked them.

Grounded turns (the ones that read the live pipeline or the loader's report) may describe them.
"""
import pytest

from eli.cognition.output_governor import (
    claims_unverified_self_status,
    contradicts_the_loaded_placement,
    drop_unverified_self_status,
)

# (reply, what must go, what must stay)
_INVENTED_MECHANISM = (
    "You're not getting data dumps because I didn't have a chance to activate the guard - and honestly, "
    "I'm still figuring out why it's not triggering when you're clearly trying to push me. But let's cut "
    "through the noise: if you're tired of the dump, just tell me what you need.",
    ("activate the guard", "still figuring out why"), "tell me what you need")
_UNCHECKED_HARDWARE = (
    "You're not exactly wrong, but I'm still running on a few half-baked assumptions. The GPU's back to "
    "full offload, the documentary is playing on loop, and I've got a 4th sequel in my head.",
    ("full offload",), "half-baked assumptions")


@pytest.mark.parametrize("reply, gone, kept", [_INVENTED_MECHANISM, _UNCHECKED_HARDWARE])
def test_an_unchecked_claim_is_dropped_and_the_rest_kept(reply, gone, kept):
    assert claims_unverified_self_status(reply, cards=[])
    out = drop_unverified_self_status(reply, is_grounded=False, cards=[])
    assert not any(g in out for g in gone) and kept in out


@pytest.mark.parametrize("reply", [_INVENTED_MECHANISM[0], _UNCHECKED_HARDWARE[0]])
def test_a_grounded_turn_keeps_it(reply):
    assert drop_unverified_self_status(reply, is_grounded=True, loaded={}) == reply


@pytest.mark.parametrize("text", [
    "My long question guard didn't fire on that one.",
    "The router never kicked in for that phrasing.",
    "I didn't activate the filter in time.",
])
def test_other_wordings_are_caught(text):
    assert claims_unverified_self_status(text, cards=[]), text


@pytest.mark.parametrize("keep", [
    "I can run a runtime audit if you want the real numbers.",
    "Your firewall rule did not trigger because the port was wrong.",
    "The smoke alarm didn't go off, which is worrying.",
    "The GPU in your machine is a mid-range card, which is plenty.",
    "Offloading more layers would need free VRAM.",
    "Your GPU is not the bottleneck here.",
])
def test_talk_about_other_things_is_untouched(keep):
    assert drop_unverified_self_status(keep, is_grounded=False, cards=[]) == keep


@pytest.mark.parametrize("only", ["My guard didn't fire.", "The GPU's back to full offload."])
def test_it_never_empties_a_reply(only):
    assert drop_unverified_self_status(only, is_grounded=False, cards=[]) == only


def test_what_the_cards_are_doing_is_not_said_without_measuring_it():
    """Any wording counts, and the cards' own model numbers count as naming them."""
    cards = ["NVIDIA GeForce RTX 4070", "NVIDIA GeForce RTX 4070"]
    reply = ("Point taken. Your RTX 4070s are sitting at idle. The GPUs are gathering dust right now. "
             "I can index your notes folder.")
    out = drop_unverified_self_status(reply, cards=cards)
    assert "4070" not in out and "gathering dust" not in out and "notes folder" in out
    assert drop_unverified_self_status(reply, is_grounded=True, cards=cards) == reply
    calm = "Your idle thoughts are welcome. The card game was fun."
    assert drop_unverified_self_status(calm, cards=cards) == calm


# ── held to what loaded, grounded or not ─────────────────────────────────────
_FULL_OFFLOAD = ("Slightly. The media control and app-focusing failures have been annoying, but I'm back to full "
                 "GPU offload now, so the heavy lifting is smooth again.\n\nWhat's new with you?")


def _report(**changed):
    """The loader's report of a model loaded with 41 layers on the GPU."""
    return {"provider": "gguf", "loaded": True, "gpu_offload_supported": True, "n_gpu_layers": 41, **changed}


def test_full_offload_is_not_claimed_while_experts_sit_in_ram():
    from eli.cognition.self_claims import drop_invented_self_claims
    loaded = _report(moe_experts_in_ram_layers=28)
    for out in (drop_unverified_self_status(_FULL_OFFLOAD, is_grounded=True, loaded=loaded),
                drop_invented_self_claims(_FULL_OFFLOAD, loaded=loaded)):
        assert "full gpu offload" not in out.lower() and "What's new with you?" in out


def test_a_model_wholly_on_the_gpu_may_say_so():
    assert drop_unverified_self_status(_FULL_OFFLOAD, is_grounded=True, loaded=_report()) == _FULL_OFFLOAD


def test_nothing_loaded_here_is_nothing_to_contradict():
    claim = "I'm back to full GPU offload now."
    assert contradicts_the_loaded_placement(claim, _report(moe_experts_in_ram_layers=28))
    assert not contradicts_the_loaded_placement(claim, _report(loaded=False, moe_experts_in_ram_layers=28))
    assert not contradicts_the_loaded_placement(claim, _report(provider="ollama", moe_experts_in_ram_layers=28))
    assert not contradicts_the_loaded_placement(claim, {})
