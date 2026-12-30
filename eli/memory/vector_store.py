from __future__ import annotations
import os, sys, threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from eli.core.paths import models_dir, project_root as _project_root


from eli.utils.log import get_logger
log = get_logger(__name__)

_EMBEDDER_REL = ('models', 'embeddings', 'nomic-embed-text-v1.5.Q4_K_M.gguf')


def resolve_embedder_path() -> str:
    """Where the vector-store embedder GGUF actually is, honouring overrides and frozen builds.

    Single source of truth for both loading it (_init_embedder) and reserving RAM for it
    before it loads (embedder_footprint_gib) — two call sites disagreeing on the path would
    make the reservation silently measure the wrong file.
    """
    env_embed = os.getenv('ELI_EMBED_MODEL_PATH', '').strip()
    if env_embed:
        return str(Path(env_embed).expanduser().resolve())
    try:
        from eli.core.runtime_settings import load_settings
        chosen = str((load_settings() or {}).get('embedder_model_path') or '').strip()
    except Exception:
        chosen = ''
        log.debug('[VECTOR_STORE] settings unread for the embedder', exc_info=True)
    if chosen and Path(chosen).expanduser().is_file():
        return str(Path(chosen).expanduser().resolve())
    own = models_dir().joinpath(*_EMBEDDER_REL[1:])
    candidates = [own, _project_root().joinpath(*_EMBEDDER_REL)]
    _meipass = getattr(sys, '_MEIPASS', '')
    if _meipass:
        candidates.append(Path(_meipass).joinpath(*_EMBEDDER_REL))
    if getattr(sys, 'frozen', False):
        candidates.append(Path(sys.executable).resolve().parent.joinpath(*_EMBEDDER_REL))
    for _cand in candidates:
        if _cand.exists():
            return str(_cand.resolve())
    return str(own.resolve())


def embedder_footprint_gib() -> float:
    """On-disk size of the vector-store embedder, as a RAM-reservation proxy.

    Like whisper, this loads once at startup (n_gpu_layers=0, always CPU/RAM) and stays
    resident all session. Reserved explicitly so a hardware-capacity check that runs
    before the embedder exists yet (the startup dialog's tuning pass) doesn't overcommit
    the RAM it's about to take.
    """
    try:
        from eli.core.mem_units import file_size_gib
        path = resolve_embedder_path()
        if path and os.path.exists(path):
            return file_size_gib(path)
    except Exception:
        pass
    return 0.0

from eli.runtime.native_locks import FAISS_IO_LOCK, LLAMA_CPP_NATIVE_LOCK, hold_llama_lock

try:
    import numpy as np
    import faiss
    FAISS_AVAILABLE = faiss.__class__.__name__ == "module"
except ImportError:
    FAISS_AVAILABLE = False

SAVE_EVERY   = 50
EMBED_DIM    = 768
_TASK_PREFIXES = {"nomic-bert": ("search_query: ", "search_document: "),
                  "nomic-bert-moe": ("search_query: ", "search_document: ")}
INDEX_RAM_SHARE = 0.01
PRUNE_HEADROOM = 0.10
def entry_cap(meta: Optional[List[Dict[str, Any]]] = None, dim: int = EMBED_DIM) -> int:
    """How many entries the index may hold on this machine: INDEX_RAM_SHARE of its RAM over what
    one entry takes (its vector and its text as the index's own entries measure it). 0 when the
    RAM cannot be read: then nothing is pruned, rather than a cap made up."""
    try:
        from eli.core.hardware_profile import system_ram_gib
        total_gib = float(system_ram_gib()[0] or 0.0)
    except Exception:
        total_gib = 0.0
    if total_gib <= 0:
        return 0
    texts = [len(str(e.get("text") or "").encode("utf-8")) for e in (meta or [])[-1000:]]
    per_entry = int(dim) * 4 + (sum(texts) / len(texts) if texts else 0.0)
    return max(1, int(total_gib * (1 << 30) * INDEX_RAM_SHARE / per_entry))

_store: Optional["VectorStore"] = None
_store_lock = threading.Lock()


def reset_vector_store(discard: bool = False) -> None:
    """Discard the singleton so the next call to get_vector_store() returns a fresh instance. With
    discard (a memory reset), the old instance never writes its index to disk again: a save it had
    pending, or the flush at shutdown, put the wiped index back."""
    global _store
    with _store_lock:
        old, _store = _store, None
    if old is not None:
        if discard:
            old._discarded = True
        try:
            old.close()
        except Exception:  # noqa: BLE001 - the instance is dropped whatever its embedder does
            log.debug("old vector store not closed", exc_info=True)


def embedder_in_ram(Llama) -> Dict[str, Any]:
    """Every part of the embedder in RAM, where its room is reserved (embedder_footprint_gib). With
    every layer on the processor, llama.cpp still put its working buffers on the GPU: 54 MB measured on
    a CUDA build, taken after the language model's plan had left the card that little, and the next
    reply aborted. A runtime without these switches does not take them."""
    import inspect
    known = inspect.signature(Llama.__init__).parameters
    return {"n_gpu_layers": 0, **{k: False for k in ("offload_kqv", "op_offload") if k in known}}


def embedder_placement(Llama) -> Dict[str, Any]:
    """Where the embedder runs. On a GPU it embeds a memory in about 4 ms against over a second in RAM
    while the processor is busy, for about 130 MB of the card. It goes on the GPU with the most room
    when it takes its place before the language model is planned (the model loader sees to that), so
    the plan sees what it holds: discrete cards and shared-memory GPUs alike. In RAM with no GPU, or
    once the language model is loaded: its plan left the cards only what its replies need."""
    from eli.cognition import gguf_inference
    from eli.core import card_check
    from eli.core.load_plan import devices
    card_check.ensure()
    cards = [] if gguf_inference.is_loaded() else [d for d in devices() if d.right]
    if not cards:
        return embedder_in_ram(Llama)
    best = max(cards, key=lambda d: d.free_mb)
    return {"n_gpu_layers": -1, "main_gpu": best.index, "split_mode": 0}


def get_vector_store() -> Optional["VectorStore"]:
    global _store
    if _store is not None:
        return _store
    if not FAISS_AVAILABLE:
        log.debug("[VECTOR_STORE] faiss not installed — vector search disabled")
        return None
    with _store_lock:
        if _store is None:
            try:
                _store = VectorStore()
            except Exception as e:
                log.debug(f"[VECTOR_STORE] Init failed: {e}")
                return None
    return _store




SIM_RELATIVE_FLOOR = 0.94
SIM_MIN_KEEP = 3


def _vector_width(llm: Any) -> int:
    """How many numbers the model gives for a text: some give more than their inner width (EmbeddingGemma 2: 768 of
    512). ValueError for a model that scores texts instead of placing them."""
    import llama_cpp
    width = int(llm.n_embd())
    gives = getattr(llama_cpp, "llama_model_n_embd_out", None)
    out = int(gives(llm._model.model)) if gives else width
    if out < width or llm.pooling_type() == llama_cpp.LLAMA_POOLING_TYPE_RANK:
        raise ValueError("scores a text and gives no vector for it")
    return out


def unrelated_level(embed: Any) -> Optional[tuple]:
    """(mean, spread) of the cosine an embedder gives a question and a passage that have nothing to do with each
    other: what ELI's abilities are asked with, against what they do in every other category of its catalogue. Each
    embedder has its own (0.47 and 0.59 for two of them), so "close" is said in spreads above it, never as a cosine."""
    from eli.tools.registry.capabilities_doc import _C
    from eli.runtime.research_corpus import _chunk
    kinds: Dict[str, tuple] = {}
    for kind, what, asked in _C.values():
        does, said = kinds.setdefault(kind, ([], []))
        does.append(what)
        said.extend(a.strip("“”\"' ") for a in asked)
    passages = [(k, p) for k, (does, _) in kinds.items() for p in _chunk(" ".join(does), 900, 0)[:3]]
    questions = [(k, said[i * len(said) // 3]) for k, (_, said) in kinds.items() if said for i in range(3)]
    made = [[(k, embed(text, role=role)) for k, text in texts] for texts, role in ((questions, "query"), (passages, "document"))]
    if any(v is None for side in made for _, v in side):
        return None
    unit = [[(k, np.asarray(v, dtype="float32") / (np.linalg.norm(v) or 1.0)) for k, v in side] for side in made]
    apart = [float(q @ p) for kq, q in unit[0] for kp, p in unit[1] if kq != kp]
    return (float(np.mean(apart)), float(np.std(apart))) if apart else None


def _in_parts(llm: Any, before: str, text: str) -> List[str]:
    """A text in parts the embedder reads whole: past its batch it read only the beginning."""
    tokens = llm.tokenize(text.encode("utf-8"), add_bos=False)
    room = llm.n_batch - len(llm.tokenize(before.encode("utf-8")))
    if len(tokens) <= room:
        return [text]
    return [llm.detokenize(tokens[i:i + room]).decode("utf-8", "ignore") for i in range(0, len(tokens), room)]


def _entry_id(entry: Dict[str, Any]) -> Any:
    """The memory row an index entry belongs to. add() stores it as memory_id and the rebuild
    stored it as id; tombstones only ever read id, so 483 deleted memories kept being found."""
    return entry.get("memory_id", entry.get("id"))


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _embeddable_sql(con: Any) -> str:
    """Rows the storage policy embeds (not ELI's telemetry), as a WHERE fragment. The rebuild
    used to embed every row, so the index filled with "Top topics: ..." bookkeeping."""
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(memories)")}
    except Exception:
        return ""
    return " AND COALESCE(origin, '') != 'telemetry'" if "origin" in cols else ""


def _trim_weak_tail(results, min_ratio=None):
    """Drop candidates far below the best hit for this query.

    Keeps at least SIM_MIN_KEEP so a thin-but-valid result set is never starved —
    recall now fuses these with FTS5 by rank, and an empty vector side would hand
    the whole answer to keyword matching.
    """
    if not results:
        return results
    ratio = SIM_RELATIVE_FLOOR if min_ratio is None else float(min_ratio)
    if ratio <= 0:
        return results
    try:
        best = max(float(r.get("score") or 0.0) for r in results)
    except (TypeError, ValueError):
        return results
    if best <= 0:
        return results
    floor = best * ratio
    kept = [r for r in results if float(r.get("score") or 0.0) >= floor]
    if len(kept) < SIM_MIN_KEEP:
        kept = sorted(results, key=lambda r: float(r.get("score") or 0.0),
                      reverse=True)[:SIM_MIN_KEEP]
    return kept


class VectorStore:
    @property
    def ntotal(self) -> int:
        return int(getattr(getattr(self, "_index", None), "ntotal", 0) or 0)

    @property
    def index_path(self) -> str:
        return self._index_path

    @property
    def meta_path(self) -> str:
        return self._meta_path

    @property
    def meta_count(self) -> int:
        return len(self._meta)

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._embed_lock = threading.RLock()
        self._embedder: Any = None
        self._closed = False
        self._embedder_error: Optional[str] = None
        self._index: Any = None
        self._meta: List[Dict[str, Any]] = []
        self._adds_since_save = 0
        self._save_generation = 0
        self._needs_rebuild = False
        self._dim = EMBED_DIM
        self._prefixes = ("", "")
        self._rebuilding = 0
        self._added_during: List[tuple] = []
        self._waiting: List[tuple] = []
        self._unrelated: Optional[tuple] = None
        self.same_embedder = True
        self._tombstone_ids: set[int] = set()
        self._index_path, self._meta_path = _get_index_paths()
        self._load()
        self._load_tombstones()
        self._init_embedder()
        self._check_embedder_identity()
        if self._embedder is not None:
            threading.Thread(target=self._at_start, daemon=True, name="eli-vs-rebuild").start()

    def _new_index(self):
        return faiss.IndexFlatL2(int(getattr(self, "_dim", EMBED_DIM) or EMBED_DIM))

    def _identity(self) -> Dict[str, Any]:
        """Which embedder made the vectors: its file, size, width and task prefixes."""
        path = resolve_embedder_path()
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        return {"model": os.path.basename(path), "size": int(size), "dim": int(getattr(self, "_dim", EMBED_DIM)),
                "prefixes": list(getattr(self, "_prefixes", ("", "")))}

    def made_by(self) -> str:
        """The embedder whose vectors these are, for what else keeps vectors of it; "" with none loaded."""
        import json as _json
        return _json.dumps(self._identity(), sort_keys=True) if self._embedder is not None else ""

    def unrelated(self) -> Optional[tuple]:
        """unrelated_level() of this embedder, measured once, off the user's turn, and kept beside the index. None
        until then."""
        from eli.kernel.request_context import in_user_turn
        if self._unrelated is None and self._embedder is not None and not in_user_turn():
            self._unrelated = unrelated_level(self.embed_text)
            if self._unrelated and self._meta:
                self.flush()
        return self._unrelated

    def _at_start(self) -> None:
        self._auto_rebuild()
        self.unrelated()

    def _identity_path(self) -> str:
        return self._index_path + ".embedder.json"

    def _check_embedder_identity(self) -> None:
        """An index made by another embedder (another file, width or prefixes, or one from before the
        embedder was recorded, whose stored memories were embedded as questions) is rebuilt from the
        database. Another model's vectors cannot be compared with this one's, so they are dropped at once
        and words find memories meanwhile; the same model's are searched until the rebuilt index takes
        their place."""
        if self._embedder is None:
            return
        import json as _json
        try:
            with open(self._identity_path(), "r", encoding="utf-8") as f:
                saved = _json.load(f)
        except (OSError, ValueError):
            saved = None
        saved = saved if isinstance(saved, dict) else {}
        level = saved.pop("unrelated", None)
        self.same_embedder = saved == self._identity()
        if self.same_embedder and level:
            self._unrelated = (float(level[0]), float(level[1]))
        index_dim = int(getattr(self._index, "d", self._dim) or self._dim)
        if index_dim != int(self._dim) or saved.get("model", self._identity()["model"]) != self._identity()["model"]:
            if int(getattr(self._index, "ntotal", 0) or 0):
                log.warning("[VECTOR_STORE] the saved index (%s, %d-wide vectors) was made by another embedder than %s (%d-wide): "
                            "rebuilt from the memory database", saved.get("model") or "not recorded", index_dim,
                            self._identity()["model"], self._dim)
            with self._lock:
                self._index, self._meta = self._new_index(), []
            self._needs_rebuild = True
        elif int(getattr(self._index, "ntotal", 0) or 0) and not self.same_embedder:
            log.debug("[VECTOR_STORE] the index was made by another embedder or prefixes (%s): rebuilt", saved)
            self._needs_rebuild = True

    def add(self, text: str, metadata: Optional[Dict[str, Any]] = None) -> bool:
        """Index `text` as a stored passage. Its entry carries whose it is (user_id:
        eli/memory/policy.owner_key, the turn's user when the metadata does not say), so search only
        ever returns a user's own. On the user's turn with the model busy it is indexed once the model is
        free: "resume" sent while a reply was being written was read 27 s later, when this had its vector."""
        meta = dict(metadata or {})
        if "user_id" not in meta:
            from eli.memory.policy import owner_key
            meta["user_id"] = owner_key()
        from eli.kernel.request_context import in_user_turn
        if getattr(self, "_embedder", None) is not None and in_user_turn() and LLAMA_CPP_NATIVE_LOCK.held_elsewhere():
            with self._lock:
                waiting = getattr(self, "_waiting", None)
                if waiting is None:
                    waiting = self._waiting = []
                waiting.append((text, meta))
                if len(waiting) == 1:
                    threading.Thread(target=self.index_waiting, daemon=True, name="eli-vs-waiting").start()
            return True
        return self._index_now(text, meta)

    def index_waiting(self) -> None:
        """What came in while the model was busy, indexed in the order it came."""
        while True:
            with self._lock:
                if not getattr(self, "_waiting", None):
                    return
                text, meta = self._waiting[0]
            try:
                self._index_now(text, meta)
            finally:
                with self._lock:
                    if self._waiting and self._waiting[0] == (text, meta):
                        self._waiting.pop(0)

    def _index_now(self, text: str, meta: Dict[str, Any]) -> bool:
        vec = self._embed(text, role="document")
        if vec is None:
            return False
        with self._lock:
            self._index.add(vec)
            self._meta.append({"text": text, **meta})
            if getattr(self, "_rebuilding", 0):
                self._added_during.append((vec, {"text": text, **meta}))
            self._adds_since_save += 1
            cap = self._cap()
            if cap and len(self._meta) > cap:
                self._prune(cap)
            if self._adds_since_save >= SAVE_EVERY:
                self._save_async()
        return True

    def _cap(self) -> int:
        """entry_cap() for this store, measured once: the machine's RAM does not change under it."""
        cap = getattr(self, "_entry_cap", None)
        if cap is None:
            with self._lock:
                cap = self._entry_cap = entry_cap(self._meta, getattr(self, "_dim", EMBED_DIM))
        return cap

    def search(self, query: str, top_k: int = 5, limit: int | None = None,
               k: int | None = None, min_ratio: float | None = None,
               user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """The entries nearest `query` among the user's own (user_id None: the turn's user). Entries
        from before they carried a user are the owner's. Every caller that reads hit texts straight
        (the orchestrator, the context synthesiser, HyDE) gets only that user's memories."""
        from eli.memory.policy import owner_key
        who = owner_key(user_id)
        vec = self._embed(query)
        if limit is not None:
            top_k = int(limit)
        if k is not None:
            top_k = int(k)
        if vec is None:
            return self._keyword_fallback(query, top_k, who)
        with self._lock:
            if self._index.ntotal == 0:
                return []
            mine = sum(1 for e in self._meta if str(e.get("user_id") or "") == who)
            if not mine:
                return []
            k = min(self._index.ntotal, max(top_k, -(-top_k * len(self._meta) // mine)))
            distances, indices = self._index.search(vec, k)
            matched = [(dist, dict(self._meta[idx])) for dist, idx in zip(distances[0], indices[0])
                       if 0 <= idx < len(self._meta)]
        results = []
        for dist, entry in matched:
            if str(entry.get("user_id") or "") != who:
                continue
            _mid = _entry_id(entry)
            if _mid is not None:
                try:
                    if int(_mid) in self._tombstone_ids:
                        continue
                except (TypeError, ValueError):
                    log.debug("suppressed exception", exc_info=True)
            score = float(1.0 / (1.0 + dist))
            entry["score"] = score
            results.append(entry)
            if len(results) >= top_k:
                break
        return _trim_weak_tail(results, min_ratio=min_ratio)

    def mark_memory_deleted(self, memory_id: int) -> bool:
        """Tombstone a memory id so search skips stale vectors without full rebuild."""
        try:
            mid = int(memory_id)
        except (TypeError, ValueError):
            return False
        with self._lock:
            self._tombstone_ids.add(mid)
            self._persist_tombstones()
        return True

    def mark_memories_deleted(self, memory_ids) -> int:
        count = 0
        for mid in memory_ids or []:
            if self.mark_memory_deleted(mid):
                count += 1
        return count

    def _tombstone_path(self) -> str:
        return self._meta_path[:-5] + ".tombstones.json" if self._meta_path.endswith(".json") else self._meta_path + ".tombstones.json"

    def _load_tombstones(self) -> None:
        import json as _json
        path = self._tombstone_path()
        try:
            if os.path.exists(path):
                data = _json.loads(open(path, "r", encoding="utf-8").read())
                if isinstance(data, list):
                    self._tombstone_ids = {int(x) for x in data}
        except Exception:
            self._tombstone_ids = set()

    def _persist_tombstones(self) -> None:
        import json as _json
        path = self._tombstone_path()
        try:
            with open(path, "w", encoding="utf-8") as f:
                _json.dump(sorted(self._tombstone_ids), f)
        except Exception as e:
            log.debug(f"[VECTOR_STORE] tombstone persist failed: {e}")

    def _drop_spent_tombstones(self) -> None:
        """Forget the tombstones of entries the index no longer holds, after a prune or a rebuild: they hide nothing,
        and kept they grew by every deleted memory for good. Call with the store lock held."""
        held = {_as_int(_entry_id(e)) for e in self._meta}
        if self._tombstone_ids - held:
            self._tombstone_ids &= held
            self._persist_tombstones()

    def _get_embedder(self):
        if self._embedder is None and not self._closed:
            self._init_embedder()
        return self._embedder

    def ready(self) -> bool:
        """Load the embedder now if it is not: the model loader asks before the language model is
        planned, so the embedder's place is taken first. The model lock is taken before the
        embedder's own, as everywhere (one lock order: a thread holding the model lock that asked
        for the embedder's waited on one holding the embedder's that waited for the model)."""
        with hold_llama_lock(foreground=False), self._embed_lock:
            return self._get_embedder() is not None

    def close(self) -> None:
        """Free the embedding model for good. Engine shutdown used to close the model underneath the
        store and leave it in place: the next embed (a late memory, a search, the document indexer)
        read freed native memory and the process died with a segmentation fault. Keyword search
        still works without it."""
        self.index_waiting()
        with hold_llama_lock(foreground=False), self._embed_lock:
            embedder, self._embedder, self._closed = self._embedder, None, True
            close = getattr(getattr(embedder, "_llm", None), "close", None)
            if callable(close):
                close()

    def _init_embedder(self) -> None:
        try:
            from llama_cpp import Llama
            _model_path = resolve_embedder_path()
            if not _model_path or not os.path.exists(_model_path):
                raise FileNotFoundError('Embed model not found: ' + str(_model_path))
            try:
                from eli.core.gguf_sizes import model_facts
                _embed_ctx = int(getattr(model_facts(_model_path), "trained_ctx", 0) or 0)
            except Exception:
                _embed_ctx = 0
            try:
                from eli.core.hardware_profile import recommend_cpu_threads
                _embed_threads = int(recommend_cpu_threads())
            except Exception:
                _embed_threads = max(1, (os.cpu_count() or 1) - 1)
            import inspect
            _batch = getattr(inspect.signature(Llama.__init__).parameters.get("n_batch"), "default", 512)
            _common = dict(model_path=_model_path, embedding=True, n_batch=_batch,
                           n_ctx=min(_embed_ctx, _batch) if _embed_ctx else _batch,
                           verbose=False, n_threads=_embed_threads, n_threads_batch=_embed_threads)
            _where = embedder_placement(Llama)
            try:
                _llm = Llama(**_common, **_where)
            except (ValueError, RuntimeError) as _on_gpu:
                if not _where.get("n_gpu_layers"):
                    raise
                log.warning("[VECTOR_STORE] the embedder did not load on the GPU (%s); in RAM", _on_gpu)
                _where = embedder_in_ram(Llama)
                _llm = Llama(**_common, **_where)
            try:
                _llm.n_embd = lambda width=_vector_width(_llm): width
            except ValueError as _no_vector:
                _llm.close()
                raise ValueError(f"{os.path.basename(_model_path)} {_no_vector}: it is not an embedding model") from None
            _meta = dict(getattr(_llm, "metadata", None) or {})
            _arch = str(_meta.get("general.architecture") or "")
            try:
                from eli.core.model_download import embedder_prompts
                _prefixes = embedder_prompts(_model_path) or _TASK_PREFIXES.get(_arch, ("", ""))
            except Exception:
                _prefixes = _TASK_PREFIXES.get(_arch, ("", ""))

            class _EmbedShim:
                def __init__(self, llm): self._llm = llm
                def _get_llm(self): return self._llm
                def get_llm(self): return self._llm
                def embed(self, text, role="query"):
                    pfx = '' if text.startswith(tuple(p for p in _prefixes if p) + (
                        'search_query:', 'search_document:', 'classification:', 'clustering:')) \
                        else _prefixes[1 if role == "document" else 0]
                    from eli.utils.native_io import quiet_native_stderr
                    with quiet_native_stderr():
                        found = [self._one(pfx + part) for part in _in_parts(self._llm, pfx, text)]
                    return found[0].tolist() if len(found) == 1 else np.mean([v / (np.linalg.norm(v) or 1.0) for v in found], axis=0).tolist()

                def _one(self, text):
                    """A text's vector; the mean of its words' where the model gives one for each."""
                    vec = np.asarray(self._llm.create_embedding(text)['data'][0]['embedding'], dtype="float32")
                    return vec.mean(axis=0) if vec.ndim == 2 else vec
            self._embedder = _EmbedShim(_llm)
            self._prefixes = _prefixes
            try:
                self._dim = int(_llm.n_embd())
            except Exception:  # noqa: BLE001 - an embedder that cannot say its width keeps the default
                log.debug("embedder width not read", exc_info=True)
            _on = ("on GPU %d" % _where.get("main_gpu", 0)) if _where.get("n_gpu_layers") else "in RAM"
            log.debug('[VECTOR_STORE] Embedder ready (%s, %s)', os.path.basename(_model_path), _on)
        except Exception as e:
            self._embedder_error = str(e)
            log.debug('[VECTOR_STORE] Embedder unavailable, keyword fallback: ' + str(e))

    def _db_entries(self) -> Optional[List[Dict[str, Any]]]:
        """The memories the index should hold: the rows the storage policy embeds, with their ids.
        None when the database cannot be read."""
        import sqlite3 as _sq
        from eli.core.paths import user_db_path
        db_path = str(user_db_path())
        try:
            con = _sq.connect(db_path)
            try:
                whose = ("COALESCE(user_id, '')" if "user_id" in {r[1] for r in con.execute("PRAGMA table_info(memories)")}
                         else "''")
                raw = con.execute(
                    "SELECT COALESCE(text, content, ''), COALESCE(source,'user'), "
                    f"COALESCE(tags,''), COALESCE(kind,'memory'), id, {whose} "
                    "FROM memories "
                    "WHERE length(COALESCE(text, content, '')) > 10" + _embeddable_sql(con) + " "
                    "ORDER BY id"
                ).fetchall()
            finally:
                con.close()
        except Exception as e:
            log.debug(f"[VECTOR_STORE] memory database read failed: {e}")
            return None
        return [{"text": row[0].strip(), "source": row[1], "tags": row[2], "kind": row[3],
                 "memory_id": row[4], "id": row[4], "user_id": row[5]} for row in raw if row[0].strip()]

    def _auto_rebuild(self) -> None:
        """At startup: rebuild an empty or unreadable index from the database, or add the memories a
        saved index is missing."""
        entries = self._db_entries()
        if not entries:
            return
        with self._lock:
            have = {_entry_id(m) for m in self._meta}
        if not self._needs_rebuild and None not in have:
            missing = [e for e in entries if e["memory_id"] not in have]
            for e in missing:
                self.add(e["text"], {k: v for k, v in e.items() if k != "text"})
            self.flush(pending_only=True)
            if missing:
                log.debug(f"[VECTOR_STORE] added {len(missing)} memories the saved index was missing")
            return
        log.debug(f"[VECTOR_STORE] Auto-rebuilding index from {len(entries)} memories…")
        self.rebuild_full(entries)
        log.debug(f"[VECTOR_STORE] Auto-rebuild complete: {self.ntotal} vectors")

    def rebuild_from_db(self) -> Dict[str, Any]:
        """Re-embed every memory the storage policy indexes (the upgrade step and the settings button).
        A second rebuild in memory.py emptied the live index before embedding, ignored the policy, and
        wrote the first database rows as the metadata whenever the counts differed, pairing vectors
        with the wrong texts."""
        entries = self._db_entries()
        if entries is None:
            return {"ok": False, "indexed": 0, "source_count": 0, "error": "the memory database could not be read"}
        if self._get_embedder() is None:
            return {"ok": False, "indexed": 0, "source_count": len(entries),
                    "error": getattr(self, "_embedder_error", "") or "no embedding model"}
        done = self.rebuild_full(entries)
        result = {"ok": done, "indexed": self.ntotal if done else 0, "source_count": len(entries),
                  "faiss_index_path": self._index_path}
        if not done:
            result["error"] = "stopped before it finished; the saved index is kept"
        return result

    def embed_text(self, text: str, role: str = "query") -> Optional[List[float]]:
        """The embedding model's vector for `text`, or None. Every embed goes through here:
        serialised (llama-cpp embedding models are not thread-safe and concurrent calls corrupt
        their state) and never after close(). During the user's turn the wait makes a background
        generation holding the lock yield."""
        if self._embedder is None:
            return None
        from eli.kernel.request_context import in_user_turn
        with hold_llama_lock(foreground=in_user_turn()), self._embed_lock:
            if self._embedder is None:
                return None
            try:
                try:
                    return self._embedder.embed(text, role=role)
                except TypeError:
                    return self._embedder.embed(text)
            except Exception as e:
                log.debug(f"[VECTOR_STORE] embed failed: {e}")
                return None

    def _embed(self, text: str, role: str = "query") -> Optional[Any]:
        vec = self.embed_text(text, role=role)
        if vec is None:
            return None
        arr = np.array(vec, dtype="float32").reshape(1, -1)
        faiss.normalize_L2(arr)
        return arr

    def _keyword_fallback(self, query: str, top_k: int, who: str = "") -> List[Dict[str, Any]]:
        terms = query.lower().split()
        scored = []
        with self._lock:
            entries = [e for e in self._meta if str(e.get("user_id") or "") == who]
        for entry in entries:
            text = (entry.get("text") or "").lower()
            hit_count = sum(1 for t in terms if t in text)
            if hit_count:
                scored.append((hit_count, entry))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {**e, "score": hits / max(len(terms), 1)}
            for hits, e in scored[:top_k]
        ]

    def _load(self) -> None:
        _meta_exists = os.path.exists(self._meta_path) or os.path.exists(_legacy_meta_path(self._meta_path))
        if os.path.exists(self._index_path) and _meta_exists:
            try:
                self._index = faiss.read_index(self._index_path)
                self._meta, _migrated = _load_meta(self._meta_path)
                if _migrated:
                    try:
                        _dump_meta(self._meta_path, self._meta)
                    except Exception as _mig_e:
                        log.debug(f"[VECTOR_STORE] meta migration save failed: {_mig_e}")
                loaded = self._index.ntotal
                log.debug(f"[VECTOR_STORE] Loaded {loaded} vectors")
                if loaded != len(self._meta):
                    log.warning("[VECTOR_STORE] the saved index (%d) and its metadata (%d) differ: rebuilt "
                                "from the memory database", loaded, len(self._meta))
                    self._index, self._meta = self._new_index(), []
                    self._needs_rebuild = True
                elif loaded == 0:
                    self._needs_rebuild = True
                return
            except Exception as e:
                log.debug(f"[VECTOR_STORE] Load failed, starting fresh: {e}")
        self._index = self._new_index()
        self._meta = []
        self._needs_rebuild = True

    def _write_files(self, index, meta) -> None:
        """Both files written whole to a temporary name and moved into place, so an interrupted save
        never leaves a truncated index or metadata; the embedder that made them recorded beside them."""
        import json as _json
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix=os.path.basename(self._index_path) + ".", suffix=".tmp",
                                   dir=os.path.dirname(self._index_path) or ".")
        os.close(fd)
        try:
            faiss.write_index(index, tmp)
            os.replace(tmp, self._index_path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                log.debug("the index's scratch file was not removed", exc_info=True)
            raise
        _dump_meta(self._meta_path, meta)
        if getattr(self, "_embedder", None) is not None:
            from eli.core.secure_io import secure_write_text
            kept = {"unrelated": self._unrelated} if getattr(self, "_unrelated", None) else {}
            secure_write_text(self._identity_path(), _json.dumps({**self._identity(), **kept}), mode=0o644)

    def _save_async(self) -> None:
        if getattr(self, "_discarded", False):
            return
        with self._lock, FAISS_IO_LOCK:
            self._save_generation += 1
            generation = self._save_generation
            idx_snapshot = faiss.clone_index(self._index)
            meta_snapshot = list(self._meta)
            self._adds_since_save = 0
        def _write():
            try:
                with FAISS_IO_LOCK:
                    with self._lock:
                        if generation != self._save_generation or getattr(self, "_discarded", False):
                            return
                    self._write_files(idx_snapshot, meta_snapshot)
            except Exception as e:
                log.debug(f"[VECTOR_STORE] Background save failed: {e}")
        threading.Thread(target=_write, daemon=True, name="eli-vs-save").start()

    def _prune(self, cap: int) -> bool:
        """Take the index PRUNE_HEADROOM under `cap`: deleted memories go first, then the oldest.

        Kept vectors are copied out under the store lock, never re-embedded, each with its own
        metadata row. Returns whether it pruned.
        """
        with self._lock:
            total = len(self._meta)
            if total <= cap:
                return False
            if int(self._index.ntotal) != total:
                log.warning("[VECTOR_STORE] index (%d) and metadata (%d) differ; not pruned, a rebuild "
                            "from the database realigns them", self._index.ntotal, total)
                return False
            target = max(1, int(cap * (1.0 - PRUNE_HEADROOM)))
            dead = getattr(self, "_tombstone_ids", set())
            live = [i for i, e in enumerate(self._meta) if _entry_id(e) is None or _as_int(_entry_id(e)) not in dead]
            keep = live[-target:]
            if not self._keep_positions(keep):
                return False
            self._adds_since_save = SAVE_EVERY
        log.debug("[VECTOR_STORE] pruned %d entries to %d (cap %d)", total, len(keep), cap)
        return True

    def _keep_positions(self, keep: List[int]) -> bool:
        """Swap in an index of only these positions (ascending), each vector copied out of the
        index with its own metadata row, nothing embedded again. Call with the store lock held."""
        total = len(self._meta)
        try:
            if keep and keep[-1] - keep[0] + 1 == len(keep):
                vectors = self._index.reconstruct_n(keep[0], len(keep))
            else:
                vectors = self._index.reconstruct_n(0, total)[keep] if keep else None
        except Exception as e:
            log.warning("[VECTOR_STORE] the index cannot give its vectors back (%s); left as it is", e)
            return False
        new_index = self._new_index()
        if keep:
            new_index.add(np.ascontiguousarray(vectors, dtype="float32"))
        self._index = new_index
        self._meta = [self._meta[i] for i in keep]
        self._drop_spent_tombstones()
        return True

    def remove_memories(self, memory_ids) -> int:
        """Take these memories' entries out of the index and out of the saved metadata now. A
        tombstone only hides an entry from search: its text stayed in meta.json until a full
        rebuild, so a forgotten memory was still on disk. Returns how many entries went (0 when the
        index and its metadata are out of step: the tombstones still hide them)."""
        ids = {i for i in (_as_int(x) for x in (memory_ids or ())) if i is not None}
        if not ids:
            return 0
        with self._lock:
            keep = [i for i, e in enumerate(self._meta) if _as_int(_entry_id(e)) not in ids]
            gone = len(self._meta) - len(keep)
            if not gone or int(self._index.ntotal) != len(self._meta) or not self._keep_positions(keep):
                return 0
        self.flush()
        return gone

    def flush(self, *, pending_only: bool = False) -> None:
        """Save index and metadata to disk; with pending_only, only when there are unsaved adds.
        Each save rewrites both files whole, so callers batch (add() saves every SAVE_EVERY)."""
        with self._lock, FAISS_IO_LOCK:
            if getattr(self, "_discarded", False) or (pending_only and not self._adds_since_save):
                return
            try:
                self._save_generation += 1
                self._write_files(self._index, self._meta)
                self._adds_since_save = 0
            except Exception as e:
                log.debug(f"[VECTOR_STORE] flush failed: {e}")

    def rebuild_full(self, texts_and_meta: List[Dict[str, Any]]) -> bool:
        """Rebuild the entire FAISS index from a list of {text, ...metadata} dicts. The new index is built
        off to the side and swapped in only when it is finished. A background rebuild cut short by
        close() at shutdown replaced the index with the few entries it had reached and saved that: the
        next start loaded 2 vectors. Returns whether the new index was swapped in."""
        cap = entry_cap(texts_and_meta, getattr(self, "_dim", EMBED_DIM))
        if cap and len(texts_and_meta) > cap:
            texts_and_meta = list(texts_and_meta)[-cap:]
        new_index = self._new_index()
        new_meta: List[Dict[str, Any]] = []
        with self._lock:
            self._rebuilding = getattr(self, "_rebuilding", 0) + 1
            if self._rebuilding == 1:
                self._added_during = []
        try:
            for entry in texts_and_meta:
                if self._closed:
                    break
                vec = self._embed(entry.get("text", ""), role="document")
                if vec is not None:
                    new_index.add(vec)
                    new_meta.append(entry)
            if self._closed or self._embedder is None or (texts_and_meta and not new_meta):
                log.debug("[VECTOR_STORE] rebuild not finished (store closed or no embedding model); "
                          "the index on disk is kept")
                return False
            with self._lock:
                built = {_as_int(_entry_id(e)) for e in new_meta}
                for vec, entry in getattr(self, "_added_during", []):
                    if _entry_id(entry) is None or _as_int(_entry_id(entry)) not in built:
                        new_index.add(vec)
                        new_meta.append(entry)
                self._index = new_index
                self._meta = new_meta
                self._adds_since_save = 0
                self._drop_spent_tombstones()
        finally:
            with self._lock:
                self._rebuilding = max(0, self._rebuilding - 1)
                if not self._rebuilding:
                    self._added_during = []
        self.flush()
        log.debug(f"[VECTOR_STORE] Rebuilt index with {new_index.ntotal} vectors")
        return True




def _get_index_paths(create: bool = True) -> tuple:
    """
    The FAISS index in the data folder's vectors/. With `create` False (a reader asking where the index is), nothing is made
    and no legacy index is carried over.

    Expected files:
    - <artifacts>/vectors/index.faiss
    - <artifacts>/vectors/meta.json   (canonical; legacy meta.pkl is migrated)
    """
    from eli.core.paths import data_dir
    vdir = data_dir() / "vectors"
    if not create:
        return str((vdir / "index.faiss").resolve()), str((vdir / "meta.json").resolve())
    vdir.mkdir(parents=True, exist_ok=True)

    index_path = (vdir / "index.faiss").resolve()
    _migrate_legacy_index_location(index_path, vdir)
    return str(index_path), str((vdir / "meta.json").resolve())


def _migrate_legacy_index_location(index_path, vdir) -> None:
    """Copy a pre-existing index over from the old hardcoded project-local path.

    Only when the resolved location has no index and the legacy one does (it never clobbers, and
    copies rather than moves), and only for the installation's own data folder: a redirected store
    (ELI_ARTIFACTS_DIR / ELI_DATA_DIR) starts empty.
    """
    from pathlib import Path
    import shutil
    from eli.core.paths import test_mode
    if os.environ.get("ELI_ARTIFACTS_DIR") or os.environ.get("ELI_DATA_DIR") or test_mode():
        return
    try:
        legacy_dir = _project_root() / "artifacts" / "vectors"
        if legacy_dir.resolve() == Path(vdir).resolve():
            return
        legacy_index = legacy_dir / "index.faiss"
        if index_path.exists() or not legacy_index.exists():
            return
        for name in ("index.faiss", "meta.json", "meta.pkl"):
            src = legacy_dir / name
            if src.exists():
                shutil.copy2(src, Path(vdir) / name)
        log.info("[VECTOR_STORE] migrated index from %s to %s", legacy_dir, vdir)
    except Exception:
        log.debug("[VECTOR_STORE] legacy index migration skipped", exc_info=True)


def _legacy_meta_path(meta_path: str) -> str:
    """Path to the pre-migration pickle file for a given JSON meta path."""
    return meta_path[:-5] + ".pkl" if meta_path.endswith(".json") else meta_path + ".pkl"


def _load_meta(meta_path: str):
    """Load vector metadata as JSON (canonical) or migrate a legacy pickle once.

    Pickle runs code on load, so only a pre-existing local meta.pkl is read, once; the next save
    rewrites it as JSON. Returns (meta_list, migrated_from_pickle).
    """
    import json as _json
    if os.path.exists(meta_path):
        with open(meta_path, "r", encoding="utf-8") as f:
            return _json.load(f), False
    legacy = _legacy_meta_path(meta_path)
    if os.path.exists(legacy):
        import pickle as _pickle
        with open(legacy, "rb") as f:
            meta = _pickle.load(f)
        log.debug("[VECTOR_STORE] migrating legacy meta.pkl → meta.json (pickle load retired)")
        return meta, True
    raise FileNotFoundError(meta_path)


def _dump_meta(meta_path: str, meta) -> None:
    """Persist vector metadata as JSON, then retire any legacy pickle."""
    import json as _json
    from eli.core.secure_io import secure_write_text
    secure_write_text(meta_path, _json.dumps(meta, ensure_ascii=False, default=str))
    legacy = _legacy_meta_path(meta_path)
    try:
        if os.path.exists(legacy):
            os.remove(legacy)
    except Exception:
        log.debug("suppressed exception", exc_info=True)
