# Model & Voice License Manifest — ELI v3

ELI v3 is proprietary software, licensed under the ELI End User Licence Agreement (`LICENSE`,
`COMMERCIAL_EULA.md`). The models it bundles, and the ones it or its installers fetch for you, are
**not** ELI's: each stays under its upstream's licence, named here with where it comes from. ELI v3
passes on (bundles, publishes, installs) only models whose licence lets a closed, paid product do so:
the release builds stop on a bundled model file without an entry in `eli/runtime/model_licences.py`
or in a class no release carries (`packaging/gpl_sources.py`: strong copyleft, non-commercial,
research-only), and the packages and the asset release take a catalog model only when its licence
is permissive (`scripts/asset_release_policy.py`).

**Each model carries its own licence beside it.** Wherever its files are kept (in a release bundle,
`models/` or the folder a download lands in), ELI writes `LICENSE.<key>.txt` next to them: what the
files are, their licence, their source and the licence's own text (`eli/runtime/licence_texts/`).

---

## What the release builds carry

| Files (in the bundle) | Upstream | Licence |
|---|---|---|
| **Kokoro-82M v1.0**, ONNX export `model.onnx` + `tokenizer.json` + the 28 English and 8 Mandarin voices `voices/{af,am,bf,bm,zf,zm}_*.bin` (`tts_kokoro/`; revision `1939ad2a8e416c0acfeecc08a694d14ef25f2231`) | [onnx-community/Kokoro-82M-v1.0-ONNX](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX), from [hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | **Apache-2.0** (weights; the model card's licence, no licence file upstream) |
| **en_core_web_sm 3.8.0** (`tts_kokoro/en_core_web_sm-3.8.0/`, spaCy's English tagger misaki reads words with) | [explosion/spacy-models](https://github.com/explosion/spacy-models/releases/tag/en_core_web_sm-3.8.0) | **MIT** (© ExplosionAI GmbH; its own `LICENSE` is in its folder) |
| **gruut English G2P model** (`tts_kokoro/g2p_en.crf`, `g2p/model.crf` of gruut-lang-en 2.0.1, trained on the CMU Pronouncing Dictionary) | [rhasspy/gruut](https://github.com/rhasspy/gruut/tree/a2187f9dfe472e4aafffcf043bd1a220c057ee9d/gruut-lang-en) @ `a2187f9d` (the same file, SHA-256 `7942e8f8…`, is in gruut-lang-en 2.0.1 on PyPI) | **MIT** (© 2020 Michael Hansen); CMUdict: BSD-2-Clause-style |
| **misaki's dictionaries** (`misaki/data/*.json`, inside the package) | [hexgrad/misaki](https://github.com/hexgrad/misaki) | **Apache-2.0** (the package's licence) |
| **nomic-embed-text v1.5** `nomic-embed-text-v1.5.Q4_K_M.gguf` (`models/embeddings/`, the memory and search embedder) | [nomic-ai/nomic-embed-text-v1.5-GGUF](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF) | **Apache-2.0** (the model card's licence) |
| **The wake word's feature models** (`eli/perception/wake_features/`): `embedding_model.onnx`, Google's **speech_embedding/1** converted by ELI from Google's own release, and `melspectrogram.onnx`, ELI's own log-mel frontend built from its definition (no trained weights); `packaging/wake_features.py` rebuilds both, `PROVENANCE.md` beside them records sources, checksums and the check against openWakeWord's outputs | [google/speech_embedding/1](https://tfhub.dev/google/speech_embedding/1) (Kaggle Models) | embedding: **Apache-2.0** (Google); melspectrogram: ELI's own. None of the openwakeword package's model files (CC BY-NC-SA 4.0 by its own note, its two feature models among them) is carried or installed (`packaging/gpl_sources.py`, LEFT_OUT_FILES); openWakeWord's code (Apache-2.0) runs ELI's two |
| **Silero VAD** `silero_vad_v6.onnx` (`faster_whisper/assets/`, inside faster-whisper's package) | [snakers4/silero-vad](https://github.com/snakers4/silero-vad) | **MIT** (© Silero Team) |
| **CMU Sphinx US English** acoustic model, language model and dictionary (`speech_recognition/pocketsphinx-data/en-US/`, inside SpeechRecognition's package; ELI does not use them) | [cmusphinx/pocketsphinx](https://github.com/cmusphinx/pocketsphinx) | **BSD-2-Clause** (© Carnegie Mellon University; its own `LICENSE.txt` is in its folder) |

The release builds carry no chat model, no Whisper model and no Qwen3-TTS weights: those are fetched
on the user's machine (below).

---

## What ELI or an installer step fetches

| Asset | Upstream | Licence | Where its licence is written |
|---|---|---|---|
| **faster-whisper** speech models (`small.en` by default; any size the Models page offers) | [Systran](https://huggingface.co/Systran) (e.g. [faster-whisper-small.en](https://huggingface.co/Systran/faster-whisper-small.en)), converted from [openai/whisper](https://github.com/openai/whisper) | **MIT** (© 2022 OpenAI) | `models/whisper/` (`python -m eli.runtime.voice_assets`, the installers' step) |
| **Kokoro-82M**, its voices, en_core_web_sm and the G2P model (as above), on a source install | as above | as above | `models/tts/kokoro/` |
| **Qwen3-TTS** 12Hz 1.7B / 0.6B, CustomVoice (built-in speakers) and Base (voice cloning) — only on a GPU with room, in the runtime ELI makes for it (`eli/perception/qwen3_runtime.py`) | [Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice), [-0.6B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice), [-1.7B-Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-Base), [-0.6B-Base](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-0.6B-Base) (pinned revisions in `eli/perception/tts_qwen3.py`) | **Apache-2.0** (the model cards' licence) | the pinned snapshot's folder |
| **The embedder for ELI's memory**: nomic-embed-text v1.5 unless another is chosen at setup (`model_download --aux`, or `--choose`) | the embedders in the catalogue below | each its own (below) | by the model installer (`eli/core/model_download.py`) |
| **A vision model** with its projector, if one is chosen at setup (`model_download --choose`, or its key) | the vision models in the catalogue below | each its own (below) | by the model installer |
| **SSD-1B** (image generation, fetched on demand) | [segmind/SSD-1B](https://huggingface.co/segmind/SSD-1B) | **Apache-2.0** (the model card's licence) | — |
| **Phi-3-mini-4k-instruct** (the LoRA trainer's base, opt-in) | [microsoft/Phi-3-mini-4k-instruct](https://huggingface.co/microsoft/Phi-3-mini-4k-instruct) | **MIT** (its own `LICENSE` is in the download) | — |

Every Kokoro file is pinned (revision and SHA-256) in `eli/runtime/voice_assets.py`; Qwen3-TTS's
weight files are checked against their SHA-256 before first use. Kokoro's own notice: *"Kokoro is an
open-weight TTS model with 82 million parameters ... With Apache-licensed weights, Kokoro can be
deployed anywhere"* (hexgrad/Kokoro-82M model card).

---

## Download catalogue

The models the setup offers (`eli/core/model_download.py`): chat and vision models by the owner's
hardware tiers, from a computer with no graphics card of its own (the processor, integrated graphics, a
Mac) to graphics with 24 GB or more, each tier offering them as fast, normal and large; and the embedders
for ELI's memory, by the same roles. The first launch (a tab for each), the start-up window (chat models)
and `python -m eli.core.model_download --choose` list every one with where it would run on the computer in
front of them, and recommend one of each. Each was read from its source at the pinned revision below (its
files' sizes and SHA-256, and its licence, which lets a paid, closed product pass it on) and checked to be
one ELI's llama.cpp builds; each embedder was also checked to rank the passage that answers a question
first. A download is checked against each file's SHA-256, and the model installer writes its licence
beside it (`LICENSE.<key>.txt`; the Phi models' MIT text with Microsoft's notice,
`eli/runtime/licence_texts/MIT-Microsoft-Phi.txt`; BGE's with its project's,
`MIT-BAAI-FlagEmbedding.txt`). A package bundles a catalog model as its starter, and the asset release
publishes one, only when its licence (the entry's `licence` field) is permissive
(`scripts/asset_release_policy.py`).

<!-- catalogue: written by eli.core.model_download.catalogue_markdown -->

### Chat models

**For no graphics card of its own (the processor, integrated graphics, a Mac)**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-2B | `qwen3.5-2b` | ~1.2 GiB | Apache-2.0 | [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| Fast | Gemma 4 E2B | `gemma-4-e2b` | ~2.9 GiB | Apache-2.0 | [unsloth/gemma-4-E2B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E2B-it-GGUF/tree/0314792d7f1f7e229411f620751375812bb9faf2) |
| Normal | Qwen3.5-4B | `qwen3.5-4b` | ~2.6 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| Normal | Phi-4-mini-instruct | `phi-4-mini` | ~2.3 GiB | MIT | [unsloth/Phi-4-mini-instruct-GGUF](https://huggingface.co/unsloth/Phi-4-mini-instruct-GGUF/tree/78eb92a46fc37e6b524df991ed9aca9bc6aa7b80) |
| Normal | Ministral 3 3B | `ministral-3-3b` | ~2.0 GiB | Apache-2.0 | [unsloth/Ministral-3-3B-Instruct-2512-GGUF](https://huggingface.co/unsloth/Ministral-3-3B-Instruct-2512-GGUF/tree/7564922f37fa5bbb62b87f09a55c12f1f91d7a6a) |
| Large | gpt-oss-20b (MoE) | `gpt-oss-20b` | ~10.8 GiB | Apache-2.0 | [unsloth/gpt-oss-20b-GGUF](https://huggingface.co/unsloth/gpt-oss-20b-GGUF/tree/d449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4) |
| Large | Qwen3.6-35B-A3B (MoE) | `qwen3.6-35b-a3b` | ~20.6 GiB | Apache-2.0 | [unsloth/Qwen3.6-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/tree/a483e9e6cbd595906af30beda3187c2663a1118c) |

**For a graphics card with up to 4 GB**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-2B | `qwen3.5-2b` | ~1.2 GiB | Apache-2.0 | [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| Fast | Gemma 4 E2B | `gemma-4-e2b` | ~2.9 GiB | Apache-2.0 | [unsloth/gemma-4-E2B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E2B-it-GGUF/tree/0314792d7f1f7e229411f620751375812bb9faf2) |
| Normal | Qwen3.5-4B | `qwen3.5-4b` | ~2.6 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| Normal | Phi-4-mini-instruct | `phi-4-mini` | ~2.3 GiB | MIT | [unsloth/Phi-4-mini-instruct-GGUF](https://huggingface.co/unsloth/Phi-4-mini-instruct-GGUF/tree/78eb92a46fc37e6b524df991ed9aca9bc6aa7b80) |
| Large | Qwen3.6-35B-A3B (MoE) | `qwen3.6-35b-a3b` | ~20.6 GiB | Apache-2.0 | [unsloth/Qwen3.6-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/tree/a483e9e6cbd595906af30beda3187c2663a1118c) |
| Large | gpt-oss-20b (MoE) | `gpt-oss-20b` | ~10.8 GiB | Apache-2.0 | [unsloth/gpt-oss-20b-GGUF](https://huggingface.co/unsloth/gpt-oss-20b-GGUF/tree/d449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4) |

**For graphics with 4 to 12 GB**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-4B | `qwen3.5-4b` | ~2.6 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| Fast | Gemma 4 E4B | `gemma-4-e4b` | ~4.6 GiB | Apache-2.0 | [unsloth/gemma-4-E4B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF/tree/bfc15c382204943c3a8fff0c750b94ae2364d7a3) |
| Normal | Qwen3.5-9B | `qwen3.5-9b` | ~5.3 GiB | Apache-2.0 | [unsloth/Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/3885219b6810b007914f3a7950a8d1b469d598a5) |
| Normal | Ministral 3 8B | `ministral-3-8b` | ~4.8 GiB | Apache-2.0 | [unsloth/Ministral-3-8B-Instruct-2512-GGUF](https://huggingface.co/unsloth/Ministral-3-8B-Instruct-2512-GGUF/tree/3731507ec3e867db16d620f73e14d689125758f4) |
| Normal | Gemma 4 12B | `gemma-4-12b` | ~6.6 GiB | Apache-2.0 | [unsloth/gemma-4-12b-it-GGUF](https://huggingface.co/unsloth/gemma-4-12b-it-GGUF/tree/fc034cfff751157913579611efad8462ac1be606) |
| Large | Qwen3.6-35B-A3B (MoE) | `qwen3.6-35b-a3b` | ~20.6 GiB | Apache-2.0 | [unsloth/Qwen3.6-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/tree/a483e9e6cbd595906af30beda3187c2663a1118c) |
| Large | gpt-oss-20b (MoE) | `gpt-oss-20b` | ~10.8 GiB | Apache-2.0 | [unsloth/gpt-oss-20b-GGUF](https://huggingface.co/unsloth/gpt-oss-20b-GGUF/tree/d449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4) |
| Large | Phi-4 | `phi-4` | ~8.3 GiB | MIT | [unsloth/phi-4-GGUF](https://huggingface.co/unsloth/phi-4-GGUF/tree/5110b7771e8166d5530e73346a15aea096a8cb99) |

**For graphics with 12 to 24 GB**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-9B | `qwen3.5-9b` | ~5.3 GiB | Apache-2.0 | [unsloth/Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/3885219b6810b007914f3a7950a8d1b469d598a5) |
| Fast | gpt-oss-20b (MoE) | `gpt-oss-20b` | ~10.8 GiB | Apache-2.0 | [unsloth/gpt-oss-20b-GGUF](https://huggingface.co/unsloth/gpt-oss-20b-GGUF/tree/d449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4) |
| Normal | Ministral 3 14B | `ministral-3-14b` | ~7.7 GiB | Apache-2.0 | [unsloth/Ministral-3-14B-Instruct-2512-GGUF](https://huggingface.co/unsloth/Ministral-3-14B-Instruct-2512-GGUF/tree/9b948841b705cc11285ff274b84ba6c885908b19) |
| Normal | Phi-4 | `phi-4` | ~8.3 GiB | MIT | [unsloth/phi-4-GGUF](https://huggingface.co/unsloth/phi-4-GGUF/tree/5110b7771e8166d5530e73346a15aea096a8cb99) |
| Normal | Qwen3.8-27B | `qwen3.8-27b` | ~15.4 GiB | Apache-2.0 | [unsloth/Qwen3.8-27B-GGUF](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/tree/4af51b3542f775b0a8e4b310bfb3f17e01c306c9) |
| Large | Qwen3.6-35B-A3B (MoE) | `qwen3.6-35b-a3b` | ~20.6 GiB | Apache-2.0 | [unsloth/Qwen3.6-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/tree/a483e9e6cbd595906af30beda3187c2663a1118c) |
| Large | Gemma 4 26B-A4B (MoE) | `gemma-4-26b-a4b` | ~15.8 GiB | Apache-2.0 | [unsloth/gemma-4-26B-A4B-it-GGUF](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF/tree/c099eb48e663fd284577b04978a94ffccb261841) |
| Large | Inkling 2 Mini (MoE) | `inkling-2-mini` | ~15.5 GiB | Apache-2.0 | [unsloth/Inkling-2-Mini-GGUF](https://huggingface.co/unsloth/Inkling-2-Mini-GGUF/tree/8078d149286eec7193795413b9e0643da6d11fa1) |

**For graphics with 24 GB or more**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.6-35B-A3B (MoE) | `qwen3.6-35b-a3b` | ~20.6 GiB | Apache-2.0 | [unsloth/Qwen3.6-35B-A3B-GGUF](https://huggingface.co/unsloth/Qwen3.6-35B-A3B-GGUF/tree/a483e9e6cbd595906af30beda3187c2663a1118c) |
| Fast | gpt-oss-20b (MoE) | `gpt-oss-20b` | ~10.8 GiB | Apache-2.0 | [unsloth/gpt-oss-20b-GGUF](https://huggingface.co/unsloth/gpt-oss-20b-GGUF/tree/d449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4) |
| Normal | Qwen3.8-27B | `qwen3.8-27b` | ~15.4 GiB | Apache-2.0 | [unsloth/Qwen3.8-27B-GGUF](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/tree/4af51b3542f775b0a8e4b310bfb3f17e01c306c9) |
| Normal | Gemma 4 31B | `gemma-4-31b` | ~17.1 GiB | Apache-2.0 | [unsloth/gemma-4-31B-it-GGUF](https://huggingface.co/unsloth/gemma-4-31B-it-GGUF/tree/c1ac76e99d5513b141e8adde7288b85c3f9c32ec) |
| Normal | Olmo 3.1 32B | `olmo-3.1-32b` | ~18.1 GiB | Apache-2.0 | [unsloth/Olmo-3.1-32B-Instruct-GGUF](https://huggingface.co/unsloth/Olmo-3.1-32B-Instruct-GGUF/tree/8560671d3678feb9071a684b7110b2df87b49473) |
| Large | gpt-oss-120b (MoE) | `gpt-oss-120b` | ~58.5 GiB | Apache-2.0 | [unsloth/gpt-oss-120b-GGUF](https://huggingface.co/unsloth/gpt-oss-120b-GGUF/tree/ff1a82da6ad466e32284fa3d2b86694db3204789) |
| Large | Qwen3.5-122B-A10B (MoE) | `qwen3.5-122b-a10b` | ~71.3 GiB | Apache-2.0 | [unsloth/Qwen3.5-122B-A10B-GGUF](https://huggingface.co/unsloth/Qwen3.5-122B-A10B-GGUF/tree/51eab4d59d53f573fb9206cb3ce613f1d0aa392b) |
| Large | Mistral Small 4 119B (MoE) | `mistral-small-4-119b` | ~68.7 GiB | Apache-2.0 | [unsloth/Mistral-Small-4-119B-2603-GGUF](https://huggingface.co/unsloth/Mistral-Small-4-119B-2603-GGUF/tree/bd93c721735aa32c035c0f19e738cb3371fd56ff) |

### Vision models (with their projector)

**For no graphics card of its own (the processor, integrated graphics, a Mac)**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-0.8B with vision | `qwen3.5-0.8b-vision` | ~0.7 GiB | Apache-2.0 | [unsloth/Qwen3.5-0.8B-GGUF](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/tree/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0) |
| Normal | Qwen3.5-2B with vision | `qwen3.5-2b-vision` | ~1.8 GiB | Apache-2.0 | [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| Large | Qwen3.5-4B with vision | `qwen3.5-4b-vision` | ~3.2 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |

**For a graphics card with up to 4 GB**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-0.8B with vision | `qwen3.5-0.8b-vision` | ~0.7 GiB | Apache-2.0 | [unsloth/Qwen3.5-0.8B-GGUF](https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/tree/6ab461498e2023f6e3c1baea90a8f0fe38ab64d0) |
| Fast | Qwen3.5-2B with vision | `qwen3.5-2b-vision` | ~1.8 GiB | Apache-2.0 | [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| Normal | Qwen3.5-4B with vision | `qwen3.5-4b-vision` | ~3.2 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| Large | Gemma 4 E4B with vision | `gemma-4-e4b-vision` | ~5.6 GiB | Apache-2.0 | [unsloth/gemma-4-E4B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF/tree/bfc15c382204943c3a8fff0c750b94ae2364d7a3) |

**For graphics with 4 to 12 GB**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-2B with vision | `qwen3.5-2b-vision` | ~1.8 GiB | Apache-2.0 | [unsloth/Qwen3.5-2B-GGUF](https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/tree/f6d5376be1edb4d416d56da11e5397a961aca8ae) |
| Normal | Qwen3.5-4B with vision | `qwen3.5-4b-vision` | ~3.2 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| Normal | Gemma 4 E4B with vision | `gemma-4-e4b-vision` | ~5.6 GiB | Apache-2.0 | [unsloth/gemma-4-E4B-it-GGUF](https://huggingface.co/unsloth/gemma-4-E4B-it-GGUF/tree/bfc15c382204943c3a8fff0c750b94ae2364d7a3) |
| Large | Qwen3.5-9B with vision | `qwen3.5-9b-vision` | ~6.1 GiB | Apache-2.0 | [unsloth/Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/3885219b6810b007914f3a7950a8d1b469d598a5) |
| Large | Gemma 4 12B with vision | `gemma-4-12b-vision` | ~6.8 GiB | Apache-2.0 | [unsloth/gemma-4-12b-it-GGUF](https://huggingface.co/unsloth/gemma-4-12b-it-GGUF/tree/fc034cfff751157913579611efad8462ac1be606) |

**For graphics with 12 to 24 GB**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-4B with vision | `qwen3.5-4b-vision` | ~3.2 GiB | Apache-2.0 | [unsloth/Qwen3.5-4B-GGUF](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/e87f176479d0855a907a41277aca2f8ee7a09523) |
| Normal | Qwen3.5-9B with vision | `qwen3.5-9b-vision` | ~6.1 GiB | Apache-2.0 | [unsloth/Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/3885219b6810b007914f3a7950a8d1b469d598a5) |
| Normal | Gemma 4 12B with vision | `gemma-4-12b-vision` | ~6.8 GiB | Apache-2.0 | [unsloth/gemma-4-12b-it-GGUF](https://huggingface.co/unsloth/gemma-4-12b-it-GGUF/tree/fc034cfff751157913579611efad8462ac1be606) |
| Large | Qwen3.8-27B with vision | `qwen3.8-27b-vision` | ~16.3 GiB | Apache-2.0 | [unsloth/Qwen3.8-27B-GGUF](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/tree/4af51b3542f775b0a8e4b310bfb3f17e01c306c9) |

**For graphics with 24 GB or more**

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | Qwen3.5-9B with vision | `qwen3.5-9b-vision` | ~6.1 GiB | Apache-2.0 | [unsloth/Qwen3.5-9B-GGUF](https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/tree/3885219b6810b007914f3a7950a8d1b469d598a5) |
| Normal | Gemma 4 12B with vision | `gemma-4-12b-vision` | ~6.8 GiB | Apache-2.0 | [unsloth/gemma-4-12b-it-GGUF](https://huggingface.co/unsloth/gemma-4-12b-it-GGUF/tree/fc034cfff751157913579611efad8462ac1be606) |
| Large | Qwen3.8-27B with vision | `qwen3.8-27b-vision` | ~16.3 GiB | Apache-2.0 | [unsloth/Qwen3.8-27B-GGUF](https://huggingface.co/unsloth/Qwen3.8-27B-GGUF/tree/4af51b3542f775b0a8e4b310bfb3f17e01c306c9) |

### Embedders (ELI's memory)

| Role | Model | Key | Size | Licence | Source (pinned revision) |
|---|---|---|---|---|---|
| Fast | nomic-embed-text v1.5 | `nomic-embed-text-v1.5` | ~0.1 GiB | Apache-2.0 | [nomic-ai/nomic-embed-text-v1.5-GGUF](https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF/tree/0188c9bf409793f810680a5a431e7b899c46104c) |
| Fast | BGE small (English) v1.5 | `bge-small-en-v1.5` | ~0.1 GiB | MIT | [unsloth/bge-small-en-v1.5-GGUF](https://huggingface.co/unsloth/bge-small-en-v1.5-GGUF/tree/395309658a295cc893b3aa279136ce84f472fc62) |
| Normal | EmbeddingGemma 2 | `embeddinggemma-2` | ~0.3 GiB | Apache-2.0 | [unsloth/embeddinggemma-2-GGUF](https://huggingface.co/unsloth/embeddinggemma-2-GGUF/tree/031f0d4b35536f69ab3509d4893c923264fcf253) |
| Normal | nomic-embed-text v2 | `nomic-embed-text-v2-moe` | ~0.3 GiB | Apache-2.0 | [nomic-ai/nomic-embed-text-v2-moe-GGUF](https://huggingface.co/nomic-ai/nomic-embed-text-v2-moe-GGUF/tree/ffbcf4c99e5d617dda10ec8c0e9f75754b0cbb80) |
| Large | Qwen3-Embedding 0.6B | `qwen3-embedding-0.6b` | ~0.6 GiB | Apache-2.0 | [Qwen/Qwen3-Embedding-0.6B-GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/tree/370f27d7550e0def9b39c1f16d3fbaa13aa67728) |

<!-- end of catalogue -->

---

## The asset release (`local-assets-v3.0`)

What `scripts/upload_github_asset_files.py` may publish from `models/` (`scripts/github_asset_manifest.py`):
the catalog's models whose licence lets ELI pass them on, and the embedder. Never a model under a
non-commercial, research or custom licence, and never what ELI made from the person's own voice or
conversations (cloned-voice recordings, the speaker profile, trained wake words, adapters). The voice
is never published there: it comes from its own pinned upstream. Restore with
`./RUN_ELI.sh --with-github-assets` or `scripts/restore_github_asset_files.py`.

---

## openWakeWord's feature models, replaced

openWakeWord's README calls its `embedding_model.onnx` Google's `speech_embedding/1` ("provided by
Google as a TFHub module under an Apache-2.0 license", "manually re-implemented"), and also puts "all of
the included pre-trained models" under CC BY-NC-SA 4.0. Rather than ship a file whose licence is in doubt,
ELI converts Google's own release (Apache-2.0, fetched from Kaggle Models with its sha256) and builds the
log-mel frontend from its definition (`packaging/wake_features.py`). On fixed audio ELI's pair gives what
openWakeWord's gave (the embeddings identical under ONNX Runtime's default optimisation, the log-mel
frames within 1.5e-5 dB), and a wake head trained on the old features scores the same clips within 1e-8
on the new (`tests/test_wakeword_training.py`).

---

## What ELI v3 does not use, and why

| What | Licence | Why it is not used |
|---|---|---|
| openWakeWord's pre-trained models (alexa, hey_jarvis, hey_marvin, hey_mycroft, timer, weather, and its melspectrogram and embedding models) | CC BY-NC-SA 4.0 | non-commercial; ELI trains its own head on its own feature models, and every build and install leaves all of them out |
| Coqui **XTTS-v2** | Coqui Public Model License | non-commercial; ELI had agreed to it on the user's behalf and fetched it wherever coqui-tts was installed. No engine of v3 any more: Qwen3-TTS clones voices |
| **Chatterbox** (Resemble AI) | MIT weights, but `chatterbox-tts` brings **pykakasi** (GPL-3.0) | no extra and no engine of v3 any more |
| **Qwen2.5-3B-Instruct** | Qwen Research License (non-commercial) | it was the portable package's starter by default; never again a starter or a published asset |
| The Piper voices (up to 3.0.172) | various, some CC BY-NC-SA | retired with piper-tts (GPL-3.0); a saved Piper voice maps to its nearest Kokoro voice |

---

## Style presets vs character impersonation (public releases)

ELI ships **five built-in style presets** (`char:calm`, `char:robotic`, `char:energetic`, `char:synthetic`, `char:refined`): Kokoro voices (Apache-2.0) + ffmpeg effects. We **do not** bundle neural clones or marketing labels for copyrighted characters (HAL 9000, JARVIS, Rick Sanchez, TARS, GLaDOS, etc.) in GitHub releases or installers — that would be legally unsafe and technically misleading (the old named presets used unshippable base voices and sounded identical anyway).

Users who want a specific timbre may:
- tune or add their own `char:<name>` preset in `config/voices/characters.json`, or
- use **local voice cloning** (Qwen3-TTS on a GPU, `CREATE_VOICE`) from **reference audio they have rights to use**.

Persona / communication-style commands change **wording**, not the TTS timbre.

---

## Maintainer release checklist

1. Attach **this file** to every model GitHub Release (`MODEL_LICENSES.md`).
2. Do not upload `--include-runtime` or `--include-venv` private data.
3. The default voice is Kokoro's `af_heart`; the voice's files come from their pinned upstream,
   never from an asset release.
4. A model added to a build or a package needs its entry in `eli/runtime/model_licences.py` (and its
   licence's text in `eli/runtime/licence_texts/` when no standard one fits), or the build stops.

Questions: **jaybridgeman0095@gmail.com**
