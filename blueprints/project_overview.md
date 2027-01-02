# ELI — Full Project Breakdown & Assessment

> Every CHAT mode runs the gradient
> orchestrator, retrieval is shared in `eli/memory/retrieval.py`, memory is governed by a
> storage policy (`eli/memory/policy.py`), and the S01–S12 pipeline is traced canonically.
> Installers are CI-launch-tested and published on
> [GitHub Releases](https://github.com/ShadowESC95/ELI_v3.0/releases).

A grounded read of the whole project: what ELI is, its scale and shape, the architecture
layer by layer, where it is strong, where it is weak (with measured numbers), and what
would help most. Companion to `orchestration_and_agents.md` (agent and bus detail).

> The sizes below are kept by `tools/refresh_doc_metrics.py`, the counts by the capability manifest. What is said in
> words was checked against the code it describes.

---

## 1. What ELI is

A **local-first, model-agnostic personal AI**: no cloud, no telemetry, offline by default and
hard-gated at the socket boundary. Internet access is an owner-controlled, monitored opt-in;
one-time opt-in model downloads are the only network event unless the owner enables the
Internet toggle. It bundles GGUF inference (llama.cpp), a PySide6 desktop GUI, persistent
SQLite + FTS5 + FAISS memory, a knowledge graph, a 12-stage cognitive pipeline with a
parallel 15-agent bus, a deterministic grounding and evidence layer that fights
confabulation, local vision (any model with its projector), TTS and STT, OS control, a
plugin system, a proactive daemon, and a LoRA self-training loop.

It also has a second front end: a self-hosted **FastAPI web app and dashboard PWA**
(`api/server.py`): chat, a live telemetry dashboard, ELI's own MQTT smart-home (rooms,
scenes, automations), multi-user roles (admin, member, viewer), a hash-chained audit trail,
shared research corpora, browser voice and the monitored Internet toggle. It is launchable
in-process from the desktop GUI.

## 2. Scale and shape

**215,951 lines across 684 Python files** in `eli/`, plus `api/server.py` (5,801 lines with
an embedded dashboard) and **649 test files** under `tests/`.

| Subsystem | Lines | Files | Role |
|---|---:|---:|---|
| `gui/` | 25.2k | 73 | PySide6 desktop app: `main_window/` mixins, `labs/`, panels, tabs |
| `execution/` | 23.7k | 101 | `routing/` reads a message, `effectors/` carry the actions out |
| `runtime/` | 36.0k | 103 | grounding, evidence, introspection, surfaces, daemons |
| `cognition/` | 26.7k | 57 | agent bus, orchestrator, inference, persona, modes |
| `kernel/` | 14.8k | 23 | the engine composed from `stages/` mixins, pipeline tracing |
| `core/` | 13.7k | 39 | paths, settings, hardware profile |
| `perception/` | 14.9k | 36 | vision, STT, TTS, OS control |
| `memory/` | 10.7k | 14 | SQLite, FTS5, FAISS, knowledge graph, storage policy |
| `tools/` | 5.9k | 25 | image engine, news, registry |
| `plugins/` | 6.1k | 33 | plugin manager, marketplace client |
| `planning/` | 5.6k | 24 | proactive daemon, habits, queues |
| `learning/` | 3.5k | 12 | LoRA self-training |
| `integrations/` | 4.0k | 18 | Ollama, MCP, cross-platform media |
| `coding/` | 2.6k | 16 | the coding agent |
| `setup/`, `utils/`, `licensing/`, `world/`, `system/`, `contracts/`, `onboarding/`, `editions/`, `cli/`, top level | 10.8k | 94 | installer, helpers, licensing, world model, portable control |

**The largest files:** `engine.py`
(5.2k, with another 8.1k in its stage mixins), `executor_enhanced.py` (4.3k), `routing/command_parser.py` (2.0k),
`api/server.py` (5.8k) and `memory/memory.py` (4.6k). Next tier: `agent_bus.py` (3.4k), `gguf_inference.py` (3.5k),
`hardware_profile.py` (2.9k), `gui/labs/report_tab.py` (3.1k).

## 3. Architecture, layer by layer

- **Boot and hardware**: `core/hardware_profile.py` and `core/startup_hardware_optimizer.py`
  fit context, GPU layers and batch to whatever model and GPU are present. One fit
  calculation is shared by the loader and the start-up window; the fit priority
  (balanced, max GPU, max context) is a setting.
- **Routing**: `execution/routing/` reads a message with the command parser first, then a reader for
  each kind of thing, then what ELI has learned from the user's own requests, then a grammar-held
  intent model, resolving to one of **248 manifest capabilities**
  (217 routable, 247 in the executor's supported list, 248 in either). The full reference
  with activation phrases is `capabilities_and_actions.md`.
- **Orchestration**: `kernel/engine.py` runs the gradient orchestrator for all CHAT modes
  (Quick is light, Expert is deep); `dispatch_specialists()` composes the 15-agent
  `cognition/agent_bus.py` after shared retrieval. The bus is a fallback if orchestration
  fails. See `orchestration_and_agents.md`.
- **Inference**: `cognition/gguf_inference.py` resolves the model path from environment and
  settings (no baked model), serialises calls behind a lock, supports a live runtime
  override, and hot-swaps with vision models. Model family and chat template come from GGUF
  metadata (`model_identity.py`).
- **Memory**: `memory/retrieval.py` owns turn retrieval (a question naming a period is
  filtered by date first); `memory/memory.py` is the SQLite, FTS5, FAISS and knowledge
  graph foundation; `memory/policy.py` decides what is stored, merged, decayed and
  archived (`memory.md`).
- **Grounding and evidence**: `evidence_ledger.py`, `evidence_arbitration.py`, `control_contracts.py`,
  `grounded_remediation.py` and `cognition/output_governor.py`: a layered, deterministic
  anti-confabulation system around the probabilistic model.
- **Security**: `runtime/security.py` `SecurityManager` with a fail-closed shell gate
  (`ELI_ALLOWED_CMDS` or the Full Control toggle; unset means blocked), path allow-roots
  (`ELI_ALLOW_ROOTS`), an app allowlist, a SHA-256 custom-agent trust registry
  (`cognition/agent_trust.py`, stored in `config/trusted_agents.json`), SQL identifier
  validation in `memory/memory.py`, and prompt-injection screening in the engine.
- **Self-model**: `cognition/reasoning_modes.py`: `quick`, `fast` and `balanced` all fast-path
  to quick, plus four private modes (`chain_of_thought`, `self_consistency`,
  `tree_of_thoughts`, `constitutional_ai`). Persona overlay, `runtime/self_improvement.py`
  and LoRA self-training (`learning/`).

## 4. What is genuinely strong

1. **The grounding and evidence layer.** Deterministic evidence gating around a
   probabilistic model, developed to a high degree.
2. **Local and model-agnostic.** No call-home, hardware-adaptive, swappable models.
3. **Fail-closed security.** Shell blocked by default, hash-gated custom agents, path and
   app allowlists.
4. **Breadth, integrated.** Vision, voice, OS control, memory, knowledge graph, plugins and
   self-training in one pipeline.
5. **A large safety net.** 649 test files; the structural tests catch broken
   imports, stale action lists and unpinned routes.

## 5. Where it is weak (measured)

1. **Swallowed errors.** 3,763 handlers catch `Exception` (most log at debug level), 2 are
   bare `except:`, and 175 are a lone `pass`. A ratchet test
   (`tests/claims/test_no_silent_swallow.py`) stops the silent count rising.
2. **Large files.** The engine, `memory.py` and what is left in the executor (a ladder of actions) are
   long: a change in one place can touch another, and testing a part alone is hard.
3. **Overlap in `runtime/`.** Many `personal_memory_*`, `*_surface` and `*_response` modules
   do neighbouring grounding work.
4. **Network containment is Python-level.** There is no eBPF, seccomp, landlock, namespace or
   firewall integration. The socket guard covers in-process code only; anything that spawns
   a subprocess (MCP servers, `pip`, generated scripts) is outside it.

## 6. Verdict

**In ambition and in specific subsystems, ELI is ahead of most open local-assistant
projects:** the grounding layer, the fully local model-agnostic design and the integrated
multimodal agent. **In engineering discipline it is not finished:** the swallowed
exceptions, the large files and the overlapping modules separate an extraordinarily
ambitious solo project from software others can build on. The gap is subtraction and
observability, not more features.

## 7. Highest-leverage work

1. **Make swallowed errors observable.** Replace blanket `except Exception: pass` with scoped
   types and a single structured error log, keeping graceful degradation.
2. **Split the largest files** along their natural seams (what the executor still answers itself into
   `effectors/`; the engine and `memory.py` into modules).
3. **Fold overlapping `runtime/` surfaces** into a handful of well-named modules.

## 8. Honest limits that are by design

- Refusing to claim more than was checked: a scanner engine that could not run never counts
  as a pass and the verdict says coverage was partial; an unsigned plugin is reported as
  unverified; ELI never says a community plugin is safe; the training tab says the live model
  has not changed until the adapter is merged; the MCP screens state that the network guard
  cannot contain a child process.
- Plugins are declared, verified, scanned and permission-gated; custom agents carry a
  specification and a provenance-carrying trust chain; the LoRA trainer has a human review
  gate.
