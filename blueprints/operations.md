# Blueprint: running ELI

What the drawings (`architecture.md`, `diagrams.md`, `architecture_ascii.md`) do not show: starting, what runs side by
side, what is let go when room runs out, what happens when something fails, and how ELI is tested. Read from the code;
an estimate says that it is one.

---

## 1. Starting

| Step | Cost | Notes |
|---|---|---|
| the embedder and the FAISS index | small | loaded before the model, so the load plan sees the memory the embedder takes |
| **the chat model** | **most of it** | the file from the disk (4.4 GB for a 7B model at Q4, 15.6 GB for a 24B) and its layers onto the card |
| a vision model | none by default | loads with the chat model only when `vision_coresident` is on; otherwise when a picture is to be looked at |
| faster-whisper `small.en` | small | on the card only when it fits beside every layer the chat model's plan puts there (`ELI_WHISPER_DEVICE` decides it by hand), else on the processor |
| a new engine or graphics driver | once | each card is asked to run a tiny model and its answers are compared with the processor's (`eli/core/card_check.py`) |

An estimate for a 7B model whose file the system has read lately: 15 to 40 seconds.

---

## 2. What runs side by side

**One model, one lock.** Every generation takes turns at `gguf_inference._LLM_CALL_LOCK`; the engine's `_gguf_lock` (an
`RLock`) also guards its chat calls.

**The user goes first.** A generation marked as background (`set_background_inference`, or
`broker.infer(background=True)`) gets an empty reply while a conversation is live or has just ended; how long it waits
follows the user's own pauses, or `ELI_BG_DEFER_WINDOW` when set. A call for the user raises a flag and background
generation stops at its next token (`ELI_FG_PREEMPT=0` turns that off). Background broker calls are capped at
`ELI_BG_MAX_TOKENS` (256). Work for quiet times is handed over with
`inference_broker.when_idle`. Reflection tries the lock
without waiting and puts itself off when it is taken.

**What that leaves:**
- a model call made off the user's turn without the mark waits like a turn and holds the lock until it is done;
- on a model that runs mostly on the processor a turn takes minutes, and background work waits that long;
- the proactive daemon reads the databases, and the embedder is a model of its own: searching and generating can want the
  same cores or the same card. Ambient vision is off by default; switched on, it looks every
  `ambient_vision_interval` seconds (300) and skips a look while the chat model is writing.

---

## 3. What is let go when room runs out

**Pinned facts** (`cognition/working_memory.py`): at most `MAX_PINS` (20). A pin not used for `MAX_AGE_TURNS` (40) turns
or for three days goes; when the list is full the least important, oldest one goes.

**The model's window:** `kernel/stages/prompt_assembly.py::_build_enhanced_system` cuts the persona at the end of a
paragraph (`context_budget.head_within`), so the cut stays where it is from turn to turn, and
`context_budget.trim_memory_context` cuts memory by whole lines, block by block: the least important block first, and
inside a block the lowest-ranked hits and the oldest turns first. What recall found keeps up to a third of the window.

**The store on disk:** `memories` and `conversation_turns` grow; nothing the user said is deleted by a limit. The daily
upkeep (`Memory.run_upkeep`) merges repeats, lets derived rows fade into `memories_archive` and takes deleted memories
out of the vector files.

---

## 4. When something fails

**Looking a fact up** (`runtime/grounding_escalation.py`): a step that fails passes on to the next (the web, then what is
on this computer, then saying that it could not be checked). These steps only read, so there is nothing to undo.

**Actions:** a failed action is written to the `failures` table with its cause and what it acted on, and the reply says
that it failed. What ELI writes, moves or deletes on the disk is kept first (`runtime/undo.py`), so the last turn, or
all that a goal did, can be put back; a change that cannot be kept is stopped before it happens. The steps of one request
are not one transaction: when the third fails, the first two stand until they are undone.

**ELI itself:** a crash of a model's process is seen at the next start (`previous_session_end`), and what was waiting (a
follow-up, a summary, reactions not read yet) is taken up again.

---

## 5. How ELI is tested

**The code:** **649 pytest files** — routing patterns, contracts, executor gates, memory, kernel,
perception/voice, packaging. About 23 minutes for the full run; run on every change. A test checks what the code
does: none only checks that a module imports or a name exists (`tests/test_00_imports.py` is the one import list),
and none skips because one of ELI's own modules failed to import. About 210 tests read a file's text for a string:
some 85 the installers, release workflow and packaging scripts (no single system can run them all), some 115 ELI's
own source, for engine internals that have no test of their behaviour yet. Every run keeps ELI's state in one sandbox
(`artifacts/_pytest`: data, config, training, the GPU pack log, downloaded plugins, the capability manifest the claims
read, the eval's throwaway copies, the coding tests' workspaces, and a throwaway source tree made the source root,
`ELI_SOURCE_ROOT`, for the code examiner, self-improvement, the autopilot debugger and the test generator, which read
`paths.source_root()` when used). Anything written, made or deleted anywhere in the checkout outside it is named at
the end with the test that did it, a write undone before the end too (seen by an audit hook in the test process;
what a program a test starts leaves is seen by comparing the checkout before and after): a failure on GitHub and with
`ELI_TEST_STRICT_ISOLATION=1`.

**ELI's answers:** `tools/eval/` drives the real pipeline (`tools/eval/README.md`) and checks the action, the grounding, how
the reply was made and its text. It has 105 cases (`tools/eval/cases.yaml`), most of them from faults that were fixed.
`run_eval.py --history` writes pass rate and mean time per model to `artifacts/eval/history/trend.jsonl`;
`tools/eval/benchmarks/` compares models. No release is stopped by a slower answer.

**On GitHub** (`.github/workflows/`):

| Workflow | When | What |
|---|---|---|
| `cross-platform-smoke.yml` | every push to `main` and pull request that changes more than documents, and weekly | a list of test files, the claims suite and the router's cases on Linux, Windows and macOS with several Python versions |
| `full-suite.yml` | every push to `main` | every test, on Linux |
| `test-coverage.yml` | by hand | how much of the code the tests run (`docs/COVERAGE.md`) |
| `installer-smoke.yml` | when an installer file changes, weekly, or by hand | the installers on empty machines |
| `gpu-packs.yml` | when the engine's version or build changes, or by hand | builds and tests the engine for each kind of card |
| `release.yml` | a version tag, or by hand as a rehearsal | builds the apps for Windows, macOS and Linux and starts each one |
| `publish.yml` | by hand | publishes what a finished rehearsal built |

A version is only published when the full suite, the cross-platform tests and the installers passed on that same commit.

---

## 6. Traps already met

- **Standing jobs multiplied.** Nightly jobs were set again at every start and at every end. `schedule_request` keeps one
  entry per kind and request, and `restore_scheduled_tasks` takes duplicates out at the start.
- **Background work loaded a second model.** It waits for `gguf_inference.is_loaded()` and skips its turn instead.
- **Closing ELI crashed after everything was saved.** Python's teardown ran llama.cpp's and FAISS's destructors. ELI saves,
  unloads the model and then ends the process itself (`platform_compat`, `os._exit`).
- **Speech recognition took the model's graphics memory.** It goes on the card only when it fits beside the model
  (`perception.md`).

> See also `architecture.md`, `architecture_ascii.md`, `diagrams.md` and `tools/eval/README.md`.
