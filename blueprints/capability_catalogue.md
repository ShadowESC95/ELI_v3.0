# ELI Capability Catalogue — every action & module, what it actually does

> Every action and every module of ELI, read from the handlers and modules themselves.
>
> **Method.** Action list comes from the live `capability_manifest.json` (**248**
> entries; 217 routable, 247 in the executor's supported list, 248 in either),
> verified against the `executor_enhanced.py` dispatch. **The always-current,
> auto-generated action list with activation phrases is
> `capabilities_and_actions.md`** — this catalogue is the deeper module-level read.
> Behaviour grounded in the handlers and the
> subsystem blueprints. Where a description is inferred from name+structure
> rather than a line-by-line handler read, it is marked *(inferred)*.
>
> **Coverage:** every action in the manifest (Part 1), every module under `eli/` (Parts 2–4 and 7).

---

## Headline finding: 248 is real but aliased

The manifest's 248 entries are honest (*measured* by `capability_sync`, not asserted)
but inflated by **alias families** — multiple action names routing to one
behaviour. Collapsed, there are roughly **~110 distinct capabilities**. Alias
families are grouped below so the real surface is visible.

---

## 1. Conversation & reasoning
| Action(s) | What it does |
|---|---|
| `CHAT` | The default — full cognitive pipeline (router → gradient orchestrator → mode algo → governed output). |
| `ANSWER`, `DIRECT_RESPONSE`, `SAY` | Direct/short response surfaces (lighter than CHAT). *(inferred for some)* |
| `SET_AI_MODE` | Set the reasoning mode (Quick / Normal / Advanced / Research / Expert). Legacy names still accepted as input. |
| `SET_TONE`, `CLEAR_TONE` | Pin a tone for ELI's delivery (words, voice, face) / drop it and return to situation-adaptive delivery. |
| `SET_COMMUNICATION_STYLE` | Persist how the user wants to be spoken to (a reset phrase clears it). |
| `PERSONA_REFRESH` | Reload the persona from the latest profile. |
| `SEQUENCE` | Multi-step action chaining (run a sequence of actions). |
| `MULTI_COMMAND` | The real chained-command executor ("close steam and set an alarm"). Router's `command_splitter.py` splits; the executor runs in topological layers by inferred dependency (`command_dependency_graph.py`, `eli/core/dag`), durably records each step's outcome (`command_sequence_log.py`) so a crash mid-sequence isn't a silent loss and a resubmit within an hour skips steps already known to have succeeded. `SEQUENCE` above is a different, simpler mechanism. |
| `NOOP` | No-op. |

## 2. OS & application control
| Action(s) | What it does |
|---|---|
| `OPEN_APP` = `OPEN_APPLICATION` = `LAUNCH_APP` | Launch an app, resolved from the installed programs (your machine's executables — thousands, indexed live) + `portable_app_control`. On failure → **remediation offer** (real apt/snap/flatpak install on confirmation). |
| `CLOSE_APP` = `CLOSE_APPLICATION` = `EXIT_APP` = `QUIT_APP` | Close/quit an app. |
| `FOCUS_APP`, `HIDE_APP` | Focus / hide a window. |
| `MINIMISE_APP` = `MINIMIZE_APP`, `MINIMISE_WINDOW` = `MINIMIZE_WINDOW`, `MAXIMISE_WINDOW` | Window state control (UK/US spellings aliased). |
| `MINIMISE_ALL`, `RESTORE_WINDOWS`, `TILE_WINDOWS`, `NEXT_WINDOW`, `PREVIOUS_WINDOW` | Desktop window management. |
| `SWITCH_WORKSPACE` | Switch virtual desktop/workspace. |
| `OPEN_SYSTEM_SETTINGS`, `OPEN_AUDIO_SETTINGS`, `OPEN_POWER_SETTINGS`, `OPEN_FILE_SYSTEM`, `OPEN_COMMUNICATION_HUB`, `OPEN_MEDIA_HUB`, `OPEN_NETWORK_BROWSER` | Open specific OS setting panels / hub launchers. |
| `OPEN_IDE`, `OPEN_IN_IDE` | Open the IDE (optionally at a file). |
| `OPEN_BROWSER`, `OPEN_URL` | Open browser / a URL (local hand-off; respects net toggle for fetches). |

## 3. Input & screen control
| Action(s) | What it does |
|---|---|
| `KEYBOARD` | Send keypresses (`os_controller.press_key`). |
| `MOUSE_CONTROL` | Move/click the mouse (`os_controller.mouse_click`). |
| `VOLUME` | Get/set system volume. |
| `SET_CLIPBOARD`, `GET_CLIPBOARD` | Read/write the clipboard. |
| `SCREENSHOT` | Capture the screen. |

## 4. Gaze (webcam eye-tracking)
| Action(s) | What it does |
|---|---|
| `GAZE_ENABLE`, `GAZE_DISABLE` | Start/stop the MediaPipe gaze engine (writes `latest_gaze.json` @10Hz). |
| `GAZE_CALIBRATE` | Run gaze calibration. |
| `GAZE_CLICK` | Move the cursor to where you're looking and click. |
| `GAZE_STATUS` | Report gaze-engine state. |

## 5. Media
| Action(s) | What it does |
|---|---|
| `PLAY_MEDIA` | Play a song/playlist on a named platform (Spotify playlist-tab / YouTube Mix-radio); honest about reachability; explicit platform never falls through to a second. |
| `PAUSE_MEDIA`, `STOP_MEDIA`, `NEXT_MEDIA`, `PREVIOUS_MEDIA`, `REPEAT_MEDIA`, `SHUFFLE_MEDIA` | MPRIS/playerctl transport control. |
| `MEDIA_CONTROL` | Generic media-control dispatch. |
| `SKIP_YOUTUBE_AD` | Skip a YouTube ad. *(inferred)* |
| `NOW_PLAYING` | Report the current track and where it is playing. |

## 6. Files & documents
| Action(s) | What it does |
|---|---|
| `CREATE_FILE`, `CREATE_FOLDER`, `READ_FILE`, `LIST_DIR` | Filesystem ops (path-allowlist gated). |
| `MOVE_FILE`, `COPY_FILE`, `DELETE_FILE`, `PRINT_FILE` | Move or rename, copy, delete (to the system's trash, never erased; undone by "undo that") and print a file named in full, without its ending or as it is spoken (`system/named_files.py`). ELI never deletes in its own work without being told yes. |
| `FIND_FILES` | Find files by name, kind, folder, date or the words in them (`system/file_search.py`): the user's own folders first; it says when it stopped early. |
| `WRITE_EMAIL` | Write an email and open it filled in, in the mail program or webmail. Never sent by ELI. |
| `SUMMARIZE_FILE` | Summarise a file's contents (also the route for "read your persona.auto.txt / settings"). |
| `CONVERT_DOCUMENT` | Convert document formats. |
| `CREATE_DOCUMENT` = `CREATE_DOC` = `DOC_GENERATE` = `GENERATE_DOCUMENT` = `WRITE_DOCUMENT` | Generate a document (the Report-Builder family). |
| `ANALYZE_CSV`, `ANALYZE_PDF`, `ANALYZE_PDF_FOLDER`, `ANALYZE_IMAGE`, `OCR_IMAGE` | Local file-type analysers (CSV stats, PDF text/structure, image VL description, OCR). |

## 7. Vision & screen understanding
| Action(s) | What it does |
|---|---|
| `ANALYZE_IMAGE` | Local GGUF vision-language description of an image. |
| `OCR_IMAGE` | Tesseract OCR text extraction. |
| `AMBIENT_VISION` | Toggle periodic background screen glances. |
| `SCREEN_LOCATE` | OCR-locate a named UI element or word on screen ("the button that says X", "find the word compose"), and click it ("click compose"). |
| `SCREEN_READ_ANALYZE` | Screenshot → analyse what's on screen. |
| `IMAGE_STATUS` | Report vision/image-engine state. |

## 8. Coding & code-repair
| Action(s) | What it does |
|---|---|
| `CODE_SOLVE` | The frontier coding agent: plan → DAG decompose → UCB tree search → verify (syntax/exec/tests) → repair → bug-memory. |
| `GENERATE_SCRIPT` = `CREATE_SCRIPT` = `WRITE_SCRIPT` = `GENERATE_CODE` = `WRITE_CODE` | Generate a script — routes through the coding agent (falls back to inline gen). |
| `GENERATE_PROJECT` | Generate a multi-file project. |
| `EXAMINE_CODE` | Tiered file scan (syntax/import → lint → gated LLM logic review) → offer fix. |
| `FIX_FILE`, `CONFIRM_CODE_FIX`, `CANCEL_CODE_FIX` | Apply/confirm/cancel a verified auto-reverting code fix. |
| `FILE_AUDIT`, `SHOW_DIFF`, `CODE_CHANGES` | Audit a file / show a diff / report recent code changes. |
| `RUN_TESTS`, `TEST_REVIEW`, `GENERATE_TESTS` | Run the pytest suite and summarise the results document / also back up the report, write an errors file and offer fix options / write and sandbox-verify behavioural tests for ELI's own functions. |
| `CODEBASE_GRAPH` | Import graph of ELI's own source: what depends on what (`body/source.py`). |
| `COMPUTER_USE` | The closed observe → decide → act → verify loop over the screen (`execution/effectors/computer_use.py`). |

## 9. Self-management & self-improvement
| Action(s) | What it does |
|---|---|
| `SELF_REPORT` | Grounded runtime self-report (deterministic, from live state). |
| `SELF_ANALYZE`, `SELF_IMPROVE`, `SELF_IMPROVEMENT_LOG` | Analyse failures / surface improvement proposals / show the improvement log. |
| `SELF_PATCH` | Generate+apply a verified self-patch. |
| `APPROVE_CANDIDATE` | Approve or decline a proposed fix to ELI's own code. |
| `AUTOPILOT_DEBUG`, `SELF_REPAIR_PLAYBOOK` | Turn a failure into a plan (root cause, affected files, rollback, patch, validation) / the grounded repair decision guide. |
| `LORA_STATUS`, `LORA_TRAIN` | LoRA fine-tune readiness / run the training pipeline (dry-run from chat; real training via the overnight task). |
| `VERSION_CHANGES` | Which version ELI is, when it was first seen here and the versions before it (`runtime/version_record.py`). |
| `SELF_TEST` | Run self-tests. |
| `SELF_UPGRADE` = `SELF_UPDATE` | Maintenance: git pull, pip, rebuild FAISS/KG, refresh manifest + system index. |

## 10. Introspection & audits (grounded, deterministic)
| Action(s) | What it does |
|---|---|
| `RUNTIME_STATUS`, `RUNTIME_AUDIT` | Live runtime report; RUNTIME_AUDIT also runs **health probes** (plugin mgr, memory, agent bus, habit integrity, recent failures). |
| `GUI_RUNTIME_AUDIT`, `IMPORT_AUDIT`, `DIAGNOSE_WRAPPERS`, `RESOLVE_RUNTIME_PATHS` | GUI/runtime audits, import smoke-audit, executor-wrapper diagnostic, path resolution. |
| `FRONTIER_STATUS`, `ELI_IDENTITY_AUDIT` | Full cross-system matrix / identity-classification audit. |
| `COGNITION_STATUS`, `EXPLAIN_COGNITION_RUNTIME`, `EXPLAIN_MEMORY_RUNTIME` | Cognition + memory runtime explainers (verbatim, deterministic). |
| `EXPLAIN_ALL_REASONING_MODES`, `REASONING_MODE_STATUS` | Describe the 5 reasoning modes / current mode. |
| `EXPLAIN_LAST_RESPONSE`, `EXPLAIN_LAST_FAILURE`, `NAME_SOURCE_AUDIT`, `ROUTING_FAULT_EXPLAIN` | Explain the last answer/failure, the source of your name, or a routing fault. |
| `HARDWARE_PROFILE`, `GPU_STATUS`, `GET_STATUS`, `AWARENESS_STATUS` | Hardware/GPU/general/awareness status. |
| `EXPLAIN_GGUF_DIAGNOSTICS`, `EXPLAIN_FAILURE_LOG`, `TIMESTAMP_DIAG`, `ORCHESTRATION_STATUS` | GGUF load/inference compatibility report / the executor failure log / real clock and timestamp diagnostics / the agent DAG's layers, dependencies and last run. |
| `CALCULATE`, `WORK_OUT` | A sum ELI does itself (powers, roots, sin/cos/tan, logarithms, factorials, percentages, physical constants: the Labs calculator) / something thought out as a step of a task ELI works through by itself (never offered for a message). |
| `HELP`, `LIST_CAPABILITIES` | Help / list the capability surface. |

## 11. Memory & identity
| Action(s) | What it does |
|---|---|
| `MEMORY_RECALL`, `MEMORY_STORE`, `MEMORY_STATS`, `MEMORY_STATUS` | Recall/store memories; memory inventory/stats. |
| `MEMORY_FORGET` | Delete matching memories and everything derived from them, after confirmation. |
| `MEMORY_AUDIT` | Why ELI believed something (`runtime/memory_audit.py`). |
| `PERSONAL_MEMORY_SUMMARY`, `PERSONAL_MEMORY_DEEP_EXPLAIN` | "What do you know about me" (clean) / deep memory-internals explain. |
| `USER_IDENTITY_SUMMARY`, `USER_INFO_REPORT`, `REFRESH_USER_INFO` | Who-you-are summary / full profile report / rebuild the living profile. |
| `SET_USER_NAME` | Set the user's name. |
| `MESSAGE_TIME_QUERY` | "What time did I first/last message (today)" — from `conversation_turns`. |
| `CLEAR_CHAT_HISTORY` | Clear chat history. |
| `PERSONA_LOCK_SET`, `PERSONA_LOCK_CLEAR`, `PERSONA_LOCK_STATUS` | Lock/unlock/inspect the persona. |

## 12. Habits, proactivity & goals
| Action(s) | What it does |
|---|---|
| `CONFIRM_HABIT`, `DECLINE_HABIT`, `HABIT_STATUS` | Approve/decline a detected habit; report habits. |
| `MORNING_REPORT` | The consolidated morning brief (news digest + activity + attention). |
| `PROACTIVE_START`, `PROACTIVE_STOP`, `PROACTIVE_STATUS` | Control the proactive daemon. |
| `EXECUTE_GOAL` | Work on a task step by step until each thing it asks for is shown to be done. Taken from the message itself when one part goes by what another finds, or when it changes files no single action handles. |
| `UNDO` | Put back what ELI's last turn, or a goal, changed on disk. |
| `RESUME_TASK` | Explicit "continue/resume the X project" — `goal_store.find_task()` finds it also when it no longer comes to mind, says when it was last touched, says plainly when nothing matches rather than guessing. |
| `BACKGROUND_JOBS`, `CHECK_JOB` | List background tasks / check a job id. |
| `SCHEDULE_TASK`, `LIST_TASKS`, `CANCEL_TASK`, `RESCHEDULE_TASK` | Schedule overnight/timed work; list, cancel or move a scheduled task (`runtime/task_admin.py`). |
| `GOAL_PROGRESS` | "How is the task going?": the steps of every task being worked, and the finished and given-up ones. |
| `GET_PROPOSALS` | ELI's self-generated proposals/goals from observed signals. |

## 13. Self-healing remediation (Linux)
| Action(s) | What it does |
|---|---|
| `CONFIRM_PENDING_REMEDIATION`, `CANCEL_PENDING_REMEDIATION` | A failure ELI knows a repair for (an app that is not installed) comes with an offer: a yes shows the plan, a second yes carries it out and checks it, a no drops it. |

## 14. Voice & transcription
| Action(s) | What it does |
|---|---|
| `DICTATE`, `TRANSCRIBE` | Dictation / transcribe audio (faster-whisper). |
| `LISTEN_FOR_COMMAND` | One-shot listen. |
| `STT_DIAGNOSTICS` | Diagnose the STT/voice pipeline (mic, ducking, wake gate). |
| `SAY` / `SPEAK` *(plugin: tts)* | Speak text (Kokoro; Qwen3-TTS on a GPU). |
| `LIST_VOICES`, `SET_VOICE`, `DOWNLOAD_VOICE` | List ELI's voices / switch the TTS voice / fetch one of the Kokoro voices. |
| `CREATE_VOICE`, `DESIGN_VOICE` | Make a voice from a recording (Qwen3-TTS clone) / build a style voice from a base voice with pitch, speed and effects. |
| `WAKE_SET`, `WAKE_TRAIN`, `WAKE_ENROLL`, `TRAIN_VOICE` | Set the wake word / train the local wake-word model / record the user saying it and retrain / learn the user's voice and tone. |
| `SPEAKER_ENROLL`, `LIST_SPEAKERS` | Speaker identification for shared machines (`perception/speaker_id.py`): learn a person's voice ("enroll speaker Robin"); who is known, who is speaking, and whether an unknown voice may give commands. |

## 15. Time, timers & utility
| Action(s) | What it does |
|---|---|
| `TIME` = `GET_TIME`, `DATE` = `GET_DATE` | Current time / date. |
| `SET_TIMER`, `SET_ALARM` | Timers/alarms. *(inferred)* |
| `CHECK_CHRONAL_ALIGNMENT` | Easter-egg: "Chronal alignment nominal. Local time: …" (a playful time report). |
| `DATA_FABRICATOR` | Generate a document from a topic (via CREATE_DOCUMENT) **and open it in an editor** (code/gedit/kate/nano). |
| `RUN_CMD`, `SHELL_EXEC` | Run a shell command. One that only reads runs; any other waits for the owner's yes, unless `ELI_ALLOWED_CMDS` lists it or ELI Full Control is on. |

## 16. Plugins (management)
| Action(s) | What it does |
|---|---|
| `PLUGIN_LIST`, `PLUGIN_SEARCH`, `PLUGIN_STATUS` | List installed / search registry / status. |
| `PLUGIN_INSTALL`, `PLUGIN_UNINSTALL`, `PLUGIN_ENABLE`, `PLUGIN_DISABLE` | Install/remove/enable/disable a plugin. |
| `MCP_LIST`, `MCP_STATUS`, `MCP_TOOLS`, `MCP_CALL` | List configured MCP servers / their status / the tools they expose / call one. |
| `MCP_ADD`, `MCP_REMOVE`, `MCP_DOCTOR` | Add an MCP server (switched off until enabled) / remove one / launch preflight and handshake check. |

## 17. Plugin-backed capabilities
| Action | Plugin | What it does |
|---|---|---|
| `WEB_SEARCH` | web | DuckDuckGo/SearXNG web search (toggle-gated). |
| `GET_WEATHER` | weather | Local geocode + open-meteo (toggle-gated). |
| `NEW_NOTE`/`WRITE_NOTE`, `LIST_NOTES`, `SEARCH_NOTES` | notes | Markdown notes with FTS. |
| `ADD_EVENT`, `LIST_EVENTS`, `REMOVE_EVENT` | calendar | ELI's own local calendar and reminders (`runtime/agenda.py`): add, move, list, remove. Mirrored to `calendar.ics`. |
| `POMODORO_START`, `POMODORO_STOP`, `POMODORO_STATUS` | pomodoro | Focus timers. |
| `CPU_USAGE`, `RAM_USAGE`, `SYSTEM_STATS` | system_stats | CPU/RAM/disk/network. |
| `SMART_HOME` | executor and device server | Smart-home control via ELI's own MQTT device server (ESPHome / Tasmota / Zigbee2MQTT); rooms, scenes, real automations. Home Assistant removed. |
| `SPEAK` | tts | Text-to-speech. |
| `NEWS_FETCH` | (executor + news tool) | Fetch + synthesise news (rolling 3-hourly reflections → 24h digest). |
| `WEB_FETCH` | (executor) | Read a linked web page and answer about it (Net-gated). |

*(Also reachable: `web_automation` plugin — Playwright browser navigate/search/screenshot; `document_reader` plugin — PDF/docx read+index.)*

## 18. ELI's world
| Action(s) | What it does |
|---|---|
| `PLAY_GAME`, `STOP_GAME` | Make up a small game for ELI's rooms (targets, catch, sort, order, hide) where the user stands in ELI VR / stop it (`world/games.py`). |
| `IMPORT_MODEL`, `FETCH_MODEL` | Bring a `.gltf`/`.glb` file on this computer into ELI's rooms / fetch a CC0 model of a thing (Net-gated) (`world/models.py`). |

---

## Reading note
Alias families that collapse the count: app-open (3), app-close (4), minimise
(4 across window/app + UK/US), document-generate (5), script/code-generate (5),
time/date (2 each), self-upgrade/update (2). Removing pure aliases yields
**~110 genuinely distinct capabilities** — still an unusually broad surface for a
local single-user assistant, spanning OS control, media, files, vision, gaze,
voice, coding, memory, introspection, autonomy, remediation, and plugins.

---

# Part 2 — `runtime/` module catalogue (103 files, 36.0k lines)

The largest package. It's the **grounding/governance + introspection + plumbing**
layer that wraps the probabilistic model. Grouped by function:

## Grounding & anti-confabulation
| Module | LOC | Role |
|---|---|---|
| `runtime_snapshot.py` | 104 | What the model in use was loaded with: written by the load, read by every ELI process on the machine. |
| `grounding_escalation.py` | 643 | When a **checkable factual** question is poorly grounded by the bus, escalates through agent tiers instead of letting the model confabulate (the "Orlo's real name" failure class). A clarification of an earlier question (`clarifies_a_question`) and "the new one" of what the talk is about are looked up. |
| `diagnostic_patterns.py` | 86 | Regexes that catch vague/dynamic status confabulation ("currently processing updates…") and image-status fabrication. |
| `control_contracts.py` | 56 | Which actions report ELI's own state, which of them are explained in words, and whether the user asked for the raw output. |
| `persistence_gate.py` | 189 | Gates what gets stored — refuses to persist internal dumps / error-pattern noise as memory. |

## Self-honesty / introspection / self-reporting
| Module | LOC | Role |
|---|---|---|
| `truth_report.py` | 235 | Runtime truth report (git, nvidia, GGUF runtime, import health). |
| `frontier_status.py` | 373 | Full cross-system status matrix (runtime/memory/awareness/proactive/image/world/chatflow). |
| `eli_identity_audit.py` | 400 | Identity-classification audit (source inventory, contract counts, capability matrix). |
| `reasoning_status.py` | 139 | Current reasoning-mode reporting. |
| `experimental_inventory.py` | 139 | Inventory of experimental projects. |

## Self-improvement & code-awareness
| Module | LOC | Role |
|---|---|---|
| `self_improvement.py` | 1921 | Failure logging/clustering, patch generate→verify→apply→**auto-revert**, full patch cycle, plugin-stub gen. |
| `code_examiner.py` | 859 | Tiered file error scan (syntax/import → lint → gated LLM) → offer → verified fix. |
| `capability_sync.py` | 458 | **AST-discovers** the live capability surface, diffs, writes `capability_manifest.json` — this is why the count is *measured*, not asserted. |
| `generated_script_guard.py` | 79 | Checks a generated script or document after it is written and **quarantines invalid scripts**; writes none itself (the one generator is `execution/effectors/coding.py`). |

## Self-healing remediation
| Module | LOC | Role |
|---|---|---|
| `grounded_remediation.py` | 1534 | Diagnoses failures (missing app/path/browser) → builds an apt/snap/flatpak repair plan → offers → **executes** (sudo terminal, lock-handling, verify). |
| `incident_log.py` | 17 | Writes incident records. |

## Awareness & boot
| Module | LOC | Role |
|---|---|---|
| `awareness_boot.py` | 301 | Boots all awareness subsystems at startup, returns an `AwarenessState` the engine queries. Its live self-model line goes in every prompt and does not name the avatar's room (the room reaches the model only when the person asks about ELI's world). |
| `action_commitment.py` | 322 | Detects when ELI's reply commits to an action. The engine then runs it only if it is a read (news, weather, calendar listing) or something the user's own message asked for; anything that changes state waits for a "yes". |

## Autonomy / operator (governed)
| Module | LOC | Role |
|---|---|---|
| `operator_state.py`, `operator_feed.py` | ~160 | Operator console state: proposals, goals, self-model status, event feed. |
| `pending_proposal.py` | 986 | What ELI's last reply left open, while that conversation goes on: the steps it offered (`read_reply`: actions, tasks ELI does by writing, explicit-only, what it said it would do before a "Deal?"), the question it ended on, a detail an action asked for, and where to save what it wrote (`destination`, `what_was_written`). Reads the user's reply against it: `is_consent`, `chosen_items`, `selection`, `is_the_detail`. |
| `agenda.py` | 1092 | ELI's calendar and reminders: SQLite store, plain-language dates and times (`parse_when`), a notifier thread that delivers what is due (and what was missed while shut), `calendar.ics` mirror, the next 36 hours as a prompt line. |
| `approval_engine.py` | 123 | Who may propose / evaluate a proposal record (governance). |

## Response surfaces & governance
| Module | LOC | Role |
|---|---|---|
| `user_visible_response_surface.py` | 60 | Installs the engine's user-visible response surface (runtime/identity/name-source formatting + streaming coercion). |
| `visible_output.py` | ~75 | Central visible-output contract; stringify/sanitise streamed output. |
| `response_contracts.py` | 71 | Per-action response contracts (`contract_for_action`, `is_quick_action`). |
| `final_response_provider.py` | ~85 | Assemble the final prompt; per-action generation decoration; fastpath context. |

## Personal-memory surfaces
| Module | LOC | Role |
|---|---|---|
| `personal_memory_clean_response.py` | 330 | Clean "what do you know about me" report (reset-aware, poison-filtered, dynamic-fact aging). |
| `routing_explanation.py` | 145 | Why the last requests were read as they were. |
| `profile_extractor.py` | 1847 | Extracts user facts from turns (role/interests/field/"remember that I…"), writes user_patterns + LLM session summaries; recency refresh. |
| `identity_validation.py` | 203 | Validate identity candidates. |

## Typed pipeline plumbing (evidence/packets)
| Module | LOC | Role |
|---|---|---|
| `evidence_ledger.py` | 858 | Records artifacts/events with signatures; recent generated artifacts; status evidence; reliability and success prediction per action; the figures and outcomes the calibration reads; every execution read back for the learning loop (`executor_runs`). |
| `action_outcomes.py` | 723 | What became of ELI's actions, as something it learns from: a run checked against the world, the cause of a failure by the one taxonomy, the chance a run like this works here (by target, shrunk toward the action and every action), what worked instead after such a failure, the alternative to try now or the advice to give, and the record told in words (see `epistemic_dynamics.md` §9). |
| `evidence_arbitration.py` | 64 | Scores competing evidence (stage packets + tool results + goals), dedup-by-fingerprint, keep-max. |
| `pipeline_models.py` | 45 | The typed route and plan records (`RouteDecision`, `PlanStep`, `ExecutionPlan`). |
| `background_tasks.py` | 576 | In-process multi-threaded task manager (heavy work → job id → `CHECK_JOB`). |
| `runtime_policy.py` | 86 | Per-turn budgets/timeouts/context size from runtime snapshot. |

## Security
| Module | LOC | Role |
|---|---|---|
| `security.py` | 127 | `SecurityManager` — fail-closed command/path/app allowlist sandbox. |

---

# Part 3 — `cognition/` module catalogue (57 files, 26.8k lines)

The thinking layer: agents, orchestration, inference, persona, reasoning, governance.

## Orchestration & agents
| Module | LOC | Role |
|---|---|---|
| `agent_bus.py` | 3446 | 15 specialist agents on a dependency DAG (topological layers) + calibrated weight-free confidence aggregation + per-action agent selection. |
| `orchestrator.py` | 1313 | Gradient 12-stage pipeline (all CHAT modes): planner → `retrieve_for_turn()` → `dispatch_specialists()` → heuristic rerank → context assembly. Composes the specialist bus. |
| `learning_coordinator.py` | 88 | S12 `finalize_turn()` — store assistant turn, publish meta, `_learn_from_result()`. |
| `hyde.py` | 36 | Hypothetical-document-embedding query expansion. |
| `reranker.py` | 218 | Candidate reranking (token overlap, source priority, and how readily a memory comes to mind when the recall worked it out). |
| `introspection_agent.py` | 119 | Wraps introspection for the bus (pipeline/memory/runtime/audit). |
| `llm_intent.py` | 613 | LLM intent parsing fallback (GGUF, cached). |
| `action_values.py` | 125 | What an action's arguments may hold, read from their declared words, and a model's lengths, times, days, places and files held to what the user said. |

## Inference
| Module | LOC | Role |
|---|---|---|
| `gguf_inference.py` | 3459 | Model-agnostic GGUF inference: model resolution (no baked model), family-aware chat templating, graceful GPU-layer fallback, streaming, output cleaning, token budgeting. |
| `inference_broker.py` | 543 | Thin GGUF broker (`infer`) used by agents/coding/patching. |

## Reasoning & engagement
| Module | LOC | Role |
|---|---|---|
| `reasoning_modes.py` | 702 | The 5 modes — canonicalisation, per-mode private system instruction, execution contract (samples/branches/stages + dynamic token budget), reasoning-leak stripping. |
| `engagement_tracker.py` | 227 | Session depth tracking → **auto-escalates reasoning mode** (Quick→Normal→Advanced→Research) as a conversation deepens; session narrative. |
| `working_memory.py` | 407 | Turn-scoped pinned facts (pin/absorb/evict/persist/restore). |

## Context & grounding
| Module | LOC | Role |
|---|---|---|
| `context_synthesiser.py` | 550 | Builds the precise prompt context: persona handoff, turns block, vector block, live-runtime brief, budgeting. |
| `grounded_status.py` | 258 | Identity + memory-inventory rendered directly from profile/DBs (direct grounded answers). |

## Persona (the living voice)
| Module | LOC | Role |
|---|---|---|
| `persona.py` | 127 | Canonical persona authority — base + auto sections, preferences, compose/refresh. |
| `persona_updater.py` | 279 | Re-derives the persona overlay from memory/reflection/habits/runtime patterns; KG population; stale-fact aging. |

## Output governance
| Module | LOC | Role |
|---|---|---|
| `output_governor.py` | 1378 | **Canonical** governance: sanitize, role-prefix/identity-drift repair, self↔user confusion repair, style cleanup, confabulation detection, quality scoring, memory-worthiness, GGUF-artifact cleaning (`clean_gguf_artifacts`), evidence validation. |
| `tone_analyzer.py` | 323 | Analyses recent user turns → tone preferences ELI adapts to over time. |

## Profile
| Module | LOC | Role |
|---|---|---|
| `user_info_builder.py` | 674 | The living, versioned user profile: multi-source gather, noise filter, categorise, hash, diff-on-change. |

---

# Part 4 — remaining packages (module catalogue)

## `kernel/` (the engine + boot) — 14.8k lines
| Module | LOC | Role |
|---|---|---|
| `engine.py` | 5221 | `CognitiveEngine` — the conductor: persona, generation settings, the 5 `_run_*` reasoning passes, grounding overrides, synthesis prompt build + the context-bloat cap, fragment/placeholder guards, dispatch gate to bus vs orchestrator, startup loops (reflection/habit/scheduler/self-improve/proactive). |
| `world_model.py` | 267 | Symbolic self-model: Identity/Runtime/Memory/Goal/Capability states + snapshot/merge. |
| `pipeline_trace.py` | 67 | Canonical S01–S12 stage names and `log_pipeline_stage()` observability. |
| `state.py` | 302 | User/runtime state + profile (active user id, name, profile text). |
| `self_upgrade.py` | 440 | Self-upgrade orchestrator (git pull, pip, rebuild FAISS/KG, manifest, system index). |
| `scheduler.py` | 61 | Kernel thread-pool/timer scheduler (generic). |
| `pipeline.py` | 135 | Pipeline step description. |

## `core/` (paths, settings, hardware, safety) — 13.7k lines
| Module | LOC | Role |
|---|---|---|
| `runtime_settings.py` | 1065 | Canonical settings.json load/save, legacy-key migration, portable-path healing/sanitising. |
| `hardware_profile.py` | 2930 | Auto-detect GPU/VRAM/RAM → fit ctx/gpu_layers/batch (KV-cache + compute-buffer reserve); model discovery; hardware authority enforcement. |
| `paths.py` | 767 | Single-source-of-truth path resolution (data/config/cache/db/models/voices…). |
| `startup_hardware_optimizer.py` | 130 | Boot-time hardware optimiser (GPU select, layer/ctx allocation, mode presets). |
| `config.py` | 201 | Thin config shim over runtime_settings (canonical key mapping). |
| `model_download.py` | 1526 | Chat and vision models by hardware tier and role (fast, normal, large) and the embedders, each judged against the machine with one recommended; downloads checked by SHA-256, licence written beside, a file already here linked not fetched. |
| `dag.py` | 363 | **Generic DAG engine** (Kahn topo-order, parallel layers, critical path) — shared by the agent bus + coding engine. |
| `load_plan.py` | 1661 | What a model loads with on this machine, measured by llama.cpp's load simulation on every GPU. |
| `netguard.py` | 550 | **Offline-by-default** socket-level network gate (fail-closed) + `guarded_urlopen`/`http_get_json`. |
| `memory_reset.py` | 393 | Factory-reset of memory/identity (scrub names, clear DBs, backup). |
| `cognition_tunables.py` | 313 | User-tunable knowledge-gathering limits + synthesis cap registry (GUI-surfaced). |
| `grounding.py` | 123 | `is_grounded_query` classifier. |
| `crisis_guard.py` | 84 | STT-robust self-harm detector + persona steering directive. |
| `portable_paths.py`, `legacy_paths.py` | small | Path helpers. The user database path is `paths.user_db_path()`. |

## `memory/` — 10.7k lines
| Module | LOC | Role |
|---|---|---|
| `memory.py` | 4610 | The `Memory` class (95 public methods): semantic store/recall, conversations, habits, failures/improvements, storage policy, upkeep, weight decay, KG bridge, `mark_failure_resolved`, `disable_invalid_habit_rules`. |
| `knowledge_graph.py` | 812 | Entity/relation graph + multi-hop BFS (`related`) + `context_for_prompt` + extract-from-memory. |
| `retrieval.py` | 424 | Shared turn retrieval (`retrieve_for_turn`) with an 8 s cache, time window and `memory_diag` stats. |
| `policy.py` | 355 | Storage policy: origin, dedupe key, forgetting curve, archive rule. |
| `claims.py` | 974 | Bitemporal claims about the user: valid interval, learned-at, supersession, disputes, extraction. |
| `unified_retrieval.py` | 465 | Orchestrator stages consume `retrieve_for_turn` through it. |
| `vector_store.py` | 996 | FAISS index (L2, 1/(1+dist) sim) + the chosen embedder with its own query/passage wording + keyword fallback + auto-rebuild. |
| `memory_truth.py` | 238 | Inspection helpers. |

## `perception/` — 14.9k lines
| Module | LOC | Role |
|---|---|---|
| `audio_stt.py` | 2829 | faster-whisper STT + VoiceGate (wake-word, debounce, incomplete-command wait), self-echo suppression, output ducking at the wake word (the acoustic model on the live mic, then the transcript; a conversation turn's onset in conversation mode), the mic read without a break, per-user voice profile bias learnt from accepted utterances. |
| `near_speech.py` | 348 | Speech at the mic that the machine's own output does not explain: the default sink's monitor as reference, the music's share learnt per band, onsets of the owner's speech over ELI's music. |
| `vision.py` | 633 | Local GGUF VL (Moondream fast / primary), hot-swap with text model, CPU-pinned CLIP, OCR. |
| `tts_router.py` | 1563 | Voice router (Kokoro / Qwen3-TTS / system voice), voice selection, sentence-ahead rendering, unspeakable-fragment guard; plays through the sound server (never a card it holds), at the device's own rate when it refuses the voice's. |
| `tts_kokoro.py` | 483 | Kokoro-82M on the CPU: misaki phonemes without espeak-ng, the unknown-word guess, 36 voices (English and Mandarin). |
| `tts_qwen3.py` | 370 | Qwen3-TTS natural voices and cloning, on a GPU with room for it. |
| `gpu_room.py` | 88 | Room on a GPU for a support model beside the language model. |
| `audio_samples.py` | 111 | A sound file as one channel of float32 samples at the rate a consumer needs (speech input, playback, the wake word, the voice profile): PCM WAV read with the standard library, other formats with soundfile. |
| `os_controller.py` | 820 | Screenshot/keys/mouse/clipboard + `gaze_click`. |
| `screen_locator.py` | 470 | OCR (tesseract) → locate a named UI element on screen. |
| `gaze_engine.py` | 336 | MediaPipe face-gaze + calibration mapper + One-Euro smoothing → `latest_gaze.json` @10Hz. |
| `local_whisper_stt.py`, `ambient_vision.py`, `analyze_{pdfs,image,mesh,csv}.py`, `log_rotation.py`, `voice_worker*.py` | ~1.2k | Whisper backend; ambient glances; file analysers; log rotation; voice workers. |

## `planning/` (autonomy, habits, proactive) — 5.6k lines
| Module | LOC | Role |
|---|---|---|
| `proactive_daemon.py` | 1225 | Background 10-min loop: pattern/code analysis, habit detect+offer, morning report, error tracking. |
| `autonomy_scheduler.py` | 267 | One policy-gated tick: due goals, what waits for the owner, new training examples, and a newer release (looked up once a start, with Net on), which `goal_driven` mode also acts on. |
| `habits.py` | 282 | Habit detection (timestamp→HH:MM clustering), offer/pending state, disabled-by-default. |
| `routine_stats.py` | 120 | Circular clustering, routine shift and lapse detection. |
| `habits_scheduler.py` | 195 | Fires active habits at their time (self-heals legacy rows, once-per-minute dedupe). |
| `goal_store.py`, `goal_models.py`, `goal_tick.py`, `operator_goal_actions.py` | ~700 | Mission goals (priority/cadence/risk/constraints/success-criteria) → governed proposals. |
| `attention_queue.py`, `proposal_queue.py`, `proposal_*.py`, `jobqueue*.py`, `autonomy_controller.py` | ~1000 | Attention ranking; proposal queue/archive; job queue; safe autonomy ticks. |

## `coding/` (the frontier coder) — 2.6k lines
| Module | LOC | Role |
|---|---|---|
| `agent.py` | 254 | `CodeAgent.solve` — composes the loop; broker-backed generator; full provenance. |
| `watch.py` | 69 | A person following the coding agent: its stages, its code as it is written, their Stop. |
| `talk.py` | 68 | Talking about a piece of code: what the model is asked, its answer told apart into words and code. |
| `bug_memory.py` | 328 | Bug classification + (signature→fix) long-term SQLite memory w/ fuzzy recall. |
| `verification.py` | 377 | Gate ladder (syntax→exec→tests) + weighted scoring + test synthesis. |
| `sandbox.py` | 301 | Bounded isolated execution (scrubbed env, CPU limit, timeout). |
| `search.py` | 193 | UCB1 tree search over a temperature-ladder beam. |
| `plan_graph.py` | 163 | Subtask DAG decompose + topological solve + compose. |
| `planner.py`, `cost.py` | ~230 | Planner/implementer split; cost → foreground/background decision. |

## `learning/` (real LoRA self-training) — 3.5k lines
| Module | LOC | Role |
|---|---|---|
| `lora_trainer.py` | 787 | Real torch/PEFT/transformers `Trainer` LoRA run. |
| `lora_trainer_guard.py` | 475 | `TrainerTarget` plans + safety validation. |
| `dataset_builder.py` | 497 | Build supervised dataset from logged turns/corrections (PII-redacted, deduped). |
| `lora_eval.py` | 413 | Adapter eval suite. |
| `bootstrap_phi3_base.py`, `base_model_resolver.py`, `dataset_filters.py`, `review_queue.py`, `training_preflight.py` | ~1.3k | Trainable base download/resolve, quality gates, the review of each row, preflight. |

## `contracts/`, `integrations/`, `system/`, `utils/`, `cli/`
| Module | LOC | Role |
|---|---|---|
| `contracts/grounded_control.py` | 176 | Grounded-control synthesis guard (evidence-complete? suppress bad clarifications). |
| `integrations/mpris/playerctl_backend.py` | 562 | MPRIS2/playerctl media backend (player resolve, transport, status). |
| `integrations/ollama/client.py` | 398 | Optional Ollama backend client. |
| `system/portable_app_control.py` | 1384 | Cross-platform installed-app discovery + open/close/minimise. |
| `utils/platform_compat.py` | 2007 | Cross-platform layer (open url/file/app, volume, clipboard, notify, executables). |
| `utils/log.py`, `cli/headless.py` | ~340 | Central logger; headless terminal REPL. |

## `world/` (embodied self-model) — 8.0k lines
| Module | LOC | Role |
|---|---|---|
| `agency/autonomy_engine.py` | 364 | Awareness vector (easing/decay) → avatar-room routing + symbolic-object creation during reasoning; provenance/snapshots/journal. |
| `agency/{policy,reflection_bridge,world_constitution}.py` | small | Permission classes; reflection→world; world identity. |
| `core/schemas.py`, `core/ontology.py` | ~160 | World state schemas (rooms/objects/events/actions/awareness); object templates. |
| `renderers/pyside6/{world_scene,world_panel}.py` | 617 | The PySide6 "Eli's World" tab (house/rooms/avatar/objects, live state). |
| `avatar/*`, `persistence/*`, `world_event_bus.py`, `local_world_bridge.py` | ~330 | Avatar behaviour/locomotion/persona-map; journal/provenance/snapshots/storage; event bus + bridge. |
| `building.py`, `composer.py`, `games.py`, `urges.py`, `embodiment.py` | ~3400 | ELI's hand on its world: `building.apply` checks, records and applies edits through the policy and ledger (shapes by name, parts, props, paintings, the own room's sky and ground, a `note` pinned as a thought); `composer.compose` turns a sentence or a moment of ELI's own into edits by a grammar-held model call, with what was plainly said held to; `games` sets a game at once by rules and the record (six kinds, the range with its six arms and rings), ELI's words following from the model in the background, and keeps each result (hits, shots, each arm's part) as a moment; `urges` keeps the moments of ELI's own life (events and its thoughts) and acts on the one it is most curious about as a figure; `embodiment` keeps the live scene a body reports (room, where the user stands and looks, the record in their hand with what is on record behind it) for the prompt. |
| `spatial_feed.py`, `shown.py` | 1616 | The world feed ELI VR reads (`/v1/world/*`): rooms, ELI's things, its log and what is on its mind. `shown.items` puts ELI's records in its rooms: memories (Memory Archive), goals (Upgrade Bay), beliefs (Evidence Wall), disagreements (Anomaly Room), and what ELI did for the user, read from the evidence ledger (only what worked, only the owner's): what it found (`found`: search, news, weather) on the Evidence Wall, what it wrote (`written`) in the Workshop, what it is playing (`playing`) in the Core Room, and the pictures it took or looked at (`seen`, served only by their ledger row at `/v1/world/picture/<row>`), each with its `lines`; ELI's thoughts as sheets (`thought`, the newest six of each room, with the thought, decision, chance, outcome and when); `coming_up` carries the owner's agenda for the next day and a half. `POST /v1/world/body` takes the real things the body can draw, which ELI places by id (`building.PROP`, with `turn`), and ELI may paint (`painting` with `art`). What ELI did for the user and the turn of the day are moments ELI may act on (`urges`). |

## `gui/` (PySide6 desktop) — 25.2k lines
| Module | LOC | Role |
|---|---|---|
| `main_window/` | package | Main window (`window.py` plus the `_mixins/`): the top-level tabs + adapters (CentralMemory/LocalModel/Ollama/Executor bridges), chat, drag-drop, reasoning-mode auto-select, all toggles. |
| `labs/` | package | Labs workspace (`labs/container.py` hosts the sub-tabs): Notebook, Jupyter, Calculator(+constants), Physics tables, File Chat, Workspaces, Sim/IDE, Training; the pages Memory, Audit and Coding take one tab each from here; `labs/report_tab.py` is the **Report Builder** (evidence-grounded docs). |
| `app.py` | 325 | Launcher / first-boot auto-tune / `main()`. |
| `panels/startup.py` | 154 | StartupWindow: the models (`model_choice.py`), then how the model fits this computer (`load_fit.py`). |
| `panels/settings.py` | 577 | Advanced Settings (Agents/**Cognition**/Marketplace/Self-Upgrade). |
| `docks/operator_console_dock.py` | 296 | Governed operator console (proposals/goals/policy/attention). |
| `widgets/`, `tabs/`, `panels/agent_wizard.py`, `docks/proactive_dock.py` | ~1k | Ollama selector, world tab, agent wizard, proactive dock. |

## `plugins/` — 10 built-ins + manager
| Module | Role |
|---|---|
| `manager.py` (553L) | Discover/install/enable/disable/execute; auto-load; builtin-stub gen; registry. |
| `web`, `web_automation`, `weather`, `calendar`, `notes`, `pomodoro`, `system_stats`, `media`, `tts`, `document_reader` | The 10 built-in plugins (see Part 1 §17). |
| `base/base.py` | Plugin base class + action validation + loader. |

---

# Part 7 — modules not covered above

Every remaining module under `eli/`, with its line count and a one-line role (the module's own docstring where it has one). 

## `runtime/`
| Module | Lines | Role |
|---|---:|---|
| `active_project.py` | 75 | Active project signal. |
| `api_users.py` | 136 | API users + roles (admin / member RBAC) for the web server. |
| `authority_gate.py` | 335 | The one decision whether an action may run, for the owner, an API account, an MCP client or goal work; recorded in the signed ledger. |
| `autopilot_debugger.py` | 455 | Autopilot debugger — one loop that turns a failure into a plan. |
| `ble_light.py` | 224 | BLE light control — the GATT writes ELI never had. |
| `bt_platform.py` | 1337 | Cross-platform Bluetooth radio detection, recovery, and classic discovery. |
| `command_splitter.py` | 524 | Split one utterance that chains several commands into its parts; read a message as sentences and tell an instruction from a statement or a question. Holds the one list of verbs a command starts with. |
| `conversation_thread.py` | 263 | Conversation thread awareness — topic carryover, proactive grounding, web queries. |
| `desktop_launchers.py` | 772 | Redistribution-safe desktop / Start Menu launchers. |
| `device_drivers.py` | 1060 | Pluggable LOCAL-control drivers for ELI's device server — control devices that don't |
| `device_names.py` | 222 | User-chosen device names — stable keys for voice control across hardware/OS. |
| `device_server.py` | 1401 | ELI's own device server — original, MQTT-first. No Home Assistant. |
| `eval_review.py` | 100 | Eval + LLM-judge board, in the shape Coding ▸ Test and review ELI renders. |
| `evidence_planner.py` | 282 | Evidence planner + gatherer — the DAG/plan principle for generative & grounded tasks. |
| `failure_taxonomy.py` | 224 | Classify a runtime failure by what actually went wrong, and where. |
| `gguf_runtime_report.py` | 431 | Portable GGUF / inference diagnostics — model-agnostic, path-agnostic. |
| `home_intel.py` | 136 | ELI home intelligence — weave the LLM into the home/device system. |
| `home_mesh.py` | 402 | ELI home mesh — tiered brains with LAN failover. |
| `inference_footprint.py` | 358 | Live inference RAM — read from the loaded llama.cpp model and this process, never guessed. |
| `last_trace.py` | 205 | Persists the last response trace, keyed to the process id so a restart never reports a closed session's turn. |
| `license_info.py` | 132 | Locate and print ELI's licence, wherever ELI happens to be running from. |
| `local_connectivity.py` | 753 | Local-only WiFi and audio routing — sovereign stack, no cloud. |
| `memory_provenance.py` | 132 | Memory provenance and verification tier for grounded recall. |
| `mqtt_setup.py` | 374 | Cross-platform MQTT broker onboarding for ELI redistribution. |
| `native_locks.py` | 120 | Process-wide locks for native llama.cpp and FAISS entry points, preventing cross-context heap corruption. |
| `reflection.py` | 361 | Reflection engine — analyses memories, conversations, and patterns to extract insights. |
| `lessons.py` | 1192 | Lessons from recurring failures, from the mistakes replies keep making and from finished tasks: each shown where it can change what is done, checked by what it was shown for, judged against before it. |
| `relational_facts.py` | 77 | Extract relational facts the user mentions in passing. |
| `repair_playbook.py` | 219 | ELI repair playbook — decision guide for self-maintenance, code examine, and upgrades. |
| `report_pipeline.py` | 182 | Multi-stage grounded document pipeline (Report-Builder discipline, chat scale). |
| `research_corpus.py` | 477 | Local research corpus workspaces. |
| `scheduled_tasks.py` | 516 | Scheduled / overnight advanced tasks. |
| `self_facts.py` | 371 | Verified facts about ELI's own construction, assembled from live sources. |
| `self_maintenance.py` | 157 | Unified self-maintenance orchestration for ELI. |
| `self_maintenance_config.py` | 6 | Shared constants for ELI self-maintenance (analysis windows, cluster gates). |
| `self_model_refresh.py` | 53 | `refresh_all_overlays_nonfatal`: refreshes the persona and user-profile overlays without raising. |
| `self_status.py` | 168 | Real, measured self-status for ELI. |
| `server_util.py` | 298 | Helpers for detecting an existing ELI web server and firewall guidance. |
| `session_continuity.py` | 249 | Session continuity — live thread memory injected into every CHAT turn. |
| `shell_followup.py` | 393 | The shell commands in ELI's replies: which run, which wait for the owner, and carrying out the owner's word on them. |
| `site_address.py` | 118 | The address behind a site's name or a reference to one ("nasa website", "that website"): from the conversation, then a web search. Never built from the words. |
| `state_providers.py` | 74 | State providers — the hook that lets components expose save/restore state to a |
| `test_generator.py` | 274 | ELI-assisted behavioural test generation (Phase 4). |
| `test_review.py` | 238 | Full test/project run → review workflow. |
| `user_model.py` | 348 | Continuous User Model — ELI's living, semantic, auto-updating model of the user. |
| `voice_assets.py` | 467 | Ensure the local voice models (STT + TTS weights) are present. |
| `capability_state.py` | 164 | Per-capability state built up one fact at a time: what is known about each action now, kept across manifest regenerations. |
| `folder_analysis.py` | 388 | Reading a folder: its PDFs, or the files that make it up, each kept in the document index, with one summary that cites them and the result as a PDF. |
| `live_reads.py` | 113 | What ELI can read about the present in a moment, read for the turn that is about it. |
| `memory_audit.py` | 166 | User-visible memory audit: why ELI believed something. |
| `orchestrator_audit_ledger.py` | 298 | Tamper-evident audit chain for the orchestrator pipeline (metadata only). |
| `package_bootstrap.py` | 98 | Best-effort pip bootstrap for optional runtime and test packages. |
| `rich_document.py` | 441 | Markdown with LaTeX maths, typeset without a TeX installation. |
| `task_admin.py` | 136 | Headless list/cancel/reschedule for scheduled background tasks. |
| `version_record.py` | 107 | Which ELI this is and which it was: the running version, when it was installed, and the versions recorded before it. |
| `web_answer_check.py` | 62 | Catches a reply that denies what a web search just found. |
| `graphs.py` | 125 | Graphs drawn from a reply's ```dot or ```chart block: diagrams by Graphviz's `dot` (EPL-1.0, run as its own program with file loading off), charts by the plotter. |
| `model_licences.py` | 183 | The licence of every model file ELI v3 bundles or an installer step fetches, kept beside the file. |
| `readings.py` | 511 | Readings: what this user's requests turned out to mean, and what that says of the next one. |
| `undo.py` | 357 | What ELI changes on disk, kept so that it can be put back. |
| `ways.py` | 206 | Ways: how ELI got something done before, so that it does the like again that way. |
| `reactions.py` | 187 | What the user's next message says of ELI's last reply, and everything that reply rested on settled by it: its figure, the route its message was read as, the memories shown to it and the claims it used. |
| `completions.py` | 92 | Another program's own question to the model ELI has loaded (/v1/chat/completions: an ELI product, or any program that speaks that form). |

## `cognition/`
| Module | Lines | Role |
|---|---:|---|
| `agent_spec.py` | 418 | A real specification for a custom agent — objective, prompt, triggers, measures. |
| `agent_trust.py` | 239 | Trust for custom agent code — provenance, not just a hash in a dict. |
| `belief.py` | 225 | Belief revision — what ELI holds, how strongly, and what it takes to change it. |
| `epistemics.py` | 893 | What ELI's figures mean and whether they are borne out: the chance a reply, a claim, a recalled memory, a route, an act or a proposal is right, each kind with its own features, calibrated on what became of such figures; base rates; the test a gate asks before holding a reply to a line (`worse_below`); Brier, ECE, reliability; the entropy of a vote. |
| `chat_grounding_gate.py` | 173 | Fail-closed CHAT gate — skip LLM when user-fact grounding is required but absent. |
| `context_budget.py` | 160 | Sizing and trimming the memory block that goes into a prompt. |
| `correction_patterns.py` | 551 | Shared patterns for user correction / dispute turns. |
| `emotion_palette.py` | 226 | Emotion / tone palette — the shared taxonomy ELI expresses through. |
| `emotion_timeline.py` | 241 | Emotion timeline — the durable record of how the USER has been feeling. |
| `evidence_format.py` | 248 | Dates on evidence lines, from each row's own timestamp; `time_facts` (clock times in the user's message worked out against now); `this_conversation` (the dialogue block holds this conversation, not turns from days ago). |
| `expression_state.py` | 63 | Live avatar/expression state — the thin bridge that lets ELI's face react in |
| `memory_diag.py` | 81 | What memory retrieval actually did this turn, from telemetry, so ELI never has to guess why. |
| `model_identity.py` | 224 | Model-agnostic identity: chat family + thinking from GGUF metadata. |
| `model_load_diagnostics.py` | 622 | Say why a GGUF would not load — for ANY model, not a known list of them. |
| `model_output_tokens.py` | 323 | Canonical special tokens, stop sequences, and persona drift patterns for all GGUF families. |
| `personal_context_gate.py` | 114 | Gate when past-session plans/projects may enter the persona handoff. |
| `query_planner.py` | 372 | Deterministic query planning: the time window a question asks about. |
| `scoring.py` | 125 | Canonical scoring + confidence primitives for ELI. |
| `stance_capture.py` | 167 | Notice when ELI has taken a position, so it survives the conversation. |
| `stance_store.py` | 356 | Persistence for beliefs — ELI's own positions, and the record of revisions. |
| `tone_adaptor.py` | 414 | Tone adaptor — decides the emotion ELI *expresses* and feeds every output channel. |
| `turn_dossier.py` | 430 | Turn dossier — single assembly point for awareness, memory, and cognition context. |
| `user_claim_validator.py` | 252 | Post-generation validation of user-attribution claims in CHAT output. |
| `action_trust.py` | 235 | Whether the loaded model can be left to choose an action. |
| `affect_policy.py` | 123 | Where the user's affect changes what ELI does, not only how it sounds. |
| `chat_template.py` | 435 | A model's own chat format, rendered from the template stored in its GGUF file. |
| `exact_recall_value.py` | 50 | A single value asked for by name, read from what the person said earlier. |
| `explicit_output_contract.py` | 78 | Exact-answer formatting from the model's own output, applied conservatively. |
| `prompt_dedupe.py` | 87 | One copy of each line of evidence or dialogue per prompt. |
| `self_claims.py` | 2859 | What ELI may say about its own workings, and the record it says it from. |
| `supplied_in_message.py` | 204 | What a message brings with it: facts to reason from, and text that is material rather than orders. |
| `reply_check.py` | 110 | Whether what the model wrote is a reply a person can be shown. |
| `affect_state.py` | 280 | The user's affect as a latent state, read through its observations. |
| `curiosity.py` | 80 | What ELI is curious about, measured. |
| `thoughts.py` | 386 | Thoughts: one record for each decision ELI makes on its own. |
| `held_answer.py` | 103 | An answer held to a grammar, likeliest tokens first. |

## `execution/`
| Module | Lines | Role |
|---|---:|---|
| `app_aliases.py` | 105 | Speech-damage layer for app names, on top of the cross-platform resolver. |
| `command_dependency_graph.py` | 21 | Which commands of one message need an earlier one to have worked, read from their words ("open the report and print it"). |
| `command_sequence_log.py` | 106 | MULTI_COMMAND's durable per-step log — crash-survival and skip-already-done on resubmit. |
| `effectors/system_helpers.py` | 152 | Cross-platform system helpers shared by executor and effectors (v3). |
| `execution_planner.py` | 85 | Builds `RouteDecision` and the typed `ExecutionPlan`/`PlanStep` artifacts — `.agent_profile` (agent-name filter) is the only field anything reads; `.steps` is never executed, only rendered as decorative text by `EXECUTE_GOAL`. |
| `executor_enhanced.py` | 4256 | The flat `if a == "ACTION":` dispatch every routed action runs through. |
| `media_runtime.py` | 244 | Media runtime control for ELI. |
| `operator_actions.py` | 94 | Valid states and helpers for operator (proposal) actions: pending, approved, rejected, blocked, pending_confirmation. |
| `operator_policy.py` | 60 | The valid operator policy modes: `proposal_only`, `operator_supervised`, `goal_driven`, `observe_only`. Only `observe_only` (silences the autonomy loop) and `goal_driven` (elevated + self-upgrade scheduling) have distinct behavior — `proposal_only`/`operator_supervised` are currently identical code paths. |
| `portable_intent_contract.py` | 286 | Portable intent rules; hard-blocks document, code and analysis prompts from `PLAY_MEDIA`. The one reading of an "open ..." target that is a website (`web_open_target`) and of the window a command names (`window_target`). |
| `route_contracts.py` | 591 | Small predicates that classify a request for the router; whether an action changes anything (`changes_something`), whether a sentence tells ELI to do what was matched in it (`fits`) and whether the action can act on what it was given (`cannot_take`). |
| `router_enhanced.py` | 11 | Where a message is read into an action: `route(text)`. How it is read is in `routing/`: the whole message (`whole_message.py`), the order one command is read in (`reading_order.py`), the command parser (`command_parser.py`), then a reader for each kind of thing. |
| `shell_gate.py` | 1020 | Centralised shell-command safety gate, and the class of a command: reads, undoable, confirm, refused. |
| `effectors/ai_mode.py` | 35 | `SET_AI_MODE` (reasoning-mode selection). |
| `effectors/apps_windows.py` | 184 | Opening a URL or a named site, the mail app and the browser. |
| `effectors/coding.py` | 1110 | Code solve/generate/examine/fix and the pending-fix confirm/cancel. |
| `effectors/computer_use.py` | 424 | The closed observe → decide → act → verify loop. |
| `effectors/content_analysis.py` | 181 | OCR, image analysis, CSV analysis. |
| `effectors/datetime_calendar.py` | 58 | Date, time and calendar actions. |
| `effectors/document_analysis.py` | 335 | `ANALYZE_PDF`, `ANALYZE_PDF_FOLDER` (chunked analysis). |
| `effectors/document_creation.py` | 289 | `CREATE_DOCUMENT` and its alias `GENERATE_DOCUMENT`. |
| `effectors/file_moves.py` | 148 | `MOVE_FILE`, `COPY_FILE`, `DELETE_FILE` (to the trash, never erased) and `PRINT_FILE`. |
| `effectors/file_ops.py` | 304 | `CREATE_FILE`, `CREATE_FOLDER`, `LIST_DIR`, `SUMMARIZE_FILE`, `CONVERT_DOCUMENT`. |
| `effectors/files_notes.py` | 64 | File open/read and the safe screenshot. |
| `effectors/gaze.py` | 125 | Webcam eye-tracking: status, enable/disable, calibrate, click. |
| `effectors/input_control.py` | 136 | Keyboard, mouse and clipboard. |
| `effectors/jobs.py` | 151 | `CHECK_JOB`, `BACKGROUND_JOBS`. |
| `effectors/mcp_tools.py` | 98 | `MCP_STATUS`, `MCP_TOOLS`, `MCP_CALL`. |
| `effectors/media.py` | 1158 | Spotify, YouTube through mpv, MPRIS transport and audio ducking. |
| `effectors/memory_ops.py` | 444 | The store, recall, forget and profile actions over the one `Memory`. |
| `effectors/misc.py` | 207 | `CHECK_CHRONAL_ALIGNMENT`, `DATA_FABRICATOR`, `SHOW_DIFF`. |
| `effectors/notes.py` | 114 | `LIST_NOTES`, `NEW_NOTE`, `SEARCH_NOTES`, and the folder `WRITE_NOTE` writes into. |
| `effectors/persona_lock.py` | 53 | Lock the model/persona, refresh, status. |
| `effectors/plugins.py` | 345 | Plugin install/uninstall/enable/disable/list/search/status. |
| `effectors/pomodoro.py` | 63 | Focus timer start/stop/status. |
| `effectors/screen.py` | 175 | `AMBIENT_VISION`, `SCREEN_READ_ANALYZE`, `SCREEN_LOCATE`. |
| `effectors/self_improve.py` | 520 | Self-improvement analyze/improve/patch/test/report. |
| `effectors/self_version.py` | 18 | `VERSION_CHANGES`: which ELI this is and what is known of its changes. |
| `effectors/shell.py` | 252 | `RUN_CMD`, `SHELL_EXEC`, behind `shell_gate`. |
| `effectors/smart_home.py` | 95 | `SMART_HOME` (ELI's own MQTT device server and the Bluetooth verbs). |
| `effectors/status_reports.py` | 281 | Self-contained diagnostic and status actions. |
| `effectors/system_intel.py` | 89 | What a GPU reading means, as facts (`gpu_use_facts`). |
| `effectors/system_open.py` | 303 | Opening settings panels, the browser, the file manager, the media hub. |
| `effectors/thinking.py` | 46 | `WORK_OUT`: a step of ELI's own work that is thought and nothing else. |
| `effectors/timers.py` | 86 | `SET_ALARM`, `SET_TIMER`. |
| `effectors/tts_speech.py` | 28 | `SPEAK`, replying where the words were played or why not; speech itself is `perception/tts_router.py`'s. |
| `effectors/voice_input.py` | 146 | `DICTATE`, `LISTEN_FOR_COMMAND`, STT and voice diagnostics. |
| `effectors/wake_word.py` | 149 | Enrol/set/train the wake word, train the voice. |
| `effectors/web_info.py` | 359 | `WEB_SEARCH`, `NEWS_FETCH`, `GET_WEATHER`, `MORNING_REPORT`. |
| `effectors/window_control.py` | 174 | Minimise/maximise/focus/close/cycle/workspace. |
| `effectors/world_games.py` | 38 | Games ELI makes up for its rooms, asked for from the desktop. |
| `effectors/world_models.py` | 50 | Models for ELI's rooms: imported from a file, or fetched by what they are. |
| `routing/about_user.py` | 55 | Questions about the user that their own record answers. |
| `routing/apps.py` | 231 | Apps, windows, folders and sites opened, closed, moved and brought back. |
| `routing/files.py` | 519 | What is said to a file, a folder or a document: read, list, summarise, find, make, mend, convert. |
| `routing/last_turn.py` | 117 | Questions about ELI's last reply: why, how sure, from what. |
| `routing/lookups.py` | 278 | What is looked up now: the time, the weather, the news, a search, what changes from week to week. |
| `routing/making.py` | 122 | Code asked for: a script, a project, made-up data, a program tested, ELI's own source patched, the changes shown. |
| `routing/media.py` | 338 | What is played, where, and what is done to what is playing. |
| `routing/own_things.py` | 143 | The things ELI has, by the ways its catalogue entries declare (`ways`): on, off, list, find, add, remove, change. |
| `routing/remembering.py` | 147 | Something to keep, call back or forget, and when it was said. |
| `routing/screen.py` | 104 | The screen, the pointer, the keyboard, the browser's tabs and the clipboard. |
| `routing/talk.py` | 36 | Talk known to be talk, so no action is guessed for it. |
| `routing/voices.py` | 151 | A voice made, fetched or put on, and the tone ELI speaks in. |
| `routing/intents/self_report.py` | 88 | A correction of what ELI said of itself, answered from the live state. |
| `routing/intents/world_games.py` | 31 | `PLAY_GAME` and `STOP_GAME` for ELI's rooms. |
| `routing/intents/world_held.py` | 29 | Questions about a record of ELI's the user is holding in its rooms. |
| `routing/intents/world_models.py` | 36 | `IMPORT_MODEL` and `FETCH_MODEL` for ELI's rooms. |
| `routing/memory_runtime.py` | 36 | When a question about what ELI has been doing is about development work or about memory's machinery, and when the memory-runtime route lock applies. |
| `effectors/_base.py` | 173 | Cross-cutting effector primitives shared by every effector family. |
| `effectors/drawing.py` | 84 | DRAW_GRAPH: a diagram or a chart of what was asked, saved as a picture and shown in the reply. |
| `effectors/habits.py` | 61 | Habits effector — CONFIRM_HABIT, DECLINE_HABIT (habit-offer yes/no). |
| `effectors/introspection.py` | 359 | Introspection effector: runtime/status/audit report dispatch. |
| `effectors/registry.py` | 266 | Action → handler registry, and what is declared of each action. |
| `effectors/self_maintenance.py` | 83 | Self-maintenance effector: proactive-daemon control. |
| `effectors/tasks.py` | 159 | Tasks effector: LIST_TASKS, CANCEL_TASK, RESCHEDULE_TASK, answered from the live pool via `eli.runtime.task_admin` (the GUI Tasks tab's path). |
| `routing/_helpers.py` | 99 | What the readers share: a route as they give it (_mk), a message without stray characters, and whether a word is a web address. |
| `routing/calendar_asked.py` | 97 | The user's calendar and reminders: to list them, to add, move or remove one, read by what the sentence says and not by a stray word. |
| `routing/courtesy.py` | 47 | What is said around a command: the please, thanks and name beside it, and a scrap of speech that is no message at all. |
| `routing/files_moved.py` | 93 | A file or folder to be moved, copied, renamed, deleted or printed. |
| `routing/left_open.py` | 160 | What the conversation has left open: an offer or question of ELI's last reply, the commands it gave, a job that runs, a task to go on with. |
| `routing/named.py` | 53 | The name the user gives: "my name is Rowan", "i'm Rowan", or a name on its own when ELI has just asked for it. |
| `routing/own_changes.py` | 45 | A question about what has changed in ELI's own code: which version it is and what came with it, or what ELI has done to it lately. "What have you been doing?" alone is conversation; it is a question about the work when it names the work. |
| `routing/own_code.py` | 86 | What is asked about code: files or ELI's source to go through for errors, a failure to find the cause of, how ELI's parts connect, and how its own code is doing. |
| `routing/own_faults.py` | 66 | A question about what goes wrong in ELI's own work: the last failure, the record of them, which of its commands can be relied on, and what keeps a model from loading or answering. |
| `routing/own_parts.py` | 63 | A question about how a part of ELI works ("explain how your memory works internally", "how do you use FAISS", "is the vector index healthy"). |
| `routing/reading_order.py` | 227 | The order one command is read in: what the conversation left open, the command parser, the readers of one kind of thing each, and what is left is talk. |
| `routing/referring.py` | 226 | What a message says of the commands before it: the same again, the last one with something changed ("no, 20 minutes", "and another one for 5 minutes", "and ~/Music?"), a thing an earlier one was about ("show me that first folder again"), that it was not done, or doubt of what it reported. |
| `routing/when_said.py` | 87 | When something was said: "when did I mention the boiler", "what did we talk about this morning", "check that timestamp". |
| `routing/who.py` | 43 | A question about who someone is: ELI itself (it answers in its own words, or from the runtime when the machinery is asked too), the user, or which of its rooms ELI is in. |
| `routing/whole_message.py` | 310 | A whole message, which may hold a paste, a greeting, several commands and talk: what each part tells ELI to do is carried out, in order, and the rest is answered. |
| `routing/work_for_later.py` | 124 | A task told to be done at a time to come ("get the morning report ready for 7"), given to the background workers. |
| `routing/command_parser.py` | 2040 | The command language: a sentence read as what it tells ELI to do. |
| `effectors/email_draft.py` | 84 | WRITE_EMAIL: an email written and put, ready to look over, in the user's own mail program or web mail. |
| `effectors/files_found.py` | 64 | FIND_FILES: the files on this computer that fit what is known of them (system/file_search). |
| `routing/email_asked.py` | 49 | An email to be written: whom it is to, what it should say, and where it opens. |
| `routing/files_sought.py` | 69 | A file looked for by what is known of it: "find the pdf on my desktop", "which files mention the harbour project", "the newest file in my downloads". |

## `core/`
| Module | Lines | Role |
|---|---:|---|
| `confidence.py` | 9 | The one confidence-score to label mapping. |
| `full_control.py` | 46 | ELI Full Control — a single master override that lifts ELI's safety barriers. |
| `gpu_pack_runtime.py` | 60 | Activate the optional GPU pack before llama_cpp is imported (AppImage/portable). |
| `init_data.py` | 256 | First-run data initialiser — build ELI's FULL database architecture up front. |
| `llama_cpu_compat.py` | 239 | CPU compatibility for llama-cpp-python — parity with GPU probe/fallback policy. |
| `model_tier.py` | 165 | Model-capability tier — the single signal that lets ELI's cognition budgets |
| `secure_io.py` | 93 | Race-free writing of files that must never be world-readable. |
| `self_provenance.py` | 147 | Is this row ELI's own bookkeeping, or evidence about the user? |
| `sqlite_util.py` | 133 | Shared SQLite pragmas — WAL with a portable-safe fallback. |
| `toml_util.py` | 16 | Load TOML with the standard library's tomllib (Python 3.11+). |
| `worldclock.py` | 337 | Place-aware wall-clock answers. |
| `gguf_sizes.py` | 530 | What a GGUF model costs in memory, read from the file and corrected by what llama.cpp reports. |
| `host_env.py` | 133 | The environment a program ELI starts should see: the machine's own, not the bundle's. |
| `mem_units.py` | 42 | One place to turn bytes into the memory and model-size figures ELI reports and compares. |
| `moe_offload.py` | 161 | Keeps a mixture-of-experts model's expert tensors in RAM and everything else on the GPU. |
| `singleton_refs.py` | 54 | Keeps `None`, `True` and `False` from being freed by an extension that drops references to them. |
| `when.py` | 89 | Natural-language "when" parsing for scheduling times. |
| `calculator.py` | 130 | ELI's one calculator: the Labs tab, the CALCULATE action, the sums in a message and a task's figures. |
| `model_folders.py` | 266 | Where ELI looks for models, in one place: ELI's own folders, the folders of the models the settings name, the folder of the model loaded now, and the folders the user names (the `model_dirs` setting, `ELI_MODEL_DIRS`). |
| `card_check.py` | 285 | Whether each graphics card here gives the answers the processor gives, found out once per engine build and driver. |
| `gguf_file.py` | 86 | GGUF files written here: the small model the card check runs (eli.core.card_check) and the ones the tests load. eli.core.gguf_sizes reads them. |
| `mode_budgets.py` | 93 | The numbers each reasoning mode works with: ELI's own for the model and context in use, and over them the user's own from Settings > Reasoning. |
| `load_plan_words.py` | 75 | A load plan in plain words, for the window ELI starts with: where the model runs, how much it reads at once, what each card and the memory will hold, and what would make it faster. |

## `memory/`
| Module | Lines | Role |
|---|---:|---|
| `unified_retrieval.py` | 465 | Unified memory retrieval for orchestrator and agent bus. |
| `document_index.py` | 963 | Every document ELI has read, kept whole and found again by passage. |
| `interest.py` | 148 | What the user is interested in, measured the way memory is. |
| `salience.py` | 290 | How much a memory matters: its importance, from what can be measured about it. |
| `known.py` | 190 | What ELI knows, for the person to see, put right and take away: one list over every store, each read and changed through the module that keeps it. |
| `projects.py` | 213 | The person's projects and the work in them: one list, kept in ELI's own memory database. |

## `perception/`
| Module | Lines | Role |
|---|---:|---|
| `desktop_capabilities.py` | 160 | Cross-OS desktop control capability probe — one place for per-platform truth. |
| `mic_resolver.py` | 550 | ELI microphone resolver — pick a capture device that actually delivers audio, |
| `screen_analysis.py` | 204 | Local screen analysis — depth modes, memory recall, research context. |
| `tts_xtts.py` | 149 | The cloned-voice registry (Qwen3-TTS speaks the clones). |
| `ui_ground.py` | 230 | Optional UI grounding backends — 100% local by default. |
| `ui_tree.py` | 520 | Accessibility-tree UI targeting (Linux / AT-SPI). |
| `voice_fx.py` | 226 | Character-voice effects layer. |
| `voice_profile.py` | 436 | Voice profile + prosody — the foundation for tone/emotion detection. |
| `voice_worker_streaming.py` | 31 | Stream-aware voice worker for ELI. |
| `wakeword.py` | 563 | Self-trained, fully-local wake-word detector (openWakeWord features + a custom head). |
| `analyze_csv.py` | 97 | `analyze_csv_file`: the CSV analysis behind `ANALYZE_CSV`. |
| `analyze_image.py` | 134 | Image analysis helper. |
| `analyze_pdfs.py` | 124 | PDF text extraction and analysis helper. |
| `speaker_id.py` | 370 | Speaker identification for shared machines. |
| `voice_intent.py` | 105 | Partial STT, barge-in and TTS cancel hooks. |
| `conversation.py` | 448 | Conversation mode: talking with ELI the way people talk, with no wake word for each turn. |
| `noise_floor.py` | 309 | The room's level at the microphone, followed as it changes, and the gate for speech set over it. |
| `qwen3_runtime.py` | 250 | The isolated runtime Qwen3-TTS runs in, made on a machine whose GPU has room for it. |
| `qwen3_worker.py` | 127 | Qwen3-TTS's worker: runs inside the isolated runtime ELI makes for it (eli/perception/qwen3_runtime.py), never in ELI's own environment. |
| `reply_language.py` | 98 | The language a reply is written in, so the voice that speaks it can be one that speaks it. |
| `speech_stream.py` | 709 | A reply spoken while it is being written: clause by clause, the next one rendering while one plays, through one output that does not stop between them. |

## `planning/`
| Module | Lines | Role |
|---|---:|---|
| `goal_autogenesis.py` | 188 | ELI's own signals become suggested goals, one of each kind at a time. |
| `insight_synthesis.py` | 214 | Cached, background-synthesised reflection insight. |
| `jobqueue.py` | 180 | Durable SQLite-backed job queue for external subprocess jobs; files under `<data>/jobs`. |
| `jobqueue_cli.py` | 59 | Durable background jobs that run as separate processes and survive a restart. |
| `proposal_adapters.py` | 123 | Adapters that make proposal execution results look like `subprocess.CompletedProcess`. |
| `proposal_memory_bridge.py` | 64 | Bridge that records proposal outcomes into memory through safe calls. |
| `proposal_models.py` | 48 | `ProposalRecord`: kind, payload, source, priority. |
| `goal_execution.py` | 253 | One step of a goal: planned, put to the authority gate, run, recorded. |
| `work_loop.py` | 1103 | Works a goal step by step until each thing it asks for is shown to be done. |
| `routines.py` | 226 | What the user asks for so regularly that ELI could do it by itself: at a clock time, or whenever they start. |
| `waiting.py` | 58 | What ELI put forward and the user has not answered yet, from every part of it that asks: habits it could do, steps of the tasks it works through, fixes for its own code. |

## `coding/`
| Module | Lines | Role |
|---|---:|---|
| `code_mode.py` | 107 | Code-mode — the model writes a small program against ELI's own capabilities. |
| `repo_context.py` | 54 | Repo-context retrieval for the coding agent (Advancement C). |
| `restricted_exec.py` | 228 | In-process restricted execution for code-mode. |
| `patches.py` | 141 | What a coding-agent candidate would change in one of ELI's own files, as a proposal; nothing here writes. |
| `budget.py` | 85 | Shared wall-clock budget for the coding agent. |

## `learning/`
| Module | Lines | Role |
|---|---:|---|
| `lora_pipeline.py` | 136 | LoRA training pipeline — the DAG that chains the standalone learning stages. |
| `review_queue.py` | 257 | The human review gate that had no way to be passed. |
| `target_registry.py` | 247 | User-declared LoRA training targets — the registry that replaces the Phi-3 lock. |

## `integrations/`
| Module | Lines | Role |
|---|---:|---|
| `mcp/server.py` | 167 | MCP server — ELI's own capabilities exposed to any MCP client. |
| `media/capabilities.py` | 158 | Runtime media capability probe — what works on THIS machine/OS. |
| `media/cross_platform.py` | 769 | Cross-platform Spotify control and mpv IPC. |
| `media/media_deps.py` | 109 | Discover media CLI tools — bundled install root, then system PATH. |
| `media/spotify_intent.py` | 219 | Parse user phrasing into Spotify playback intents (no Web API). |
| `media/youtube_playback.py` | 362 | Shared YouTube playback helpers — mpv, yt-dlp clients, browser URLs. |
| `media/system_session.py` | 236 | What is playing, and control of it, on Windows and macOS (Linux uses `mpris/`). |
| `mcp/client.py` | 379 | MCP client: ELI as a host that gains tools from configured MCP servers. |
| `ollama/model.py` | 254 | A model Ollama runs, called the way ELI calls one it loaded itself. eli.cognition.gguf_inference holds it as the loaded model, so every stage, command and agent uses it and none of them knows of Ollama. |
| `ollama/server.py` | 173 | The Ollama server on this computer: on and off only by the user's switch. One ELI started ends with ELI, however ELI ends, and makes no connection of its own while Net is off. |
| `speech_server.py` | 196 | A speech program of the user's own: any voice or speech recognition model it runs speaks for ELI or hears for it. |

## `system/`
| Module | Lines | Role |
|---|---:|---|
| `process_guard.py` | 455 | Verified process-kill safety for CLOSE_APP and friends. |
| `named_files.py` | 162 | The file or folder a person means by its name: said in full, without its ending, or spoken ("the harbour plans" is harbour_plans.docx). |
| `file_search.py` | 186 | Files looked for by what is known of them: words of their name, their kind, where they are, what is written in them, when they were changed, which is newest or biggest. |

## `utils/`
| Module | Lines | Role |
|---|---:|---|
| `jsonio.py` | 51 | Small tolerant JSON readers shared across the runtime. |
| `native_io.py` | 61 | Silence stderr written by C extensions, at the file-descriptor level. |
| `programs.py` | 191 | Where an outside program is on this machine: PATH first, then ELI's own install, then the folders installers use that an app opened from the Finder or the Start Menu does not have on its PATH (Homebrew and MacPorts on macOS, each program's folder under Program Files and WinGet's links on Windows), then where the system itself records a program: Windows' App Paths, and the apps in the Applications folders on macOS. |
| `sqlite_meta.py` | 58 | What a SQLite store holds: its tables and a table's columns, for code that reads ELI's databases whatever schema version made them. |

## `onboarding/`
| Module | Lines | Role |
|---|---:|---|
| `interview.py` | 668 | Light, skippable first-run onboarding interview. |

## `setup/`
| Module | Lines | Role |
|---|---:|---|
| `__main__.py` | 39 | Entry: python -m eli.setup [--wizard] [--launch] [--status] [--full-install] |
| `install_backend.py` | 152 | Cross-platform install backend — streams install.sh / install.ps1 into GUI progress. |
| `install_messages.py` | 109 | Curated installer copy — ELI voice: direct, dry, nerdy, occasionally a pisstaker. |
| `platform_profile.py` | 141 | Install-time platform detection — routes GUI, headless, and Android profiles. |
| `status.py` | 122 | Read-only setup completeness checks for first-run / grandparent setup. |
| `unified_installer.py` | 437 | One-click GUI installer — backend terminal work with OS-style progress and ELI wit. |
| `terminal_installer.py` | 220 | The same installation from a terminal. |

## `world/`
| Module | Lines | Role |
|---|---:|---|
| `avatar/behaviour_controller.py` | 36 | `AvatarBehaviourController.choose_room`: picks the room from the awareness vector (anomaly room on low evidence, memory archive on low memory confidence). |
| `avatar/locomotion.py` | 15 | Room coordinates and `target_for_room`. |
| `avatar/persona_mapper.py` | 38 | `PersonaToAvatarMapper`: maps persona and awareness to avatar tint and expression. |
| `persistence/journal.py` | 48 | World journal path and append helper (`journal_path`, `append_journal_entry`). |
| `persistence/provenance.py` | 22 | World provenance ledger (`ledger_path`, provenance ids). |
| `persistence/snapshots.py` | 22 | World snapshots (`snapshot_dir`, `create_snapshot`). |
| `persistence/storage.py` | 243 | World state directory resolution and load and save of world state. |
| `books.py` | 533 | ELI's records as books, for the rooms of its house to keep on their shelves. |
| `mind.py` | 109 | Which model is ELI's mind now, which it could use, and choosing one, for a client that gives ELI a body. |
| `stories.py` | 326 | What ELI writes of its own records when nobody needs it: short stories, its likings, the names of its shelves. |
| `surfaces.py` | 18 | Where a turn was said: the surface its session id names. |
| `agency/policy.py` | 26 | `EliWorldPolicy` |
| `agency/reflection_bridge.py` | 26 | `load_persona_text`, `send_reflection_to_world` |
| `agency/world_constitution.py` | 17 | What Eli's World is for, and the rules its autonomy keeps, as the world tab shows them. |
| `renderers/pyside6/world_panel.py` | 252 | `EliWorldPanel` |
| `renderers/pyside6/world_scene.py` | 334 | `AvatarFaceItem`, `EliWorldScene` |

## `gui/`
| Module | Lines | Role |
|---|---:|---|
| `branding.py` | 119 | Shared ELI branding assets (window icon, Freedesktop theme, Windows .ico). |
| `code_editor.py` | 270 | The code editor and its file row, for Coding and Labs ▸ Sim/IDE. |
| `coding_tab.py` | 419 | The Coding page: the editor with ELI beside it, and ELI's own tests. |
| `tabs/audit_tab.py` | 172 | The Audit page: what ELI did, whether the record is whole, how the last answer was made. |
| `panels/_qt.py` | 12 | Shared Qt import shim for eli.gui.panels modules. |
| `panels/permission_dialog.py` | 230 | The consent dialog — the moment the operator actually decides. |
| `tabs/eli_world_tab.py` | 11 | The Eli's World tab: wraps `EliWorldPanel`. |
| `tabs/tasks_tab.py` | 410 | ELI v3.0 — Tasks tab. |
| `tabs/training_tab.py` | 815 | ELI v3.0 — Labs ▸ Training. The GUI half of the LoRA pipeline. |
| `widgets/command_bar.py` | 68 | The commands waiting for the owner, over the message box, with Run and Dismiss. |
| `widgets/eli_face.py` | 204 | ELI's animated face — a procedural 2D face that shows the tone_adaptor's emotion. |
| `widgets/ollama_model_selector.py` | 118 | Ollama in the toolbar: its on/off switch, its models, and its set-up window. |
| `widgets/voice_downloader.py` | 270 | Voice library browser — ELI's Kokoro voices, by accent, gender and grade. |
| `labs/_common.py` | 101 | Shared imports and helpers of the Labs tabs. |
| `labs/calculator_tab.py` | 153 | Calculator tab. |
| `labs/container.py` | 73 | `LabsTab`, the container that hosts every Labs sub-tab. |
| `labs/file_chat_tab.py` | 121 | File Chat tab. |
| `labs/jupyter_tab.py` | 121 | Jupyter tab. |
| `labs/memory_conversations_tab.py` | 285 | What was said and what is remembered (the Memory page). |
| `labs/notebook_tab.py` | 118 | Notebook tab. |
| `labs/orchestration_tab.py` | 102 | How the last answer was made (on the Audit page). |
| `labs/physics_tab.py` | 59 | Physics constants tab. |
| `labs/report_tab.py` | 3084 | Report Builder (shown as a main tab). |
| `labs/sim_ide_tab.py` | 275 | Simulation / IDE tab. |
| `labs/test_review_tab.py` | 231 | Test and review ELI (on the Coding page). |
| `labs/workspaces_tab.py` | 409 | Workspaces tab. |
| `license_dialog.py` | 292 | Licence activation and purchase dialogs. |
| `main_window/_common.py` | 145 | Shared imports, constants and helpers of the main window. |
| `main_window/_mixins/chrome_io.py` | 1777 | `ChromeIoMixin`: window chrome, input and output. |
| `main_window/_mixins/conversation.py` | 1479 | `ConversationMixin`: sending a message, the reply, and the media controls that run without a model. |
| `main_window/_mixins/features.py` | 735 | `FeaturesMixin`: feature toggles and their handlers. |
| `main_window/_mixins/image.py` | 85 | `ImageMixin`: image generation and attachments. |
| `main_window/_mixins/quick_actions.py` | 168 | `QuickActionsMixin`: the quick-action buttons. |
| `main_window/_mixins/screen_capture.py` | 157 | `ScreenCaptureMixin`: screenshots and screen reading. |
| `main_window/_mixins/self_improve.py` | 39 | `SelfImproveMixin`: the self-improvement controls. |
| `main_window/_mixins/settings_model.py` | 2170 | `SettingsModelMixin`: settings and model loading. |
| `main_window/_mixins/tabs.py` | 1068 | `TabsMixin`: building the tabs. |
| `main_window/widgets.py` | 369 | Widgets of the main window. |
| `main_window/window.py` | 854 | `EliMainWindow`, the main application window. |
| `off_thread.py` | 41 | Blocking work off the Qt window's thread, with the window kept alive meanwhile. |
| `tabs/extensions_tab.py` | 2028 | Extensions: plugins, MCP servers and the marketplace (browse, scan, install, revoke). Settings ▸ Marketplace shows this tab opened at Browse. |
| `design.py` | 219 | ELI's design, as every ELI application draws it (ELI Creation Station, ELI Legal): a near-black ground with a faint cyan grid, glass panels edged with cyan hairlines, ELI's cyan-to-magenta for the one thing that matters most on a screen, and each page its own colour in the rail. |
| `icons.py` | 580 | ELI's icons, drawn as vector paths on a 24-unit grid: the set every ELI application draws (ELI Creation Station, ELI Legal), for the rail and the controls. |
| `main_window/adapters.py` | 96 | adapters — extracted from gui_eli_original.py (v3 modularisation). |
| `main_window/models.py` | 201 | models — extracted from gui_eli_original.py (v3 modularisation). |
| `panels/model_catalogue.py` | 181 | Every model in ELI's catalogue for each of its jobs, chosen and downloaded in one place: the conversation, vision, memory's embedder and speech to text. |
| `panels/model_jobs.py` | 280 | The model each of ELI's jobs uses besides the conversation, chosen in one place for the start-up window and the Models page alike: vision (a model with its projector) and the quick glance, image generation, speech to text and memory's embedder; and what the model folders hold that no job uses, with why. |
| `shell.py` | 211 | The window's frame in ELI's design (eli/gui/design.py): the ground behind every page and the rail down the left that chooses the page, as ELI Creation Station and ELI Legal have them. |
| `widgets/ollama_setup.py` | 257 | Ollama's set-up window, the one the toolbar, the Models page and the start-up window open: whether Ollama runs, starting and stopping it, its address, the model ELI uses, and downloading models. |
| `widgets/long_output.py` | 60 | A code block longer than the chat has room for shows its start and its end, with a line between them that brings the rest. |
| `tabs/habits_panel.py` | 135 | Proactive → Habits: what ELI does for the user by itself, at a time or whenever it starts. |
| `tabs/waiting_panel.py` | 110 | Proactive → Waiting for you: everything ELI put forward and has no answer to yet (planning.waiting), each answered here. |
| `widgets/rows.py` | 255 | A list of rows as every page shows one: what it is and one line about it on the left, what to do with it on the right. |
| `panels/gpu_pack.py` | 157 | The engine for this computer's graphics card, as the window ELI starts with shows it: whether one is in use, and the button that fetches, updates or switches it on. |
| `panels/hardware_dock.py` | 89 | The Hardware Tuning dock: what the tuner chose and, live, the lines ELI writes to its log while a model is loaded. |
| `panels/load_fit.py` | 398 | The second step of ELI's start: how the chosen model fits this computer. |
| `panels/model_choice.py` | 360 | Which models ELI uses: the conversation's, from this computer or from Ollama, ELI's voice, the models of its other jobs, the download list and the folders it looks in. |
| `widgets/background.py` | 50 | Slow work beside the window: a function on a thread of its own, and what came of it handed to a widget on the window's thread, the only one that may touch a widget. |
| `tabs/known_tab.py` | 127 | Memory → What ELI knows: everything ELI keeps about the person, their work and this computer (eli/memory/known.py), to see, put right and take away. |

## `plugins/`
| Module | Lines | Role |
|---|---:|---|
| `calendar/plugin.py` | 22 | Calendar plugin: hands `ADD_EVENT` and `LIST_EVENTS` to `runtime/agenda.py`. |
| `document_reader/plugin.py` | 372 | Document reader plugin: reads and indexes PDF and docx files. |
| `integrity.py` | 395 | Integrity and publisher identity for community plugins. |
| `manifest.py` | 353 | Plugin manifests: what a plugin says it is, checked against what it does. |
| `marketplace.py` | 820 | ELI's plugin marketplace client — federated, community-hosted, consent-gated. |
| `mcp.py` | 447 | MCP servers: one config ELI owns, and an install that proves it works. |
| `media/plugin.py` | 151 | Media control plugin for ELI. |
| `notes/plugin.py` | 91 | Notes plugin: markdown notes with `NEW_NOTE`, `WRITE_NOTE`, `LIST_NOTES`, `SEARCH_NOTES`. |
| `permissions.py` | 351 | Android-style consent for plugins: allow always, allow once, reject. |
| `pomodoro/plugin.py` | 92 | Pomodoro plugin: `POMODORO_START`, `POMODORO_STOP`, `POMODORO_STATUS` focus timers. |
| `security_scan.py` | 502 | Multi-engine malware scanner for community plugins. |
| `subprocess_sandbox.py` | 519 | Containment for child processes — the gap netguard structurally cannot cover. |
| `system_stats/plugin.py` | 77 | System stats plugin: `CPU_USAGE`, `RAM_USAGE`, `SYSTEM_STATS`. |
| `tts/plugin.py` | 43 | TTS (Text-to-Speech) plugin for ELI. |
| `weather/plugin.py` | 196 | Weather plugin: `GET_WEATHER` (geocode plus open-meteo, toggle-gated). Current conditions, or the forecast for a named day; a day word is never the place. |
| `web/plugin.py` | 529 | Web plugin: `WEB_SEARCH` (toggle-gated). |
| `web_automation/plugin.py` | 100 | Web Automation plugin for ELI – lazy Playwright import, safe under broken installs. |

## `kernel/`
| Module | Lines | Role |
|---|---:|---|
| `prompt_rules.py` | 166 | Conditional assembly of the system-prompt rule block. |
| `request_context.py` | 108 | Per-request state for `CognitiveEngine`. |
| `stages/_common.py` | 363 | Shared primitives of the engine stages. |
| `stages/fast_actions.py` | 227 | The direct fast path: the actions whose executor result is the answer. |
| `stages/generation.py` | 2292 | Model generation: chat response, streaming, finalisation. |
| `stages/guards.py` | 774 | Output and evidence guards shared by the engine and its stages. |
| `stages/lifecycle.py` | 419 | Process lifecycle: model init, shutdown, background loops. |
| `stages/memory_commit.py` | 352 | S12: learning and state commit. |
| `stages/model_runtime.py` | 26 | Model-runtime access shared by the engine and the generation stage. |
| `stages/output_text.py` | 184 | Assistant-output text normalisation. |
| `stages/persona_text.py` | 181 | Persona and identity text preparation. |
| `stages/prompt_assembly.py` | 1716 | Prompt, evidence and persona-brief assembly. |
| `stages/reasoning_modes.py` | 810 | Engine stage — reasoning modes. |
| `stages/retrieval.py` | 592 | Engine stage — retrieval. |

## `licensing/`
| Module | Lines | Role |
|---|---:|---|
| `activation.py` | 616 | Activating and deactivating a licence key on this machine, and whether a build requires one. |
| `flags.py` | 132 | Command-line licence flags, shared by every entry point. |
| `launch_gate.py` | 175 | The licence gate the GUI and CLI entry points share. |
| `machine_id.py` | 184 | Stable machine identity for licence binding. |
| `products.py` | 82 | The ELI products a licence key can name. |
| `signature.py` | 200 | Reading and verifying a signed licence key. |
| `tiers.py` | 58 | Tier policy: seats, EULA references, checkout defaults. |
| `trial.py` | 439 | Per-install trial grant, expiry and revocation. |
| `types.py` | 162 | The licence payload, machine binding and activation state types. |
| `_sdk/_encoding.py` | 17 | `b64url_decode`, `b64url_encode`, `canonical_json` |
| `_sdk/activation.py` | 187 | Activating a key on this computer, giving its seat back, and anchoring the trial to the store. |
| `_sdk/errors.py` | 23 | Errors raised by the SDK. |
| `_sdk/integrity.py` | 147 | Whether a product's installed code is exactly what was released. |
| `_sdk/issuing.py` | 270 | Making licence keys, issuer certificates and revocation lists. |
| `_sdk/keys.py` | 559 | Reading ELI licence keys and deciding what they grant. |
| `_sdk/machine.py` | 145 | This machine's identity, the same in every ELI product. |
| `_sdk/products.py` | 93 | The ELI Products a licence key can name. |
| `_sdk/revocations.py` | 140 | Licences that must no longer be honoured: refunded, disputed, leaked, or made by an issuer that has been withdrawn; and single computers' activations released from a licence (the computer was lost, or the seat moved), which withdraw that computer's key and nothing else. |
| `_sdk/store.py` | 161 | Talking to ELI's licence store, for products that are allowed to go online. |
| `_sdk/trial.py` | 335 | A product's free trial on this machine, started on first use and kept so that the simple ways of restarting it do not work. |
| `_sdk/versions.py` | 132 | Release versions and the ranges a bundle or package works with. |
| `cli.py` | 139 | `build_parser`, `main` |
| `storage.py` | 117 | `license_dir`, `activation_state_path`, `ensure_license_dir`, `load_activation_state`, … |

## `bundles/`
| Module | Lines | Role |
|---|---:|---|
| `chooser.py` | 150 | At start-up, when bundles are installed: open ELI v3, or one of them, in its place. |
| `core_server.py` | 119 | ELI's local server, for a bundle that reaches the core over it. |
| `shared_memory.py` | 219 | What ELI's other applications share with ELI: one database for each, beside ELI's own memory. |
| `work.py` | 188 | The work an add-on does when ELI asks it, one way for every add-on. |

## `tools/`
| Module | Lines | Role |
|---|---:|---|
| `api.py` | 51 | eli.api — a small, curated callable surface over ELI's action executor. |
| `image_engine/fetch_model.py` | 50 | Fetch a diffusers image model's weights into the local models dir. |
| `image_engine/gui_bridge.py` | 456 | Bridge between the GUI image tab and the engine: `ImageGenerationRequest`, model and preset discovery, recent outputs. |
| `image_engine/image_engine/__main__.py` | 3 | `python -m` entry for the image engine CLI. |
| `image_engine/image_engine/cli.py` | 310 | Command-line interface for the image engine. |
| `image_engine/image_engine/contracts.py` | 126 | `EngineConfig`, `JobRequest`, `ArtifactRecord`, `JobResult`. |
| `image_engine/image_engine/plotting.py` | 323 | Loads records and plots them with matplotlib. |
| `image_engine/image_engine/project_analyzer.py` | 41 | `analyze_project_profile`, `infer_style_hints`: derives a colour and style profile from a project path. |
| `image_engine/image_engine/prompt_compiler.py` | 118 | `VisualBrief` and `PromptCompiler`: turns a request into a structured visual brief. |
| `image_engine/image_engine/quality.py` | 86 | Image hashing and scoring (`score_image`, `choose_best`). |
| `image_engine/image_engine/service.py` | 360 | `ImageEngine`: runs image jobs and records artifacts. |
| `image_engine/image_engine/visual_core.py` | 1414 | The procedural renderer: scene types, composition, palettes, atmosphere and post-processing. |
| `image_engine/runtime_paths.py` | 113 | Resolves image-engine paths from the project root or the data directory. |
| `mic_diag.py` | 112 | ELI Microphone Diagnostic |
| `news/news_fetcher.py` | 523 | ELI Web Learning Module — News & Current Events Fetcher |
| `news/news_synthesis.py` | 786 | News synthesis cadence |
| `registry/capabilities_doc.py` | 624 | capabilities_doc.py — regenerate blueprints/capabilities_and_actions.md. |
| `registry/capability_registry.py` | 30 | Process-local capability registry (`register_capability`). |
| `registry/capability_updater.py` | 193 | capability_updater.py |
| `image_engine/image_engine/memory.py` | 179 | `ImageMemory` |

## package root
| Module | Lines | Role |
|---|---:|---|
| `__main__.py` | 183 | Console entry point. `python -m eli` and the `eli` script both call this. |

---

# Part 5 — engine request lifecycle (`engine.process`)

The entry flow, in order:

1. **Pipeline trace id** assigned (`ELI_PIPELINE_TRACE` for observability).
2. **Prompt-injection guard FIRST** — `_eli_sanitize_user_input` runs before the
   router or LLM ever sees the raw text, so injected instructions can't reach
   them unsanitised. (A security control that sits at the very top of the pipe.)
3. **Multi-question splitter** (`kernel/engine.py`) — if a message has more than
   one `?`, more than 25 words and is not conversational, it splits into
   standalone sub-questions (each at least 6 words, at most 4) and answers each,
   so genuinely multi-part asks get multiple grounded answers.
4. Router → **gradient orchestrator** (all CHAT modes, depth by reasoning mode) →
   shared retrieval → specialist bus composition → governed output (Parts 1–4).
   Fallback: direct `AgentBus.dispatch()` if orchestration fails.

Note: `engine.py` still carries `PHASE…` markers: layered patches whose
residue (engine 8.5k plus 9.2k in `kernel/stages/` / executor 7.6k / main-window package 12.9k lines) is documented here at
behavioural level, not line by line.

---

# Part 6 — reasoning modes & autonomous deepening

The 5 reasoning modes have a public name and an internal key; they adapt to the conversation and deepen on
their own.

| Public mode | Internal key | Multi-pass algorithm | Agent time budget | Deepen iters | Confidence target |
|---|---|---|---|---|---|
| **Quick** | quick | single pass | 1.0× | 0 (never) | 0.45 |
| **Normal** | chain_of_thought | one reasoned pass | 1.0× | 1 | 0.55 |
| **Advanced** | self_consistency | N samples + consensus | 1.5× | 2 | 0.65 |
| **Research** | tree_of_thoughts | branch + prune | 2.0× | 3 | 0.75 |
| **Expert** | constitutional_ai | draft → critique → revise | 2.5× | 4 | 0.80 |

**Auto-selection** (`cognition/engagement_tracker.py`): the mode is escalated
automatically as a conversation deepens (Quick→Normal→Advanced→Research) without the
user asking. (Internal strategy keys are stable; users only ever see the public names.)

**Per-mode agent time budgets** (`reasoning_modes.mode_budget_multiplier`,
Stage 1b): each mode scales every agent's timeout — quick/normal unchanged,
deeper modes get proportionally more time. Threaded via `intent["_mode_budget_mult"]`
→ `agent_bus._collect_layer`. Tunable in the Cognition tab (`cog.mode_budget_*`).

**Confidence-driven iterative deepening** (`runtime/grounding_escalation.escalate`,
Stage 2): on a poorly-grounded *checkable-factual* turn, ELI re-dispatches the
agent bus broadly, **escalating the reasoning mode one tier per iteration** and
(Stage 3a) **raising the gather budget** each pass (1.5×→2.0×→2.5×), until grounding
crosses the per-mode target or the per-mode iteration budget is spent (early
no-improvement break). Banter/opinion/command/meta never deepen.

**Background deepening** (`runtime/background_deepening.py`, Stage 3b): a Quick
answer returns instantly; if it was a poorly-grounded factual turn, a background
thread keeps gathering (broad re-dispatch at Advanced + 2× gather) and surfaces a
better answer in the Proactive panel **only if** it crosses grounding 0.55 and
isn't degenerate. Tightly gated (quick-only, grounding<0.40, factual-only,
deduped, 1 in-flight, 10-min cooldown). Toggle: `cog.background_deepen` /
`ELI_BACKGROUND_DEEPEN`.
