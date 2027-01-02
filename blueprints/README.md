# ELI Blueprints

How ELI v3 is built, part by part. Each document below describes the code as it is now and says what is weak as well
as what is strong. What was written at one date and kept for the history (sessions, plans, audits, comparisons) is in
[`records/`](records/README.md); its figures are those of its date.

> `eli/` holds **215,973 lines across 684 Python files**. ELI has **248** capabilities: **217** can be asked for in
> words, **247** are in the executor's supported list. For the packages and their sizes see
> **[docs/ARCHITECTURE_MAP.md](../docs/ARCHITECTURE_MAP.md)**.

## Start here

- **[what_eli_is.md](what_eli_is.md)**: what ELI is and what it is for.
- **[what_eli_can_do.md](what_eli_can_do.md)**: what can be asked of it, screen by screen.
- **[ELI_USER_MANUAL.md](ELI_USER_MANUAL.md)**: the user's manual, desktop and web.
- **[project_overview.md](project_overview.md)**: the engineering view, with the weak points and their numbers.

## Capabilities

- **[capability_catalogue.md](capability_catalogue.md)**: every action and every module, and what each does.
- **[capabilities_and_actions.md](capabilities_and_actions.md)**: the same actions with the sentences that start them
  (written by `python -m eli.tools.registry.capabilities_doc`).
- **[EXTENDING_ELI.md](EXTENDING_ELI.md)**: adding a capability, a plugin or an edition of your own.

## How it works

- **[architecture.md](architecture.md)** (words), **[architecture_ascii.md](architecture_ascii.md)** and
  **[diagrams.md](diagrams.md)** (drawings): the layers and how a message goes through them.
- **[tool_calling_and_computer_use.md](tool_calling_and_computer_use.md)**: how a sentence becomes an action.
- **[orchestration_and_agents.md](orchestration_and_agents.md)**, **[agent_algorithms.md](agent_algorithms.md)**: the
  orchestrator and the 15 agents it asks.
- **[dag.md](dag.md)**: the task graph the agents and the coding engine run on.
- **[memory.md](memory.md)**: what is kept, how it is found again, and what fades.
- **[grounding_and_evidence.md](grounding_and_evidence.md)**: what keeps an answer to what is known.
- **[epistemic_dynamics.md](epistemic_dynamics.md)**: how sure ELI is, and how that is checked and learned.
- **[mathematics_of_cognition.md](mathematics_of_cognition.md)**: the equations behind memory, belief, awareness, mood, learning and reflection, and where it is in the code.
- **[learning.md](learning.md)**, **[lora_pipeline.md](lora_pipeline.md)**: what ELI learns by itself, and training an
  adapter.
- **[inference_and_hardware.md](inference_and_hardware.md)**,
  **[adaptive_inference_governor.md](adaptive_inference_governor.md)**,
  **[model_runtime_policy.md](../docs/model_runtime_policy.md)**: running a model on the computer there is.
- **[perception.md](perception.md)**, **[voice_cloning_pipeline.md](voice_cloning_pipeline.md)**: hearing, speaking,
  seeing, and controlling programs.
- **[runtime_planning_world.md](runtime_planning_world.md)**: ELI's own work, goals, plugins and its world.
- **[background_tasks.md](background_tasks.md)**: long work and scheduled work.
- **[coding_agent.md](coding_agent.md)**, **[coding_agent_test_prompts.md](coding_agent_test_prompts.md)**,
  **[code_mode_execution_layer.md](code_mode_execution_layer.md)**: writing and repairing code.
- **[gui.md](gui.md)**: the window.
- **[mcp.md](mcp.md)**: tools from other programs, and ELI as a tool for them.
- **[security.md](security.md)**: what is refused, what is asked first, and what the guards cannot see.

## Installing and running

- **[installation.md](installation.md)**, **[full_setup_guide.md](full_setup_guide.md)**,
  **[commands_and_installers.md](commands_and_installers.md)**: every way to install, and every script.
- **[ollama_startup_guide.md](ollama_startup_guide.md)**: Ollama, which is optional.
- **[operations.md](operations.md)**: starting, stopping, what runs side by side, and how ELI is tested.
- **[running_eli_at_scale.md](running_eli_at_scale.md)**: one ELI for several people.
- **[common_errors_and_fixes.md](common_errors_and_fixes.md)**: when something goes wrong: what you see, why, and what to do.
- **[eval_harness.md](eval_harness.md)**: measuring ELI's answers and actions.

## Your own models

- **[finetuning_guide.md](finetuning_guide.md)**.

## What is weak

1. **Large files.** `kernel/engine.py` (5,227 lines, with 8,025 more in the `kernel/stages/` mixins),
   `memory/memory.py` (4,610) and `executor_enhanced.py` (4,256) are the largest.
2. **Swallowed errors.** 3,763 handlers catch `Exception`, 2 are bare, and 175 are a lone `pass`; a test holds the
   silent ones under a ceiling (`tests/claims/test_no_silent_swallow.py`).
3. **Neighbours in `runtime/`.** Several modules there shape or word a result, and whether a result is shown as it is
   or worded by the model is decided in the engine and again in the window.
