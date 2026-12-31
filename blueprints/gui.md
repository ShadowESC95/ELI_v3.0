# ELI GUI

`eli/gui/` — 25.3k LOC across 59 modules (top-level launcher, `main_window/` package, `labs/` package, panels, tabs, docks, widgets). A full native PySide6 desktop app (with a
Qt-binding compat shim), plus a first-boot launcher and a large scientific
"Labs" workspace.

## Tab map

The window builds 14 pages in this order (`_mixins/tabs.py::init_ui`), shown in a rail down the left with an icon and a
colour each (`design.page_look`; Ctrl+B narrows it to the icons):

```mermaid
flowchart TD
    W([ELI window]) --> T{main pages}
    T --> Chat[Chat]
    T --> Pro[Proactive · Waiting for you · Habits · Suggestions ·<br/>Summaries · Insights · Self-Improve · Memory]
    T --> QA[Quick Actions]
    T --> Scr[Screen]
    T --> Fil[Files]
    T --> Mem[Memory · what was said and what is remembered]
    T --> Labs[Labs · 8 sub-tabs]
    T --> Cod[Coding · Code · Test and review ELI]
    T --> Tsk[Tasks · what ELI works through by itself, and all background jobs]
    T --> Rep[Report Builder]
    T --> Wld[Eli's World]
    T --> Aud[Audit · What ELI did ·<br/>How the last answer was made]
    T --> Ext[Extensions]
    T --> Set[Settings · Models · Runtime · Reasoning ·<br/>Identity · Audio · Application ·<br/>Agents · Gaze · Web Server · Advanced]
    Labs --> L1[Notebook · Jupyter · Calculator · Physics]
    Labs --> L2[File Chat · Workspaces · Sim/IDE]
    Labs --> L4[Training · LoRA wizard]
    Set --> S2[Advanced dialog · Agents · Models · Cognition ·<br/>Marketplace · Self-Upgrade]
    Ext --> E1[Overview · Browse · Installed · Permissions ·<br/>MCP servers · Sources · Settings]
```

### Training, marketplace and evaluation

| Surface | Where | What it is |
|---|---|---|
| 🎓 **Training** | Labs sub-tab | four-step LoRA wizard: Hardware → Target → Data → Train |
| 🛒 **Marketplace** | Extensions tab; also shown under Settings | community plugins: browse, verify, scan, install, permissions, sources |
| **Permission dialog** | anywhere | Android-style consent: Allow once · Always allow · Not now · Never allow |
| 🎯 **Eval board** / ⚖️ **Eval + judge** | Coding ▸ Test and review ELI | behaviour regression board, run in-process |

## Files

| File | LOC | Role |
|---|---:|---|
| `app.py` | 325 | launcher, load plan for the chosen model, entry `main()` |
| `main_window/window.py` | 846 | `EliMainWindow` and `main()`, composed from the mixins below |
| `main_window/_mixins/settings_model.py` | 2178 | settings pages and model loading |
| `main_window/_mixins/chrome_io.py` | 1806 | window chrome, input/output plumbing |
| `main_window/_mixins/tabs.py` | 1062 | builds the main tabs |
| `main_window/_mixins/conversation.py` | 1502 | chat turn handling; commands that need no model (`_run_now`) |
| `main_window/_mixins/features.py` | 737 | feature toggles and panels |
| `main_window/models.py` | 203 | `LocalModelManager`, `OllamaModelManager` |
| `main_window/adapters.py` | 96 | `CentralMemoryAdapter`, `ExecutorBridge` |
| `main_window/widgets.py`, `_common.py` | 450, 555 | shared widgets and helpers |
| `labs/` (16 modules) | 5.8k | the Labs sub-tabs; `report_tab.py` is the largest (3212) |
| `panels/startup.py` | 154 | the start-up window: step 1 the models, step 2 how the model fits this computer |
| `panels/model_choice.py` | 358 | the models page, step 1 of the start-up window and Settings ▸ Models |
| `panels/model_catalogue.py`, `panels/model_jobs.py` | 461 | the models to download, and the models of ELI's other jobs |
| `panels/load_fit.py` | 398 | step 2: the load plan in plain words (`core/load_plan_words.py`) and what may be changed |
| `panels/gpu_pack.py` | 157 | the graphics engine's row: installed, missing, switched off |
| `panels/hardware_dock.py` | 89 | the hardware tuning dock |
| `panels/settings.py` | 628 | settings dialog: Agents, Models, Cognition, Marketplace, Self-Upgrade |
| `tabs/extensions_tab.py` | 2029 | Extensions tab: plugins, MCP servers and the marketplace; the same widget is the Settings ▸ Marketplace page |
| `tabs/training_tab.py` | 816 | Labs ▸ Training, the LoRA wizard |
| `panels/permission_dialog.py` | 230 | plugin consent dialog and its thread bridge |
| `docks/operator_console_dock.py` | 296 | operator console dock |
| `widgets/ollama_model_selector.py` | 118 | Ollama in the toolbar: its on/off switch and its models |
| `widgets/ollama_setup.py` | 257 | Ollama's set-up window: start, stop, address, models |
| `widgets/command_bar.py` | 68 | the commands of ELI's that wait for the owner, over the message box, with Run and Dismiss |
| `license_dialog.py` | 292 | licence activation and purchase dialogs |
| `off_thread.py` | 41 | blocking work off the window's thread |

## Launcher (`app.py`)

The entry path: `_auto_tune(model_path)` (the load plan `gguf_inference.load_model` uses,
from `core/load_plan.py`, as the values the setup screen shows and saves), `_pick_model`,
`_confirm_params`, config load/save. `main()` runs the licence gate, the first-run database
bootstrap and the bundle chooser, then either hands over to the window, whose startup model
picker is shown (`show_startup_model_picker`), or loads the saved model and then calls
`main_window.main()`. `--setup` forces the terminal setup.

In a packaged build the entry is `packaging/pyinstaller/eli_entry.py`, which keeps one window
at a time with an OS file lock (`_gui_singleton_or_exit`); a second start exits. The lock is
released by the system when the process ends, however it ends.

## Main window (`main_window/`)

`EliMainWindow` in `window.py` is composed from the mixins under `_mixins/`. The classes below
live beside it and are application logic, not just UI:
- `CentralMemoryAdapter` — bridges the GUI to the memory subsystem.
- `LocalModelManager` (`models.py`) — discover/load/swap local GGUF models.
- `OllamaModelManager` (`models.py`) — the model the user chose in Ollama, loaded as any other. Optional:
  ELI's own GGUF models are the default.
- `ExecutorBridge` (`adapters.py`) — routes GUI actions into the executor/engine.
- UI widgets: `_QABoard` (quick-action card board), `_MiniTelemetryGraph` (live
  telemetry), `_ZoomableSettingsView`, `_ZoomableImagePreview`, `_FlowLayout`,
  `_CapabilityList`.

Threading: every long-running worker in this file marshals results back to
the GUI thread via a class-level `pyqtSignal` connected with an explicit
`Qt.ConnectionType.QueuedConnection`. Never `QTimer.singleShot(0, ...)` from a worker
thread: it has no guaranteed event loop, so the call may never run.

### The status-bar confidence/grounding badge

`_update_confidence_meta_label()` (`main_window/_mixins/conversation.py`) reads
`CognitiveEngine._last_request_meta`, refreshed once per turn via the `_conf_meta_update_sig` signal
fired at the end of the send-message worker. The turn's figures are published whether its reply was
streamed or made in passes, and what is shown is the finished reply's own score (stage 12), not the
agent bus's, which is 0.0 on a greeting because the bus is left out of those.

See `tests/test_confidence_badge_reflects_the_real_turn.py`.

### Conversation mode and the voice controls

A code block or a command's output longer than the chat can show at once appears as its start and its end with
"… show the other N lines …" between them; a click brings the rest (`widgets/long_output.py`). The web page gives a
long block its own scroll bar.

The chat row's **💬 Converse** button (or *"let's have a conversation"* said or typed) turns on
conversation mode (`eli/perception/conversation.py`, wired in `ConversationMixin`): the microphone
listens with no wake word for each turn, each turn runs in the fast reasoning mode
(`canonical_mode("fast")`, i.e. Quick, whatever the picker says), and the reply is spoken while it
is streamed (`speech_stream.SpeechStream`, fed from the turn worker's tokens; at the engine's
`__MAIN_REPLY_DONE__` the worker waits until the reply has been heard, so a turn the user cuts off is
closed unstored and recorded as far as it was heard). A label beside the button shows the state
(👂 Listening, 💭 Thinking, 🗣 Speaking, ⏸ Paused, and "no microphone: type to talk" when the
listener is not running); the label after it shows the voice as set now (voice, pace, level,
tone). Everything said or typed goes through `Conversation.heard` first (`_take_message`): a
conversation or voice control ("wait", "go on", "stop", "speak slower", "use the British voice", "stop
the conversation") is carried out there and never reaches the engine; a spoken turn while a reply is
being written or spoken cancels it (`_request_generation_cancel`) and is the next turn; a typed one
waits its turn as before. Typing in the chat box counts as the user being there for the idle end. The
voice picker follows a spoken voice change. Offscreen test: `tests/test_conversation_mode.py`
(`tests/_gui_runtime_checks.py converse`).

**Settings ▸ Audio**: *Automatic sensitivity* (on by default) uses the room's own speech gate
(`noise_floor.py`); off, the *Speech level (manual)* number is used. A live meter shows the mic's
level against the gate and the room's level. The wake card has the **wake phrase** (applied at once
and the detector trained on it in the background), the wake detector's status (trained when, clips
of the owner's wake word kept from use, how many since the last training) and *echo cancellation*
(PipeWire's, run by ELI for itself, so Linux only: on Windows and macOS the option is greyed out and the status says none runs; its state or why it is off). All are saved in the settings
(`stt_sensitivity_auto`, `stt_energy_threshold`, `stt_echo_cancel`; the phrases in
`models/wakeword/wake_config.json`).

### Commands that need no model

`ConversationMixin._needs_no_model` asks the engine whether a message is a command it runs
without the model (pause, next, "volume 40%"). Such a command goes through `_run_now`: the
engine on its own thread, at once, while a reply is coming, while the model loads, and when no
model is loaded at all. Anything else with no model loaded gets the "no model is loaded"
notice.

### Tasks tab (`tabs/tasks_tab.py`)

The upper table lists the tasks ELI works through by itself (`planning/work_loop.py`): how many of the things each asks
for are done, and the step that waits for an answer.

| Button | What it does |
|---|---|
| **Yes** | Go on, with the step that waits when one does. |
| **Always** | Yes, and ELI may take that same step by itself from now on. |
| **No** | Not that step: ELI looks for another way. With no step waiting, the task is put away. |
| **Pause** | Pause the task, or go on with it. |
| **Undo** | Put back everything the task changed on disk. |
| **Always allowed…** | The steps ELI takes without asking, and taking that back. |

The same answers can be given in the chat ("yes", "always", "no", "undo that"), and "how is the task going?" shows the
steps there. The lower table holds background and scheduled jobs.

## Coding (`coding_tab.py`)

The code in an editor on the left, with its file row (New, Open, Save, Save as: `code_editor.FileRow`, shared with
Labs ▸ Sim/IDE), its language and **Run**; ELI beside it on the right.

| Button | What it does |
|---|---|
| **Ask** (Enter) | ELI answers beside the code. The code stays as it is. |
| **Change the code** | ELI writes the change into the editor while the user watches. A part marked first is the only part that changes. **Put mine back** returns the user's own code. An answer that breaks off, or is stopped, changes nothing. |
| **Write and test** | The coding agent (`coding_agent.md`) plans, writes, runs, tests and corrects. Each stage is said and its code is seen as it is written (`coding/watch.py`). It is also a job in Tasks. |
| **Fix it** | Shown when the last run went wrong: hands ELI the code and what the run said. |
| **Stop** | Ends either at the next word. |

**Run** uses the coding sandbox (`coding/sandbox.py`): no internet, and it can write only in a folder of its own. The model is asked by
`coding/talk.py`, with as much of the talk so far as fits; code too long for the loaded model is refused with a
line saying to mark a part.

The second page, **Test and review ELI**, runs ELI's own tests and its behaviour board.

## Audit (`tabs/audit_tab.py`)

**What ELI did**: a row for each entry of `runtime/orchestrator_audit_ledger.py`, searched and filtered by result and
source; a chosen row shows all that is kept of it. The line above says whether the record is whole. It is checked off
the window's thread when the page opens, every 15 seconds while it shows, and on **Check again**. **How the last answer was made**: the agents of the last turn, by layer.

## Labs workspace (`labs/`)

The "scientific workspace" tab (`labs/container.py` builds it) with **8 sub-tabs**: Notebook, Jupyter,
Calculator, Physics constants, File Chat, Workspaces, Sim/IDE, **Training**. (Report Builder and Memory are main tabs; Test and review is in Coding, the orchestration view in Audit.) This is the research-bench surface (reflects whatever technical/research work
the active user does, surfaced dynamically from their own data).

### Labs ▸ 🎓 Training (`tabs/training_tab.py`)

The GUI half of the LoRA pipeline. Four steps: Hardware → Target → Data → Train.
Training reaches the GUI through **signals only** on a **QThread** with cancel.

### Extensions and Settings ▸ 🛒 Marketplace (`tabs/extensions_tab.py`)

One widget, `ExtensionsTab`: the Extensions main tab, and the Settings dialog's Marketplace
page, which is the same widget opened at Browse. Its pages: **Overview**, **Browse**,
**Installed**, **Permissions**, **MCP servers**, **Sources**, **Settings**. See `security.md` for the verification and scanning
model — the short version is that the install path is deliberately slow, nothing is
written to disk before the operator has seen a scan result, and what is written
arrives switched off with no permissions granted.

### The consent dialog (`panels/permission_dialog.py`)

Android-style runtime permission: **Allow once · Always allow · Not now · Never allow**.
`ConsentBridge` marshals worker-thread requests onto the GUI thread with a bounded
timeout that **denies** if the GUI never answers.

## Other surfaces

- `panels/startup.py` — the start-up window, in two steps; `panels/model_choice.py` is also Settings ▸ Models.
- `panels/agent_wizard.py` — edit agent metadata via `AgentSpec`.
- `docks/operator_console_dock.py`, `docks/proactive_dock.py`.
- `widgets/ollama_model_selector.py`, `tabs/eli_world_tab.py`.

## Honest assessment

- **Strong:** genuine feature-rich desktop product — dockable panels, quick-action board,
  live telemetry (read every 2 s on a thread of its own, because asking a card can take seconds), local model management,
  start-up window in two steps, scientific workspace. The Settings batch box records a batch the user types
  (`batch_size_source`); one the window or the tuner shows is the planner's to choose.
- **Weak / watch:**
  1. **The window is built in a test**, because an import clean-up can leave it unable to start while
     every other test passes: `tests/test_gui_names_resolve.py` resolves every name the modules use through their
     `import *`, checks every `self.` method the window calls, and builds the window offscreen.
  2. UI logic instantiating engine/memory directly makes a clean headless mode
     harder (there *is* `eli --headless`, but the GUI module re-implements
     bridges rather than sharing one service layer).


### Marketplace panes and the one-click path

Browse carries two buttons on purpose. **⬇ Install** is the one-click path — it
downloads to memory, checks the checksum and signature, runs every scanner, and then
either installs (when nothing needs deciding) or opens the full review dialog with
scan results pre-filled.
