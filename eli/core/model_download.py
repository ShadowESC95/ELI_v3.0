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
import sys
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from eli.core import netguard
from eli.core.paths import models_dir
from eli.utils.log import get_logger

log = get_logger(__name__)

# The chat models offered at setup: each read from its source at a pinned revision (its files' sizes and
# SHA-256, its licence, which allows a paid closed product), and checked to be one ELI's llama.cpp builds.
# `facts` are read from each model's own header by ELI's readers (core/gguf_sizes) and, for the memory its
# cache and working buffers take, by llama.cpp's simulation of a load (core/load_plan.simulate) at two
# contexts: what the setup judges each model by on a machine before anything is downloaded. `tiers` are
# the owner's hardware tiers (HARDWARE_TIERS) the model is among the picks for; the tier says what is
# recommended, never what may be chosen.
_CHAT: List[Dict[str, Any]] = [{'key': 'phi-4-mini',
  'name': 'Phi-4-mini-instruct',
  'repo': 'unsloth/Phi-4-mini-instruct-GGUF',
  'revision': '78eb92a46fc37e6b524df991ed9aca9bc6aa7b80',
  'files': [{'path': 'Phi-4-mini-instruct-Q4_K_M.gguf',
             'size': 2491874272,
             'sha256': '88c00229914083cd112853aab84ed51b87bdf6b9ce42f532d8c85c7c63b1730a'}],
  'licence': 'MIT',
  'tiers': ['t1'],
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
  'tiers': ['t1'],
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
 {'key': 'gemma-4-e2b',
  'name': 'Gemma 4 E2B',
  'repo': 'unsloth/gemma-4-E2B-it-GGUF',
  'revision': '0314792d7f1f7e229411f620751375812bb9faf2',
  'files': [{'path': 'gemma-4-E2B-it-Q4_K_M.gguf',
             'size': 3106738272,
             'sha256': '740185b21d22ceb83a11c3aa62ad5842ef32c70f6096d756bbee85a1e4ec34b8'}],
  'licence': 'Apache-2.0',
  'tiers': ['t1'],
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
 {'key': 'granite-4.2-3b',
  'name': 'Granite 4.2 3B',
  'repo': 'ibm-granite/granite-4.2-3b-GGUF',
  'revision': 'c40945d71cd90f249a56985e8155551a9188dc30',
  'files': [{'path': 'granite-4.2-3b-Q4_K_M.gguf',
             'size': 2244011552,
             'sha256': 'e0406663965846ae22a403456eb826ccce5f450840491f71952f18a7cb78e7d5'}],
  'licence': 'Apache-2.0',
  'tiers': ['t1'],
  'note': "IBM's small enterprise model.",
  'facts': {'parameters': 3659737600,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 1885184000,
            'expert_bytes': 0,
            'output_bytes': 210749440,
            'input_bytes': 144506880,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.078281,
            'compute_mb': 237.3,
            'trained_ctx': 131072,
            'architecture': 'granite'}},
 {'key': 'smollm3-3b',
  'name': 'SmolLM3-3B',
  'repo': 'ggml-org/SmolLM3-3B-GGUF',
  'revision': '4965cb60b150737b68a0408c36aeefb65078f894',
  'files': [{'path': 'SmolLM3-Q4_K_M.gguf',
             'size': 1915305312,
             'sha256': '8334b850b7bd46238c16b0c550df2138f0889bf433809008cc17a8b05761863e'}],
  'licence': 'Apache-2.0',
  'tiers': ['t1'],
  'note': 'Fully open (Hugging Face).',
  'facts': {'parameters': 3075098624,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 1691983872,
            'expert_bytes': 0,
            'output_bytes': 215478272,
            'input_bytes': 215470080,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.070453,
            'compute_mb': 281.8,
            'trained_ctx': 65536,
            'architecture': 'smollm3'}},
 {'key': 'gemma-4-e4b',
  'name': 'Gemma 4 E4B',
  'repo': 'unsloth/gemma-4-E4B-it-GGUF',
  'revision': 'bfc15c382204943c3a8fff0c750b94ae2364d7a3',
  'files': [{'path': 'gemma-4-E4B-it-Q4_K_M.gguf',
             'size': 4977171584,
             'sha256': '85a896a047553e842f25297ee5b031d64ff30147d9c4af17b1e4b394cd1fab87'}],
  'licence': 'Apache-2.0',
  'tiers': ['t1', 't2'],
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
 {'key': 'qwen3.5-9b',
  'name': 'Qwen3.5-9B',
  'repo': 'unsloth/Qwen3.5-9B-GGUF',
  'revision': '3885219b6810b007914f3a7950a8d1b469d598a5',
  'files': [{'path': 'Qwen3.5-9B-Q4_K_M.gguf',
             'size': 5680522464,
             'sha256': '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2'],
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
  'tiers': ['t2'],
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
 {'key': 'granite-4.2-8b',
  'name': 'Granite 4.2 8B',
  'repo': 'ibm-granite/granite-4.2-8b-GGUF',
  'revision': '93f3f6a8938ee922b784cf4e5b4203cd3428df8f',
  'files': [{'path': 'granite-4.2-8b-Q4_K_M.gguf',
             'size': 5347917952,
             'sha256': '16a9369d0805f80b7377d25d87f937a90c05dc04ad79173a52001e42c9aab311'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2'],
  'note': "IBM's mid-size enterprise model.",
  'facts': {'parameters': 8791592960,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 4775936000,
            'expert_bytes': 0,
            'output_bytes': 337199104,
            'input_bytes': 231211008,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.156563,
            'compute_mb': 255.3,
            'trained_ctx': 131072,
            'architecture': 'granite'}},
 {'key': 'olmo-3-7b',
  'name': 'OLMo 3 7B Instruct',
  'repo': 'unsloth/Olmo-3-7B-Instruct-GGUF',
  'revision': 'a2a9ae53f5a95087616b3f45ca96e9d2631344ee',
  'files': [{'path': 'Olmo-3-7B-Instruct-Q4_K_M.gguf',
             'size': 4471602048,
             'sha256': '0de0bc63fae8a73a48e167be48f149c9544bd4af61d223cd3f331c6ea664c5c4'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2'],
  'note': 'Fully open: weights, data and code (Ai2). The newest OLMo at this size: OLMo 3.1 has no 7B instruct '
          "model, and OLMo Hybrid 7B's architecture is not one the bundled llama.cpp loads.",
  'facts': {'parameters': 7298011136,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 3900047360,
            'expert_bytes': 0,
            'output_bytes': 336950464,
            'input_bytes': 231040512,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.501,
            'compute_mb': 266.4,
            'trained_ctx': 65536,
            'architecture': 'olmo2'}},
 {'key': 'ministral-3-14b',
  'name': 'Ministral 3 14B Instruct',
  'repo': 'mistralai/Ministral-3-14B-Instruct-2512-GGUF',
  'revision': '74fac473c43357d7fb2671713608183cc72496d0',
  'files': [{'path': 'Ministral-3-14B-Instruct-2512-Q4_K_M.gguf',
             'size': 8239593024,
             'sha256': '824e0f3373e69b84f2cae46fdcb9bd1ebc6ab3bfc7acc125d818b7b8178cc613'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2', 't3'],
  'note': "Mistral's newest generation below Small 4, in Mistral's own GGUF.",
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
  'repo': 'bartowski/phi-4-GGUF',
  'revision': '19cd65f97c2f1712a81c506611d3f9c94b16a1e1',
  'files': [{'path': 'phi-4-Q4_K_M.gguf',
             'size': 9053114816,
             'sha256': '009aba717c09d4a35890c7d35eb59d54e1dba884c7c526e7197d9c13ab5911d9'}],
  'licence': 'MIT',
  'tiers': ['t2', 't3'],
  'note': "Microsoft's newest general Phi: its later Phi-4 releases are reasoning models for maths and science, and "
          'Phi-4-reasoning-vision (2026) has no GGUF the bundled llama.cpp loads.',
  'facts': {'parameters': 14659507200,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 8339046400,
            'expert_bytes': 0,
            'output_bytes': 421498880,
            'input_bytes': 289013760,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.195703,
            'compute_mb': 257.3,
            'trained_ctx': 16384,
            'architecture': 'phi3'},
  'licence_text': 'MIT-Microsoft-Phi.txt'},
 {'key': 'qwen3.6-35b-a3b',
  'name': 'Qwen3.6-35B-A3B (mixture of experts)',
  'repo': 'unsloth/Qwen3.6-35B-A3B-GGUF',
  'revision': 'a483e9e6cbd595906af30beda3187c2663a1118c',
  'files': [{'path': 'Qwen3.6-35B-A3B-UD-Q4_K_M.gguf',
             'size': 22134528992,
             'sha256': 'ac0e2c1189e055faa36eff361580e79c5bd6f8e76bffb4ce547f167d53e31a61'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2', 't3'],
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
 {'key': 'gpt-oss-20b',
  'name': 'gpt-oss-20b (mixture of experts)',
  'repo': 'ggml-org/gpt-oss-20b-GGUF',
  'revision': '41e8a94d15d62070b36cf4553a0250717ecf46b8',
  'files': [{'path': 'gpt-oss-20b-MXFP4.gguf',
             'size': 12109566624,
             'sha256': '27cd6c432c7672cb812a92f611cf3ba7bbc35928262bb1e1253ff4ee6ae35901'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2', 't3'],
  'note': "OpenAI's smaller open-weight reasoning model.",
  'facts': {'parameters': 20914757184,
            'expert_parameters': 19116933120,
            'experts': 32,
            'experts_used': 4,
            'layer_bytes': 687000576,
            'expert_bytes': 10178887680,
            'output_bytes': 615340800,
            'input_bytes': 615329280,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.046969,
            'compute_mb': 443.4,
            'trained_ctx': 131072,
            'architecture': 'gpt-oss'}},
 {'key': 'gemma-4-26b-a4b',
  'name': 'Gemma 4 26B-A4B (mixture of experts)',
  'repo': 'unsloth/gemma-4-26B-A4B-it-GGUF',
  'revision': 'c099eb48e663fd284577b04978a94ffccb261841',
  'files': [{'path': 'gemma-4-26B-A4B-it-UD-Q4_K_M.gguf',
             'size': 16947541728,
             'sha256': 'f2c28b3dc4776931ac6f879e11f203dec637ea0f14267a86ec8f6165f63f293f'}],
  'licence': 'Apache-2.0',
  'tiers': ['t2', 't3'],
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
 {'key': 'qwen3.8-27b',
  'name': 'Qwen3.8-27B',
  'repo': 'unsloth/Qwen3.8-27B-GGUF',
  'revision': '4af51b3542f775b0a8e4b310bfb3f17e01c306c9',
  'files': [{'path': 'Qwen3.8-27B-UD-Q4_K_M.gguf',
             'size': 16564259744,
             'sha256': '1bce504dfecd84153666928a41d8a66706f0158d3a317bc5196b72819d7dc529'}],
  'licence': 'Apache-2.0',
  'tiers': ['t3', 't4'],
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
  'tiers': ['t3', 't4'],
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
  'name': 'OLMo 3.1 32B Instruct',
  'repo': 'bartowski/allenai_Olmo-3.1-32B-Instruct-GGUF',
  'revision': '9333dd15d3493f228eccc9723f67cb6cdb77fb6d',
  'files': [{'path': 'allenai_Olmo-3.1-32B-Instruct-Q4_K_M.gguf',
             'size': 19482035872,
             'sha256': '437635de32ed770b1ac5d175f5245bbddcba6860ca70b16dea5fd8ca11c6bb3c'}],
  'licence': 'Apache-2.0',
  'tiers': ['t3'],
  'note': 'Fully open: weights, data and code (Ai2).',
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
 {'key': 'granite-4.2-30b',
  'name': 'Granite 4.2 30B',
  'repo': 'ibm-granite/granite-4.2-30b-GGUF',
  'revision': '27b350a791e81d9a4d1ddca1c49282e9ec533768',
  'files': [{'path': 'granite-4.2-30b-Q4_K_M.gguf',
             'size': 17721455328,
             'sha256': 'f299dace85d77ee0e24ca0b6720bd211b1f4cd1f65b9c0a2111e79692e29c9be'}],
  'licence': 'Apache-2.0',
  'tiers': ['t3'],
  'note': "IBM's enterprise model.",
  'facts': {'parameters': 29276770304,
            'expert_parameters': 0,
            'experts': 0,
            'experts_used': 0,
            'layer_bytes': 17149460480,
            'expert_bytes': 0,
            'output_bytes': 337199104,
            'input_bytes': 231211008,
            'kv_mb_base': 0.0,
            'kv_mb_per_token': 0.2505,
            'compute_mb': 247.3,
            'trained_ctx': 131072,
            'architecture': 'granite'}},
 {'key': 'gpt-oss-120b',
  'name': 'gpt-oss-120b (mixture of experts)',
  'repo': 'ggml-org/gpt-oss-120b-GGUF',
  'revision': 'f59990363fbbb67f01bce03e5e7bf0929e3e320b',
  'files': [{'path': 'gpt-oss-120b-MXFP4.gguf',
             'size': 63387346208,
             'sha256': '582bd40f6886200101f4c4ed9f25f3fe80cc14c86e9e2b37746cd8904a0c622d'}],
  'licence': 'Apache-2.0',
  'tiers': ['t4'],
  'note': "OpenAI's open-weight reasoning model.",
  'facts': {'parameters': 116829156672,
            'expert_parameters': 114701598720,
            'experts': 128,
            'experts_used': 4,
            'layer_bytes': 1070327808,
            'expert_bytes': 61073326080,
            'output_bytes': 615340800,
            'input_bytes': 615329280,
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
  'tiers': ['t4'],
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
  'tiers': ['t4'],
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


# The owner's hardware tiers: by the memory a machine gives a model (its GPUs' free memory together, as
# llama.cpp splits a model across them; the RAM of a machine whose GPU shares it, or that has none).
HARDWARE_TIERS: List[Dict[str, Any]] = [
    {"key": "t1", "label": "up to 4 GB", "up_to_gb": 4},
    {"key": "t2", "label": "4 to 12 GB", "up_to_gb": 12},
    {"key": "t3", "label": "12 to 24 GB", "up_to_gb": 24},
    {"key": "t4", "label": "24 GB or more", "up_to_gb": None},
]


def _chat_entry(raw: Dict[str, Any]) -> Dict[str, Any]:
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


CATALOG: List[Dict[str, Any]] = [_chat_entry(r) for r in _CHAT]

# Auxiliary models (not the chat LLM). The embedder is required for memory/RAG and tiny, so it is
# fetched on install; vision is optional. `subdir` places the file under models/<subdir>/.
AUX_MODELS: List[Dict[str, Any]] = [
    {
        "key": "embedder",
        "name": "nomic-embed-text-v1.5 (Q4_K_M)",
        "filename": "nomic-embed-text-v1.5.Q4_K_M.gguf",
        "url": "https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF/resolve/main/nomic-embed-text-v1.5.Q4_K_M.gguf",
        "subdir": "embeddings",
        "licence_key": "nomic-embed-text-v1.5",
        "size_gb": 0.0841,
        "size_bytes": 84106624,
        "required": True,
        "note": "Text embedder for memory / RAG / knowledge-graph recall. Required; "
                "auto-installed to models/embeddings/.",
    },
    {
        "key": "vision",
        "name": "Qwen2.5-VL-7B-Instruct (Q4_K_M)",
        "filename": "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf",
        "url": "https://huggingface.co/unsloth/Qwen2.5-VL-7B-Instruct-GGUF/resolve/main/Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf",
        "subdir": "vision",
        "licence": "Apache-2.0",
        "source": "https://huggingface.co/unsloth/Qwen2.5-VL-7B-Instruct-GGUF (from https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct)",
        "size_gb": 4.4,
        "required": False,
        "note": "Optional vision model (screen/image understanding). Needs its mmproj too "
                "(key 'vision-mmproj').",
    },
    {
        "key": "vision-mmproj",
        "name": "Qwen2.5-VL-7B mmproj (vision projector)",
        "filename": "mmproj-Qwen2.5-VL-7B-Instruct-f16.gguf",
        "url": "https://huggingface.co/unsloth/Qwen2.5-VL-7B-Instruct-GGUF/resolve/main/mmproj-F16.gguf",
        "subdir": "vision",
        "licence": "Apache-2.0",
        "source": "https://huggingface.co/unsloth/Qwen2.5-VL-7B-Instruct-GGUF (from https://huggingface.co/Qwen/Qwen2.5-VL-7B-Instruct)",
        "size_gb": 1.3,
        "required": False,
        "note": "Multimodal projector that pairs with the 'vision' model.",
    },
]


def list_aux(required_only: bool = False) -> List[Dict[str, Any]]:
    """Auxiliary (non-chat) models. required_only → just the ones ELI needs to
    function fully (the embedder)."""
    if required_only:
        return [e for e in AUX_MODELS if e.get("required")]
    return list(AUX_MODELS)


def get_aux(key: str) -> Optional[Dict[str, Any]]:
    key = str(key or "").strip().lower()
    for e in AUX_MODELS:
        if str(e.get("key", "")).lower() == key:
            return e
    return None


def download_aux(required_only: bool = True,
                 progress_cb: Optional[Callable[[int, int], None]] = None,
                 timeout: float = 60.0) -> List[Dict[str, Any]]:
    """Fetch auxiliary models (embedder, optionally vision). Returns one result
    dict per model. Idempotent — already-present files are skipped. Used by the
    installer + `--auto` so a fresh install has the embedder without a manual step."""
    out: List[Dict[str, Any]] = []
    for e in list_aux(required_only=required_only):
        out.append(download_model(e, progress_cb=progress_cb, timeout=timeout))
    return out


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
    key = str(key or "").strip().lower()
    for e in list_catalog():
        if str(e.get("key", "")).lower() == key:
            return e
    return None


# ── This machine and each model ──
# Where a model would run here, judged before it is downloaded, from its facts and the free memory:
#   gpu             every layer on the GPUs (the fastest)
#   experts_in_ram  a mixture of experts with its layers on the GPUs and its experts in RAM, as the load
#                   planner places one a card cannot hold (a 35B-A3B on an 8 GB card)
#   split           part on the GPUs, the rest on the processor (slower)
#   cpu             on the processor, in RAM (slower still; the only way on a machine without a GPU)
#   too_big         more than this machine's free memory holds
# The real placement is the load planner's once the file is here (core/load_plan.plan).
PLACEMENT_WORDS = {
    "gpu": "runs on your GPU",
    "experts_in_ram": "runs on your GPU with its experts in RAM",
    "split": "runs partly on your GPU, partly in RAM (slower)",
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
    return "cpu" if total <= ram else "too_big"


def machine_tier(mach: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """The owner's hardware tier this machine is in, by the memory it gives a model."""
    mach = mach or machine()
    gb = (float(mach.get("gpu") or 0) or float(mach.get("ram") or 0)) / 1e9
    for t in HARDWARE_TIERS:
        if t["up_to_gb"] is None or gb <= t["up_to_gb"]:
            return t
    return HARDWARE_TIERS[-1]


def _active_bytes(entry: Dict[str, Any]) -> float:
    """What a token reads: every layer of a dense model; of a mixture of experts, its layers and the share
    of its experts each token goes through."""
    f = entry.get("facts") or {}
    share = (float(f.get("experts_used") or 0) / float(f["experts"])) if f.get("experts") else 0.0
    return float(f.get("layer_bytes") or 0) + float(f.get("output_bytes") or 0) + float(f.get("expert_bytes") or 0) * share


def recommend(mach: Optional[Dict[str, float]] = None) -> Optional[Dict[str, Any]]:
    """The model to recommend here: of this machine's tier, the most capable (the most parameters) that runs
    on the GPU, whole or with its experts in RAM; with no GPU, the one that reads the least per token (the
    processor's speed is what a reply waits on); else the smallest model that runs here at all."""
    mach = mach or machine()
    cat = [e for e in list_catalog() if e.get("facts")]
    if not cat:
        return None
    tier = machine_tier(mach)["key"]
    here = {e["key"]: placement(e, mach) for e in cat}
    mine = [e for e in cat if tier in (e.get("tiers") or [])]
    on_gpu = [e for e in mine if here[e["key"]] in ("gpu", "experts_in_ram")]
    if on_gpu:
        return max(on_gpu, key=lambda e: float(e["facts"].get("parameters") or 0))
    runs = [e for e in (mine or cat) if here[e["key"]] in ("split", "cpu")]
    if runs:
        return min(runs, key=_active_bytes)
    runs = [e for e in cat if here[e["key"]] != "too_big"]
    return min(runs or cat, key=lambda e: float(e.get("size_gb") or 0))


def options(mach: Optional[Dict[str, float]] = None) -> List[Dict[str, Any]]:
    """Every chat model as the setup offers it, by tier (the machine's own first, then the others from the
    smallest): {"tier", "entry", "placement", "words", "recommended"}. A model listed in two tiers is shown
    under the machine's tier when it is one of them, else under its first."""
    mach = mach or machine()
    mine = machine_tier(mach)["key"]
    best = recommend(mach)
    order = [mine] + [t["key"] for t in HARDWARE_TIERS if t["key"] != mine]
    out: List[Dict[str, Any]] = []
    for tier in order:
        for e in list_catalog():
            tiers = e.get("tiers") or []
            shown_in = mine if mine in tiers else (tiers[0] if tiers else "")
            if shown_in != tier:
                continue
            where = placement(e, mach)
            out.append({"tier": tier, "entry": e, "placement": where, "words": PLACEMENT_WORDS.get(where, ""),
                        "recommended": bool(best and e.get("key") == best.get("key"))})
    return out


def tier_label(key: str) -> str:
    return next((t["label"] for t in HARDWARE_TIERS if t["key"] == key), key)


CATALOGUE_DOC_START = "<!-- catalogue: written by eli.core.model_download.catalogue_markdown -->"
CATALOGUE_DOC_END = "<!-- end of catalogue -->"


def catalogue_markdown() -> str:
    """The chat models as models/MODEL_LICENSES.md lists them: by the hardware tiers, each with its size,
    licence and pinned source (tests/test_model_download.py holds the document to this)."""
    lines = [CATALOGUE_DOC_START, ""]
    for t in HARDWARE_TIERS:
        lines += [f"**For {t['label']} of memory**", "",
                  "| Model | Key | Size | Licence | Source (pinned revision) |", "|---|---|---|---|---|"]
        for e in CATALOG:
            if (e.get("tiers") or [""])[0] != t["key"]:
                continue
            moe = " (MoE)" if (e.get("facts") or {}).get("experts") else ""
            lines.append(f"| {e['name'].replace(' (mixture of experts)', '')}{moe} | `{e['key']}` | "
                         f"{_fmt_size_gib(e['size_gb'])} | {e['licence']} | "
                         f"[{e['repo']}](https://huggingface.co/{e['repo']}/tree/{e['revision']}) |")
        lines.append("")
    lines.append(CATALOGUE_DOC_END)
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
        if not is_valid_gguf(target):
            got = _fetch(f["url"], target, size=int(f.get("size") or 0), sha256=str(f.get("sha256") or ""),
                         done_before=done, grand_total=grand_total, progress_cb=progress_cb, timeout=timeout)
            if not got.get("ok"):
                return got
        done += int(f.get("size") or 0) or target.stat().st_size
    licence = _write_licence(entry, dest_dir)
    return {"ok": True, "path": str(first), "already_present": present, "name": entry.get("name"),
            "key": entry.get("key"), "licence_file": str(licence) if licence else "",
            **_size_result_fields(first, entry, sum((dest_dir / f["filename"]).stat().st_size for f in files))}


# ── CLI ──
def _fmt_catalog() -> str:
    mach = machine()
    lines = [f"Chat models (download into {models_dir()}), by the owner's hardware tiers; this machine is in "
             f"'{machine_tier(mach)['label']}':"]
    tier = None
    for o in options(mach):
        if o["tier"] != tier:
            tier = o["tier"]
            lines.append(f"\n  {tier_label(tier)}:")
        e = o["entry"]
        tag = "  [recommended]" if o["recommended"] else ""
        lines.append(f"    {e['key']:<22} {e['name']:<42} {_fmt_size_gib(e.get('size_gb'))}  {e.get('licence', '')}"
                     f"  {o['words']}{tag}")
        if e.get("note"):
            lines.append(f"        {e['note']}")
    lines.append("")
    lines.append("Support models (embedder is required + auto-installed; vision is optional):")
    for e in list_aux():
        tag = "  [required]" if e.get("required") else "  [optional]"
        lines.append(f"  {e['key']:<14} {e['name']:<34} {_fmt_size_gib(e.get('size_gb'))}{tag}")
        if e.get("note"):
            lines.append(f"      {e['note']}")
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


def interactive_select() -> int:
    """Multiple-choice picker: every chat model by the owner's hardware tiers, each with where it would run
    on this machine, and the user chooses ANY number of them. The required embedder is always fetched. Used by
    the installers so the user controls exactly which models land on their machine."""
    mach = machine()
    offered = options(mach)
    cat = [o["entry"] for o in offered]
    print(f"\nChoose which model(s) to download - you can pick several. This machine is in "
          f"'{machine_tier(mach)['label']}'.")
    tier = None
    for i, o in enumerate(offered, 1):
        if o["tier"] != tier:
            tier = o["tier"]
            print(f"\n  {tier_label(tier)}:")
        e = o["entry"]
        tag = "  [recommended]" if o["recommended"] else ""
        print(f"  {i:>2}. {e['key']:<22} {e['name']:<42} {_fmt_size_gib(e.get('size_gb'))}  {o['words']}{tag}")
        if e.get("note"):
            print(f"      {e['note']}")
    print("\n  Enter numbers and/or names separated by spaces (e.g. '1 3' or 'qwen3.5-9b phi-4').")
    print("  Other options:  all  ·  auto (the recommended one)  ·  none / Enter to skip")
    try:
        raw = input("\n  Your choice: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\n  Skipped."); return 0

    low = raw.lower()
    if not raw or low in ("none", "skip", "n", "no"):
        print("  No chat model selected (you can add one later).")
        chosen: List[Dict[str, Any]] = []
    elif low == "all":
        chosen = list(cat)
    elif low == "auto":
        best = recommend(mach)
        chosen = [best] if best else []
        if best:
            print(f"  Auto-selected '{best['key']}': {PLACEMENT_WORDS.get(placement(best, mach), '')}.")
    else:
        chosen, seen = [], set()
        for tok in raw.replace(",", " ").split():
            e = None
            if tok.isdigit() and 1 <= int(tok) <= len(cat):
                e = cat[int(tok) - 1]
            else:
                e = get_entry(tok)
            if e and e["key"] not in seen:
                chosen.append(e); seen.add(e["key"])
            elif not e:
                print(f"  (ignored unknown choice: {tok!r})")

    rc = 0
    for e in chosen:
        if not _download_one(e):
            rc = 1
    # The embedder is required regardless of chat-model choice.
    print("\nEnsuring the required text embedder (memory/RAG)...")
    for ar in download_aux(required_only=True, progress_cb=_cli_progress):
        sys.stdout.write("\n")
        if ar.get("ok"):
            print(f"  ✅ embedder {'present' if ar.get('already_present') else 'downloaded'}: {ar['path']}")
        else:
            print(f"  ❌ embedder fetch failed: {ar.get('error')}")
            rc = 1
    return rc


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(_fmt_catalog())
        print("\nUsage: python -m eli.core.model_download <key> | --choose | --list | --auto"
              "\n         --choose : pick MULTIPLE models interactively (recommended)")
        return 0
    if argv[0] in ("--list", "-l"):
        print(_fmt_catalog())
        return 0
    if argv[0] in ("--choose", "--select", "-c"):
        return interactive_select()

    # Support models. `--aux` → all required aux (the embedder); `--aux-all` → every
    # aux incl. optional vision; `--aux <key>` → a specific one.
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
