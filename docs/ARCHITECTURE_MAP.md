# ELI v3 — architecture map

**Read this before adding anything.** Measured from the **v3** tree at
3.0.202; the sizes are kept by `tools/refresh_doc_metrics.py`.

> The layout is v3's own: `kernel/stages/`, `gui/main_window/`, `execution/effectors/`, `execution/routing/`.

---

## 1. Scale (measured)

| | |
|---|---|
| `eli/` Python | **216,161 lines** · **663 modules** |
| `api/server.py` | **5,831 lines** (FastAPI web app + dashboard) |
| `capability_manifest.json` | **246** total actions |
| Doc-routable (`routable` ∨ `in_supported_list`) | **246** |
| Executor `SUPPORTED_ACTIONS` | **245** |
| Router-routable (`routable` flag) | **215** |
| User data dir (installed or packaged) | `~/.local/share/ELI_v3` (Linux) · `%LOCALAPPDATA%/ELI_v3` · `~/Library/Application Support/ELI_v3` |

---

## 2. Packages, by weight (v3)

| package | files | lines | notes |
|---|---:|---:|---|
| `eli/runtime/` | 102 | 35,897 | grounding, evidence, devices |
| `eli/execution/` | 97 | 23,427 | router, executor, **43 effector modules** (229 registered actions) |
| `eli/gui/` | 66 | 26,919 | **`main_window/`** + **`labs/`** |
| `eli/cognition/` | 57 | 26,698 | bus, orchestrator, inference |
| `eli/kernel/` | 23 | 14,854 | engine + **`stages/`** + pipeline_trace |
| `eli/perception/` | 36 | 14,962 | STT, TTS, vision, gaze |
| `eli/core/` | 38 | 13,635 | config, netguard, paths, load plan |
| `eli/memory/` | 12 | 10,324 | memory.py + **retrieval.py**, claims, document index |
| `eli/world/` | 36 | 7,919 | world, building, games, the feed a body reads |
| `eli/plugins/` | 33 | 6,115 | bundled plugins |
| `eli/tools/` | 25 | 5,948 | image engine, registry |
| `eli/planning/` | 22 | 5,403 | proactive, habits |
| `eli/licensing/` | 26 | 4,657 | licence keys, trial, tiers, activation |
| `eli/learning/` | 12 | 3,454 | LoRA pipeline |
| `eli/integrations/` | 18 | 4,145 | Ollama, MCP, media |
| `eli/coding/` | 14 | 2,453 | CodeAgent |
| `eli/utils/` | 7 | 2,869 | platform compatibility |
| `eli/system/` | 4 | 2,002 | opening and controlling programs, named files |
| `eli/setup/` | 8 | 1,223 | the setup wizard and hardware policy |
| `eli/bundles/` | 4 | 969 | ELI's other products, found and opened |
| `eli/body/` | 3 | 911 | the body map: ELI's own code and the machine |
| `eli/onboarding/` | 2 | 669 | the first questions to a new user |
| `eli/contracts/` | 2 | 176 | typed runtime status |
| `eli/editions/` | 11 | 147 | edition packs |

Largest single modules:

```
 5,247  eli/kernel/engine.py
 4,246  eli/execution/executor_enhanced.py
    11  eli/execution/router_enhanced.py
 4,612  eli/memory/memory.py
 3,445  eli/cognition/agent_bus.py
 3,417  eli/cognition/gguf_inference.py
```

The window is `eli/gui/main_window/` (11.0k lines) and `eli/gui/labs/` (5.3k).

---

## 3. How one turn flows

The router reads every message with the command parser first, then with a reader for each kind of thing, then with
what ELI has learned from this user, then with the intent model (`blueprints/architecture.md`, §4).

```
user text → router_enhanced → kernel/engine.py (+ kernel/stages/)
  S01 … S12 via pipeline_trace.py
  S06: retrieve_for_turn() + dispatch_specialists()
  S12: learning_coordinator.finalize_turn()
→ output governor → response
```

---

## 4. Where the larger parts are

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
python3 tools/refresh_doc_metrics.py               # sizes, counts and the tables in every living document
python3 -m eli.tools.registry.capability_updater   # manifest + capabilities_and_actions.md
```

If a number here disagrees with the tree, the tree wins — update this file.
