"""
Curated GGUF model download helper: an install-time menu only, not part of the inference path
(ELI loads whatever .gguf files exist in models_dir()), so a fresh install is not dead on arrival.

Downloads:
  * route through eli.core.netguard (offline-by-default is preserved; a deliberate
    user choice opens a scoped allow_network() window, nothing is persisted),
  * are resumable (HTTP Range), every part of a model published in parts,
  * are checked against each file's published SHA-256 and by the GGUF header before being accepted,
  * write the model's licence beside it (eli/runtime/model_licences),
  * require NO API key and NO extra pip dependency (stdlib urllib).

The chat models are offered by the owner's hardware tiers, each with where it would run on this machine
(`options`, `placement`, `recommend`): on the GPU, with a mixture of experts' experts in RAM, partly on
the processor, or not at all.

The catalog can be overridden/extended without touching code via a JSON file at
$ELI_MODEL_CATALOG or  <models_dir>/catalog.json  (same schema as CATALOG).

CLI:
    python -m eli.core.model_download --list
    python -m eli.core.model_download <key>          # e.g. qwen3.5-9b
    python -m eli.core.model_download --choose        # several, by hardware tier
    python -m eli.core.model_download --auto          # the one recommended for this machine
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from eli.core import netguard
from eli.core.paths import models_dir
from eli.utils.log import get_logger

log = get_logger(__name__)

# The models offered at setup, each read from its source at a pinned revision (its files' sizes and SHA-256,
# its licence, which allows a paid closed product), and checked to be one ELI's llama.cpp builds; each
# embedder was also checked to rank the passage that answers a question first, in more than one language.
# A chat model's `facts` are read from its own header by ELI's readers (core/gguf_sizes) and, for the memory
# its cache and working buffers take, by llama.cpp's simulation of a load (core/load_plan.simulate) at two
# contexts: what the setup judges each model by on a machine before anything is downloaded. Which are
# offered first for which machine, and in what role, is the tiers' (HARDWARE_TIERS).
_CHAT: List[Dict[str, Any]] = [{'key': 'qwen3.5-0.8b',
  'name': 'Qwen3.5-0.8B',
  'repo': 'unsloth/Qwen3.5-0.8B-GGUF',
  'revision': '6ab461498e2023f6e3c1baea90a8f0fe38ab64d0',
  'files': [{'path': 'Qwen3.5-0.8B-Q4_K_M.gguf',
             'size': 532517120,
             'sha256': 'bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517'}],
  'licence': 'Apache-2.0',
  'note': "Qwen's smallest model; offered as a quick vision model.",
  'facts': {'parameters': 752393024,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 312962304,
            'expert_bytes': 0,
            'output_bytes': 208592896,
            'input_bytes': 208588800,
            'kv_mb_base': 14.45,
            'kv_mb_per_token': 0.011742,
            'compute_mb': 508.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35'}},
 {'key': 'qwen3.5-2b',
  'name': 'Qwen3.5-2B',
  'repo': 'unsloth/Qwen3.5-2B-GGUF',
  'revision': 'f6d5376be1edb4d416d56da11e5397a961aca8ae',
  'files': [{'path': 'Qwen3.5-2B-Q4_K_M.gguf',
             'size': 1280835840,
             'sha256': 'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223'}],
  'licence': 'Apache-2.0',
  'note': "Qwen's small model: quick on any machine.",
  'facts': {'parameters': 1881825088,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 852688128,
            'expert_bytes': 0,
            'output_bytes': 417185792,
            'input_bytes': 417177600,
            'kv_mb_base': 14.45,
            'kv_mb_per_token': 0.011742,
            'compute_mb': 520.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35'}},
 {'key': 'gemma-4-e2b',
  'name': 'Gemma 4 E2B',
  'repo': 'unsloth/gemma-4-E2B-it-GGUF',
  'revision': '0314792d7f1f7e229411f620751375812bb9faf2',
  'files': [{'path': 'gemma-4-E2B-it-Q4_K_M.gguf',
             'size': 3106738272,
             'sha256': '740185b21d22ceb83a11c3aa62ad5842ef32c70f6096d756bbee85a1e4ec34b8'}],
  'licence': 'Apache-2.0',
  'note': 'Built for phones and laptops.',
  'facts': {'parameters': 4647450147,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 1222085728,
            'expert_bytes': 0,
            'output_bytes': 254025728,
            'input_bytes': 1841299456,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.017613,
            'compute_mb': 589.5,
            'trained_ctx': 131072,
            'architecture': 'gemma4'}},
 {'key': 'ministral-3-3b',
  'name': 'Ministral 3 3B',
  'repo': 'unsloth/Ministral-3-3B-Instruct-2512-GGUF',
  'revision': '7564922f37fa5bbb62b87f09a55c12f1f91d7a6a',
  'files': [{'path': 'Ministral-3-3B-Instruct-2512-Q4_K_M.gguf',
             'size': 2146497824,
             'sha256': 'fd46fc371ff0509bfa8657ac956b7de8534d7d9baaa4947975c0648c3aa397f4'}],
  'licence': 'Apache-2.0',
  'note': "The smallest of Mistral's Ministral 3 models.",
  'facts': {'parameters': 3429006336,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 1808302080,
            'expert_bytes': 0,
            'output_bytes': 330313728,
            'input_bytes': 330301440,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.101766,
            'compute_mb': 303.3,
            'trained_ctx': 262144,
            'architecture': 'mistral3'}},
 {'key': 'phi-4-mini',
  'name': 'Phi-4-mini-instruct',
  'repo': 'unsloth/Phi-4-mini-instruct-GGUF',
  'revision': '78eb92a46fc37e6b524df991ed9aca9bc6aa7b80',
  'files': [{'path': 'Phi-4-mini-instruct-Q4_K_M.gguf',
             'size': 2491874272,
             'sha256': '88c00229914083cd112853aab84ed51b87bdf6b9ce42f532d8c85c7c63b1730a'}],
  'licence': 'MIT',
  'note': "Microsoft's newest general small Phi: Phi-4-mini-reasoning is for maths, and Phi-4-mini-flash-reasoning's "
          'architecture is not one the bundled llama.cpp loads.',
  'facts': {'parameters': 3836021856,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 1979449344,
            'expert_bytes': 0,
            'output_bytes': 504173952,
            'input_bytes': 504161280,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.12525,
            'compute_mb': 432.0,
            'trained_ctx': 131072,
            'architecture': 'phi3'},
  'licence_text': 'MIT-Microsoft-Phi.txt'},
 {'key': 'qwen3.5-4b',
  'name': 'Qwen3.5-4B',
  'repo': 'unsloth/Qwen3.5-4B-GGUF',
  'revision': 'e87f176479d0855a907a41277aca2f8ee7a09523',
  'files': [{'path': 'Qwen3.5-4B-Q4_K_M.gguf',
             'size': 2740937888,
             'sha256': '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4'}],
  'licence': 'Apache-2.0',
  'note': "Qwen's newest small model.",
  'facts': {'parameters': 4205751296,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 2208487424,
            'expert_bytes': 0,
            'output_bytes': 521482240,
            'input_bytes': 521472000,
            'kv_mb_base': 37.69,
            'kv_mb_per_token': 0.031313,
            'compute_mb': 526.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35'}},
 {'key': 'gemma-4-e4b',
  'name': 'Gemma 4 E4B',
  'repo': 'unsloth/gemma-4-E4B-it-GGUF',
  'revision': 'bfc15c382204943c3a8fff0c750b94ae2364d7a3',
  'files': [{'path': 'gemma-4-E4B-it-Q4_K_M.gguf',
             'size': 4977171584,
             'sha256': '85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87'}],
  'licence': 'Apache-2.0',
  'note': 'Built for phones and laptops.',
  'facts': {'parameters': 7518069290,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 2591026496,
            'expert_bytes': 0,
            'output_bytes': 432549888,
            'input_bytes': 2315255808,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.054797,
            'compute_mb': 608.0,
            'trained_ctx': 131072,
            'architecture': 'gemma4'}},
 {'key': 'ministral-3-8b',
  'name': 'Ministral 3 8B',
  'repo': 'unsloth/Ministral-3-8B-Instruct-2512-GGUF',
  'revision': '3731507ec3e867db16d620f73e14d689125758f4',
  'files': [{'path': 'Ministral-3-8B-Instruct-2512-Q4_K_M.gguf',
             'size': 5198386720,
             'sha256': '5dbc3647eb563b9f8d3c70ec3d906cce84b86bb35c5e0b8a36e7df3937ab7174'}],
  'licence': 'Apache-2.0',
  'note': "Mistral's mid-sized Ministral 3.",
  'facts': {'parameters': 8489553920,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 4448092160,
            'expert_bytes': 0,
            'output_bytes': 440418304,
            'input_bytes': 301989888,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.133078,
            'compute_mb': 307.3,
            'trained_ctx': 262144,
            'architecture': 'mistral3'}},
 {'key': 'qwen3.5-9b',
  'name': 'Qwen3.5-9B',
  'repo': 'unsloth/Qwen3.5-9B-GGUF',
  'revision': '3885219b6810b007914f3a7950a8d1b469d598a5',
  'files': [{'path': 'Qwen3.5-9B-Q4_K_M.gguf',
             'size': 5680522464,
             'sha256': '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8'}],
  'licence': 'Apache-2.0',
  'note': 'The newest Qwen at this size: Qwen3.6 and Qwen3.8 start at 27B.',
  'facts': {'parameters': 8953803264,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 4263053312,
            'expert_bytes': 0,
            'output_bytes': 834371584,
            'input_bytes': 572129280,
            'kv_mb_base': 37.69,
            'kv_mb_per_token': 0.031313,
            'compute_mb': 544.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35'}},
 {'key': 'gemma-4-12b',
  'name': 'Gemma 4 12B',
  'repo': 'unsloth/gemma-4-12b-it-GGUF',
  'revision': 'fc034cfff751157913579611efad8462ac1be606',
  'files': [{'path': 'gemma-4-12b-it-Q4_K_M.gguf',
             'size': 7121861440,
             'sha256': '0a270ec9fe6b34f4a0d33992b6135117b484ebc4766ab76b51d4ae8c457e4c42'}],
  'licence': 'Apache-2.0',
  'note': "Google's mid-size Gemma 4.",
  'facts': {'parameters': 11907350576,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 6539789824,
            'expert_bytes': 0,
            'output_bytes': 566247424,
            'input_bytes': 566231040,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.328781,
            'compute_mb': 579.5,
            'trained_ctx': 262144,
            'architecture': 'gemma4'}},
 {'key': 'ministral-3-14b',
  'name': 'Ministral 3 14B',
  'repo': 'unsloth/Ministral-3-14B-Instruct-2512-GGUF',
  'revision': '9b948841b705cc11285ff274b84ba6c885908b19',
  'files': [{'path': 'Ministral-3-14B-Instruct-2512-Q4_K_M.gguf',
             'size': 8239067840,
             'sha256': '76ce697c065f2e40f1e8e958118b02cab38e2c10a6015f7d7908036a292dc8c8'}],
  'licence': 'Apache-2.0',
  'note': 'The largest Ministral 3.',
  'facts': {'parameters': 13506073600,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 7303168000,
            'expert_bytes': 0,
            'output_bytes': 550522880,
            'input_bytes': 377487360,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.156563,
            'compute_mb': 317.3,
            'trained_ctx': 262144,
            'architecture': 'mistral3'}},
 {'key': 'phi-4',
  'name': 'Phi-4',
  'repo': 'unsloth/phi-4-GGUF',
  'revision': '5110b7771e8166d5530e73346a15aea096a8cb99',
  'files': [{'path': 'phi-4-Q4_K_M.gguf',
             'size': 8890306112,
             'sha256': '01e1f25b3e6931054c6c2227b06f4969828434eebc299e8e171f55dab6814485'}],
  'licence': 'MIT',
  'note': "Microsoft's 14B Phi.",
  'facts': {'parameters': 14659507200,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 8176230400,
            'expert_bytes': 0,
            'output_bytes': 421498880,
            'input_bytes': 289013760,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.195703,
            'compute_mb': 257.3,
            'trained_ctx': 16384,
            'architecture': 'llama'},
  'licence_text': 'MIT-Microsoft-Phi.txt'},
 {'key': 'gpt-oss-20b',
  'name': 'gpt-oss-20b (mixture of experts)',
  'repo': 'unsloth/gpt-oss-20b-GGUF',
  'revision': 'd449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4',
  'files': [{'path': 'gpt-oss-20b-Q4_K_M.gguf',
             'size': 11624759488,
             'sha256': 'c27536640e410032865dc68781d80a08b98f8db5e93575919af8ccc0568aeb4f'}],
  'licence': 'Apache-2.0',
  'note': "OpenAI's open model: 21B in total, about 3.6B read per token.",
  'facts': {'parameters': 20914757184,
            'expert_parameters': 19116933120,
            'experts': 32,
            'experts_used': 4,
            'layer_bytes': 419367936,
            'expert_bytes': 10178887680,
            'output_bytes': 615340800,
            'input_bytes': 398154240,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.046969,
            'compute_mb': 443.4,
            'trained_ctx': 131072,
            'architecture': 'gpt-oss'}},
 {'key': 'inkling-2-mini',
  'name': 'Inkling 2 Mini (mixture of experts)',
  'repo': 'unsloth/Inkling-2-Mini-GGUF',
  'revision': '8078d149286eec7193795413b9e0643da6d11fa1',
  'files': [{'path': 'Inkling-2-Mini-UD-Q4_K_M.gguf',
             'size': 16610544608,
             'sha256': '78fcedcf93c5d1bfe83e225513b71392bb52259be0eaa5f8899c856a2e5834ae'}],
  'licence': 'Apache-2.0',
  'note': "Thinking Machines' Inkling 2, the smaller one.",
  'facts': {'parameters': 26070390272,
            'expert_parameters': 24461186048,
            'experts': 128,
            'experts_used': 8,
            'layer_bytes': 835673088,
            'expert_bytes': 14778650624,
            'output_bytes': 492134400,
            'input_bytes': 492106752,
            'kv_mb_base': 3.66,
            'kv_mb_per_token': 0.187875,
            'compute_mb': 796.9,
            'trained_ctx': 1048576,
            'architecture': 'inkling2_loop'}},
 {'key': 'gemma-4-26b-a4b',
  'name': 'Gemma 4 26B-A4B (mixture of experts)',
  'repo': 'unsloth/gemma-4-26B-A4B-it-GGUF',
  'revision': 'c099eb48e663fd284577b04978a94ffccb261841',
  'files': [{'path': 'gemma-4-26B-A4B-it-UD-Q4_K_M.gguf',
             'size': 16947541728,
             'sha256': 'f2c28b3dc4776931ac6f879e11f203dec637ea0f14267a86ec8f6165f63f293f'}],
  'licence': 'Apache-2.0',
  'note': '26B in total, about 4B read per token.',
  'facts': {'parameters': 25233142046,
            'expert_parameters': 22837989120,
            'experts': 128,
            'experts_used': 8,
            'layer_bytes': 1794315200,
            'expert_bytes': 14353054720,
            'output_bytes': 784347136,
            'input_bytes': 784334848,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.215274,
            'compute_mb': 562.0,
            'trained_ctx': 262144,
            'architecture': 'gemma4'}},
 {'key': 'qwen3.6-35b-a3b',
  'name': 'Qwen3.6-35B-A3B (mixture of experts)',
  'repo': 'unsloth/Qwen3.6-35B-A3B-GGUF',
  'revision': 'a483e9e6cbd595906af30beda3187c2663a1118c',
  'files': [{'path': 'Qwen3.6-35B-A3B-UD-Q4_K_M.gguf',
             'size': 22134528992,
             'sha256': 'ac0e2c1189e055faa36eff361580e79c5bd6f8e76bffb4ce547f167d53e31a61'}],
  'licence': 'Apache-2.0',
  'note': 'Mixture of experts: 35B in total, about 3B read per token, so it runs on an 8 GB card with its experts in '
          'RAM.',
  'facts': {'parameters': 34660610688,
            'expert_parameters': 32212254720,
            'experts': 256,
            'experts_used': 8,
            'layer_bytes': 1597483520,
            'expert_bytes': 19568525312,
            'output_bytes': 417185792,
            'input_bytes': 540344320,
            'kv_mb_base': 47.11,
            'kv_mb_per_token': 0.01957,
            'compute_mb': 516.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35moe'}},
 {'key': 'qwen3.8-27b',
  'name': 'Qwen3.8-27B',
  'repo': 'unsloth/Qwen3.8-27B-GGUF',
  'revision': '4af51b3542f775b0a8e4b310bfb3f17e01c306c9',
  'files': [{'path': 'Qwen3.8-27B-UD-Q4_K_M.gguf',
             'size': 16564259744,
             'sha256': '1bce504dfecd84153666928a41d8a66706f0158d3a317bc5196b72819d7dc529'}],
  'licence': 'Apache-2.0',
  'note': "Qwen's newest dense model.",
  'facts': {'parameters': 27320697856,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 14444128256,
            'expert_bytes': 0,
            'output_bytes': 1042964480,
            'input_bytes': 715161600,
            'kv_mb_base': 112.22,
            'kv_mb_per_token': 0.062625,
            'compute_mb': 546.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35'}},
 {'key': 'gemma-4-31b',
  'name': 'Gemma 4 31B',
  'repo': 'unsloth/gemma-4-31B-it-GGUF',
  'revision': 'c1ac76e99d5513b141e8adde7288b85c3f9c32ec',
  'files': [{'path': 'gemma-4-31B-it-Q4_K_M.gguf',
             'size': 18323733440,
             'sha256': '38bd64c852c4b460434cc7162fa9bdcf242faf86502581a754cb72956bb17f84'}],
  'licence': 'Apache-2.0',
  'note': "Google's largest Gemma 4.",
  'facts': {'parameters': 30697345596,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 17515153280,
            'expert_bytes': 0,
            'output_bytes': 792745984,
            'input_bytes': 792723456,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.861094,
            'compute_mb': 597.5,
            'trained_ctx': 262144,
            'architecture': 'gemma4'}},
 {'key': 'olmo-3.1-32b',
  'name': 'Olmo 3.1 32B',
  'repo': 'unsloth/Olmo-3.1-32B-Instruct-GGUF',
  'revision': '8560671d3678feb9071a684b7110b2df87b49473',
  'files': [{'path': 'Olmo-3.1-32B-Instruct-Q4_K_M.gguf',
             'size': 19482036256,
             'sha256': '4e671b2402c30c5fc1fea99d97af96332933a33db0d2c27c581537a815044795'}],
  'licence': 'Apache-2.0',
  'note': "AI2's fully open model: its data and training are published.",
  'facts': {'parameters': 32233522176,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 18768461824,
            'expert_bytes': 0,
            'output_bytes': 421188096,
            'input_bytes': 288800640,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.2505,
            'compute_mb': 268.4,
            'trained_ctx': 65536,
            'architecture': 'olmo2'}},
 {'key': 'gpt-oss-120b',
  'name': 'gpt-oss-120b (mixture of experts)',
  'repo': 'unsloth/gpt-oss-120b-GGUF',
  'revision': 'ff1a82da6ad466e32284fa3d2b86694db3204789',
  'files': [{'path': 'Q4_K_M/gpt-oss-120b-Q4_K_M-00001-of-00002.gguf',
             'size': 49630904192,
             'sha256': 'b1d7474caa92717b8a7f75e3c1d1006eb40f3bd3591522e5a2b095f36b12757d'},
            {'path': 'Q4_K_M/gpt-oss-120b-Q4_K_M-00002-of-00002.gguf',
             'size': 13137819360,
             'sha256': 'b7cc4f7dd8dfd252900d79ab462abc0ad4bf06e4bcf0e59e491b6625bfee36e6'}],
  'licence': 'Apache-2.0',
  'note': "OpenAI's larger open model: 117B in total, about 5B read per token.",
  'facts': {'parameters': 116829156672,
            'expert_parameters': 114701598720,
            'experts': 128,
            'experts_used': 4,
            'layer_bytes': 668878848,
            'expert_bytes': 61073326080,
            'output_bytes': 615340800,
            'input_bytes': 398154240,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.070453,
            'compute_mb': 443.4,
            'trained_ctx': 131072,
            'architecture': 'gpt-oss'}},
 {'key': 'qwen3.5-122b-a10b',
  'name': 'Qwen3.5-122B-A10B (mixture of experts)',
  'repo': 'unsloth/Qwen3.5-122B-A10B-GGUF',
  'revision': '51eab4d59d53f573fb9206cb3ce613f1d0aa392b',
  'files': [{'path': 'Q4_K_M/Qwen3.5-122B-A10B-Q4_K_M-00001-of-00003.gguf',
             'size': 10943552,
             'sha256': '467c9bd92ea518539cf75bf5a5fbfbd35e9a0b40d766ccaa67bf120e12041df3'},
            {'path': 'Q4_K_M/Qwen3.5-122B-A10B-Q4_K_M-00002-of-00003.gguf',
             'size': 49968146912,
             'sha256': '90db14846413aebdac365b57206441437cac5f7e5037d94b325f0167f902e6e7'},
            {'path': 'Q4_K_M/Qwen3.5-122B-A10B-Q4_K_M-00003-of-00003.gguf',
             'size': 26557874144,
             'sha256': 'e3c24b8ebec070bb4f69ea0aca25a16531da7440cd515529953e046882901f97'}],
  'licence': 'Apache-2.0',
  'note': '122B in total, 10B read per token: the strongest open model here for a large machine.',
  'facts': {'parameters': 122111526912,
            'expert_parameters': 115964116992,
            'experts': 256,
            'experts_used': 8,
            'layer_bytes': 5028016128,
            'expert_bytes': 70061654016,
            'output_bytes': 625778688,
            'input_bytes': 810516480,
            'kv_mb_base': 111.79,
            'kv_mb_per_token': 0.023484,
            'compute_mb': 526.3,
            'trained_ctx': 262144,
            'architecture': 'qwen35moe'}},
 {'key': 'mistral-small-4-119b',
  'name': 'Mistral Small 4 119B (mixture of experts)',
  'repo': 'unsloth/Mistral-Small-4-119B-2603-GGUF',
  'revision': 'bd93c721735aa32c035c0f19e738cb3371fd56ff',
  'files': [{'path': 'UD-Q4_K_M/Mistral-Small-4-119B-2603-UD-Q4_K_M-00001-of-00003.gguf',
             'size': 7875616,
             'sha256': 'fd3cc46082e4e64eb623eea4611b02583d1de4c20a59411bf1820925d5117dfe'},
            {'path': 'UD-Q4_K_M/Mistral-Small-4-119B-2603-UD-Q4_K_M-00002-of-00003.gguf',
             'size': 49299298464,
             'sha256': 'f357d8dc029824fa4515ae60d7a8b7e108546763614f16c00a1b4ea0cd94145c'},
            {'path': 'UD-Q4_K_M/Mistral-Small-4-119B-2603-UD-Q4_K_M-00003-of-00003.gguf',
             'size': 24456006464,
             'sha256': '9dc960d67fb1ef23029d24878b4cf6c63b743ab26cf9137402549591bd770c50'}],
  'licence': 'Apache-2.0',
  'note': "Mistral's newest open generation: 119B in total, a few experts read per token.",
  'facts': {'parameters': 118972826624,
            'expert_parameters': 115964116992,
            'experts': 128,
            'experts_used': 4,
            'layer_bytes': 2112344064,
            'expert_bytes': 70632079360,
            'output_bytes': 440418304,
            'input_bytes': 570425344,
            'kv_mb_base': -0.01,
            'kv_mb_per_token': 0.022017,
            'compute_mb': 307.3,
            'trained_ctx': 1048576,
            'architecture': 'mistral4'}}]

# The embedders for ELI's memory, by role. `prompts` are what each was trained to have before a question and
# before a stored passage, from its model card (memory/vector_store reads them for the file it loads).
_EMBEDDERS: List[Dict[str, Any]] = [{'key': 'nomic-embed-text-v1.5',
  'name': 'nomic-embed-text v1.5',
  'repo': 'nomic-ai/nomic-embed-text-v1.5-GGUF',
  'revision': '0188c9bf409793f810680a5a431e7b899c46104c',
  'files': [{'path': 'nomic-embed-text-v1.5.Q4_K_M.gguf',
             'size': 84106624,
             'sha256': 'd4e388894e09cf3816e8b0896d81d265b55e7a9fff9ab03fe8bf4ef5e11295ac'}],
  'licence': 'Apache-2.0',
  'role': 'fast',
  'note': "English; tiny and quick. ELI's memory has used it from the start.",
  'prompts': ['search_query: ', 'search_document: '],
  'licence_key': 'nomic-embed-text-v1.5'},
 {'key': 'bge-small-en-v1.5',
  'name': 'BGE small (English) v1.5',
  'repo': 'unsloth/bge-small-en-v1.5-GGUF',
  'revision': '395309658a295cc893b3aa279136ce84f472fc62',
  'files': [{'path': 'bge-small-en-v1.5-f16.gguf',
             'size': 67582560,
             'sha256': 'c5d2302edc429f679642433b9f96dd217799727a06e675abef3b40a79f5e1589'}],
  'licence': 'MIT',
  'role': 'fast',
  'note': 'English; the smallest.',
  'licence_text': 'MIT-BAAI-FlagEmbedding.txt',
  'prompts': ['Represent this sentence for searching relevant passages: ', '']},
 {'key': 'embeddinggemma-2',
  'name': 'EmbeddingGemma 2',
  'repo': 'unsloth/embeddinggemma-2-GGUF',
  'revision': '031f0d4b35536f69ab3509d4893c923264fcf253',
  'files': [{'path': 'embeddinggemma-2-Q8_0.gguf',
             'size': 309855520,
             'sha256': '6f1bd4ac6c5df7444f9cca7ca36cafe6cfa34cd6f49fefb1e0b4be8143aed8bc'}],
  'licence': 'Apache-2.0',
  'role': 'normal',
  'note': "Google's: many languages.",
  'prompts': ['task: search result | query: ', 'title: none | text: ']},
 {'key': 'nomic-embed-text-v2-moe',
  'name': 'nomic-embed-text v2 (mixture of experts)',
  'repo': 'nomic-ai/nomic-embed-text-v2-moe-GGUF',
  'revision': 'ffbcf4c99e5d617dda10ec8c0e9f75754b0cbb80',
  'files': [{'path': 'nomic-embed-text-v2-moe.Q4_K_M.gguf',
             'size': 344120288,
             'sha256': 'b5fb2811647b8ef461519a68a3bf67014a84a66a130c8a2af9413ff9f06d3f22'}],
  'licence': 'Apache-2.0',
  'role': 'normal',
  'note': 'Many languages.',
  'prompts': ['search_query: ', 'search_document: ']},
 {'key': 'qwen3-embedding-0.6b',
  'name': 'Qwen3-Embedding 0.6B',
  'repo': 'Qwen/Qwen3-Embedding-0.6B-GGUF',
  'revision': '370f27d7550e0def9b39c1f16d3fbaa13aa67728',
  'files': [{'path': 'Qwen3-Embedding-0.6B-Q8_0.gguf',
             'size': 639150592,
             'sha256': '06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439'}],
  'licence': 'Apache-2.0',
  'role': 'large',
  'note': 'Many languages; the most capable here.',
  'prompts': ['Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:', '']}]
# Vision: a chat model that reads images, with its projector from the model's own repository. The two are
# kept in a folder of their own under models/vision, where perception/vision pairs them, the projector named
# after the model so the pairing does not rest on the folder.
_VISION: List[Dict[str, Any]] = [{'key': 'qwen3.5-0.8b-vision',
  'name': 'Qwen3.5-0.8B with vision',
  'model': 'qwen3.5-0.8b',
  'projector': {'repo': 'unsloth/Qwen3.5-0.8B-GGUF',
                'revision': '6ab461498e2023f6e3c1baea90a8f0fe38ab64d0',
                'path': 'mmproj-F16.gguf',
                'size': 204987232,
                'sha256': '56e4c6cfe73b0c82e3e82bc518d7591997e61d81f723fc41a586f4fa69ea2453'}},
 {'key': 'qwen3.5-2b-vision',
  'name': 'Qwen3.5-2B with vision',
  'model': 'qwen3.5-2b',
  'projector': {'repo': 'unsloth/Qwen3.5-2B-GGUF',
                'revision': 'f6d5376be1edb4d416d56da11e5397a961aca8ae',
                'path': 'mmproj-F16.gguf',
                'size': 668227264,
                'sha256': '7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7'}},
 {'key': 'qwen3.5-4b-vision',
  'name': 'Qwen3.5-4B with vision',
  'model': 'qwen3.5-4b',
  'projector': {'repo': 'unsloth/Qwen3.5-4B-GGUF',
                'revision': 'e87f176479d0855a907a41277aca2f8ee7a09523',
                'path': 'mmproj-F16.gguf',
                'size': 672423616,
                'sha256': 'cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864'}},
 {'key': 'gemma-4-e4b-vision',
  'name': 'Gemma 4 E4B with vision',
  'model': 'gemma-4-e4b',
  'projector': {'repo': 'unsloth/gemma-4-E4B-it-GGUF',
                'revision': 'bfc15c382204943c3a8fff0c750b94ae2364d7a3',
                'path': 'mmproj-F16.gguf',
                'size': 990372672,
                'sha256': 'ddf46c21d7078e95338cfc22306b19b276a29a5ad089023449dd54d4b6170a51'}},
 {'key': 'qwen3.5-9b-vision',
  'name': 'Qwen3.5-9B with vision',
  'model': 'qwen3.5-9b',
  'projector': {'repo': 'unsloth/Qwen3.5-9B-GGUF',
                'revision': '3885219b6810b007914f3a7950a8d1b469d598a5',
                'path': 'mmproj-F16.gguf',
                'size': 918166080,
                'sha256': 'f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f'}},
 {'key': 'gemma-4-12b-vision',
  'name': 'Gemma 4 12B with vision',
  'model': 'gemma-4-12b',
  'projector': {'repo': 'unsloth/gemma-4-12b-it-GGUF',
                'revision': 'fc034cfff751157913579611efad8462ac1be606',
                'path': 'mmproj-F16.gguf',
                'size': 175115840,
                'sha256': '91f086971e56d7a7d8d39e271873fccdb49541bd259d6e02c401a4f1cb7a219e'}},
 {'key': 'qwen3.8-27b-vision',
  'name': 'Qwen3.8-27B with vision',
  'model': 'qwen3.8-27b',
  'projector': {'repo': 'unsloth/Qwen3.8-27B-GGUF',
                'revision': '4af51b3542f775b0a8e4b310bfb3f17e01c306c9',
                'path': 'mmproj-F16.gguf',
                'size': 927607488,
                'sha256': 'cbb841a9ee0636b2ec172f5bb8df2ea8dfeb01e90fe7c6126581d662a0b4e43e'}}]

# The roles a tier offers its models in.
ROLES: Dict[str, str] = {"fast": "Fast", "normal": "Normal", "large": "Large"}
ROLE_WORDS: Dict[str, str] = {"fast": "quick replies", "normal": "the everyday choice",
                              "large": "a bigger model, or a mixture of experts"}

# The owner's hardware tiers. A machine whose graphics share its RAM, or that has none (the processor,
# integrated graphics, a Mac with Apple silicon), is in t0, by its RAM; one with graphics memory of its own
# is in the tier its GPUs' free memory together falls in, as llama.cpp splits a model across them. Each tier
# offers its chat and vision models by role; a tier says what is offered first and recommended, never what
# may be chosen.
HARDWARE_TIERS: List[Dict[str, Any]] = [
    {"key": "t0", "label": "no graphics card of its own (the processor, integrated graphics, a Mac)",
     "own_gpu": False, "up_to_gb": None,
     "chat": {"fast": ["qwen3.5-2b", "gemma-4-e2b"], "normal": ["qwen3.5-4b", "phi-4-mini", "ministral-3-3b"],
              "large": ["gpt-oss-20b", "qwen3.6-35b-a3b"]},
     "vision": {"fast": ["qwen3.5-0.8b-vision"], "normal": ["qwen3.5-2b-vision"], "large": ["qwen3.5-4b-vision"]}},
    {"key": "t1", "label": "a graphics card with up to 4 GB", "own_gpu": True, "up_to_gb": 4,
     "chat": {"fast": ["qwen3.5-2b", "gemma-4-e2b"], "normal": ["qwen3.5-4b", "phi-4-mini"],
              "large": ["qwen3.6-35b-a3b", "gpt-oss-20b"]},
     "vision": {"fast": ["qwen3.5-0.8b-vision", "qwen3.5-2b-vision"], "normal": ["qwen3.5-4b-vision"],
                "large": ["gemma-4-e4b-vision"]}},
    {"key": "t2", "label": "graphics with 4 to 12 GB", "own_gpu": True, "up_to_gb": 12,
     "chat": {"fast": ["qwen3.5-4b", "gemma-4-e4b"], "normal": ["qwen3.5-9b", "ministral-3-8b", "gemma-4-12b"],
              "large": ["qwen3.6-35b-a3b", "gpt-oss-20b", "phi-4"]},
     "vision": {"fast": ["qwen3.5-2b-vision"], "normal": ["qwen3.5-4b-vision", "gemma-4-e4b-vision"],
                "large": ["qwen3.5-9b-vision", "gemma-4-12b-vision"]}},
    {"key": "t3", "label": "graphics with 12 to 24 GB", "own_gpu": True, "up_to_gb": 24,
     "chat": {"fast": ["qwen3.5-9b", "gpt-oss-20b"], "normal": ["ministral-3-14b", "phi-4", "qwen3.8-27b"],
              "large": ["qwen3.6-35b-a3b", "gemma-4-26b-a4b", "inkling-2-mini"]},
     "vision": {"fast": ["qwen3.5-4b-vision"], "normal": ["qwen3.5-9b-vision", "gemma-4-12b-vision"],
                "large": ["qwen3.8-27b-vision"]}},
    {"key": "t4", "label": "graphics with 24 GB or more", "own_gpu": True, "up_to_gb": None,
     "chat": {"fast": ["qwen3.6-35b-a3b", "gpt-oss-20b"], "normal": ["qwen3.8-27b", "gemma-4-31b", "olmo-3.1-32b"],
              "large": ["gpt-oss-120b", "qwen3.5-122b-a10b", "mistral-small-4-119b"]},
     "vision": {"fast": ["qwen3.5-9b-vision"], "normal": ["gemma-4-12b-vision"], "large": ["qwen3.8-27b-vision"]}},
]

# The embedders by role, the same on every machine (the largest is well under a gigabyte); the default is the
# one ELI's memory has used from the start, so a memory built with it is not made again.
EMBEDDER_ROLES: Dict[str, List[str]] = {"fast": ["nomic-embed-text-v1.5", "bge-small-en-v1.5"],
                                        "normal": ["embeddinggemma-2", "nomic-embed-text-v2-moe"],
                                        "large": ["qwen3-embedding-0.6b"]}
EMBEDDER_DEFAULT = "nomic-embed-text-v1.5"


def _pinned(raw: Dict[str, Any]) -> Dict[str, Any]:
    """A catalogue entry with what every caller reads: each file's URL at its revision, the first file's
    name and URL (a model in parts loads from its first), the size in decimal GB and its source."""
    e = dict(raw)
    base = f"https://huggingface.co/{e['repo']}/resolve/{e['revision']}/"
    e["files"] = [{**f, "filename": os.path.basename(f["path"]), "url": base + f["path"]} for f in e["files"]]
    e["filename"] = e["files"][0]["filename"]
    e["url"] = e["files"][0]["url"]
    e["size_gb"] = round(sum(f["size"] for f in e["files"]) / 1e9, 2)
    e["source"] = f"https://huggingface.co/{e['repo']} (revision {e['revision']})"
    return e


CATALOG: List[Dict[str, Any]] = [{**_pinned(r), "kind": "chat"} for r in _CHAT]
EMBEDDERS: List[Dict[str, Any]] = [{**_pinned(r), "kind": "embedder", "subdir": "embeddings"} for r in _EMBEDDERS]

_QUANT = re.compile(r"-(?:UD-)?(?:I?Q\d\w*|MXFP4\w*|F16|BF16)$", re.I)


def _vision_entry(raw: Dict[str, Any]) -> Dict[str, Any]:
    """A vision model: its chat model's files and its projector, in models/vision/<key>, the projector named
    after the model ("mmproj-Qwen3.5-4B-F16.gguf"); judged by its model's facts with the projector added."""
    model = next(e for e in CATALOG if e["key"] == raw["model"])
    proj = raw["projector"]
    stem = _QUANT.sub("", model["filename"][: -len(".gguf")])
    kind = os.path.basename(proj["path"])[: -len(".gguf")].split("-")[-1]
    pfile = {"path": proj["path"], "size": proj["size"], "sha256": proj["sha256"],
             "filename": f"mmproj-{stem}-{kind}.gguf",
             "url": f"https://huggingface.co/{proj['repo']}/resolve/{proj['revision']}/{proj['path']}"}
    files = list(model["files"]) + [pfile]
    facts = dict(model.get("facts") or {})
    facts["layer_bytes"] = float(facts.get("layer_bytes") or 0) + proj["size"]
    return {"key": raw["key"], "kind": "vision", "name": raw["name"], "model": model["key"], "repo": model["repo"],
            "revision": model["revision"], "licence": model["licence"], "licence_text": model.get("licence_text", ""),
            "note": model.get("note", ""), "files": files, "filename": model["filename"], "url": model["url"],
            "size_gb": round(sum(f["size"] for f in files) / 1e9, 2), "subdir": f"vision/{raw['key']}",
            "source": f"{model['source']}; projector https://huggingface.co/{proj['repo']} "
                      f"(revision {proj['revision']})",
            "facts": facts}


VISION_MODELS: List[Dict[str, Any]] = [_vision_entry(r) for r in _VISION]


def _find(entries: List[Dict[str, Any]], key: str) -> Optional[Dict[str, Any]]:
    key = str(key or "").strip().lower()
    return next((e for e in entries if str(e.get("key", "")).lower() == key), None)


def chosen_embedder() -> Dict[str, Any]:
    """The embedder ELI's memory uses: the one chosen at setup (its file named by the embedder_model_path
    setting), else the default."""
    name = ""
    try:
        from eli.core.runtime_settings import load_settings
        name = os.path.basename(str((load_settings() or {}).get("embedder_model_path") or ""))
    except Exception:
        log.debug("model_download: settings unread; the default embedder", exc_info=True)
    return next((e for e in EMBEDDERS if e["filename"] == name), None) or _find(EMBEDDERS, EMBEDDER_DEFAULT)


def embedder_prompts(path: Any) -> Optional[tuple]:
    """(before a question, before a stored passage) for a catalogue embedder's file; None for any other."""
    name = os.path.basename(str(path or ""))
    e = next((e for e in EMBEDDERS if e["filename"] == name), None)
    return tuple(e["prompts"]) if e else None


def _aux_embedder() -> Dict[str, Any]:
    return {**chosen_embedder(), "key": "embedder", "required": True}


# Auxiliary models (not the chat model): the embedder ELI's memory needs, under the key "embedder" (the one
# chosen, as chosen_embedder says). Vision is chosen at setup or in the app, not fetched unasked.
AUX_MODELS: List[Dict[str, Any]] = [{**_find(EMBEDDERS, EMBEDDER_DEFAULT), "key": "embedder", "required": True}]


def list_aux(required_only: bool = False) -> List[Dict[str, Any]]:
    """Auxiliary (non-chat) models: the embedder ELI's memory uses."""
    return [_aux_embedder()]


def get_aux(key: str) -> Optional[Dict[str, Any]]:
    if str(key or "").strip().lower() == "embedder":
        return _aux_embedder()
    return _find(EMBEDDERS, key) or _find(VISION_MODELS, key)


def download_aux(required_only: bool = True,
                 progress_cb: Optional[Callable[[int, int], None]] = None,
                 timeout: float = 60.0) -> List[Dict[str, Any]]:
    """Fetch the embedder ELI's memory uses. Returns one result dict per model. Idempotent — already-present
    files are skipped. Used by the installer + `--auto` so a fresh install has the embedder without a manual
    step."""
    return [download_model(e, progress_cb=progress_cb, timeout=timeout) for e in list_aux(required_only)]


def aux_asset_path(key: str = "embedder") -> Path:
    """Resolved on-disk path for a catalogued auxiliary model (embedder → models/embeddings/)."""
    e = get_aux(key)
    if not e:
        return models_dir() / "unknown.gguf"
    sub = str(e.get("subdir") or "").strip()
    return (models_dir() / sub / e["filename"]) if sub else models_dir() / str(e.get("filename") or "")


def aux_status(key: str = "embedder") -> Dict[str, Any]:
    """Presence + size for the wizard/installer UI."""
    e = get_aux(key)
    if not e:
        return {"ok": False, "key": key, "error": f"unknown aux key: {key!r}"}
    path = aux_asset_path(key)
    present = is_valid_gguf(path)
    out: Dict[str, Any] = {
        "ok": present,
        "key": key,
        "name": e.get("name"),
        "path": str(path),
        "size_gib_estimate": _fmt_size_gib(e.get("size_gb")),
    }
    if present:
        try:
            from eli.core.mem_units import file_size_gib
            nbytes = path.stat().st_size
            out["size_mib"] = round(nbytes / (1024 * 1024), 1)
            out["size_gib_actual"] = round(file_size_gib(path), 2)
        except Exception:
            pass
    return out

_GGUF_MAGIC = b"GGUF"
_CHUNK = 1024 * 256  # 256 KiB
_GIB = 1024 ** 3


def _as_gib(size_gb_decimal: Any) -> float:
    """Decimal GB (the catalog's estimates) to binary GiB for display. Catalog-only: live-measured
    sizes are already GiB (mem_units.file_size_gib)."""
    try:
        return float(size_gb_decimal) * 1_000_000_000 / _GIB
    except Exception:
        return 0.0


def _fmt_size_gib(size_gb_decimal: Any) -> str:
    """Display string like '~4.1 GiB' (or '~? GiB' when unknown)."""
    try:
        return f"~{_as_gib(float(size_gb_decimal)):.1f} GiB"
    except (TypeError, ValueError):
        return "~? GiB"


# ── Catalog access ──
def _load_override_catalog() -> List[Dict[str, Any]]:
    candidates = []
    env = os.environ.get("ELI_MODEL_CATALOG")
    if env:
        candidates.append(Path(env).expanduser())
    try:
        candidates.append(models_dir() / "catalog.json")
    except Exception:
        pass
    for p in candidates:
        try:
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, list) and data:
                    return [dict(x) for x in data if isinstance(x, dict)]
        except Exception:
            continue
    return []


def list_catalog() -> List[Dict[str, Any]]:
    """Return the catalog (override file wins over the built-in list)."""
    override = _load_override_catalog()
    return override or list(CATALOG)


def get_entry(key: str) -> Optional[Dict[str, Any]]:
    """A chat model, an embedder or a vision model, by its key."""
    return _find(list_catalog(), key) or _find(EMBEDDERS, key) or _find(VISION_MODELS, key)


# ── This machine and each model ──
# Where a model would run here, judged before it is downloaded, from its facts and the free memory:
#   gpu             every layer on the GPUs (the fastest)
#   experts_in_ram  a mixture of experts with its layers on the GPUs and its experts in RAM, as the load
#                   planner places one a card cannot hold (a 35B-A3B on an 8 GB card)
#   split           part on the GPUs, the rest on the processor (slower)
#   shared          in the RAM the processor and integrated graphics share (a Mac, an integrated GPU)
#   cpu             on the processor, in RAM (slower still; the only way on a machine without a GPU)
#   too_big         more than this machine's free memory holds
# The real placement is the load planner's once the file is here (core/load_plan.plan).
PLACEMENT_WORDS = {
    "gpu": "runs on your GPU",
    "experts_in_ram": "runs on your GPU with its experts in RAM",
    "split": "runs partly on your GPU, partly in RAM (slower)",
    "shared": "runs in the memory your processor and graphics share",
    "cpu": "runs on the processor (slower)",
    "too_big": "needs more memory than this machine has free",
}


def machine() -> Dict[str, float]:
    """The memory this machine gives a model, in bytes, by ELI's own rules: the GPUs' free memory together
    less what llama.cpp was measured keeping beside a load here (hardware_profile.vram_reserve_mb; 0 when
    it has no GPU or its GPU shares the RAM), and the share of the free RAM a model may take (the loader's
    cpu_ram_budget_mb), with whether a GPU shares the RAM."""
    try:
        from eli.core.hardware_profile import cpu_ram_budget_mb, detect_hardware, vram_reserve_mb
        hp = detect_hardware()
    except Exception:
        log.debug("model_download: hardware not read", exc_info=True)
        return {"gpu": 0.0, "ram": 0.0, "shared": False}
    shared = bool(getattr(hp, "gpu_integrated", False))
    gpus = [g for g in (getattr(hp, "gpus", None) or []) if isinstance(g, dict)]
    free_mb = sum(float(g.get("free_mb") or g.get("free_vram_mb") or 0) for g in gpus) or float(hp.free_vram_mb or 0)
    gpu_mb = 0.0 if (shared or not hp.has_gpu) else max(0.0, free_mb - vram_reserve_mb() * max(1, len(gpus)))
    return {"gpu": gpu_mb * 2 ** 20, "ram": float(cpu_ram_budget_mb(float(hp.available_ram_gb or 0))) * 2 ** 20,
            "shared": shared}


def _context_needed(facts: Dict[str, Any]) -> int:
    """The context a model must hold for ELI: its own prompt (startup_hardware_optimizer), within what
    the model was trained on."""
    try:
        from eli.core.startup_hardware_optimizer import prompt_floor_tokens
        floor = int(prompt_floor_tokens() or 0)
    except Exception:
        floor = 0
    trained = int(facts.get("trained_ctx") or 0)
    return min(floor, trained) if floor and trained else floor or trained


def _cache_bytes(facts: Dict[str, Any], ctx: int, kind: str = "f16") -> float:
    """The cache at `ctx` tokens in bytes: llama.cpp's own figure (simulated with an f16 cache), scaled to
    `kind` as the planner quantizes it when memory is short."""
    mb = float(facts.get("kv_mb_base") or 0) + float(facts.get("kv_mb_per_token") or 0) * ctx
    if kind != "f16":
        from eli.core.gguf_sizes import bytes_per_element
        mb *= bytes_per_element(kind) / bytes_per_element("f16")
    return mb * 2 ** 20


def placement(entry: Dict[str, Any], mach: Optional[Dict[str, float]] = None) -> str:
    """Where `entry` would run on this machine (PLACEMENT_WORDS)."""
    f = entry.get("facts") or {}
    if not f:
        return ""
    mach = mach or machine()
    gpu, ram = float(mach.get("gpu") or 0), float(mach.get("ram") or 0)
    layers = float(f.get("layer_bytes") or 0) + float(f.get("output_bytes") or 0)
    experts, embed = float(f.get("expert_bytes") or 0), float(f.get("input_bytes") or 0)
    work = float(f.get("compute_mb") or 0) * 2 ** 20
    ctx = _context_needed(f)
    for kind in ("f16", "q8_0"):           # the planner's own order: the cache made smaller only when needed
        cache = _cache_bytes(f, ctx, kind)
        if gpu and layers + experts + cache + work <= gpu and embed <= ram:
            return "gpu"
        if gpu and experts and layers + cache + work <= gpu and experts + embed <= ram:
            return "experts_in_ram"
    cache = _cache_bytes(f, ctx, "q8_0")
    total = layers + experts + embed + cache + work
    if gpu and total <= gpu + ram:
        return "split"
    if total > ram:
        return "too_big"
    return "shared" if mach.get("shared") else "cpu"


def machine_tier(mach: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """The owner's hardware tier this machine is in: t0 without graphics memory of its own, else by its
    GPUs' free memory."""
    mach = mach or machine()
    gb = float(mach.get("gpu") or 0) / 1e9
    if not gb:
        return HARDWARE_TIERS[0]
    for t in HARDWARE_TIERS[1:]:
        if t["up_to_gb"] is None or gb <= t["up_to_gb"]:
            return t
    return HARDWARE_TIERS[-1]


def tier_picks(tier: Dict[str, Any], kind: str = "chat") -> List[tuple]:
    """[(role, entry)] a tier offers for `kind` ("chat" or "vision"), by role and in the tier's order."""
    pool = list_catalog() if kind == "chat" else VISION_MODELS
    out = []
    for role in ROLES:
        for key in (tier.get(kind) or {}).get(role, []):
            e = _find(pool, key)
            if e:
                out.append((role, e))
    return out


def _active_bytes(entry: Dict[str, Any]) -> float:
    """What a token reads: every layer of a dense model; of a mixture of experts, its layers and the share
    of its experts each token goes through."""
    f = entry.get("facts") or {}
    share = (float(f.get("experts_used") or 0) / float(f["experts"])) if f.get("experts") else 0.0
    return float(f.get("layer_bytes") or 0) + float(f.get("output_bytes") or 0) + float(f.get("expert_bytes") or 0) * share


def _capability(entry: Dict[str, Any]) -> float:
    """How much of a model computes: its layers, experts and output, not its input embeddings (Gemma's
    per-layer embeddings make its "E2B" a 5B by parameters and a 2B by what it computes)."""
    f = entry.get("facts") or {}
    return float(f.get("layer_bytes") or 0) + float(f.get("expert_bytes") or 0) + float(f.get("output_bytes") or 0)


def _best(picks: List[tuple], here: Dict[str, str]) -> Optional[Dict[str, Any]]:
    """Of a tier's picks, the one to recommend: the most capable (_capability) that runs on the GPU,
    whole or with its experts in RAM; else, of those that run here at all, the most capable that reads no more
    per token than the tier's normal picks do (on the processor, the reading is what a reply waits on, so a
    mixture of experts can be both larger and as quick); else the smallest that runs."""
    entries = [e for _, e in picks if e.get("facts")]
    on_gpu = [e for e in entries if here.get(e["key"]) in ("gpu", "experts_in_ram")]
    if on_gpu:
        return max(on_gpu, key=_capability)
    runs = [e for e in entries if here.get(e["key"]) in ("split", "shared", "cpu")]
    normal = [_active_bytes(e) for r, e in picks if r == "normal" and e in runs]
    if runs:
        limit = max(normal) if normal else min(_active_bytes(e) for e in runs)
        quick = [e for e in runs if _active_bytes(e) <= limit]
        return max(quick, key=_capability)
    return None


def recommend(mach: Optional[Dict[str, float]] = None, kind: str = "chat") -> Optional[Dict[str, Any]]:
    """The chat model to recommend on this machine, from its tier's picks (_best), and when none of them runs
    here the smallest of every model that does; the vision model, its tier's first normal pick that fits."""
    mach = mach or machine()
    picks = tier_picks(machine_tier(mach), kind)
    here = {e["key"]: placement(e, mach) for _, e in picks}
    if kind == "vision":
        # a second model, loaded in turn with the chat model: the tier's everyday pick, not the largest
        fits = [(r, e) for r, e in picks if here[e["key"]] != "too_big"]
        return next((e for r, e in fits if r == "normal"), None) or next((e for _, e in fits), None)
    best = _best(picks, here)
    if best or kind != "chat":
        return best
    runs = [e for e in list_catalog() if e.get("facts") and placement(e, mach) != "too_big"]
    return min(runs, key=lambda e: float(e.get("size_gb") or 0)) if runs else None


def options(mach: Optional[Dict[str, float]] = None, kind: str = "chat") -> List[Dict[str, Any]]:
    """Every chat (or vision) model as the setup offers it, by tier (the machine's own first, then the others
    from the smallest) and within a tier by role: {"tier", "role", "entry", "placement", "words",
    "recommended"}. A model a tier and an earlier one both offer is shown once, under the first."""
    mach = mach or machine()
    mine = machine_tier(mach)
    best = recommend(mach, kind)
    order = [mine] + [t for t in HARDWARE_TIERS if t["key"] != mine["key"]]
    out: List[Dict[str, Any]] = []
    shown = set()
    for tier in order:
        for role, e in tier_picks(tier, kind):
            if e["key"] in shown:
                continue
            shown.add(e["key"])
            where = placement(e, mach)
            out.append({"tier": tier["key"], "role": role, "entry": e, "placement": where,
                        "words": PLACEMENT_WORDS.get(where, ""),
                        "recommended": bool(best and e.get("key") == best.get("key"))})
    return out


def embedder_options() -> List[Dict[str, Any]]:
    """The embedders by role: {"role", "entry", "recommended"}, the one in use (or the default) recommended."""
    now = chosen_embedder()
    return [{"role": role, "entry": e, "recommended": e["key"] == now["key"]}
            for role, keys in EMBEDDER_ROLES.items() for e in (_find(EMBEDDERS, k) for k in keys) if e]


def tier_label(key: str) -> str:
    return next((t["label"] for t in HARDWARE_TIERS if t["key"] == key), key)


CATALOGUE_DOC_START = "<!-- catalogue: written by eli.core.model_download.catalogue_markdown -->"
CATALOGUE_DOC_END = "<!-- end of catalogue -->"


def catalogue_markdown() -> str:
    """The models as models/MODEL_LICENSES.md lists them: the chat and vision models by the hardware tiers and
    roles, then the embedders, each with its size, licence and pinned source (tests/test_model_download.py
    holds the document to this)."""
    def row(role: str, e: Dict[str, Any]) -> str:
        moe = " (MoE)" if (e.get("facts") or {}).get("experts") else ""
        return (f"| {ROLES.get(role, role)} | {e['name'].replace(' (mixture of experts)', '')}{moe} | `{e['key']}` | "
                f"{_fmt_size_gib(e['size_gb'])} | {e['licence']} | "
                f"[{e['repo']}](https://huggingface.co/{e['repo']}/tree/{e['revision']}) |")
    head = ["| Role | Model | Key | Size | Licence | Source (pinned revision) |", "|---|---|---|---|---|---|"]
    lines = [CATALOGUE_DOC_START, ""]
    for kind, title in (("chat", "Chat models"), ("vision", "Vision models (with their projector)")):
        lines += [f"### {title}", ""]
        for t in HARDWARE_TIERS:
            lines += [f"**For {t['label']}**", ""] + head
            lines += [row(role, e) for role, e in tier_picks(t, kind)] + [""]
    lines += ["### Embedders (ELI's memory)", ""] + head
    lines += [row(o["role"], o["entry"]) for o in embedder_options()] + ["", CATALOGUE_DOC_END]
    return "\n".join(lines)


def _size_result_fields(final_path: Path, entry: Dict[str, Any], on_disk: Optional[int] = None) -> Dict[str, Any]:
    """Real on-disk size (every part of the model) + whether it diverges materially from the catalog
    estimate (a >25% gap means the displayed `~size_gb` was wrong)."""
    try:
        actual_gb = (on_disk if on_disk is not None else final_path.stat().st_size) / 1e9
    except Exception:
        return {}
    est_gb = float(entry.get("size_gb") or 0)
    mismatch = bool(est_gb and abs(actual_gb - est_gb) / est_gb > 0.25)
    return {
        "size_gb_actual": round(actual_gb, 2),      # decimal GB (mismatch math)
        "size_gib_actual": round(_as_gib(actual_gb), 2),   # binary GiB (display)
        "size_gb_estimate": est_gb,
        "size_mismatch": mismatch,
    }


# ── Validation ──
def is_valid_gguf(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 1024 * 1024:
            return False
        with open(path, "rb") as f:
            return f.read(4) == _GGUF_MAGIC
    except Exception:
        return False


# ── Download ──
def _hash_of(path: Path) -> "hashlib._Hash":
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK * 16), b""):
            h.update(chunk)
    return h


def _fetch(url: str, final_path: Path, *, size: int = 0, sha256: str = "", done_before: int = 0,
           grand_total: int = 0, progress_cb: Optional[Callable[[int, int], None]] = None,
           timeout: float = 60.0) -> Dict[str, Any]:
    """One file, resumable (HTTP Range into FILE.part), through netguard; checked against its SHA-256 as
    it streams (a resumed file's earlier bytes are read again first) and by its GGUF header."""
    part_path = final_path.with_name(final_path.name + ".part")
    resume_from = part_path.stat().st_size if part_path.exists() else 0
    if size and resume_from > size:
        part_path.unlink()
        resume_from = 0
    digest = _hash_of(part_path) if (sha256 and resume_from) else hashlib.sha256()
    headers = {"User-Agent": "ELI-v3 (model-download)"}
    if resume_from > 0:
        headers["Range"] = f"bytes={resume_from}-"

    def _report(done: int, total: int) -> None:
        if progress_cb:
            try:
                progress_cb(done_before + done, grand_total or total)
            except Exception:
                pass

    total = 0
    # User-initiated download: a scoped network window, still through guarded_urlopen.
    try:
        with netguard.allow_network(f"model download: {final_path.name}"):
            req = urllib.request.Request(url, headers=headers)
            with netguard.guarded_urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200) or 200
                mode = "ab"
                if resume_from > 0 and status != 206:     # the server ignored Range: start again
                    resume_from, mode, digest = 0, "wb", hashlib.sha256()
                crange = resp.headers.get("Content-Range") or ""
                m = re.match(r"bytes \d+-\d+/(\d+)", str(crange))
                if m:
                    total = int(m.group(1))
                else:
                    clen = resp.headers.get("Content-Length")
                    if clen and str(clen).isdigit():
                        total = int(clen) + (resume_from if status == 206 else 0)
                total = total or size
                downloaded = resume_from
                _report(downloaded, total)
                with open(part_path, mode) as out:
                    while True:
                        chunk = resp.read(_CHUNK)
                        if not chunk:
                            break
                        out.write(chunk)
                        digest.update(chunk)
                        downloaded += len(chunk)
                        total = max(total, downloaded)
                        _report(downloaded, total)
    except netguard.OfflineError as e:
        return {"ok": False, "error": f"Network is off and the download could not be authorised: {e}"}
    except Exception as e:
        return {"ok": False, "error": f"Download failed: {e}", "resumable": bool(part_path.exists()),
                "part": str(part_path)}

    actual = part_path.stat().st_size if part_path.exists() else 0
    if total > 0 and actual < total:      # a short file stays .part to resume
        return {"ok": False, "error": f"Download incomplete: got {actual} of {total} bytes.",
                "resumable": True, "part": str(part_path)}
    if sha256 and digest.hexdigest() != sha256.lower():
        part_path.unlink()
        return {"ok": False, "error": f"{final_path.name} did not match its published checksum and was removed; "
                                      "download it again."}
    if not is_valid_gguf(part_path):
        return {"ok": False, "error": "Downloaded file is not a valid GGUF (corrupt or wrong URL).",
                "part": str(part_path)}
    try:
        part_path.replace(final_path)
    except Exception as e:
        return {"ok": False, "error": f"Could not finalise download: {e}", "part": str(part_path)}
    return {"ok": True}


def _write_licence(entry: Dict[str, Any], folder: Path) -> Optional[Path]:
    """The model's licence notice beside its files (runtime/model_licences)."""
    from eli.runtime import model_licences
    if entry.get("licence_key") in model_licences.MODELS:
        return model_licences.place(entry["licence_key"], folder)
    if not entry.get("licence"):
        return None
    return model_licences.write_licence(folder, str(entry.get("key")), str(entry.get("name")), entry["licence"],
                                        str(entry.get("source") or entry.get("url") or ""),
                                        text=str(entry.get("licence_text") or ""))


def _already_here(target: Path, f: Dict[str, Any]) -> bool:
    """A file this download needs that is already elsewhere under models (a chat model chosen again as a
    vision model) is linked into place, or copied where a link cannot be made, and kept only when it matches
    its published SHA-256: never fetched twice."""
    size, sha = int(f.get("size") or 0), str(f.get("sha256") or "")
    if not size or not sha:
        return False
    try:
        for cand in models_dir().rglob(target.name):
            if cand == target or not cand.is_file() or cand.stat().st_size != size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(cand, target)
            except OSError:
                shutil.copy2(cand, target)
            if _hash_of(target).hexdigest() == sha:
                return True
            target.unlink(missing_ok=True)
    except Exception:
        log.debug("model_download: no copy of %s to reuse", target.name, exc_info=True)
    return False


def _use(entry: Dict[str, Any], paths: List[Path]) -> None:
    """An embedder or vision model downloaded is the one ELI uses from then on (embedder_model_path, the
    vision_model_path and vision_mmproj_path settings); a chat model is chosen where models are loaded."""
    kind = entry.get("kind")
    if kind not in ("embedder", "vision"):
        return
    try:
        from eli.core.runtime_settings import update_settings
        if kind == "embedder":
            update_settings(embedder_model_path=str(paths[0]))
        else:
            proj = next(p for p in paths if p.name.lower().startswith("mmproj"))
            update_settings(vision_model_path=str(paths[0]), vision_mmproj_path=str(proj))
            try:
                from eli.perception import vision
                vision.rescan()
            except Exception:
                log.debug("model_download: vision not told of the new model", exc_info=True)
    except Exception:
        log.warning("model_download: %s downloaded but not recorded as the one to use", entry.get("key"),
                    exc_info=True)


def download_model(
    key_or_entry: Any,
    dest_dir: Optional[Path] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    timeout: float = 60.0,
) -> Dict[str, Any]:
    """Download a catalog model (every part of one published in parts), resumable, gated through
    netguard, each part checked against its SHA-256, and its licence written beside it.

    progress_cb(downloaded_bytes, total_bytes) is called periodically over all its parts; total may be 0
    if neither the catalog nor the server says. Returns a result dict with ok/path (the first part's)."""
    entry = key_or_entry if isinstance(key_or_entry, dict) else get_entry(key_or_entry)
    if not entry:
        return {"ok": False, "error": f"Unknown model key: {key_or_entry!r}"}
    files = list(entry.get("files") or [])
    if not files:
        url = str(entry.get("url") or "").strip()
        files = [{"url": url, "filename": str(entry.get("filename") or "").strip() or os.path.basename(url),
                  "size": int(float(entry.get("size_bytes") or 0) or float(entry.get("size_gb") or 0) * 1e9),
                  "sha256": str(entry.get("sha256") or "")}]
    if not all(f.get("url") and f.get("filename") for f in files):
        return {"ok": False, "error": "Catalog entry missing url/filename"}

    try:
        if dest_dir:
            dest_dir = Path(dest_dir)
        else:
            # Auxiliary models (embedder, vision) live in a subdir, e.g. models/embeddings.
            _sub = str(entry.get("subdir") or "").strip()
            dest_dir = (models_dir() / _sub) if _sub else models_dir()
        dest_dir.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return {"ok": False, "error": f"Cannot create models dir: {e}"}

    first = dest_dir / files[0]["filename"]
    grand_total = sum(int(f.get("size") or 0) for f in files)
    present = all(is_valid_gguf(dest_dir / f["filename"]) for f in files)
    done = 0
    for f in files:
        target = dest_dir / f["filename"]
        if not is_valid_gguf(target) and not _already_here(target, f):
            got = _fetch(f["url"], target, size=int(f.get("size") or 0), sha256=str(f.get("sha256") or ""),
                         done_before=done, grand_total=grand_total, progress_cb=progress_cb, timeout=timeout)
            if not got.get("ok"):
                return got
        done += int(f.get("size") or 0) or target.stat().st_size
    licence = _write_licence(entry, dest_dir)
    _use(entry, [dest_dir / f["filename"] for f in files])
    return {"ok": True, "path": str(first), "already_present": present, "name": entry.get("name"),
            "key": entry.get("key"), "licence_file": str(licence) if licence else "",
            **_size_result_fields(first, entry, sum((dest_dir / f["filename"]).stat().st_size for f in files))}


# ── CLI ──
def _fmt_catalog() -> str:
    mach = machine()
    lines = [f"Models (downloaded into {models_dir()}), by the owner's hardware tiers; this machine is in "
             f"'{machine_tier(mach)['label']}'."]
    for kind, title in (("chat", "Chat models"), ("vision", "Vision models (each with its projector)")):
        lines.append(f"\n{title}:")
        tier = None
        for o in options(mach, kind):
            if o["tier"] != tier:
                tier = o["tier"]
                lines.append(f"\n  For {tier_label(tier)}:")
            e = o["entry"]
            tag = "  [recommended]" if o["recommended"] else ""
            lines.append(f"    {ROLES[o['role']]:<7} {e['key']:<22} {e['name']:<40} {_fmt_size_gib(e.get('size_gb'))}"
                         f"  {e.get('licence', '')}  {o['words']}{tag}")
            if e.get("note"):
                lines.append(f"            {e['note']}")
    lines.append("\nEmbedders for ELI's memory (one is always installed; the recommended one unless you choose):")
    for o in embedder_options():
        e = o["entry"]
        tag = "  [recommended]" if o["recommended"] else ""
        lines.append(f"    {ROLES[o['role']]:<7} {e['key']:<22} {e['name']:<40} {_fmt_size_gib(e.get('size_gb'))}"
                     f"  {e.get('licence', '')}{tag}")
        lines.append(f"            {e['note']}")
    return "\n".join(lines)


def _cli_progress(done: int, total: int) -> None:
    if total:
        pct = 100.0 * done / total
        sys.stdout.write(f"\r  ↓ {done/_GIB:6.2f} GiB / {total/_GIB:.2f} GiB  ({pct:5.1f}%)")
    else:
        sys.stdout.write(f"\r  ↓ {done/_GIB:6.2f} GiB")
    sys.stdout.flush()


def _download_one(entry: Dict[str, Any]) -> bool:
    """Download a single catalog entry with a progress bar. Returns ok."""
    sub = str(entry.get("subdir", "") or "")
    where = models_dir() / sub if sub else models_dir()
    print(f"\nDownloading {entry['name']}  ({_fmt_size_gib(entry.get('size_gb'))}) → {where}")
    res = download_model(entry, progress_cb=_cli_progress)
    sys.stdout.write("\n")
    if res.get("ok"):
        _act = res.get("size_gib_actual")
        _sz = f" ({_act:.2f} GiB)" if _act else ""
        print(f"  ✅ {'Already present' if res.get('already_present') else 'Downloaded'}: {res['path']}{_sz}")
        if res.get("size_mismatch") and _act:
            print(f"  ⚠  actual size {_act:.2f} GiB differs from the catalog estimate "
                  f"({_fmt_size_gib(res.get('size_gb_estimate'))}) — listing was off; update the catalog.")
        return True
    print(f"  ❌ {res.get('error')}")
    if res.get("resumable"):
        print("     Re-run to resume.")
    return False


def _ask(prompt: str) -> Optional[str]:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  Skipped.")
        return None


def _numbered(offered: List[Dict[str, Any]], with_tiers: bool) -> List[Dict[str, Any]]:
    """Print the offered models numbered from 1 (by tier and role when `with_tiers`); the entries in order."""
    tier = None
    for i, o in enumerate(offered, 1):
        if with_tiers and o["tier"] != tier:
            tier = o["tier"]
            print(f"\n  For {tier_label(tier)}:")
        e = o["entry"]
        tag = "  [recommended]" if o["recommended"] else ""
        print(f"  {i:>2}. {ROLES[o['role']]:<7} {e['key']:<22} {e['name']:<40} {_fmt_size_gib(e.get('size_gb'))}"
              f"  {o.get('words', '')}{tag}")
    return [o["entry"] for o in offered]


def _picked(raw: str, cat: List[Dict[str, Any]], best: Optional[Dict[str, Any]], many: bool) -> List[Dict[str, Any]]:
    """What a typed answer chooses: numbers and/or keys, 'all' (when several may be chosen), 'auto' or Enter
    for the recommended one when one is wanted, 'none' for nothing."""
    low = raw.lower()
    if low in ("none", "skip", "n", "no"):
        return []
    if low == "all" and many:
        return list(cat)
    if low in ("auto", ""):
        return [best] if best else []
    chosen, seen = [], set()
    for tok in raw.replace(",", " ").split():
        e = cat[int(tok) - 1] if tok.isdigit() and 1 <= int(tok) <= len(cat) else get_entry(tok)
        if e and e["key"] not in seen:
            chosen.append(e)
            seen.add(e["key"])
        elif not e:
            print(f"  (ignored unknown choice: {tok!r})")
    return chosen if many else chosen[:1]


def interactive_select() -> int:
    """The installers' chooser, in three steps: the chat models (any number), by the owner's hardware tiers and
    each tier's roles, each with where it would run on this machine; a vision model (one, or none); the
    embedder for ELI's memory (one; the recommended one when nothing is typed)."""
    mach = machine()
    print(f"\nThis machine is in '{machine_tier(mach)['label']}'.")
    print("\n1) Chat models - pick one or several:")
    offered = options(mach)
    cat = _numbered(offered, True)
    print("\n  Numbers and/or names separated by spaces (e.g. '1 3' or 'qwen3.5-9b phi-4');"
          " 'auto' for the recommended one, 'all', or 'none'.")
    raw = _ask("\n  Your choice: ")
    if raw is None:
        return 0
    chosen = _picked(raw if raw else "none", cat, recommend(mach), many=True)

    print("\n2) A vision model, so ELI can read images and your screen (one, or none):")
    v_offered = options(mach, "vision")
    v_cat = _numbered(v_offered, True)
    raw = _ask("\n  Number or name; Enter for none, 'auto' for the recommended one: ")
    chosen += _picked(raw if raw else "none", v_cat, recommend(mach, "vision"), many=False) if raw is not None else []

    print("\n3) The embedder for ELI's memory (one is always installed):")
    e_offered = embedder_options()
    e_cat = _numbered(e_offered, False)
    raw = _ask("\n  Number or name; Enter for the recommended one: ")
    emb = _picked(raw or "", e_cat, chosen_embedder(), many=False) or [chosen_embedder()]

    rc = 0
    for e in chosen + emb:
        if not _download_one(e):
            rc = 1
    return rc


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(_fmt_catalog())
        print("\nUsage: python -m eli.core.model_download <key> | --choose | --list | --auto | --aux"
              "\n         --choose : choose chat models, a vision model and the embedder (recommended)"
              "\n         --auto   : the recommended chat model and the embedder"
              "\n         --aux    : the embedder only")
        return 0
    if argv[0] in ("--list", "-l"):
        print(_fmt_catalog())
        return 0
    if argv[0] in ("--choose", "--select", "-c"):
        return interactive_select()

    # Support models. `--aux` → the embedder ELI's memory uses; `--aux <key>` → a named embedder or vision model.
    if argv[0] in ("--aux", "--aux-all"):
        if len(argv) > 1:
            e = get_aux(argv[1])
            if not e:
                print(f"Unknown support model: {argv[1]!r}\n"); print(_fmt_catalog()); return 2
            targets = [e]
        else:
            targets = list_aux(required_only=(argv[0] == "--aux"))
        rc = 0
        for e in targets:
            print(f"Downloading {e['name']} → {models_dir() / str(e.get('subdir',''))}")
            res = download_model(e, progress_cb=_cli_progress); sys.stdout.write("\n")
            if res.get("ok"):
                print(f"✅ {'Already present' if res.get('already_present') else 'Downloaded'}: {res['path']}")
            else:
                print(f"❌ {res.get('error')}"); rc = 1
        return rc

    if argv[0] == "--auto":
        mach = machine()
        entry = recommend(mach)
        if not entry:
            print("No chat model in the catalog runs on this machine.")
            return 2
        print(f"Auto-selected '{entry['key']}': {PLACEMENT_WORDS.get(placement(entry, mach), '')}.")
    else:
        entry = get_entry(argv[0])
        if not entry:
            print(f"Unknown model key: {argv[0]!r}\n")
            print(_fmt_catalog())
            return 2

    print(f"Downloading {entry['name']} → {models_dir()}")
    res = download_model(entry, progress_cb=_cli_progress)
    sys.stdout.write("\n")
    ok = bool(res.get("ok"))
    if ok:
        print(f"✅ {'Already present' if res.get('already_present') else 'Downloaded'}: {res['path']}")
    else:
        print(f"❌ {res.get('error')}")
        if res.get("resumable"):
            print("   Re-run the same command to resume.")

    # A chat-model download always ensures the required embedder (memory and RAG need it).
    aux_ok = True
    for ar in download_aux(required_only=True, progress_cb=_cli_progress):
        sys.stdout.write("\n")
        if ar.get("ok"):
            print(f"✅ embedder {'present' if ar.get('already_present') else 'downloaded'}: {ar['path']}")
        else:
            print(f"❌ embedder fetch failed: {ar.get('error')}")
            aux_ok = False
    return 0 if (ok and aux_ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
