"""Locks on the operator's own settings being tried first, and on answers being
worth the wait they cost.

From a live 2.2.0 session running a 22.28GB / 30B model on a card with 6.5GB
free. Single replies took 57s, 136s, 186s. What came back:

    user> So are you somewhat back to normal? No more spouting nonsense?
    ELI > Yes. I've stopped spouting nonsense.

Three separate causes, none of them the model being slow:

1. THE VOICE SAID BE SHORT. Six places defined ELI as "terse" — persona.txt,
   three prompts in engine.py, context_synthesiser. On a machine where a reply
   costs two minutes, an instruction to be brief is the wrong instruction.
   "No filler" is worth keeping; "terse" is not.

2. THE ANSWER WAS CAPPED FOR NO REASON. quick was pinned to a flat 1024 and
   standard to 3072; engine.py capped the whole budget at min(4096, n_ctx // 3)
   on GPU and n_ctx // 4 on CPU. So a 128k-context model could never answer with
   more than 4k tokens. None of it bought speed: max_tokens is a ceiling, not a
   target, so it only ever bit when the model had more to say.

3. THE USER'S SETTINGS WERE NEVER TRIED. smart-fit ran first and its reduced
   result was queued ahead of "requested", so a config the operator explicitly
   chose in the startup dialog sat at position 2 behind one that always loaded.
   The setting was a suggestion, not a setting.

Nothing here hardcodes a new number — it removes four. The one real constraint,
prompt + generation <= n_ctx, is computed per call from the ACTUAL prompt in
gguf_inference._fit_generation_budget, which is the only place that can know it.
"""
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


VOICE_FILES = [
    "eli/cognition/persona.txt",
    "eli/cognition/context_synthesiser.py",
    "eli/kernel/stages/persona_text.py",
    "eli/kernel/stages/prompt_assembly.py",
]


@pytest.mark.parametrize("rel", VOICE_FILES)
def test_the_base_voice_does_not_ask_for_terseness(rel):
    import re
    text = (REPO / rel).read_text(encoding="utf-8")
    assert not re.search(r"\bterse\b", text, re.I), \
        f"{rel} still instructs the model to be terse"


def test_the_character_is_intact():
    """Removing 'terse' must not turn ELI into a cheerful assistant — the point
    was the length instruction, not the personality."""
    persona = (REPO / "eli/cognition/persona.txt").read_text(encoding="utf-8").lower()
    for trait in ("direct", "dry", "no flattery", "no filler"):
        assert trait in persona, f"lost '{trait}' from the persona"


def test_padding_is_still_discouraged():
    """"Say more" must not become "waffle"."""
    persona = (REPO / "eli/cognition/persona.txt").read_text(encoding="utf-8").lower()
    assert "filler" in persona or "padding" in persona


def test_engine_no_longer_caps_the_budget_at_a_fraction_of_the_window():
    """Strip comments first: the note explaining WHY these were removed quotes
    them verbatim, and matching that would make this test pass on prose."""
    src = (REPO / "eli/kernel/engine.py").read_text(encoding="utf-8")
    code = "\n".join(
        line for line in src.splitlines() if not line.lstrip().startswith("#")
    )
    for bad in ("min(4096, n_ctx // 3)", "max(384, n_ctx // 4)"):
        assert bad not in code, f"{bad} is back — a blind guess at the prompt size"


@pytest.mark.parametrize("n_ctx,prompt_tok,at_least", [
    (12192, 5184, 6000),
    (131072, 8000, 100000),
    (4096, 3000, 500),
])
def test_the_budget_is_whatever_the_window_actually_has_left(n_ctx, prompt_tok, at_least, monkeypatch):
    import eli.cognition.gguf_inference as G

    class FakeLLM:
        def n_ctx(self):
            return n_ctx

    monkeypatch.setattr(G, "_estimate_prompt_tokens", lambda llm, p: len(p) // 4)
    monkeypatch.setattr(G, "_effective_ctx_limit", lambda llm: llm.n_ctx())
    monkeypatch.setattr(G, "_truncate_prompt_to_tokens", lambda llm, p, b: p[: b * 4])

    _, budget = G._fit_generation_budget(FakeLLM(), "x" * (prompt_tok * 4), n_ctx)
    assert budget >= at_least
    assert prompt_tok + budget <= n_ctx
