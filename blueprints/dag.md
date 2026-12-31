# The task graph

`eli/core/dag.py` holds one small engine for work whose parts depend on each other. It sorts the
parts so that each comes after what it needs, runs side by side what can run side by side, hands each
part the results it depends on, and reports what became of every part. It calls no model and touches
no file itself: the parts do.

## The engine

| Name | What it does |
|---|---|
| `build_dag({part: [needs]})` | the graph; a need outside the given parts is left out, so one map of needs serves any selection |
| `topological_order()` | an order in which every part comes after its needs; the same input gives the same order; a circle raises `DAGCycleError` |
| `topological_layers()` | the parts in layers: everything in one layer can run at once |
| `Task(id, run, depends_on, timeout, critical)` | one part to run |
| `Orchestrator(max_workers).run(tasks)`, `run_graph(tasks)` | runs them layer by layer and returns a `RunReport`; `max_workers=1` runs one at a time |

A part whose need failed is skipped, with the reason. A failed part that is not `critical` does not
fail the run. A time limit is given per part: the report says `timeout` for one that passed it,
though Python cannot stop a thread, so the layer still waits for it to return. The report has each part's state, time and error, the
layers, and what failed or was skipped.

## What runs on it

- **The agents** (`eli/cognition/agent_bus.py`). `_AGENT_DEPENDENCIES` says which agent needs
  another: `knowledge_graph` needs `memory`, and `critic` needs `memory`, `system`,
  `knowledge_graph` and `file_code`. The rest run at once in the first layer. An agent gets what the
  ones it needs found (`intent["_upstream"]`). The critic compares those findings and lowers the
  confidence when they disagree; with fewer than two of them it says nothing. If the engine fails,
  the bus runs the layers itself, and after that all agents at once.
- **Gathering evidence** (`eli/runtime/evidence_planner.py`). Each channel (code, web, memory,
  runtime) is a part of its own, so one that fails gives no evidence and holds up no other.
- **The coding agent** (`eli/coding/plan_graph.py`). A task that falls into separate pieces becomes a
  graph; each piece is written with the code it depends on in view, and the whole is put together
  and tested. A task in one piece skips this (`coding_agent.md`).
- **Self-repair** (`SelfImprovementEngine.propose_via_agent`). Each recent failure that points into
  ELI's own code is a part, run one after another. It only proposes.
- **Test and review** (`eli/runtime/test_review.py::propose_fixes`). The modules of failing tests are
  examined side by side.

Several commands in one message do not use this engine: `eli/execution/command_dependency_graph.py`
reads which command points back at the one before it ("open the report and print it"), and a command
is held back only when the one it needs failed.

Model calls wait for each other whatever the graph says, since one model answers one call at a time.
That is why a report's sections are written in turn.

## Seeing it

"show your agent dag" (`ORCHESTRATION_STATUS`) says the layers, what depends on what, and how the
last run went. In the window: **Audit ▸ How the last answer was made**.

## Settings

| Setting | Default | Off means |
|---|---|---|
| `ELI_AGENT_ORCHESTRATOR` | on | the bus runs the layers itself |
| `ELI_AGENT_DAG` | on | all agents run at once, none sees another's findings |
| `ELI_CODING_DAG` | on | a coding task is never split into pieces |
| `ELI_PROJECT_DAG` | on | a new project is written in one go by the model |

Tests: `tests/test_dag.py`, `tests/test_dag_orchestrator.py`, `tests/test_multi_command_dependencies.py`.
