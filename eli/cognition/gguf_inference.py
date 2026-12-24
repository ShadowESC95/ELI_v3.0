"""
GGUF inference for ELI — model-agnostic.

Formats prompts in the loaded model's own chat template, or its family's format when it has none;
no model name, size or path is assumed, everything resolves from config/env. KV-cache quantization
comes from the settings `cache_type_k` / `cache_type_v` (eli.core.gguf_sizes.effective_cache_type).
Optional env knobs: ELI_GGUF_THREADS, ELI_GGUF_USE_MMAP, ELI_GGUF_USE_MLOCK, ELI_GGUF_VERBOSE.
"""

from __future__ import annotations


def _eli_normalize_prompt(prompt=None, messages=None, system=None, **kwargs):
    if prompt is not None:
        return (system or ""), str(prompt)

    fallback = (
        kwargs.get("user_message")
        or kwargs.get("message")
        or kwargs.get("text")
        or kwargs.get("query")
        or kwargs.get("content")
        or ""
    )

    if not messages:
        return (system or ""), str(fallback)

    sys_text = system or ""
    turns = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role", "")).strip().lower()
        content = str(m.get("content", "")).strip()
        if not content:
            continue
        if role == "system":
            sys_text = sys_text or content
        elif role in ("user", "assistant"):
            turns.append({"role": role, "content": content})
    # The message to answer is the user's last; what came before it is the conversation so far, laid out as ELI's own
    # chat path lays it out (session_continuity). Every turn joined into one message had a small model answer the first.
    last = next((i for i in range(len(turns) - 1, -1, -1) if turns[i]["role"] == "user"), None)
    if last is None:
        return sys_text, "\n".join(t["content"] for t in turns) or str(fallback)
    asked = turns[last]["content"]
    try:
        from eli.runtime.session_continuity import build_inline_exchange_block
        block = build_inline_exchange_block(turns[:last + 1], user_input=asked) if last else ""
    except Exception:
        log.debug("earlier turns not laid out", exc_info=True)
        block = ""
    return sys_text, (block + "\n\nYou: " + asked) if block else asked


import itertools
import os
import json
import re
import threading
import time
import zlib

# Logger for suppressed-exception reporting, needed before the module's main logger exists.
import logging as _swlog_logging
_SWLOG = _swlog_logging.getLogger(__name__)

from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from pathlib import Path
from eli.plugins.sandbox import entry_point
from typing import Optional, Dict, Any, Generator, List, Sequence, Union

# The engine's native library may not load: Windows refuses a file it does not trust (Smart App Control,
# an Application Control policy), a library beside it is missing, or it was built for another processor.
# ELI still opens; no model loads, and a load says why (core/llama_cpu_compat.runtime_failure_notice).
try:
    from eli.core.llama_cpu_compat import quiet_loader_errors
    quiet_loader_errors()
except Exception:
    _SWLOG.debug("the loader's error mode was left as it was", exc_info=True)
# Before the first import of llama_cpp: after it, the bundled processor-only build stays for the process. Only the
# window switched the GPU pack on, so ELI without a window (the terminal, the API) never used it.
from eli.core.gpu_pack_runtime import try_activate_gpu_pack
try_activate_gpu_pack(verify=False)
try:
    from llama_cpp import Llama, LlamaGrammar, LogitsProcessorList
    RUNTIME_ERROR = ""
except Exception as _runtime_err:
    Llama = LlamaGrammar = LogitsProcessorList = None
    RUNTIME_ERROR = f"{type(_runtime_err).__name__}: {_runtime_err}"
    _SWLOG.warning("llama.cpp's library did not load; ELI runs without a model: %s", RUNTIME_ERROR)


def _env_int(name: str, default: Optional[int] = None) -> Optional[int]:
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    try:
        return int(v)
    except Exception:
        log.debug(f"[GGUF] Warning: {name}={v!r} is not an int; ignoring")
        return default


def _load_runtime_settings() -> Dict[str, Any]:
    try:
        from eli.core import runtime_settings
        data = runtime_settings.load_settings()
        return dict(data or {})
    except Exception:
        return {}


def _runtime_value(settings: Dict[str, Any], *keys: str, default=None):
    for key in keys:
        if key in settings and settings.get(key) not in (None, ""):
            return settings.get(key)
    return default


def _as_int(value, fallback):
    try:
        return int(value)
    except Exception:
        return int(fallback)


# Set when llama.cpp refused a quantized KV cache here (no flash attention): the default cache is used from then on.
_kv_cache_refused = False


def _cache_types(settings: Dict[str, Any]) -> tuple:
    """(K, V) cache types the load asks for and every fit assumes: the operator's settings,
    or the default once llama.cpp has refused them here."""
    if _kv_cache_refused:
        return "", ""
    from eli.core.gguf_sizes import cache_setting
    return (cache_setting(_runtime_value(settings, "cache_type_k", "type_k", default="")),
            cache_setting(_runtime_value(settings, "cache_type_v", "type_v", default="")))


def _requested_ctx(settings: Dict[str, Any], model_path) -> int:
    """The context to load this model with: the operator's (env, then settings), else auto for
    this model on this machine. Never 0, which llama.cpp reads as the model's whole trained
    context; with nothing measurable, the smallest window. Read by the replay's driver
    (tools/eval/eli_driver.py) for the window its stand-in model is given."""
    n_ctx = _env_int("ELI_GGUF_N_CTX", None) or _as_int(_runtime_value(settings, "n_ctx", "context_size"), 0)
    if int(n_ctx or 0) <= 0:
        try:
            from eli.core.hardware_profile import auto_ctx_for
            n_ctx = int(auto_ctx_for(model_path) or 0)
        except Exception:
            log.debug("[GGUF] auto context unavailable", exc_info=True)
            n_ctx = 0
    return int(n_ctx) if int(n_ctx or 0) > 0 else 2048

_last_error: Optional[str] = None
_last_params: Dict[str, Any] = {}
# ELI_GGUF_MODEL_PATH values already reported missing: said once each.
_MISSING_ENV_PATHS_SAID: set = set()


def loaded_model_path() -> Optional[Path]:
    """The file the model loaded in this process was built from; None when none is loaded.

    The answer to every "which model is this" question: the configured path can name a file that is
    not there while the loaded model came from elsewhere."""
    llm = globals().get("_llm")
    if llm is None:
        return None
    for src in (globals().get("_ELI_EFFECTIVE_RUNTIME_REPORT"), globals().get("_last_params"),
                globals().get("_live_runtime_params")):
        p = str((src or {}).get("model_path") or "").strip()
        if p:
            return Path(p)
    p = str(getattr(llm, "model_path", "") or "").strip()
    return Path(p) if p else None


def get_model_path() -> Optional[Path]:
    from eli.core.paths import resolve_runtime_path

    # Strongest override: an explicit file path; if it is missing, no other model is chosen in its place.
    from eli.core.gguf_sizes import first_part
    env_path = os.environ.get("ELI_GGUF_MODEL_PATH")
    env_path = str(first_part(env_path)) if env_path else env_path
    if env_path:
        p = resolve_runtime_path(env_path)
        if p.exists():
            return p
        loaded = loaded_model_path()
        if str(p) not in _MISSING_ENV_PATHS_SAID:
            _MISSING_ENV_PATHS_SAID.add(str(p))
            log.warning(f"[GGUF] ELI_GGUF_MODEL_PATH={p} does not exist"
                        + (f"; the loaded model {loaded} is the model in use" if loaded else ""))
        return loaded

    from eli.core.paths import test_mode
    if test_mode():                      # a test never finds this machine's model through its settings
        return None

    settings = _load_runtime_settings()
    provider = str(settings.get("provider", "") or "").strip().lower()
    if provider != "ollama":
        for key in ("model_path", "custom_model_path", "bundled_model_path"):
            path_value = settings.get(key)
            if path_value:
                p = resolve_runtime_path(str(path_value))
                if p.exists():
                    return p

    # Next: (models dir, filename) pair
    model_name = os.environ.get("ELI_GGUF_MODEL")
    models_dir = os.environ.get("ELI_MODELS_DIR")
    if model_name and models_dir:
        cand = (resolve_runtime_path(models_dir) / model_name).resolve()
        if cand.exists():
            return cand

    # Next: PATHS.model (portable dirs / platformdirs)
    try:
        from eli.core.paths import PATHS
        cand = getattr(PATHS, "model", None)
        cand = cand() if callable(cand) else cand
        if cand and Path(cand).exists():
            return Path(cand)
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)

    from eli.core import config
    path = config.get("gguf_model_path")
    if path:
        p = resolve_runtime_path(str(path))
        if p.exists():
            return p

    # Last resort: the model this process already runs (the GUI hands it over via _llm, not the settings); explicit config still wins.
    for _src in (globals().get("_live_runtime_override"),
                 globals().get("_live_runtime_params")):
        try:
            _p = (_src or {}).get("model_path")
            if _p:
                p = resolve_runtime_path(str(_p))
                if p.exists():
                    return p
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)

    # And the loader's snapshot on disk, which survives a reload of this module.
    try:
        import json as _json_rs
        from eli.core.paths import get_paths as _gp_rs
        _snap_path = _gp_rs().artifacts_dir / "runtime_snapshot.json"
        if _snap_path.exists():
            _p = (_json_rs.loads(_snap_path.read_text(encoding="utf-8")) or {}).get("model_path")
            if _p:
                p = resolve_runtime_path(str(_p))
                if p.exists():
                    return p
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)

    return None


def _model_path_to_load() -> Optional[Path]:
    """The model a load with no request loads: the configured one. An ELI_GGUF_MODEL_PATH that names
    a missing file fails the load with that name; get_model_path() answers with the model loaded
    now, which a settings swap to a missing file would otherwise have reloaded as a success."""
    from eli.core.gguf_sizes import first_part
    from eli.core.paths import resolve_runtime_path
    env_path = os.environ.get("ELI_GGUF_MODEL_PATH")
    if env_path:
        p = resolve_runtime_path(str(first_part(env_path)))
        if not p.exists():
            raise FileNotFoundError(f"GGUF model not found: {p}")
    return get_model_path()


def _loaded_model_path_str() -> str:
    loaded = loaded_model_path()
    if loaded:
        return str(loaded)
    _ov = globals().get("_live_runtime_override") or globals().get("_live_runtime_params") or {}
    path = str(_ov.get("model_path") or _ov.get("model_name") or "").strip()
    if path:
        return path
    try:
        return str(get_model_path() or "")
    except Exception:
        return ""


def _resolve_family_for_loaded(*, path: Optional[Path] = None) -> Optional[str]:
    """Template → architecture → filename — never brand-first."""
    from eli.cognition.model_identity import resolve_chat_family
    md = _gguf_model_metadata()
    return resolve_chat_family(
        metadata=md,
        path=path or _loaded_model_path_str() or get_model_path(),
    )


def _is_mistral_model(model_path: Optional[Path]) -> bool:
    return _resolve_family_for_loaded(path=model_path) == "mistral"


def _is_chatml_model(model_path: Optional[Path]) -> bool:
    return _resolve_family_for_loaded(path=model_path) == "chatml"


def _is_llama_model(model_path: Optional[Path]) -> bool:
    return _resolve_family_for_loaded(path=model_path) == "llama"


def _is_glm_model(model_path: Optional[Path] = None) -> bool:
    """GLM / ChatGLM — from embedded template / architecture, not filename brands."""
    from eli.cognition.model_identity import is_glm_model as _glm
    md = _gguf_model_metadata() if model_path is None else {}
    if model_path is not None and not md:
        try:
            from eli.cognition.model_load_diagnostics import gguf_metadata
            md = gguf_metadata(model_path) or {}
        except Exception:
            md = {}
    return _glm(
        metadata=md,
        path=model_path if model_path is not None else _loaded_model_path_str(),
    )


def _is_thinking_model(model_path: Optional[Path] = None) -> bool:
    """Does this model default to a <think>…</think> channel?

    Model-agnostic order: chat template → architecture default → behavior
    retry elsewhere. Filename brand lists are intentionally unused so a renamed
    GGUF still gets the correct no-think prefill on quick/utility calls.
    """
    from eli.cognition.model_identity import is_thinking_model as _think
    if model_path is not None:
        try:
            from eli.cognition.model_load_diagnostics import gguf_metadata, gguf_architecture
            md = gguf_metadata(model_path) or {}
            arch = gguf_architecture(model_path)
            return _think(metadata=md, architecture=arch, path=model_path)
        except Exception:
            return _think(path=model_path)
    md = _gguf_model_metadata()
    return _think(metadata=md, path=_loaded_model_path_str())


# Thread-local "force no-think" scope for calls that only phrase known facts or must return a fixed shape (`with force_no_think():`).
_NO_THINK_TLS = threading.local()


def _force_no_think_active() -> bool:
    return bool(getattr(_NO_THINK_TLS, "force", False))


@contextmanager
def force_no_think():
    """Within this scope, every GGUF chat call on THIS thread skips its <think> block."""
    _prev = getattr(_NO_THINK_TLS, "force", False)
    _NO_THINK_TLS.force = True
    try:
        yield
    finally:
        _NO_THINK_TLS.force = _prev


def _thinking_wanted(*, structured: bool, max_tokens) -> bool:
    """Whether this call may reason before it answers.

    Never for structured/JSON calls, small-budget calls (< 1024 tokens: judge, summary, routing) or
    inside a `force_no_think()` scope; otherwise only when the Think button (ELI_MODEL_THINK) is on, in
    every reasoning mode. Off, or never set, the model does not think. Quick mode once forced it off
    whatever the button showed, so "Think: ON" did nothing and the model said it was thinking when it
    was not; the button alone decides, and no mode changes it."""
    if _force_no_think_active():
        return False
    try:
        _small = 0 < int(max_tokens or 0) < 1024
    except Exception:
        _small = False
    if structured or _small:
        return False
    return os.environ.get("ELI_MODEL_THINK", "").strip().lower() in ("1", "true", "yes", "on")


def _no_think_prefill(*, structured: bool, max_tokens) -> str:
    """The assistant-turn prefill for a model formatted by the family formats (no template of its
    own): a closed empty <think> block when the call must not reason (the /no_think soft-switch is
    ignored by some Qwen3 quants); '' for non-reasoning models or when reasoning is wanted. A model
    with its own template is switched through it instead (_prompt_for_call)."""
    _glm = _is_glm_model()
    _closed_think = "<think>\n\n</think>\n\n"
    _open_think = "<think>\n\n"
    # Utility scopes suppress thinking even on models the heuristics miss, or an unclosed block eats the whole budget.
    if _force_no_think_active():
        return _closed_think
    if not _is_thinking_model():
        return ""
    disable = not _thinking_wanted(structured=structured, max_tokens=max_tokens)
    if _glm:
        return _closed_think if disable else _open_think
    return _closed_think if disable else ""


def _gguf_model_metadata() -> dict:
    """Embedded metadata of the loaded model (`_llm.metadata`); {} if unavailable."""
    try:
        llm = globals().get("_llm")
        md = getattr(llm, "metadata", None) if llm is not None else None
        return md if isinstance(md, dict) else {}
    except Exception:
        return {}


def _gguf_param_count() -> int:
    """Parameter count from embedded metadata, else 0."""
    md = _gguf_model_metadata()
    for k in ("general.parameter_count", "general.size_label"):
        v = md.get(k)
        if v:
            try:
                return int(str(v).split()[0].replace(",", ""))
            except Exception:
                continue
    return 0
def _canonical_eli_persona() -> str:
    try:
        from eli.cognition.persona import get_persona as _get_persona
        val = (_get_persona() or "").strip()
        if val:
            return val
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)

    try:
        from eli.core import config
        val = (config.get_persona() or "").strip()
        if val:
            return val
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)

    from eli.core.config import DEFAULT_PERSONA
    return DEFAULT_PERSONA

# A hypothetical answer to search with, or a bare factual one: no persona, no filler.
FACTUAL_ANSWER_SYSTEM = "You are a knowledge assistant. Write a short factual answer (2-3 sentences, no roleplay, no filler)."


def _marker_pattern(marker: str, *, closing: bool) -> str:
    """A reasoning marker as a pattern: a tag-like marker (`<think>`) also matches its attribute
    and spacing variants; any other (`<|channel>thought`) matches as written."""
    m = re.fullmatch(r"</?([A-Za-z_][\w-]*)>", marker.strip())
    if m:
        name = re.escape(m.group(1))
        return rf"</{name}\s*>" if closing else rf"<{name}\b[^>]*>"
    return re.escape(marker.strip())


def _reasoning_patterns() -> list:
    """(open, close) patterns of the reasoning markers in use: the loaded model's own, from its
    template (eli/cognition/chat_template.py), then the common <think> forms."""
    from eli.cognition.chat_template import reasoning_markers
    return [(_marker_pattern(o, closing=False), _marker_pattern(c, closing=True))
            for o, c in reasoning_markers()]


def _opened_by_prompt(full_prompt: str) -> str:
    """The reasoning opener the prompt itself ends with, or "": with thinking on, a template can write the
    opener at the end of the prompt (Qwen-style "<think>"), and the reply then starts inside the reasoning,
    with only its closer to show where the answer begins. Read with that opener in front, the reply is as
    the model wrote it, and the strippers below take the reasoning out (a block that never closed was all
    reasoning)."""
    from eli.cognition.chat_template import reasoning_markers
    tail = str(full_prompt or "").rstrip()
    for opener, _closer in reasoning_markers():
        if opener.strip() and tail.endswith(opener.strip()):
            return opener.strip()
    return ""


def _strip_think_text(t: str) -> str:
    """Remove a reasoning block from text before user-visible cleaning.

    Closed blocks, a block cut off before it closed, and a close marker whose opener the model
    never wrote (everything before it was reasoning). The markers are the model's own where its
    template has them; a no-op when none are present."""
    t = str(t or "")
    if not t.strip():
        return t
    pats = _reasoning_patterns()
    if not any(re.search(o, t, re.I) or re.search(c, t, re.I) for o, c in pats):
        return t
    for o, c in pats:
        t = re.sub(rf"(?is){o}.*?{c}", "", t)
    for o, c in pats:
        if re.search(c, t, re.I):
            t = re.split(c, t, flags=re.I)[-1]
        elif re.search(o, t, re.I):
            t = re.split(o, t, flags=re.I)[0]
    for o, c in pats:
        t = re.sub(rf"(?i){o}|{c}", "", t)
    return t.strip()


def _clean_eli_output(text: str) -> str:
    from eli.cognition.model_output_tokens import (
        PERSONA_DRIFT_PREFIXES,
        strip_persona_drift_prefix,
        strip_special_tokens,
    )
    t = _strip_think_text(str(text or ""))
    t = strip_special_tokens(t)
    t = t.replace("Assistant:", "ELI:").replace("assistant:", "ELI:").replace("AI:", "ELI:")
    t = t.replace("assistant\n", "")
    t = t.strip()
    t = re.sub(r"^\s*ELI:\s*", "", t)
    # Weak or short-context models sometimes echo ELI's prompt scaffolding: cut the reply at the first marker.
    _scaffold_markers = (
        "--- BRIEF ---", "--- END HISTORY", "END HISTORY ---", "--- END BRIEF",
        "--- CONVERSATION HISTORY", "--- CONVERSACTION HISTORY", "CONVERSACTION HISTORY",
        "Knowledge graph context:", "Reply to the latest user message",
        "CRITICAL: NEVER copy", "NEVER copy or verbatim",
    )
    _low = t.lower()
    _hits = [_low.find(m.lower()) for m in _scaffold_markers if m.lower() in _low]
    if _hits:
        t = t[:min(_hits)].strip()
    # Strip canned completion-style prefixes the model outputs in prompt-continuation mode
    t = re.sub(r"^\s*Short\s+answer\s*:\s*", "", t, flags=re.I)
    t = re.sub(r"^\s*(?:Answer|Response|Reply)\s*:\s*", "", t, flags=re.I)
    t = t.strip()

    bad_heads = PERSONA_DRIFT_PREFIXES
    low = t.lower().strip()
    if any(low.startswith(p) for p in bad_heads):
        log.debug(f"[GGUF][CLEAN] Persona drift stripped: {t[:80]!r}")
        salvaged = strip_persona_drift_prefix(t)
        if salvaged:
            return salvaged
        return t  # empty responses are worse than imperfect ones
    # Strip model meta-commentary appended after main response
    t = re.sub(r'\s*\(Note:[^)]{0,400}\)', '', t, flags=re.I).strip()
    t = re.sub(r'\s*\[Note:[^\]]{0,400}\]', '', t, flags=re.I).strip()
    t = re.sub(r'\s*\(Note:.*$', '', t, flags=re.I | re.DOTALL).strip()

    if not t.strip():
        log.debug("[GGUF][CLEAN] Empty after cleaning, returning raw fallback")
        # Strip think and meta-commentary from the fallback too: never surface raw chain-of-thought.
        from eli.cognition.model_output_tokens import (
            contains_hard_cut_marker,
            strip_special_tokens as _strip_fallback,
        )
        raw_fallback = _strip_think_text(str(text or "")).strip()
        raw_fallback = re.sub(r'\s*\(Note:.*$', '', raw_fallback, flags=re.I | re.DOTALL).strip()
        # Multimodal EOI floods (`<image|>` only) stay empty.
        if contains_hard_cut_marker(raw_fallback):
            raw_fallback = _strip_fallback(raw_fallback)
        return raw_fallback if raw_fallback else ''
    return t.strip()

def _strip_think_stream(chunks):
    """Suppress a leading reasoning block from a token stream (the model's own markers, from its
    template, and the <think> forms). Engages ONLY when the output begins with an opener, so it
    adds no latency and is a pure pass-through otherwise."""
    from eli.cognition.chat_template import reasoning_markers
    pats = _reasoning_patterns()
    # what an opener starts with, to know whether a short head may still become one
    heads = [re.sub(r">$", "", o.strip()).lower() if re.fullmatch(r"<[A-Za-z_][\w-]*>", o.strip())
             else o.strip().lower() for o, _c in reasoning_markers()]
    longest = max((len(h) for h in heads), default=0) + 8
    buf = ""
    mode = "detect"  # detect → suppress → pass  (or detect → pass)
    closer = None
    for chunk in chunks:
        raw = chunk.get("response", "") if isinstance(chunk, dict) else str(chunk or "")
        if not raw:
            continue
        if mode == "pass":
            yield {"response": raw}
            continue
        buf += raw
        low = buf.lstrip().lower()
        if mode == "detect":
            opened = next((c for (o, c) in pats if re.match(o, buf.lstrip(), re.I)), None)
            if opened is not None:
                mode, closer = "suppress", opened
            elif (low == "" or any(h.startswith(low) for h in heads)) and len(buf) < longest:
                continue          # still undecided: leading whitespace or part of an opener
            else:
                mode = "pass"
                yield {"response": buf}
                buf = ""
                continue
        if mode == "suppress" and re.search(closer, buf, re.I):
            after = re.split(closer, buf, maxsplit=1, flags=re.I)[-1]
            buf, mode = "", "pass"
            if after.strip():
                yield {"response": after}
    if buf and mode != "suppress":
        yield {"response": buf}


def _stream_clean_chunks(chunks):
    """True streaming cleaner; hold only obvious role prefixes.

    Head text gets a full clean. Mid-stream chunks only strip special/hard-cut
    markers and MUST preserve whitespace — llama.cpp emits BPE pieces like
    ``" "`` / ``" word"``, and calling ``.strip()`` on each chunk concatenates
    English into ``Qwena3bMoelikelyoperates…``.
    """
    from eli.cognition.model_output_tokens import (
        contains_hard_cut_marker,
        strip_special_tokens,
    )

    head_buffer = ""
    started = False
    max_head = 80
    possible_prefixes = {
        "", "e", "el", "eli", "eli:",
        "a", "as", "ass", "assi", "assis", "assist", "assista",
        "assistan", "assistant", "assistant:",
        "ai", "ai:",
    }

    def _mid_sanitize(raw: str) -> str:
        if contains_hard_cut_marker(raw):
            return strip_special_tokens(raw, strip_edges=False)
        # Fast path: most chunks have no scaffolding — keep bytes intact.
        if "<" not in raw and "[" not in raw:
            return raw
        return strip_special_tokens(raw, strip_edges=False)

    for chunk in chunks:
        raw = chunk.get("response", "") if isinstance(chunk, dict) else str(chunk or "")
        if not raw:
            continue
        if started:
            if contains_hard_cut_marker(raw):
                cleaned = _mid_sanitize(raw)
                if cleaned:
                    yield {"response": cleaned}
                return
            cleaned = _mid_sanitize(raw)
            if cleaned:
                yield {"response": cleaned}
            continue
        head_buffer += raw
        log.debug(f"[GGUF][RAW_HEAD] {head_buffer[:400]!r}")
        if contains_hard_cut_marker(head_buffer):
            cleaned = _clean_eli_output(head_buffer)
            if cleaned:
                yield {"response": cleaned}
            return
        stripped = head_buffer.strip().lower()
        if stripped in possible_prefixes and len(head_buffer) < max_head:
            continue
        cleaned = _clean_eli_output(head_buffer)
        if cleaned:
            started = True
            yield {"response": cleaned}
            continue
        if len(head_buffer) >= max_head:
            started = True
            fallback = re.sub(r"^\s*(?:ELI|Assistant|AI)\s*:\s*", "", head_buffer, flags=re.I)
            # Preserve interior whitespace; only trim role-label leftovers.
            fallback = strip_special_tokens(fallback, strip_edges=False)
            if fallback.strip():
                yield {"response": fallback}

    if not started and head_buffer:
        cleaned = _clean_eli_output(head_buffer)
        if cleaned:
            yield {"response": cleaned}


_llm: Optional[Llama] = None
_live_runtime_override: Optional[Dict[str, Any]] = None
# What the last load asked for and loaded (requested/effective, plan, per device), as written to runtime_snapshot.json.
_ELI_EFFECTIVE_RUNTIME_REPORT: Dict[str, Any] = {}
_load_failed: bool = False  # sentinel: don't retry after a confirmed failure
_last_load_error: Optional[str] = None
try:
    from eli.runtime.native_locks import LLAMA_CPP_NATIVE_LOCK as _LLM_CALL_LOCK
except Exception:
    _LLM_CALL_LOCK = threading.RLock()

# Foreground preemption: a turn or a requested load sets _FG_PRIORITY; background calls yield (ELI_FG_PREEMPT=0: off).
try:
    from eli.runtime.native_locks import FOREGROUND_WAITING as _FG_PRIORITY, foreground_waiting
except Exception:
    _FG_PRIORITY = threading.Event()

    @contextmanager
    def foreground_waiting():
        _FG_PRIORITY.set()
        try:
            yield
        finally:
            _FG_PRIORITY.clear()
# Keep the ctypes abort callback alive for the process lifetime.
_LLAMA_ABORT_CB = None
# Set at shutdown to abort every in-flight generation at the next token (a native call cannot be killed mid-thread).
_SHUTDOWN = threading.Event()
# Set by Stop during chat generation: the same cooperative abort, without tearing down the model.
_USER_CANCEL = threading.Event()
# Set while the loaded model is let go of (unload or switch): every call on it stops at its next token or in its prompt evaluation.
_LETTING_GO = threading.Event()
_bg_tls = threading.local()


def signal_shutdown() -> None:
    """Abort ALL in-flight generations at the next token (foreground and background).
    Idempotent; called first thing in engine shutdown."""
    _SHUTDOWN.set()


def clear_shutdown() -> None:
    _SHUTDOWN.clear()


def request_cancel_generation() -> None:
    """Abort the current user-facing generation at the next token."""
    _USER_CANCEL.set()


def clear_cancel_generation() -> None:
    _USER_CANCEL.clear()


def is_cancel_requested() -> bool:
    return _USER_CANCEL.is_set()


def is_shutting_down() -> bool:
    return _SHUTDOWN.is_set()


@contextmanager
def allow_one_call_during_shutdown():
    """Exempt one deliberate call (the shutdown-time session summary) from the
    abort-on-shutdown check below, without affecting any other caller."""
    _bg_tls.allow_during_shutdown = True
    try:
        yield
    finally:
        _bg_tls.allow_during_shutdown = False


def set_background_inference(flag: bool) -> None:
    """Mark the CURRENT thread's generations as background (daemon) work — they
    install a cooperative abort so a foreground turn can preempt them."""
    _bg_tls.background = bool(flag)


def is_background_inference() -> bool:
    return bool(getattr(_bg_tls, "background", False))


@contextmanager
def as_background():
    """The calls made inside are background work a turn can take over, and the thread's mark is put back as it was:
    a job run on its caller's thread left the mark set, and the caller's later calls were capped, deferred or
    preempted; one run inside other background work cleared it."""
    was = is_background_inference()
    set_background_inference(True)
    try:
        yield
    finally:
        set_background_inference(was)


def set_job_inference(flag: bool) -> None:
    """Mark the CURRENT thread as running a job someone asked for. Daemons skip a round when a
    conversation is live; a job waits for its turn and runs a call again if a turn cut it short."""
    _bg_tls.job = bool(flag)


def is_job_inference() -> bool:
    return bool(getattr(_bg_tls, "job", False))


def note_held_back(reason: str) -> None:
    """This thread's call comes back empty without the model having answered it, for `reason`: one
    quiet line in the log, and last_call_held_back() tells the caller. Empty answers came back in a
    thousandth of a second with nothing said, and callers read them as the model's answer (CHAT)."""
    _bg_tls.held_back = str(reason or "it was held back")
    log.debug("[GGUF] call not answered: %s", _bg_tls.held_back)


def last_call_held_back() -> str:
    """Why this thread's last model call came back empty without the model answering it (a turn took
    the model, the owner is active, ELI is shutting down, it ran out of its time); '' when it ran."""
    return str(getattr(_bg_tls, "held_back", "") or "")


@contextmanager
def time_bound(seconds: float):
    """Model calls on this thread stop at the next token once `seconds` have passed; such a call comes
    back empty and last_call_held_back() says it ran out of time. The caller derives `seconds` (the
    session summary at shutdown: from this model's measured speed and the summary's token budget)."""
    before = getattr(_bg_tls, "deadline", None)
    _bg_tls.deadline = time.monotonic() + max(0.0, float(seconds))
    try:
        yield
    finally:
        _bg_tls.deadline = before


def _past_time_bound() -> bool:
    deadline = getattr(_bg_tls, "deadline", None)
    return deadline is not None and time.monotonic() >= deadline


def _fg_preempt_enabled() -> bool:
    return os.environ.get("ELI_FG_PREEMPT", "1").strip().lower() not in ("0", "false", "no", "off")


def _stopped_by_shutdown() -> bool:
    """Shutdown is signalled and this call is not the one exempted for it: the call does not start a
    decode at all. One that waited (for a quiet foreground, for the lock) through the signal went
    ahead, the decode was aborted while teardown unloaded the model, and the process died (SIGSEGV)."""
    return _SHUTDOWN.is_set() and not getattr(_bg_tls, "allow_during_shutdown", False)


def _should_abort_generation(background: bool) -> bool:
    """True when an in-flight generation should yield at the next token: shutdown is
    signalled (aborts ANY call, except one deliberately exempted via
    allow_one_call_during_shutdown), the user clicked Stop (aborts ANY call), or — for
    BACKGROUND calls with preemption enabled — a foreground turn is waiting on the
    shared lock. A call under time_bound() also stops once its time is up."""
    if _USER_CANCEL.is_set():
        return True
    if _SHUTDOWN.is_set() and not getattr(_bg_tls, "allow_during_shutdown", False):
        return True
    if _LETTING_GO.is_set():             # the model is being unloaded or replaced (_let_go_of_model)
        if background:
            _bg_tls.cut_short = True
        return True
    if bool(background) and _fg_preempt_enabled() and _FG_PRIORITY.is_set():
        _bg_tls.cut_short = True
        return True
    if _past_time_bound():
        _bg_tls.cut_short = _bg_tls.out_of_time = True
        return True
    return False


def _install_llama_abort_callback(llm) -> None:
    """Abort prompt prefill and token generation when shutdown/cancel is signalled.

    StoppingCriteria runs only between output tokens; llama_set_abort_callback also interrupts
    llama_decode during prefill. One callback serves every context and is never replaced: llama.cpp
    keeps only the pointer, and a replaced one was called after it was freed (SIGSEGV).
    """
    global _LLAMA_ABORT_CB
    try:
        import ctypes
        from llama_cpp import llama_cpp as _lc

        if _LLAMA_ABORT_CB is None:
            @_lc.ggml_abort_callback
            def _abort_cb(_data):
                return bool(_should_abort_generation(is_background_inference()))

            _LLAMA_ABORT_CB = _abort_cb
        _lc.llama_set_abort_callback(llm.ctx, _LLAMA_ABORT_CB, ctypes.c_void_p(None))
    except Exception:
        _SWLOG.debug("llama abort callback install failed", exc_info=True)


def _native_abort(llm, on: bool) -> None:
    """The decode's abort callback on the loaded model's context, or off it. Only while `llm` is still the
    loaded model, checked under _HANDING_OVER: an unload closes it only after it is no longer _llm."""
    if _LLAMA_ABORT_CB is None or Llama is None or not isinstance(llm, Llama):
        return
    try:
        import ctypes
        from llama_cpp import llama_cpp as _lc
        with _HANDING_OVER:
            ctx = getattr(getattr(llm, "_ctx", None), "ctx", None)
            if llm is not _llm or ctx is None:
                return
            _lc.llama_set_abort_callback(ctx, _LLAMA_ABORT_CB if on else _lc.ggml_abort_callback(),
                                         ctypes.c_void_p(None))
    except Exception:
        _SWLOG.debug("llama abort callback not switched", exc_info=True)


class _AbortWhileReading:
    """The decode's abort callback is for reading the prompt, which no stopping check can interrupt.
    llama.cpp calls it at every step it computes on the processor, and each call waits for Python's
    interpreter lock: with a 35B model's experts in RAM that was 112 calls a reply token, and while another
    of ELI's threads was busy 65 tokens took 41.5 s with it on and 6.4 s with it off (3.2 s with nothing
    else running). Once the first token is out, the stopping checks run at every token and stop the call
    as the callback would; the callback is off until the call gives the model back. First of a call's
    stopping checks."""

    def __init__(self, llm):
        self.llm = llm
        self.reading = True

    def start(self) -> None:
        """The call has the model; its prompt is read next."""
        self.reading = True
        _native_abort(self.llm, True)

    def __call__(self, input_ids, logits) -> bool:
        if self.reading:
            self.reading = False
            _native_abort(self.llm, False)
        return False

    def end(self) -> None:
        """The call is about to give the model back: as it found it."""
        _native_abort(self.llm, True)


def _make_stopping_criteria(background: bool):
    """Cooperative abort installed on EVERY generation (see _should_abort_generation).
    Returns None only when llama_cpp is unavailable."""
    try:
        from llama_cpp import StoppingCriteriaList
    except Exception:
        return None

    def _crit(input_ids, logits) -> bool:
        return _should_abort_generation(background)

    return StoppingCriteriaList([_crit])


def load_request(model_path, settings: Optional[Dict[str, Any]] = None, **overrides):
    """What the operator asked to load this model with (eli/core/load_plan.Request): the environment
    first, then the settings, then `overrides` (the window's own boxes). Context 0 is auto; a GPU-layer
    count counts only for the model and context it was set for (pinned_gpu_layers_for_model), else as
    many layers as fit."""
    from eli.core import config
    from eli.core.load_plan import Request
    from eli.core.runtime_settings import _resolve_gpu_split, pinned_gpu_layers_for_model
    settings = settings if settings is not None else _load_runtime_settings()
    n_ctx = int(_env_int("ELI_GGUF_N_CTX", None) or _as_int(_runtime_value(settings, "n_ctx", "context_size"), 0) or 0)
    n_gpu_layers = _env_int("ELI_GGUF_N_GPU_LAYERS", None)
    if n_gpu_layers is None:
        try:
            n_gpu_layers = pinned_gpu_layers_for_model(model_path, settings, current_ctx=n_ctx or None)
        except Exception:
            log.debug("[GGUF] gpu-layer pin provenance unavailable", exc_info=True)
    ts, main_gpu, split_mode = _resolve_gpu_split(settings)
    _force_cpu = str(os.environ.get("ELI_FORCE_CPU", "")).strip().lower() in ("1", "true", "yes", "on")
    cache_k, cache_v = _cache_types(settings)
    req = Request(
        model_path=str(model_path),
        n_ctx=n_ctx,
        n_gpu_layers=None if n_gpu_layers is None else int(n_gpu_layers),
        n_batch=int(_env_int("ELI_GGUF_N_BATCH", None)
                    or _as_int(_runtime_value(settings, "batch_size", "n_batch"), config.get_gguf_n_batch())),
        n_threads=int(_env_int("ELI_GGUF_THREADS", None) or _as_int(_runtime_value(settings, "cpu_threads", "n_threads"), 0)),
        cache_type_k=cache_k, cache_type_v=cache_v,
        use_mmap=_as_bool(_runtime_value(settings, "use_mmap", default=True), True),
        use_mlock=_as_bool(_runtime_value(settings, "use_mlock", default=False), False),
        fit_priority=str(os.environ.get("ELI_FIT_PRIORITY") or settings.get("fit_priority") or ""),
        tensor_split=str(os.environ.get("ELI_GGUF_TENSOR_SPLIT") or ts or ""),
        gpu_devices=str(os.environ.get("ELI_GPU_DEVICES") or settings.get("gpu_devices") or ""),
        split_mode=str(os.environ.get("ELI_GGUF_SPLIT_MODE") or split_mode or ""),
        main_gpu=_as_int(os.environ.get("ELI_GGUF_MAIN_GPU") or main_gpu, 0),
        cpu_only=_force_cpu or str(settings.get("compute_mode") or "").strip().lower() == "cpu"
        or str(os.environ.get("ELI_FORCE_GPU_LAYERS", "")).strip() == "0",
        # set by the user (typed in Settings, or the operator's variable): the planner never raises it
        batch_typed=bool(_env_int("ELI_GGUF_N_BATCH", None))
        or str(settings.get("batch_size_source") or "").strip().lower() == "user",
    )
    for key, value in overrides.items():
        if value is not None and hasattr(req, key):
            setattr(req, key, value)
    return req


def _as_bool(value, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _new_llama(plan):
    """llama.cpp's model built as the plan says, experts kept in RAM where it says so."""
    from llama_cpp import Llama
    from eli.cognition.model_load_diagnostics import llama_accepts
    kwargs = llama_accepts(Llama, plan.llama_kwargs())
    if plan.experts_in_ram is None or int(plan.n_gpu_layers) <= 0:
        return Llama(**kwargs)
    from eli.core import moe_offload
    layers = None if int(plan.experts_in_ram) >= int(plan.blocks) else int(plan.experts_in_ram)
    with moe_offload.expert_offload_params(layers):
        return Llama(**kwargs)


def _let_go_of(err: BaseException) -> None:
    """Free what a failed load put on the cards before anything measures them again. The half-built
    Llama lives on in the error's traceback, in the frames of its own __init__: a 27B that ran out of
    VRAM with its weights already on the cards still held them while the load was planned again, and
    the new plan saw 1.2 GB free and put 1 layer of 65 on a card."""
    import gc
    import traceback
    log.debug("[LOAD_PLAN] the load that failed", exc_info=err)
    seen = set()
    while err is not None and id(err) not in seen:
        seen.add(id(err))
        if err.__traceback__ is not None:
            traceback.clear_frames(err.__traceback__)
        err = err.__cause__ or err.__context__
    gc.collect()


def _build_with_plan(plan, req, model_path):
    """Load the plan. A load that runs out of memory (another program took some between the plan and
    the load) is planned again from what is free then; a file or runtime this build cannot read is
    explained and not retried."""
    from dataclasses import replace as _replace
    from eli.core import load_plan
    from eli.cognition.model_load_diagnostics import (
        ModelLoadError, capture_llama_log, deactivate_gpu_pack, explain_load_failure,
        gpu_pack_is_too_old, harden_llama_destructor, is_retryable_load_failure, kv_cache_refused)
    harden_llama_destructor()
    dropped_pack = False
    for attempt in range(1, 4):
        lines: list = []
        try:
            with capture_llama_log() as lines, load_plan.watching_the_load(plan):
                return _new_llama(plan), lines, plan, req
        except Exception as err:
            _let_go_of(err)
            load_plan.forget_plans()         # the plan did not hold: none made before stands for reuse
            if (plan.cache_type_k or plan.cache_type_v) and kv_cache_refused(lines) and not _kv_cache_refused:
                globals()["_kv_cache_refused"] = True
                log.warning("[LOAD_PLAN] llama.cpp refused a %s KV cache here (it needs flash attention); "
                            "planning again with the default cache", plan.cache_type_k or plan.cache_type_v)
                req = _replace(req, cache_type_k="", cache_type_v="")
                plan = load_plan.plan(req) or load_plan.as_asked(req)
                continue
            if not is_retryable_load_failure(lines):
                if not dropped_pack and gpu_pack_is_too_old() and deactivate_gpu_pack():
                    # the pack in the way of a model only the bundled runtime reads: drop it and try that
                    dropped_pack = True
                    globals()["Llama"] = __import__("importlib").import_module("llama_cpp").Llama
                    log.warning("[LOAD_PLAN] the GPU pack cannot read this model; loading on the bundled "
                                "runtime (slower; reinstall the pack once a build reads it)")
                    plan = load_plan.plan(req) or load_plan.as_asked(req)
                    continue
                msg = explain_load_failure(err, lines, model_path, gpu_layers=plan.n_gpu_layers)
                globals()["_last_load_error"] = msg
                e = ModelLoadError(msg)
                e.retryable = False
                raise e from err
            msg = explain_load_failure(err, lines, model_path, gpu_layers=plan.n_gpu_layers)
            if attempt >= 3 or (plan.n_gpu_layers == 0 and not plan.devices):     # already on the processor
                globals()["_last_load_error"] = msg
                e = ModelLoadError(msg)
                e.retryable = True
                raise e from err
            def _same(a, b):
                return (a.n_gpu_layers, a.n_ctx, a.n_batch, a.tensor_split, a.experts_in_ram) == (
                    b.n_gpu_layers, b.n_ctx, b.n_batch, b.tensor_split, b.experts_in_ram)
            fresh = load_plan.plan(req)
            if fresh is None or _same(fresh, plan):
                fresh = load_plan.on_processor(req)
            if _same(fresh, plan) or getattr(fresh, "cannot_fit", False):
                # the same plan again would only fail again
                if getattr(fresh, "cannot_fit", False):
                    msg = f"{msg}\n{fresh.notes[-1]}"
                globals()["_last_load_error"] = msg
                e = ModelLoadError(msg)
                e.retryable = True
                raise e from err
            log.warning("[LOAD_PLAN] the load did not fit (%s); planned again for the memory free now: %s",
                        msg.splitlines()[0][:200], fresh.describe())
            plan = fresh
    raise RuntimeError("unreachable")


def _warm_up(llm, plan) -> bool:
    """One full batch through the model right after the load, so llama.cpp's working buffers on the
    cards are at their size before anyone else takes the card. They grow on the first call otherwise:
    with a headset's runtime started after the load, that call failed inside CUDA and took ELI with
    it. What the batch took is measured here (load_plan.note_headroom) rather than on the first reply.
    True when it ran; nothing on the processor-only path, where there is no card to keep."""
    try:
        if plan is None or plan.cpu_only or int(plan.n_gpu_layers or 0) == 0 or not plan.devices:
            return False
        n = int(getattr(llm, "n_batch", 0) or plan.n_batch or 0)
        if n <= 0:
            return False
        tokens = list(llm.tokenize(("a " * n).encode("utf-8"), add_bos=True))[:n]
        if not tokens:
            return False
        llm.eval(tokens)
        llm.reset()
        from eli.core import load_plan
        load_plan.note_headroom()
        return True
    except Exception:
        log.debug("[LOAD_PLAN] the warm-up batch did not run", exc_info=True)
        return False


def _note_headroom() -> None:
    """After a generation call: what each card gave up since the load (eli/core/load_plan.py)."""
    try:
        from eli.core import load_plan
        load_plan.note_headroom()
    except Exception:
        log.debug("[LOAD_PLAN] headroom not measured", exc_info=True)


def _requested_and_effective(plan, llm) -> tuple:
    """What the load was asked for (the plan's starting point: the user's settings with "auto"
    worked out) and what is loaded, read from the live model where it says, the plan where not:
    llama.cpp can change a value as it builds the model, and the report must say what is."""
    def _live(read, fallback):
        try:
            value = read()
            return int(value) if value is not None else int(fallback)
        except Exception:
            return int(fallback)
    effective = {
        "n_ctx": _live(lambda: llm.n_ctx(), plan.n_ctx),
        "n_gpu_layers": _live(lambda: llm.model_params.n_gpu_layers, plan.n_gpu_layers),
        "n_threads": _live(lambda: llm.n_threads, plan.n_threads),
        "n_batch": _live(lambda: llm.n_batch, plan.n_batch),
    }
    asked = dict(plan.asked or {})
    requested = {"n_ctx": int(asked.get("n_ctx") or effective["n_ctx"]),
                 "n_gpu_layers": int(asked.get("n_gpu_layers") if asked.get("n_gpu_layers") is not None
                                     else effective["n_gpu_layers"]),
                 "n_threads": effective["n_threads"],
                 "n_batch": int(asked.get("n_batch") or effective["n_batch"])}
    return requested, effective


# One load at a time, handed out only when whole; an unload counts instead of waiting, and a late load closes what it made.
_LOADING = threading.RLock()
_HANDING_OVER = threading.Lock()
_unloads = 0

# Only a user action loads a model; background callers get none. A failed load is remembered per file.
_FAILED_LOADS: Dict[tuple, str] = {}
_REFUSALS_SAID: set = set()


def _file_identity(path) -> Optional[tuple]:
    """(resolved path, size, change time): a file replaced or rewritten is a new file."""
    try:
        p = Path(path).expanduser().resolve()
        st = p.stat()
        return (str(p), int(st.st_size), int(st.st_mtime_ns))
    except OSError:
        return None


def remembered_load_failure(path) -> str:
    """Why this file did not load the last time, unchanged since; "" when it has not failed."""
    key = _file_identity(path) if str(path or "").strip() else None
    return _FAILED_LOADS.get(key, "") if key else ""


def _remember_load_failure(path, why: str) -> None:
    key = _file_identity(path) if str(path or "").strip() else None
    if key:
        _FAILED_LOADS[key] = str(why or "it did not load")


def _lazy_load_refused() -> str:
    """Why the configured model is not loaded for this caller ("" when it may be): nothing loads one
    while the user is choosing, and only the user's own turn loads one unasked."""
    from eli.core import load_plan
    if load_plan.choice_pending():
        return "the user is choosing a model in the start-up window"
    if getattr(_bg_tls, "may_load", False):
        return ""
    if is_background_inference() or getattr(_bg_tls, "job", False):
        return "background work does not load a model"
    try:
        from eli.kernel.request_context import in_user_turn
        if in_user_turn():
            return ""
    except ImportError:
        log.debug("[GGUF] turn context unavailable", exc_info=True)
    return "no model is loaded, and only the user's own action loads one"


@contextmanager
def loads_allowed():
    """Lets this thread load the configured model when none is loaded: for a caller that is the
    user's own action outside a turn (a tool run from the command line)."""
    before = getattr(_bg_tls, "may_load", False)
    _bg_tls.may_load = True
    try:
        yield
    finally:
        _bg_tls.may_load = before


def load_model(force_reload: bool = False, *, request=None):
    """The loaded model, loading it if needed: the configured model, or `request`
    (eli/core/load_plan.Request), with the plan for this machine now (eli/core/load_plan.py).

    With neither `force_reload` nor `request`, only the user's own turn loads a model that is not
    loaded (_lazy_load_refused); anyone else gets None. A model that failed to load is not tried
    again that way; an explicit load is the user picking again and tries it."""
    global _llm

    if _llm is not None and not force_reload and request is None:
        return _llm
    explicit = bool(force_reload) or request is not None
    if not explicit:
        why = _lazy_load_refused()
        if not why:
            try:
                why = remembered_load_failure(_model_path_to_load() or "")
            except FileNotFoundError:
                why = ""
        if why:
            globals()["_last_error"] = why
            if why not in _REFUSALS_SAID:
                _REFUSALS_SAID.add(why)
                log.debug(f"[GGUF] not loading the model: {why.splitlines()[0]}")
            return None
    # A caller inside a model call does not wait for a load on another thread (each would wait for the other): it gets no model now.
    if not _LOADING.acquire(blocking=not (not explicit and _native_lock_held_here())):
        globals()["_last_error"] = "a model is being loaded"
        return None
    try:
        if _llm is not None and not force_reload and request is None:
            return _llm
        if _SHUTDOWN.is_set() and not getattr(_bg_tls, "allow_during_shutdown", False):
            raise RuntimeError("ELI is shutting down: the model is not being loaded")
        target = request.model_path if request is not None else None
        if explicit and target:
            _FAILED_LOADS.pop(_file_identity(target), None)       # the user picked it again
        unloads_before = _unloads
        try:
            llm = _load_model_now(request)
        except FileNotFoundError:
            raise
        except Exception as err:
            try:
                _remember_load_failure(target or _model_path_to_load() or "", str(err))
            except FileNotFoundError:
                log.debug("[GGUF] the model that failed is gone; nothing to remember", exc_info=True)
            raise
        _loaded_path = str((globals().get("_live_runtime_params") or {}).get("model_path") or "")
        if _loaded_path:
            _FAILED_LOADS.pop(_file_identity(_loaded_path), None)
        with _HANDING_OVER:
            if _unloads == unloads_before:
                _llm = llm
                return llm
    finally:
        _LOADING.release()
    with _LLM_CALL_LOCK:
        llm.close()
    raise RuntimeError("the model was unloaded while it was loading")


# Card readings after a close, until two agree (a driver may free memory late): the pause and the most taken.
_FREED_POLL_S = 0.25
_FREED_READINGS = 8


def _let_go_of_model(*, count_as_unload: bool) -> None:
    """Free the loaded model: every call on it stops at its next token (or inside its prompt's
    evaluation) rather than being waited for, its saved states are forgotten, it is closed, and the
    memory it held on each card is seen to come back before anything is planned in its place (on a
    switch; an unload plans nothing after it). An unload counts (`count_as_unload`) so a load running
    meanwhile closes what it made; a switch's own release does not."""
    global _llm, _unloads
    from eli.core import load_plan
    had = _llm is not None
    # the cards are read for a switch only: an unload (at exit too) has nothing to plan after it
    before = {d.index: d.free_mb for d in load_plan.devices()} if had and not count_as_unload else {}
    _LETTING_GO.set()
    try:
        with _LLM_CALL_LOCK:
            forget_saved_states()
            with _HANDING_OVER:
                if count_as_unload:
                    _unloads += 1
                closing, _llm = _llm, None
            if closing is not None:
                try:
                    closing.close()
                except Exception:
                    log.debug("[GGUF] closing the model raised", exc_info=True)
    finally:
        _LETTING_GO.clear()
    if not had or not before:
        return
    planned = {int(d.get("index", -1)): float(d.get("planned_mb") or 0.0)
               for d in ((_ELI_EFFECTIVE_RUNTIME_REPORT.get("load_plan") or {}).get("devices") or [])}
    now, last = dict(before), None
    for _ in range(_FREED_READINGS):
        now = {d.index: d.free_mb for d in load_plan.devices()}
        if now == last:
            break
        last = now
        time.sleep(_FREED_POLL_S)
    back = "; ".join(f"device {i}: {now.get(i, 0) - before[i]} MB back of {planned.get(i, 0.0):.0f} MB it held"
                     for i in sorted(before))
    held = [i for i in before if planned.get(i, 0.0) > 0 and now.get(i, 0) - before[i] <= 0]
    if held:
        log.warning(f"[LOAD_PLAN] the previous model is closed but its memory has not come back ({back}): "
                    f"something still holds it, and the next model is planned for what is free now")
    else:
        log.info(f"[LOAD_PLAN] the previous model is closed ({back})")


def _load_model_now(request=None):
    """A new model, not yet handed to anyone."""
    global _ELI_EFFECTIVE_RUNTIME_REPORT

    import time as _time
    from pathlib import Path as _Path
    from eli.core import load_plan

    # Resolve the path before dropping the handle: a reload that cannot succeed must not destroy the loaded model.
    settings = _load_runtime_settings()
    model_path = request.model_path if request is not None else _model_path_to_load()
    if not model_path:
        raise FileNotFoundError("No GGUF model path configured")
    model_path = _Path(model_path).expanduser().resolve()
    if not model_path.exists():
        raise FileNotFoundError(f"GGUF model not found: {model_path}")

    # What this llama.cpp cannot run is said before the loaded model is let go of (model_load_diagnostics.cannot_run).
    from eli.cognition.model_load_diagnostics import (
        ModelLoadError as _ModelLoadError,
        cannot_run as _cannot_run,
        preflight_gguf_model as _preflight_gguf_model,
    )
    # (the processor check first: a runtime this processor cannot run is not called at all; a runtime that
    # did not load in this process is said as it is, with its remedy)
    from eli.core.llama_cpu_compat import preflight_runtime as _cpu_preflight, runtime_failure_notice

    def _runtime_loaded():
        return ". ".join(runtime_failure_notice(RUNTIME_ERROR)) if RUNTIME_ERROR else None

    for _check in (_runtime_loaded, lambda: _preflight_gguf_model(model_path), _cpu_preflight,
                   lambda: _cannot_run(model_path)):
        _preflight_msg = _check()
        if _preflight_msg:
            globals()["_last_load_error"] = _preflight_msg
            _pe = _ModelLoadError(_preflight_msg)
            _pe.retryable = False
            raise _pe

    # Let go of the current model before planning the next, so the plan sees the cards as the new model will.
    _let_go_of_model(count_as_unload=False)

    # Place the embedder before planning so the plan sees what it holds; after the let-go, as its lock waits for the model's.
    if not _native_lock_held_here():
        _place_embedder()

    # Co-resident vision: the small fast model loads first so the plan below sees the memory it takes.
    if bool(_runtime_value(settings, "vision_coresident", default=False)):
        try:
            from eli.perception import vision as _eli_vision
            _rok, _rreason = _eli_vision.load_resident_fast_model()
            if not _rok:
                log.debug(f"[GGUF] co-resident vision: fast model not loaded ({_rreason})")
        except Exception as _co_err:
            log.debug(f"[GGUF] co-resident vision setup skipped: {_co_err}")

    req = request if request is not None else load_request(model_path, settings)
    req.model_path = str(model_path)
    plan = load_plan.plan(req) or load_plan.as_asked(req)
    for note in plan.notes:
        log.info("[LOAD_PLAN] %s", note)
    log.info("[LOAD_PLAN] %s: %s", model_path.name, plan.describe())
    if getattr(plan, "cannot_fit", False):
        # a load the plan knows cannot fit only runs out of memory, minutes later: said now instead
        from eli.cognition.model_load_diagnostics import ModelLoadError
        globals()["_last_load_error"] = plan.notes[-1]
        _err = ModelLoadError(plan.notes[-1])
        _err.retryable = False
        raise _err

    _pre_load_rss = 0
    try:
        from eli.runtime.inference_footprint import capture_process_rss_bytes as _cap_rss
        _pre_load_rss = int(_cap_rss())
    except Exception:
        log.debug("[GGUF] pre-load RSS capture skipped", exc_info=True)

    llm, _load_log, plan, req = _build_with_plan(plan, req, model_path)
    try:
        load_plan.watch_headroom(plan)       # what llama.cpp takes on each card from here is measured
    except Exception:
        log.debug("[LOAD_PLAN] headroom watch not started", exc_info=True)
    _warm_up(llm, plan)                      # its buffers at size now, not on the first reply

    _kv_loaded = None
    try:
        # llama.cpp's own KV size for this model replaces the estimate from its header
        from eli.core.gguf_sizes import record_load_report, loaded_cache_types
        record_load_report(model_path, _load_log)
        _kv_loaded = loaded_cache_types(_load_log)
    except Exception:
        log.debug("[GGUF] KV report not recorded", exc_info=True)

    _held = ""
    if plan.notes and not any("fit as asked" in n for n in plan.notes):
        try:
            from eli.core.hardware_profile import describe_vram_holders, vram_holders
            _held = describe_vram_holders(vram_holders(), total_mb=sum(d.total_mb for d in plan.devices) or None)
        except Exception:
            log.debug("[GGUF] VRAM holders unavailable", exc_info=True)
        if _held:
            log.warning(f"[LOAD_PLAN] other programs are using GPU memory: {_held}. Close them or have "
                        f"them release the GPU, then reload the model to get the rest of your settings.")

    requested, effective = _requested_and_effective(plan, llm)
    gpu_supported = bool(plan.devices)
    payload = {
        "provider": "gguf",
        "model_path": str(model_path),
        "model_name": model_path.name,
        "loaded": True,
        "pid": os.getpid(),
        "ts": _time.time(),
        "runtime_contract": "requested_effective_split",
        "runtime_source": "load_model_effective",
        "requested": requested,
        "effective": effective,
        "load_plan": {"text": plan.describe(), "notes": list(plan.notes), "measured": bool(plan.measured),
                      "devices": [{"index": d.index, "name": d.name, "description": d.description,
                                   "free_mb": d.free_mb, "total_mb": d.total_mb,
                                   "planned_mb": round(plan.use_mb.get(d.index, 0.0))} for d in plan.devices]},
        "gpu_offload_supported": gpu_supported,
        "load_mode": "GPU" if plan.n_gpu_layers != 0 else "CPU",          # -1: every layer
        "n_ctx": effective["n_ctx"],
        "n_gpu_layers": effective["n_gpu_layers"],
        "n_threads": effective["n_threads"],
        "n_batch": effective["n_batch"],
        "batch_size": effective["n_batch"],
        "requested_n_ctx": requested["n_ctx"],
        "requested_n_gpu_layers": requested["n_gpu_layers"],
        "requested_n_threads": requested["n_threads"],
        "requested_n_batch": requested["n_batch"],
        # the cache llama.cpp says it made; what was asked for when it did not say
        "cache_type_k": (_kv_loaded[0] if _kv_loaded else (plan.cache_type_k or "f16")),
        "cache_type_v": (_kv_loaded[1] if _kv_loaded else (plan.cache_type_v or plan.cache_type_k or "f16")),
        "flash_attn": bool(plan.flash_attn),
        "tensor_split": plan.tensor_split,
        "split_mode": plan.split_mode,
        "main_gpu": plan.main_gpu,
        "moe_expert_offload": plan.experts_in_ram is not None,
        "moe_experts_in_ram_layers": plan.experts_in_ram,
        "moe_expert_layers": int(getattr(plan, "expert_layers", 0) or 0),
        "vram_free_mb_at_load": int(sum(d.free_mb for d in plan.devices)) if plan.devices else None,
        "vram_held_by_others": _held,
    }
    globals()["_last_params"] = {
        "n_ctx": effective["n_ctx"], "n_gpu_layers": effective["n_gpu_layers"],
        "n_threads": effective["n_threads"], "n_batch": effective["n_batch"],
        "model_path": str(model_path), "load_mode": payload["load_mode"],
        "moe_expert_offload": payload["moe_expert_offload"],
    }
    try:
        from eli.runtime.inference_footprint import record_load_memory as _rec_mem
        payload["live_inference_memory"] = _rec_mem(llm, pre_load_rss_bytes=_pre_load_rss)
    except Exception:
        log.debug("[GGUF] live inference memory record skipped", exc_info=True)
    globals()["_live_runtime_params"] = dict(payload)
    globals()["_last_load_error"] = None
    globals()["_last_error"] = None
    _ELI_EFFECTIVE_RUNTIME_REPORT = dict(payload)
    _write_shared_runtime_snapshot(payload)
    _install_llama_abort_callback(llm)
    return llm


def _place_embedder() -> None:
    """The memory embedder in its place (vector_store.ready()), never while this thread holds the
    model lock: ready() takes the embedder's own lock, and an embedding takes that lock and then the
    model lock. A reload that held the model lock and waited for the embedder's met an embedding
    that held the embedder's and waited for the model's, and both stopped for good."""
    from eli.memory.vector_store import get_vector_store
    _store = get_vector_store()
    if _store is not None:
        _store.ready()


def _format_prompt(system: Optional[str], user: str, *, think: Optional[bool] = None) -> str:
    """Format a prompt in the loaded model's own chat format.

    The model's own template (`tokenizer.chat_template`, rendered by chat_template) first; the
    family formats only for a file without one. `think` switches reasoning through that
    template; None leaves the template's own default.

    Also notes where the part that does not depend on the message ends (_stable_prefix_var):
    the model state there is kept and reused by the next prompt that starts the same way.
    """
    text = _format_chat(system, user, think=think)
    fixed = ""
    if str(system or "").strip():
        try:
            a, b = _format_chat(system, "A", think=think), _format_chat(system, "B", think=think)
            fixed = os.path.commonprefix([a, b])
            fixed = fixed if text.startswith(fixed) else ""
        except Exception:
            _SWLOG.debug("fixed prompt part not found", exc_info=True)
    _stable_prefix_var.set(fixed)
    return text


def _model_template():
    """The loaded model's own chat template (chat_template.Template), or None for a file that
    carries none that renders."""
    try:
        from eli.cognition import chat_template
        llm = globals().get("_llm")
        tpl = chat_template.for_model(llm, _gguf_model_metadata())
        if tpl is not None and tpl.hidden_markers:
            _show_control_tokens(llm)
        return tpl
    except Exception:
        _SWLOG.debug("model template unavailable", exc_info=True)
        return None


def _show_control_tokens(llm) -> None:
    """Read this model's replies with its control tokens in them: its reasoning markers are control
    tokens, which llama-cpp-python leaves out of a reply's text, so the reasoning could not be told from
    the answer. The markers then take the reasoning out (_strip_think_text, _strip_think_stream)."""
    if llm is None or getattr(llm, "_eli_shows_control_tokens", False):
        return
    plain = llm.detokenize

    def detokenize(tokens, prev_tokens=None, special=False):
        return plain(tokens, prev_tokens=prev_tokens, special=True)

    llm.detokenize = detokenize
    llm._eli_shows_control_tokens = True


def _prompt_for_call(system: Optional[str], prompt: str, *, structured: bool, max_tokens) -> str:
    """The prompt for one call, with reasoning on or off as the call needs (_thinking_wanted):
    through the model's own template when it has one, else the family format and a prefill."""
    think = _thinking_wanted(structured=structured, max_tokens=max_tokens)
    tpl = _model_template()
    if tpl is not None:
        from eli.cognition.chat_template import render_prompt
        if render_prompt(tpl, str(system or "").strip(), str(prompt or "").strip(), think=think) is not None:
            return _format_prompt(system, prompt, think=think)
    return _format_prompt(system, prompt) + _no_think_prefill(structured=structured, max_tokens=max_tokens)


def _format_chat(system: Optional[str], user: str, *, think: Optional[bool] = None) -> str:
    """The loaded model's own template filled in; the family format when it has none."""
    system = (system or "").strip()
    user = (user or "").strip()
    tpl = _model_template()
    if tpl is not None:
        from eli.cognition.chat_template import render_prompt
        rendered = render_prompt(tpl, system, user, think=think)
        if rendered is not None:
            return rendered
    model_path = get_model_path()
    fam = _resolve_family_for_loaded(path=model_path)

    # GLM / ChatGLM — [gMASK]<|system|>…<|user|>…<|assistant|> (must precede phi)
    if fam == "glm":
        parts = ["[gMASK]"]
        if system:
            parts.append(f"<|system|>{system}")
        parts.append(f"<|user|>{user}")
        parts.append("<|assistant|>")
        return "".join(parts)

    # Qwen / ChatML format (OpenHermes, Hermes, Dolphin, Zephyr, DeepSeek, Qwen…)
    if fam == "chatml":
        parts = []
        if system:
            parts.append(f"<|im_start|>system\n{system}<|im_end|>")
        parts.append(f"<|im_start|>user\n{user}<|im_end|>")
        # Prime the assistant turn — do NOT echo back the user message
        parts.append("<|im_start|>assistant\n")
        return "\n".join(parts)

    # Llama-3 instruct format
    if fam == "llama":
        parts = ["<|begin_of_text|>"]
        if system:
            parts.append(f"<|start_header_id|>system<|end_header_id|>\n\n{system}<|eot_id|>")
        parts.append(f"<|start_header_id|>user<|end_header_id|>\n\n{user}<|eot_id|>")
        parts.append("<|start_header_id|>assistant<|end_header_id|>\n\n")
        return "\n".join(parts)

    # Gemma format (no system role — fold system into the user turn)
    if fam == "gemma":
        _u = f"{system}\n\n{user}" if system else user
        return f"<start_of_turn>user\n{_u}<end_of_turn>\n<start_of_turn>model\n"

    # Phi-3 format
    if fam == "phi":
        parts = []
        if system:
            parts.append(f"<|system|>\n{system}<|end|>")
        parts.append(f"<|user|>\n{user}<|end|>")
        parts.append("<|assistant|>\n")
        return "\n".join(parts)

    # Mistral / Llama-2 [INST] format; no <s> here, llama.cpp prepends BOS itself.
    if fam == "mistral":
        if system:
            return f"[INST] <<SYS>>\n{system}\n<</SYS>>\n\n{user} [/INST]"
        return f"[INST] {user} [/INST]"

    # Generic fallback (works for most models not recognized above)
    if system:
        return system + "\n\nUser:\n" + user + "\n\nELI:\n"
    return user + "\n"


def _fit_generation_budget(llm, full_prompt: str, max_tokens):
    """Return (prompt, max_tokens) that fit the model's actual context window.

    1. prompt + generation <= effective n_ctx: a generation that does not fit is reduced.
    2. The prompt alone must leave room to answer: a floor derived from the window (n_ctx // 8,
       bounded), and the prompt gives way (head and tail kept) when it would eat it.
    Nothing caps how large a context ELI can use: it reads what the model actually loaded with.
    """
    try:
        n_ctx = int(_effective_ctx_limit(llm))
    except Exception:
        return full_prompt, int(max_tokens)
    if n_ctx <= 0:
        return full_prompt, int(max_tokens)

    gen_floor = max(96, min(512, n_ctx // 8))
    reserve = 32                      # BOS/EOS and template slack
    try:
        prompt_tokens = int(_estimate_prompt_tokens(llm, full_prompt))
    except Exception:
        return full_prompt, int(max_tokens)

    # (2) The prompt has eaten the room to answer: shrink it, keeping the head (system/persona) and the tail (recent turns).
    if prompt_tokens > n_ctx - gen_floor - reserve:
        budget = max(256, n_ctx - gen_floor - reserve)
        try:
            full_prompt = _truncate_prompt_to_tokens(llm, full_prompt, budget)
            after = int(_estimate_prompt_tokens(llm, full_prompt))
            log.debug("[GGUF][FIT] prompt %d tok > window %d; truncated head+tail to %d",
                      prompt_tokens, n_ctx, after)
            prompt_tokens = after
        except Exception:
            log.debug("[GGUF][FIT] prompt truncation failed", exc_info=True)

    # (1) Never ask for more than is left.
    available = max(1, n_ctx - prompt_tokens - reserve)
    requested = int(max_tokens) if max_tokens and int(max_tokens) > 0 else available
    fitted = max(1, min(requested, available))
    if fitted < requested:
        log.debug("[GGUF][FIT] max_tokens %d -> %d (prompt %d, window %d)",
                  requested, fitted, prompt_tokens, n_ctx)
    return full_prompt, fitted


# Model state at the end of a prompt's fixed part, reused by the next prompt that starts the same way.
_stable_prefix_var: "ContextVar[str]" = ContextVar("eli_stable_prompt_prefix", default="")
_SAVED_STATES: "OrderedDict[tuple, Dict[str, Any]]" = OrderedDict()
# The last prompts' tokens by model (id), to find where the next prompt stops matching them
_RECENT_PROMPTS: Dict[int, List[tuple]] = {}
# Saved states take at most this share of the memory free when one is added, and at most two full contexts' worth.
_SAVED_STATES_SHARE = 0.125


def forget_saved_states() -> None:
    """Drop every saved model state (a model was unloaded or replaced)."""
    _SAVED_STATES.clear()
    _RECENT_PROMPTS.clear()


def _saved_states_room() -> int:
    try:
        import psutil
        return int(psutil.virtual_memory().available * _SAVED_STATES_SHARE)
    except Exception:
        return 0


def _save_seq_state(llm) -> Optional[Any]:
    """The model's memory for its one sequence, as bytes llama.cpp can take back."""
    import ctypes
    from llama_cpp import llama_cpp as _lc
    size = int(_lc.llama_state_seq_get_size(llm._ctx.ctx, 0))
    if size <= 0:
        return None
    buf = (ctypes.c_uint8 * size)()
    got = int(_lc.llama_state_seq_get_data(llm._ctx.ctx, buf, size, 0))
    return (buf, got) if 0 < got <= size else None


def _load_seq_state(llm, saved, tokens) -> bool:
    """Put a saved memory back and tell llama-cpp-python which tokens it holds."""
    from llama_cpp import llama_cpp as _lc
    buf, got = saved
    llm._ctx.kv_cache_clear()
    if int(_lc.llama_state_seq_set_data(llm._ctx.ctx, buf, got, 0)) != got:
        llm.reset()
        llm._ctx.kv_cache_clear()
        return False
    llm.n_tokens = len(tokens)
    llm._input_ids[: len(tokens)] = tokens
    return True


def _common_start(a, b) -> int:
    """How many tokens two token lists begin with alike."""
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _note_recent_prompt(llm, tokens) -> None:
    """Keep this prompt's tokens with the last few, as many as two contexts hold: the next prompt's
    start is measured against them (_resume_from_saved_state)."""
    kept = _RECENT_PROMPTS.setdefault(id(llm), [])
    kept.append(tuple(tokens))
    try:
        hold = 2 * int(llm.n_ctx())
    except Exception:
        hold = 2 * len(tokens)
    while len(kept) > 1 and sum(len(k) for k in kept) > hold:
        kept.pop(0)


def _resume_from_saved_state(llm, full_prompt: str, *, create: bool) -> str:
    """Before a call: put back the longest saved state this prompt begins with, and keep the state at
    the points the next prompts are likely to begin with (the end of this prompt's fixed part, and
    where it stops matching a recent prompt). Only what follows the state put back is then read.
    Returns "saved" when a state was kept, "restored" when one was only put back, "" otherwise. Any
    failure leaves an ordinary full read; an abort is handed on as it is."""
    if os.environ.get("ELI_PROMPT_STATE_REUSE", "1").strip().lower() in ("0", "false", "no", "off"):
        return ""
    if not create and not any(e["llm"]() is llm for e in list(_SAVED_STATES.values())):
        return ""          # background work only puts back what a turn kept: nothing kept, nothing to read
    try:
        whole = llm.tokenize(full_prompt.encode("utf-8"), add_bos=True, special=True)
        batch = max(1, int(getattr(llm, "n_batch", 0) or 0))
        # points worth keeping a state at: past one batch and before the prompt's end
        points = set()
        fixed = _stable_prefix_var.get()
        if fixed and full_prompt.startswith(fixed) and len(fixed) < len(full_prompt):
            points.add(_common_start(llm.tokenize(fixed.encode("utf-8"), add_bos=True, special=True), whole))
        for recent in _RECENT_PROMPTS.get(id(llm), ()):
            points.add(_common_start(recent, whole))
        if create:
            # background work keeps no state, so its prompts do not push the turns' own out
            _note_recent_prompt(llm, whole)
        points = sorted(n for n in points if batch <= n < len(whole))
        if not points and not _SAVED_STATES:
            return ""
        # the longest saved state the prompt begins with
        at, put_back = 0, None
        for key, entry in list(_SAVED_STATES.items()):
            n = len(entry["tokens"])
            if at < n < len(whole) and entry["llm"]() is llm and tuple(whole[:n]) == tuple(entry["tokens"]):
                at, put_back = n, key
        restored = False
        began = 0
        if put_back is not None:
            entry = _SAVED_STATES[put_back]
            if _load_seq_state(llm, entry["state"], list(entry["tokens"])):
                _SAVED_STATES.move_to_end(put_back)
                restored, began = True, at
            else:
                _SAVED_STATES.pop(put_back, None)
                at = 0
        if not create:
            return "restored" if restored else ""
        wanted = [n for n in points if n > at and not any(
            len(e["tokens"]) == n and e["llm"]() is llm and tuple(e["tokens"]) == tuple(whole[:n])
            for e in _SAVED_STATES.values())]
        if not wanted:
            return "restored" if restored else ""
        if _USER_CANCEL.is_set() or (_SHUTDOWN.is_set() and not getattr(_bg_tls, "allow_during_shutdown", False)):
            return "restored" if restored else ""     # a stopped call reads nothing: it stops at once
        if not restored:
            # An attention cache holding this prompt's start is cut back to it; a running state is read again.
            held = list(llm._input_ids[: llm.n_tokens]) if llm.n_tokens else []
            same = min(_common_start(held, whole), wanted[0])
            if same and llm._ctx.kv_cache_seq_rm(-1, same, -1):
                llm.n_tokens, at = same, same
            else:
                llm.reset()
                llm._ctx.kv_cache_clear()
                at = 0
        try:
            n_ctx = int(llm.n_ctx())
        except Exception:
            n_ctx = 0
        kept = 0
        for n in wanted:
            if n > at:
                llm.eval(whole[at:n])
                at = n
            state = _save_seq_state(llm)
            if state is None:
                break
            size = int(state[1])
            # At most two contexts' worth too: "available" memory counts the file cache the weights are mapped from.
            room = _saved_states_room()
            if n_ctx > 0:
                room = min(room, int(2 * n_ctx * size / max(1, n)))
            if size > room:
                continue
            while _SAVED_STATES and sum(int(e["state"][1]) for e in _SAVED_STATES.values()) + size > room:
                _SAVED_STATES.popitem(last=False)
            import weakref
            _SAVED_STATES[(id(llm), n, hash(tuple(whole[:n])))] = {
                "llm": weakref.ref(llm), "tokens": list(whole[:n]), "state": state}
            kept += 1
        if kept:
            _SWLOG.debug("[GGUF][STATE] %d of the prompt's %d tokens put back; the state kept at token %s",
                         began, len(whole), ", ".join(str(n) for n in wanted))
        return "saved" if kept else ("restored" if restored else "")
    except Exception as exc:
        if _decode_error_code(exc) == "2":
            # Aborted (Stop, shutdown, a turn taking the model): the state is fine, and the call's own retry decides.
            raise
        _SWLOG.debug("saved model state not used", exc_info=True)
        try:
            llm.reset()
            llm._ctx.kv_cache_clear()
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
        return ""


def _drop_saved_states_for(llm) -> None:
    """Drop every saved sequence state tied to this model. Called after a KV-slot decode failure so
    the retry starts from a cleared cache instead of reloading a state that would re-fill it."""
    _RECENT_PROMPTS.pop(id(llm), None)
    try:
        for _k in [k for k, e in list(_SAVED_STATES.items())
                   if e.get("llm") is not None and e["llm"]() is llm]:
            _SAVED_STATES.pop(_k, None)
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)


_RUNAWAY_TOKENS = 512          # how much of a reply is judged at a time
_RUNAWAY_MIN_CHARS = 1000      # below this nothing can be told
# measured on real replies: prose 0.5, tables 0.42, JSON rows 0.27; a model that had lost the thread settled at 0.14
_RUNAWAY_COMPRESSES_TO = 0.15


def reads_as_runaway(text: str) -> bool:
    """A model that will not stop: the same thing over and over, or words with no sentence or line
    ever ending. A small model on a large context wrote for 40 minutes against a budget of 27,878
    tokens, and to the person that is a hang."""
    if len(text) < _RUNAWAY_MIN_CHARS:
        return False
    raw = text.encode("utf-8", "replace")
    return (len(zlib.compress(raw)) / len(raw) < _RUNAWAY_COMPRESSES_TO
            or not re.search(r"[.!?:;\n。！？；：।]", text))


def _runaway_stop(llm):
    """Read the reply so far every so often, for every call that goes through here, streamed or not."""
    made = [0]

    def stop(input_ids, _logits) -> bool:
        made[0] += 1
        if made[0] < _RUNAWAY_TOKENS or made[0] % (_RUNAWAY_TOKENS // 4):
            return False
        text = llm.detokenize([int(t) for t in input_ids[-_RUNAWAY_TOKENS:]]).decode("utf-8", "replace")
        if not reads_as_runaway(text):
            return False
        log.warning("[GGUF] stopped a reply that was not going anywhere, after %d tokens", made[0])
        from eli.kernel.request_context import note_turn_fact
        note_turn_fact("reply_ran_away", made[0])
        return True

    return stop


class _TokenConfidence:
    """How sure the model was of each token it chose, read as it goes: a logits processor sees each
    step's logits before sampling and, at the next step, which token was chosen, so each token's
    log-probability and the entropy it was drawn from are settled one step later. For user-facing
    generations not held to a grammar; the summary feeds the reply's calibration (epistemics.py)."""

    def __init__(self) -> None:
        self.logprobs: List[float] = []
        self.entropies: List[float] = []
        self._last = None                      # the previous step's log-softmax

    def __call__(self, input_ids, scores):
        import numpy as np
        if self._last is not None and len(input_ids):
            chosen = int(input_ids[-1])
            if 0 <= chosen < len(self._last):
                self.logprobs.append(float(self._last[chosen]))
        logits = np.asarray(scores, dtype=np.float32)
        top = float(np.max(logits))
        log_norm = top + float(np.log(np.sum(np.exp(logits - top))))
        logp = logits - log_norm
        p = np.exp(logp)
        self.entropies.append(float(-np.sum(p * logp)))
        self._last = logp
        return scores

    def summary(self) -> Dict[str, float]:
        """The mean and the least log-probability of the chosen tokens, the share chosen at under an
        even chance, the mean entropy of the distributions they came from and the first step's, and
        how many tokens; {} when none was settled."""
        from math import log
        n = len(self.logprobs)
        if not n:
            return {}
        drawn_from = self.entropies[:n]
        return {"tokens": n,
                "mean_logprob": sum(self.logprobs) / n,
                "min_logprob": min(self.logprobs),
                "low_share": sum(1 for lp in self.logprobs if lp < log(0.5)) / n,
                "mean_entropy": sum(drawn_from) / n,
                "first_entropy": drawn_from[0]}


def _note_token_confidence(recorder) -> None:
    """The generation's token figures onto the turn's facts: the last call's, with how many calls
    the turn made (a mode of several passes serves its last)."""
    if recorder is None:
        return
    summary = recorder.summary()
    if not summary:
        return
    from eli.kernel.request_context import turn_facts_var
    facts = turn_facts_var.get()
    if facts is not None:
        summary["calls"] = int((facts.get("generation") or {}).get("calls") or 0) + 1
        facts["generation"] = summary


def _wait_or_shutdown(seconds: float) -> bool:
    """Wait `seconds`, or less if ELI starts shutting down; True when it is."""
    return _SHUTDOWN.wait(max(0.0, float(seconds)))


def _background_must_wait(job: bool, *, holding: bool = False) -> bool:
    """Whether a background call gives way now. ELI's own work gives way while a turn runs or a person
    waits for the model (a message, a switch, a load), and until the owner has been quiet for their
    usual pause since their last turn or since the model they chose finished loading
    (inference_broker.held_back_for): it comes back empty and says why, and its caller's next round
    tries again. A job someone asked for waits for that pause instead, as long as the activity clock
    says is left, and gives way only to shutdown. `holding`: the model lock is held, so this only says
    whether to give it straight back."""
    try:
        from eli.cognition.inference_broker import held_back_for
        reason, left = held_back_for()
    except Exception:
        _SWLOG.debug("background admission check failed", exc_info=True)
        return False
    if not reason:
        return False
    if holding or not job:
        if not job:
            note_held_back(reason)
        return True
    while reason:
        if _wait_or_shutdown(left):
            note_held_back("ELI is shutting down")
            return True
        reason, left = held_back_for()
    return False


def _stopped_mid_call(bg: bool, job: bool) -> bool:
    """A call stopped part way by what ELI asked of it comes back empty, said in one line: one that ran
    past its time_bound(), and a background one stopped by shutdown or by a person's turn taking the
    model (cut_short stays set: a job's chat_completion runs that call again after the turn). Its
    partial text is no answer, and callers took it, or the traceback of the aborted decode, for one."""
    if getattr(_bg_tls, "out_of_time", False):
        note_held_back("it ran past the time it was given")
        return True
    if not bg:
        return False
    if _stopped_by_shutdown():
        note_held_back("ELI is shutting down")
        return True
    if getattr(_bg_tls, "cut_short", False):
        note_held_back("a person's turn took the model")
        return True
    return False


def _safe_invoke_llm(llm, full_prompt: str, *, temperature, max_tokens, top_p, top_k, repeat_penalty, stop, stream, grammar,
                     timing: Optional["_CallTiming"] = None):
    """
    Invoke llama.cpp safely:
    - serialize calls via _LLM_CALL_LOCK
    - if requested tokens exceed context window, retry with smaller max_tokens
    `timing` reads llama.cpp's counts when this call has the model and again before it gives it back.
    """
    # Fit the request to the window before calling; the retry below covers what an estimate misses.
    _fit_prompt, attempt_max = _fit_generation_budget(llm, full_prompt, max_tokens)
    if _fit_prompt is not full_prompt:
        full_prompt = _fit_prompt
    last_exc = None
    bg = is_background_inference()
    job = bool(getattr(_bg_tls, "job", False))
    # Each call starts with nothing said against it: an earlier cut-short or empty answer must not decide this one.
    _bg_tls.cut_short = _bg_tls.out_of_time = False
    _bg_tls.held_back = ""
    if not bg:
        # On the turn's audit row: how many times the model ran and how much it was given to read.
        try:
            from eli.kernel.request_context import turn_facts_var as _turn_facts
            _facts = _turn_facts.get()
            if _facts is not None:
                _facts["model_calls"] = int(_facts.get("model_calls") or 0) + 1
                _facts["prompt_chars"] = int(_facts.get("prompt_chars") or 0) + len(full_prompt or "")
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
    _nothing = (lambda: iter(())) if stream else (lambda: {"choices": [{"text": ""}]})
    if bg and _background_must_wait(job):
        return _nothing()
    if _stopped_by_shutdown():
        note_held_back("ELI is shutting down")
        return _nothing()
    # Every generation carries a cooperative abort: at shutdown, and for background work when a foreground turn claims priority.
    extra = {}
    _sc = _make_stopping_criteria(bg)
    _abort = _AbortWhileReading(llm) if _sc is not None else None
    if _abort is not None:
        _sc.insert(0, _abort)
    # A reply held to a grammar has its own shape, and is left alone.
    if _sc is not None and grammar is None and hasattr(llm, "detokenize"):
        _sc.append(_runaway_stop(llm))
    if _sc is not None:
        extra["stopping_criteria"] = _sc
    # how sure the model is of what it says, for the reply's calibration (not for grammar-held or background calls)
    _confidence = None
    if not bg and grammar is None:
        _confidence = _TokenConfidence()
        extra["logits_processor"] = LogitsProcessorList([_confidence])

    _fg_started = [0.0]   # set while this call counts as a user-facing generation in progress

    def _acquire_lock_fg_priority() -> bool:
        """The model lock for this call; False (and not held) for a background call that has to give
        way after all: a person turned up while it waited for the lock (_background_must_wait)."""
        if not bg:
            try:
                from eli.cognition.inference_broker import foreground_call_started
                if not _fg_started[0]:
                    _fg_started[0] = foreground_call_started()
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)
            if _fg_preempt_enabled():
                with foreground_waiting():
                    _LLM_CALL_LOCK.acquire()
            else:
                _LLM_CALL_LOCK.acquire()
            return True
        # A call made inside this thread's own call already has the model: nothing can be given way to.
        nested = _native_lock_held_here()
        while True:
            _LLM_CALL_LOCK.acquire()
            # Waiting for the lock, a background call can be overtaken: it gives the model straight back instead of decoding.
            if nested or not _background_must_wait(job, holding=True):
                return True
            _LLM_CALL_LOCK.release()
            if not job or _background_must_wait(job):
                return False

    def _safe_release():
        # Given back by whoever ends the call (CallLock); releasing a lock nobody holds is logged at error.
        try:
            _LLM_CALL_LOCK.release()
        except RuntimeError:
            log.error("[GGUF] the model lock could not be given back", exc_info=True)
        if _fg_started[0]:
            try:
                from eli.cognition.inference_broker import foreground_call_finished
                foreground_call_finished(_fg_started[0])
                from eli.kernel.request_context import turn_facts_var as _turn_facts
                _facts = _turn_facts.get()
                if _facts is not None:
                    _facts["model_seconds"] = float(_facts.get("model_seconds") or 0.0) + max(
                        0.0, time.monotonic() - _fg_started[0])
            except Exception:
                _SWLOG.debug("suppressed exception", exc_info=True)
            _fg_started[0] = 0.0

    _skip_resume = [False]   # set after a KV-slot failure so the retry decodes fresh, not from a reloaded state

    def _resume():
        # Taken before this call had the lock and closed by an unload since: a native call on it would be on freed memory.
        if getattr(getattr(llm, "_ctx", None), "ctx", llm) is None:
            raise RuntimeError("the model was unloaded before this call could run")
        if timing is not None:
            timing.taken()
        if _abort is not None:
            _abort.start()
        if _skip_resume[0]:
            return
        _how = _resume_from_saved_state(llm, full_prompt, create=not bg)
        if _how:
            log.debug(f"[GGUF][STATE] {_how} a model state for the prompt's start")

    for _ in range(4):
        try:
            if stream:
                _consumer_gone = threading.Event()
                _stream_extra = dict(extra)
                if _sc is not None:
                    # the decode stops at the next token once whoever reads the stream has gone
                    _stream_extra["stopping_criteria"] = type(_sc)(
                        list(_sc) + [lambda _ids, _logits: _consumer_gone.is_set()])

                _holding = [False]          # whether this stream holds the model, for its reader's end

                def _open_stream(_max=attempt_max, _prompt=full_prompt, _kw=_stream_extra):
                    if not _acquire_lock_fg_priority():
                        return iter(())          # gave way, holding nothing (_background_must_wait)
                    _holding[0] = True
                    try:
                        if _stopped_by_shutdown():
                            note_held_back("ELI is shutting down")
                            return iter(())      # the reader's end gives the lock back (_stream_done)
                        _resume()
                        return llm(
                            _prompt,
                            temperature=temperature,
                            max_tokens=_max,
                            top_p=top_p,
                            top_k=top_k,
                            repeat_penalty=repeat_penalty,
                            stop=stop,
                            stream=True,
                            grammar=grammar,
                            **_kw,
                        )
                    except BaseException:
                        _holding[0] = False
                        _safe_release()
                        raise

                def _stream_done():
                    if _holding[0]:
                        _holding[0] = False
                        if timing is not None:
                            timing.given_back()
                        if _abort is not None:
                            _abort.end()
                        _safe_release()
                    _note_token_confidence(_confidence)

                if not _native_lock_held_here():
                    return _decode_on_own_thread(_open_stream, _stream_done, _consumer_gone)
                # This thread already holds the model: decode here, and the reader (this thread) gives it back.
                response = _open_stream()

                def _locked_stream():
                    try:
                        for item in response:
                            yield item
                    finally:
                        _consumer_gone.set()
                        _stream_done()

                return _locked_stream()

            if not _acquire_lock_fg_priority():
                return _nothing()
            try:
                if _stopped_by_shutdown():
                    note_held_back("ELI is shutting down")
                    return _nothing()
                _resume()
                _result = llm(
                    full_prompt,
                    temperature=temperature,
                    max_tokens=attempt_max,
                    top_p=top_p,
                    top_k=top_k,
                    repeat_penalty=repeat_penalty,
                    stop=stop,
                    stream=False,
                    grammar=grammar,
                    **extra,
                )
            finally:
                if timing is not None:
                    timing.given_back()
                if _abort is not None:
                    _abort.end()
                _safe_release()
            _note_token_confidence(_confidence)
            if _stopped_mid_call(bg, job):
                return _nothing()            # part of an answer is not an answer (said: _stopped_mid_call)
            return _result
        except Exception as e:
            last_exc = e
            msg = str(e).lower()
            _code = _decode_error_code(e)
            # 2 is llama.cpp's "aborted" (Stop, shutdown, a turn taking the model): the cache is fine.
            if _code == "2":
                if not stream and _stopped_mid_call(bg, job):
                    return _nothing()
                if getattr(_bg_tls, "cut_short", False) or _USER_CANCEL.is_set() or _SHUTDOWN.is_set():
                    raise
                log.debug("[GGUF] decode aborted with nothing asking it to stop; trying again as it was")
                continue
            # 1 is a full / fragmented KV cache: clear it, drop the reusable states, decode fresh with real headroom.
            _kv_slot = _code is not None or ("kv" in msg and "slot" in msg)
            if "exceed context window" in msg or "requested tokens" in msg or _kv_slot:
                if _kv_slot:
                    _drop_saved_states_for(llm)
                    try:
                        llm.reset()
                        llm._ctx.kv_cache_clear()
                    except Exception:
                        _SWLOG.debug("kv reset after decode failure failed", exc_info=True)
                    _skip_resume[0] = True
                    log.debug(f"[GGUF] decode failed ({str(e)[:60]}); cleared KV cache, retrying fresh")
                # Two overflow shapes: max_tokens too big for the window (halve it), or the prompt alone too big (shrink it, once).
                _lim = _effective_ctx_limit(llm)
                _ptok = _estimate_prompt_tokens(llm, full_prompt)
                _gen_floor = max(64, min(256, _lim // 8))
                if _ptok > _lim - _gen_floor:
                    full_prompt = _truncate_prompt_to_tokens(llm, full_prompt, max(256, _lim - _gen_floor))
                    _ptok2 = _estimate_prompt_tokens(llm, full_prompt)
                    attempt_max = max(64, min(attempt_max, _lim - _ptok2 - 16))
                    log.debug(f"[GGUF] Context-window retry: prompt {_ptok}>{_lim} tok; "
                              f"truncated head+tail to {_ptok2} tok, max_tokens={attempt_max}")
                    continue
                new_attempt = max(64, attempt_max // 2)
                if _kv_slot:
                    # leave headroom so prompt+gen doesn't seat right at the window edge
                    new_attempt = max(64, min(new_attempt, _lim - _ptok - _gen_floor))
                if new_attempt >= attempt_max and not _kv_slot:
                    break
                log.debug(f"[GGUF] decode retry: reducing max_tokens {attempt_max} -> {new_attempt}")
                attempt_max = new_attempt
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("GGUF invocation failed")


def _decode_error_code(exc: BaseException) -> Optional[str]:
    """llama.cpp's code in a failed decode ("llama_decode returned 2"), or None for another error.
    2 is "aborted": ELI's own abort callback stopped it (Stop, shutdown, a turn taking the model)."""
    m = re.search(r"llama_decode returned (-?\d+)", str(exc).lower())
    return m.group(1) if m else None


def _native_lock_held_here() -> bool:
    """Whether this thread holds the model lock already (it is re-entrant, so a call inside a
    call takes it again)."""
    owned = getattr(_LLM_CALL_LOCK, "_is_owned", None)
    try:
        return bool(owned()) if callable(owned) else False
    except Exception:
        return False


# The end of a stream decoded on its own thread, with whether a turn cut a background call short.
_STREAM_END = object()


def _decode_on_own_thread(open_stream, done, consumer_gone: threading.Event):
    """A streamed generation decoded on one thread of its own, which holds the model lock from the
    first token to the last and hands the pieces over through a queue; the reader only reads it.

    The model lock is owned by a thread, and a web server asks for each piece from a pool thread, so
    the lock must not travel with the pieces. The decode runs in the caller's context and with its
    thread's flags (background, job). An error starting the decode is raised here, where the caller's
    retries handle it; one during the decode reaches the reader. A reader that closes the stream stops
    the decode at the next token."""
    import queue as _queue
    pieces: "_queue.Queue" = _queue.Queue()
    started: "_queue.Queue" = _queue.Queue(maxsize=1)
    flags = {name: getattr(_bg_tls, name, False) for name in ("background", "job", "allow_during_shutdown")}
    flags["deadline"] = getattr(_bg_tls, "deadline", None)

    def _produce():
        for name, value in flags.items():
            setattr(_bg_tls, name, value)
        _bg_tls.cut_short = _bg_tls.out_of_time = False
        try:
            response = open_stream()
        except BaseException as exc:          # the lock is already given back (open_stream)
            started.put(exc)
            return
        started.put(None)
        try:
            for item in response:
                pieces.put((True, item))
                if consumer_gone.is_set():
                    break
        except BaseException as exc:
            pieces.put((False, exc))
        finally:
            try:
                _close = getattr(response, "close", None)
                if callable(_close):
                    _close()
            except Exception:
                _SWLOG.debug("closing the finished stream failed", exc_info=True)
            try:
                done()
            finally:
                pieces.put((False, (_STREAM_END, bool(getattr(_bg_tls, "cut_short", False)))))

    threading.Thread(target=copy_context().run, args=(_produce,), name="eli-decode", daemon=True).start()
    failure = started.get()
    if failure is not None:
        raise failure

    def _read():
        try:
            while True:
                ok, item = pieces.get()
                if ok:
                    yield item
                elif isinstance(item, tuple) and item and item[0] is _STREAM_END:
                    if item[1]:
                        _bg_tls.cut_short = True
                    return
                else:
                    raise item
        finally:
            consumer_gone.set()

    return _read()


def _estimate_prompt_tokens(llm, text: str) -> int:
    try:
        return len(llm.tokenize(text.encode("utf-8", errors="ignore")))
    except Exception:
        return max(1, len(text) // 4)


def _truncate_prompt_to_tokens(llm, text: str, max_tokens: int) -> str:
    """Shrink a prompt to <= max_tokens by keeping its HEAD and TAIL and dropping the
    middle (head = system/persona + instructions; tail = recent context + the actual
    user turn). Token-accurate when the model tokenizer is available, char-estimate
    otherwise. Used when the prompt alone overflows the context window."""
    if max_tokens <= 0:
        return text
    try:
        toks = list(llm.tokenize(text.encode("utf-8", errors="ignore")))
        if len(toks) <= max_tokens:
            return text
        head_n = max_tokens // 2
        tail_n = max(1, max_tokens - head_n)
        head = llm.detokenize(toks[:head_n]).decode("utf-8", errors="ignore")
        tail = llm.detokenize(toks[-tail_n:]).decode("utf-8", errors="ignore")
        return head + "\n…\n" + tail
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)
    # char-based fallback (~4 chars/token)
    max_chars = max_tokens * 4
    if len(text) <= max_chars:
        return text
    half = max(1, max_chars // 2)
    return text[:half] + "\n…\n" + text[-half:]


def _model_train_ctx(model_path=None) -> int:
    """The model's real trained context (`n_ctx_train`), read from GGUF metadata.

    This is the HARD ceiling for prompt+generation, independent of how large a context
    the loader actually requested: a 4096-train model loaded at 16384 ("training context
    overflow") still cannot attend past 4096, so sizing must use 4096. Returns 0 when the
    model/metadata is unknown. Model-agnostic — driven by metadata, not the filename.
    """
    try:
        # trained_ctx, not train_ctx_for_model, which stands in 8192 for a limit nobody read.
        from eli.core.startup_hardware_optimizer import trained_ctx as _tc
        mp = model_path or loaded_model_path() or get_model_path()
        if mp:
            v = int(_tc(str(mp)))
            return v if v > 0 else 0
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)
    return 0


def _effective_ctx_limit(llm) -> int:
    """Usable context ceiling = min(loaded n_ctx, n_ctx_train).

    The loaded n_ctx can exceed the trained length (adaptive loader, stale config); sizing and
    truncation use the smaller so an over-ctx load never skips truncation.
    """
    loaded = _loaded_ctx(llm)
    train = _model_train_ctx()
    # Cross-check the ctx load_model() recorded: llm.n_ctx() can read a stale larger figure after a reload, and the smaller wins.
    snap_eff = 0
    try:
        _rep = globals().get("_ELI_EFFECTIVE_RUNTIME_REPORT") or {}
        snap_eff = int((_rep.get("effective") or {}).get("n_ctx") or 0)
    except Exception:
        snap_eff = 0
    candidates = [v for v in (loaded, train, snap_eff) if v > 0]
    return min(candidates) if candidates else 0


def _loaded_ctx(llm) -> int:
    """The context this llm object was built with, or 0 when it cannot say.

    Never the configured or requested value: that is what was asked for, and a fallback loads
    less. The GUI replaced llm.n_ctx with a plain number, the call failed, and the user's requested
    ctx sized every prompt for a model the fallback had loaded at a sixth of it."""
    for value in (getattr(llm, "n_ctx", None), getattr(llm, "_n_ctx", None),
                  getattr(getattr(llm, "context_params", None), "n_ctx", None)):
        try:
            value = int((value() if callable(value) else value) or 0)
        except Exception:
            continue
        if value > 0:
            return value
    return 0


def _ctx_max_tokens(llm, full_prompt: str, reserve: int = 128) -> int:
    """
    Return the maximum tokens the model can generate for this prompt:
        effective_ctx - prompt_tokens - reserve
    where effective_ctx = min(loaded n_ctx, n_ctx_train). Can be 0 when the prompt
    already exhausts context.
    """
    n_ctx = _effective_ctx_limit(llm)
    prompt_tokens = _estimate_prompt_tokens(llm, full_prompt)
    available = int(n_ctx) - int(prompt_tokens) - int(reserve)
    return max(0, int(available))


def available_generation_tokens(prompt: str, system: Optional[str] = None) -> int:
    """
    Public helper: how many tokens are available for generation given this prompt.
    Returns -1 if the model isn't loaded.
    """
    llm = load_model()
    if llm is None:
        return -1
    sys_text = system or ""
    full = _format_prompt(sys_text, prompt)
    return _ctx_max_tokens(llm, full)


def current_context_limit() -> int:
    """Public: usable context ceiling for the loaded model = min(loaded n_ctx,
    n_ctx_train). Returns 0 when no model is loaded. Callers that pre-size prompts
    (e.g. the engine's streaming preflight clamp) must use THIS, not the config
    default — the loaded ctx can exceed the model's trained attention window, and the
    config default can be stale-large; both fool a naive prompt-fit check."""
    llm = globals().get("_llm")
    if llm is None:
        return 0
    try:
        return int(_effective_ctx_limit(llm))
    except Exception:
        return 0


def context_window() -> int:
    """The context window every budget sizes against.

    Best known first: the model loaded in this process; the runtime published when one was loaded
    (by the GUI's own loader, or by another ELI process through runtime_snapshot.json, for the
    same model); the operator's setting; the auto context for the configured model on this
    machine. 0 when there is no model to size for. Never a constant: one fixed number is wrong
    for most of the models and machines ELI runs on."""
    live = current_context_limit()
    if live > 0:
        return live
    try:
        published = dict(globals().get("_live_runtime_params") or {})
        if published.get("loaded", True) and int(published.get("n_ctx") or 0) > 0:
            return int(published["n_ctx"])
    except Exception:
        _SWLOG.debug("published runtime unreadable", exc_info=True)
    try:
        from eli.core.paths import get_paths
        snap_path = Path(get_paths().artifacts_dir) / "runtime_snapshot.json"
        snap = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.is_file() else {}
        snap_ctx = int((snap.get("effective") or {}).get("n_ctx") or snap.get("n_ctx") or 0)
        snap_model = Path(str(snap.get("model_path") or "")).name
        configured = get_model_path()
        if snap_ctx > 0 and (not configured or not snap_model or snap_model == configured.name):
            return snap_ctx
    except Exception:
        _SWLOG.debug("runtime snapshot unreadable", exc_info=True)
    try:
        from eli.core import config as _cfg
        return max(0, int(_cfg.get_gguf_n_ctx()))
    except Exception:
        _SWLOG.debug("configured context unreadable", exc_info=True)
        return 0


class _CallTiming:
    """Where one call's time went: waiting for the model, reading the prompt, writing the reply.

    Counted by llama.cpp itself where it keeps the counts (`llama_perf_context`), read when the call
    has the model (taken) and again before it gives it back (given_back), so no other call's work is
    in them. Otherwise measured: the time to the first piece is the prompt, the rest the reply, each
    streamed piece a token. Noted on the turn (`model_timing`) and logged with the TIMING lines; the
    batch planner sizes from these records (load_plan._turn_seconds)."""

    def __init__(self, llm, prompt_tokens: int, *, stream: bool):
        self.llm, self.prompt_tokens, self.stream = llm, int(prompt_tokens or 0), bool(stream)
        self.asked = self.started = time.perf_counter()
        self.waited = 0.0
        self.before: Optional[tuple] = None
        self.after: Optional[tuple] = None
        self.released: Optional[float] = None
        self.first: Optional[float] = None
        self.pieces = 0

    def _counters(self) -> Optional[tuple]:
        """(prompt ms, generation ms, prompt tokens, generated tokens) so far, or None. Read only while
        this call holds the model lock."""
        try:
            ctx = getattr(getattr(self.llm, "_ctx", None), "ctx", None)
            if ctx is None or Llama is None or not isinstance(self.llm, Llama):
                return None
            import llama_cpp as _native
            data = _native.llama_perf_context(ctx)
            return (float(data.t_p_eval_ms), float(data.t_eval_ms), int(data.n_p_eval), int(data.n_eval))
        except Exception:
            _SWLOG.debug("llama.cpp timings unreadable", exc_info=True)
            return None

    def taken(self) -> None:
        """The call has the model: how long it waited for it, and llama.cpp's counts so far. A retry
        of the same call takes it again; the first time is the one counted from."""
        if self.before is None:
            self.started = time.perf_counter()
            self.waited = self.started - self.asked
            self.before = self._counters()

    def given_back(self) -> None:
        """The call is about to give the model back: llama.cpp's counts at its end."""
        self.after = self._counters()
        self.released = time.perf_counter()

    def pieces_of(self, chunks):
        """The stream, passed through, with the time of its first piece and the count of all."""
        for chunk in chunks:
            if self.first is None:
                self.first = time.perf_counter()
            self.pieces += 1
            yield chunk

    def finish(self, *, completion_tokens: int = 0) -> Dict[str, Any]:
        ended = time.perf_counter()
        after = self.after
        out: Dict[str, Any] = {"prompt_tokens": self.prompt_tokens, "stream": self.stream,
                               "waited_s": round(self.waited, 2)}
        counted = None
        if self.before is not None and after is not None and after[2] >= self.before[2] \
                and after[3] >= self.before[3]:
            counted = tuple(a - b for a, b in zip(after, self.before))
            held = (self.released or ended) - self.started
            if (counted[0] + counted[1]) / 1000.0 > held * 1.05 + 0.5:
                # More time than the call held the model: not this call's alone. The first call after a load
                # on two cards counted 118 s of reading in a 50 s call, and that record is what the speed
                # questions and the batch planner read.
                log.debug("[GGUF][TIMING] llama.cpp counted %.1f s in a call of %.1f s; measured instead",
                          (counted[0] + counted[1]) / 1000.0, held)
                counted = None
        if counted is not None:
            p_ms, g_ms, p_n, g_n = counted
            # the first token is sampled from the prompt's own pass: written, though never decoded alone
            written = g_n + 1 if (g_n or p_n) else 0
            out.update(timed_by="llama.cpp", prompt_read=int(p_n), prompt_s=round(p_ms / 1000.0, 2),
                       generated=int(written), generation_s=round(g_ms / 1000.0, 2))
        elif self.stream:
            first = self.first if self.first is not None else ended
            out.update(timed_by="measured", prompt_read=self.prompt_tokens, prompt_s=round(first - self.started, 2),
                       generated=int(self.pieces), generation_s=round(ended - first, 2))
        else:
            # one reply handed back whole: how long reading took and how long writing took are not known apart
            out.update(timed_by="measured", prompt_read=self.prompt_tokens, prompt_s=0.0,
                       generated=int(completion_tokens), generation_s=0.0, total_s=round(ended - self.started, 2))
        return out


def _note_call_timing(timing: Dict[str, Any]) -> None:
    """The call's timing in the log, and on the turn when a turn made it."""
    def _rate(n, s):
        return f"{n / s:.1f}" if s and s > 0 and n else "-"
    log.debug(f"[GGUF][TIMING] prompt_read={timing.get('prompt_read')} prompt_eval={timing.get('prompt_s')}s "
              f"({_rate(timing.get('prompt_read'), timing.get('prompt_s'))} tok/s) "
              f"generated={timing.get('generated')} generation={timing.get('generation_s')}s "
              f"({_rate(timing.get('generated'), timing.get('generation_s'))} tok/s) "
              f"waited={timing.get('waited_s')}s timed_by={timing.get('timed_by')}")
    try:
        from eli.kernel.request_context import turn_facts_var as _turn_facts
        facts = _turn_facts.get()
        if facts is not None:
            facts["model_timing"] = list(facts.get("model_timing") or []) + [dict(timing)]
    except Exception:
        _SWLOG.debug("call timing not noted on the turn", exc_info=True)


def _generate_legacy(
    prompt: str,
    system: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
    stop: Optional[list] = None,
    stream: bool = False,
    grammar: Optional[LlamaGrammar] = None,
) -> Union[Generator[Dict[str, Any], None, None], Dict[str, Any]]:
    from eli.core import config

    if system is None:
        system = _canonical_eli_persona()

    if temperature is None:
        temperature = config.get_temperature()
    if top_p is None:
        top_p = config.get_top_p()
    if top_k is None:
        top_k = config.get_top_k()
    if repeat_penalty is None:
        repeat_penalty = config.get_repeat_penalty()

    llm = load_model()
    if llm is None:
        raise RuntimeError("GGUF model not available")

    # A reply held to a grammar has the grammar's shape from its first token: no room to reason in.
    full_prompt = _prompt_for_call(system, prompt, structured=grammar is not None, max_tokens=max_tokens)

    available_tokens = _ctx_max_tokens(llm, full_prompt)
    if available_tokens <= 0:
        # The prompt alone exceeds the window: truncate head and tail to fit and reserve a minimum generation budget.
        _n_ctx = _effective_ctx_limit(llm)
        _min_gen = max(96, min(512, _n_ctx // 8))
        _budget = max(256, _n_ctx - _min_gen - 96)
        _ptok_before = _estimate_prompt_tokens(llm, full_prompt)
        full_prompt = _truncate_prompt_to_tokens(llm, full_prompt, _budget)
        available_tokens = _ctx_max_tokens(llm, full_prompt)
        if available_tokens <= 0:
            available_tokens = _min_gen
        log.debug(
            f"[GGUF] prompt {_ptok_before} tok > n_ctx {_n_ctx}; truncated head+tail "
            f"to fit (gen budget ~{available_tokens} tok)")

    # max_tokens=None or -1 means "use all available context" — compute dynamically.
    if max_tokens is None or int(max_tokens) <= 0:
        max_tokens = available_tokens
    else:
        max_tokens = max(1, min(int(max_tokens), int(available_tokens)))

    stop = stop or []

    fam = _resolve_family_for_loaded(path=get_model_path())
    _mp = get_model_path()

    try:
        from eli.cognition.model_output_tokens import stop_tokens_for_family
        stop += stop_tokens_for_family(
            fam,
            include_label_stops=not _is_thinking_model(),
        )
    except Exception:
        # Fallback: legacy universal stops if import fails
        stop += ["<|im_start|>", "<|im_end|>",
                 "<|user|>", "<|assistant|>", "<|system|>"]
        if not _is_thinking_model():
            stop += [
                "User:", "USER:", "\nUser:", "\nUSER:", "\n\nUser:", "\n\nUSER:",
                "Assistant:", "ASSISTANT:", "\nAssistant:", "\nASSISTANT:",
                "\n\nAssistant:", "\n\nASSISTANT:",
            ]
        if _is_mistral_model(_mp):
            stop += ["</s>", "[INST]", "[/INST]"]
        elif _is_llama_model(_mp):
            stop += ["<|eot_id|>", "<|end_of_text|>", "<|start_header_id|>"]
        else:
            stop += ["<|end|>", "<|eot_id|>"]
        if _is_chatml_model(_mp):
            stop += ["<|im_end|>"]
    # the end of the model's turn as its own template writes it
    from eli.cognition.chat_template import stop_markers
    stop += stop_markers()

    seen = set()
    stop = [s for s in stop if s not in seen and not seen.add(s)]

    _timed = not is_background_inference() and not _stopped_by_shutdown()
    if stream:
        prompt_tokens = _estimate_prompt_tokens(llm, full_prompt)
        log.debug(f"[GGUF][TIMING] prompt_tokens={prompt_tokens} prompt_chars={len(full_prompt)} max_tokens={max_tokens}")
        timing = _CallTiming(llm, prompt_tokens, stream=True) if _timed else None
        started = time.perf_counter()
        response = _safe_invoke_llm(
            llm,
            full_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            top_k=top_k,
            repeat_penalty=repeat_penalty,
            stop=stop,
            stream=True,
            grammar=grammar,
            timing=timing,
        )
        _streamed_any = False
        _opened = _opened_by_prompt(full_prompt)
        _pieces = ({"response": c["choices"][0]["text"]}
                   for c in (timing.pieces_of(response) if timing is not None else response))
        try:
            for chunk in _stream_clean_chunks(_strip_think_stream(
                    itertools.chain([{"response": _opened}], _pieces) if _opened else _pieces)):
                cleaned = chunk.get("response", "")
                if cleaned:
                    _streamed_any = True
                    yield {"response": cleaned}
        finally:
            # a reader that stops early still leaves the call's timing (what it read and wrote so far)
            if timing is not None:
                _note_call_timing(timing.finish())
        # A reasoning model can spend its whole budget inside <think> and stream nothing: retry once forcing no-think.
        if (not _streamed_any) and (not _force_no_think_active()) and grammar is None:
            log.debug("[GGUF] empty stream — one no-think retry")
            try:
                with force_no_think():
                    _rp = _prompt_for_call(system, prompt, structured=False, max_tokens=max_tokens)
                    _r = _safe_invoke_llm(
                        llm, _rp, temperature=temperature, max_tokens=min(int(max_tokens or 512), 512),
                        top_p=top_p, top_k=top_k, repeat_penalty=repeat_penalty, stop=stop,
                        stream=False, grammar=None)
                    _c = _clean_eli_output(_r["choices"][0]["text"])
                    if _c.strip():
                        yield {"response": _c}
            except Exception:
                log.debug("[GGUF] stream no-think retry failed", exc_info=True)
        log.debug(f"[GGUF][TIMING] stream_call_total={time.perf_counter()-started:.3f}s")
        _note_headroom()
    else:
        prompt_tokens = _estimate_prompt_tokens(llm, full_prompt)
        log.debug(f"[GGUF][TIMING] prompt_tokens={prompt_tokens} prompt_chars={len(full_prompt)} max_tokens={max_tokens}")
        timing = _CallTiming(llm, prompt_tokens, stream=False) if _timed else None
        started = time.perf_counter()
        response = _safe_invoke_llm(
            llm,
            full_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            top_k=top_k,
            repeat_penalty=repeat_penalty,
            stop=stop,
            stream=False,
            grammar=grammar,
            timing=timing,
        )
        _elapsed = time.perf_counter() - started
        log.debug(f"[GGUF][TIMING] nonstream_call_total={_elapsed:.3f}s")
        _note_headroom()
        _raw_text = response["choices"][0]["text"]
        log.debug(f"[GGUF][RAW_TEXT] {_raw_text[:400]!r}")
        if timing is not None:
            try:
                _done = int((response.get("usage") or {}).get("completion_tokens") or 0)
            except (AttributeError, TypeError, ValueError):
                _done = 0
            _note_call_timing(timing.finish(completion_tokens=_done))
        # Record live decode speed (tokens/sec) so the speed-aware tier can cap multi-pass modes on a slow model.
        try:
            _gen = int((response.get("usage") or {}).get("completion_tokens") or 0) \
                or max(1, len(_raw_text) // 4)
            if _elapsed > 0.05 and _gen >= 4:
                from eli.core.model_tier import record_speed as _rec_speed
                _rec_speed(_gen / _elapsed)
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)
        yield {"response": _clean_eli_output(_opened_by_prompt(full_prompt) + _raw_text)}


_json_grammar = None if LlamaGrammar is None else LlamaGrammar.from_string(
    r"""
root   ::= object
value  ::= object | array | string | number | ("true" | "false" | "null") ws

object ::=
  "{" ws (
            string ":" ws value
    ("," ws string ":" ws value)*
  )? "}" ws

array  ::=
  "[" ws (
            value
    ("," ws value)*
  )? "]" ws

string ::=
  "\"" (
    [^"\\] |
    "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F])
  )* "\"" ws

number ::= ("-"? ([0-9] | [1-9] [0-9]*)) ("." [0-9]+)? ([eE] [-+]? [0-9]+)? ws
ws ::= [ \t\n]*
"""
)


def _generate_json_legacy_1(
    prompt: str,
    system: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    top_p: Optional[float] = None,
    top_k: Optional[int] = None,
    repeat_penalty: Optional[float] = None,
    **kwargs,
) -> dict:
    if system is None:
        system = _canonical_eli_persona() + " Output ONLY valid JSON."

    llm = load_model()
    if llm is None:
        raise RuntimeError("GGUF model not available")

    from eli.core import config
    if temperature is None:
        temperature = config.get_temperature()
    _full_prompt = _prompt_for_call(system, prompt, structured=True, max_tokens=max_tokens)
    _available_tokens = _ctx_max_tokens(llm, _full_prompt)
    if _available_tokens <= 0:
        # Truncate head+tail to fit rather than fail the call (same as the chat path).
        _n_ctx = _effective_ctx_limit(llm)
        _min_gen = max(96, min(512, _n_ctx // 8))
        _full_prompt = _truncate_prompt_to_tokens(llm, _full_prompt, max(256, _n_ctx - _min_gen - 96))
        _available_tokens = _ctx_max_tokens(llm, _full_prompt)
        if _available_tokens <= 0:
            _available_tokens = _min_gen
        log.debug(f"[GGUF] JSON prompt > n_ctx {_n_ctx}; truncated head+tail to fit")
    if max_tokens is None or int(max_tokens) <= 0:
        max_tokens = _available_tokens
    else:
        max_tokens = max(1, min(int(max_tokens), int(_available_tokens)))
    if top_p is None:
        top_p = config.get_top_p()
    if top_k is None:
        top_k = config.get_top_k()
    if repeat_penalty is None:
        repeat_penalty = config.get_repeat_penalty()

    # A caller may bring a grammar (a LlamaGrammar) for the exact shape it needs; without one, any JSON goes.
    grammar = kwargs.pop("grammar", None) or _json_grammar
    full_prompt = _full_prompt
    try:
        with _LLM_CALL_LOCK:
            response = llm(
                full_prompt,
                temperature=temperature,
                max_tokens=max_tokens,
                top_p=top_p,
                top_k=top_k,
                repeat_penalty=repeat_penalty,
                grammar=grammar,
                **kwargs,
            )
        content = response["choices"][0]["text"]
        # strict=False: a model may put a real newline inside a string, which the grammar allows
        return json.loads(content, strict=False)
    except Exception as e:
        log.debug(f"[GGUF] JSON generation failed: {e}")
        raise RuntimeError(f"Failed to generate JSON: {e}") from e


def _chat_completion_legacy(prompt: str, system: Optional[str] = None, **kwargs) -> str:
    generator = _generate_impl(prompt=prompt, system=system, stream=False, **kwargs)
    for chunk in generator:
        _raw_chunk = chunk.get("response", "")
        log.debug(f"[GGUF][RAW_CHUNK] {_raw_chunk[:400]!r}")
        return _clean_eli_output(_raw_chunk)
    return ""


# Compatibility adapters for legacy cognitive_engine callers

_chat_completion_impl = _chat_completion_legacy
_generate_impl = _generate_legacy
_generate_json_impl = _generate_json_legacy_1


def _normalize_call_args(*args, **kwargs):
    rest = dict(kwargs)

    system = rest.pop("system", None)
    if system is None:
        system = rest.pop("system_prompt", None)

    messages = rest.pop("messages", None)

    prompt = rest.pop("prompt", None)
    if prompt is None:
        prompt = rest.pop("user_prompt", None)

    if prompt is None:
        prompt = (
            rest.get("user_message")
            or rest.get("message")
            or rest.get("text")
            or rest.get("query")
            or rest.get("content")
        )

    if prompt is None:
        if len(args) == 2 and system is None:
            system, prompt = args
        elif len(args) >= 1:
            prompt = args[0]

    system, prompt = _eli_normalize_prompt(
        prompt=prompt,
        messages=messages,
        system=system,
        **rest,
    )

    if "num_predict" in rest and "max_tokens" not in rest:
        rest["max_tokens"] = rest.pop("num_predict")

    rest.pop("model_path", None)

    return str(system or ""), str(prompt or ""), rest


_LABEL_GRAMMARS: Dict[tuple, Any] = {}


def label_grammar(field: str, labels: Sequence[str], *, quoting: str = "", of: str = r'[^"\\]'):
    """A GBNF grammar admitting only {"<field>": <one of labels>, "confidence": <number>}: a constrained
    judgement the decoder cannot answer outside of, with `quoting` after {"<quoting>": <what it rests on, made of `of`>, ...
    Cached; None when the backend has no grammar."""
    key = (str(field), tuple(labels), quoting, of)
    if key in _LABEL_GRAMMARS:
        return _LABEL_GRAMMARS[key]
    grammar = None
    try:
        from llama_cpp import LlamaGrammar
        alts = " | ".join('"\\"%s\\""' % lab for lab in labels)
        first = '"\\"%s\\":" ws quote ws "," ws ' % quoting if quoting else ""
        gbnf = ('root   ::= "{" ws ' + first + '"\\"%s\\":" ws label ws "," ws "\\"confidence\\":" ws number ws "}"\n'
                'label  ::= %s\n'
                'quote  ::= "\\"" (%s | "\\\\" ["\\\\/bfnrt])* "\\""\n'
                'number ::= "0" ("." [0-9] [0-9]?)? | "1" (".0")?\n'
                'ws     ::= " "?\n') % (field, alts, of)
        grammar = LlamaGrammar.from_string(gbnf, verbose=False)
    except (ImportError, ValueError, RuntimeError, OSError, AttributeError) as failure:
        log.debug("label grammar unavailable: %s", failure)
    _LABEL_GRAMMARS[key] = grammar
    return grammar


def label_budget(field: str, labels: Sequence[str]) -> int:
    """The longest answer label_grammar admits, in characters: the most tokens it can take (a token is
    at least one character), so the call is given exactly the room its answer can need."""
    longest = max((len(str(lab)) for lab in labels), default=0)
    return len('{ "%s": "%s" , "confidence": 0.99 }' % (field, "x" * longest))


@entry_point("model_access", "ask the language model")
def chat_completion(*args, **kwargs) -> str:
    system_prompt, user_prompt, rest = _normalize_call_args(*args, **kwargs)
    if not getattr(_bg_tls, "job", False):
        return _chat_completion_impl(prompt=user_prompt, system=system_prompt, **rest)
    while True:         # a turn that took the model mid-call leaves part of an answer, not an answer
        _bg_tls.cut_short = False
        try:
            text = _chat_completion_impl(prompt=user_prompt, system=system_prompt, **rest)
        except Exception:
            if not getattr(_bg_tls, "cut_short", False) or _SHUTDOWN.is_set():
                raise
            continue
        if not getattr(_bg_tls, "cut_short", False) or _SHUTDOWN.is_set():
            return text


@entry_point("model_access", "ask the language model")
def generate(*args, **kwargs):
    global _llm

    if _llm is None:
        # Auto-reload: a model unloaded (e.g. by a settings save) is brought back rather than failing.
        try:
            _llm = load_model()
        except Exception as _reload_err:
            raise RuntimeError(f"LLM not initialized and reload failed: {_reload_err}")
        if _llm is None:
            raise RuntimeError("LLM not initialized before generate()")

    system_prompt, user_prompt, rest = _normalize_call_args(*args, **kwargs)
    return _generate_impl(prompt=user_prompt, system=system_prompt, **rest)

def generate_json(*args, **kwargs):
    system_prompt, user_prompt, rest = _normalize_call_args(*args, **kwargs)
    return _generate_json_impl(prompt=user_prompt, system=system_prompt, **rest)

def gguf_try_infer(
    prompt: str,
    system: Optional[str] = None,
    max_tokens: int = 64,
    temperature: float = 0.7,
    lock_timeout: float = 0.0,
) -> Optional[str]:
    """
    Non-blocking inference for background/auxiliary paths (e.g. HyDE).
    Tries to acquire _LLM_CALL_LOCK with `lock_timeout` seconds.
    Returns None immediately if the model is currently in use rather than blocking.
    This prevents background tasks from holding the lock and delaying main inference.
    """
    if not _LLM_CALL_LOCK.acquire(blocking=(lock_timeout > 0), timeout=lock_timeout if lock_timeout > 0 else -1):
        return None  # GGUF busy — caller should skip gracefully
    try:
        system_prompt, user_prompt, rest = _normalize_call_args(
            prompt, system=system, max_tokens=max_tokens, temperature=temperature
        )
        result = _chat_completion_impl(prompt=user_prompt, system=system_prompt, **rest)
        return result or None
    except Exception:
        return None
    finally:
        _LLM_CALL_LOCK.release()


def unload_model() -> None:
    """Unload the model: calls on it stop at their next token instead of being waited for, it is
    closed (no Llama.__del__ crash at exit) and its saved states are forgotten (_let_go_of_model)."""
    global _load_failed, _last_error
    _let_go_of_model(count_as_unload=True)
    _load_failed = False
    _last_error = None


# Reload coordination: set by reload_model() so callers can poll without blocking the UI thread.
_reload_state: Dict[str, Any] = {
    "in_progress": False,
    "started_ts": 0.0,
    "finished_ts": 0.0,
    "ok": None,
    "error": "",
    "params": {},
}


def reload_model(*, await_completion: bool = True) -> Dict[str, Any]:
    """Unload and reload the GGUF model with current settings.

    Used after a settings change that requires a fresh Llama instance
    (n_ctx, n_gpu_layers, model_path, batch_size, cache_type_k/v, etc).
    Calls on the old model stop rather than being waited for; no call reaches the new one before
    it is whole (load_model hands it out only then), and no other load runs in between.

    Returns a dict mirror of `_reload_state` with the outcome.
    """
    global _reload_state
    import time as _time
    _reload_state = {
        "in_progress": True,
        "started_ts": _time.time(),
        "finished_ts": 0.0,
        "ok": None,
        "error": "",
        "params": {},
    }
    try:
        # Re-publish the env from the saved settings: the GUI pins ELI_GGUF_MODEL_PATH, which get_model_path() prefers.
        try:
            from eli.core.runtime_settings import (
                load_settings_from_disk as _rs_disk,
                apply_env as _rs_apply_env,
            )
            _disk = _rs_disk()
            _prev_path = str(
                (globals().get("_live_runtime_params") or {}).get("model_path")
                or (globals().get("_live_runtime_override") or {}).get("model_path")
                or os.environ.get("ELI_GGUF_MODEL_PATH")
                or ""
            )
            _rs_apply_env(_disk)
            _new_path = str(
                (_disk or {}).get("model_path")
                or (_disk or {}).get("custom_model_path")
                or (_disk or {}).get("bundled_model_path")
                or ""
            ).strip()
            # Different weights → drop last-known-good ctx/gpu (sized for the old file).
            if _new_path and _prev_path:
                from eli.core.paths import resolve_runtime_path as _rrp
                try:
                    if _rrp(_new_path).resolve() != _rrp(_prev_path).resolve():
                        clear_live_runtime_override()
                except Exception:
                    clear_live_runtime_override()
        except Exception:
            log.debug("[GGUF] reload env sync skipped", exc_info=True)

        # One load at a time across the unload and the load; the embedder is placed after it, outside the model lock.
        with _LOADING:
            unload_model()
            llm = load_model(force_reload=True)
            params = dict(globals().get("_live_runtime_params") or {})
            _reload_state["params"] = params
            _reload_state["ok"] = llm is not None
    except Exception as exc:
        _reload_state["ok"] = False
        _reload_state["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        _reload_state["in_progress"] = False
        _reload_state["finished_ts"] = _time.time()
    return dict(_reload_state)


def get_last_error() -> Optional[str]:
    """Why no model is loaded: the last refusal or failed load, None after a load."""
    return _last_error or _last_load_error


def get_last_load_params() -> Dict[str, Any]:
    """Parameters the model was last loaded with: `_last_params`, else `_live_runtime_params`."""
    if _last_params:
        return dict(_last_params)
    live = globals().get("_live_runtime_params") or {}
    return dict(live)


import atexit as _atexit

from eli.utils.log import get_logger
log = get_logger(__name__)

_atexit.register(unload_model)

# Aliases expected by cognitive_engine._init_gguf()
_get_model = load_model
get_model = load_model
is_available = lambda: load_model() is not None


def is_loaded() -> bool:
    return _llm is not None


def _sync_world_model_runtime(payload):
    """
    Keep artifacts/runtime/world_model.json aligned with the live GGUF runtime snapshot.
    """
    try:
        snap = dict(payload or {})
        if "batch_size" not in snap and "n_batch" in snap:
            snap["batch_size"] = snap.get("n_batch")
        from eli.runtime.self_model_refresh import refresh_world_model_runtime
        refresh_world_model_runtime(snap)
    except Exception as e:
        try:
            log.debug(f"[GGUF] PhaseAR2 world_model runtime sync failed: {e}")
        except Exception:
            _SWLOG.debug("suppressed exception", exc_info=True)


def _write_shared_runtime_snapshot(payload: Dict[str, Any]) -> None:
    try:
        from eli.core.paths import get_paths
        snap_path = Path(get_paths().artifacts_dir) / "runtime_snapshot.json"
        snap_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        _sync_world_model_runtime(payload)
        log.debug(f"[GGUF] shared runtime snapshot -> {snap_path}")
    except Exception as e:
        log.debug(f"[GGUF] shared runtime snapshot write failed: {e}")


def get_effective_runtime_report() -> Dict[str, Any]:
    """What the loaded model was asked for and loaded with; the snapshot below when nothing loaded here."""
    return dict(_ELI_EFFECTIVE_RUNTIME_REPORT) if _ELI_EFFECTIVE_RUNTIME_REPORT else get_runtime_snapshot()


def get_runtime_snapshot() -> Dict[str, Any]:
    if _ELI_EFFECTIVE_RUNTIME_REPORT and _llm is not None:
        return dict(_ELI_EFFECTIVE_RUNTIME_REPORT)
    settings = _load_runtime_settings()
    model_path = get_model_path()

    snap: Dict[str, Any] = {
        "provider": "gguf",
        "loaded": _llm is not None,
        "model_path": str(model_path) if model_path else "",
        "model_name": model_path.name if model_path else "",
        "n_ctx": 0,
        "n_gpu_layers": 0,
        "n_threads": 0,
        "n_batch": 0,
    }

    try:
        _live = globals().get("_live_runtime_override") or globals().get("_live_runtime_params") or {}
        if isinstance(_live, dict):
            if _live.get("provider"):
                snap["provider"] = str(_live.get("provider"))
            if _live.get("model_path"):
                snap["model_path"] = str(_live.get("model_path"))
            if _live.get("model_name"):
                snap["model_name"] = str(_live.get("model_name"))
            if "n_ctx" in _live:
                snap["n_ctx"] = int(_live["n_ctx"])
            if "n_gpu_layers" in _live:
                snap["n_gpu_layers"] = int(_live["n_gpu_layers"])
            if "n_threads" in _live:
                snap["n_threads"] = int(_live["n_threads"])
            if "n_batch" in _live:
                snap["n_batch"] = int(_live["n_batch"])
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)

    if not snap["n_ctx"]:
        try:
            snap["n_ctx"] = int(_runtime_value(settings, "n_ctx", "context_size", default=0) or 0)
        except Exception:
            snap["n_ctx"] = 0

    if not snap["n_gpu_layers"]:
        try:
            snap["n_gpu_layers"] = int(_runtime_value(settings, "n_gpu_layers", "gpu_layers", default=0) or 0)
        except Exception:
            snap["n_gpu_layers"] = 0

    if not snap["n_threads"]:
        try:
            snap["n_threads"] = int(_runtime_value(settings, "n_threads", "threads", "cpu_threads", default=(os.cpu_count() or 0)) or 0)
        except Exception:
            snap["n_threads"] = int(os.cpu_count() or 0)

    if not snap["n_batch"]:
        try:
            snap["n_batch"] = int(_runtime_value(settings, "batch_size", "n_batch", default=0) or 0)
        except Exception:
            snap["n_batch"] = 0

    def _read_int(obj, name):
        try:
            val = getattr(obj, name, None)
            if callable(val):
                val = val()
            if val in (None, "", 0):
                return None
            return int(val)
        except Exception:
            return None

    if _llm is not None:
        for attr_name, key in (
            ("n_ctx", "n_ctx"),
            ("n_batch", "n_batch"),
            ("n_threads", "n_threads"),
            ("n_gpu_layers", "n_gpu_layers"),
        ):
            val = _read_int(_llm, attr_name)
            if val is not None:
                snap[key] = val

        for container_name, mappings in (
            ("context_params", (("n_ctx", "n_ctx"), ("n_batch", "n_batch"), ("n_threads", "n_threads"))),
            ("model_params", (("n_gpu_layers", "n_gpu_layers"),)),
            ("params", (("n_ctx", "n_ctx"), ("n_batch", "n_batch"), ("n_threads", "n_threads"), ("n_gpu_layers", "n_gpu_layers"))),
        ):
            try:
                container = getattr(_llm, container_name, None)
            except Exception:
                container = None
            if container is None:
                continue
            for attr_name, key in mappings:
                val = _read_int(container, attr_name)
                if val is not None:
                    snap[key] = val

    try:
        _ov = globals().get("_live_runtime_override") or {}
        if isinstance(_ov, dict):
            if _ov.get("provider"):
                snap["provider"] = str(_ov.get("provider"))
            if _ov.get("model_path"):
                snap["model_path"] = str(_ov.get("model_path"))
            if _ov.get("model_name"):
                snap["model_name"] = str(_ov.get("model_name"))
            if "loaded" in _ov:
                snap["loaded"] = bool(_ov.get("loaded"))
            for src, dst in (
                ("n_ctx", "n_ctx"),
                ("n_gpu_layers", "n_gpu_layers"),
                ("n_threads", "n_threads"),
                ("n_batch", "n_batch"),
            ):
                val = _ov.get(src, None)
                if val not in (None, "", 0):
                    snap[dst] = int(val)
    except Exception:
        _SWLOG.debug("suppressed exception", exc_info=True)

    return snap


def set_live_runtime_override(payload: dict | None) -> None:
    global _live_runtime_override
    _live_runtime_override = dict(payload) if payload else None

def clear_live_runtime_override() -> None:
    global _live_runtime_override
    _live_runtime_override = None

def get_live_runtime_override():
    return _live_runtime_override


# Stream-aware persona/role-prefix filter, delegating to output_governor as the one source of truth.
def _stream_clean(text: str) -> str:
    if not isinstance(text, str):
        return text
    try:
        from eli.cognition.output_governor import govern_output as _gov
        return _gov(text)
    except Exception:
        return text


def _stream_chunk_text(tok) -> str:
    """Text of one streamed chunk, whatever shape it arrives in (a str, a dict such as
    {"response": "..."}, or OpenAI-shaped)."""
    if isinstance(tok, str):
        return tok
    if isinstance(tok, dict):
        for key in ("response", "text", "content", "delta"):
            val = tok.get(key)
            if isinstance(val, str) and val:
                return val
        # OpenAI-shaped: {"choices": [{"text": ...}]}
        try:
            choice = (tok.get("choices") or [{}])[0]
            for key in ("text", "content"):
                val = choice.get(key)
                if isinstance(val, str) and val:
                    return val
            delta = choice.get("delta") or {}
            val = delta.get("content")
            if isinstance(val, str) and val:
                return val
        except Exception:
            log.debug("stream chunk shape not recognised", exc_info=True)
    return ""


class _CleanTokenStream:
    """Iterator over cleaned streaming tokens whose ``str()``/``repr()`` never expose the default
    ``<generator object ...>`` text.

    Several engine hops do ``str(chunk or "")`` on what they receive; ``str()`` here returns the reply
    text (draining what remains), never a repr. Tokens are buffered as they stream, so ``str()`` after
    partial iteration still returns everything seen.
    """

    __slots__ = ("_it", "_buf")

    def __init__(self, it):
        self._it = iter(it)
        self._buf: list[str] = []

    def __iter__(self):
        return self

    def __next__(self):
        tok = next(self._it)
        self._buf.append(_stream_chunk_text(tok))
        return tok

    def _drain(self) -> str:
        for tok in self._it:
            self._buf.append(_stream_chunk_text(tok))
        return "".join(self._buf)

    def __str__(self) -> str:
        return self._drain()

    __repr__ = __str__


def _wrap_stream_or_text(out):
    if isinstance(out, str):
        return _stream_clean(out)

    # Streaming: buffer the head so split tokens like " As" + " ELI:" can be cleaned before display.
    if hasattr(out, "__iter__") and not isinstance(out, (str, bytes, dict, list, tuple)):
        def gen():
            head = ""
            released = False
            for chunk in out:
                if not isinstance(chunk, str):
                    yield chunk
                    continue
                if not released:
                    head += chunk
                    if len(head) < 80 and ":" not in head and "\n" not in head:
                        continue
                    cleaned = _stream_clean(head)
                    released = True
                    if cleaned:
                        yield cleaned
                else:
                    yield _stream_clean(chunk)
            if not released and head:
                cleaned = _stream_clean(head)
                if cleaned:
                    yield cleaned
        return _CleanTokenStream(gen())

    if isinstance(out, dict):
        for k in ("text", "response", "content", "message", "final"):
            if isinstance(out.get(k), str):
                out[k] = _stream_clean(out[k])
    return out


def _wrap_generate(fn):
    if getattr(fn, "_eli_inference_wrapped", False):
        return fn

    def wrapped(*args, **kwargs):
        return _wrap_stream_or_text(fn(*args, **kwargs))

    wrapped._eli_inference_wrapped = True
    return wrapped


# `generate` self-recurses for auto-reload, so it is wrapped in place (a rebind would double-wrap each retry).
if callable(globals().get("generate")):
    globals()["generate"] = _wrap_generate(globals()["generate"])
