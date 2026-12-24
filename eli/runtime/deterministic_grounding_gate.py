from __future__ import annotations

import getpass
import json
import re
import socket


from pathlib import Path
from typing import Any

from eli.utils.log import get_logger

from eli.core.hardware_profile import describe_gpus as _describe_gpus

from eli.core.paths import project_root as _project_root
PROJECT_ROOT = _project_root()
log = get_logger(__name__)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _artifacts_dir() -> Path:
    """Where the snapshot, databases and vector index are actually written.

    The project root and the artifacts dir are the same directory in a source
    checkout and different ones in a shipped build — the code sits on the
    read-only AppImage mount while data lives under ~/.local/share/ELI_v3. So
    `PROJECT_ROOT / "artifacts"` reads a tree that is not there: the snapshot
    comes back empty and the memory report declares every database missing.
    """
    from eli.core.paths import data_dir as _dd
    return Path(_dd())


def _runtime_snapshot() -> dict[str, Any]:
    return _read_json(_artifacts_dir() / "runtime_snapshot.json")


def _is_quick_mode(label: str) -> bool:
    low = str(label or "").lower().strip()

    deeper_tokens = (
        "self-c",
        "self consistency",
        "self_consistency",
        "constitutional",
        "const ai",
        "chain",
        "cot",
        "tree",
        "tot",
        "deep",
        "analytical",
        "reasoning",
    )
    if any(tok in low for tok in deeper_tokens):
        return False

    return low in {
        "quick",
        "quick mode",
        "fast",
        "fast mode",
        "instant",
        "instant mode",
        "direct",
        "direct mode",
        "rapid",
        "rapid mode",
    }




def _eli_json_file_v2(path: Path) -> dict:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    return {}


def _eli_settings_v2() -> dict:
    from eli.core.runtime_settings import _settings_file
    return _eli_json_file_v2(_settings_file())


def _eli_db_paths_v2() -> dict[str, Path]:
    """The stores in force, asked of their owners (ELI_USER_DB, ELI_AGENT_DB and the data folder
    honoured), not built under the install's artifacts/; asking makes nothing."""
    from eli.core.paths import agent_db_path, user_db_path
    from eli.memory.vector_store import _get_index_paths
    index, meta = _get_index_paths(create=False)
    return {
        "user_db": Path(user_db_path()),
        "agent_db": Path(agent_db_path()),
        "vector_index": Path(index),
        "vector_meta": Path(meta),
    }


def _eli_count_rows_v2(db: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    if not db.exists():
        return out
    try:
        con = _eli_ro_connect(db)
        cur = con.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        names = [r[0] for r in cur.fetchall()]
        for name in names:
            try:
                cur.execute(f'SELECT COUNT(*) FROM "{name}"')
                out[name] = int(cur.fetchone()[0])
            except Exception:
                out[name] = -1
        con.close()
    except Exception:
        return out
    return out


def _eli_wants_memory_internals_v2(text: str) -> bool:
    low = str(text or "").lower()
    return bool(
        re.search(r"\bhow\b.*\bmemory\b.*\bworks?\b", low)
        or re.search(r"\bmemory system\b.*\binternally\b", low)
        or re.search(r"\bwhich files\b|\bwhich db tables\b|\bwhich functions\b|\binternal(?:ly)?\b", low)
    )


def _eli_wants_personal_memory_v2(text: str) -> bool:
    low = str(text or "").lower()
    return bool(
        re.search(r"\bwhat do you know about me\b", low)
        or re.search(r"\bwhat.*remember.*about me\b", low)
        or re.search(r"\bfrom memory\b", low)
    ) and not _eli_wants_memory_internals_v2(low)


def _eli_memory_internals_v2() -> str:
    paths = _eli_db_paths_v2()
    user_counts = _eli_count_rows_v2(paths["user_db"])
    agent_counts = _eli_count_rows_v2(paths["agent_db"])

    from eli.memory.memory import AGENT_OWNED_TABLES

    def table_block(title: str, db: Path, counts: dict[str, int], keys: tuple) -> list[str]:
        out = [f"## {title}", f"path: {db}", f"exists: {db.exists()}", ""]
        for k in keys:
            if k in counts:
                out.append(f"- {k}: {counts[k]}")
        return out

    user_keys = ("memories", "memories_archive", "semantic", "conversation_turns", "conversations", "observations",
                 "recall_log", "habits", "habit_rules", "habit_events", "kg_entities", "kg_relations")
    turns, kept = user_counts.get("conversation_turns", 0), user_counts.get("memories", 0)

    lines = [
        "Memory internals report:",
        "",
        "## Practical layers",
        "## Two memory layers (not a dump of every interaction)",
        f"1. Conversation history: {turns} turns kept in order in conversation_turns. Broad and chronological; this is what date questions search.",
        f"2. Distilled memory: {kept} memories plus semantic facts. Only what the persistence gate and storage policy judge worth keeping is written here, tagged by origin (user_said, eli_said, telemetry, news, tool), deduplicated, and faded by a forgetting curve; faded derived rows move to memories_archive.",
        "Recall combines both: a time window is applied first when the question names a period, then keyword, semantic and knowledge-graph ranking.",
        "Retrieval: SQLite FTS plus FAISS embeddings. Cognition assembly: memory agents collect evidence and the engine builds the prompt or a deterministic response surface.",
        f"Self-improvement records ({', '.join(AGENT_OWNED_TABLES)}) are stored only in agent.sqlite3; user.sqlite3 holds empty copies of those tables that nothing writes.",
        "",
    ]

    lines.extend(table_block("user.sqlite3", paths["user_db"], user_counts, user_keys))
    lines.append("")
    lines.extend(table_block("agent.sqlite3", paths["agent_db"], agent_counts, AGENT_OWNED_TABLES))
    lines.append("")
    lines.extend([
        "## Vector store",
        f"- index.faiss: {paths['vector_index']} exists={paths['vector_index'].exists()}",
        f"- {paths['vector_meta'].name}: {paths['vector_meta']} exists={paths['vector_meta'].exists()}",
        "",
        "## Main files/functions",
        "- eli/memory/memory.py: Memory, get_memory, get_agent_memory, get_search_memory, recall/store helpers, schema setup.",
        "- eli/memory/vector_store.py: VectorStore, get_vector_store, FAISS-backed semantic search.",
        "- eli/cognition/agent_bus.py: MemoryAgent, ReflectionAgent, FileCodeAgent, IntrospectionBusAgent, KnowledgeGraphAgent, AgentBus.",
        "- eli/cognition/orchestrator.py: retrieval/planning/context assembly path.",
        "- eli/cognition/context_synthesiser.py: context packaging and recall filtering.",
        "- eli/cognition/user_info_builder.py: durable user-profile synthesis.",
        "- eli/memory/retrieval.py: shared per-turn retrieval (keyword, semantic, RAG, knowledge graph).",
        "- eli/runtime/personal_memory_surface.py / personal_memory_deep_response.py: user-facing memory summaries.",
    ])
    return "\n".join(lines)


def _inference_runtime_lines() -> str:
    """The live inference parameters, as plain lines of evidence.

    Requested and effective are both reported: they diverge, and the difference is the answer to
    most questions in this area.
    """
    snap = _runtime_snapshot() or {}
    req = snap.get("requested") or {}
    eff = snap.get("effective") or {}

    def pick(key, fallback_top=True):
        for src in (eff, snap if fallback_top else {}):
            if src.get(key) not in (None, ""):
                return src.get(key)
        return "unknown"

    lines = ["Inference runtime (live, from the loaded model):"]
    model = snap.get("model_name") or snap.get("model_path") or "unknown"
    lines.append(f"- model: {model}")
    lines.append(f"- provider: {snap.get('provider', 'unknown')}")
    lines.append(f"- context window (n_ctx): {pick('n_ctx')}")
    if req.get("n_ctx") not in (None, "") and req.get("n_ctx") != eff.get("n_ctx"):
        try:
            _r, _e = int(req.get("n_ctx")), int(eff.get("n_ctx"))
        except (TypeError, ValueError):
            _r = _e = 0
        if _e > _r > 0:
            lines.append(f"  (requested {_r}, rounded up by llama.cpp to a whole number of its blocks)")
        elif 0 < _e < _r:
            lines.append(f"  (requested {_r}, reduced to fit memory)")
        else:
            lines.append(f"  (requested {req.get('n_ctx')})")
    lines.append(f"- GPU layers offloaded: {pick('n_gpu_layers')}")
    _moe = bool(snap.get("moe_expert_offload"))
    _kept = snap.get("moe_experts_in_ram_layers")
    if _moe:
        _experts_gb = snap.get("moe_experts_gb")
        _resident_gb = snap.get("moe_resident_gb")
        lines.append(
            "  (mixture-of-experts: every layer's attention/shared weights are on the GPU"
            + (f" (~{_resident_gb}GB VRAM)" if _resident_gb is not None else "")
            + (f"; the expert weights of the first {_kept} layers" if _kept else "; the expert weights")
            + (f" (~{_experts_gb}GB)" if _experts_gb is not None else "")
            + " stay in system RAM and are processed by the CPU during generation — "
              "that is the dominant cost of a slower reply, not a layer count)"
        )
    elif req.get("n_gpu_layers") not in (None, "") and req.get("n_gpu_layers") != eff.get("n_gpu_layers"):
        lines.append(f"  (requested {req.get('n_gpu_layers')} — the rest run on CPU, which is the "
                     f"dominant cost of a slow reply)")
    lines.append(f"- batch: {pick('n_batch')}   threads: {pick('n_threads')}")
    lines.append(f"- load mode: {snap.get('load_mode', 'unknown')}")
    try:
        from eli.runtime.truth_report import load_record_lines
        lines += [f"- {x}" for x in load_record_lines(snap) if snap]
    except Exception:
        log.debug("load facts unavailable for the runtime lines", exc_info=True)
    return "\n".join(lines)


def _eli_cognition_pipeline_v2(focus: str = "", question: str = "") -> str:
    focus_l = str(focus or "").strip().lower()
    from eli.runtime.inference_footprint import format_inference_footprint_report

    if focus_l == "inference_ram":
        return format_inference_footprint_report(include_latency_note=False, question=question)

    runtime_block = ""
    try:
        runtime_block = _inference_runtime_lines()
    except Exception:
        log.debug("inference runtime block unavailable", exc_info=True)

    if focus_l == "inference_runtime":
        parts = []
        if runtime_block:
            parts.append(runtime_block)
        try:
            parts.append(format_inference_footprint_report(question=question))
        except Exception:
            log.debug("inference footprint unavailable", exc_info=True)
        parts.append(_COGNITION_PIPELINE_TEXT)
        return "\n\n".join(p for p in parts if p)

    return ((runtime_block + "\n\n") if runtime_block else "") + _COGNITION_PIPELINE_TEXT


_COGNITION_PIPELINE_TEXT = """Cognition pipeline, input to output:

1. GUI / voice capture
- Text input enters through eli/gui/main_window.
- Voice input is captured through the STT/audio path, then normalised before it is sent into cognition.

2. Input normalisation
- The GUI strips attachment markers, file/PDF/image tags, and applies any voice/STT cleanup.
- The current reasoning mode is passed as reasoning_mode=... into CognitiveEngine.process.

3. CognitiveEngine.process
- Main engine path lives in eli/kernel/engine.py.
- This is the canonical cognition entry point for normal chat.

4. Router
- eli/execution/router_enhanced.py classifies the text into action, args, confidence, and meta.
- Examples: SELF_REPORT, RUNTIME_AUDIT, IMPORT_AUDIT, GENERATE_SCRIPT, EXPLAIN_COGNITION_RUNTIME, PERSONAL_MEMORY_DEEP_EXPLAIN.

5. Grounding / response-surface gate
- eli/runtime/deterministic_grounding_gate.py decides whether a request needs deterministic evidence.
- Quick mode may return raw deterministic reports.
- Non-quick modes must not receive raw dumps, but they still must not invent evidence.

6. Agent selection
- eli/cognition/agent_bus.py selects relevant agents.
- Typical agents include memory, file_code, reflection, habit, voice, introspection, self_improvement, plugin, proactive, and knowledge graph.

7. Evidence gathering
- Memory agent reads SQLite/FTS/vector memory.
- File/code agent inspects project files.
- Introspection agent reads runtime/model/cognition state.
- Reflection/self-improvement agents read recent failures, observations, improvements.

8. Context assembly
- The engine/orchestrator merges evidence into a compact prompt context.
- This is where prompt bloat and truncation can happen if evidence is too large.

9. Inference broker / GGUF handoff
- eli/cognition/gguf_inference.py formats the prompt for the loaded GGUF model.
- Current observed effective runtime is read from artifacts/runtime_snapshot.json.

10. Output governance
- Response governance/sanitiser removes known bad surface patterns and applies reasoning-mode contracts.
- This must not expose private scratchpad, hidden branch scoring, or fake confidence.

11. GUI append + TTS
- The final visible response is appended to the chat display.
- If voice is enabled, TTS speaks the response.

12. Memory/writeback
- Conversation turns, observations, summaries, recall logs, and some durable facts may be written back into SQLite.
- This is why synthetic diagnostic prompts must not be passed as fake user input: they poison memory.
"""


def _eli_runtime_audit_v2() -> str:
    root = _project_root()
    snap = _runtime_snapshot()
    settings = _eli_settings_v2()
    paths = _eli_db_paths_v2()

    files = [
        root / "eli" / "kernel" / "engine.py",
        root / "eli" / "cognition" / "gguf_inference.py",
        root / "eli" / "execution" / "router_enhanced.py",
        root / "eli" / "execution" / "executor_enhanced.py",
        root / "eli" / "runtime" / "deterministic_grounding_gate.py",
        root / "eli" / "runtime" / "generated_script_guard.py",
        root / "eli" / "gui" / "main_window" / "window.py",
        root / "eli" / "core" / "runtime_settings.py",
    ]

    lines = [
        "Runtime audit:",
        "",
        "## Effective runtime",
        f"- project_root: {root}",
        f"- configured ctx: {settings.get('n_ctx', settings.get('context_size', 'unknown'))}",
        f"- effective ctx: {snap.get('n_ctx', 'unknown')}",
        f"- configured gpu layers: {settings.get('n_gpu_layers', settings.get('gpu_layers', 'unknown'))}",
        f"- effective gpu layers: {snap.get('n_gpu_layers', 'unknown')}",
        f"- effective batch: {snap.get('n_batch', 'unknown')}",
        f"- gpu: {_describe_gpus()}",
        "",
        "## File presence",
    ]

    for f in files:
        lines.append(f"- {f.relative_to(root)}: exists={f.exists()} size={f.stat().st_size if f.exists() else 0}")

    lines.extend([
        "",
        "## Databases/vector store",
        f"- user_db: {paths['user_db']} exists={paths['user_db'].exists()}",
        f"- agent_db: {paths['agent_db']} exists={paths['agent_db'].exists()}",
        f"- vector_index: {paths['vector_index']} exists={paths['vector_index'].exists()}",
        f"- vector_meta: {paths['vector_meta']} exists={paths['vector_meta'].exists()}",
        "",
        "## Known architectural debt from current logs",
        "- router_enhanced.py still has stacked late wrappers around route/route_intent.",
        "- executor_enhanced.py still has stacked late wrappers around execute/execute_action.",
        "- runtime_settings.py has duplicate load_settings definitions/wrappers.",
        "- non-quick audit requests must not be delegated to GGUF without deterministic evidence.",
        "- personal-memory questions must not trigger DB schema dumps unless the user explicitly asks for internals.",
        "",
        "## Actual root cause",
        "The main failure is not missing imports. It is response-surface conflation: routing, deterministic evidence, memory internals, personal memory, and normal identity/persona answers were allowed to collapse into each other.",
    ])
    return "\n".join(lines)


def _eli_last_response_confidence_v2(mode_label: str = "") -> str:
    """Real confidence assessment of the actual previous response — this used
    to return a fixed template regardless of what happened. Reuses
    ``last_trace.load_last_trace()`` + ``control_contracts._trace_text()``,
    the same real mechanism already used for "what was your last message"."""
    try:
        from eli.runtime.last_trace import load_last_trace
        from eli.runtime.control_contracts import _trace_text
        trace = load_last_trace() or {}
        if trace:
            return _trace_text(trace)
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    return (
        "Confidence assessment: no trace is available for the previous response "
        "(nothing was recorded yet this session, or this is the first turn) — I "
        "don't have a real basis to assess it, so I'm telling you that rather "
        "than guessing."
    )





def _eli_v8_db_paths() -> list[Path]:
    """The user's own databases, wherever this install keeps them (the data root of a packaged
    app, ELI_USER_DB / ELI_AGENT_DB, or the source tree in development). Built from the source
    folder, they named a folder an installed app never writes, so its learned facts went unseen
    and its learned name unredacted. Every reader in this module takes its paths from here."""
    from eli.core.paths import agent_db_path, user_db_path
    return [Path(user_db_path()), Path(agent_db_path())]


def _eli_ro_connect(db):
    """Open a user database read-only: this module only reads, and must never create or change one."""
    import sqlite3
    return sqlite3.connect(Path(db).resolve().as_uri() + "?mode=ro", uri=True)


def _eli_v8_norm(s: object) -> str:
    text = str(s or "")
    text = text.replace("\x00", " ")
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" \t\r\n-•")
    text = re.sub(r"\.{2,}$", ".", text)
    text = re.sub(r"\s+\.", ".", text)
    return text.strip()


_ELI_V8_TRANSIENT_REJECT = (
    "runtime truth report",
    "configured/requested",
    "effective loaded snapshot",
    "conversation volume",
    "top topics",
    "session context",
    "active topics",
    "hackernews",
    "reddit/r/",
    "news synthesis",
    "generated python script failed",
    "full runtime audit",
    "passed agents",
    "failed agents",
    "memory internals report",
    "database:",
    "table rows",
    "binary file:",
    "[binary file:",
    "user question:",
    "what's this",
    "whats this",
    "without more context",
    "phrase or idiom",
    "synthesise_from_deterministic_evidence",
    "n_ctx",
    "n_gpu_layers",
    "gpu layers",
    "model_path",
    "custom_gguf",
)


def _eli_v8_reject(text: str) -> bool:
    low = text.lower()
    if len(text) < 8 or len(text) > 450:
        return True
    return any(marker in low for marker in _ELI_V8_TRANSIENT_REJECT)


def _eli_v8_table_columns(cur, table: str) -> list[str]:
    try:
        return [r[1] for r in cur.execute(f"PRAGMA table_info({table})").fetchall()]
    except Exception:
        return []


def _eli_v8_collect_db_texts(limit_per_table: int = 600) -> list[str]:
    texts: list[str] = []

    tables = (
        "memories",
        "observations",
        "user_patterns",
        "improvements",
    )

    preferred_cols = (
        "text",
        "value",
        "content",
        "observation",
        "details",
        "pattern_data",
        "corrected",
        "description",
        "title",
        "tags",
        "kind",
    )

    for db in _eli_v8_db_paths():
        if not db.exists():
            continue

        try:
            con = _eli_ro_connect(db)
            cur = con.cursor()
        except Exception:
            continue

        try:
            existing = {
                row[0]
                for row in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }

            for table in tables:
                if table not in existing:
                    continue

                cols = _eli_v8_table_columns(cur, table)
                use_cols = [c for c in preferred_cols if c in cols]
                if not use_cols:
                    continue

                col_sql = ", ".join(use_cols)
                try:
                    rows = cur.execute(
                        f"SELECT {col_sql} FROM {table} ORDER BY rowid DESC LIMIT ?",
                        (limit_per_table,),
                    ).fetchall()
                except Exception:
                    continue

                for row in rows:
                    for value in row:
                        text = _eli_v8_norm(value)
                        if text and not _eli_v8_reject(text):
                            texts.append(text)

        finally:
            try:
                con.close()
            except Exception:
                log.debug("suppressed exception", exc_info=True)

    return texts


def _eli_v8_extract_fact(text: str) -> str | None:
    t = _eli_v8_norm(text)
    low = t.lower()

    durable_patterns = (
        r"\buser'?s preferred name is\b",
        r"\bpreferred name\b",
        r"\buser'?s name is\b",
        r"\buser prefers\b",
        r"\buser values\b",
        r"\buser dislikes\b",
        r"\buser wants\b",
        r"\buser works on\b",
        r"\buser is working on\b",
        r"\buser is actively\b",
        r"\buser is developing\b",
        r"\buser uses\b",
        r"\buser runs\b",
        r"\buser has\b",
        r"\buser asked to remember\b",
    )

    if not any(re.search(p, low) for p in durable_patterns):
        return None

    t = re.sub(r"^User's preferred name is\s+", "Preferred name: ", t, flags=re.I)
    t = re.sub(r"^User preferred name is\s+", "Preferred name: ", t, flags=re.I)
    t = re.sub(r"^User's name is\s+", "Name: ", t, flags=re.I)

    t = _eli_v8_norm(t)
    if _eli_v8_reject(t):
        return None

    return t


def _eli_v8_bucket_for_fact(fact: str) -> str:
    low = fact.lower()

    if low.startswith("name:") or low.startswith("preferred name:") or "preferred name" in low:
        return "identity"

    if any(k in low for k in (
        "prefers", "values", "dislikes", "direct", "truth", "honest",
        "step-by-step", "diagnostic", "audit", "thorough", "meticulous",
        "vague", "commands", "bash", "terminal"
    )):
        return "tone and working style"

    if any(k in low for k in (
        "eli", "eli_v2_0", "assistant", "gguf", "router", "executor",
        "orchestrator", "cognition", "memory", "recall", "sqlite",
        "persona", "runtime"
    )):
        return "ELI / local assistant engineering"

    if any(k in low for k in (
        "physics", "simulation", "field", "latex", "paper", "theory",
        
    )):
        return "research / theory / writing"

    if any(k in low for k in (
        "linux", "ubuntu", "fedora", "gpu", "nvidia", "vram",
        "wine", "steam", "ollama"
    )):
        return "runtime / hardware / OS"

    return "other stable memory"




_ELI_V9_EVENT_REJECT = (
    "generated 1 images",
    "generated image",
    "generated images",
    "image from prompt",
    "from prompt:",
    "visual direction:",
    "recent user context",
    "user profile cues:",
    "draw an image",
    "generate an image",
    "image generation",
    "uploaded image",
    "binary file:",
    "[binary file:",
    "user question:",
    "whats this",
    "what's this",
    "without more context",
    "phrase or idiom",
    "conversation volume",
    "top topics",
    "session context",
    "active topics",
    "runtime truth report",
    "configured/requested",
    "effective loaded snapshot",
    "full runtime audit",
    "passed agents",
    "failed agents",
    "hackernews",
    "reddit/r/",
    "news synthesis",
    "generated python script failed",
    "synthesise_from_deterministic_evidence",
    "memory internals report",
    "table                                                        rows",
    "database:",
)


def _eli_v9_is_event_noise(text: str) -> bool:
    low = _eli_v8_norm(text).lower()
    return any(marker in low for marker in _ELI_V9_EVENT_REJECT)


def _eli_v9_extract_durable_fact(text: str) -> str | None:
    raw = _eli_v8_norm(text)
    if not raw:
        return None

    if _eli_v9_is_event_noise(raw):
        return None

    fact = None
    try:
        fact = _eli_v8_extract_fact(raw)  # type: ignore[name-defined]
    except Exception:
        fact = raw

    fact = _eli_v8_norm(fact)
    if not fact:
        return None

    if _eli_v9_is_event_noise(fact):
        return None

    low = fact.lower()

    durable = (
        "preferred name:",
        "name:",
        "user prefers",
        "user values",
        "user dislikes",
        "user wants",
        "user works on",
        "user is working on",
        "user is actively",
        "user is developing",
        "user uses",
        "user runs",
        "user prefers",
    )

    if not any(d in low for d in durable):
        return None

    if len(fact) < 6 or len(fact) > 260:
        return None

    return fact


def _eli_v9_collect_durable_facts() -> list[str]:
    try:
        raw_texts = _eli_v8_collect_db_texts()  # type: ignore[name-defined]
    except Exception:
        raw_texts = []

    facts = []
    seen = set()

    for text in raw_texts:
        fact = _eli_v9_extract_durable_fact(text)
        if not fact:
            continue

        key = re.sub(r"[^a-z0-9]+", " ", fact.lower()).strip()
        if not key or key in seen:
            continue

        seen.add(key)
        facts.append(fact)

    return facts


def _eli_v9_identity_label() -> tuple[str, str]:
    """Return (label, source). Source is local_memory or os_user_fallback."""

    facts = _eli_v9_collect_durable_facts()

    preferred = []
    names = []

    for fact in facts:
        if fact.lower().startswith("preferred name:"):
            preferred.append(fact.split(":", 1)[1].strip(" ."))
        elif fact.lower().startswith("name:"):
            names.append(fact.split(":", 1)[1].strip(" ."))

    if preferred:
        return preferred[0], "local_memory"

    if names:
        return names[0], "local_memory"

    return "", "no_identity"


_eli_v9_bucket_for_fact = _eli_v8_bucket_for_fact


def _eli_personal_memory_answer_v2(mode_label: str = "") -> str:  # type: ignore[override]
    facts = _eli_v9_collect_durable_facts()

    buckets = {
        "identity": [],
        "tone and working style": [],
        "ELI / local assistant engineering": [],
        "research / theory / writing": [],
        "runtime / hardware / OS": [],
        "other stable memory": [],
    }

    for fact in facts:
        buckets[_eli_v9_bucket_for_fact(fact)].append(fact)

    identity, source = _eli_v9_identity_label()
    if not buckets["identity"]:
        if source == "local_memory":
            buckets["identity"].append(f"Preferred name: {identity}")
        else:
            buckets["identity"].append(f"Current local OS account: {identity}")

    lines = [
        "What I know about this user from local memory:",
        "",
        "This is generated from this installation's local memory/database evidence. Runtime dumps, audits, news rows, uploaded-file events, one-off prompts, image-generation records, and script errors are filtered out.",
        "",
    ]

    emitted = 0
    for title, vals in buckets.items():
        vals = vals[:10]
        if not vals:
            continue

        lines.append(f"## {title}")
        for val in vals:
            lines.append(f"- {val}")
            emitted += 1
        lines.append("")

    if emitted <= 1:
        lines.append("No strong durable profile has been learned yet. Until explicit user facts exist, identify the user only from local account/session evidence.")
        lines.append("")

    lines.append("Operational rule: user identity is learned per installation. Do not package any developer-specific personal facts as defaults.")
    return "\n".join(lines).strip()




_ELI_V10_DURABLE_PREFIXES = (
    "user prefers",
    "user values",
    "user dislikes",
    "user wants",
    "user works on",
    "user is working on",
    "user is actively",
    "user is developing",
    "user uses",
    "user runs",
    "user prefers",
    "preferred name:",
    "name:",
)


_ELI_V10_CLAUSE_REJECT = (
    "generated 1 images",
    "generated image",
    "generated images",
    "draw an image",
    "generate an image",
    "visual direction",
    "recent user context",
    "user profile cues",
    "binary file",
    "uploaded file",
    "user question",
    "whats this",
    "what's this",
    "without more context",
    "phrase or idiom",
    "conversation volume",
    "top topics",
    "session context",
    "active topics",
    "runtime truth report",
    "configured/requested",
    "effective loaded snapshot",
    "full runtime audit",
    "passed agents",
    "failed agents",
    "hackernews",
    "reddit/r/",
    "news synthesis",
    "generated python script failed",
    "synthesise_from_deterministic_evidence",
    "memory internals report",
    "table                                                        rows",
    "database:",
    "from prompt:",
)


def _eli_v10_norm_clause(text: object) -> str:
    s = str(text or "")
    s = s.replace("\\n", " ")
    s = s.replace("\n", " ")
    s = s.replace("\r", " ")
    s = re.sub(r"\s+", " ", s)
    s = s.strip(" \t\r\n-•;:,.")
    s = re.sub(r"\s+\.", ".", s)
    return s.strip()


def _eli_v10_clause_is_rejected(clause: str) -> bool:
    low = clause.lower()
    return any(x in low for x in _ELI_V10_CLAUSE_REJECT)


def _eli_v10_clause_is_durable(clause: str) -> bool:
    low = clause.lower().strip()
    return any(low.startswith(prefix) for prefix in _ELI_V10_DURABLE_PREFIXES)


def _eli_v10_split_candidate_clauses(row: object) -> list[str]:
    raw = str(row or "")

    raw = raw.replace(";", ". ")
    raw = raw.replace(" | ", ". ")
    raw = raw.replace(" - ", ". ")
    raw = raw.replace("•", ". ")
    raw = raw.replace("\\n", ". ")
    raw = raw.replace("\n", ". ")

    parts = re.split(r"(?<=[.!?])\s+|\.{2,}|\s{2,}", raw)

    out = []
    for part in parts:
        p = _eli_v10_norm_clause(part)
        if not p:
            continue

        matches = re.findall(
            r"(User\s+(?:prefers|values|dislikes|wants|works on|is working on|is actively|is developing|uses|runs)\b[^.;\n]{3,220})",
            p,
            flags=re.IGNORECASE,
        )
        if matches:
            out.extend(_eli_v10_norm_clause(m) for m in matches)
        else:
            out.append(p)

    return out


def _eli_v10_collect_durable_facts() -> list[str]:
    try:
        raw_texts = _eli_v8_collect_db_texts()  # type: ignore[name-defined]
    except Exception:
        raw_texts = []

    facts = []
    seen = set()

    for row in raw_texts:
        for clause in _eli_v10_split_candidate_clauses(row):
            clause = _eli_v10_norm_clause(clause)
            if not clause:
                continue

            if _eli_v10_clause_is_rejected(clause):
                continue

            if not _eli_v10_clause_is_durable(clause):
                continue

            if len(clause) < 8 or len(clause) > 240:
                continue

            key = re.sub(r"[^a-z0-9]+", " ", clause.lower()).strip()
            if not key or key in seen:
                continue

            seen.add(key)
            facts.append(clause)

    return facts


def _eli_v10_identity_label() -> tuple[str, str]:
    facts = _eli_v10_collect_durable_facts()

    preferred = []
    names = []

    for fact in facts:
        low = fact.lower()
        if low.startswith("preferred name:"):
            preferred.append(fact.split(":", 1)[1].strip(" ."))
        elif low.startswith("name:"):
            names.append(fact.split(":", 1)[1].strip(" ."))

    if preferred:
        return preferred[0], "local_memory"

    if names:
        return names[0], "local_memory"

    return "", "no_identity"


def _eli_v10_personal_memory_answer(mode_label: str = "") -> str:
    facts = _eli_v10_collect_durable_facts()

    buckets = {
        "identity": [],
        "tone and working style": [],
        "ELI / local assistant engineering": [],
        "research / theory / writing": [],
        "runtime / hardware / OS": [],
        "other stable memory": [],
    }

    identity, source = _eli_v10_identity_label()

    for fact in facts:
        low = fact.lower()

        if low.startswith("preferred name:") or low.startswith("name:"):
            bucket = "identity"
        elif any(k in low for k in (
            "prefers", "values", "dislikes", "direct", "truth", "honest",
            "step-by-step", "diagnostic", "audit", "thorough", "meticulous",
            "vague", "commands", "bash", "terminal", "concrete detail"
        )):
            bucket = "tone and working style"
        elif any(k in low for k in (
            "eli", "eli_v2_0", "assistant", "gguf", "router", "executor",
            "orchestrator", "cognition", "memory", "recall", "sqlite",
            "persona", "runtime"
        )):
            bucket = "ELI / local assistant engineering"
        elif any(k in low for k in (
            "physics", "simulation", "field", "latex", "paper", "theory",
            
        )):
            bucket = "research / theory / writing"
        elif any(k in low for k in (
            "linux", "ubuntu", "fedora", "gpu", "nvidia", "vram",
            "wine", "steam", "ollama"
        )):
            bucket = "runtime / hardware / OS"
        else:
            bucket = "other stable memory"

        buckets[bucket].append(fact)

    if not buckets["identity"]:
        if source == "local_memory":
            buckets["identity"].append(f"Preferred name: {identity}")
        else:
            buckets["identity"].append(f"Current local OS account: {identity}")

    lines = [
        "What I know about this user from local memory:",
        "",
        "This is generated from this installation's local memory/database evidence. Runtime dumps, audits, news rows, uploaded-file events, one-off prompts, image-generation records, and script errors are filtered out.",
        "",
    ]

    emitted = 0
    for title, vals in buckets.items():
        vals = vals[:10]
        if not vals:
            continue
        lines.append(f"## {title}")
        for val in vals:
            lines.append(f"- {val}")
            emitted += 1
        lines.append("")

    if emitted <= 1:
        lines.append("No strong durable profile has been learned yet. Until explicit user facts exist, identify the user only from local account/session evidence.")
        lines.append("")

    lines.append("Operational rule: user identity is learned per installation. Do not package any developer-specific personal facts as defaults.")
    return "\n".join(lines).strip()




def _eli_v11_user_tokens() -> list[str]:
    toks = []
    try:
        u = getpass.getuser()
        if u:
            toks.append(str(u))
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    out = []
    seen = set()
    for t in toks:
        t = str(t or "").strip()
        if not t:
            continue
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def _eli_v11_redact_user_identity(text: object) -> str:
    s = str(text or "")

    try:
        os_user = getpass.getuser()
    except Exception:
        os_user = ""

    if os_user:
        s = s.replace(f"/home/{os_user}/", "/home/<user>/")
        s = s.replace(f"/home/{os_user}", "/home/<user>")
        s = s.replace(f"/Users/{os_user}/", "/Users/<user>/")
        s = s.replace(f"/Users/{os_user}", "/Users/<user>")
        s = s.replace(f"~{os_user}/", "~<user>/")
        s = s.replace(f"~{os_user}", "~<user>")
        try:
            s = re.sub(rf"(?i)([A-Za-z]:\\Users\\){re.escape(os_user)}", r"\1<user>", s)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    for tok in sorted(_eli_v11_user_tokens(), key=len, reverse=True):
        if not tok:
            continue
        s = re.sub(
            r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])",
            "<user>",
            s,
            flags=re.IGNORECASE,
        )

    s = s.replace("<user> / <user>", "<user>")
    s = s.replace("<user>.", "<user>.")
    return s


def _eli_v11_strip_identity_facts(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        low = line.lower()

        if low.startswith("- preferred name:"):
            continue
        if low.startswith("- name:"):
            continue
        if "current local os account" in low:
            continue
        if "according to this installation" in low and "memory" in low and "you are" in low:
            continue

        out.append(_eli_v11_redact_user_identity(line))
    return out




def _eli_v12_dynamic_identity_tokens() -> list[str]:
    """Build redaction tokens from this installation only.

    No packaged user names. No shipped profile assumptions.
    """

    toks: list[str] = []

    try:
        u = str(getpass.getuser() or "").strip()
        if u:
            toks.append(u)
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    patterns = [
        r"\bpreferred[_ -]?name\s*(?:is|:|=)\s*([A-Z][A-Za-z0-9_. -]{1,48})",
        r"\buser'?s preferred name\s*(?:is|:|=)\s*([A-Z][A-Za-z0-9_. -]{1,48})",
        r"\bname\s*(?:is|:|=)\s*([A-Z][A-Za-z0-9_. -]{1,48})",
    ]

    bad = {
        "eli",
        "entropy logical interface",
        "enhanced learning interface",
        "user",
        "local user",
        "current user",
        "assistant",
        "the user",
    }

    for db in _eli_v8_db_paths():
        if not db.exists():
            continue
        try:
            con = _eli_ro_connect(db)
            cur = con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = [r[0] for r in cur.fetchall()]
            for table in tables:
                if table.startswith("sqlite_") or table.endswith("_fts") or "_fts_" in table:
                    continue
                try:
                    cur.execute(f"PRAGMA table_info({table})")
                    cols = [r[1] for r in cur.fetchall()]
                except Exception:
                    continue

                useful_cols = [c for c in cols if c.lower() in {"text", "content", "value", "observation", "details", "summary"}]
                for col in useful_cols[:4]:
                    try:
                        cur.execute(
                            f"SELECT {col} FROM {table} "
                            f"WHERE {col} IS NOT NULL "
                            f"AND (lower({col}) LIKE '%preferred name%' OR lower({col}) LIKE '%name:%' OR lower({col}) LIKE '%name is%') "
                            f"LIMIT 50"
                        )
                        rows = cur.fetchall()
                    except Exception:
                        continue

                    for (val,) in rows:
                        s = str(val or "")
                        for pat in patterns:
                            for m in re.finditer(pat, s, flags=re.I):
                                candidate = m.group(1).strip(" .,:;\"'`")
                                candidate = candidate.split("\n", 1)[0].strip()
                                if not candidate:
                                    continue
                                if candidate.lower() in bad:
                                    continue
                                if len(candidate) > 64:
                                    continue
                                toks.append(candidate)
            con.close()
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    out = []
    seen = set()
    for t in toks:
        t = str(t or "").strip()
        if not t:
            continue
        k = t.lower()
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out


def _eli_v12_redact(text: object) -> str:
    s = str(text or "")

    try:
        os_user = str(getpass.getuser() or "").strip()
    except Exception:
        os_user = ""

    if os_user:
        s = s.replace(f"/home/{os_user}/", "/home/<user>/")
        s = s.replace(f"/home/{os_user}", "/home/<user>")
        s = s.replace(f"/Users/{os_user}/", "/Users/<user>/")
        s = s.replace(f"/Users/{os_user}", "/Users/<user>")
        s = s.replace(f"~{os_user}/", "~<user>/")
        s = s.replace(f"~{os_user}", "~<user>")
        try:
            s = re.sub(rf"(?i)([A-Za-z]:\\Users\\){re.escape(os_user)}", r"\1<user>", s)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    for tok in sorted(_eli_v12_dynamic_identity_tokens(), key=len, reverse=True):
        if not tok:
            continue
        s = re.sub(
            r"(?<![A-Za-z0-9_])" + re.escape(tok) + r"(?![A-Za-z0-9_])",
            "<user>",
            s,
            flags=re.I,
        )

    s = re.sub(
        r"\bYou are ELI\b(?:\s*[—-]\s*[^.\n]+)?",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(
        r"\bYou are\s+Entropy Logical Interface\b",
        "",
        s,
        flags=re.I,
    )

    s = re.sub(
        r"\bMy model size is about\s+\d+\s*GB\b[^.\n]*[.\n]?",
        "",
        s,
        flags=re.I,
    )

    return s.strip()




def _eli_v13_safe_redact(text: object) -> str:
    s = str(text or "")

    try:
        s = _eli_v12_redact(s)  # type: ignore[name-defined]
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    s = re.sub(
        r"\bYou are\s+<user>\s+local user\b\.?",
        "You are the local user of this installation.",
        s,
        flags=re.I,
    )
    s = re.sub(
        r"\bYou are\s+<user>\b\.?",
        "You are the local user of this installation.",
        s,
        flags=re.I,
    )
    s = re.sub(
        r"\b<user>\s+local user\b",
        "the local user",
        s,
        flags=re.I,
    )

    s = s.replace("You are <user> local user.", "You are the local user of this installation.")
    s = s.replace("You are <user>.", "You are the local user of this installation.")

    return s.strip()


def _eli_v13_is_runtime_question(text: object) -> bool:
    low = str(text or "").lower()
    return bool(
        "actually running" in low
        or "model, context size" in low
        or "gpu layers" in low
        or ("runtime" in low and ("model" in low or "ctx" in low or "context" in low or "gpu" in low))
        or ("context size" in low and "gpu" in low)
    )


def _eli_v13_forced_identity_question(text: object) -> bool:
    low = str(text or "").lower()
    return bool(
        ("who are you" in low and "who am i" in low)
        or ("i am not eli" in low and "you are eli" in low)
        or ("answer the question" in low and "you are eli" in low)
    )





def _eli_v14_context_window():
    try:
        from eli.cognition.gguf_inference import context_window
        return context_window() or "auto"
    except Exception:
        return "auto"


def _eli_v14_runtime_data() -> dict:
    root = _project_root()
    snap = _runtime_snapshot()
    settings = _eli_settings_v2()

    configured = {
        "provider": settings.get("provider") or settings.get("llm_provider") or "custom_gguf",
        "model_path": settings.get("model_path") or settings.get("gguf_model_path") or settings.get("ollama_model") or snap.get("model_path") or "unconfigured",
        "n_ctx": settings.get("n_ctx") or settings.get("ctx") or settings.get("context_size") or _eli_v14_context_window(),
        "n_gpu_layers": settings.get("n_gpu_layers") or settings.get("gpu_layers") or "unknown",
        "n_threads": settings.get("n_threads") or settings.get("threads") or 4,
        "batch_size": settings.get("batch_size") or settings.get("n_batch") or 512,
        "max_tokens": settings.get("max_tokens") or 512,
    }

    effective = {
        "n_ctx": snap.get("n_ctx") or snap.get("ctx") or snap.get("context_size") or configured["n_ctx"],
        "n_gpu_layers": snap.get("n_gpu_layers") or snap.get("gpu_layers") or configured["n_gpu_layers"],
        "n_threads": snap.get("n_threads") or snap.get("threads") or configured["n_threads"],
        "n_batch": snap.get("n_batch") or snap.get("batch_size") or configured["batch_size"],
    }

    return {
        "project_root": str(root),
        "python": ".".join(map(str, __import__("sys").version_info[:3])),
        "platform": __import__("sys").platform,
        "configured": configured,
        "effective": effective,
        "gpu": _describe_gpus(),
    }


def _eli_v14_name_tokens() -> set[str]:
    tokens = set()

    try:
        u = getpass.getuser()
        if u:
            tokens.add(u)
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    try:
        host = socket.gethostname()
        if host:
            for part in re.split(r"[^A-Za-z0-9]+", host):
                if len(part) >= 3:
                    tokens.add(part)
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    db = _eli_v8_db_paths()[0]
    try:
        if db.exists():
            con = _eli_ro_connect(db)
            cur = con.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='memories'")
            if cur.fetchone():
                cols = [r[1] for r in cur.execute("PRAGMA table_info(memories)").fetchall()]
                wanted = [c for c in ("text", "content", "value") if c in cols]
                if wanted:
                    expr = " || ' ' || ".join([f"COALESCE({c}, '')" for c in wanted])
                    for (row_text,) in cur.execute(f"SELECT {expr} FROM memories ORDER BY rowid DESC LIMIT 500"):
                        s = str(row_text or "")
                        for pat in (
                            r"\bpreferred name\s*(?:is|:)\s*([A-Z][A-Za-z0-9_. -]{1,40})",
                            r"\buser'?s name\s*(?:is|:)\s*([A-Z][A-Za-z0-9_. -]{1,40})",
                            r"\bname\s*:\s*([A-Z][A-Za-z0-9_. -]{1,40})",
                        ):
                            m = re.search(pat, s, flags=re.I)
                            if m:
                                for part in re.split(r"[^A-Za-z0-9]+", m.group(1).strip()):
                                    if len(part) >= 3:
                                        tokens.add(part)
            con.close()
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    reject = {
        "user", "local", "home", "desktop", "eli", "eli_v2_0", "root", "python",
        "linux", "model", "runtime", "assistant", "installation", "the",
        "and", "you", "your", "this", "that", "preferred", "name",
    }

    return {t for t in tokens if t and t.lower() not in reject and len(t) >= 3}


def _eli_v14_redact(text: object) -> str:
    s = str(text or "")

    s = re.sub(r"/home/[^/\s]+", "/home/<user>", s)

    s = re.sub(r"\b[A-Za-z0-9_.-]+@[A-Za-z0-9_.-]+(?=[:\s])", "<user>@<host>", s)

    for token in sorted(_eli_v14_name_tokens(), key=len, reverse=True):
        s = re.sub(
            rf"\b{re.escape(token)}\b",
            "the local user",
            s,
            flags=re.I,
        )

    s = s.replace("You are <user> local user.", "You are the local user of this installation.")
    s = s.replace("You are <user>.", "You are the local user of this installation.")
    s = s.replace("<user> local assistant", "the local assistant")
    s = s.replace("<user> grounded", "the grounded")
    s = s.replace("<user> loaded", "the loaded")
    s = s.replace("<user> important", "The important")
    s = s.replace("<user> configuration", "the configuration")
    s = s.replace("<user> actual", "the actual")
    s = s.replace("<user> loader", "the loader")
    s = s.replace("<user> larger", "the larger")
    s = s.replace("<user> llama", "the llama")
    s = s.replace("<user> working", "the working")
    s = s.replace("<user> effective", "the effective")
    s = s.replace("of this installation. of this installation.", "of this installation.")

    s = re.sub(
        r"\bYou are ELI\b",
        "You are the local user of this installation",
        s,
        flags=re.I,
    )

    return s.strip()


def _eli_v14_quick_runtime_answer() -> str:
    d = _eli_v14_runtime_data()
    c = d["configured"]
    e = d["effective"]
    return _eli_v14_redact(json.dumps(
        {
            "surface": "runtime_evidence",
            "configured": c,
            "effective": e,
            "gpu": d["gpu"],
        },
        ensure_ascii=False,
        default=str,
        indent=2,
    ))


def _eli_v14_persona_runtime_answer(mode_label: str = "") -> str:
    d = _eli_v14_runtime_data()
    c = d["configured"]
    e = d["effective"]
    return _eli_v14_redact(json.dumps(
        {
            "surface": "identity_runtime_evidence",
            "identity": {
                "name": "ELI",
                "grounding_sources": ["persona", "memory", "runtime_state", "local_files"],
            },
            "configured": c,
            "effective": e,
            "gpu": d["gpu"],
            "host": {
                "project_root": d["project_root"],
                "python": d["python"],
                "platform": d["platform"],
            },
        },
        ensure_ascii=False,
        default=str,
        indent=2,
    ))


def _eli_v14_identity_answer(mode_label: str = "") -> str:
    return _eli_v14_redact(json.dumps(
        {
            "surface": "identity_evidence",
            "identity": {
                "name": "ELI",
                "grounding_sources": ["persona", "memory", "runtime_state", "local_files"],
            },
            "mode": str(mode_label or ""),
        },
        ensure_ascii=False,
        default=str,
        indent=2,
    ))


GROUNDED_ACTIONS = {
    "SELF_REPORT",
    "RUNTIME_AUDIT",
    "IMPORT_AUDIT",
    "RESOLVE_RUNTIME_PATHS",
    "GUI_RUNTIME_AUDIT",
    "EXPLAIN_MEMORY_RUNTIME",
    "MEMORY_STATUS",
    "PERSONAL_MEMORY_DEEP_EXPLAIN",
    "EXPLAIN_COGNITION_RUNTIME",
    "EXPLAIN_LAST_RESPONSE",
}


_INTERNALS_WORDS = ("internally", "which files", "db tables", "which functions", "memory system works")


def _redact(text: str) -> str:
    """The person's identity and this machine's own names and paths taken out of an answer."""
    return _eli_v14_redact(_eli_v13_safe_redact(_eli_v12_redact(_eli_v11_redact_user_identity(text))))


def _profile_answer(mode_label: str = "") -> str:
    """What local memory holds about the person, without the facts that identify them; an identity heading left
    with no fact under it goes too."""
    lines = _eli_v11_strip_identity_facts(_eli_v10_personal_memory_answer(mode_label=mode_label).splitlines())
    kept, skipping = [], False
    for i, line in enumerate(lines):
        if line.strip().lower() == "## identity":
            following = next((n for n in lines[i + 1:i + 5] if n.startswith(("- ", "## "))), "")
            if not following.startswith("- "):
                skipping = True
                continue
        if skipping:
            if not line.startswith("## "):
                continue
            skipping = False
        kept.append(line)
    rendered = "\n".join(kept).strip()
    return rendered if "- " in rendered else rendered + "\n\nNo durable non-identifying profile facts were available yet."


def _answer(a: str, args, text: str, mode_label: str) -> str:
    if a == "PERSONAL_MEMORY_DEEP_EXPLAIN" and not any(
            w in str(args.get("question") or text or "").lower() for w in _INTERNALS_WORDS):
        return _profile_answer(mode_label)
    if a in {"EXPLAIN_MEMORY_RUNTIME", "MEMORY_STATUS", "PERSONAL_MEMORY_DEEP_EXPLAIN"}:
        if _eli_wants_personal_memory_v2(text):
            return _eli_personal_memory_answer_v2(mode_label)
        return _eli_memory_internals_v2()
    if a == "RUNTIME_AUDIT":
        return _eli_runtime_audit_v2()
    if a == "EXPLAIN_COGNITION_RUNTIME":
        return _eli_cognition_pipeline_v2(str(args.get("diagnostic_focus") or ""))
    if a == "EXPLAIN_LAST_RESPONSE":
        return _eli_last_response_confidence_v2(mode_label)
    return json.dumps({"surface": "missing_deterministic_renderer", "action": a},
                      ensure_ascii=False, default=str, indent=2)


def render_action(action, args=None, user_input="", mode_label=""):
    """ELI's grounded answer for `action`, from its own state and no model: who it is and what it runs on for
    SELF_REPORT and any question of who it is; what memory holds, or how it works; the runtime audit; the
    cognition pipeline; the last reply's confidence. Anything else is {"surface": "missing_deterministic_renderer"}
    for the caller to answer, and so is a renderer that fails, with the failure logged."""
    a = str(action or "").upper().strip()
    text = str(user_input or "")
    mode = str(mode_label or "")
    if a == "SELF_REPORT" or _eli_v13_forced_identity_question(text):
        if _eli_v13_is_runtime_question(text):
            return _eli_v14_quick_runtime_answer() if _is_quick_mode(mode) else _eli_v14_persona_runtime_answer(mode)
        return _eli_v14_identity_answer(mode)
    try:
        return _redact(_answer(a, args or {}, text, mode))
    except Exception:
        log.warning("grounded answer for %s failed; left to the caller", a, exc_info=True)
        return json.dumps({"surface": "missing_deterministic_renderer", "action": a},
                          ensure_ascii=False, default=str, indent=2)
