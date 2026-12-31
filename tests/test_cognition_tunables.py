"""User-tunable cognition parameters: registry integrity, persistence/clamp, and
that the cognition code reads the live config value (GUI control is real)."""
from __future__ import annotations
from unittest.mock import patch
import pytest
import eli.core.config as C
from eli.core import cognition_tunables as T


def test_registry_integrity():
    keys = [t.key for t in T.TUNABLES]
    assert len(keys) == len(set(keys)), "duplicate tunable keys"
    for t in T.TUNABLES:
        assert t.key.startswith("cog."), t.key
        assert t.minimum <= t.default <= t.maximum, t.key
        assert t.help and t.label and t.group
    assert sum(len(v) for v in T.groups().values()) == len(T.TUNABLES)


def test_get_default_when_unset():
    C.delete("cog.mem_semantic_shown")
    assert T.get_tunable("cog.mem_semantic_shown") == 30


def test_set_and_clamp_roundtrip():
    assert T.set_tunable("cog.rerank_top_k", 33)
    assert T.get_tunable("cog.rerank_top_k") == 33
    T.set_tunable("cog.rerank_top_k", 99999)
    assert T.get_tunable("cog.rerank_top_k") == 160
    T.set_tunable("cog.rerank_top_k", -5)
    assert T.get_tunable("cog.rerank_top_k") == 1
    T.reset_defaults()
    assert T.get_tunable("cog.rerank_top_k") == 24


def test_unknown_key_rejected():
    with pytest.raises(KeyError):
        T.get_tunable("cog.does_not_exist")
    assert T.set_tunable("cog.does_not_exist", 5) is False


def test_snapshot_one_read_all_keys():
    snap = T.snapshot()
    assert set(snap) == {t.key for t in T.TUNABLES}
    assert all(isinstance(v, int) for v in snap.values())


class _FM:
    db_path = "/tmp/x.sqlite3"
    def recall_memory(self, q, limit=8, **_kw):
        return [{"id": str(i), "text": f"fact {i} about research"} for i in range(limit)]
    def search_conversations(self, q, user_id=None, limit=5): return []
    def get_recent_conversation(self, limit=6, user_id=None): return []
    def get_session_summaries(self, user_id=None, limit=3): return []


@pytest.mark.parametrize("val", [6, 19])
def test_memory_agent_honours_live_tunable(val):
    from eli.cognition.agent_bus import BusMemoryAgent
    from eli.memory.retrieval import invalidate_turn_cache
    invalidate_turn_cache()
    C.set("cog.mem_semantic_recall", val)
    C.set("cog.mem_semantic_shown", val)
    try:
        with patch("eli.memory.get_memory", return_value=_FM()), \
                patch("eli.core.model_tier.tier_scale", return_value=1.0):
            r = BusMemoryAgent().run(
                "tell me everything about my research and projects in depth",
                {"action": "CHAT"}, "s", "u")
        assert (r.data or {}).get("memory_context", "").count("fact ") == val
    finally:
        T.reset_defaults()


def test_numbers_saved_as_they_were_shown_are_not_multiplied_again(monkeypatch):
    """The page shows every number already multiplied for the model's size. Apply saved them all, and each read multiplied
    them again: 75 facts, then 187, whatever the user did."""
    monkeypatch.setenv("ELI_MODEL_TIER", "large")
    T.reset_defaults()
    try:
        shown = T.snapshot()
        assert shown["cog.mem_semantic_shown"] == 75
        assert T.keep(shown) == 0 and T.snapshot() == shown == T.snapshot(own=False)
        assert T.keep({**shown, "cog.mem_semantic_shown": 50}) == 1
        assert T.snapshot() == {**shown, "cog.mem_semantic_shown": 50} and T.get_tunable("cog.mem_semantic_shown") == 50
        monkeypatch.setenv("ELI_MODEL_TIER", "small")
        assert T.snapshot()["cog.mem_semantic_shown"] == 50, "the user's own, whatever model is loaded"
        assert T.snapshot()["cog.rerank_top_k"] == 24, "the rest follows the model"
    finally:
        T.reset_defaults()


def test_the_size_the_user_chose_is_the_one_the_budgets_go_by(monkeypatch):
    from eli.core import model_tier
    monkeypatch.delenv("ELI_MODEL_TIER", raising=False)
    try:
        T.keep(T.snapshot("large", own=False), "large")
        assert model_tier.detect_tier() == "large" and T.snapshot()["cog.mem_semantic_shown"] == 75
        T.reset_defaults()
        assert model_tier.detect_tier() == model_tier.measured_tier()
        assert T.snapshot() == T.snapshot(own=False), "the size's numbers are not kept as the user's"
    finally:
        T.reset_defaults()
