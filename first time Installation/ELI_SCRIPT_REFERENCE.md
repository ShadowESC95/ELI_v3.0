# ELI v3's scripts

Every script, what it is for, and the settings read from the environment. For someone who installs ELI,
[INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md) is enough; the options of `eli` itself are in
`blueprints/commands_and_installers.md`.

## Installing

| Script | What it does |
|---|---|
| `scripts/eli_setup.sh` | The set-up in a window; without a display, the same in the terminal. In the Linux package: `ELI_Setup.sh`, `INSTALL_ELI.sh`. `scripts/install_eli.sh` and `scripts/eli_one_click_setup.sh` are older names that lead to it |
| `install.sh`, `install.ps1` (`install.bat`) | The installer itself, which the window runs once: Linux and macOS, Windows. Options and steps: `blueprints/installation.md` |
| `scripts/install_android.sh` | Android in Termux: no window, on the processor |
| `scripts/safe_install_linux.sh` | A stricter Linux install: new environment, new token and signing key, cautious settings, then the security tests. `--skip-deps`, `--gpu`, `--cpu-only` |
| `scripts/eli_env.py` | Finds, makes and mends the Python ELI runs on, and installs PyTorch and the engine |
| `python -m eli.setup` | The set-up's window: `--full-install`, `--run-remaining`, `--wizard`, `--launch`, `--status` |
| `python -m eli.core.init_data` | Makes the databases that are missing, empty |
| `python -m eli.core.model_download` | Models: `--list`, `--auto`, `--choose`, `--aux`, or a model's key |
| `python -m eli.runtime.voice_assets` | The voice and speech input |

## Starting

| Script | What it does |
|---|---|
| `eli.sh`, `eli.bat` | Starts ELI and nothing else |
| `scripts/eli_startup.sh` (`RUN_ELI.sh` in the package) | Installs first where that was not done, mends the engine, starts ELI and keeps a log. `--setup`, `--no-setup`, `--trace`, `--safe-mode`, `--no-log`, `--with-github-assets`, `--repo`, `--tag` |
| `scripts/eli_launch.sh` | `gui`, `serve` or `both` |
| `scripts/eli_serve.sh`, `eli_serve.ps1` | The server and web page: `--lan`, `--https`, `--port`, `--token` |
| `scripts/run_eli_repo_venv.sh` | Starts a checkout with its own environment |

## The menu, the command, and taking ELI out

| Script | What it does |
|---|---|
| `scripts/install_desktop_apps.sh`, `.ps1` | The entries in the applications menu. Run it again after moving ELI's folder |
| `scripts/install_eli_command.sh` | The `eli-v3` command: `--name`, `--bin-dir`, `--force` |
| `scripts/fix_eli_desktop_icons.sh` | Icons that point at a folder that is gone |
| `scripts/fix_eli_shell_env.sh` | A shell where `eli-v3` or ELI's settings point at another folder |
| `scripts/eli_uninstall.sh`, `uninstall.ps1` | Takes ELI out. `--yes` asks nothing and keeps the folder, `--purge` deletes it with everything in it |
| `scripts/purge_legacy_eli.sh` | Takes out the old system-wide package (as root): `--yes`, `--dry-run` |

`scripts/eli_isolate_env.sh` and `scripts/eli_term.sh` are used by the others: one keeps other ELI versions' settings
out, one opens a terminal for a menu entry.

## Making releases

GitHub makes them: `docs/RELEASE_PIPELINE.md`.

| Script | What it does |
|---|---|
| `build_packages.sh` | Any of the packages, by name: `wheel`, `wheelhouse`, `wheelhouse-arm64`, `deb`, `appimage`, `macos`, `windows`, `windows-lean`, `windows-arm64`, `windows-arm64-lean` |
| `scripts/package_desktop_app.sh` | The Linux source package: `--with-assets`, `--skip-wheel` |
| `scripts/package_eli_release.sh` | Wheel and sdist |
| `packaging/linux/build-appimage-pyinstaller.sh` | The AppImage of the release, from `pyinstaller ELI.spec` |
| `packaging/linux/build-appimage.sh` | An AppImage around the source package |
| `packaging/debian/build-deb.sh` | The `.deb`. `packaging/linux/per_user_install.sh` gives each user a copy to write in, and updates it |
| `packaging/macos/build-dmg.sh`, `open_check.sh` | The `.dmg`; opens the finished file as a user does |
| `packaging/windows/build-windows.ps1` | A Setup.exe around the Windows source package |
| `packaging/pyinstaller/eli_entry.py` | What an installed app starts with: the window, `--server`, `--selftest`, `--license`, `--integrate`, `--uninstall`, `--fresh-start` |
| `packaging/pyinstaller/eli_gpu_pack.py` | The engine for the graphics card in an installed app: `ELI --install-gpu-pack [--vulkan\|--cuda] [--force]` |
| `scripts/create_github_asset_archives.sh`, `upload_github_assets.sh`, `restore_github_assets.sh`, `restore_github_asset_files.py` | A release of models of your own, and back again. `scripts/asset_release_policy.py` says what may go in one |

## Tests, reports and documents

| Script | What it does |
|---|---|
| `run_tests.sh` | ELI's tests: `full`, `claims`, `imports`, `fast`, `html` |
| `eli_diagnose.sh` | How three messages are read and which actions ELI has. Changes nothing. `scripts/eli_env.py hardware` and `status` report on the computer and the installation |
| `scripts/coverage_full.sh` | What the tests cover |
| `scripts/generate_blueprint_pdfs.sh`, `generate_all_blueprint_pdfs.sh`, `pdf_look.sh` | The manuals as PDFs; every blueprint's PDF; the fonts and symbols both use |
| `scripts/install_git_hooks.sh`, `new_worktree.sh` | For working on ELI's code: the commit checks; a second checkout |

## Environment variables

### Folders (every launcher sets them)

| Variable | Default | Purpose |
|----------|---------|---------|
| `ELI_PROJECT_ROOT` | Script/repo directory | Canonical install root |
| `ELI_DATA_DIR` | `$ROOT/artifacts` | Runtime data, DBs, logs |
| `ELI_CONFIG_DIR` | `$ROOT/config` | settings.json, secrets |
| `ELI_MODELS_DIR` | `$ROOT/models` | GGUF models, embeddings |
| `ELI_CACHE_DIR` | `$ROOT/cache` | Transient cache |
| `PYTHONPATH` | `$ROOT` | Source tree on path for dev/portable |

### The model and the graphics card

| Variable | Purpose |
|----------|---------|
| `ELI_MODEL_PATH` / `ELI_GGUF_MODEL_PATH` | Override model file (launchers often unset these to force picker) |
| `ELI_MODEL_TRAIN_CTX` | Override training context from GGUF metadata |
| `ELI_FORCE_CTX` | Force context window size |
| `ELI_FORCE_GPU_LAYERS` | Force GPU layer count (absolute override) |
| `ELI_CTX_FRACTION` | Fraction of VRAM/RAM for context (default 0.9) |
| `ELI_TARGET_BATCH` | Tokens read in one go, from the start-up window |
| `ELI_FIT_PRIORITY` | What the load keeps first: `balanced`, `max_gpu`, `max_ctx` |
| `ELI_VRAM_RESERVE_MB` | Graphics memory kept free beyond what the model takes |
| `ELI_RAM_BUDGET_PERCENT` | Share of the free memory a model may use |
| `ELI_MOE_EXPERT_OFFLOAD` | Experts kept in memory: `auto`, `all`, `off` |
| `ELI_LOAD_PROBE` / `ELI_LOAD_PROBE_TIMEOUT` | Model load probe enable/timeout |
| `ELI_MODEL_THINK` | Thinking for compatible models: `1` turns it on; unset or `0` leaves it off (the Think toggle sets it) |

### The server

| Variable | Purpose |
|----------|---------|
| `ELI_API_HOST` | Bind address (127.0.0.1 or 0.0.0.0) |
| `ELI_API_PORT` | HTTP port (default from settings or 8081) |
| `ELI_API_TOKEN` | LAN access token |
| `ELI_API_HTTPS` | Enable HTTPS voice port |
| `ELI_API_ALLOW_TOKENLESS` | Disable token requirement (safe install sets 0) |

### Voice

| Variable | Purpose |
|----------|---------|
| `ELI_MIC_DEVICE_INDEX` | Audio input device |
| `ELI_STT_ENERGY_THRESHOLD` | How loud speech must be, when sensitivity is not automatic |
| `ELI_STT_ALLOW_DIRECT_CHAT` | Wake-word bypass |
| `ELI_TTS_MAX_RESPONSE_CHARS` | TTS length cap |

### Installing, releases and tests

| Variable | Purpose |
|----------|---------|
| `ELI_INSTALL_ROOT` | AppImage/deb copy target (`~/.local/share/ELI_v3`) |
| `ELI_APPIMAGE_FORCE_SYNC` | Force AppImage tree re-sync |
| `ELI_ASSET_RELEASE_TAG` | Tag of an asset release of your own (default `local-assets-v3.0`; ELI publishes none) |
| `GITHUB_REPOSITORY` | Asset repo (default `ShadowESC95/ELI_v3.0`) |
| `ELI_PIPELINE_TRACE` | Enable pipeline tracing |
| `ELI_SAFE_MODE` / `ELI_DISABLE_PROACTIVE` | Disable proactive startup hooks |
| `SKIP_TESTS` / `SKIP_COMPILE` | Release build pre-flight skips |
| `ELI_INSTALLER_UNATTENDED` | Windows install.bat skip pause |
| `ELI_ALLOWED_CMDS` | Shell command allowlist (security) |
| `ELI_BROWSER` | Preferred browser for media control |
| `ELI_MODEL_CATALOG` | Override model download catalog JSON |
| `ELI_CUSTOM_AGENTS_DIR` | Custom agent storage |
| `ELI_BIN_DIR` / `ELI_COMMAND_NAME` | Terminal command install location/name |
| `ELI_COVERAGE_MODEL` | Model path for coverage lane 3 |
| `ELI_ARTIFACTS_DIR` | Override artifacts for isolated tests |
| `CUDACXX` / `CMAKE_ARGS` | llama-cpp build overrides |
| `PYTHON` | Python binary for install.sh |

## `eli/` Package Map

The `eli/` package: **674 Python modules** in **26 packages**, each with what its file says it is for.

### `eli/` itself

- `__init__.py`: ELI.
- `__main__.py`: Console entry point: `python -m eli`, which eli.sh, eli.bat and scripts/eli_launch.sh run, and the `eli`, `eli-v3` and `eli-cli` commands (console_main).

### `body/` (3)

- `body/__init__.py`: What ELI knows of its own body: its code, down to each function and what it uses (source.py), and the machine it lives on, down to each part, program and service (machine.py).
- `body/machine.py`: The machine ELI lives on, known down to each part: the computer and what is built into it or plugged in, its drives and network connections, the programs installed and the services running.
- `body/source.py`: ELI's own code, known down to each function: where it is, what it is for, what it uses and what uses it, and what has changed in it.

### `brain/` (1)

- `brain/agents/custom/__init__.py`: Package marker.

### `bundles/` (4)

- `bundles/__init__.py`: Bundles: separate ELI applications that run on ELI v3's core in their own window.
- `bundles/chooser.py`: At start-up, when bundles are installed: open ELI v3, or one of them, in its place.
- `bundles/core_server.py`: ELI's local server, for a bundle that reaches the core over it.
- `bundles/shared_memory.py`: What ELI's other applications share with ELI: one database for each, beside ELI's own memory.

### `cli/` (2)

- `cli/__init__.py`: Package marker.
- `cli/headless.py`: Headless terminal REPL for ELI v3.

### `coding/` (16)

- `coding/__init__.py`: ELI coding agent: code generation, analysis and repair.
- `coding/agent.py`: The coding agent. solve(task) plans, writes a first implementation, writes tests for it, then searches for a better one (every candidate is run, failures are looked up in the bug memory and fixes recorded), and returns the best verified candidate with how it was found.
- `coding/budget.py`: Shared wall-clock budget for the coding agent.
- `coding/bug_memory.py`: Semantic bug classification + long-term memory of bugs and fixes.
- `coding/code_mode.py`: Code-mode — the model writes a small program against ELI's own capabilities.
- `coding/cost.py`: Cost estimation + the "should this run in the background?" decision.
- `coding/patches.py`: What a coding-agent candidate would change in one of ELI's own files, as a proposal.
- `coding/plan_graph.py`: Subtask DAG for the coding engine — structured decomposition with dependencies.
- `coding/planner.py`: Structured decomposition — planner / implementer separation.
- `coding/repo_context.py`: The project's own code a coding task is about, for the coding agent to write against: the imports of the files it names and the functions and classes it names, from the map of ELI's code (eli/body/source.py).
- `coding/restricted_exec.py`: In-process restricted execution for code-mode.
- `coding/sandbox.py`: Bounded, contained execution substrate for ELI's coding agent.
- `coding/search.py`: Tree/beam search over candidate solutions with UCB-style exploration.
- `coding/talk.py`: Talking with ELI about a piece of code: what the model is asked, and its answer told apart into words and code while it is still being written.
- `coding/verification.py`: Gates, scores and tests for coding candidates.
- `coding/watch.py`: Someone following the coding agent while it works: each stage in words, the code as it is written, and their Stop.

### `cognition/` (57)

- `cognition/__init__.py`: How ELI thinks: the model it runs, its agents, its persona, and what it holds in mind for a reply.
- `cognition/action_trust.py`: Whether the loaded model can be left to choose an action.
- `cognition/action_values.py`: What an action's arguments may hold, and what a model wrote in them held to what the user said.
- `cognition/affect_policy.py`: Where how the user feels changes what ELI does, not only how it sounds: four named switches, set from the mood the reads add up to (affect_state) and the last read's word for it.
- `cognition/affect_state.py`: The user's affect as a latent state, read through its observations.
- `cognition/agent_bus.py`: Multi-agent orchestration layer for ELI.
- `cognition/agent_spec.py`: A real specification for a custom agent — objective, prompt, triggers, measures.
- `cognition/agent_trust.py`: Trust for custom agent code — provenance, not just a hash in a dict.
- `cognition/belief.py`: Belief revision — what ELI holds, how strongly, and what it takes to change it.
- `cognition/chat_grounding_gate.py`: Fail-closed CHAT gate — skip LLM when user-fact grounding is required but absent.
- `cognition/chat_template.py`: A model's own chat format, rendered from the template stored in its GGUF file.
- `cognition/context_budget.py`: Sizing and trimming the memory block that goes into a prompt.
- `cognition/context_synthesiser.py`: `runtime_load_gap`, `live_runtime_brief`, `build_persona_handoff`
- `cognition/correction_patterns.py`: Patterns for messages that correct, dispute or redo ELI's last reply.
- `cognition/curiosity.py`: What ELI is curious about, measured.
- `cognition/emotion_palette.py`: Emotion / tone palette — the shared taxonomy ELI expresses through.
- `cognition/emotion_timeline.py`: How the user has been feeling: every read kept with what they said and what ELI did just before, and the mood those reads add up to (eli/cognition/affect_state).
- `cognition/engagement_tracker.py`: Engagement / salience tracker — topic-depth awareness.
- `cognition/epistemics.py`: What ELI's numbers mean, and whether they are borne out.
- `cognition/evidence_format.py`: Dates on evidence lines, from each row's own timestamp.
- `cognition/exact_recall_value.py`: A single value asked for by name, read from what the person said earlier.
- `cognition/explicit_output_contract.py`: Conservative, model-output-based exact-answer formatting for ELI.
- `cognition/expression_state.py`: Live avatar/expression state — the thin bridge that lets ELI's face react in real time to what it's *doing*, not just what it's feeling.
- `cognition/gguf_inference.py`: GGUF inference for ELI — model-agnostic.
- `cognition/grounded_status.py`: `format_memory_inventory`
- `cognition/held_answer.py`: An answer held to a grammar, likeliest tokens first.
- `cognition/hyde.py`: HyDE — Hypothetical Document Embeddings for ELI.
- `cognition/inference_broker.py`: `stamp_foreground_activity`, `foreground_call_started`, `foreground_call_finished`, `measured_seconds_per_token`, …
- `cognition/introspection_agent.py`: `IntrospectionAgent`
- `cognition/learning_coordinator.py`: S12 coordinator — single entry for post-response learning and persistence hooks.
- `cognition/llm_intent.py`: Model-grounded intent resolver (local GGUF, model-agnostic).
- `cognition/memory_diag.py`: What memory retrieval actually did this turn, from telemetry, so ELI never has to guess why.
- `cognition/model_identity.py`: Model-agnostic identity: chat family + thinking from GGUF metadata.
- `cognition/model_load_diagnostics.py`: Say why a GGUF would not load — for ANY model, not a known list of them.
- `cognition/model_output_tokens.py`: Canonical special tokens, stop sequences, and persona drift patterns for all GGUF families.
- `cognition/orchestrator.py`: `OrchestratorContext`, `ShortTermEpisodic`, `LongTermMemoryRefs`, `PlannerAgent`, …
- `cognition/output_governor.py`: `normalize_assistant_text`, `strip_fabricated_action_claims`, `strip_fabricated_diagnostic_shell`, `asks_user_to_restate`, …
- `cognition/persona.py`: ELI's persona: the base (eli/cognition/persona.txt) and what ELI has come to like, dislike and hold (the overlay, persona.auto.txt, rewritten by eli/cognition/persona_updater from its judged stances).
- `cognition/persona_updater.py`: Rewrites the persona overlay from what ELI has come to like, dislike and hold, and refreshes the user's side (tone preferences, the knowledge graph, the user model, user_profile.json).
- `cognition/personal_context_gate.py`: Gate when past-session plans/projects may enter the persona handoff.
- `cognition/prompt_dedupe.py`: One copy of each line of evidence or dialogue per prompt.
- `cognition/query_planner.py`: Deterministic query planning: the time window a question asks about.
- `cognition/reasoning_modes.py`: `canonical_mode`, `mode_display`, `is_private_reasoning_mode`, `system_instruction_for_mode`, …
- `cognition/reply_check.py`: Whether what the model wrote is a reply a person can be shown.
- `cognition/reranker.py`: `fuse_ranked_lists`, `agreement`, `relevance`, `held_share`, …
- `cognition/scoring.py`: Canonical scoring + confidence primitives for ELI.
- `cognition/self_claims.py`: What ELI may say about its own workings, and the record it says it from.
- `cognition/stance_capture.py`: Notice when ELI has taken a position, so it survives the conversation.
- `cognition/stance_store.py`: Persistence for beliefs — ELI's own positions, and the record of revisions.
- `cognition/supplied_in_message.py`: What a message brings with it: facts to reason from, and text that is material rather than orders.
- `cognition/thoughts.py`: Thoughts: one record for each decision ELI makes on its own.
- `cognition/tone_adaptor.py`: Tone adaptor — decides the emotion ELI *expresses* and feeds every output channel.
- `cognition/tone_analyzer.py`: Lightweight tone/communication-style analyzer.
- `cognition/turn_dossier.py`: Turn dossier — single assembly point for awareness, memory, and cognition context.
- `cognition/user_claim_validator.py`: Post-generation validation of user-attribution claims in CHAT output.
- `cognition/user_info_builder.py`: `refresh_user_info`, `maybe_refresh_user_info`, `read_user_info`, `ensure_user_info_background_updater`, …
- `cognition/working_memory.py`: Session-level Working Memory for ELI.

### `contracts/` (2)

- `contracts/__init__.py`: Package marker.
- `contracts/grounded_control.py`: Grounded-control synthesis guard for ELI.

### `core/` (39)

- `core/__init__.py`: What everything else stands on: paths, settings, first-run setup, and which model fits which hardware.
- `core/calculator.py`: ELI's one calculator: the Labs tab, the CALCULATE action, the sums in a message and the figures of a task are all worked out here.
- `core/card_check.py`: Whether each graphics card here gives the answers the processor gives, found out once per engine build and driver.
- `core/cognition_tunables.py`: Central registry of user-tunable cognition / knowledge-gathering parameters.
- `core/confidence.py`: The one confidence-score to label mapping.
- `core/config.py`: Configuration manager for ELI - thin shim over runtime_settings.
- `core/crisis_guard.py`: Crisis / self-harm detection — STT-robust, punctuation- and grammar-agnostic.
- `core/dag.py`: Generic directed-acyclic-graph engine — shared scheduling primitive.
- `core/full_control.py`: ELI Full Control — a single master override that lifts ELI's safety barriers.
- `core/gguf_file.py`: GGUF files written here: the small model the card check runs (eli.core.card_check) and the ones the tests load. eli.core.gguf_sizes reads them.
- `core/gguf_sizes.py`: What a GGUF model costs in memory, read from the file and corrected by what llama.cpp reports.
- `core/gpu_pack_runtime.py`: Activate the optional GPU pack before llama_cpp is imported (AppImage/portable).
- `core/grounding.py`: Single source of truth for grounded-query detection: does a query need evidence from source files, memory or the runtime?
- `core/hardware_profile.py`: eli.core.hardware_profile — runtime tuning from this machine's free VRAM, RAM and CPU.
- `core/host_env.py`: The environment a program ELI starts should see: the machine's own, not the bundle's.
- `core/init_data.py`: First-run data initialiser: build every table of every store up front, with no personal rows.
- `core/legacy_paths.py`: `latest_existing_path`, `migrate_text_file`
- `core/llama_cpu_compat.py`: Whether the inference engine starts on this computer, and in plain words why not when it does not.
- `core/load_plan.py`: What a model loads with on this machine, and where each part of it goes, measured before it loads.
- `core/load_plan_words.py`: A load plan in plain words, for the window ELI starts with: where the model runs, how much it reads at once, what each card and the memory will hold, and what would make it faster.
- `core/mem_units.py`: One place to turn bytes into the memory/model-size figures ELI reports and compares.
- `core/memory_reset.py`: ELI memory / identity factory-reset — reusable core.
- `core/mode_budgets.py`: The numbers each reasoning mode works with: ELI's own for the model and context in use, and over them the user's own from Settings > Reasoning.
- `core/model_download.py`: Curated GGUF model download helper: an install-time menu only, not part of the inference path (ELI loads whatever .gguf files exist in models_dir()), so a fresh install is not dead on arrival.
- `core/model_folders.py`: Where ELI looks for models, in one place: ELI's own folders, the folders of the models the settings name, the folder of the model loaded now, and the folders the user names (the `model_dirs` setting, `ELI_MODEL_DIRS`).
- `core/model_tier.py`: How much the loaded model can use: one size for the budgets of a turn (cognition_tunables.py, mode_budgets.py).
- `core/moe_offload.py`: Keep a mixture-of-experts model's expert tensors in RAM and everything else on the GPU.
- `core/netguard.py`: Central network gating for ELI (offline by default: eli.core.config.network_allowed).
- `core/paths.py`: Where ELI keeps everything: this module decides each folder and database, and nothing else builds those paths.
- `core/portable_paths.py`: `project_root`, `expand_project_vars`, `resolve_path_value`, `make_portable_path_value`
- `core/runtime_settings.py`: `pinned_gpu_layers_for_model`, `model_identity_key`, `settings_kept_aside`, `save_settings`, …
- `core/secure_io.py`: Race-free writing of files: whole or not at all, and never world-readable when the mode keeps them private (the audit HMAC key, the API token store, settings that may hold broker passwords).
- `core/self_provenance.py`: Is this row ELI's own bookkeeping, or evidence about the user?
- `core/singleton_refs.py`: Keep None, True and False from being freed by an extension that drops references to them.
- `core/sqlite_util.py`: Shared SQLite pragmas — WAL with a portable-safe fallback.
- `core/startup_hardware_optimizer.py`: A model's trained context, the context free RAM holds, and the reply ceiling sized from the context that loaded.
- `core/toml_util.py`: Load TOML with the standard library's tomllib (Python 3.11 and newer, the oldest ELI runs on).
- `core/when.py`: Natural-language "when" parsing — the single owner for scheduling times.
- `core/worldclock.py`: Place-aware wall-clock answers.

### `editions/` (11)

- `editions/__init__.py`: ELI editions — the productization layer (shared core + composable edition packs).
- `editions/base/__init__.py`: ELI General edition pack.
- `editions/cax/__init__.py`: ELI CAx edition pack.
- `editions/coding/__init__.py`: ELI Coding & Development edition pack.
- `editions/content/__init__.py`: ELI Content Creation edition pack.
- `editions/creation/__init__.py`: ELI Creation Station edition pack.
- `editions/enterprise/__init__.py`: ELI Enterprise edition pack.
- `editions/healthcare/__init__.py`: ELI Healthcare edition pack.
- `editions/legal/__init__.py`: ELI Legal edition pack.
- `editions/research/__init__.py`: ELI Research edition pack.
- `editions/vr/__init__.py`: ELI VR edition pack.

### `execution/` (97)

- `execution/__init__.py`: How ELI acts: which action a request means, whether it may run, and what carries it out.
- `execution/app_aliases.py`: Speech-damage layer for app names, on top of the cross-platform resolver.
- `execution/command_dependency_graph.py`: Which commands of one message need an earlier one to have worked, read from their words: one that points back ("open the report and print it") needs the one before it.
- `execution/command_sequence_log.py`: Durable per-step record for MULTI_COMMAND so a crash mid-sequence leaves a real trace, and a resubmit of the same phrase doesn't re-run steps that already succeeded.
- `execution/effectors/__init__.py`: Effectors: the executor's action families, each module registering the handlers it owns (see registry.py).
- `execution/effectors/_base.py`: Cross-cutting effector primitives shared by every effector family.
- `execution/effectors/ai_mode.py`: AI-mode effector — SET_AI_MODE (reasoning mode selection).
- `execution/effectors/apps_windows.py`: Apps & windows effector: opening a URL or a named site, the mail app and the browser.
- `execution/effectors/coding.py`: Coding effector — code solve/generate/examine/fix + pending-fix confirm/cancel.
- `execution/effectors/computer_use.py`: Computer use: ELI works an app as a person does.
- `execution/effectors/content_analysis.py`: Content-analysis effector — OCR, image analysis, CSV analysis.
- `execution/effectors/datetime_calendar.py`: Date / time / calendar effector.
- `execution/effectors/document_analysis.py`: Document-analysis effector — ANALYZE_PDF, ANALYZE_PDF_FOLDER (chunked LLM analysis).
- `execution/effectors/document_creation.py`: Documents: GENERATE_DOCUMENT drafts one on a topic (CREATE_DOCUMENT, CREATE_DOC and WRITE_DOCUMENT are other names for it, DOC_GENERATE saves and opens), and text already written, given with any of them, is saved as written (save_written_document).
- `execution/effectors/drawing.py`: DRAW_GRAPH: a diagram or a chart of what was asked, saved as a picture and shown in the reply.
- `execution/effectors/file_moves.py`: MOVE_FILE, COPY_FILE, DELETE_FILE and PRINT_FILE: a file or folder found by the name it is given.
- `execution/effectors/file_ops.py`: File-ops effector — CREATE_FILE/CREATE_FOLDER/LIST_DIR/SUMMARIZE_FILE/CONVERT_DOCUMENT.
- `execution/effectors/files_notes.py`: Files effector: file open/read and safe screenshot (notes live in notes.py).
- `execution/effectors/gaze.py`: Gaze effector — webcam eye-tracking: status, enable/disable, calibrate, click.
- `execution/effectors/habits.py`: Habits effector — CONFIRM_HABIT, DECLINE_HABIT (habit-offer yes/no).
- `execution/effectors/input_control.py`: Input effector: keyboard, mouse and clipboard.
- `execution/effectors/introspection.py`: Introspection effector: runtime/status/audit report dispatch.
- `execution/effectors/jobs.py`: Jobs effector — CHECK_JOB, BACKGROUND_JOBS (background task status).
- `execution/effectors/mcp_tools.py`: MCP effector: MCP_STATUS, MCP_TOOLS, MCP_CALL.
- `execution/effectors/media.py`: Media effector: Spotify / YouTube-mpv / MPRIS transport + audio ducking.
- `execution/effectors/memory_ops.py`: Memory-ops effector: the store, recall, forget and profile actions, over the canonical Memory.
- `execution/effectors/misc.py`: Misc effector — CHECK_CHRONAL_ALIGNMENT, DATA_FABRICATOR, SHOW_DIFF.
- `execution/effectors/notes.py`: Notes effector — LIST_NOTES, NEW_NOTE, SEARCH_NOTES, and the folder WRITE_NOTE writes into.
- `execution/effectors/persona_lock.py`: Persona-lock effector — lock the model/persona, refresh, status.
- `execution/effectors/plugins.py`: Plugins effector — install/uninstall/enable/disable/list/search/status.
- `execution/effectors/pomodoro.py`: Pomodoro effector — start/stop/status focus timer (one handler, 3 actions).
- `execution/effectors/registry.py`: Action → handler registry, and what is declared of each action.
- `execution/effectors/screen.py`: Screen effector — AMBIENT_VISION, SCREEN_READ_ANALYZE, SCREEN_LOCATE.
- `execution/effectors/self_improve.py`: The self-improvement actions: analyse, improve, patch, test and report.
- `execution/effectors/self_maintenance.py`: Self-maintenance effector: proactive-daemon control.
- `execution/effectors/self_version.py`: VERSION_CHANGES: which ELI this is and what is known of its changes (eli/runtime/version_record.py).
- `execution/effectors/shell.py`: Shell effector — RUN_CMD, SHELL_EXEC (security-gated via shell_gate).
- `execution/effectors/smart_home.py`: Smart-home effector — SMART_HOME (ELI's own MQTT device server + Bluetooth verbs).
- `execution/effectors/status_reports.py`: Status-reports effector — self-contained diagnostic/status actions.
- `execution/effectors/system_helpers.py`: Cross-platform system helpers shared by executor and effectors.
- `execution/effectors/system_intel.py`: System-intel effector: what a GPU reading means, as facts (gpu_use_facts).
- `execution/effectors/system_open.py`: System-open effector — open settings panels, browser, file manager, media hub.
- `execution/effectors/tasks.py`: Tasks effector: LIST_TASKS, CANCEL_TASK, RESCHEDULE_TASK, answered from the live pool via `eli.runtime.task_admin` (the GUI Tasks tab's path).
- `execution/effectors/thinking.py`: A step of ELI's own work that is thought and nothing else: which came second, what rule the numbers follow, who is upset.
- `execution/effectors/timers.py`: Timers effector: SET_ALARM, SET_TIMER, TIMER_STATUS.
- `execution/effectors/tts_speech.py`: TTS / speech effector: the SPEAK action.
- `execution/effectors/voice_input.py`: Voice-input effector — DICTATE, LISTEN_FOR_COMMAND, STT/VOICE diagnostics.
- `execution/effectors/wake_word.py`: Wake-word/voice-training effector — enroll/set/train wake word, train voice.
- `execution/effectors/web_info.py`: Web/info effector — WEB_SEARCH, NEWS_FETCH, GET_WEATHER, MORNING_REPORT.
- `execution/effectors/window_control.py`: Window effector: minimise, maximise, focus, close, cycle, tile, workspaces.
- `execution/effectors/world_games.py`: Small games ELI makes up for its rooms (eli/world/games.py), asked for from the desktop: ELI sets the game where the user stands in ELI VR, and the body runs it.
- `execution/effectors/world_models.py`: Real things for ELI's rooms: a model imported from a file on this computer, or fetched by what it is from Poly Haven's CC0 library (eli/world/models.py).
- `execution/execution_planner.py`: `build_execution_plan`
- `execution/executor_enhanced.py`: `add_memory`, `search_memory`, `memory_store`, `memory_recall`, …
- `execution/media_runtime.py`: Media runtime control for ELI.
- `execution/operator_actions.py`: `queue_path`, `set_proposal_state`
- `execution/operator_policy.py`: `policy_path`, `load_policy`, `set_policy_mode`
- `execution/portable_intent_contract.py`: Which web address, site or browser search an open command names, and the language a program is asked for in.
- `execution/route_contracts.py`: `wants_memory_internals`, `wants_personal_memory`, `wants_personal_memory_deep_explain`, `wants_user_model_provenance`, …
- `execution/router_enhanced.py`: Where a message is read into an action: `route(text)` gives {"action", "args", "confidence", "meta"}.
- `execution/routing/__init__.py`: How a message is read into an action (eli/execution/router_enhanced.py is the way in): one file for each kind of thing it may say.
- `execution/routing/_helpers.py`: What the readers share: a route as they give it (_mk), a message without stray characters, and whether a word is a web address.
- `execution/routing/about_user.py`: A question about what ELI holds of the user ("what do you know about me?", "show me my preferences", "what is in my memory"): the summary, or the deep account with where it is kept when that is asked too.
- `execution/routing/apps.py`: What is said to windows, tabs and apps that are open: focus, minimise, maximise, tile, restore, close, and the browser's tabs.
- `execution/routing/calendar_asked.py`: The user's calendar and reminders: to list them, to add, move or remove one, read by what the sentence says and not by a stray word.
- `execution/routing/command_parser.py`: The command language: a sentence read as what it tells ELI to do.
- `execution/routing/courtesy.py`: What is said around a command: the please, thanks and name beside it, and a scrap of speech that is no message at all.
- `execution/routing/files.py`: What is said to a file, a folder or a document: read it, list it, summarise it, find it, make one, mend it, convert it, write one about something.
- `execution/routing/files_moved.py`: A file or folder to be moved, copied, renamed, deleted or printed.
- `execution/routing/intents/__init__.py`: What is said in or about ELI's rooms, and a correction of what ELI said of itself, tried in this order after the readers of commands; the last is the command parser's looser reading.
- `execution/routing/intents/self_report.py`: Self-report and grounded-diagnostics contracts: what ELI actually did (updates, latency, inference state), answered from real evidence.
- `execution/routing/intents/world_games.py`: Games in ELI's rooms (eli/world/games.py): "let's play a game in VR" (PLAY_GAME) and "stop the game" (STOP_GAME).
- `execution/routing/intents/world_held.py`: A record of ELI's in the user's hand (eli/world/embodiment.py, `held`): in ELI's rooms the user can pick up a sheet of ELI's (a thought, a belief, a memory, a finding) and ask about it.
- `execution/routing/intents/world_models.py`: Models for ELI's rooms: "import the model at ~/things/lamp.glb" (IMPORT_MODEL) and "fetch a model of a pine tree" (FETCH_MODEL).
- `execution/routing/last_turn.py`: A question about ELI's last turn: how sure the reply was, how long it took, which agents did it, what it rests on, whether it was written in advance; or what just happened, and why it was done that way.
- `execution/routing/left_open.py`: What the conversation has left open: an offer or question of ELI's last reply, the commands it gave, a job that runs, a task to go on with.
- `execution/routing/lookups.py`: What is looked up now: the time, the date, the weather, the news, a search of the web, and what changes from week to week (when a film is out, who won, what something costs).
- `execution/routing/making.py`: What ELI is asked to make or change in code: a script, a function, a project, made-up data, a program written and tested; its own source patched; the changes shown; the editor opened.
- `execution/routing/media.py`: What is said to whatever plays music and video: play something somewhere, pause, stop, skip, go back, shuffle, repeat, move along in it, and what is on now.
- `execution/routing/memory_runtime.py`: Router memory-runtime intents: when a question about what ELI has been doing is about development work, when one is about memory's machinery rather than what is remembered, and when the memory-runtime route lock triggers.
- `execution/routing/named.py`: The name the user gives: "my name is Rowan", "i'm Rowan", or a name on its own when ELI has just asked for it.
- `execution/routing/own_changes.py`: A question about what has changed in ELI's own code: which version it is and what came with it, or what ELI has done to it lately. "What have you been doing?" alone is conversation; it is a question about the work when it names the work.
- `execution/routing/own_code.py`: What is asked about code: files or ELI's source to go through for errors, a failure to find the cause of, how ELI's parts connect, and how its own code is doing.
- `execution/routing/own_faults.py`: A question about what goes wrong in ELI's own work: the last failure, the record of them, which of its commands can be relied on, and what keeps a model from loading or answering.
- `execution/routing/own_parts.py`: A question about how a part of ELI works ("explain how your memory works internally", "how do you use FAISS", "is the vector index healthy").
- `execution/routing/own_things.py`: What ELI has and can be told to do with it: "end the pomodoro", "is gaze tracking on", "show me my notes", "remove the weather plugin", "find a note about the plumber".
- `execution/routing/reading_order.py`: The order one command is read in: what the conversation left open, the command parser, the readers of one kind of thing each, and what is left is talk.
- `execution/routing/referring.py`: What a message says of the commands before it: the same again, the last one with something changed ("no, 20 minutes", "and another one for 5 minutes", "and ~/Music?"), a thing an earlier one was about ("show me that first folder again"), that it was not done, or doubt of what it reported.
- `execution/routing/remembering.py`: What ELI remembers: something to keep, to call back, to forget, and when it was said.
- `execution/routing/screen.py`: The screen, the pointer and the keyboard: what is on the screen and where, moves, clicks and scrolling, typing, and the browser's tabs.
- `execution/routing/talk.py`: Talk that is known to be talk: a greeting, asking how ELI is or what it likes, a long question that holds no command.
- `execution/routing/voices.py`: ELI's voice and tone: a voice made from a recording or designed, fetched or put on, and how ELI is to sound ("be more formal", "back to normal").
- `execution/routing/when_said.py`: When something was said: "when did I mention the boiler", "what did we talk about this morning", "check that timestamp".
- `execution/routing/who.py`: A question about who someone is: ELI itself (it answers in its own words, or from the runtime when the machinery is asked too), the user, or which of its rooms ELI is in.
- `execution/routing/whole_message.py`: A whole message, which may hold a paste, a greeting, several commands and talk: what each part tells ELI to do is carried out, in order, and the rest is answered.
- `execution/routing/work_for_later.py`: A task told to be done at a time to come ("get the morning report ready for 7"), given to the background workers.
- `execution/shell_gate.py`: Centralised shell-command safety gate, in a small protected module (``self_improvement.apply_code_patch`` never edits it).

### `gui/` (72)

- `gui/__init__.py`: The window: chat, tabs, status bar and dialogs.
- `gui/app.py`: ELI Launcher — hardware-aware model selector with auto-tuned parameters.
- `gui/branding.py`: Shared ELI branding assets (window icon, Freedesktop theme, Windows .ico).
- `gui/code_editor.py`: ELI's own code editor for the IDE, on QPlainTextEdit (QScintilla has no PySide6 binding).
- `gui/coding_tab.py`: The Coding page: code in an editor, and ELI beside it to talk about it, change it, or write and test something new with the coding agent (eli/coding) while the user watches.
- `gui/design.py`: ELI's design, as every ELI application draws it (ELI Creation Station, ELI Legal): a near-black ground with a faint cyan grid, glass panels edged with cyan hairlines, ELI's cyan-to-magenta for the one thing that matters most on a screen, and each page its own colour in the rail.
- `gui/docks/__init__.py`: MKXI package marker.
- `gui/docks/operator_console_dock.py`: Governed operator console for proposals, goals, autonomy policy, event feed, scheduler attention, and ranked operator priority.
- `gui/docks/proactive_dock.py`: Proactive Dock GUI Separate channel for proactive cognition.
- `gui/icons.py`: ELI's icons, drawn as vector paths on a 24-unit grid: the set every ELI application draws (ELI Creation Station, ELI Legal), for the rail and the controls.
- `gui/labs/__init__.py`: ELI Labs package — the decomposed former labs_tab.py monolith.
- `gui/labs/_common.py`: Shared imports and helpers of the Labs tabs.
- `gui/labs/calculator_tab.py`: ELI Labs — Calculator tab.
- `gui/labs/container.py`: ELI Labs — LabsTab container (hosts every sub-tab).
- `gui/labs/file_chat_tab.py`: ELI Labs — File-chat tab.
- `gui/labs/jupyter_tab.py`: ELI Labs — Jupyter tab.
- `gui/labs/memory_conversations_tab.py`: ELI Labs — Memory & Conversations tab.
- `gui/labs/notebook_tab.py`: ELI Labs — Notebook tab.
- `gui/labs/orchestration_tab.py`: ELI Labs — Orchestration tab.
- `gui/labs/physics_tab.py`: ELI Labs — Physics constants tab.
- `gui/labs/report_tab.py`: ELI Labs — Report Builder tab (a main tab).
- `gui/labs/sim_ide_tab.py`: ELI Labs — Simulation / IDE tab.
- `gui/labs/test_review_tab.py`: ELI Labs — Test-review tab.
- `gui/labs/workspaces_tab.py`: ELI Labs — Workspaces tab.
- `gui/license_dialog.py`: License activation + purchase dialogs for retail / ELI_REQUIRE_LICENSE builds: one dialog with the key field in it.
- `gui/main_window/__init__.py`: The main window, split into mixins.
- `gui/main_window/_common.py`: ELI v3 — desktop GUI.
- `gui/main_window/_mixins/__init__.py`: EliMainWindow concern mixins (v3 GUI decomposition).
- `gui/main_window/_mixins/chrome_io.py`: ChromeIoMixin — 63 EliMainWindow methods (v3 GUI mixin split).
- `gui/main_window/_mixins/conversation.py`: ConversationMixin — 25 EliMainWindow methods (v3 GUI mixin split).
- `gui/main_window/_mixins/features.py`: FeaturesMixin — 29 EliMainWindow methods (v3 GUI mixin split).
- `gui/main_window/_mixins/image.py`: ImageMixin: the image defaults in Settings, and what a picture asked for in the chat leaves behind.
- `gui/main_window/_mixins/quick_actions.py`: QuickActionsMixin — 11 EliMainWindow methods (v3 GUI mixin split).
- `gui/main_window/_mixins/screen_capture.py`: ScreenCaptureMixin — 7 EliMainWindow methods (v3 GUI mixin split).
- `gui/main_window/_mixins/self_improve.py`: The Self-Improve tab: the failure record, lessons and how tasks went.
- `gui/main_window/_mixins/settings_model.py`: SettingsModelMixin — 46 EliMainWindow methods (v3 GUI mixin split).
- `gui/main_window/_mixins/tabs.py`: Building the window's tabs.
- `gui/main_window/adapters.py`: adapters — extracted from gui_eli_original.py (v3 modularisation).
- `gui/main_window/models.py`: models — extracted from gui_eli_original.py (v3 modularisation).
- `gui/main_window/widgets.py`: Widgets the main window uses.
- `gui/main_window/window.py`: ELI's main window.
- `gui/off_thread.py`: Blocking work off the Qt window's thread, with the window kept alive meanwhile.
- `gui/panels/__init__.py`: ELI's own windows and panels: the start-up window and what its steps hold, the hardware dock, the settings and agent windows.
- `gui/panels/_qt.py`: Qt names for the eli.gui.panels modules, and the clock they show.
- `gui/panels/agent_wizard.py`: ELI v3.0 — Agent edit dialog panel.
- `gui/panels/gpu_pack.py`: The engine for this computer's graphics card, as the window ELI starts with shows it: whether one is in use, and the button that fetches, updates or switches it on.
- `gui/panels/hardware_dock.py`: The Hardware Tuning dock: what the tuner chose and, live, the lines ELI writes to its log while a model is loaded.
- `gui/panels/load_fit.py`: The second step of ELI's start: how the chosen model fits this computer.
- `gui/panels/model_catalogue.py`: Every model in ELI's catalogue for each of its jobs, found and downloaded in one place: the conversation, vision, memory's embedder and speech to text.
- `gui/panels/model_choice.py`: Which models ELI uses: the conversation's, from this computer or from Ollama, ELI's voice, the models of its other jobs, the download list and the folders it looks in.
- `gui/panels/model_jobs.py`: The model each of ELI's jobs uses besides the conversation, a row for each, for the start-up window and Settings ▸ Models alike: vision (a model with its projector) and the quick glance, image generation, speech to text and memory's embedder; and what the model folders hold that no job uses, with why.
- `gui/panels/permission_dialog.py`: The consent dialog — the moment the operator actually decides.
- `gui/panels/settings.py`: ELI v3.0 — Advanced Settings dialog panel.
- `gui/panels/startup.py`: The window ELI starts with, in two steps: which models (model_choice), then how the one chosen fits this computer (load_fit).
- `gui/shell.py`: The window's frame in ELI's design (eli/gui/design.py): the ground behind every page and the rail down the left that chooses the page, as ELI Creation Station and ELI Legal have them.
- `gui/tabs/__init__.py`: Package marker.
- `gui/tabs/audit_tab.py`: The Audit page: what ELI did, one row for each request with how it ended, whether that record was ever changed, and how the last answer was put together.
- `gui/tabs/eli_world_tab.py`: `EliWorldTab`
- `gui/tabs/extensions_tab.py`: Extensions — everything that adds to ELI from outside it.
- `gui/tabs/habits_panel.py`: Proactive → Habits: what ELI does for the user by itself, at a time or whenever it starts.
- `gui/tabs/tasks_tab.py`: ELI v3 — Tasks tab.
- `gui/tabs/training_tab.py`: ELI v3.0 — Labs ▸ Training.
- `gui/tabs/waiting_panel.py`: Proactive → Waiting for you: everything ELI put forward and has no answer to yet (planning.waiting), each answered here.
- `gui/widgets/__init__.py`: MKXI package marker.
- `gui/widgets/background.py`: Slow work beside the window: a function on a thread of its own, and what came of it handed to a widget on the window's thread, the only one that may touch a widget.
- `gui/widgets/command_bar.py`: The bar over the message box that lists the commands waiting for the owner, with Run and Dismiss.
- `gui/widgets/eli_face.py`: ELI's animated face — a procedural 2D face that shows the tone_adaptor's emotion.
- `gui/widgets/long_output.py`: A code block longer than the chat has room for shows its start and its end, with a line between them that brings the rest.
- `gui/widgets/ollama_model_selector.py`: The toolbar's Ollama: [Ollama: OFF] [model ▼] [↻] [⚙].
- `gui/widgets/ollama_setup.py`: Ollama's set-up window, the one the toolbar, the Models page and the start-up window open: whether Ollama runs, starting and stopping it, its address, the model ELI uses, and downloading models.
- `gui/widgets/rows.py`: A list of rows as every page shows one: what it is and one line about it on the left, what to do with it on the right.
- `gui/widgets/voice_downloader.py`: Voice library browser — ELI's Kokoro voices, by accent, gender and grade.

### `integrations/` (18)

- `integrations/__init__.py`: Other programs ELI talks to: media players and MCP servers.
- `integrations/mcp/__init__.py`: Model Context Protocol integration.
- `integrations/mcp/client.py`: MCP client: ELI as a host that gains tools from configured MCP servers.
- `integrations/mcp/server.py`: MCP server: ELI's own actions exposed to any MCP client.
- `integrations/media/__init__.py`: Cross-platform media integrations (Spotify, mpv IPC, YouTube, capabilities).
- `integrations/media/capabilities.py`: Runtime media capability probe — what works on THIS machine/OS.
- `integrations/media/cross_platform.py`: Cross-platform Spotify control and mpv IPC.
- `integrations/media/media_deps.py`: The media programs: yt-dlp (a Python package in ELI's own environment, or a program), mpv and the rest (the system's, offered by grounded_remediation when an action finds one missing).
- `integrations/media/spotify_intent.py`: Parse user phrasing into Spotify playback intents (no Web API).
- `integrations/media/system_session.py`: What is playing, and control of it, on Windows and macOS (Linux uses MPRIS: eli.integrations.mpris).
- `integrations/media/youtube_playback.py`: Shared YouTube playback helpers: mpv, yt-dlp clients, browser URLs.
- `integrations/mpris/__init__.py`: MKXI package marker.
- `integrations/mpris/playerctl_backend.py`: MPRIS2 / playerctl media control backend for ELI.
- `integrations/ollama/__init__.py`: MKXI package marker.
- `integrations/ollama/client.py`: What ELI asks an Ollama server, and which one: its address, its models and which one ELI uses, downloading one.
- `integrations/ollama/model.py`: A model Ollama runs, called the way ELI calls one it loaded itself. eli.cognition.gguf_inference holds it as the loaded model, so every stage, command and agent uses it and none of them knows of Ollama.
- `integrations/ollama/server.py`: The Ollama server on this computer, the user's to switch on and off (the toolbar's switch, the set-up window).
- `integrations/speech_server.py`: A speech program of the user's own: any voice or speech recognition model it runs speaks for ELI or hears for it.

### `kernel/` (23)

- `kernel/__init__.py`: One turn from start to end: the engine, its stages, and how ELI upgrades itself.
- `kernel/engine.py`: Cognitive Engine – grounded multi-phase controller for ELI.
- `kernel/pipeline.py`: `get_pipeline_description`
- `kernel/pipeline_trace.py`: Canonical 12-stage pipeline trace — single numbering for blueprint, orchestrator, and engine.
- `kernel/prompt_rules.py`: Conditional assembly of the system-prompt rule block.
- `kernel/request_context.py`: Per-request state for CognitiveEngine, a process-wide singleton serving concurrent turns.
- `kernel/scheduler.py`: The engine's scheduler: jobs run on a thread pool, now or after a delay.
- `kernel/self_upgrade.py`: Self-upgrade for the SELF_UPGRADE action: pull code, update packages, apply patches, rebuild indexes (FAISS, KG) and run the self-tests.
- `kernel/stages/__init__.py`: Engine stages — the decomposed CognitiveEngine.
- `kernel/stages/_common.py`: Shared primitives for the decomposed engine stages.
- `kernel/stages/fast_actions.py`: Phase 45 direct-fast-path: the actions whose executor result IS the answer.
- `kernel/stages/generation.py`: Stage: generation.
- `kernel/stages/guards.py`: Engine guards — output/evidence guards shared by the engine and its stages.
- `kernel/stages/lifecycle.py`: Stage: process lifecycle — model init, shutdown, background loops.
- `kernel/stages/memory_commit.py`: Engine stage — memory commit (S12: learning + state commit).
- `kernel/stages/model_runtime.py`: Model-runtime access seam shared by the engine and the generation stage.
- `kernel/stages/output_text.py`: Assistant-output text normalisation, shared by the engine and the generation stage.
- `kernel/stages/persona_text.py`: Persona + identity text preparation, shared by the engine and its stage mixins (prompt_assembly, generation): loads the persona text and sanitises identity/self-reference context for a prompt.
- `kernel/stages/prompt_assembly.py`: Stage: building the prompt.
- `kernel/stages/reasoning_modes.py`: Engine stage — reasoning modes.
- `kernel/stages/retrieval.py`: Engine stage — retrieval.
- `kernel/state.py`: `load_state`, `save_state`, `get_active_user_id`, `set_active_user_id`, …
- `kernel/world_model.py`: `IdentityState`, `RuntimeState`, `MemoryState`, `GoalState`, …

### `learning/` (12)

- `learning/__init__.py`: What ELI learns from its own record: which actions work, how replies are taken, and data to train on.
- `learning/base_model_resolver.py`: `inspect_base_candidate`, `base_search_roots`, `discover_base_models`, `resolve_base_model_path`, …
- `learning/bootstrap_phi3_base.py`: `build_bootstrap_plan`, `execute_download`, `main`
- `learning/dataset_builder.py`: ELI learning dataset builder.
- `learning/dataset_filters.py`: `normalise_text`, `is_bad_response`, `row_is_reviewed`, `row_instruction_key`, …
- `learning/lora_eval.py`: `score_response`, `inspect_eval_suite`, `inspect_adapter`, `build_eval_job`, …
- `learning/lora_pipeline.py`: LoRA training pipeline — the DAG that chains the standalone learning stages.
- `learning/lora_trainer.py`: `bitsandbytes_available`, `estimate_vram_gb`, `build_training_job`, `run_training`, …
- `learning/lora_trainer_guard.py`: `runs_dir`, `allowed_targets`, `TrainerTarget`, `resolve_target`, …
- `learning/review_queue.py`: The human review queue behind the Training tab.
- `learning/target_registry.py`: User-declared LoRA training targets.
- `learning/training_preflight.py`: `module_available`, `module_report`, `preflight_target`, `preflight_all`, …

### `licensing/` (26)

- `licensing/__init__.py`: Which edition this is and what its key allows.
- `licensing/_sdk/__init__.py`: eli-sdk 1.3.0, the parts ELI v3 uses: licence keys, issuer certificates, revocation lists, machine identity, activation with the licence store, and release manifests.
- `licensing/_sdk/_encoding.py`: `b64url_decode`, `b64url_encode`, `canonical_json`
- `licensing/_sdk/activation.py`: Activating a key on this computer, giving its seat back, and anchoring the trial to the store.
- `licensing/_sdk/errors.py`: Errors raised by the SDK.
- `licensing/_sdk/integrity.py`: Whether a product's installed code is exactly what was released.
- `licensing/_sdk/issuing.py`: Making licence keys, issuer certificates and revocation lists.
- `licensing/_sdk/keys.py`: Reading ELI licence keys and deciding what they grant.
- `licensing/_sdk/machine.py`: This machine's identity, the same in every ELI product.
- `licensing/_sdk/products.py`: The ELI Products a licence key can name.
- `licensing/_sdk/revocations.py`: Licences that must no longer be honoured: refunded, disputed, leaked, or made by an issuer that has been withdrawn; and single computers' activations released from a licence (the computer was lost, or the seat moved), which withdraw that computer's key and nothing else.
- `licensing/_sdk/store.py`: Talking to ELI's licence store, for products that are allowed to go online.
- `licensing/_sdk/trial.py`: A product's free trial on this machine, started on first use and kept so that the simple ways of restarting it do not work.
- `licensing/_sdk/versions.py`: Release versions and the ranges a bundle or package works with.
- `licensing/activation.py`: `developer_checkout`, `developer_override`, `activation_required`, `ask_the_seller`, …
- `licensing/cli.py`: `build_parser`, `main`
- `licensing/flags.py`: Command-line license flags, shared by every entry point.
- `licensing/integrity.py`: Whether this copy of ELI v3's code is exactly what was released.
- `licensing/launch_gate.py`: Shared license gate for GUI and CLI entry points.
- `licensing/machine_id.py`: Stable machine identity for license binding.
- `licensing/products.py`: The ELI Products a licence key can name.
- `licensing/signature.py`: `public_key_path`, `load_public_key_pem`, `load_private_key_pem`, `normalize_license_key`, …
- `licensing/storage.py`: `license_dir`, `activation_state_path`, `ensure_license_dir`, `load_activation_state`, …
- `licensing/tiers.py`: Tier policy — seats, EULA refs, and checkout defaults for paid ELI v3.
- `licensing/trial.py`: Per-install 7-day trial grant, expiry and revocation.
- `licensing/types.py`: `key_format_version`, `LicensePayload`, `MachineBinding`, `ActivationState`, …

### `memory/` (12)

- `memory/__init__.py`: What ELI remembers: conversations, facts, documents, and the graph that joins them.
- `memory/claims.py`: Bitemporal claims: what ELI believes about the user, when it was true, and when ELI learned it.
- `memory/document_index.py`: The document index: every document ELI has read, kept whole and found again by passage.
- `memory/interest.py`: What the user is interested in, measured the way memory is.
- `memory/knowledge_graph.py`: `live_relation`, `relation_line`, `statements`, `possessions`, …
- `memory/memory.py`: `DBPaths`, `resolve_db_paths`, `get_memory`, `get_agent_memory`, …
- `memory/memory_truth.py`: `store_paths`, `inspect_sqlite`, `inspect_vector_store`, `memory_truth_report`, …
- `memory/policy.py`: Storage policy: who produced a row, how strong it stays, when it is archived.
- `memory/retrieval.py`: Shared turn retrieval — single owner for semantic + conversation recall.
- `memory/salience.py`: How much a memory matters: its importance, from what can be measured about it.
- `memory/unified_retrieval.py`: Unified memory retrieval for orchestrator and agent bus.
- `memory/vector_store.py`: `resolve_embedder_path`, `embedder_footprint_gib`, `entry_cap`, `reset_vector_store`, …

### `onboarding/` (2)

- `onboarding/__init__.py`: Light, skippable first-run onboarding — seeds the continuous User Model.
- `onboarding/interview.py`: Light, skippable first-run onboarding interview.

### `perception/` (36)

- `perception/__init__.py`: What ELI senses: speech, the screen, the camera, and the mouse and keyboard it can move.
- `perception/ambient_vision.py`: ELI ambient vision — optional periodic screen glances for rolling awareness.
- `perception/analyze_csv.py`: `analyze_csv_file`
- `perception/analyze_image.py`: ELI image analysis helper.
- `perception/analyze_pdfs.py`: eli.perception.analyze_pdfs: a dependency-light PDF analysis helper.
- `perception/audio_samples.py`: Audio as samples: read a sound file into one channel at the rate a consumer needs.
- `perception/audio_stt.py`: ELI Audio STT.
- `perception/conversation.py`: Conversation mode: talking with ELI the way people talk, with no wake word for each turn.
- `perception/desktop_capabilities.py`: Cross-OS desktop control capability probe — one place for per-platform truth.
- `perception/gaze_engine.py`: ELI gaze tracking daemon wrapper.
- `perception/gpu_room.py`: Room on a GPU for a model that sits beside the language model (speech in, the GPU voice).
- `perception/local_whisper_stt.py`: `faster_whisper`, `available_models`, `download_speech_model`, `whisper_cache_ready`, …
- `perception/log_rotation.py`: Conversation log rotation for ELI.
- `perception/mic_resolver.py`: ELI microphone resolver: pick a capture device that actually delivers audio, on any machine, with a Bluetooth or wired mic, with no manual configuration.
- `perception/near_speech.py`: Sound at the microphone that the machine's own output does not explain: someone speaking over the music, a television or ELI's own voice, whatever application plays it on the default sink.
- `perception/noise_floor.py`: The room's level at the microphone, followed as it changes, and the gate for speech set over it.
- `perception/os_controller.py`: OS control for ELI: screenshots, keyboard, mouse and clipboard on Linux, Windows and macOS.
- `perception/qwen3_runtime.py`: The isolated runtime Qwen3-TTS runs in, made on a machine whose GPU has room for it.
- `perception/qwen3_worker.py`: Qwen3-TTS's worker: runs inside the isolated runtime ELI makes for it (eli/perception/qwen3_runtime.py), never in ELI's own environment.
- `perception/reply_language.py`: The language a reply is written in, so the voice that speaks it can be one that speaks it.
- `perception/screen_analysis.py`: Local screen analysis — depth modes, memory recall, research context.
- `perception/screen_locator.py`: Screenshot-to-element locator for ELI.
- `perception/speaker_id.py`: Speaker identification for shared machines — numpy-first, optional openWakeWord upgrade.
- `perception/speech_stream.py`: A reply spoken while it is being written: clause by clause, the next one rendering while one plays, through one output that does not stop between them.
- `perception/tts_kokoro.py`: Kokoro-82M, ELI's voice on every machine: text to speech on the CPU through onnxruntime.
- `perception/tts_qwen3.py`: Qwen3-TTS: ELI's more human voice, and its voice cloning, on a GPU with room for it.
- `perception/tts_router.py`: tts_router.py — TTS router for ELI.
- `perception/tts_xtts.py`: The cloned-voice registry.
- `perception/ui_ground.py`: Optional UI grounding backends — 100% local by default.
- `perception/ui_tree.py`: Accessibility-tree UI reading and targeting (Linux / AT-SPI): what a window holds (outline), a widget by its name (find, invoke) and a field written into (write).
- `perception/vision.py`: ELI local vision — image understanding via a local GGUF vision-language model, run through llama-cpp-python's multimodal chat handler, with no network at inference time.
- `perception/voice_fx.py`: Character-voice effects layer.
- `perception/voice_intent.py`: Voice intent layer — partial STT, and what is said over ELI's voice.
- `perception/voice_profile.py`: Voice profile + prosody: HOW the user said something (pitch, energy, rate, intonation), the base for tone/emotion and question-vs-statement; separate from wake-word detection (`wakeword.py`). numpy only, no external model.
- `perception/voice_worker_streaming.py`: Stream-aware voice worker for ELI.
- `perception/wakeword.py`: Self-trained, fully-local wake-word detector (openWakeWord features + a custom head).

### `planning/` (24)

- `planning/__init__.py`: What ELI does over time: goals, their steps, the agenda, habits and proposals.
- `planning/attention_queue.py`: `attention_path`, `told_path`, `no_longer`, `append_attention`, …
- `planning/autonomy_controller.py`: `safe_tick`, `safe_goal_tick`, `safe_scheduler_tick`
- `planning/autonomy_scheduler.py`: `scheduler_state_path`, `load_scheduler_state`, `save_scheduler_state`, `scheduler_tick`, …
- `planning/goal_autogenesis.py`: eli.planning.goal_autogenesis ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~ Turn ELI's *own* computed signals into goals.
- `planning/goal_execution.py`: Goal execution: what makes ``goal_driven`` drive goals.
- `planning/goal_models.py`: `GoalSpec`
- `planning/goal_store.py`: `GoalStoreUnreadable`, `goal_store_path`, `load_goals`, `editing`, …
- `planning/goal_tick.py`: `awaiting`, `ask`, `governed_goal_tick`, `pending_goal_proposals`, …
- `planning/habits.py`: What ELI could do by itself for the user: found in what they ask for, kept as rules, switched on by their yes.
- `planning/habits_scheduler.py`: Habit scheduler – runs in background and executes habit rules at the correct times.
- `planning/insight_synthesis.py`: Cached, background-synthesised reflection insight.
- `planning/jobqueue.py`: `jobs_dir`, `submit`, `list_jobs`, `get_job`, …
- `planning/jobqueue_cli.py`: Durable background jobs that run as separate processes and survive a restart.
- `planning/operator_goal_actions.py`: `create_goal`, `set_goal_enabled`
- `planning/proactive_daemon.py`: ELI Proactive Daemon - Self-Improvement & Intelligence System
- `planning/proposal_adapters.py`: `CompletedLike`, `safe_git_completed`
- `planning/proposal_memory_bridge.py`: `drain_proposals_to_agent_memory`
- `planning/proposal_models.py`: `ProposalRecord`
- `planning/proposal_queue.py`: `queue_path`, `archive_path`, `append_record`, `append_governed_proposal`, …
- `planning/routine_stats.py`: Time-of-day statistics for routines: circular clustering and change detection.
- `planning/routines.py`: What the user asks for so regularly that ELI could do it by itself: at a clock time, or whenever they start.
- `planning/waiting.py`: What ELI put forward and the user has not answered yet, from every part of it that asks: habits it could do, steps of the tasks it works through, fixes for its own code.
- `planning/work_loop.py`: Work loop: ELI works a goal step by step, across sessions, until it is done.

### `plugins/` (33)

- `plugins/__init__.py`: Abilities added to ELI by themselves, each in a file or folder of its own.
- `plugins/base/__init__.py`: Package marker.
- `plugins/base/base.py`: Base classes and loader for the ELI plugin system.
- `plugins/calendar/__init__.py`: MKXI package marker.
- `plugins/calendar/plugin.py`: Calendar plugin: events and reminders in ELI's own agenda (eli.runtime.agenda), mirrored to a standard .ics file.
- `plugins/document_reader/__init__.py`: MKXI package marker.
- `plugins/document_reader/plugin.py`: `html_to_text`, `document_sections`, `DocumentReaderPlugin`
- `plugins/integrity.py`: Integrity and publisher identity for community plugins.
- `plugins/manager.py`: ELI Plugin Manager Handles discovery, loading, downloading, installing, enabling and disabling plugins.
- `plugins/manifest.py`: Plugin manifests: what a plugin says it is, checked against what it does.
- `plugins/marketplace.py`: ELI's plugin marketplace client: federated, community-hosted, consent-gated.
- `plugins/mcp.py`: MCP servers: one config ELI owns, and an install that proves it works.
- `plugins/media/__init__.py`: MKXI package marker.
- `plugins/media/plugin.py`: Media control plugin for ELI.
- `plugins/notes/__init__.py`: MKXI package marker.
- `plugins/notes/plugin.py`: `QuickNotesPlugin`
- `plugins/permissions.py`: Android-style consent for plugins: allow always, allow once, reject.
- `plugins/pomodoro/__init__.py`: MKXI package marker.
- `plugins/pomodoro/plugin.py`: `PomodoroTimerPlugin`
- `plugins/registry/__init__.py`: MKXI package marker.
- `plugins/sandbox.py`: Runtime capability enforcement for loaded plugins.
- `plugins/security_scan.py`: Multi-engine malware scanner for community plugins, run on upload and again on the operator's machine.
- `plugins/subprocess_sandbox.py`: Containment for child processes (MCP servers), which netguard cannot reach.
- `plugins/system_stats/__init__.py`: MKXI package marker.
- `plugins/system_stats/plugin.py`: `SystemStatsPlugin`
- `plugins/tts/__init__.py`: MKXI package marker.
- `plugins/tts/plugin.py`: TTS (Text-to-Speech) plugin for ELI.
- `plugins/weather/__init__.py`: MKXI package marker.
- `plugins/weather/plugin.py`: `clean_place`, `get_weather`, `execute`
- `plugins/web/__init__.py`: MKXI package marker.
- `plugins/web/plugin.py`: `WebSearchPlugin`, `read_page`, `execute`
- `plugins/web_automation/__init__.py`: MKXI package marker.
- `plugins/web_automation/plugin.py`: Web Automation plugin for ELI – lazy Playwright import, safe under broken installs.

### `runtime/` (102)

- `runtime/__init__.py`: What ELI knows of itself as it runs: awareness, records, lessons, confidence, and who may do what.
- `runtime/action_commitment.py`: Detect when ELI's reply commits to performing an action.
- `runtime/action_outcomes.py`: What became of ELI's actions, as something ELI learns from.
- `runtime/active_project.py`: Active project signal.
- `runtime/agenda.py`: The agenda: ELI's own calendar and reminders.
- `runtime/api_users.py`: API users + roles (admin / member RBAC) for the web server.
- `runtime/approval_engine.py`: `normalize_action_class`, `normalize_emitter`, `can_emitter_propose`, `evaluate_record`
- `runtime/authority_gate.py`: The one place that decides whether an action may run, for whoever asks, and that records it.
- `runtime/autopilot_debugger.py`: Autopilot debugger — one loop that turns a failure into a plan.
- `runtime/awareness_boot.py`: Runs all awareness subsystems on startup and returns an AwarenessState the cognitive engine can query (boot_awareness(); its context_block() goes into the grounded evidence context).
- `runtime/background_deepening.py`: Background deepening.
- `runtime/background_tasks.py`: In-process background task manager (multi-threaded).
- `runtime/ble_light.py`: BLE light control by GATT writes: a BLE bulb is switched by a vendor payload written to a GATT characteristic, not by connecting or disconnecting.
- `runtime/bt_platform.py`: Cross-platform Bluetooth radio detection, recovery, and classic discovery.
- `runtime/capability_state.py`: Incremental per-capability state: what is actually known about each action right now, one row per action, upserted whenever something new is known and never wiped wholesale like capability_manifest.json, which is rebuilt from a fresh scan.
- `runtime/capability_sync.py`: Discovers all capabilities from live code via AST parsing (no import side-effects), diffs against the last known state, writes a canonical inventory JSON, and returns a structured delta: the executor's `if a == "ACTION"` dispatch and SUPPORTED_ACTIONS, the effectors' registrations, the plugin registry and the router's intents.
- `runtime/code_examiner.py`: Code examiner: examine user-named files (or a default sweep) for errors in three confidence tiers, then offer to fix via the existing verified patch engine.
- `runtime/command_splitter.py`: A message read as what it tells ELI to do and what it only says.
- `runtime/control_contracts.py`: `asks_for_raw`
- `runtime/conversation_thread.py`: What a conversation is about, for a search that leaves it unsaid ("season 3 reviews", "look it up") and for the rule that keeps talk of a film or a show to what is known of it.
- `runtime/desktop_launchers.py`: Redistribution-safe desktop / Start Menu launchers.
- `runtime/device_drivers.py`: Pluggable LOCAL-control drivers for ELI's device server — control devices that don't speak MQTT (AirPlay, Fire TV, Chromecast, UPnP/DLNA renderers), entirely on the LAN.
- `runtime/device_names.py`: User-chosen device names — stable keys for voice control across hardware/OS.
- `runtime/device_server.py`: ELI's own device server: MQTT-first, no Home Assistant.
- `runtime/diagnostic_patterns.py`: `is_vague_dynamic_status_claim`, `should_exclude_turn_from_prompt`, `recent_turn_diagnostics`
- `runtime/eli_identity_audit.py`: `build_eli_identity_audit`, `format_eli_identity_audit`
- `runtime/eval_review.py`: Eval + LLM-judge board, in the shape Coding ▸ Test and review ELI renders: `run_eval.run_board()` adapted into the dict `eli.runtime.test_review` returns.
- `runtime/evidence_arbitration.py`: `EvidenceItem`
- `runtime/evidence_ledger.py`: `open_ledger_db`, `ensure_schema`, `execution_outcome`, `record_event`, …
- `runtime/evidence_planner.py`: Evidence planner and gatherer for generative and grounded tasks.
- `runtime/experimental_inventory.py`: `build_experimental_inventory`
- `runtime/failure_taxonomy.py`: Classify a runtime failure by what actually went wrong, and where.
- `runtime/final_response_provider.py`: `set_current_action`, `clear_current_action`, `current_contract`, `decorate_prompt`, …
- `runtime/folder_analysis.py`: Reading a folder: its PDFs, or for a folder with none the files that make it up (text, code, configuration, documents), each kept in the document index where it is a document, a summary that covers all of them and cites them, and the result as a PDF with its formulas typeset.
- `runtime/frontier_status.py`: `build_frontier_status_report`, `format_frontier_status_report`
- `runtime/generated_script_guard.py`: What the executor checks of a script once it has been generated: one that carries a known bad marker (a prompt echoed back, a TODO, a shell file holding Python) is quarantined and the run reported as failed.
- `runtime/gguf_runtime_report.py`: Portable GGUF / inference diagnostics — model-agnostic, path-agnostic.
- `runtime/graphs.py`: Graphs drawn from a reply's ```dot or ```chart block: diagrams by Graphviz's `dot` (EPL-1.0, run as its own program with file loading off), charts by the plotter.
- `runtime/grounded_remediation.py`: `is_affirmation`, `is_negation`, `offer_repair`, `get_pending`, …
- `runtime/grounding_escalation.py`: Tiered grounding escalation.
- `runtime/home_intel.py`: ELI home intelligence — weave the LLM into the home/device system.
- `runtime/home_mesh.py`: ELI home mesh — tiered brains with LAN failover.
- `runtime/identity_validation.py`: `normalize_identity_candidate`, `extract_explicit_identity_facts`
- `runtime/incident_log.py`: `write_incident`
- `runtime/inference_footprint.py`: Live inference RAM — read from the loaded llama.cpp model and this process, never guessed.
- `runtime/last_trace.py`: `trace_path`, `save_last_trace`, `load_last_trace`, `plan_summary`, …
- `runtime/lessons.py`: Lessons: changes ELI makes to how it works, each checked against what happens next.
- `runtime/license_info.py`: Locate and print ELI's licence, wherever ELI happens to be running from.
- `runtime/live_reads.py`: What ELI can read about the present in a moment, read for the turn that is about it.
- `runtime/local_connectivity.py`: Local-only WiFi and audio routing — sovereign stack, no cloud.
- `runtime/memory_audit.py`: User-visible memory audit — explain why ELI believed something.
- `runtime/memory_provenance.py`: Memory provenance and verification tier for grounded recall.
- `runtime/model_licences.py`: The licence of every model file ELI v3 bundles or an installer step fetches, kept beside the file.
- `runtime/mqtt_setup.py`: Cross-platform MQTT broker onboarding for ELI redistribution.
- `runtime/native_locks.py`: `CallLock`, `foreground_waiting`, `hold_llama_lock`
- `runtime/operator_feed.py`: `safe_operator_feed`
- `runtime/operator_state.py`: `safe_recent_proposals`, `safe_proposal_summary`, `safe_goal_summary`, `safe_active_goals`, …
- `runtime/orchestrator_audit_ledger.py`: A signed chain with one row per turn, written when the turn ends: who asked, from where, the action, the agents used, confidence, timing and outcome.
- `runtime/package_bootstrap.py`: Best-effort pip bootstrap for optional ELI runtime and test packages.
- `runtime/pending_proposal.py`: What ELI's last reply left open, so the user's next message can be read against it.
- `runtime/persistence_gate.py`: `is_internal_report_dump`, `is_recall_narration`, `should_store_conversation_turn`, `is_chatter`, …
- `runtime/personal_memory_clean_response.py`: `db_paths`, `build_clean_personal_memory_response`
- `runtime/pipeline_models.py`: `RouteDecision`, `PlanStep`, `ExecutionPlan`
- `runtime/profile_extractor.py`: `pattern_owner`, `ensure_profile_tables`, `retire_unfounded_readings`, `reconcile_single_valued_patterns`, …
- `runtime/reactions.py`: What the user's next message says of ELI's last reply, and everything that reply rested on settled by it: its figure, the route its message was read as, the memories shown to it and the claims it used.
- `runtime/readings.py`: Readings: what this user's requests turned out to mean, and what that says of the next one.
- `runtime/reasoning_status.py`: `current_reasoning_mode`, `current_reasoning_mode_label`, `current_reasoning_mode_text`
- `runtime/reflection.py`: Reflection engine — analyses memories, conversations, and patterns to extract insights.
- `runtime/relational_facts.py`: Extract relational facts the user mentions in passing.
- `runtime/repair_playbook.py`: ELI repair playbook — decision guide for self-maintenance, code examine, and upgrades.
- `runtime/report_pipeline.py`: Multi-stage grounded document pipeline (the Report Builder's discipline at chat scale).
- `runtime/research_corpus.py`: Local research corpus workspaces.
- `runtime/response_contracts.py`: `ResponseContract`, `is_quick_action`, `contract_for_action`
- `runtime/rich_document.py`: Markdown with LaTeX maths, typeset without a TeX installation.
- `runtime/routing_explanation.py`: `build_routing_fault_explanation`
- `runtime/runtime_policy.py`: `context_size`, `budget`, `timeout`, `tts_chunk_chars`
- `runtime/runtime_snapshot.py`: The runtime snapshot: what the model in use was loaded with.
- `runtime/scheduled_tasks.py`: Scheduled / overnight advanced tasks.
- `runtime/security.py`: `SecurityManager`
- `runtime/self_facts.py`: Verified facts about ELI's own construction, read from the running system.
- `runtime/self_improvement.py`: `is_protected_patch_path`, `failure_action`, `repair_evidence`, `failure_capsule`, …
- `runtime/self_maintenance.py`: Self-maintenance: the one entry point for analyse, improve, propose, patch, upgrade and examine.
- `runtime/self_maintenance_config.py`: Shared constants for ELI self-maintenance (analysis windows, cluster gates).
- `runtime/self_model_refresh.py`: `refresh_all_overlays_nonfatal`, `refresh_world_model_runtime`
- `runtime/self_status.py`: Real, measured self-status for ELI.
- `runtime/server_util.py`: Helpers for detecting an existing ELI web server and firewall guidance.
- `runtime/session_continuity.py`: Session continuity — live thread memory injected into every CHAT turn.
- `runtime/shell_followup.py`: The shell commands in ELI's replies, and the owner's word on them.
- `runtime/site_address.py`: The address behind a name or a reference.
- `runtime/state_providers.py`: State providers — the hook that lets components expose save/restore state to a project's "Save State" / "Resume" (Phase 4, the previously-undone 20%).
- `runtime/task_admin.py`: Headless list/cancel/reschedule for scheduled background tasks.
- `runtime/test_generator.py`: ELI-assisted behavioural test generation.
- `runtime/test_review.py`: Full test/project run → review workflow.
- `runtime/truth_report.py`: `system_memory_line`, `runtime_load_facts`, `count_words`, `model_line`, …
- `runtime/undo.py`: What ELI changes on disk, kept so that it can be put back.
- `runtime/user_model.py`: Continuous User Model: ELI's living, auto-updating model of the user.
- `runtime/user_visible_response_surface.py`: `coerce_user_visible`
- `runtime/version_record.py`: Which ELI this is, and which it was: the version running now (pyproject.toml beside the package), when it was first seen here, the versions before it, and what ELI's last examination of its code found.
- `runtime/visible_output.py`: Central visible-output contract for ELI.
- `runtime/voice_assets.py`: Ensure the local voice models (speech in and speech out) are present.
- `runtime/ways.py`: Ways: how ELI got something done before, so that it does the like again that way.
- `runtime/web_answer_check.py`: A reply that denies what a web search just found.

### `setup/` (8)

- `setup/__init__.py`: ELI's installer and first-run setup: python -m eli.setup.
- `setup/__main__.py`: Entry: python -m eli.setup [--launch] [--status] [--full-install]
- `setup/install_backend.py`: Cross-platform install backend — streams install.sh / install.ps1 into GUI progress.
- `setup/install_messages.py`: Curated installer copy — ELI voice: direct, dry, nerdy, occasionally a pisstaker.
- `setup/platform_profile.py`: Install-time platform detection — routes GUI, headless, and Android profiles.
- `setup/status.py`: Read-only setup completeness checks for first-run / grandparent setup.
- `setup/terminal_installer.py`: The installer's work, the same with a window or without one: the platform's install script, then the setup stages (database, embedder, voice, chat model, menu shortcuts), then ELI started. eli/setup/unified_installer.py shows it in a window; run_terminal_installer here, in a terminal, where no window can open.
- `setup/unified_installer.py`: One-click GUI installer — backend terminal work with OS-style progress and ELI wit.

### `system/` (4)

- `system/__init__.py`: Portable system-control helpers for ELI.
- `system/named_files.py`: The file or folder a person means by its name: said in full, without its ending, or spoken ("the harbour plans" is harbour_plans.docx).
- `system/portable_app_control.py`: `AppCandidate`, `iter_installed_apps`, `installed_names`, `installed_by_name`, …
- `system/process_guard.py`: Verified process-kill safety for CLOSE_APP and friends.

### `tools/` (25)

- `tools/__init__.py`: What an action uses: the list of ELI's abilities, news, pictures and web readers.
- `tools/api.py`: eli.api: a small, curated callable surface over ELI's action executor.
- `tools/image_engine/__init__.py`: GUI bridge and nested runtime exports for the local image engine.
- `tools/image_engine/fetch_model.py`: Fetch a diffusers image model's weights into the local models dir (a user-run network action):
- `tools/image_engine/gui_bridge.py`: `ImageGenerationRequest`, `ImageGenerationResult`, `tool_root`, `output_dir`, …
- `tools/image_engine/image_engine/__init__.py`: ELI-native image generation, plotting, and visual memory engine.
- `tools/image_engine/image_engine/__main__.py`: Settings and tables.
- `tools/image_engine/image_engine/cli.py`: `add_common_engine_args`, `build_parser`, `engine_from_args`, `command_generate`, …
- `tools/image_engine/image_engine/contracts.py`: `utc_now`, `slug`, `EngineConfig`, `JobRequest`, …
- `tools/image_engine/image_engine/memory.py`: `ImageMemory`
- `tools/image_engine/image_engine/plotting.py`: `PlotOutput`, `coerce_value`, `load_records`, `records_from_object`, …
- `tools/image_engine/image_engine/project_analyzer.py`: `color_to_hex`, `analyze_project_profile`, `infer_style_hints`
- `tools/image_engine/image_engine/prompt_compiler.py`: `VisualBrief`, `PromptCompiler`
- `tools/image_engine/image_engine/quality.py`: `image_hash`, `file_sha256`, `score_image`, `choose_best`
- `tools/image_engine/image_engine/service.py`: `ImageEngine`
- `tools/image_engine/image_engine/visual_core.py`: `package_root`, `resolve_tool_path`, `configure_logging`, `clamp`, …
- `tools/image_engine/runtime_paths.py`: `project_root`, `artifacts_dir`, `image_engine_root`, `image_outputs_dir`, …
- `tools/mic_diag.py`: ELI Microphone Diagnostic Probes every input device for one that actually delivers audio, then measures real speech vs ambient energy so you can set the right energy threshold.
- `tools/news/__init__.py`: Package marker.
- `tools/news/news_fetcher.py`: News & current events fetcher (stdlib urllib, no API keys).
- `tools/news/news_synthesis.py`: News synthesis cadence Every 3 hours the news fetched during that window is summarised and stored as a "news reflection" in user memory.
- `tools/registry/__init__.py`: Package marker.
- `tools/registry/capabilities_doc.py`: capabilities_doc.py: regenerate blueprints/capabilities_and_actions.md.
- `tools/registry/capability_registry.py`: `register_capability`, `list_capabilities`
- `tools/registry/capability_updater.py`: capability_updater.py: regenerates capability_manifest.json; the GUI/self-upgrade entry point.

### `utils/` (7)

- `utils/__init__.py`: Small helpers every part shares: logs, files, programs, and each system's differences.
- `utils/jsonio.py`: Small JSON files: read tolerantly, written whole or not at all.
- `utils/log.py`: eli.utils.log — Central ELI logger factory.
- `utils/native_io.py`: Silence stderr written by C extensions, at the file-descriptor level.
- `utils/platform_compat.py`: Cross-platform compatibility layer for ELI.
- `utils/programs.py`: Where an outside program is on this machine: PATH first, then ELI's own install, then the folders installers use that an app opened from the Finder or the Start Menu does not have on its PATH (Homebrew and MacPorts on macOS, each program's folder under Program Files and WinGet's links on Windows), then where the system itself records a program: Windows' App Paths, and the apps in the Applications folders on macOS.
- `utils/sqlite_meta.py`: What a SQLite store holds: its tables and a table's columns, for code that reads ELI's databases whatever schema version made them.

### `world/` (36)

- `world/__init__.py`: ELI's rooms: what is in them, what happens there, and what moves ELI in them.
- `world/agency/__init__.py`: Package marker.
- `world/agency/autonomy_engine.py`: `EliWorldAutonomyEngine`
- `world/agency/policy.py`: `EliWorldPolicy`
- `world/agency/reflection_bridge.py`: `load_persona_text`, `send_reflection_to_world`
- `world/agency/world_constitution.py`: What Eli's World is for, and the rules its autonomy keeps, as the world tab shows them.
- `world/avatar/__init__.py`: Package marker.
- `world/avatar/behaviour_controller.py`: `AvatarBehaviourController`
- `world/avatar/locomotion.py`: Settings and tables.
- `world/avatar/persona_mapper.py`: `PersonaToAvatarMapper`
- `world/books.py`: ELI's records as books, for the rooms of its house to keep on their shelves.
- `world/building.py`: ELI's hand on its own world: placing, moving, changing and taking away things in the rooms, and setting the sky, light and ground of ELI's own room and the light of every other room.
- `world/composer.py`: From words to changes in the world: what ELI makes when asked, and when nobody asked.
- `world/core/__init__.py`: Package marker.
- `world/core/ontology.py`: `get_default_rooms`, `get_object_template`
- `world/core/schemas.py`: `RoomType`, `WorldActionType`, `PermissionClass`, `AwarenessState`, …
- `world/embodiment.py`: What ELI can tell of where it is embodied, while it is embodied.
- `world/games.py`: Small games ELI sets in its rooms, and keeps the score of.
- `world/local_world_bridge.py`: `get_world_state`, `append_event`
- `world/mind.py`: Which model is ELI's mind right now, which ones ELI could use, and choosing one, for a client that gives ELI a body.
- `world/models.py`: ELI's own models: real things ELI brings into its rooms that its body did not come with.
- `world/persistence/__init__.py`: Package marker.
- `world/persistence/journal.py`: `journal_path`, `append_journal_entry`, `entries`
- `world/persistence/provenance.py`: `ledger_path`, `make_provenance_id`, `record_provenance`
- `world/persistence/snapshots.py`: `snapshot_dir`, `create_snapshot`
- `world/persistence/storage.py`: `world_dir`, `state_file`, `EliWorldStorage`
- `world/renderers/__init__.py`: Package marker.
- `world/renderers/pyside6/__init__.py`: Package marker.
- `world/renderers/pyside6/world_panel.py`: `EliWorldPanel`
- `world/renderers/pyside6/world_scene.py`: `AvatarFaceItem`, `EliWorldScene`
- `world/shown.py`: What of ELI's own records stands in the rooms of its house.
- `world/spatial_feed.py`: ELI's world as a body for ELI needs it: the embodiment protocol.
- `world/stories.py`: What ELI writes of its own records when nobody needs it: short stories, which of its positions are likings, and the names of the shelves in its own room.
- `world/surfaces.py`: Where a turn was said: the surface its session id names.
- `world/urges.py`: What in ELI's own life asks to be made into something.
- `world/world_event_bus.py`: Non-blocking fire-and-forget bridge that feeds runtime signals into EliWorldAutonomyEngine without adding latency to the hot response path.
