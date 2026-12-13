# ELI Inference & Hardware Boot

> GGUF path is canonical (optional Ollama backend still
> exists as a secondary path). VRAM fit reads llama.cpp's layer slots from the GGUF
> header (model-agnostic): `{arch}.block_count`, plus a slot for each further pass of a
> model that runs blocks again (`{arch}.loop.*`, `gguf_sizes.layer_slots`), with a size
> heuristic fallback only when metadata is unreadable. Token budgets scale by reasoning mode via `reasoning_modes.py`.
> Ported from v2.4.39–v2.4.45: `get_live_gpu_telemetry()` consolidation (see
> "Hardware profiling" below), real per-model VRAM lookup instead of a flat
> guess on live-probe failure, an uncapped unified-memory (Apple Silicon /
> AMD APU) budget, sanitized subprocess env before shelling out to
> `nvidia-smi`/`rocm-smi`/`lspci`, and a stale `llm.n_ctx()` read fixed so it
> can no longer oversize a prompt past the context the model enforces.

How ELI loads a model, talks to it, and adapts to whatever machine it's on. The
inference path is model-agnostic (see memory `eli-model-agnostic`); the boot path
is hardware-adaptive. Files in `eli/cognition/` and `eli/core/`.

## Inference (`cognition/gguf_inference.py`, 3.0k LOC + `inference_broker.py`)

- **Model resolution (`get_model_path`)**: `ELI_GGUF_MODEL_PATH` env →
  `model_path`/`custom_model_path`/`bundled_model_path`/`gguf_model_path` settings
  keys. No baked model; empty default.
- **`load_model(force_reload)`**: resolves `n_ctx` (env → settings →
  `config.get_gguf_n_ctx()`) and `n_gpu_layers` similarly. With the `vision_coresident`
  setting on, the small vision model is loaded first (`vision.load_resident_fast_model`) so
  the load plan sees the memory it takes.
- **Graceful GPU-layer fallback**: if context allocation fails at the requested
  layer count, it retries with fewer layers / without flash-attention rather than
  crashing — keeps the model + n_ctx and degrades GPU offload instead.
- **Each model is prompted in its own format** (`cognition/chat_template.py`): the Jinja template in
  the GGUF file is rendered, and the family formats (`_format_chat`) are kept only for a file with no
  template that renders. Rendering around sentinel text finds the template's reasoning markers and end
  of turn, and its thinking control: `enable_thinking` where it reads it, else an effort level
  (`reasoning_effort`: Inkling 2 takes 0 to 0.99 and thinks at 0.9 unless told; gpt-oss prints low,
  medium or high), set to its least when a call should not reason. With thinking off the prompt also
  opens the answer where the template writes it apart from the reasoning (Inkling
  `<|message_model|><|content_text|>`, gpt-oss `<|channel|>final<|message|>`). Reasoning markers made of
  control tokens, which a reply read plainly leaves out, are kept in the reply text
  (`gguf_inference._show_control_tokens`) so the reasoning is taken out by its markers; an end of turn
  that also closes the reasoning (Inkling's `<|end_message|>`) is no stop marker.
- **Serialization**: all calls hold `_LLM_CALL_LOCK` (a native RLock from
  `runtime/native_locks`) — llama_cpp is not safe under concurrent calls; this is
  also what vision hot-swap and the ambient daemon coordinate on.
- **The model's state is kept where prompts begin alike**: before a call, `_resume_from_saved_state`
  gives back the longest saved state the prompt begins with, and keeps the state at the points the
  next prompts are likely to begin with too (llama.cpp's per-sequence state calls: the model's
  memory only, no logits). One is the end of the prompt's fixed part: `_format_prompt` notes where
  the part that does not depend on the message ends (the system prompt, or the intent resolver's
  action list and examples), which the next pass of a turn reads again. The other is where the
  prompt stops matching one of the last few turns' prompts (`_RECENT_PROMPTS`, two contexts' worth,
  background prompts left out): what every turn shares, which `_build_enhanced_system` puts first
  (the persona, the user's profile, the mounted model, the self-model, the grounding rules and the
  guards most turns carry; what the message chose comes after them). The model then reads only
  what follows. A hybrid model (`qwen35moe`: most layers carry a
  running state, not an attention cache) cannot be rolled back to a shared prefix, so without
  this every call read its whole prompt: measured on Qwen3.6-35B-A3B, an RTX 2060 SUPER and
  experts in RAM, Normal mode's second pass took 63.8 s and took 3.2 s with the state given
  back (the same 60-token answer both ways); the intent resolver went from 26.6 s to 2.5 s
  after its first call. A 7k-token state is 135 MiB, saved in 0.08 s and restored in 0.02 s.
  From one turn to the next, the system prompt changes (the rules and evidence the message chose)
  and the state at its end was never given back: a 12k-token turn reused 24 tokens. Measured on
  Qwen3.5-0.8B (hybrid, processor only) through `_safe_invoke_llm`, the third turn of a conversation
  read 39 of its 891 tokens (4.8 s) instead of all of them (25.4 s), with the same words; ELI's own
  prompts at a 30,720-token window now share their first ~16.4k of ~25k characters from turn to
  turn (12.3k before, parting at the first rule the message chose). A small window still parts
  early: the persona and rules kept by the overflow trim move with each turn's evidence.
  The states are kept within an eighth of free memory and two contexts' worth of state, the
  oldest giving way; background work uses them but never adds one; they go when the model is
  unloaded. `ELI_PROMPT_STATE_REUSE=0` turns it off.
- **Prefill abort**: shutdown and cancel register `llama_set_abort_callback` so a
  long prompt prefill stops immediately — `StoppingCriteria` alone only runs
  between output tokens. The callback is on only while a prompt is read: llama.cpp calls it at every
  step it computes on the processor (112 a reply token with a 35B model's experts in RAM), each call
  waiting for Python's interpreter lock, so from the first token the `StoppingCriteria` stop the reply
  and the callback is off until the call gives the model back (`_AbortWhileReading`). An aborted decode is `llama_decode returned 2`: with Stop, shutdown or a
  turn taking the model from a background call behind it, it is raised at once (the background
  caller tries again after the turn) and the cache is left alone. Only `returned 1`, a batch that
  could not be seated, clears the cache and the saved states and decodes fresh with headroom.
- **Live control**: `get_live_runtime_override`, `unload_model`, `reload_model`
  let the GUI swap models / change settings without a full restart.
- **`InferenceBroker`** (`inference_broker.py`): the higher-level `infer()` /
  `gguf_ready` abstraction the orchestrator, engine, and ReAct loop call, so
  callers don't touch `gguf_inference` directly.

- **CPU runtime preflight (`core/llama_cpu_compat.py`)**: before the first native load, a cached
  smoke test (once per llama.cpp build and CPU) checks the runtime starts on this CPU. Prebuilt
  wheels assume AVX-VNNI and SIGILL on older chips; the loader now reports that plainly instead of
  crashing. Only a definitive verdict blocks a load: an illegal instruction (SIGILL, or Windows'
  `0xC000001D`), cached; or, said and never cached, a file Windows refused (Smart App Control or an
  Application Control policy, `WinError 4551`), a missing library, or a build for another kind of
  computer (`runtime_failure`, with a notice per cause in `runtime_failure_notice`, which the packaged
  app's start-up check shows too). `ELI_CPU_PREFLIGHT=0` disables it. When the library does not load
  at all, ELI still opens: `gguf_inference` keeps the reason (`RUNTIME_ERROR`), a load says it, and
  the load planner does not try the library again in that process.
  The test covers the import too: ELI's build of the bindings registers the backends as it is
  imported. The packaged apps' own runtime picks CPU code this processor runs (below); a GPU pack's
  CPU code is built for AVX2.

## Hardware profiling (`core/hardware_profile.py`, 3,431 LOC)

Free-VRAM-aware sizing, genuinely cross-vendor: NVIDIA via `nvidia-smi`, then a
kernel-driver fallback, then AMD via `rocm-smi`, then AMD via the stock `amdgpu`
sysfs (the common desktop case where ROCm is absent), then discrete Intel Arc,
then integrated Intel/AMD/Qualcomm. All of them populate the same
`HardwareProfile` fields, so smart-fit GPU-layer allocation is identical
whatever the card.

- `HardwareProfile` dataclass tracks **free** vs total VRAM (free is what
  matters for whether a profile actually loads).
- **`gpu_detection_uncertain`** — set when a card is seen but a reader gave no free-memory
  figure for it (Windows before 10, Arc on Linux): the total stands in for the free figure
  until llama.cpp reads the card, and anything that *reports* the result can say the figure
  was not measured.
- `_kv_cache_mb(n_ctx, n_layers)` — KV-cache cost, for the cache type the load will use.
- **KV cache type** — the settings `cache_type_k` / `cache_type_v` are empty (fp16, the default)
  or `q8_0`. Any other quantized type stored there reads, sizes and loads as `q8_0`
  (`core/gguf_sizes.py`: `cache_setting`, `effective_cache_type`): measured on llama.cpp 0.3.35,
  a `q8_0` cache answered the same as fp16 at the same speed on CUDA, Vulkan and the processor,
  and a `q4_0` cache answered wrongly. The tuner chooses `q8_0` only when an fp16 cache would
  not hold the context in the memory left after the weights. llama.cpp is given the type as
  `type_k` / `type_v` with `flash_attn` (`llama_cache_args`); arguments it does not take are
  dropped and logged (`model_load_diagnostics.llama_accepts`), a cache it refuses is loaded
  again as the default with the fit redone, and the type it reports is what the runtime
  snapshot records.
- `_compute_graph_reserve_mb(n_ctx, batch)` — the model-agnostic compute
  buffer estimate (`256MB + 24MB/1K ctx + 1.5MB/batch`), reserved so a profile
  that loads cleanly doesn't then hard-crash on the first decode when the lazy
  compute buffer pushes VRAM over the limit.
- `_layers_for_size`, `ModelRecommendation` — pick offload layers from model
  size and free VRAM.
- **Fit profiles** — startup exposes **Balanced / Max GPU / Max context**
  (`fit_priority` in settings, `ELI_FIT_PRIORITY` env): Balanced preserves
  context and sheds GPU layers → batch → ctx (default); Max GPU shrinks
  ctx/batch before dropping layers; Max context spills weights to RAM for
  larger windows. `unified_fit_config()` is the joint VRAM+RAM planner used by
  `recommend()`, the GUI load ladder, and `gguf_inference` smart-fit.
- **CPU/RAM fit when GPU offload is inactive**: `effective_use_gpu_layers(hw)`
  returns false when `llama_supports_gpu_offload()` is unavailable, when
  `compute_mode=cpu`, or when `ELI_FORCE_GPU_LAYERS=0`. When false,
  `recommend()` and the startup optimizer use `cpu_ram_fit_config()` — same
  `smart_fit_config` math, budgeted from live RAM instead.

**`get_live_gpu_telemetry()`** — the canonical live GPU status function
(ported from v2.4.44/v2.4.45), returning
`{ok, name, vendor, estimated, total_mb, free_mb, used_mb, util_pct,
temp_c, power_w, power_limit_w, driver, live_probe_failed}`. Calls
`detect_hardware()` for base identity, then for NVIDIA does one live
`nvidia-smi` query (util/temp/power via a sanitized subprocess env — a
frozen build's own bundled `LD_LIBRARY_PATH` can make the real tool
silently fail), for AMD does one live `rocm-smi` VRAM query, else uses
`detect_hardware()`'s own estimate. This replaced ~8 independent sites that
each shelled out to `nvidia-smi` on their own and said "unavailable" on
every AMD/Intel/Apple machine, or on any NVIDIA machine with a driver
hiccup: `GPU_STATUS` (`executor_enhanced.py`), `self_status.py`,
`truth_report.py`, `deterministic_grounding_gate.py` (×2),
`user_visible_response_surface.py`, `contracts/runtime_status.py`, and
`gguf_inference.py`. `local_whisper_stt.py` reads its card the same way
(ctranslate2/faster-whisper has no ROCm backend, so AMD/Intel correctly
stay on CPU there — that was correct-by-design, not a bug).

## Load planner (`core/load_plan.py`)

What a model loads with on this machine now, measured rather than estimated: every configuration
the planner considers (context, batch, GPU layers, the share per card, KV type, experts kept in
RAM) is simulated by llama.cpp's own load on every GPU it sees, and the one chosen is the most of
what was asked that fits the memory free now. Two things are kept across runs, both measured:

- **Headroom** (`runtime/gpu_headroom.json`): what llama.cpp took on each card after a load, over
  its first calls, kept per card, model and configuration (layers on the card, batch, context), the
  latest load's reading replacing the one before. A plan leaves free the larger of llama.cpp's own
  compute-buffer figure and a reading from a load at least as large (as many layers on the card or
  more, a batch and a context as large): a reading with one layer on a card never stands for thirty,
  and another model's reading never stands for this one.
- **What a load takes while it loads** (`watching_the_load`, kept in the same file as `while loading`):
  what each card gives up beyond the plan while llama.cpp builds the model, read on the card's first
  load in a process and from a load that finished. It is the runtime's, not the model's, so it is kept
  per card, and every later plan leaves it free (`headroom_mb` takes the largest of the three). A 27B
  planned with 481 MB spare on its first card took 403 MB more there while it loaded, gave it back
  after the first batch, and with a little less free ran out of VRAM after seven minutes.
- **The batch for experts in RAM** (`_fewer_expert_copies`): with experts kept in RAM llama.cpp copies them
  to the cards once for every micro-batch of a prompt (op offload), so a prompt makes as many copies as
  it has batches; 12,000 tokens at batch 256 were 47 copies, 58 s of a 68 s turn on two 8 GB cards. A
  batch nobody typed (`Request.batch_typed`: typed in Settings, `batch_size_source` "user", or the
  `ELI_GGUF_N_BATCH` variable) is doubled, as one micro-batch (`Plan.n_ubatch`), and each is weighed by
  the turn it makes with the prompt and reply seconds this machine's turn record holds (`_turn_seconds`):
  the prompt's share scaled by the bytes copied per micro-batch and their number, the reply's by the
  experts left in RAM, which the processor runs for every token. Nothing recorded yet, and the batch
  stays as asked; never a batch that leaves more of the model in RAM than the RAM free.
- **A failed load lets go first** (`gguf_inference._let_go_of`): the half-built model lives on in the
  error's traceback, so its frames are cleared and collected before the load is planned again;
  planned while it still held the cards, a 27B got 1 layer of 65.
- **Prediction blocks hold nothing** (`gguf_sizes.weights`): the last `<arch>.nextn_predict_layers`
  blocks (MTP) are loaded by llama.cpp only for drafting, which ELI never asks for, so they count as no
  weights; counted, a 27B's 430 MB block was planned onto a card that never held it.
- **Re-sharing before giving up**: when the simulation puts more on a card than the prediction did,
  what that card took beyond it is counted against it and the layers are shared out again (once per
  card at most) before a layer, the batch or the context is given up.
- **Mixture-of-experts**: every layer on the GPUs with the experts of as few leading layers in RAM as
  the cards need (`moe_expert_offload` auto); every layer's only when the user chose "all". Under Max
  GPU with a context nobody typed, experts on the GPUs come before context, down to the context
  ELI's own prompt needs (`startup_hardware_optimizer.prompt_floor_tokens`); a typed context is kept
  and the plan's notes say how many layers' experts it keeps in RAM.
- **Layers as llama.cpp counts them**: a model that runs some blocks more than once (Inkling 2:
  blocks 6-17 of 24, three times) has a layer slot per pass, 48 here; the passes after the blocks
  share their weights and keep a cache of their own (`gguf_sizes.layer_slots`, llama.cpp's
  `layer_phys`). GPU layers count from the last slot, so the planner places slots, and experts are
  only kept in RAM for the slots that hold them (`Weights.expert_slots`).
- **Searched by halves**: the most layers that fit, and the fewest experts in RAM, are predicted, then
  confirmed by simulation; a prediction that does not confirm is searched by halves, a simulation
  each, not a layer at a time. Every 10 simulations the log says how many have run and for how long
  (`[LOAD_PLAN] N configurations simulated so far`), and once ELI is closing the search stops at its
  next simulation (`load_plan.PlanningStopped`).
- **Op offload only where its copies fit**: with experts in RAM, llama.cpp's op offload keeps room on a
  card to copy them there for each long prompt (Inkling 2 Mini's first card: 13 GB of compute buffer
  with every expert in RAM, 0.5 GB without). When nothing fits with it, the search runs again with op
  offload off (`Plan.op_offload`, passed to the load): the experts' work on a long prompt stays on the
  processor, where zero-copy already keeps them (`moe_offload.apply_zero_copy`).
- **Costs measured as planned**: a card's compute buffers depend on where the experts are (Inkling 2
  Mini at a 30,000 context: 7.1 GB on the first card with every expert on the cards, 0.4 GB with them
  in RAM), so they are measured with every expert on the cards for a placement that has them there,
  and with the experts in RAM for one that keeps any in RAM (`_Search.costs`). A placement with only
  some layers' experts in RAM is predicted from the in-RAM figure and confirmed by its own simulation.
- **More in RAM than is free is said**: weights left in RAM are mapped from the file, and what RAM
  cannot hold is read from the disk again for every reply. A plan that leaves more there than the RAM
  free (`Plan.reads_from_disk`) says so in its notes, with the two ways out: a smaller quantisation,
  or a shorter context where that sends more experts to the GPUs.
- **One plan per request**: a request is keyed by what its choices resolve to (`_request_key`: a
  setting left to its default and the same value given outright are one question), and each search
  says what it is for when it starts (`[LOAD_PLAN] planning <model>: context …`). The start-up
  window's preview, the hardware tuner and the load ask for the
  same request in turn; a plan stands while free memory on every card has moved by less than the
  spare room it left there (`load_plan._still_planned`) and is used again rather than simulated
  again. A preview for choices since changed stops at its next simulation (`load_plan.stop_when`):
  each change used to start a search while the earlier ones ran on, four or five at once.
- **What cannot fit is said, not loaded**: when no GPU placement fits and the processor alone would
  need more RAM than is free even at the smallest context ELI's prompt needs, the plan is marked
  `cannot_fit` and the load is refused at once with what it needs (a 26 GB model with 10.9 GB free
  used to be loaded on the processor twice, out of memory each time, seven minutes in all). A load
  that fails is planned again from the memory free then, never tried again unchanged.
- **One planner**: the start-up window shows this plan (as the cards will be once the model loaded
  now is closed, `Request.as_if_unloaded`), and only a GPU-layer count the user typed caps it. A
  switch stops every call on the old model, closes it, forgets its saved states and sees its memory
  come back before the new model is planned (`gguf_inference._let_go_of_model`).
- **Who loads**: the start-up window's choice, a Load or a settings change (`load_model(force_reload=
  True)` or with a request), or the user's own message when no choice is pending. A background caller
  gets no model. A load that failed is remembered for the file (path, size, change time) and tried
  again only when the user picks it again. What this llama.cpp cannot run (an unknown architecture,
  a tensor set or settings in a newer form) is found without loading weights
  (`model_load_diagnostics.cannot_run`) before the loaded model is let go of.
- **The headset's room** (`runtime/gpu_xr.json`): what a headset's programs (ELI VR, Monado,
  WiVRn, SteamVR and the like, `XR_PROGRAMS`) hold on each card while a body is in ELI's rooms,
  the most seen per card. A plan made while a body is here or on its way (`eli/bundles.body_expected`)
  leaves that much free on the card, less what they hold already. Started as a bundle from ELI v3,
  the chat model loads only once ELI VR is in the room (`api/server.py`'s preload waits), and right
  after any load one full batch is run through the model so its working buffers are at their size
  before anyone else takes the card. Without this, the first reply with a headset on failed inside
  CUDA and took ELI with it.

## GPU pack (`packaging/pyinstaller/eli_gpu_pack.py`, `core/gpu_pack_runtime.py`)

Portable/AppImage builds download a CUDA or Vulkan build of `llama-cpp-python`
per machine (the bundled runtime is CPU-only, safe everywhere) and shadow the
bundled copy via `sys.path`. The pack's preload (`preload_native_libs`, and the
install check's probe) loads its ggml libraries into the global scope by name, one
file of each (`_one_per_library`: the one named as its SONAME, `libggml.so.1`), and
never a CPU backend of one instruction set (`libggml-cpu-haswell.so`, ...): each
exports the same names, and one loaded so would serve every other's calls. A wheel
keeps no links, so a pack unpacks each library under its three names as three copies
(the 0.3.38.1 CUDA pack: 2.7 GB more); they are made links to one file on install and
on activation (`_link_library_copies`), as the libraries were built, and ELI had opened
all three.

- **`gpu_pack_looks_installed()`** is the trust-first check every normal boot
  uses: marker file + backend metadata + native libs present on disk, no
  subprocess, no GPU/driver contact. Only when this can't confirm the pack
  does anything fall through to `gpu_pack_operational()`, which live-probes
  offload in a throwaway subprocess — correct at install time, but a
  transient driver hiccup or busy GPU used to make that live probe fail even
  with a perfectly good pack installed, and any caller treating a failed
  live probe as "not installed" deleted a working pack and re-downloaded it
  on the very next launch. The cheap check is what stops that loop.
- **`activate_gpu_pack_runtime()`** preloads native libs, purges cached
  `llama_cpp`, calls `llama_backend_init()`, and verifies offload in-process
  — so a pack that verified in a subprocess actually works in the AppImage
  GUI process (Intel Iris Xe Vulkan is the case that needed this).
- `try_activate_gpu_pack()` (`gpu_pack_runtime.py`) delegates entirely to
  `activate_gpu_pack_runtime()`'s own (correctly cheap-first) gating rather
  than duplicating a check — a duplicate with reversed operand order here used
  to force the subprocess probe on every single GUI launch regardless of
  whether the marker file already said the pack was good.
- Writes `runtime/gpu/.gpu_pack_ok` + `.gpu_pack.json` (backend, version) on
  success; respects `runtime/.gpu_choice` for CPU opt-out. A pack verified in its own process
  keeps its marker even when this process cannot switch to it; the next start will.
- **A new runtime updates the pack it finds** (`outdated_pack`, `eli_entry._first_run_gpu_offer`):
  same backend, without asking the first-install question again. An update that fails keeps the
  GPU choice and is tried again at the next start, and a `cpu-install-failed` marker beside an
  older pack is retried too: a failed download used to be recorded as a CPU choice for good.
- **One source for the runtime**: the bundled `llama-cpp-python` and every pack are built from
  `packaging/llama_source.py`: pinned llama-cpp-python and llama.cpp archives checked against their
  SHA-256 (0.3.38 with llama.cpp v1.1.1), the binding changes a newer llama.cpp needs, and the
  version in `packaging/llama_cpp_constraints.txt` (`0.3.38.2`, a label of its own, so installed
  packs are replaced when it moves). The build stops when the bindings disagree with the headers
  (`check_bindings`: structure fields, function arguments, structures passed by value, constants)
  or when llama.cpp no longer writes a log line `load_plan.parse_footprint` reads (`LOG_FORMATS`),
  or no longer defines a build option ELI passes (`BUILD_OPTIONS`).
- **The packaged apps' CPU code**: the release sets `SOURCE_DATE_EPOCH`, which turns llama.cpp's
  tuning for the build machine off, and nothing else named a target, so the bundled engine ran SSE2
  code only: an embedding took about 15 times as long as with AVX2. The Linux and Windows apps are
  now built with their backends in libraries of their own, one CPU backend for each level of x86
  instructions (`GGML_BACKEND_DL`, `GGML_CPU_ALL_VARIANTS`), and ggml loads the best this processor
  runs. llama.cpp looks for them only beside the program and in the current folder, so the bindings
  (`BINDING_CHANGES`) load them from `llama_cpp/lib` as they are imported, into the registry libllama
  itself uses: a wheel and a packaged app hold each ggml library under several file names, and a copy
  opened by name has a registry of its own. ELI's own ggml calls (`load_plan.GGML_FUNCTIONS`: the
  planner's device list, the CPU buffer type of the MoE table) are taken through libllama for the same
  reason (on Windows, where a DLL exports only its own functions, from `ggml.dll` and
  `ggml-base.dll`, one of each). The Mac app is built for Apple M1 (`-mcpu=apple-m1`, which every
  arm64 Mac runs), so its CPU code has the dot-product instructions; Metal and Accelerate are built
  in as before. The GPU packs are built for AVX2 (x86-64-v3); source installs for the machine
  they are installed on.
  `tests/test_llama_runtime_pin.py` holds an installed runtime to the headers it carries, ELI's own
  declarations (`moe_offload.BufferOverride`, `load_plan.GGML_FUNCTIONS`) with it, and plans, loads
  and saves and restores a state of a tiny model it makes, on the processor. A pack of a different
  build than the llama.cpp already running in the process is left for the next start: the two share
  library names, and two builds in one process freed each other's memory.
- **v3's own packs**: `.github/workflows/gpu-packs.yml` builds CUDA and Vulkan packs for Linux x86_64
  and Windows x64 at the pin and publishes them to ELI v3's own `gpu-packs` release
  (`eli_gpu_pack.PACK_REPOSITORY`); v3 used to take ELI v2's, which stay at v2's own llama.cpp.
  Only the runtime's version is ever installed, bundled or downloaded, including the names tried
  when GitHub's API is out (`_fallback_assets`), and run from source the runtime is the
  `llama_cpp` installed for ELI's Python (`bundled_runtime_version`), so a pack left from an
  earlier llama.cpp is reported as outdated instead of shadowing a newer runtime. `release.yml`
  stops a tagged release whose packs are not published and bundles only that version's.

## What a load reports

A load is no longer proved by a separate probe process: `core/load_plan.py` simulates each
configuration with llama.cpp's own load (above), and `core/moe_offload.py` (`plan`,
`expert_offload_params`) keeps a mixture-of-experts model's expert tensors in RAM with every
layer on the GPU when the model does not fit as asked.

`runtime_load_gap()` (`cognition/context_synthesiser.py`) only ever checked for `effective <
requested` ("reduced," the classic VRAM-shortfall case) — a mixture-of-experts load *raises*
`n_gpu_layers` above the request instead, and that case reported "loaded exactly as requested"
for a load that did not match the request at all. It now reports a separate `raised` dict, and
every surface that reads it (`GPU_STATUS`, `EXPLAIN_COGNITION_RUNTIME`'s `_inference_runtime_lines`,
and `live_runtime_brief()` which grounds casual/phatic replies) states plainly which layers'
attention/shared weights are on the GPU, how much VRAM that is, how many GB of experts sit in
RAM, and that the CPU processes those during generation — not "the rest run on CPU" (backwards
under MoE: nothing was left off the GPU) and not silence. `live_runtime_brief()` returning ""
for a MoE load specifically is why a phatic reply once stated a stale, invented layer count: the
grounding it would have drawn from was empty.

## Settings (`core/runtime_settings.py`, 1,292 LOC)

- `DEFAULTS` (the full settings schema) + `ENV_TO_KEY` (env-var overrides).
- `load_settings` / `save_settings` / `update_settings`.
- **Redistribution-aware**: `_migrate_legacy_keys` (schema evolution),
  `_resolve_relative_model_paths` + `_heal_model_paths` (fix stale absolute paths
  when the project moves machines), and `_portable_settings_for_storage` (strip
  machine-specific values before storage) — though personal values like
  `user_name` can still end up tracked.
- **`settings_file_was_corrupt_on_last_load()`** — a settings file that exists
  but fails to parse (truncated write, disk-full, a concurrent-write race)
  silently fell back to `DEFAULTS` with no signal that the fallback happened,
  indistinguishable from a normal first run with no file yet. Anything
  rendering settings to the user should check this rather than presenting
  defaults as if they were read from disk.

## Paths (`core/paths.py`, 906 LOC)

Dev-vs-packaged path resolution: `is_frozen` / `_is_dev_mode`,
`_find_project_root`, then `data_dir`/`config_dir`/`cache_dir`/`models_dir`/
`db_dir`/`artifacts_dir`/`user_db_path`/`agent_db_path`/`memory_db_path`. A source
checkout uses project-local `artifacts/` + `config/`. The packaged app and an installed one
both use v3's own root: `~/.local/share/ELI_v3` (`artifacts/`, `config/`, `cache/`),
`%LOCALAPPDATA%\ELI_v3` on Windows, `~/Library/Application Support/ELI_v3` on macOS. One
import surface (`get_paths`) so nothing hardcodes locations.

Nothing of v3's goes in a generic place. `~/.local/share/eli`, `~/.config/eli`, `~/.cache/eli`,
`~/.eli/` and `~/.eli_*` belong to no single ELI version; v2 (`ELI_v2`), the first version
(`eli-ai`), ELI Legal and ELI VR keep their own folders. Until 3.0.138 an installed v3 used the
generic `eli` folders, and some files had a generic or relative fallback. A file v3 once kept in a
generic place (the labs notebook and workspaces in `~/.eli/`, `~/.eli_user_id`) is copied into its
own folders once by `adopt_legacy_file`. Files in the temp folder carry v3's name and the user's
(`temp_path`: `ELI_v3-<uid>-tts_speaking.lock`, `ELI_v3-<uid>-youtube_mpv.sock`; a Windows pipe the
account name); with shared names, v2 speaking muted v3's microphone, and a second account's ELI took
the first one's speaking lock for its own. The per-user root is `%LOCALAPPDATA%`, `~/Library/Application
Support` or `$XDG_DATA_HOME` (`~/.local/share` when that is unset, empty or relative)
(`paths.platform_data_home`). `tests/test_frozen_install_redistributability.py` scans the code for
generic, relative and shared temp paths.

Launchers are v3's too: the AppImage installs `eli-v3.desktop`, `eli-v3-server.desktop`,
`eli-v3-uninstall.desktop`, the `eli-v3` icon and the `~/.local/bin/eli-v3` command; a source
install uses `eli-v3-run`. Each replaces or removes only v3's own entries. Until 3.0.138 the
AppImage deleted every `eli*.desktop` menu entry (other ELI products' too), wrote its entries under
v2's file names and pointed the generic `~/.local/bin/eli` at itself. The packaged Windows and macOS
apps write no launchers (the installer's Start Menu entries and the `.app` are theirs); they used to
write Start Menu entries and `~/Applications/*.command` files at every start that needed a source
tree's scripts, and those, when they cannot start ELI, are removed at start. The `eli-v3-run` runner
reads the install pointer from the one place it is written (`desktop_launchers.install_root_pointer_path`):
on macOS it read the Linux folder, and every shortcut said ELI was not installed.

## STT VRAM awareness

`local_whisper_stt` is VRAM-aware (`_gpu_room_for_whisper`): whisper goes on the GPU only
when its card still holds this whisper model after the language model has taken every layer
its load plan gives it. What whisper needs is its measured footprint on that card, or its
weights until measured; unknown either way, it runs on the CPU. `ELI_WHISPER_DEVICE`
overrides. See `perception.md`.

## Voice and LoRA device selection

The default voice, Kokoro, runs on the CPU through onnxruntime for every vendor
(the shipped onnxruntime is the CPU build). The GPU voice, Qwen3-TTS, goes on an
NVIDIA card only when the card has room for it after the language model's plan
(`eli/perception/gpu_room.py`, the rule Whisper's placement uses too: the model's
measured footprint once known, its weights until then); otherwise it is not loaded.

`eli/learning/lora_trainer._accelerator()` is the model for cross-vendor
device selection generally: torch routes ROCm through the `torch.cuda` API (a
HIP build answers `torch.cuda.is_available()`), so one code path serves NVIDIA
and AMD, with the real vendor read from `torch.version.hip` and reported
honestly rather than as "CUDA on a Radeon." Apple (mps) and Intel (xpu) are
detected and honestly marked as unable to run that trainer. See
`learning.md`.

---

## Honest assessment

- **Strong:** genuinely adaptive and agnostic — free-VRAM-aware sizing, the
  compute-buffer reservation that prevents first-decode crashes, graceful
  GPU-layer fallback, filename→ctx adaptation, env/settings/relative-path
  healing for moving between machines, a single broker + lock so concurrency
  is correct, and (as of this release) a GPU pack that trusts a verified
  install instead of re-proving itself live on every boot. This is mature,
  hard-won infrastructure.
- **Weak / watch:**
  1. **Filename-based family detection** (chat template + ctx) is fragile: a
     model with an unconventional filename gets a default template + 32768
     ctx, which can be wrong. A metadata/GGUF-header probe would be more
     robust than string matching.
  2. **Settings sprawl** — `DEFAULTS` is large with several overlapping keys
     (`n_gpu_layers`/`gpu_layers`, `n_ctx`/`context_size`) and migration
     logic.
  3. VRAM heuristics are empirically tuned around an 8GB card; very different
     hardware (24GB+, or CPU-only) leans on conservative fallbacks rather
     than tuned values.
  4. `_portable_settings_for_storage` exists but isn't fully preventing
     personal values (e.g. `user_name`) from being persisted/committed —
     worth tightening for redistribution.
  5. The ~15 sites that bypass `hardware_profile` for direct `nvidia-smi`
     calls (see above) are still there — known, not yet routed through the
     shared profile.
