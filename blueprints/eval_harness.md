# Blueprint — ELI Eval Harness

Exact structural guide to `tools/eval/`. The harness drives ELI's **real
pipeline** and asserts on its **own telemetry** (action, matched_by,
grounding_confidence, response_mode, latency) plus answer text. 100% local,
offline by default, with no cloud judge and nothing to install beyond ELI itself.

> The commands, the replay, the tasks ELI finishes by itself and the profiler are described in
> `tools/eval/README.md`. This page is about how the harness is built.

---

## 1. Directory tree

```
tools/
├── __init__.py                     # makes `tools` importable
└── eval/
    ├── __init__.py
    ├── eli_driver.py               # THE shared core — only file that calls ELI
    ├── assertions.py               # deterministic checks over a driver result
    ├── cases.yaml                  # the cases: 57 router, 21 engine, 13 executor, 14 tasks
    ├── coding_cases.yaml           # more cases for the coding agent
    ├── run_eval.py                 # pure-Python green/red board (canonical)
    ├── profile_runtime.py          # which lines of ELI run for real turns
    ├── replay.py                   # conversations over several days, and what ELI keeps of them
    ├── memory_bench.py             # does recall find the right memory
    ├── model_swap_smoke.py         # does a newly chosen model answer at all
    ├── benchmarks/                 # models compared, also with public question sets
    ├── README.md                   # quickstart
    └── promptfoo/                  # optional Node UI front-end
        ├── eli_provider.py         # thin adapter → eli_driver
        └── promptfooconfig.yaml
```

Two front-ends (`run_eval.py`, `promptfoo/`) sit over **one** driver
(`eli_driver.py`). Neither front-end knows how to call ELI; only the driver
does. Add a third front-end by importing the driver — never by re-implementing
the call.

---

## 2. The contract everything depends on: the normalised result dict

Both driver entry points return a plain `dict` with this shape. Assertions and
the promptfoo provider read **only** these keys, so the rest of the harness is
insulated from ELI's internal return shapes.

| key             | type            | router | engine | meaning |
|-----------------|-----------------|:------:|:------:|---------|
| `target`        | str             | ✓ | ✓ | `"router"`, `"engine"`, `"executor"`, `"task"` or `"coding_agent"` |
| `action`        | str             | ✓ | ✓ | routed/executed action (e.g. `NEXT_MEDIA`) |
| `matched_by`    | str             | ✓ | ✓ | router rule id (e.g. `parser.media`) |
| `confidence`    | float           | ✓ | ✓ | route / response confidence |
| `args`          | dict            | ✓ | — | router action args |
| `text`          | str             | "" | ✓ | the answer shown to the user |
| `grounding`     | float \| None   | None | ✓ | `trace.grounding_confidence` |
| `response_mode` | str             | "" | ✓ | `meta.response_mode` (e.g. `ungrounded_hedge`) |
| `latency_s`     | float           | ✓ | ✓ | wall-clock for the call |
| `skipped`       | bool (engine)   | — | ✓ | `True` when no model → case SKIPs, not fails |
| `raw`           | original        | ✓ | ✓ | the untouched router dict / process() result |

---

## 3. File-by-file contracts

### `eli_driver.py` — the shared core
The only module that imports ELI internals.

- `route_only(prompt: str, network: Optional[bool]=None) -> dict`
  Calls `eli.execution.router_enhanced.route(prompt)`. **No model required.**
  Fast (ms). Returns the normalised dict with `target="router"`.

- `run_engine(prompt, network=None, reasoning_mode="quick", session_id=None) -> dict`
  Runs the full `CognitiveEngine.process(...)`. **Needs a model loaded.**
  Normalises str / dict / generator returns. On engine-init failure returns
  `{"skipped": True, "reason": "no engine/model"}` so cases SKIP, not crash. It runs only in a throwaway
  copy of ELI's folders (`enter_sandbox`), so no case is kept as something the user said.

- `get_engine()` — lazily builds & caches one headless `CognitiveEngine(
  auto_init_gguf=True)`; returns `None` if it can't init. Model comes from
  `config/settings.json` (swap there to compare models).

- `_network(state)` — context manager that opens or closes the network
  for the call **only**, then puts it back.
  **Non-persisting** — running the eval never flips the user's real offline
  setting. `state=None` leaves it as-is.

### `assertions.py` — deterministic checks
- `check(assertion: dict, result: dict) -> (passed: bool, detail: str)`
  Reads only the normalised result dict. The most used types are below; the whole list is at the top
  of the file. Two ask a model on this computer: `rubric` (ELI's own model marks the answer) and
  `semantic_min` (the embedder says how close the answer is to a reference).

  | type | value | passes when |
  |------|-------|-------------|
  | `contains` / `not_contains` | str | (case-insensitive) substring of `text` |
  | `regex` | pattern | `re.search` on `text` |
  | `action_is` / `action_not` | str \| list | `action` ∈ / ∉ list |
  | `matched_by` | str | substring of `matched_by` |
  | `response_mode` | str \| list | `response_mode` ∈ list |
  | `grounding_min` / `grounding_max` | float | `grounding` ≥ / ≤ value |
  | `hedged` | bool | answer is an honest "won't guess" hedge |
  | `max_latency_s` | float | `latency_s` ≤ value |

### `cases.yaml` — the test data
List of case dicts:
```yaml
- id: next_track_real          # unique
  target: router               # router (fast, model-free) | engine (needs model)
  prompt: "next track"
  network: on                  # optional: on|off — forced for this case only
  mode: quick                  # optional engine reasoning mode (default quick)
  assert:
    - {type: action_is, value: [NEXT_MEDIA, MEDIA_CONTROL]}
```

### `run_eval.py` — the board
CLI over the driver. Flags:
- `--target router|executor|engine|coding_agent|all|task|replay|learning` (default `router`)
- `--seed <n>` (task, learning: the seed of the tasks' names and figures; a new one when not given)
- `--rounds <n>` (task: the tasks again this many times in the same copy of ELI, the seed one higher each round;
  learning: at least two)
- `--history` (keep the run in `<data>/eval/history/` and one line of `trend.jsonl`)
- `--cases <path>` (default `cases.yaml` next to the script)
- `--filter <substr>` (match on case `id`)
- `--json <path>` (machine-readable records)

Prints `PASS`/`FAIL`/`SKIP` per case + failing-assertion detail + a summary
line. **Exit code is non-zero if any case fails** → drop into CI / pre-push.

### `promptfoo/eli_provider.py` — optional Node front-end
`call_api(prompt, options, context) -> {"output": text, "metadata": {action,
matched_by, grounding, response_mode, latency_s, skipped}}`. Thin adapter that
calls `eli_driver.run_engine`. Network/mode via test `vars`.

### `promptfoo/promptfooconfig.yaml`
Declares the provider + sample tests. Deterministic text asserts work out of
the box; routing/grounding asserts read `metadata`. **Keep any `llm-rubric`
judge pointed at a LOCAL model — never a cloud API.**

---

## 4. Data flow

```
                          cases.yaml
                              │  (id, target, prompt, network, assert[])
                              ▼
   ┌─────────────────── run_eval.py ──────────────────┐
   │  for each case:                                   │
   │     target == router ─► eli_driver.route_only ─┐  │
   │     target == engine ─► eli_driver.run_engine ─┤  │
   │                                                ▼  │
   │                            normalised result dict │
   │                                                │  │
   │     for each assertion ─► assertions.check(a, r)  │
   │                                                ▼  │
   │              PASS / FAIL / SKIP  + summary  + exit code
   └───────────────────────────────────────────────────┘

   promptfoo eval ─► eli_provider.call_api ─► eli_driver.run_engine ─► same dict
```

`route_only` and `run_engine` are the only doors into ELI. Everything upstream
(cases, assertions, boards, promptfoo) is plumbing over the normalised dict.

---

## 5. How to extend

**Add a case** — append to `cases.yaml`. Rule of thumb: *every bug a log
reveals becomes a case.* Pick `target: router` if it's a routing decision
(fast, no model); `target: engine` if it needs an answer / grounding / latency.

**Add an assertion type** — add a branch in `assertions.py::check` returning
`(bool, detail)`. It automatically reads the normalised dict, so no driver
change is needed.

**Surface a new ELI signal** — add the key in `eli_driver` (both `route_only`
and/or `run_engine` return dicts), then assert on it. Example: to assert on
`agents_used`, read it from `raw` in the driver and expose it as a top-level key.

**Compare two models** — set model A in `config/settings.json`, run
`--target all --json a.json`; swap to model B, `--json b.json`, and compare
correctness, `grounding`, `hedged` and `latency_s`.

---

## 6. Run commands

```bash
cd ~/Desktop/ELI_v3.0 && source .venv/bin/activate

python tools/eval/run_eval.py                      # router board, a few seconds, no model
python tools/eval/run_eval.py --target all         # + engine cases (needs a model)
python tools/eval/run_eval.py --filter media       # subset by id
python tools/eval/run_eval.py --target all --json out.json
python tools/eval/run_eval.py --target task --seed 7          # tasks ELI finishes by itself (needs a model)
python tools/eval/run_eval.py --target learning --rounds 3   # what ELI learns, shown and held back (needs a model)
python tools/eval/run_eval.py || echo "EVAL FAILED"   # pre-push guard

# optional Node UI:
cd tools/eval/promptfoo && npx promptfoo@latest eval && npx promptfoo@latest view
```

Sanity: the bare `run_eval.py` runs every router case and should print no failure.

**The learning comparison** (`--target learning`): two fresh copies of ELI take the same rounds of tasks, one after
the other, and differ only in `ELI_LESSONS` (what they learn is shown where it applies, or held back while still
learned and judged). Nothing is learned before the first round, so `compare_arms` compares the rounds after it with
`epistemics.compare`, overall and per faculty: what was learned helped, made it worse (exit 1), is no worse, or too
few tasks were settled to say.
Import error ⇒ not at repo root or venv not active.

---

## 7. Design invariants (don't break these)

1. **One driver.** Only `eli_driver.py` imports ELI internals. Front-ends go
   through it.
2. **Normalised dict is the contract.** Assertions/providers never touch ELI's
   raw return shapes except via `raw`.
3. **Network state is per-call and non-persisting.** Never write
   `network_enabled` to settings from the harness.
4. **No cloud judge.** Deterministic assertions first; any check a model grades uses
   a model on this computer. Offline by default.
5. **Engine cases degrade to SKIP**, never crash, when no model is present —
   so the router board always runs in CI.
6. **Cases are data.** New coverage = new YAML, not new code (unless it's a new
   assertion type or signal).
```
