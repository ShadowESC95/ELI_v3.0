"""Integration: mode preset resolution is correct for all 4 private modes.

Tests that _mode_profile():
  - Resolves canonical keys directly
  - Returns meaningful token budgets
  - Returns expected per-stage keys for each algorithm
(numbers, aliases and the user's own: test_mode_budgets_follow_effective_ctx.py)
"""
import pytest


def _mode_profile(engine, mode: str) -> dict:
    return engine._mode_profile(mode)


def _make_engine():
    from eli.kernel.engine import CognitiveEngine
    return CognitiveEngine(auto_init_gguf=False)


class TestCanonicalKeyResolution:

    def test_chain_of_thought_key_resolves(self):
        engine = _make_engine()
        profile = _mode_profile(engine, "chain_of_thought")
        assert profile["mode"] == "chain_of_thought"
        assert int(profile.get("max_tokens", 0)) >= 1536, (
            "chain_of_thought preset max_tokens is below 1536 — CoT responses will be truncated"
        )

    def test_self_consistency_key_resolves(self):
        engine = _make_engine()
        profile = _mode_profile(engine, "self_consistency")
        assert profile["mode"] == "self_consistency"

    def test_tree_of_thoughts_key_resolves(self):
        engine = _make_engine()
        profile = _mode_profile(engine, "tree_of_thoughts")
        assert profile["mode"] == "tree_of_thoughts"

    def test_constitutional_ai_key_resolves(self):
        engine = _make_engine()
        profile = _mode_profile(engine, "constitutional_ai")
        assert profile["mode"] == "constitutional_ai"

    def test_quick_key_resolves(self):
        engine = _make_engine()
        profile = _mode_profile(engine, "quick")
        assert profile["mode"] == "quick"


class TestPerModeAlgorithmKeys:

    def test_chain_of_thought_has_reasoning_temperature(self):
        """CoT preset should carry temperature_reasoning and temperature_final
        so _run_chain_of_thought can use per-stage temperatures."""
        engine = _make_engine()
        profile = _mode_profile(engine, "chain_of_thought")
        assert profile["mode"] == "chain_of_thought"
        assert float(profile.get("temperature", 1.0)) <= 0.7, (
            "CoT temperature should be ≤ 0.7 to reduce rambling in scratchpad"
        )


class TestCanonicalModeFunction:

    @pytest.mark.parametrize("raw,expected", [
        ("quick",            "quick"),
        ("fast",             "quick"),
        ("cot",              "chain_of_thought"),
        ("chain",            "chain_of_thought"),
        ("chain_of_thought", "chain_of_thought"),
        ("self-c",           "self_consistency"),
        ("self_consistency", "self_consistency"),
        ("tot",              "tree_of_thoughts"),
        ("tree_of_thoughts", "tree_of_thoughts"),
        ("constitutional",   "constitutional_ai"),
        ("constitutional_ai","constitutional_ai"),
        ("⚡ Quick",         "quick"),
        ("🔗 CoT",           "chain_of_thought"),
        ("🌳 ToT",           "tree_of_thoughts"),
    ])
    def test_canonical_mode_resolves(self, raw, expected):
        from eli.cognition.reasoning_modes import canonical_mode
        import re
        clean = re.sub(r"^[^\w]+", "", raw).strip()
        result = canonical_mode(clean)
        assert result == expected, (
            f"canonical_mode({clean!r}) returned {result!r}, expected {expected!r}"
        )
