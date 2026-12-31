> Every CHAT turn runs the gradient
> orchestrator at a depth scaled to the reasoning mode, with the specialist bus composed
> inside it after shared retrieval (`eli/memory/retrieval.py`). Canonical S01–S12 tracing is in
> `eli/kernel/pipeline_trace.py`; stage 12 learning runs through `learning_coordinator.py`.

# Blueprint — ELI Architecture

The structural map of ELI v3. File paths, counts and names below were checked against the
source tree at 3.0.172; where something is only true at runtime it is marked *(runtime)*.

> ELI is a **local-first, offline-by-default, model-agnostic** cognitive runtime and
> assistant GUI, and also a self-hosted web app (`api/server.py`, described in
> `ELI_USER_MANUAL.md`). No cloud on the inference path, no hardcoded model.
> **216,162 lines across 663 Python files in `eli/`**, plus `api/server.py` (5,831 lines).
> 246 capabilities in `capability_manifest.json`, 215 of them routable and 245 in the
> executor's supported list.

---

## 0. Design principles

1. **Local-first, offline-by-default.** Outbound network is refused at the socket
   boundary (`eli/core/netguard.py`) unless the owner enables it; features that need the
   network opt in.
2. **Model-agnostic.** No model name or size is hardcoded on the inference path. ELI loads
   whatever GGUF is configured and identifies its family from file metadata.
3. **Grounded.** A dedicated subsystem (§9) exists to stop a local model stating things it
   cannot back up.
4. **Persona is not scripted away.** ELI has a distinct voice; functional bugs are fixed
   without flattening it.

---

## 1. Repository map

*Files and lines per package under `eli/`, measured at 3.0.167.*

| Package | Lines | Files | Role |
|---|---:|---:|---|
| `eli/runtime` | 36,361 | 105 | Grounding spine, evidence, response and introspection surfaces, daemons, self-improvement |
| `eli/execution` | 23,446 | 97 | Router and executor: intent → action → side effects. `effectors/` holds the handlers the executor dispatches registered actions to (229 of the 244 supported); `routing/` the intent stages `route()` delegates to |
| `eli/gui` | 26,897 | 65 | PySide6 desktop app: `main_window/` mixins, `labs/`, panels, tabs, startup and first-boot wizard |
| `eli/cognition` | 26,666 | 57 | Agent bus, 12-stage orchestrator, inference, persona, reasoning modes, tone and emotion |
| `eli/kernel` | 15,112 | 23 | `CognitiveEngine` composed from `kernel/stages/` mixins, pipeline tracing, scheduler, self-upgrade, world model |
| `eli/core` | 13,494 | 35 | netguard, paths, settings, hardware profile, load plan, model download, full control |
| `eli/perception` | 15,025 | 36 | Vision, STT, TTS, wake word, voice tone, OS control, gaze |
| `eli/memory` | 10,583 | 13 | SQLite, FTS5, FAISS, knowledge graph, claims, document index, storage policy |
| `eli/world` | 7,933 | 36 | ELI's world: rooms, objects, journal, policy and ledger; building, games and urges; the world feed a body reads (`spatial_feed.py`) |
| `eli/plugins` | 6,127 | 33 | Plugin manager, marketplace client, bundled plugins |
| `eli/tools` | 5,947 | 25 | Image engine, news, capability registry, document tools |
| `eli/planning` | 5,422 | 22 | Proactive daemon, habit scheduler, job, proposal and attention queues |
| `eli/learning` | 3,912 | 14 | LoRA self-training pipeline |
| `eli/integrations` | 4,134 | 18 | Ollama client, MCP client and server, cross-platform media, MPRIS |
| `eli/coding` | 2,720 | 15 | `CodeAgent`: plan → search → verify → repair |
| `eli/licensing` | 4,656 | 26 | Licence activation, machine id, trial and tier gating. An activated key is also kept in the shared ELI key folder (`~/.config/eli-keys/<product>.key`, `ELI_KEYS_DIR`), which ELI VR reads too, and a key found there is taken up; a key is entered from the bundle chooser or the Bundles menu ("Enter a licence key…") |
| `eli/utils` | 2,857 | 7 | Logging, platform compatibility |
| `eli/setup` | 1,541 | 9 | Installer, hardware policy, first-run wizard |
| `eli/system` | 1,969 | 4 | Portable app control, process guard |
| `eli/bundles` | 970 | 4 | Bundles: separate ELI applications (ELI Legal, ELI VR) found and opened on ELI v3's core, with its local server for the ones that need it (moved to the next free port when another program holds ELI's; the port it serves on is written to `server.json` in ELI v3's data folder for ELI VR) |
| `eli/onboarding` | 670 | 2 | Onboarding interview |
| `eli/contracts` | 176 | 2 | Typed runtime-status contracts |
| `eli/editions` | 147 | 11 | Edition packs (base, coding, content, enterprise, healthcare, legal, research, vr): a manifest each, discovered by `eli/editions/__init__.py` |
| `eli/cli`, `eli/brain`, top level | 136 | 2 | Headless REPL, package entry |
| **total** | **233,521** | **608** | |

The largest files: `eli/kernel/engine.py` (5,247 lines, plus 8,671 lines in the
`kernel/stages/` mixins it is composed from), `eli/execution/executor_enhanced.py` (4,246:
registered actions run in their effector modules), `eli/execution/router_enhanced.py` (11),
`api/server.py` (5,831), `eli/memory/memory.py` (4,612), `eli/cognition/agent_bus.py` (3,445),
`eli/cognition/gguf_inference.py` (3,417), `eli/core/hardware_profile.py` (2,930),
`eli/gui/labs/report_tab.py` (3,089) and `eli/perception/audio_stt.py` (2,835).

---

## 2. Entry points and launch

| Command | Target | Notes |
|---|---|---|
| `eli`, `eli-v3`, `eli-cli` | `eli.__main__:console_main` | this install's root pinned, then every option `python -m eli` reads; GUI by default |
| `eli-mcp` | `eli.integrations.mcp.server:main` | ELI as an MCP server |
| `eli-jobs` | `eli.planning.jobqueue_cli:main` | durable job queue CLI |
| `eli-license` | `eli.licensing.cli:main` | licence key commands |
| `eli-gui` | `eli.gui.app:main` | GUI script entry |
| `python -m eli` | `eli/__main__.py` | GUI, or headless with flags |
| `python -m eli --headless` | `eli.cli.headless` | terminal REPL, no Qt |
| `./eli.sh` | `python -m eli` | venv launcher |
| `bash install.sh` | | venv, dependencies, clean config seed, verification |

Boot path (GUI): `eli/gui/app.py` → first-boot wizard when no model is configured
(`eli/gui/panels/startup.py`) → `eli/gui/main_window/window.py:main()` builds `EliMainWindow` →
constructs the `CognitiveEngine` singleton → loads the GGUF named in `config/settings.json`
→ starts the daemons.

A packaged build starts at `packaging/pyinstaller/eli_entry.py`. One window at a time is kept
by an OS lock on a file in the data folder (`_gui_singleton_or_exit`: `msvcrt` on Windows,
`fcntl` elsewhere), held for the life of the process and released by the system however the
process ends; `ELI_ALLOW_MULTI_INSTANCE=1` lifts it. Only the window takes that lock: ELI's own
commands (`--bundle`, `--mcp-server`, `--headless`, ...) go to `eli/__main__.py` as in a source tree, and a
python command line ELI hands its own executable (`-c`, `-m`, a `.py` script) runs as python.

---

## 3. The request lifecycle

Every request goes through `CognitiveEngine.process()` (`eli/kernel/engine.py`). The
reasoning mode a caller names is turned into its one key first (`reasoning_modes.canonical_mode`),
so a public name ("normal") and its internal key (`chain_of_thought`) run the same stages.

```
user input
   │
   ▼
[Router]  eli/execution/router_enhanced.py :: route()
   │   the message taken apart, each part read → {action, args, confidence, meta.matched_by}
   ▼
CognitiveEngine.process(action, args, ...)
   │
   ├─ deterministic fast path (OS, media, status, job actions)
   │      → execute_action() → returned verbatim, no model
   │
   ├─ CHAT (any reasoning mode, Quick to Expert)
   │      → AgentOrchestrator.run() at mode depth
   │         S05 planner → shared retrieval → dispatch_specialists()
   │         → context assembly → broker.infer() → output governor
   │
   ├─ non-CHAT action
   │      → AgentOrchestrator → bus + ReAct tool loop
   │
   └─ orchestrator returns None or raises → AgentBus.dispatch() fallback
```

The canonical stage names (`pipeline_trace.STAGE_NAMES`) are S01 PERCEIVE_INGEST, S02
INPUT_GUARDS, S03 ROUTER, S04 GROUNDING_GATE, S05 PLANNER, S06 AGENT_BUS, S07
CONTEXT_ASSEMBLY, S08 INFERENCE_BROKER, S09 REASONING_SYNTHESIS, S10 OUTPUT_GOVERNOR, S11
RESPONSE_DELIVERY, S12 LEARNING_STATE_UPDATE. Enable tracing with `ELI_PIPELINE_TRACE=1` or
`scripts/eli_startup.sh --trace`.

---

## 4. Routing layer (`eli/execution`)

- **`router_enhanced.py`**: `route(text) -> {action, args, confidence, meta}`, the one way in. The
  reading is in `routing/`, a file for each step or kind of thing:
  - `whole_message.py` takes the message apart (a paste, a greeting, several commands, talk), so each
    part that tells ELI to do something is carried out and the rest is answered;
  - `reading_order.py` holds the order one command is read in (`READERS`): what the conversation left
    open, the command parser (`command_parser.py`), then the readers of one kind of thing each
    (`files.py`, `files_moved.py`, `lookups.py`, `media.py`, `screen.py`, `voices.py`, ...);
  - what none of them reads goes on to what ELI has learned from this user's requests
    (`runtime/readings.py`, `runtime/ways.py`) and to the intent model (`cognition/llm_intent.py`), whose
    answer is held by a grammar to the catalogue's actions, to the arguments each takes and to the values
    each of those may hold, and whose lengths, times, days, places and files are held to what the user said
    (`cognition/action_values.py`, `system/named_files.as_said`). Alarms, timers and scheduled tasks read a time
    with the same reader (`core/when.py`);
  - `route_contracts.py` has the last word: whether the sentence told ELI to do that at all, and whether
    the action can act on what it was given.
- **`core/model_folders.py`**: where ELI looks for models, in one place. Every kind of model
  (chat, the vision pair, the image checkpoint, the speech model) was found by its own scanner
  over its own folder list. Now one list — ELI's own folders, the folders of the models the
  settings name, the folder of the model loaded now, and the folders the user names (the
  `model_dirs` setting, `ELI_MODEL_DIRS`) — is read by the VR mind panel (`world/mind`), vision
  discovery (`perception/vision`), the GUI scanner (`gui/main_window/_common`), the API's model
  list (`/v1/models/installed`) and image-model discovery (`tools/image_engine`); the Settings
  tab's **Models** page lists it and adds to it, and a model chosen by file from a folder nothing
  knew makes that folder known. The speech model is a setting too (`stt_model`, read from the
  settings file; `ELI_WHISPER_MODEL` in the environment still wins), listed from faster-whisper's
  own model names with what is already on disk marked. Vision reads this list and nothing beside it:
  it also took the configured model's own folder and a bare `models`, both resolved against the
  folder ELI was started in, and with the model moved its path read "None" (`config.get_gguf_model_path`
  now gives None), so every folder under the home was searched for GGUFs before the window opened.
- **The learning loop** (`runtime/action_outcomes.py`, `cognition/thoughts.py`, `memory/salience.py`,
  `memory/interest.py`, `cognition/curiosity.py`; `blueprints/epistemic_dynamics.md` §9–§13): every run
  is checked where its effect can be seen, classed by its cause and target, and read back as the chance
  it works here and what worked instead, which ELI tries or advises; every silent decision (a memory
  recalled, a claim used, a route, an act, a failure, a proposal, a memory let go) is one thought with
  its reasons and chance, settled by what became of it and shown in the world's rooms; surprise raises
  the importance of what it was about and is what ELI is curious about; the user's interest is measured
  as memory is; and the three reply gates ask the settled outcomes before holding a reply to their line. In ELI's world the loop reaches the rooms (2026-11-05): thoughts hang as sheets the user can pick up and ask about (`world/shown.py`, `world/embodiment.py` `held_record`, `routing/intents/world_held.py`), thoughts are moments ELI acts on and may write a note of (`world/urges.py`, `world/composer.py`), and games are set at once by rules and the record with ELI's words following (`world/games.py`).
- **`routing/command_parser.py`**: the command language. A sentence is read by its form (what
  stands in front of it, its verb, its object, its modifiers by preposition) before any pattern
  sees its words. The frames (`FRAMES`) say which verb with which kind of object is which action
  and how the parts become the action's arguments, in the shape the executor already takes; the
  verbs are the ones the capability catalogue's activation phrases start with, with what else is
  said for them (`SAID_FOR`: "fire up", "put on", "jot down"); a catalogue phrase with nothing
  variable in it ("show my habits") is a literal and names its action outright, when it names it
  in the action's own words. The atoms are readers that already existed: a web address and a
  path (`routing/_helpers`), a known site (`app_aliases`), a streaming service (`media_runtime`),
  a time of day (`runtime/agenda`); the number words of a duration are read here ("twenty five
  minutes", "an hour and a half"). A line to run ("run the command: ls -la", "run git log and tell me
  what changed") is read by `shell_line` alone, up to where the next instruction starts. A pronoun ("close it", "open it again") is what the last
  command was about, which the engine puts on the turn's facts. The strict pass, ahead of the
  rules, takes only commands whose object is an atom (an address, a path, a duration, a time of
  day, a browser, the IDE, a pronoun with a referent) and is held to change nothing the rules
  already route (the catalogue's own phrases and the eval corpus are the yardstick, in
  `tests/test_command_parser.py`); the lenient pass, after them, takes what no rule did, and for
  an app or a track puts the command to the rules in the catalogue's words first ("fire up
  spotify" as "open spotify"), so the rules keep their knowledge of objects. Whether a phrase can
  be an app's name is the parser's one test (`names_an_app`), and the rules that open an app by
  any name ask its reading (`app_to_open`) instead of keeping their own: "open with a short
  story..." opens nothing, "open up spotify" opens spotify, "open steam and chill" opens steam
  (what follows is not an instruction by its form). What is not read:
  a chain is divided first by `command_splitter`; a question or a statement is not a command;
  shell commands, deletions and changes to who the user is are explicit-only.
  A folder said with the place it is in ("the tide tables folder in my documents") is one path wherever a file or a folder is
  read, listed or opened (`system/named_files.folders_by_place`); "on the desktop" is the screen only when no file or folder is
  spoken of.
- **Questions the parser reads before the rules** (stages `runtime_question` and `report_question`,
  right after the `parser` stage). The words come from the capability catalogue, never from a list
  in the router: each action declares in `effectors/registry.py` facets what it reports
  (`reports`, `counts`), what its report holds the state of (`state_of`, each word with the
  arguments it sets: "ram" gives the runtime explanation's RAM focus, "nvidia-smi" the GPU report),
  and what it explains (`explains`: slow, latency, tokens per second); `registry.facet_values()`
  reads them. `route_runtime_question` reads the clause that asks (by its form: why, what, how
  many, is…) and sends *why ELI is as it is* (or how to make it faster) to
  `EXPLAIN_COGNITION_RUNTIME`, told in words, a state asked of one report to that report, and of
  several to `RUNTIME_STATUS`; a remark ending in "?", a request ("can you speak slower?"), a
  brush-off, how something feels, and words in quotes are not questions about the runtime.
  `route_report_question` reads the sentence that asks for the thing it names, not a list after it;
  "the habits table in your memory DB" asks for the habits (what follows "in" is a place), "the
  habits of owls" are the owls', and where a thing is kept, how it works and what ELI knows of the
  user go to their own readers. Readers shared with the router live here, one copy each:
  `outside_quotes`, `this_one` ("the context window" is ELI's own, "the context window of llama 3"
  is not) and `asks_what_eli_meant`. These readings replaced the GPU and broad-settings guard, the
  runtime-status rules and pattern, the runtime-or-RAM rule and the who-are-you runtime contract.
- **Talk** (`read_as_talk`, `talk`): a greeting, a remark or a complaint that the rules found nothing
  in goes to chat as talk, not to the intent model to be guessed into an action. A phrasal verb is
  another verb wherever its particle stands (`_ANOTHER_VERB`: "shut … up" is not close, "hold on" is
  not pause), and a remark followed by what happened ("half right, you did not play the album") tells
  ELI nothing to do (`command_splitter._about_after_a_remark`), so no rule carries a command out of it.
- **`execution_planner.py`**: typed `ExecutionPlan` and `RouteDecision` artifacts.
- **`route_contracts.py`, `operator_policy.py`, `shell_gate.py`**: what may be routed and
  executed.
- **`portable_intent_contract.py`, `media_runtime.py`, `operator_actions.py`**: media and
  OS intent wiring. Plugin actions are handled directly in `executor_enhanced.py`.

**A command is carried out from a sentence that gives it.** The last stages of the pipeline
match on words wherever they stand, and used to carry commands out from inside sentences that
were not telling ELI to do anything: a complaint that named Spotify stopped the film that was
playing. Three pieces of form now decide, none of them a list of phrases:

- `runtime/command_splitter.py` reads a message as sentences and says, for each, what it tells
  ELI to do, or nothing: a sentence that starts with who or what it is about ("you did not open
  spotify", "it stopped again") or with a question word is about something; one framed as a
  request ("could you ...", "i'd like you to ...") or starting with what to do is an
  instruction. Beside other sentences, a sentence is an instruction only by its form
  (`tells_by_form`): it asks ELI ("could you ..."), starts with what to do ("open ...", "go
  search the web"), or is made of command words only ("volume down"). A statement in the
  material of a question ("Note: the blue crate holds bolts.") writes no note, and a puzzle
  about switches and a lamp is not sent to the smart home. A sentence that turns into one ("this is great, play it again"; in speech, with
  no punctuation, "that was great can you play some jazz") is read as its two parts. It also
  holds the one list of verbs a command starts with (`COMMAND_VERBS`).
  A slip in one of those verbs, or in the "and" before one, is put right before the message is divided
  (`command_words_spelt`: "opem spotify amd play lanterns" is two commands); a word form ("saved"), a name or a title stays as it
  was said. Each command of a list is its own step, and a part that asks for text is answered after them.
- `route_contracts.changes_something(action)` says, from the action's name, whether carrying it
  out changes anything. `route_contracts.fits(text, intent)` is asked of those that do: the
  sentence has to be an instruction, and beyond the command's own words it has to say little
  (a rule that passes the whole message along as its argument is held to the first test only;
  the repeat and transcribe rules match at the start of a sentence, so "repeat exactly" in a
  request for text and a sentence about a transcript start nothing). A message whose every
  instruction asks to be told something (`command_splitter.asks_to_be_told`: "tell me a story",
  not "tell me to …" or "tell me when …") asks for the reply, and no action that changes
  something fits it.
  The router asks it of the word-matching stages; the engine asks it of whatever the intent
  model resolves. A candidate that does not fit is passed over and recorded
  (`router.not_an_instruction`), and that turn is not sent to the intent model.
- `route_contracts.cannot_take(text, intent)` is asked in the same two places, of every action:
  whether it can act on what it was given. A line for the shell is not an app or a place, a folder
  is not an app, and a place on this machine is never looked up on the web unless the message says
  the web. A folder searched for words ("search ~/projects/kite for licence") is a command that
  only reads (`command_parser.searched_here`).
- A message of commands and talk ("see, you can do it! open spotify") is routed as
  `message.instructions_and_talk`: the engine carries the commands out through the executor
  and answers the rest through the full pipeline, with the result in front of the model and
  told that nothing else ran (`_carry_out_agreed`, the path a "yes" to an offer takes).

**What a command names is what it acts on.** `portable_intent_contract.web_open_target` and
`window_target` are the one place each for an "open ..." target that is a website and for the
window a command names. A site is opened by an address that was given, is in the one table of
site names (`app_aliases.WEBSITE_ALIASES`), or is found when the command runs
(`runtime/site_address.py`: the conversation first, then a web search whose result carries the
name); "that website" and "the second link" are looked for in the conversation. An address is
never built from the words ("go to the youtube tab" used to open `https://the youtube tab`).
Maximise, minimise, focus and tab commands keep the window they name; a bare one acts on the
window in front. Every control in the catalogue's "App & window control", "Input control" and
"Media" groups goes straight to the executor, read from the catalogue and not from a list.

Routes that were once bugs are pinned by tests and by `tools/eval/cases.yaml`: media
controls need whole-word, command-shaped input; a bare "do a search" needs a subject;
meta-questions stay in CHAT; realtime facts go to WEB_SEARCH; code words such as "repo"
match whole words only, so "morning report" is not a codebase audit.

---

## 5–6. Agent bus and agents (`eli/cognition/agent_bus.py`)

`AgentBus.dispatch(user_input, intent, ...) -> DispatchResult` selects an agent set
(`_select_agents_for_intent`, or a broad fan-out), runs it over a dependency DAG (flat
parallel if the DAG fails) and aggregates. `DispatchResult` carries `agent_results`,
`action_result`, `memory_context`, `aggregated_confidence`, `grounding_confidence`
(agent evidence only), `agents_used`, `confidence_label` and `orchestrator_plan`.

**15 registered agents** (`_ALL_AGENTS`):

| Agent | Role |
|---|---|
| `BusMemoryAgent` | recall from SQLite, FTS and FAISS into context |
| `SystemAgent` | runs executor actions (WEB_SEARCH, RUNTIME_AUDIT, ...) |
| `HabitAgent` | learned habits |
| `SelfImprovementAgent` | recent failures, improvement proposals, corrections |
| `ProactiveAgent` | proactive patterns and signals |
| `FrontierAgent` | frontier reasoning hooks |
| `PluginAgent` | dispatches to registered plugins |
| `CapabilityAgent` | what ELI can do (capability manifest) |
| `VoiceAgent` | STT and TTS engine state |
| `OrchestratorAgent` | plans and coordinates grounded synthesis |
| `FileCodeAgent` | searches the codebase for code-grounded answers |
| `ReflectionAgent` | session reflection |
| `IntrospectionBusAgent` | live runtime and self introspection |
| `KnowledgeGraphAgent` | entities and relations from the knowledge graph |
| `CriticAgent` | second-tier verifier; runs after its retriever dependencies |

`SpecAgent` runs user-defined agent specifications against the local model. The coding
pipeline, `CodeAgent` (`eli/coding/agent.py`, plan → search → verify → repair), is separate
from the bus and is invoked for CODE_SOLVE and GENERATE_SCRIPT.

---

## 7. The orchestrator (`eli/cognition/orchestrator.py`)

Runs for all CHAT modes at gradient depth, and for non-CHAT actions. Shared retrieval lives
in `eli/memory/retrieval.py` (`retrieve_for_turn()`), called by both `BusMemoryAgent` and the
orchestrator so a turn is not searched twice:

- **Turn cache**: 8 seconds per process. Its key includes every retrieval limit, so a deeper
  pass with larger limits is never served the shallower result.
- **Time window first**: when the question names a period ("last week", "the past two
  weeks"), `query_planner.parse_window` produces a window. Memories inside it are fetched by
  date (`Memory.memories_between`) before any ranking, then ranked by topic. The search
  reports what the window did (`memory_diag`).
- **Sequential by design**: the llama.cpp embedder is not thread-safe.
- **Heuristic rerank** (`cognition/reranker.py`): lexical overlap × recency × importance.
  A neural cross-encoder is not in use.
- **FAISS tombstones**: `vector_store.mark_memory_deleted()` marks stale vectors without a
  rebuild, and a prune or rebuild that takes the entry out drops its tombstone.

Mode scaling (`reasoning_modes.py`): Quick uses the fast planner and a lean specialist
profile; Normal, Advanced, Research and Expert use progressively deeper planner budgets and
wider `mode_chat_agent_profile()` fan-out. Quick still runs the orchestrator.

---

## 8. Inference layer (`eli/cognition`)

- **`inference_broker.py`**: the canonical inference path, `broker.infer()`.
- **`gguf_inference.py`**: the llama-cpp wrapper: live runtime parameters,
  `chat_completion()`, runtime snapshot publishing.
- **`model_identity.py`, `model_output_tokens.py`**: model family and chat template are read
  from GGUF metadata, not from the file name; special tokens are stripped per family.
- **`reasoning_modes.py`**: `quick`, `chain_of_thought`, `self_consistency`,
  `tree_of_thoughts`, `constitutional_ai` (private strategies; the raw reasoning is not shown).
- **`context_synthesiser.py`, `user_info_builder.py`**: prompt and context assembly.
- **`context_budget.py`**: how much of the window memory may use. The reply keeps 13% of the
  window, and what recall found keeps up to 33% of it on every turn; both are settings
  (`cog.reply_share`, `cog.recall_share`), like the persona's 25% and thinking's 50% of a reply.
- **`core/mode_budgets.py`**: what each reasoning mode works with. ELI's own numbers follow the
  model and the context that loaded; a number the user sets is kept apart (`mode_presets_own`) and
  no load changes it. The same holds for the reply length.
- **`llm_intent.py`**: LLM fallback for ambiguous routing. Decoding is constrained by a GBNF
  grammar built from the live action catalogue, so the model can only name a real
  capability, the arguments it takes and the values those may hold (`action_values.py`). A model
  Ollama runs gets the same as a JSON schema. Backends without either fall back to free text.
- Budgeting lives in `kernel/stages/prompt_assembly.py::_build_enhanced_system` and `core/startup_hardware_optimizer.py`.

---

## 9. Grounding and anti-confabulation (`eli/runtime`, `eli/core/grounding.py`)

- **Reports have one answer path**: the action that reads the live state runs once, and its result is
  the answer in quick mode and the evidence the model words in the others. `control_contracts.py` says
  which actions these are; `runtime_snapshot.py` holds what the model in use was loaded with.
- **`grounding_escalation.py`**: a checkable factual turn with low grounding escalates
  (external fact → web agent, self or project fact → broad local fan-out) and hedges honestly
  if nothing grounds it. Offline (the default), a question about what does not change (a
  definition, history, who wrote a book) is answered from the model's own knowledge, the prompt
  saying the network is off; only one about what changes after a model is trained (news, prices,
  results, office-holders, release dates, this year or last, "the new one": `changes_over_time`)
  is hedged. Telling ELI something is not a lookup, but saying what an earlier question meant
  ("I'm talking about the newest movie", `clarifies_a_question`) is that question again; with a
  show or film being talked about or playing (`conversation_thread.extract_thread_topic` reads ELI's
  own "Playing: ..." line, never a placeholder like "something else"), "the new one" of it is looked
  up, and a search asked for with no subject of its own ("do a web search, you should be smart
  enough") searches what the talk is about, never the remark. Env: `ELI_GROUNDING_ESCALATION`.
- **`evidence_ledger.py`, `evidence_arbitration.py`**: what counts as evidence and where it is
  recorded (the ledger also records every executed action); `evidence_arbitration.py` scores a
  tool result as an evidence item.
- **`persistence_gate.py`**: keeps internal report dumps out of memory.
- **`response_contracts.py`, `final_response_provider.py`,
  `user_visible_response_surface.py`**: shape and clean the user-visible answer.
- **`truth_report.py`, `eli_identity_audit.py`, `control_contracts.py`**: runtime truth,
  identity grounding, control-action contracts.
- **`cognition/output_governor.py`**: the final governance pass, including removal of false diagnoses when
  retrieval demonstrably ran.

The known weak seam is internal state leaking into spoken output on the plain CHAT path
(identity confabulation, telemetry dumps). It is defended, not closed.

---

## 10. Execution layer (`eli/execution/executor_enhanced.py`)

- `execute(action, args) -> dict`. The executor's supported list holds **245 actions**; the
  manifest declares **246 capabilities**, of which **215 are routable** and 245 are in the
  supported list.
- **Effectors** (`eli/execution/effectors/`): 229 of the supported actions are registered by an
  effector module and run there; the executor looks an action up in the registry
  (`effectors/registry.py`) before anything of its own. `effectors.load_all()` imports each
  module on its own: one that fails to import is logged and listed by `effectors.failed()`
  while the rest still load, and a packaged build's self-test fails when that list is not empty.
- **Fast path** (`kernel/stages/fast_actions.py`): deterministic OS, media, status and job actions (`VOLUME`,
  `MEDIA_CONTROL`, `NEXT_MEDIA`, `OPEN_APP`, `DATE`, `SHELL_EXEC`, `ANALYZE_IMAGE`,
  `CHECK_JOB`, `BACKGROUND_JOBS`, ...) return the executor result verbatim.
- **Calendar and reminders** (`runtime/agenda.py`): ELI's own, stored locally. `ADD_EVENT`
  (also moves an event: "i meant 8pm"), `LIST_EVENTS`, `REMOVE_EVENT`, and `SET_ALARM` for
  "remind me ...". A notifier thread delivers what is due; the next 36 hours go into every
  prompt as facts, next to the clock times worked out from the user's message.
- Action families: media and OS control, files and documents (`SUMMARIZE_FILE`,
  `ANALYZE_PDF[_FOLDER]` including per-file mode and saving into memory, `CREATE_DOCUMENT`),
  web (`WEB_SEARCH`), news, weather, memory (`MEMORY_STORE`, `MEMORY_RECALL`), code
  (`CODE_SOLVE`, `GENERATE_SCRIPT`), background jobs, self and runtime reports
  (`RUNTIME_STATUS`, `SELF_REPORT`, `RUNTIME_AUDIT`, `EXPLAIN_*`), vision, image generation,
  scheduling.
- **Background jobs** (`runtime/background_tasks.py`): `submit/get/list`. Heavy PDF-folder
  analysis backgrounds itself; `CHECK_JOB` returns the real result.
- **YouTube playback** lives in `eli/integrations/media/youtube_playback.py`; the media
  effector delegates to it. `yt-dlp` and `mpv` fetch the stream themselves, past ELI's own
  socket guard, so with the Net toggle off they are not started and the play is reported as
  not played (`reason: offline`). `yt-dlp` is one of the dependencies in `pyproject.toml`,
  so every install and every release build has it.

### Plugins (`eli/plugins`)

Bundled: `calendar`, `document_reader`, `media`, `notes`, `pomodoro`, `system_stats`, `tts`,
`weather`, `web`, `web_automation`. State is in `config/plugins_state.json` (gitignored).
Custom agents and plugins are trust-gated (§ plugin table below).

---

## 11. Memory subsystem (`eli/memory`)

- **`memory.py`** (`Memory`, `get_memory()`): long-term store over SQLite and FTS5, plus
  failure, observation and habit logging.
- **`policy.py`**: the storage policy. Every row carries an origin (`user_said`, `eli_said`,
  `telemetry`, `news`, `tool`); repeats are merged (`seen_count`); a forgetting curve scales
  weight by importance, origin and reinforcement; faded derived rows move to
  `memories_archive`. A daily `run_upkeep()` does the merging, decay, archiving, identity
  merge and learning-table tidy. Full detail in `memory.md`.
- **`vector_store.py`**: FAISS index at `artifacts/vectors/index.faiss`; embedder
  `<models_dir()>/embeddings/nomic-embed-text-v1.5.Q4_K_M.gguf` *(runtime)*, where the download puts it.
- **Knowledge graph**: `kg_entities` and `kg_relations` (FTS5-backed) in the user database.
- **Working memory** (`cognition/working_memory.py`): session-pinned facts with dates
  preserved, restored across sessions.
- **Personal memory**: `runtime/personal_memory_*`, `persona_updater`.

**Nine SQLite files** under `artifacts/db/` *(runtime)*: `user.sqlite3` (memory, conversation,
knowledge graph, learning tables), `agent.sqlite3` (ELI's own memory, self-improvement records, lessons and agent
metrics), `body.sqlite3` (ELI's own code and this machine), `coding_memory.sqlite3` (coding bug fixes), `agenda.sqlite3` (ELI's
calendar), `capability_state.sqlite3`, `orchestrator_audit.sqlite3` (the hash-chained audit ledger),
`documents.sqlite3` (the document index); the job queue keeps `jobs/jobs.sqlite`.
The first run builds every table of every store (`core/init_data.py`), and the blank templates
(`config/templates/db/`) are that first run with no rows; `user.sqlite3` holds 35 tables plus four FTS5 indexes
(`blueprints/memory.md`, Schema). Self-improvement records (`improvements`, `failures`,
`corrections`, `capability_proposals`) are written to `agent.sqlite3`; the
copies in the user database are empty. Recall is hybrid: keyword, FTS5, FAISS, knowledge graph and
recent conversation, merged and reranked (§7).

---

## 12. Perception (`eli/perception`)

- **Vision**: `vision.py` (model-agnostic vision-language through the model's own projector: the setup
  offers Qwen3.5 and Gemma 4 vision models; hot-swap; the multimodal encoder is forced to CPU to avoid a CUDA clip segfault),
  `analyze_image.py`, `ambient_vision.py`, `screen_locator.py`, `gaze_engine.py`,
  `analyze_csv.py`, `analyze_pdfs.py`.
- **STT**: `local_whisper_stt.py` (faster-whisper, offline when the Net switch is off),
  `audio_stt.py`, `voice_worker_streaming.py`. Default wake phrases: "computer",
  "hey computer", "eli", "hey eli" (`wakeword.py`); a music-bleed filter and an echo gate
  sit in front of the transcript.
- **TTS**: `tts_router.py` (voice routing), `tts_kokoro.py` (Kokoro, the default voice), `tts_qwen3.py` (Qwen3-TTS on a GPU), `tts_xtts.py` (the clone registry).
- **OS**: `os_controller.py` (app, window, keyboard, mouse), `ui_tree.py`,
  `desktop_capabilities.py`.

---

## 13. Persona (`eli/cognition/persona*`)

- `persona.txt` (authored) and `persona.auto.txt` (overlay) hold the voice.
- `persona_updater.py` updates the overlay, knowledge graph and user profile each turn.
- `persona.py` composes the two with the user's preferences.
- `tone_analyzer.py` and `tone_adaptor.py` read the user's tone; `emotion_timeline.py` keeps
  a history that lets ELI notice a sustained mood.
- Generation injects a budget-trimmed persona and situation brief
  (`kernel/stages/prompt_assembly.py::_build_enhanced_system`); a live-runtime fact is injected for model and
  identity questions so ELI reports the loaded model.

---

## 14. Daemons and background loops

- **Proactive daemon** (`planning/proactive_daemon.py`): pattern signals (time habit, topic
  focus, recurring errors, active project); runs an autonomy tick after the owner's turns and when a goal falls due.
- **Self-improvement pass** (`runtime/self_improvement.py::analyze_and_improve`): run by the proactive daemon once
  the owner is away (quiet for longer than any pause of theirs this session) and something is new: a turn of
  theirs, a failure that started to come back, or a model that came up. It judges the fixes on probation, closes a
  failure once the turns (or its action's runs) since show it stopped, by the one test
  (`epistemics.compare`), gives up a repair with no fix to apply, and has the coding agent write a fix for each
  failure of ELI's own code it has not finished with: the whole file where it fits the model's window, else the
  function at fault. A closed failure that comes back is open again. A failure is stored with a capsule (input, versions, model, error class), and a
  candidate patch is tried on a hard-linked copy of the tree and compared with the same tests on
  the untouched tree: only a candidate that fixes something and breaks nothing is applied, every
  candidate stays in the archive (`code_patches`) with its verdict and cost, and the tests, the
  evaluator and the safety gates cannot be patched by a candidate. `ELI_SELFPATCH_UNPROVEN=1`
  restores applying without proof.
- **Habit scheduler** (`planning/habits_scheduler.py`, `habits.py`).
- **Scheduler** (`kernel/scheduler.py`); **background tasks** (`runtime/background_tasks.py`).
- **Body map** (`body/source.py`, `body/machine.py`); **ambient vision loop**.
- **World event bus** (`world/world_event_bus.py`).
- **Memory upkeep**: once a day, started asynchronously at engine init and after responses.

---

## 15. Learning and self-training (`eli/learning`)

A LoRA fine-tuning pipeline: `bootstrap_phi3_base.py`, `base_model_resolver.py`,
`dataset_builder.py`, `dataset_filters.py`, `review_queue.py`, `training_preflight.py`, `lora_trainer.py`,
`lora_trainer_guard.py`, `lora_eval.py`, plus `target_registry.py` (operator-declared
targets, any model family) and `review_queue.py` (the human review gate).

---

## 16. EliWorld (`eli/world`, the EliWorld tab, `kernel/world_model.py`)

An internal world the agent inhabits. `world_event_bus.py` receives runtime events;
`local_world_bridge.py` bridges to the model; snapshots, ledger and journal are under
`artifacts/world/`. Everything that changes the world goes through `building.py`, and so through
the world's policy and its ledger.

`spatial_feed.py` is the world as a body needs it (ELI VR now), served on the local API server
under `/v1/world/*`; `docs/EMBODIMENT.md` is the contract. The feed only reads. The owner's
message carries ELI's records (`shown.py`: memories, goals, beliefs, results, the agenda, the
evidence, the books, what happened lately). A caller who is not the owner (a member under the
server's roles) gets the house, the models and their own thoughts; the owner's pictures and
books are not found for them. A client that says it keeps the records it was sent
(`kept-records`) is sent each record whole once and by its id after that (`spatial_feed.lighten`).

---

## 17. Core infrastructure (`eli/core`)

- **`netguard.py`**: offline by default: `guarded_urlopen`, a process-wide socket guard
  (fail-closed on non-loopback while offline), and `allow_network()` for deliberate
  user-initiated fetches.
- **`paths.py`, `portable_paths.py`, `legacy_paths.py`**: path resolution (dev
  tree vs platform directories, `ELI_*` overrides, read-only frozen bundles).
- **`runtime_settings.py`, `config.py`**: settings load, merge and heal; `DEFAULTS` are clean
  (offline, no model, wizard on). `config/settings.json` is per user and gitignored, seeded
  from `config/templates/settings.template.json`.
- **`hardware_profile.py`, `startup_hardware_optimizer.py`**:
  detect GPU and VRAM and pick context, GPU layers and batch (one fit calculation shared by
  the loader and the startup dialog).
- **`model_download.py`**: the models offered at setup, each pinned to a revision, under Apache-2.0 or
  MIT: chat and vision models by the owner's hardware tiers (no graphics card of its own, then by the
  GPUs' free memory), each tier's as fast, normal and large (`tier_picks`), and the embedders by role.
  Each is judged against the machine before it downloads (`placement`: on the GPU, a mixture of experts
  with its experts in RAM, in shared memory, partly on the processor, or too big; from facts read from
  its header and llama.cpp's simulated load) with one recommended (`recommend`); downloads are
  resumable, every part of a model in parts, checked by each file's SHA-256, netguard-gated, write the
  model's licence beside it, and record a vision model or embedder as the one in use. Install-time menu
  only.
- **`grounding.py`**: shared grounding helpers.

---

## 18. GUI (`eli/gui`)

PySide6 (LGPL). `main_window/` (`window.py` builds `EliMainWindow` from the mixins in `_mixins/`; `models.py`, `adapters.py`, `widgets.py`), `app.py` (boot), `labs/` (the Labs sub-tabs), `panels/` (`startup.py`: StartupModelSelectionDialog,
FirstBootWizard and the hardware tuning dock; `settings.py`, `agent_wizard.py`,
`permission_dialog.py`), `tabs/` (`eli_world_tab.py`, `experimental_tab.py`,
`tasks_tab.py`, `training_tab.py`, `extensions_tab.py`), `docks/` (operator console,
proactive dock), `widgets/` (animated face, voice downloader, Ollama selector). PySide6 only.

---

## 19. On-disk layout (`artifacts/`, runtime)

```
artifacts/
├── db/{user,agent,body,coding_memory}.sqlite3
├── vectors/index.faiss            # semantic index
├── conversations/                 # conversation exports
├── documents/ , scripts/          # generated artifacts
├── runtime/                       # runtime state and capability inventory
├── runtime_snapshot.json          # live model/runtime truth
├── world/                         # snapshots, ledger, journal
└── analyze_image_*/               # vision outputs
config/  settings.json (gitignored) · templates/ · plugins_state.json · voices/ …
models/  <your>.gguf · embeddings/ · whisper/ · image/
tts_kokoro/ the Kokoro voice's files a release build carries (not in git)
```

---

## 20. Known seams and weak points

1. **Large files.** `executor_enhanced.py`, `router_enhanced.py`, the engine and its stage mixins
   and the retained GUI monolith hold about a quarter of the code. The executor is an action ladder with a high regression
   surface.
2. **Internal state → spoken output.** The recurring failure class. The grounding gate and
   escalation defend it; they do not close it on the plain CHAT path.
3. **Swallowed errors.** 210 handlers are a lone `pass` and 5,303 catch `Exception`,
   most of them logging at debug level. A ratchet test (`tests/claims/test_no_silent_swallow.py`)
   stops the silent count rising.
4. **Latency versus model size.** On an 8 GB GPU a 24B model at Q5 offloads few layers and
   answers in minutes; a 7–9B Q4 is the sweet spot. The startup dialog shows the real fit.
5. **One main window.** `eli/gui/main_window/` is the window; the old single-file copy was removed, and `tests/test_gui_names_resolve.py` builds the window offscreen.

---

## 21. Where to make a change

| To change… | Edit… |
|---|---|
| how input is routed to an action | `eli/execution/router_enhanced.py` |
| what an action does | `eli/execution/executor_enhanced.py` |
| which agents run and how grounded | `eli/cognition/agent_bus.py` |
| the 12-stage orchestration | `eli/cognition/orchestrator.py` |
| prompt and persona budget, the engine spine | `eli/kernel/engine.py` |
| anti-confabulation | `eli/runtime/grounding_escalation.py`, `eli/cognition/output_governor.py`, `self_claims.py` |
| final answer shaping | `eli/runtime/*response*`, `cognition/output_governor.py` |
| memory store and recall | `eli/memory/memory.py`, `policy.py`, `retrieval.py`, `vector_store.py` |
| model loading and inference | `eli/cognition/gguf_inference.py`, `inference_broker.py` |
| offline and network policy | `eli/core/netguard.py` |
| paths, settings, model download | `eli/core/{paths,runtime_settings,model_download}.py` |
| the GUI | `eli/gui/main_window/`, `eli/gui/labs/`, `eli/gui/panels/`, `eli/gui/tabs/` |
| evaluation and regression | `tools/eval/` |

---

## Plugins, agent specifications and training surfaces

### `eli/plugins/`: a loader plus a gated marketplace client

| Module | Lines | Role |
|---|---:|---|
| `manager.py` | 507 | discovery, enable and disable, install and uninstall |
| `permissions.py` | 351 | capability vocabulary, consent decisions, grants, audit ledger |
| `manifest.py` | 353 | manifest schema and static capability verification against source |
| `integrity.py` | 464 | sha256 pinning, ed25519 signatures, operator-trusted publishers |
| `security_scan.py` | 502 | multi-engine malware scanner |
| `marketplace.py` | 820 | federated registries, preview and install, licence keys |
| `mcp.py` | 447 | MCP server config, runtime preflight, handshake verification |

`_plugins_dir()` resolves through `paths.plugins_dir()`, and `_plugin_search_dirs()` scans
bundled built-ins and user installs, so a downloaded plugin is never written into a
read-only installation.

### `eli/cognition/`: agents get a specification

| Module | Lines | Role |
|---|---:|---|
| `agent_spec.py` | 418 | `AgentSpec`: objective, prompt, triggers, success criteria, examples |
| `agent_trust.py` | 239 | path-keyed trust with provenance, scanning, revocation |

`agent_bus.SpecAgent` runs a spec against the local model and scores the output against the
spec's own criteria. Spec agents execute no arbitrary code and bypass the trust chain.

### GUI surfaces

`tabs/training_tab.py` (Labs ▸ Training), `tabs/extensions_tab.py` (the Extensions tab; Settings ▸ Marketplace shows the same tab opened at Browse),
`panels/permission_dialog.py` (consent dialog and worker-to-GUI-thread bridge).

### Paths

`paths.learning_dir()` joins `models_dir()`, `voices_dir()` and `plugins_dir()`. The rule:
runtime state never lives in the installation, because `project_root()` is a read-only mount
in a packaged build.
