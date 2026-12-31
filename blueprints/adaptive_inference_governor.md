# How ELI fits its work to the computer and the model

One program runs on a laptop without a graphics card and on a tower with several, with a model of 1B or of 100B parameters.
What it does on each comes from what is measured there, not from a list of machines or model names.

## What is read, and what follows from it

| Read | Where | What follows |
|---|---|---|
| The model's own file: template, architecture, context it was trained on, parameters, experts | `cognition/model_identity.py`, `core/startup_hardware_optimizer.py`, `core/gguf_sizes.py` | the format it is spoken to in, whether it can think first, the most context it may have, its size |
| Free graphics memory and memory, on every card | `core/hardware_profile.py`, `core/load_plan.py` | layers, context and batch; what the load itself takes is measured on the card and remembered |
| Whether a card gives the processor's answers | `core/card_check.py` | cards that do not are left out |
| The model's size | `core/model_tier.py` | the amounts of evidence and the length of a mode's stages (`tier_scale`). A model of 4B or less keeps the amounts of the next size up: halving them was measured and did not help. The user can choose the size under Settings ▸ Reasoning |
| The context that loaded | `core/mode_budgets.py`, `cognition/reasoning_modes.py` | the longest a reply may be (half of it), each call's length from its own prompt, how many answers a mode compares |
| How fast it writes | `model_tier.record_speed`, `speed_passes` | how many answers a mode compares: one at or under `ELI_SLOW_TPS` (5 tokens a second), all at or over `ELI_FAST_TPS` (15). The length of an answer never changes for it |

The user's own numbers go before ELI's in all of these.

## Thinking first

A model whose template has a thinking step uses it only while the **Think** button is on (`ELI_MODEL_THINK`); it starts off, and no
mode changes it. Calls that must come back in a form never think: routing, plans, the coding agent's code and tests, scripts and
folder summaries (`force_no_think()`). A reply that comes back empty because the model never stopped thinking is asked for once
more without it.

## Mixture-of-experts models on a small card

`eli/core/moe_offload.py`. A mixture-of-experts model uses a few experts per token, and the experts are
most of the file. Splitting such a model by layers puts mostly idle experts on the GPU. With the offload
on, every layer's attention and shared weights go to the GPU and the expert tensors stay in system
memory (llama.cpp's tensor buffer override, applied to the model parameters while the model is built,
because llama-cpp-python does not expose it).

- Measured on an RTX 2060 SUPER (8 GB), Qwen3.6-35B-A3B Q4_K_M, 1,500-token prompt: 8 GPU layers gave
  71 tok/s prompt and 8.3 tok/s generation; all layers with experts in RAM gave 125 tok/s and 21.8 tok/s.
  Load time fell from 63 s to 5 s. Through `load_model` the same model went from 10.7 to 20.8 tok/s.
- When: the model is MoE (`is_moe` in the model's own facts), it would not fit in free VRAM, and available RAM
  covers about three quarters of the expert weights. Otherwise the ordinary layer split is used.
- Switch: "Experts kept in memory" under Advanced in the start-up window, the setting `moe_expert_offload` or env `ELI_MOE_EXPERT_OFFLOAD` = `auto` (default: every layer on the GPU, the experts of only as many layers in RAM as the GPU's free memory requires), `all` (every layer's experts in RAM: frees GPU memory for context, replies are slower), `off`. A saved `on`, the window's old name for `all` offered as "all layers on the GPU ... usually much faster", is read and migrated as `auto`.
  `ELI_MOE_EXPERT_FRACTION` adjusts the assumed expert share of the file (default 0.90).
- The live runtime snapshot carries `moe_expert_offload`.

## One loader

The start-up window, Settings ▸ Models, the model list beside the chat and the server all load through
`gguf_inference.load_model`, planned once by `eli/core/load_plan.py`; the window's class
(`LocalModelManager` in `eli/gui/main_window/models.py`) hands it a request and builds no model of its own. What
the start-up window shows is that same plan for the choices on its page, in plain words
(`eli/core/load_plan_words.py`), so the figure shown is the one that loads, experts kept in memory included.
