# ELI Model Runtime Policy

ELI separates runtime models, trainable bases, and adapters.

## Runtime-selectable models

Only `.gguf` files are selectable by `elix`.

Allowed runtime locations:

- `models/*.gguf`
- `models/gguf/runtime/*.gguf`
- `models/gguf/eli_phi/*.gguf`

## Non-runtime model assets

These are not selectable by the GGUF runtime picker:

- `models/hf/**`
- `models/lora/**`
- `models/embeddings/**`

## Phi rule

Phi training assets stay in:

- `models/hf/Phi-3-mini-4k-instruct`
- `models/lora/adapters/eli-lora-adapter-phi3*`

Phi only becomes a normal runtime model after it is merged/converted/quantized into GGUF and placed under:

- `models/gguf/eli_phi/*.gguf`

The runtime picker must not confuse HF bases, LoRA adapters, embeddings, or code with GGUF runtime models.

## Any GGUF

Nothing here is written for one model. What ELI needs from a model it reads from the file or
measures on the loaded model:

- **Split files** (`name-00001-of-00003.gguf`): one model. The picker lists the first part, sizing
  and offload count every part, and a missing part is named before the load (`core/gguf_sizes.py`).
- **Not a language model**: a file that cannot hold a conversation is named as what it is, from its own
  metadata, before llama.cpp is asked to load it: a video, speech or image model (no tokenizer; the kind
  from its keys and the model classes its configuration names), an embedding or classifier model (it
  pools its output), a vision projector or a speculative-decoding draft. It is not offered for chat, and
  chosen by path it is refused with that answer in the start-up window and at load
  (`model_load_diagnostics.not_a_chat_model_message`).
- **Checking every model**: `python -m eli.runtime.gguf_runtime_report [FOLDER ...]` prints one JSON line
  per GGUF in ELI's model folders: what it is and whether this llama.cpp opens it (asked of llama.cpp
  with nothing allocated). With `--run` it loads each one that opens as the load planner plans it for
  this machine, holds a short conversation with it through ELI's own calls (the model's template, the
  Think button's setting, streamed), judges each reply as a chat reply is judged, and lets it go:
  placement, load time, memory used, tokens per second and every problem found.
  Measured with it on two 8 GB cards (llama.cpp v1.1.1's CUDA pack, Think off, 2026-12-10): KorshAI 7.5B
  answers at about 15 tokens a second; Inkling 2 Mini, a looped mixture of experts with every expert in RAM
  and 40 of its 48 layers on the cards, reads prompts at 11 to 13 tokens a second and writes at about 1.5, so a
  short turn takes 10 to 17 seconds. With Think on the same turns took from half a minute to five minutes:
  thinking is the user's to turn on, and it starts off.
- **Chat template**: the model's own, with what it does to the system turn found by rendering it
  (`cognition/chat_template.py`). Control tokens to strip come from its vocabulary
  (`model_output_tokens.learn_control_tokens`), read once for each loaded model.
- **Choosing actions**: each model file is quizzed once in the background with ordinary remarks, ordinary
  commands and the same commands in other words, through the same resolver it would use (`cognition/action_trust.py`), at the
  owner's pause; a quiz a turn cuts short goes on from the question it stopped at, and a question the
  model was not asked is not counted as its answer. A model
  that picks actions for talk gets the rules and chat only, and never the resolver. One that misses some is
  asked a second time, saying in a few words what is meant before it names the action, and reads that way from
  then on when it does clearly better. The words are part of the answer, not the model's reasoning: the Think
  button has no say in it.
  The verdict is kept in `runtime/action_trust.json`. `ELI_MODEL_CHOOSES_ACTIONS=1` or `0` decides
  it by hand.
- **Not stopping**: a reply that reads as going nowhere is ended (`gguf_inference.reads_as_runaway`,
  measured on real replies; the numbers are beside the constant). A reply can still run to the
  budget without tripping it. It is not a judgement of quality: a broken quantisation can still
  write nonsense that varies.
- **Vision**: any vision model with a projector, through llama.cpp's generic handler. The projector
  is recognised by its metadata and paired with its model by name (`perception/vision.py`).

## The runtime

`packaging/llama_source.py` builds every bundle and GPU pack from upstream llama-cpp-python with a
newer llama.cpp, so architectures upstream's release cannot load do load: today llama-cpp-python
0.3.38 with llama.cpp v1.1.1 (`inkling2_loop`, `minicpm5_moe`, the `qwen4` pre-tokenizer, and qwen35
files with fused tensors). Its version is in `packaging/llama_cpp_constraints.txt` (`0.3.38.3`, a label
upstream never publishes). A release of ELI keeps that llama.cpp on every machine. Moving to a newer one is
the owner's choice, for a release: `python packaging/llama_source.py --propose <tag>` moves the pin and says
which architectures and pre-tokenizers it adds (ELI v2 builds from the same source). Each
build holds the bindings to the headers of the llama.cpp it builds (every structure's fields, every
bound function's arguments, every constant; upstream's own bindings are not always right for the
llama.cpp they ship) and checks that llama.cpp still writes the log lines the load planner reads;
a difference stops the build. The packaged apps for Linux and Windows carry one CPU backend for each
level of x86 instructions and ggml loads the best the processor runs; the Mac app's is built for Apple
M1 (docs/RELEASE_PIPELINE.md, "The engine's CPU code"). The GPU packs are built from the same source at the same version by
`.github/workflows/gpu-packs.yml` and published to this repository's own `gpu-packs` release. An
architecture no llama.cpp release has (`maxwell-moe`, still an open pull request) is refused with
the plain explanation below. A model newer than the runtime is refused before anything
is let go of, with an explanation from `explain_load_failure` that names the architecture and this
ELI's llama.cpp version and says a newer ELI may run it (no pip advice: the runtime is part of ELI). Installs from source build the
same pinned source (`install.sh`, `install.ps1` and the Android installer, through `scripts/eli_env.py llama`), and
`pyproject.toml`'s `llm` extra asks for exactly that version, so pip never takes upstream's release in its place; offline the
step says why and what to run, and installs nothing.
