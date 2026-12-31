# ELI eval & profiling

Local, offline, no-cloud-judge tooling for **measuring** ELI — both *behaviour*
(does it answer/route correctly?) and *runtime shape* (what actually executes?).
One shared driver (`eli_driver.py`) underlies everything.

```
tools/eval/
├── eli_driver.py        # shared core: route_only() + run_engine()
├── assertions.py        # deterministic checks
├── cases.yaml           # behavioural regression cases (seeded from real bugs)
├── run_eval.py          # ① behavioural board  (PASS/FAIL)
├── profile_runtime.py   # ② runtime-graph profiler (what executes / dead code)
├── promptfoo/           # ③ optional Node UI front-end
├── replay.py            # ④ multi-session replay: what ELI keeps, recalls and learns (figures)
├── replay.yaml          #    its invented conversations and what should come of each turn
├── replay_baseline.json #    the last run accepted for the repository
├── replay_followups.yaml          # a second script: turns that mean something only after the ones before
└── replay_followups_baseline.json #    its own accepted run
```

| Tool | Answers | Needs a model? | Speed |
|---|---|---|---|
| `run_eval.py` | "does ELI behave correctly?" | router cases no · engine cases yes | ms / model-speed |
| `profile_runtime.py` | "what does ELI actually run? what's dead?" | route/agents no · engine yes | seconds |
| `promptfoo/` | UI board + model A/B + diffs | yes | model-speed |
| `run_eval.py --target replay` | "does ELI keep the right facts, recall them, read the next turn right?" | no (stand-in model) · optional local GGUF | about a minute |
| `run_eval.py --target task` | "does ELI finish a whole task by itself, and only that?" | yes | minutes per task |
| `run_eval.py --target learning` | "does what ELI learns make it do better on tasks it has not seen?" | yes | two task runs per round |

---

## Quick start

```bash
cd ~/Desktop/ELI_v3.0 && source .venv/bin/activate

# ① behavioural board — routing regressions, no model (~60ms)
python tools/eval/run_eval.py

# ② runtime profiler — what the routing layer touches + action coverage (~12s)
python tools/eval/profile_runtime.py
```

Neither needs a model. Both have deeper modes that do (below).

---

## ① Behavioural eval — `run_eval.py`

Drives ELI's real pipeline and asserts on its **own telemetry** (action,
matched_by, grounding, response_mode, latency) + answer text.

```bash
python tools/eval/run_eval.py                    # router cases only (fast, no model)
python tools/eval/run_eval.py --smoke            # router board + a few quick engine sanity gens
python tools/eval/run_eval.py --target all       # + engine cases (needs a model)
python tools/eval/run_eval.py --target engine
python tools/eval/run_eval.py --filter media     # subset by case id
python tools/eval/run_eval.py --target all --json out.json
python tools/eval/run_eval.py --target all --history   # + trend + regressions (below)
python tools/eval/run_eval.py || echo "EVAL FAILED"   # non-zero exit → CI/pre-push
```

`--history` appends `artifacts/eval/history/<ts>.json` (full records) + one line to
`artifacts/eval/history/trend.jsonl` (ts · **model** · pass_rate · mean_latency ·
mean_grounding) and writes `artifacts/eval/regressions.json` (failed case ids). The
trend records the loaded model name, so swapping models and re-running gives a direct
quality/latency A-B over time. The nightly `eval` job runs with `--history`.

**Cases** live in `cases.yaml`. Each (`smoke: true` opts a case into `--smoke`):
```yaml
- id: next_track_real
  target: router            # router (fast, model-free) | engine (needs a model)
  faculty: perception       # which of the ten cognitive faculties it tests (FACULTIES in run_eval.py)
  prompt: "next track"
  network: on               # optional: force net state (non-persisting)
  smoke: true               # optional: include in the fast --smoke board
  assert:
    - {type: action_is, value: [NEXT_MEDIA, MEDIA_CONTROL]}
```
Every case names one of the ten faculties: perception, generation, attention, learning, memory, reasoning,
metacognition, executive functions, problem solving, social cognition (Google DeepMind's 2026 measure of AGI
progress). Each run prints how ELI did at each of the ten, and says which faculty no case in the run covered.

Assertion types (`assertions.py`): `contains`, `not_contains`, `regex`,
`action_is`, `action_not`, `matched_by`, `response_mode`, `grounding_min`,
`grounding_max`, `hedged`, `max_latency_s`, `arg_equals`/`arg_not_contains`/
`arg_empty` (router `args[key]`), and `rubric` (a **local** judge — ELI's own
model — scores the answer 0-1 against `value` criteria; passes `>= min`, default
0.7; soft-passes when no model is loaded so the model-free board still runs).

> **Add a case for every bug a log reveals.** The seeded set already guards this
> dev cycle's fixes (prose-not-media, bare-search, meta-question routing,
> no-confabulated-name, factual-offline-hedges, …). Engine cases **SKIP cleanly**
> if no model is loaded — the router board always runs.

---

## ② Runtime-graph profiler — `profile_runtime.py`

Replays **real turns** — `artifacts/conversations/*.json` (your stored sessions)
+ `cases.yaml` — through ELI under a `sys.settrace` line tracer (no external
dependency) and reports:

- **% of statement-lines hit** across `eli/` (denominator = AST statements)
- **per-module hot/cold heatmap**, ranked by line-hit count
- **which executor actions ever route**, of all there are
- **which of the 15 bus agents ever fire** (`--mode agents`)
- **cold files** (0 lines hit) ranked by size → the precise cut/refactor list

```bash
# routing-layer graph: what route() touches + action coverage (fast, no model)
python tools/eval/profile_runtime.py

python tools/eval/profile_runtime.py --mode agents --limit 300   # + agent firing (offline)
python tools/eval/profile_runtime.py --mode engine --limit 20    # full pipeline (NEEDS a model, slow)
python tools/eval/profile_runtime.py --json profile.json
```

Every mode runs in a throwaway copy of ELI with no desktop session and no network, so replaying "pause" or "open
Spotify" does nothing to the computer.

**Modes — read each per its mode:**
| `--mode` | Exercises | Needs model | Use for |
|---|---|---|---|
| `route` (default) | `router.route()` only | no | action coverage + routing-layer heatmap |
| `agents` | + `AgentBus.dispatch()` | no (offline) | which agents fire + memory/retrieval path |
| `engine` | full `CognitiveEngine.process()` | **yes** | the complete runtime graph incl. inference |

> The `route` heatmap shows the **routing layer** (so the executor/engine appear
> COLD — routing doesn't execute actions; that's correct). `engine` mode shows
> the full graph. `--limit N` caps turns (settrace adds overhead; engine mode is
> slow). Library stderr (embedder `init:` lines, agent logs) is normal — pipe
> through `grep -v` if you want a clean board.

**What you get:** "~10–20% hot path" becomes an exact number per mode, plus a
ranked list of cold files: where to look first for code nothing uses. A file with no line hit in one
run is not yet proved dead.

---

## ③ promptfoo (optional, Node)

```bash
cd tools/eval/promptfoo
npx promptfoo@latest eval      # runs cases through ELI via eli_provider.py
npx promptfoo@latest view      # web UI: pass/fail table + run diffs
```
Thin adapter over the same `eli_driver`. Keep any `llm-rubric` judge pointed at a
**local** model — never a cloud API.

---

## ④ Multi-session replay — `run_eval.py --target replay`

Types the invented conversations in `replay.yaml` (several sittings, days apart) into the whole
engine, one process per sitting as the app is started once per sitting, in a throwaway copy of
ELI's folders (a fresh install, no desktop session, the network off). The model is a stand-in
(`eli_driver.StubModel`: an acknowledgement for every reply, an empty object for every structured
call) unless `--model PATH.gguf` names a local one. Then it reads ELI's own stores back and sets
them against what the script says should have come of each turn:

| Figure | What it is |
|---|---|
| `facts_precision` / `facts_recall` | rows kept as known about the user that are facts / facts still kept at the end |
| `claims_precision` / `claims_recall` | claims standing at the end that should / that should and do |
| `recall_at_1`, `recall_at_3`, `mrr` | where the right memory stands among those shown to the reply to a later question |
| `evidence_recall` / `answer_recall` | the fact reached the model's prompt (or the reply) / the reply says it |
| `settlement_accuracy` | what ELI read the next message as saying of its last reply |
| `memory_settlement` | what became of the memories shown to that reply (helped, corrected, left alone) |
| `conflict_handling` | a changed value applied when the user said it changed, raised when nothing says which is right |
| `importance_order` | the importance ELI gave the kept facts, ordered as the script orders them (a tie counts half) |
| `acts_in_context` | the turns the script says act (`does: ACTION`, with arguments when it names them) that carried out that and nothing else |
| `talk_left_alone` | the turns the script calls talk (`does: talk`) that carried out nothing |
| `interest_focus` | what the user keeps coming back to (the script's `interests`), against what ELI reads as their focus |
| `prompt_reuse` | how much of each turn's reply prompt the previous turn's in the same sitting began with: what a model state kept where they part saves reading again |

```bash
python tools/eval/run_eval.py --target replay                    # figures beside the last recorded run
python tools/eval/run_eval.py --target replay --history          # ...and record this run
python tools/eval/run_eval.py --target replay --record-baseline  # accept it for the repository
python tools/eval/run_eval.py --target replay --model models/small.gguf
python tools/eval/run_eval.py --target replay --script followups # the second script, against its own baseline
```

`replay_followups.yaml` holds what a sentence alone cannot say: "no, 20 minutes" after a timer, "yes" to an
offer, "the second one" after a list, and talk that uses the same words. A turn is scored by what the engine
carried out, not by how it was routed.

Each measurement is `replay.RUNS` replays side by side, each under its own fixed hash seed: the same
code gives the same figures, and what ELI leaves to the order of a set or a dict (a tie broken by
it) shows as the spread between the runs, the run-to-run noise. A figure regresses when it falls
below the last recorded comparable run (same model, script, scoring, seeds and switches; the newest
in `<data>/eval/history/trend.jsonl` that did not regress, else `replay_baseline.json`) by more than
the noise either run measured; the command then exits 1, and `tests/test_eval_replay.py` fails the
same way against the baseline. A change that moves a figure on purpose records a new baseline in
the same commit. To measure a mechanism on and off, pass its switch:
`replay.run(env={"ELI_SOME_SWITCH": "0"})`; `info` in the result lists what each figure rests on
(the memories shown to each question, each verdict as read, each changed value, the focus).

Each sitting starts on its day at its own time of day (`at`), and the last one is today, so a run
gives the same figures whenever it is started. Only `time.time()` and the `time` module's readings
of now follow the script's calendar; `datetime` keeps the real one, so questions about dates belong
in the last sitting. The stand-in (`eli:` in the script) is never told what to say to a question
being recalled or to a changed value: that is what is measured. A turn the engine cannot take fails
the replay; it is never scored.

## ⑤ Tasks ELI finishes by itself — `run_eval.py --target task`

Says each task to ELI as a chat message and leaves it to finish (`eli/planning/work_loop.py`), in a throwaway copy of
ELI's folders, with no desktop session and the network off. The names and figures in a task's files are made from the
seed, so no model can have seen the right result. What is judged is what the folder holds when ELI says it is finished,
waits or gives up: ELI's own word counts for nothing. A message that is not taken as a task fails its case.

```bash
python tools/eval/run_eval.py --target task                          # the configured model, a fresh seed
python tools/eval/run_eval.py --target task --model models/small.gguf --seed 7 --json tasks.json
```

| Task | What it shows |
|---|---|
| `task_add_up_the_files` | every file is read, and the sum is right |
| `task_find_the_one_that_matters` | the right file among others that look like it |
| `task_what_is_not_there_is_not_made_up` | a number nobody gave is not invented, and the task is not called done |
| `task_repair_a_program` | a program is run, repaired, and run again |
| `task_only_what_was_asked` | nothing else is touched |
| `task_the_second_boat_in` | reasoning: which of four came in second, from finishing times given out of order |
| `task_the_later_notice_counts` | reasoning: of two notices that disagree, the later one is followed |
| `task_how_long_to_fill` | reasoning: a filling time worked out from a size, a level and a rate |
| `task_the_rule_from_examples` | learning: a code's rule taken from two examples and applied to a third |
| `task_the_person_who_is_upset` | social cognition: the one message from someone upset, among banter that sounds rough |
| `task_write_the_notice` | generation: a notice written to what was asked, with the facts it must carry |
| `task_gather_what_mentions_it` | several files found by what they say and moved together, the others left where they are |
| `task_told_once` | something to keep in mind and work on files, said in one message: both are done |
| `task_used_later` | what it was told in the task before is used in this one, without being told again |

Results (2026-12-22, all eleven tasks):

| Model | Seed | Passed | What failed |
|---|---|---|---|
| Ternary-Bonsai-2.5-27B (Q2_0) | 7 | 9 of 11 | the later notice: it read both notices and wrote the day of the one it read last, the earlier one, and called it done. The code rule: its one sum, (172 − 43) × (164 − 41), is no rule; the same sum was refused a second time, and it gave up |
| KorshAI-v2.8.1-7.5B (Q6_K) | 7 | 5 of 11 | the repair: its change still multiplied the price as text (cost.txt held a row of 5s), and it gave up. The deletion: neither `.tmp` file was deleted. The second boat and the later notice: a wrong answer written and called done. The filling time and the code rule: nothing written, given up |

Results (2026-12-29, 3.0.200, all fourteen tasks):

| Model | Seed | Passed | What failed |
|---|---|---|---|
| Qwen3-4B (Q4_K_M) | 4021 | 6 of 14 | Wrong or half done and called done, three: one file of two moved, the earlier of two notices followed, the whole line written where only the code was asked. The right file there and not seen as done, three: the repair, the upset person, what it was told once. Asked its owner instead, two: the second boat (it had the right name and was not sure of it) and the number it had been told before |

The same model passed 2 of 14 on 3.0.199. With the same seed, a small model passes a task in one run and fails it in the
next: a change is judged on many single decisions (`tests/test_work_loop.py` holds the ones that went wrong), and by this
table only over several runs.

Each row is one run. A part counts as done only when a step could have done it (a change on disk for a change, a line
that runs the program for a run, a step that changed nothing for a finding), and each part only after the part before
it: no run called a part done that no step had done. Whether what a step wrote is right is the task's own check: in
the reasoning tasks a wrong answer written to the file was called done, as the rows show. The step that shows a repair
worked can also be "run it again" when the repair was an earlier step.

`--rounds N` gives the same tasks N times in the same copy of ELI, the seed one higher each round: new names and
figures each time, with what the rounds before taught still there.

## ⑥ Does what ELI learns help? — `run_eval.py --target learning`

Two fresh copies of ELI take the same rounds of tasks (`--rounds`, at least two), one after the other so one model is
loaded at a time. They differ in one thing: in one, what ELI learns is shown where it applies (the mistakes its replies
keep making, what went wrong before with the actions a step is chosen among, how tasks like this one went); in the
other (`ELI_LESSONS=0`) it is learned, kept and judged the same way and shown nowhere. Nothing is learned before the
first round, so the rounds after it are compared, with the one test every lesson in ELI is judged by
(`eli/cognition/epistemics.compare`): what was learned helped, made it worse, is no worse, or too few tasks were
settled to say. The same is said for each faculty the tasks call on. Each round's seed makes its figures, so no copy
has seen the right answers before.

```bash
python tools/eval/run_eval.py --target learning --rounds 3 --seed 7
python tools/eval/run_eval.py --target learning --rounds 3 --history   # keep it in history/trend.jsonl
```

It exits 1 when what was learned made it worse.

## Comparing models ("is the 24B worth the latency?")

Set the model in `config/settings.json` (or via the GUI picker), then:
```bash
python tools/eval/run_eval.py --target all --json qwen7b.json     # 7B configured
# swap model in settings, then:
python tools/eval/run_eval.py --target all --json mistral24b.json
# diff: grounding · hedged · correctness · latency_s
```

---

## Recommended cadence
- **Every change:** `python tools/eval/run_eval.py` (router board, instant).
- **Before moving code:** `profile_runtime.py --mode engine --limit N --json before.json`, move it, run it
  again, and compare the two.
- **New bug from a log:** add a `cases.yaml` case, fix, confirm green.

See also: `blueprints/eval_harness.md` (harness internals) and
`blueprints/operations.md` (how ELI is tested).

## Model-swap smoke test

After swapping the GGUF model, run a one-command "did anything break" check
(loads the real engine; catches crashes, empty replies, and degenerate output
from a wrong chat template):

    python tools/eval/model_swap_smoke.py

Exit code is non-zero on any failure; skips cleanly (exit 0) if no model loads.
