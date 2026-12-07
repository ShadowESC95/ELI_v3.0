# ELI v3 — architecture map

**Read this before adding anything.** Measured from the **v3** tree at
3.0.186 — not v2 monolith numbers.

> Cognition policy matches v2.3.44+ (gradient
> orchestrator, shared retrieval, S01–S12). Layout differs: decomposed
> `kernel/stages/`, `gui/main_window/`, `execution/effectors/`.

---

## 1. Scale (measured)

| | |
|---|---|
| `eli/` Python | **237,158 lines** · **638 modules** |
| `api/server.py` | **5,747 lines** (FastAPI web app + dashboard) |
| `capability_manifest.json` | **242** total actions |
| Doc-routable (`routable` ∨ `in_supported_list`) | **230** |
| Executor `SUPPORTED_ACTIONS` | **224** |
| Router-routable (`routable` flag) | **200** |
| User data dir (installed or packaged) | `~/.local/share/ELI_v3` (Linux) · `%LOCALAPPDATA%/ELI_v3` · `~/Library/Application Support/ELI_v3` |

v2 and v3 share cognition **policy** but not layout: v2 keeps larger monolith
files (`engine.py` ~15k, GUI god-file ~12k); v3 decomposes those into packages.

---

## 2. Packages, by weight (v3)

| package | files | lines | notes |
|---|---:|---:|---|
| `eli/runtime/` | 105 | 41,096 | grounding, evidence, devices |
| `eli/execution/` | 76 | 30,584 | router, executor, **40 effector modules** (199 registered actions) |
| `eli/gui/` | 62 | 28,330 | **`main_window/`** + **`labs/`** |
| `eli/cognition/` | 58 | 28,075 | bus, orchestrator, inference |
| `eli/kernel/` | 23 | 18,115 | engine + **`stages/`** + pipeline_trace |
| `eli/perception/` | 36 | 15,388 | STT, TTS, vision, gaze |
| `eli/core/` | 36 | 14,149 | config, netguard, paths, load plan |
| `eli/memory/` | 13 | 11,145 | memory.py + **retrieval.py**, claims, document index |
| `eli/world/` | 38 | 8,246 | world, building, games, the feed a body reads |
| `eli/plugins/` | 33 | 6,337 | bundled plugins |
| `eli/tools/` | 25 | 5,911 | image engine, registry |
| `eli/planning/` | 22 | 5,004 | proactive, habits |
| `eli/licensing/` | 26 | 4,709 | licence keys, trial, tiers, activation |
| `eli/learning/` | 14 | 4,111 | LoRA pipeline |
| `eli/integrations/` | 15 | 4,062 | Ollama, MCP, media |
| `eli/coding/` | 15 | 2,800 | CodeAgent |
| `eli/utils/` | 5 | 2,559 | platform compatibility |
| `eli/setup/` | 9 | 1,922 | the setup wizard and hardware policy |

Largest single modules:

```
 7,795  eli/kernel/engine.py
 7,260  eli/execution/executor_enhanced.py
 7,012  eli/execution/router_enhanced.py
 5,218  eli/memory/memory.py
 3,593  eli/cognition/agent_bus.py
 3,380  eli/cognition/gguf_inference.py
```

GUI is **not** one file — see `eli/gui/main_window/` (~12.3k LOC) and
`eli/gui/labs/` (~5.6k LOC).

---

## 3. How one turn flows

The same cognition policy as v2 — see `blueprints/orchestration_and_agents.md`. The router reads
every message with the command parser first (commands, questions about the runtime, questions that
ask for a report) and its word rules after; see `blueprints/architecture.md`.

```
user text → router_enhanced → kernel/engine.py (+ kernel/stages/)
  S01 … S12 via pipeline_trace.py
  S06: retrieve_for_turn() + dispatch_specialists()
  S12: learning_coordinator.finalize_turn()
→ output governor → response
```

---

## 4. v3-only surfaces (not in v2 docs)

| surface | where |
|---|---|
| Effector registry | `eli/execution/effectors/` (each module loads on its own; `effectors.failed()` lists any that did not) |
| Decomposed engine stages | `eli/kernel/stages/` |
| Decomposed GUI | `eli/gui/main_window/`, `eli/gui/labs/` |
| MCP host + client | `eli/integrations/mcp/`, `blueprints/mcp.md` |
| Editions / licensing / bundles | `eli/editions/`, `eli/licensing/`, `eli/bundles/` (see `docs/BUNDLES.md`) |
| World feed for a body (ELI VR) | `eli/world/spatial_feed.py`, `docs/EMBODIMENT.md` |

---

## Keeping this honest

```bash
python3 scripts/audit_v3_doc_stats.py
python3 -m eli.tools.registry.capability_updater   # manifest + capabilities_and_actions.md
```

If a number here disagrees with the tree, the tree wins — update this file.
