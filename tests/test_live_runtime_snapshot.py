"""llama.cpp gives n_ctx as a method (llm.n_ctx()). The engine's runtime snapshot called int() on the bound method,
which raised on every turn and was swallowed, so the snapshot fell back to guessing from parameter containers."""


def test_the_runtime_snapshot_reads_the_loaded_models_context_through_its_method(monkeypatch):
    from tests._standin_model import SlowModel
    from eli.cognition import gguf_inference as gi
    from eli.kernel.engine import CognitiveEngine
    monkeypatch.setattr(gi, "_llm", SlowModel(n_ctx=6144, n_batch=64))
    snap = CognitiveEngine()._live_runtime_snapshot()
    assert snap["n_ctx"] == 6144 and snap["batch"] == 64
