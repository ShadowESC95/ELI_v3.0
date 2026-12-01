"""Prompt and text budgets follow the window that loaded, and whisper's GPU use follows the card.

Each of these was a fixed size tuned for one window: a 12000-character persona valve, a compact
switch at 8192/12288 tokens, evidence blocks "sized for a 16384-ctx model", a 12000-character
PDF and code window, a 4096-token answer cap. Too big for a 2k model, a sliver of a 128k one.
"""
from __future__ import annotations

import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _engine(monkeypatch, window):
    from eli.kernel import engine as E
    eng = E.CognitiveEngine.__new__(E.CognitiveEngine)
    monkeypatch.setattr(E.CognitiveEngine, "_runtime_n_ctx", lambda self: window)
    monkeypatch.setattr(E.CognitiveEngine, "_generation_settings", lambda self: {"max_tokens": 512})
    from eli.cognition import context_budget
    monkeypatch.setattr(context_budget, "chars_per_token", lambda: 4.0)
    return E, eng


def test_the_persona_is_trimmed_to_its_share_of_the_window(monkeypatch):
    E, eng = _engine(monkeypatch, 4096)
    monkeypatch.setattr(E, "_load_persona_text", lambda: "x" * 20000)
    small = eng._compact_persona()
    E2, eng2 = _engine(monkeypatch, 131072)
    big = eng2._compact_persona()
    assert len(small) < 20000 <= len(big)


def test_a_trimmed_persona_ends_where_a_paragraph_does_and_stays_put_from_turn_to_turn():
    """Cut at a character count, the persona ended mid-sentence, and the cut moved with each turn's
    evidence, so no two turns' prompts began alike past it."""
    from eli.cognition.context_budget import head_within
    persona = "VOICE: dry and direct.\n\nHARD CONSTRAINTS:\n- Never invent a file.\n- Always cite.\n\nWORLD: a room."
    cut = head_within(persona, len(persona) - 3)
    assert cut == "VOICE: dry and direct.\n\nHARD CONSTRAINTS:\n- Never invent a file.\n- Always cite."
    assert {head_within(persona, n) for n in range(len(cut), len(persona))} == {cut}, "the same cut for a range of budgets"
    assert head_within(persona, 40) == "VOICE: dry and direct.", "a paragraph, then a line"
    assert head_within("one long line with no break at all", 10) == "one long l"
    assert head_within(persona, 10 ** 6) == persona


def test_compact_prompt_is_chosen_by_fit_not_by_window_size(monkeypatch):
    E, eng = _engine(monkeypatch, 4096)
    monkeypatch.setattr(E, "_load_persona_text", lambda: "x" * 30000)       # 7500 tokens
    assert eng._use_compact_system("hello there", "", "chain_of_thought") is True
    E, eng = _engine(monkeypatch, 65536)
    monkeypatch.setattr(E, "_load_persona_text", lambda: "x" * 30000)
    assert eng._use_compact_system("a long and careful question " * 3, "", "chain_of_thought") is False


def test_evidence_budgets_scale_with_the_window():
    text = (ROOT / "eli/kernel/stages/prompt_assembly.py").read_text(encoding="utf-8")
    body = text[text.index("    def _build_evidence_prompt"):][:1500]
    assert "BUDGET_SNIPPETS = 2048" not in body and "_win * " in body


def test_code_review_windows_are_half_the_loaded_window(monkeypatch):
    from eli.runtime import code_examiner, runtime_policy
    from eli.cognition import context_budget
    monkeypatch.setattr(context_budget, "chars_per_token", lambda: 4.0)
    monkeypatch.setattr(runtime_policy, "context_size", lambda default=0: 8192)
    assert code_examiner._max_file_chars() == 16384
    monkeypatch.setattr(runtime_policy, "context_size", lambda default=0: 0)
    assert code_examiner._max_file_chars() > 10 ** 12          # no window, nothing to cut to


def test_the_mode_evidence_table_scales_with_the_window(monkeypatch):
    from eli.cognition import context_synthesiser as cs
    from eli.runtime import runtime_policy
    monkeypatch.setattr(runtime_policy, "context_size", lambda default=0: runtime_policy._BUDGET_REFERENCE_CTX * 4)
    big = cs._handoff_budgets("tree_of_thoughts")
    monkeypatch.setattr(runtime_policy, "context_size", lambda default=0: runtime_policy._BUDGET_REFERENCE_CTX // 4)
    small = cs._handoff_budgets("tree_of_thoughts")
    assert big["grounded_max_chars"] == 16 * small["grounded_max_chars"]
    assert big["grounded_max_lines"] == small["grounded_max_lines"]    # counts are not sizes


def test_answers_are_capped_by_the_window_only():
    from eli.core.startup_hardware_optimizer import max_tokens_from_ctx
    assert max_tokens_from_ctx(262144) == 131072
    assert max_tokens_from_ctx(2048) == 1024


def test_timeouts_grow_with_the_window_without_steps(monkeypatch):
    from eli.runtime import runtime_policy
    times = []
    for ctx in (8192, 16384, 32768, 131072):
        monkeypatch.setattr(runtime_policy, "context_size", lambda default=0, c=ctx: c)
        times.append(runtime_policy.timeout("x", 10.0))
    assert times[0] == 10.0 and times[1] == pytest.approx(12.5) and times[2] == pytest.approx(15.0)
    assert times[3] > times[2]


# ── whisper takes the GPU only when there is measured room ──────────────────

def test_whisper_stays_off_the_gpu_when_the_language_model_needs_it(monkeypatch, tmp_path):
    """Whisper goes on the card only if the card still holds it after the language model's plan."""
    from eli.perception import local_whisper_stt as w
    from eli.core import config, load_plan
    import eli.core.hardware_profile as hp
    import eli.cognition.gguf_inference as gi
    card = {"index": 0, "name": "Card", "vendor": "nvidia", "total_mb": 12288}
    monkeypatch.setattr(w, "_whisper_card", lambda: dict(card))
    monkeypatch.setattr(w, "_measured_footprint_mb", lambda c, m: None)
    monkeypatch.setattr(w, "_whisper_weights_mb", lambda m, d: 461.0)
    monkeypatch.setattr(hp, "vram_reserve_mb", lambda **k: 46)
    monkeypatch.setattr(gi, "_llm", None)
    monkeypatch.setattr(config, "get_gguf_model_path", lambda: "m.gguf")
    monkeypatch.setattr(gi, "load_request", lambda path: None)
    dev = load_plan.Device(0, "CUDA0", "Card", 0, 12288, False)
    plan = load_plan.Plan(model_path="m.gguf", n_ctx=4096, n_gpu_layers=33, n_batch=512, n_threads=6,
                          cache_type_k="", cache_type_v="", flash_attn=True, split_mode=1, main_gpu=0,
                          tensor_split=None, experts_in_ram=None, blocks=32, devices=[dev],
                          use_mb={0: 6900.0})
    monkeypatch.setattr(load_plan, "plan", lambda req: plan)
    card["free_mb"] = 7200                       # 300 MB left after the language model: no room
    assert w._gpu_room_for_whisper("small.en", str(tmp_path)) is False
    card["free_mb"] = 11500                      # 4.5 GB left: room
    assert w._gpu_room_for_whisper("small.en", str(tmp_path)) is True
    plan.n_gpu_layers = 20                       # the language model does not fit: whisper stays off
    assert w._gpu_room_for_whisper("small.en", str(tmp_path)) is False


def test_whisper_is_never_put_on_the_gpu_on_a_guess(monkeypatch, tmp_path):
    from eli.perception import local_whisper_stt as w
    monkeypatch.setattr(w, "_whisper_card", lambda: {"name": "Card", "vendor": "nvidia", "free_mb": 24000})
    monkeypatch.setattr(w, "_measured_footprint_mb", lambda c, m: None)
    monkeypatch.setattr(w, "_whisper_weights_mb", lambda m, d: 0.0)         # not downloaded
    assert w._gpu_room_for_whisper("small.en", str(tmp_path)) is False


def test_the_evidence_prompt_quotes_what_the_bus_ran_instead_of_running_it_again(monkeypatch):
    """The action the agent bus had already run was run a second time, with other arguments, only
    to quote its output."""
    from types import SimpleNamespace
    from eli.kernel.stages import prompt_assembly as pa

    ran = []
    monkeypatch.setattr(pa, "execute_action",
                        lambda action, args: ran.append(action) or {"ok": True, "content": "second run"})
    me = SimpleNamespace(_runtime_n_ctx=lambda: 4096, _compact_persona=lambda: "persona",
                         _cap_text=pa.PromptAssemblyMixin._cap_text)
    bus = SimpleNamespace(intent_action="RUNTIME_STATUS", agents_used=[], memory_context="", agent_results=[],
                          action_result={"ok": True, "action": "RUNTIME_STATUS", "content": "first run: 4096 context"})
    prompt = pa.PromptAssemblyMixin._build_evidence_prompt(me, "what are you running on", bus)
    assert ran == [] and "first run: 4096 context" in prompt
    bus.action_result = None      # the bus has nothing for it: it is run here, once
    prompt = pa.PromptAssemblyMixin._build_evidence_prompt(me, "what are you running on", bus)
    assert ran == ["RUNTIME_STATUS"] and "second run" in prompt


def test_the_self_model_is_read_once_for_a_prompt():
    """Both places the system prompt carries ELI's self-model read it afresh, and each read asks
    the ledger, the goals and the document index."""
    from eli.kernel.engine import CognitiveEngine

    class _Awareness:
        reads = 0
        capability_count = 0

        def context_block(self):
            type(self).reads += 1
            return "SELF-MODEL: seven agents, one room"

    engine = CognitiveEngine()
    engine._awareness = _Awareness()
    system = engine._build_enhanced_system(memory_context="notes on rivers",
                                           user_input="tell me how rivers shape a valley")
    assert _Awareness.reads == 1
    assert system.count("SELF-MODEL: seven agents, one room") == 1, "once, not again at the head of the brief"
    # the turn dossier in the brief carries it too: the prompt still reads it once
    system = engine._build_enhanced_system(
        memory_context="notes on rivers", user_input="tell me how rivers shape a valley",
        situation_brief="[MACHINE & ELI RUNTIME — verified]\nELI v3\n\nSELF-MODEL: seven agents, one room")
    assert system.count("SELF-MODEL: seven agents, one room") == 1 and "MACHINE & ELI RUNTIME" in system
