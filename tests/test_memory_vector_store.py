"""eli.memory.vector_store: what the store does with and without its embedding model, and after close()."""
from __future__ import annotations

import os
import threading

import pytest

from eli.memory.vector_store import VectorStore, resolve_embedder_path


def _bare_store():
    vs = VectorStore.__new__(VectorStore)
    vs._lock = threading.RLock()
    vs._embed_lock = threading.RLock()
    vs._closed = False
    vs._index = None
    vs._meta = []
    vs._adds_since_save = 0
    vs._tombstone_ids = set()
    return vs


def test_vector_store_add_reports_unindexed_when_embedder_missing():
    vs = _bare_store()
    vs._embedder = None
    assert vs.add("memory text", metadata={"memory_id": 1}) is False


def test_vector_store_add_reports_indexed_on_success():
    class DummyIndex:
        ntotal = 0

        def add(self, vec):
            self.ntotal += 1

    vs = _bare_store()
    vs._index = DummyIndex()
    vs._embed = lambda text, role="query": object()
    vs._prune = lambda: None
    vs._save_async = lambda: None

    assert vs.add("memory text", metadata={"memory_id": 1}) is True
    assert vs.ntotal == 1
    assert vs.meta_count == 1


def test_a_closed_store_never_touches_its_model_again():
    """Engine shutdown closed the embedding model underneath the store and left it in place; the
    next embed (a late memory, a search, the document indexer) read freed native memory and the
    process died with a segmentation fault."""
    calls = {"embed": 0, "close": 0}

    class Llm:
        def close(self):
            calls["close"] += 1

    class Embedder:
        _llm = Llm()

        def embed(self, text):
            calls["embed"] += 1
            return [1.0, 0.0]

    vs = _bare_store()
    vs._embedder = Embedder()
    assert vs.embed_text("before") == [1.0, 0.0]
    vs.close()
    assert calls == {"embed": 1, "close": 1}
    vs._init_embedder = lambda: pytest.fail("a closed store loaded its model again")
    assert vs.embed_text("after") is None and vs._embed("after") is None and vs._get_embedder() is None
    assert vs.add("after", metadata={"memory_id": 2}) is False
    assert calls["embed"] == 1


@pytest.mark.skipif(not os.path.isfile(resolve_embedder_path() or ""), reason="no embedding model in models/embeddings")
def test_the_real_model_finds_by_meaning_and_survives_close(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path))
    vs = VectorStore()
    assert vs._embedder is not None, vs._embedder_error
    assert vs.add("The cat slept on the warm windowsill all afternoon", metadata={"memory_id": 1})
    assert vs.add("Quarterly VAT return is due at the end of the month", metadata={"memory_id": 2})
    hits = vs.search("a sleepy kitten in the sun", top_k=2)
    assert hits and "cat" in hits[0]["text"]
    assert isinstance(vs.search("!@#$%^&*() Héllo wörld", top_k=1000), list)
    vs.close()
    assert vs.embed_text("after close") is None
    assert vs.add("after close", metadata={"memory_id": 3}) is False


@pytest.fixture
def switch(tmp_path, monkeypatch):
    """switch(name, **made): start with another embedding model, a real one of a few kilobytes (tests/_tiny_embedder.py)."""
    pytest.importorskip("llama_cpp")
    pytest.importorskip("faiss")
    from eli.memory import vector_store
    from tests._tiny_embedder import use
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(vector_store, "_store", None)
    yield lambda name, **made: use(monkeypatch, tmp_path / f"{name}.gguf", **made)
    if vector_store._store is not None:
        vector_store._store.close()


def test_another_embedder_makes_the_index_its_own(switch):
    """Its vectors were compared with the last one's when both were as wide, and refused one by one when they were not."""
    wren = switch("wren")
    assert wren.add("the ferry leaves at noon", metadata={"memory_id": 1}) and wren.flush() is not False
    again = switch("wren")
    assert again.same_embedder and again.ntotal == 1
    for name, made in (("lark", {"seed": 2, "width": 48}), ("finch", {"seed": 3, "width": 48})):
        other = switch(name, **made)
        assert not other.same_embedder and other.ntotal == 0 and other._dim == 48
        assert other.add("the ferry leaves at noon", metadata={"memory_id": 1}) and other.flush() is not False
        assert other.search("the ferry leaves at noon", top_k=1)[0]["memory_id"] == 1


def test_a_reranker_is_refused_as_the_embedder(switch):
    ranks = switch("ranks", pooling=4)
    assert ranks._embedder is None and "ranks.gguf" in ranks._embedder_error and "not an embedding model" in ranks._embedder_error


@pytest.mark.parametrize("pooling", [1, 0], ids=["one vector", "a vector for each token"])
def test_a_long_text_is_read_to_its_end(switch, pooling):
    """Past the embedder's batch only the beginning was read."""
    import numpy as np
    store = switch("wren", pooling=pooling)
    start = "the tide tables of the harbour. " * 60
    one, other = (np.array(store.embed_text(start + end * 60, role="document")) for end in ("aaaa ", "zzzz "))
    assert one.shape == other.shape == (32,) and not np.allclose(one, other, atol=1e-3)


def test_what_unrelated_text_scores_is_measured_for_each_embedder_and_kept(switch):
    """The cosines that meant "close" were one embedder's: others found nothing, or everything."""
    wren = switch("wren")
    level = wren.unrelated()
    assert level and -1 <= level[0] <= 1 and level[1] > 0
    assert wren.add("the ferry leaves at noon", metadata={"memory_id": 1}) and wren.flush() is not False
    wren.unrelated()
    assert switch("wren")._unrelated == pytest.approx(level)
    assert switch("lark", seed=2).unrelated() != pytest.approx(level, abs=1e-4)


def _store_on_disk(tmp_path, saved_texts):
    """A bare store with a real saved index of `saved_texts`, and an embedder that can be cut off."""
    faiss = pytest.importorskip("faiss")
    import numpy as np
    from eli.memory.vector_store import EMBED_DIM
    vs = _bare_store()
    vs._index_path, vs._meta_path, vs._save_generation = str(tmp_path / "index.faiss"), str(tmp_path / "meta.json"), 0
    vs._index = faiss.IndexFlatL2(EMBED_DIM)
    if saved_texts:
        vs._index.add(np.ones((len(saved_texts), EMBED_DIM), dtype="float32"))
    vs._meta = [{"memory_id": i, "text": t} for i, t in enumerate(saved_texts)]
    vs.flush()

    class Embedder:
        _llm = None
        calls = 0
        stop_after = None

        def embed(self, text):
            Embedder.calls += 1
            if Embedder.stop_after and Embedder.calls >= Embedder.stop_after:
                vs._closed, vs._embedder = True, None
            return [0.5] * EMBED_DIM
    return vs, Embedder, faiss


def test_a_rebuild_cut_short_by_shutdown_keeps_the_saved_index(tmp_path):
    """Live: a background rebuild was still running when ELI closed; it replaced the index with the
    2 memories it had reached and saved that, and the next start loaded 2 vectors."""
    vs, Embedder, faiss = _store_on_disk(tmp_path, ["saved one", "saved two", "saved three"])
    Embedder.stop_after = 2
    vs._embedder = Embedder()
    assert vs.rebuild_full([{"text": f"memory {i}", "memory_id": i} for i in range(10)]) is False
    assert [m["text"] for m in vs._meta] == ["saved one", "saved two", "saved three"] and vs.ntotal == 3
    assert faiss.read_index(vs._index_path).ntotal == 3


def test_a_rebuild_without_its_model_keeps_the_saved_index(tmp_path):
    vs, _Embedder, faiss = _store_on_disk(tmp_path, ["saved one", "saved two"])
    vs._embedder = None
    assert vs.rebuild_full([{"text": "memory", "memory_id": 1}]) is False
    assert vs.ntotal == 2 and faiss.read_index(vs._index_path).ntotal == 2


def test_the_rebuild_button_indexes_what_the_policy_keeps_with_ids(tmp_path, monkeypatch):
    """The upgrade step and the settings button used a second rebuild that emptied the live index
    first, ignored the storage policy (166 entries where 73 belonged) and could pair vectors with
    the wrong texts."""
    import sqlite3
    from eli.memory.memory import Memory, rebuild_vector_index_from_search_db
    db = tmp_path / "user.sqlite3"
    mem = Memory(db_path=str(db))
    ids = [mem.store_memory(t, tags=["conversation"])["id"] for t in
           ("the garden fence needs a coat of paint", "the kettle in the back kitchen is new",
            "Top topics: garden, kettle, paint")]
    with sqlite3.connect(db) as c:
        c.execute("UPDATE memories SET origin = 'telemetry' WHERE id = ?", (ids[2],))
    monkeypatch.setattr("eli.core.paths.user_db_path", lambda: db)
    vs, Embedder, _faiss = _store_on_disk(tmp_path, [])
    vs._embedder = Embedder()
    monkeypatch.setattr("eli.memory.vector_store.get_vector_store", lambda: vs)
    result = rebuild_vector_index_from_search_db()
    assert result["ok"] and result["indexed"] == 2 and result["source_count"] == 2 and result["skipped"] == 0
    assert sorted(m["memory_id"] for m in vs._meta) == sorted(ids[:2])
    assert all(m["text"] in ("the garden fence needs a coat of paint", "the kettle in the back kitchen is new")
               for m in vs._meta)


def _embedder_built(monkeypatch, cards, *, model_loaded=False, gpu_refuses=False):
    """The settings the embedder is built with, on a machine with these GPUs."""
    import sys
    import types
    from eli.cognition import gguf_inference
    from eli.core import load_plan
    built = []

    class _Llama:
        def __init__(self, model_path, embedding=False, n_ctx=0, n_gpu_layers=-1, verbose=True, n_threads=None,
                     offload_kqv=True, op_offload=True, main_gpu=0, split_mode=1, **kwargs):
            built.append(dict(n_gpu_layers=n_gpu_layers, offload_kqv=offload_kqv, op_offload=op_offload,
                              main_gpu=main_gpu, split_mode=split_mode))
            if gpu_refuses and n_gpu_layers:
                raise ValueError("Failed to create llama_context")

    monkeypatch.setitem(sys.modules, "llama_cpp", types.SimpleNamespace(Llama=_Llama))
    monkeypatch.setattr("eli.memory.vector_store.resolve_embedder_path", lambda: __file__)
    monkeypatch.setattr(gguf_inference, "is_loaded", lambda: model_loaded)
    monkeypatch.setattr(load_plan, "devices", lambda: cards)
    vs = _bare_store()
    vs._embedder = None
    vs._init_embedder()
    return built


def _card(index, free_mb):
    from eli.core.load_plan import Device
    return Device(index, f"CUDA{index}", "a GPU", free_mb, 8192, False)


def test_with_no_gpu_the_embedder_keeps_every_part_of_itself_in_ram(monkeypatch):
    """Its room is reserved in RAM. With every layer on the processor llama.cpp still put its working
    buffers on the GPU (54 MB on a CUDA build), after the language model's plan had left that card a
    sliver, and the next reply aborted."""
    assert _embedder_built(monkeypatch, []) == [
        {"n_gpu_layers": 0, "offload_kqv": False, "op_offload": False, "main_gpu": 0, "split_mode": 1}]


def test_the_embedder_takes_the_card_with_most_room_before_the_model_is_planned(monkeypatch):
    """On a GPU it embeds in milliseconds, in RAM in over a second while the processor is busy."""
    built = _embedder_built(monkeypatch, [_card(0, 3000), _card(1, 7000)])
    assert built == [{"n_gpu_layers": -1, "offload_kqv": True, "op_offload": True, "main_gpu": 1, "split_mode": 0}]


def test_once_the_model_is_loaded_the_embedder_stays_in_ram(monkeypatch):
    """The plan left the cards only what the replies need."""
    built = _embedder_built(monkeypatch, [_card(0, 7000)], model_loaded=True)
    assert built[0]["n_gpu_layers"] == 0 and built[0]["op_offload"] is False


def test_a_gpu_that_will_not_take_the_embedder_leaves_it_in_ram(monkeypatch):
    built = _embedder_built(monkeypatch, [_card(0, 7000)], gpu_refuses=True)
    assert [b["n_gpu_layers"] for b in built] == [-1, 0] and built[-1]["op_offload"] is False


def test_the_model_loader_gives_the_embedder_its_place_before_planning(monkeypatch, tmp_path):
    from eli.cognition import gguf_inference
    from eli.core import load_plan
    import eli.memory.vector_store as vs_mod
    order = []
    model = tmp_path / "m.gguf"
    model.write_bytes(b"GGUF")
    monkeypatch.setattr(vs_mod, "get_vector_store", lambda: type("S", (), {"ready": lambda self: order.append("embedder")})())

    class _Planned(Exception):
        pass

    def _plan(*a, **k):
        order.append("plan")
        raise _Planned()
    monkeypatch.setattr(load_plan, "plan", _plan)
    monkeypatch.setattr(load_plan, "Request", lambda *a, **k: None, raising=False)
    try:
        gguf_inference._load_model_now(type("R", (), {"model_path": str(model)})())
    except Exception:
        pass
    assert order[:1] == ["embedder"], order


def test_search_returns_only_the_searching_user_s_entries(monkeypatch):
    """The vector index carried no user: the orchestrator, the context synthesiser and HyDE read
    another API member's memories straight from its hits."""
    faiss = pytest.importorskip("faiss")
    import numpy as np
    from eli.kernel.request_context import user_id_var
    from eli.memory import policy
    from eli.memory.vector_store import EMBED_DIM
    monkeypatch.setattr(policy, "rbac_members", lambda: frozenset({"member-7"}))
    vs = _bare_store()
    vs._tombstone_ids = set()
    vs._entry_cap = 0
    vs._index = faiss.IndexFlatL2(EMBED_DIM)
    vs._save_async = lambda: None
    vs._embed = lambda text, role="query": np.ones((1, EMBED_DIM), dtype="float32")
    assert vs.add("the owner's bike lock code", metadata={"memory_id": 1})
    token = user_id_var.set("member-7")
    try:
        assert vs.add("a member's bike lock code", metadata={"memory_id": 2})
        assert [h["memory_id"] for h in vs.search("bike lock", top_k=5, min_ratio=0)] == [2]
        assert [e["memory_id"] for e in vs._keyword_fallback("bike lock", 5, "member-7")] == [2]
    finally:
        user_id_var.reset(token)
    assert [h["memory_id"] for h in vs.search("bike lock", top_k=5, min_ratio=0)] == [1]
    vs._meta.append({"text": "an entry from before entries had users", "memory_id": 3})
    vs._index.add(np.ones((1, EMBED_DIM), dtype="float32"))
    assert sorted(h["memory_id"] for h in vs.search("bike lock", top_k=5, min_ratio=0)) == [1, 3]


def test_the_model_lock_is_always_taken_before_the_embedders_own(monkeypatch):
    """embed_text and close took the embedder's lock first and the model lock second, while the
    loader asked for the embedder holding the model lock: two threads could each hold one and wait
    for the other. One order everywhere: the model lock, then the embedder's."""
    import contextlib
    import eli.memory.vector_store as V
    order = []

    @contextlib.contextmanager
    def _model_lock(*, foreground):
        order.append("model")
        yield

    class _EmbedLock:
        def __enter__(self):
            order.append("embedder")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(V, "hold_llama_lock", _model_lock)
    vs = _bare_store()
    vs._embed_lock = _EmbedLock()
    vs._embedder = type("E", (), {"embed": lambda self, t: [1.0], "_llm": None})()
    vs._init_embedder = lambda: None
    for call in (lambda: vs.embed_text("x"), vs.ready, vs.close):
        order.clear()
        call()
        assert order == ["model", "embedder"], order


@pytest.mark.parametrize("own_models", ["installed", "named"])
def test_the_embedder_is_found_where_it_is_downloaded(tmp_path, monkeypatch, own_models):
    """The download puts the embedder in models_dir()/embeddings. The store looked in <project
    root>/models and beside ELI_MODELS_DIR's parent only, so for an installed ELI (models in its data
    folder) or a models folder of the user's own naming it never found it: recall on keywords alone."""
    import eli.core.paths as P
    import eli.memory.vector_store as vs
    from eli.core import model_download
    monkeypatch.delenv("ELI_EMBED_MODEL_PATH", raising=False)
    monkeypatch.setattr(vs, "_project_root", lambda: tmp_path / "site-packages")
    if own_models == "installed":
        monkeypatch.delenv("ELI_MODELS_DIR", raising=False)
        monkeypatch.setattr(P, "_is_dev_mode", lambda: False)
        monkeypatch.setattr(P, "data_dir", lambda: tmp_path / "data")
    else:
        monkeypatch.setenv("ELI_MODELS_DIR", str(tmp_path / "llm"))
    entry = model_download.get_aux("embedder")
    downloaded = P.models_dir() / entry["subdir"] / entry["filename"]
    downloaded.parent.mkdir(parents=True)
    downloaded.write_bytes(b"GGUF")
    assert resolve_embedder_path() == str(downloaded.resolve())
