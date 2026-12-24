from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Dict

try:
    from eli.core.portable_paths import PROJECT_ROOT, make_portable_path_value, resolve_path_value
except Exception:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]

    def resolve_path_value(value: Any, root: str | Path | None = None) -> Any:
        if not isinstance(value, str) or not value.strip() or "://" in value:
            return value
        expanded = os.path.expandvars(os.path.expanduser(value.strip()))
        p = Path(expanded)
        if p.is_absolute():
            return str(p)
        return str((Path(root or PROJECT_ROOT).resolve() / p).resolve())

    def make_portable_path_value(value: Any, root: str | Path | None = None) -> Any:
        if not isinstance(value, str) or not value.strip() or "://" in value:
            return value
        root_path = Path(root or PROJECT_ROOT).resolve()
        try:
            return str(Path(value).expanduser().resolve().relative_to(root_path)).replace("\\", "/")
        except Exception:
            return value

from eli.core.paths import get_paths


from eli.utils.log import get_logger
log = get_logger(__name__)

_MODEL_PATH_KEYS = {
    "model_path", "bundled_model_path", "custom_model_path",
    "gguf_model_path", "image_model_path",
}


def _settings_file() -> Path:
    env = os.environ.get("ELI_SETTINGS_FILE") or os.environ.get("ELI_SETTINGS_PATH")
    if env:
        return Path(env).expanduser().resolve()

    config_dir = os.environ.get("ELI_CONFIG_DIR")
    if config_dir:
        return (Path(config_dir).expanduser().resolve() / "settings.json").resolve()

    try:
        return (get_paths().config_dir / "settings.json").resolve()
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    return (PROJECT_ROOT / "config" / "settings.json").resolve()


AUTO_N_CTX: int = 0

DEFAULTS: Dict[str, Any] = {
    "provider": "custom_gguf",
    "model_path": "",
    "bundled_model_path": "",
    "custom_model_path": "",
    "ollama_host": "http://localhost:11434",
    "ollama_model": "",
    "persona_file": "",
    "user_name": "",
    "user_text_color": "#4DA3FF",
    "image_style_profile": "auto",
    "image_palette_profile": "auto",
    "image_profile_notes": "",
    "image_backend": "auto",
    "image_model_path": "",
    "image_device": "auto",
    "image_quality_preset": "ultra",
    "image_steps": 36,
    "image_guidance": 7.2,
    "image_negative_prompt": "",
    "image_default_project_path": "",
    "image_default_count": 1,
    "image_default_width": 1400,
    "image_default_height": 900,
    "image_auto_personalize": True,
    "image_auto_open": True,
    "image_use_chat_context": True,
    "image_use_proactive_context": True,
    "n_ctx": AUTO_N_CTX,
    "max_tokens": 4096,
    "temperature": 0.7,
    "top_p": 0.95,
    "top_k": 40,
    "repeat_penalty": 1.1,
    "n_gpu_layers": 0,
    "compute_mode": "auto",
    "moe_expert_offload": "auto",
    "n_gpu_layers_model": "",
    "n_gpu_layers_source": "",
    "n_threads": 0,
    "batch_size": 512,
    "ram_budget_percent": 60,
    "fit_priority": "balanced",
    "use_mmap": True,
    "use_mlock": False,
    "tensor_split": "",
    "main_gpu": 0,
    "split_mode": "",
    "gpu_devices": "",
    "gpu_profiles_file": "",
    "model_thinking": False,
    "cache_type_k": "",
    "cache_type_v": "",
    "auto_speak": False,
    "tts_voice": "",
    "tts_engine": "auto",
    "hub_zone": "Home",
    "bluetooth_display_name": "",
    "audio_output_aliases": {},
    "device_custom_names": {},
    "mic_enabled": False,
    "auto_save": True,
    "log_to_file": True,
    "auto_load": True,
    "first_run_complete": False,
    "theme": "dark",
    "searxng_url": "",
    "gaze_dwell_click": False,
    "gaze_dwell_seconds": 1.0,
    "gaze_dwell_radius": 60,
    "gaze_dwell_min_confidence": 0.35,
    "vision_enabled": True,
    "embedder_model_path": "",
    "vision_model_path": "",
    "vision_mmproj_path": "",
    "vision_chat_handler": "",
    "vision_n_ctx": 4096,
    "vision_n_gpu_layers": -1,
    "vision_n_batch": 256,
    "vision_clip_on_gpu": False,
    "vision_max_image_px": 1280,
    "vision_max_tokens": 512,
    "vision_temperature": 0.2,
    "vision_repeat_penalty": 1.3,
    "vision_fast_enabled": True,
    "vision_fast_model_path": "",
    "vision_fast_mmproj_path": "",
    "vision_fast_chat_handler": "",
    "vision_fast_n_ctx": 2048,
    "vision_fast_n_gpu_layers": -1,
    "vision_fast_no_swap": False,
    "vision_coresident": False,
    "vision_fuse_with_text_model": True,
    "vision_default_prompt": "",
    "ambient_vision_enabled": False,
    "ambient_vision_interval": 300,

    "ui_ground_backend": "none",
    "ui_ground_model_path": "",
    "computer_use_backend": "none",
    "computer_use_model_path": "",
    "allow_remote_grounding": False,
    "screen_locate_backends": ["atspi", "vl_ground", "ocr"],
    "screen_analysis_depth": "standard",
    "screen_analysis_use_memory": True,
    "screen_analysis_use_research": True,
    "screen_analysis_always_memory": False,
    "habit_shell_enabled": True,
}

ALL_GPU_LAYERS = -1
_LEGACY_ALL_GPU_LAYERS = 99


def pinned_gpu_layers_for_model(model_path, settings=None, current_ctx=None):
    """The user's pinned n_gpu_layers, but only when it was chosen for THIS model AT THIS context
    window (a layer count is absolute, and the KV cache grows with ctx); None means "let the tuner
    measure". "All layers" (ALL_GPU_LAYERS, -1) is a policy, not a measurement, and always applies.
    Lives here because the server/API path resolves the same setting."""
    s = settings if settings is not None else (load_settings() or {})
    try:
        pin = int(s.get("n_gpu_layers") or 0)
    except Exception:
        return None
    if not pin:
        return None
    if pin < 0:
        return ALL_GPU_LAYERS
    source = str(s.get("n_gpu_layers_source") or "").strip().lower()
    if source == "tuner":
        return None
    if not source:
        try:
            if int(s.get("hw_profile_n_gpu_layers") or 0) == pin:
                return None
        except Exception:
            pass
    recorded = model_identity_key(s.get("n_gpu_layers_model"))
    current = model_identity_key(model_path)
    if not (recorded and current and recorded == current):
        return None
    if current_ctx is not None:
        try:
            recorded_ctx = int(s.get("n_gpu_layers_ctx") or 0)
        except Exception:
            recorded_ctx = 0
        if recorded_ctx and int(current_ctx) != recorded_ctx:
            return None
    return pin


def model_identity_key(model_path) -> str:
    """Comparable identity for a model file on every OS: either path separator, case-folded (NTFS and
    the default macOS filesystem are case-insensitive)."""
    raw = str(model_path or "").strip().replace("\\", "/")
    return raw.rsplit("/", 1)[-1].strip().casefold()


ENV_TO_KEY = {
    "ELI_PROVIDER": "provider",
    "ELI_MODEL_PATH": "model_path",
    "ELI_GGUF_MODEL_PATH": "model_path",
    "ELI_BUNDLED_MODEL_PATH": "bundled_model_path",
    "ELI_CUSTOM_MODEL_PATH": "custom_model_path",
    "ELI_OLLAMA_HOST": "ollama_host",
    "ELI_OLLAMA_MODEL": "ollama_model",
    "ELI_PERSONA_FILE": "persona_file",
    "ELI_USER_NAME": "user_name",
    "ELI_USER_TEXT_COLOR": "user_text_color",
    "ELI_N_CTX": "n_ctx",
    "ELI_MAX_TOKENS": "max_tokens",
    "ELI_TEMPERATURE": "temperature",
    "ELI_TOP_P": "top_p",
    "ELI_TOP_K": "top_k",
    "ELI_REPEAT_PENALTY": "repeat_penalty",
    "ELI_N_GPU_LAYERS": "n_gpu_layers",
    "ELI_GPU_LAYERS": "n_gpu_layers",
    "ELI_N_THREADS": "n_threads",
    "ELI_CPU_THREADS": "n_threads",
    "ELI_BATCH_SIZE": "batch_size",
    "ELI_USE_MMAP": "use_mmap",
    "ELI_USE_MLOCK": "use_mlock",
    "ELI_TENSOR_SPLIT": "tensor_split",
    "ELI_GGUF_TENSOR_SPLIT": "tensor_split",
    "ELI_MAIN_GPU": "main_gpu",
    "ELI_GGUF_MAIN_GPU": "main_gpu",
    "ELI_SPLIT_MODE": "split_mode",
    "ELI_GGUF_SPLIT_MODE": "split_mode",
    "ELI_GPU_DEVICES": "gpu_devices",
    "ELI_RAM_BUDGET_PERCENT": "ram_budget_percent",
    "ELI_FIT_PRIORITY": "fit_priority",
    "ELI_GPU_PROFILES_FILE": "gpu_profiles_file",
    "ELI_AUTO_SPEAK": "auto_speak",
    "ELI_MIC_ENABLED": "mic_enabled",
    "ELI_AUTO_SAVE": "auto_save",
    "ELI_LOG_TO_FILE": "log_to_file",
    "ELI_AUTO_LOAD": "auto_load",
    "ELI_THEME": "theme",
}

LEGACY_KEY_MIGRATIONS = {
    "gpu_layers": "n_gpu_layers",
    "cpu_threads": "n_threads",
}

INT_KEYS = {
    "n_ctx", "max_tokens", "top_k", "n_gpu_layers", "n_threads", "batch_size",
    "image_default_count", "image_default_width", "image_default_height",
    "image_steps",
}
FLOAT_KEYS = {"temperature", "top_p", "repeat_penalty", "image_guidance"}
BOOL_KEYS = {"use_mmap", "use_mlock", "auto_speak", "mic_enabled",
             "auto_save", "log_to_file", "auto_load", "first_run_complete",
             "image_auto_personalize", "image_auto_open",
             "image_use_chat_context", "image_use_proactive_context",
             "model_thinking"}

_MIGRATION_LOGGED = False
_HEAL_LOGGED = False
_LAST_LOAD_SETTINGS_FILE_CORRUPT = False


def settings_file_was_corrupt_on_last_load() -> bool:
    return _LAST_LOAD_SETTINGS_FILE_CORRUPT


def _coerce_value(key: str, value: Any) -> Any:
    if key in BOOL_KEYS:
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    if key in INT_KEYS:
        try:
            return int(value)
        except Exception:
            return DEFAULTS.get(key)
    if key in FLOAT_KEYS:
        try:
            return float(value)
        except Exception:
            return DEFAULTS.get(key)
    return value


def _tuner_threads_to_auto(out: Dict[str, Any]) -> None:
    """Previously the tuner saved its own thread count (logical threads less one or two); 0 now
    means the physical cores, and a count the tuner wrote goes back to that. On a 6-core, 12-thread
    processor the saved 10 measured no faster than 6 and kept every core busy while ELI answered."""
    logical = os.cpu_count() or 0
    try:
        n = int(out.get("n_threads") or 0)
    except (TypeError, ValueError):
        return
    if n and n in (logical - 1, logical - 2):
        out["n_threads"] = 0


def _session_log_on(out: Dict[str, Any]) -> None:
    """The session log was off by default, and the settings page saved that default with everything
    else: a file that says off was written before it could be read back. On once; switched off after
    this, it stays off."""
    if out.get("log_to_file") is False:
        out["log_to_file"] = True


def _moe_on_to_auto(out: Dict[str, Any]) -> None:
    """A saved moe "on" (offered as "experts in RAM, all layers on the GPU") becomes "auto", which is
    what that text described; every layer's experts in RAM is now its own choice, "all"."""
    if str(out.get("moe_expert_offload") or "").strip().lower() == "on":
        out["moe_expert_offload"] = "auto"


def _tuned_layer_pins_not_typed(out: Dict[str, Any]) -> None:
    """A GPU-layer count an older build saved as the user's was the tuner's last number in the
    Settings box: it is kept as the tuner's, so the planner fits what the cards hold."""
    if str(out.get("n_gpu_layers_source") or "").strip().lower() == "user":
        out["n_gpu_layers_source"] = "tuner"


_REVISIONS = (_tuner_threads_to_auto, _session_log_on, _moe_on_to_auto, _tuned_layer_pins_not_typed)


def _migrate_legacy_keys(data: Dict[str, Any]) -> tuple[Dict[str, Any], list[str]]:
    """Fold legacy keys into canonical ones. Returns (migrated_data, list_of_migrated_keys)."""
    migrated: list[str] = []
    out = dict(data)
    for old_key, new_key in LEGACY_KEY_MIGRATIONS.items():
        if old_key in out:
            if new_key not in out:
                out[new_key] = out[old_key]
            del out[old_key]
            migrated.append(old_key)
    return out, migrated


def _bring_up_to_date(data: Dict[str, Any]) -> tuple[Dict[str, Any], list[str]]:
    """Legacy keys folded in, then the one-time revisions the file has not had yet."""
    out, migrated = _migrate_legacy_keys(data)
    try:
        done = int(out.get("settings_revision") or 0)
    except (TypeError, ValueError):
        done = 0
    for step in _REVISIONS[done:]:
        step(out)
    if done < len(_REVISIONS):
        out["settings_revision"] = len(_REVISIONS)
        migrated.append("settings_revision")
    return out, migrated


def _resolve_relative_model_paths(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Convert portable model path values to absolute paths for this machine."""
    out = dict(settings)
    for key in _MODEL_PATH_KEYS:
        val = out.get(key, "")
        if not val or not isinstance(val, str):
            continue
        out[key] = resolve_path_value(val, PROJECT_ROOT)
    return out


def _portable_settings_for_storage(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Store project-owned paths as relative values so settings move machines."""
    out = dict(settings)
    for key in _MODEL_PATH_KEYS:
        if key in out:
            out[key] = make_portable_path_value(out[key], PROJECT_ROOT)
    return out


def _model_folders_for(settings: Dict[str, Any]) -> list:
    """Every model folder (eli/core/model_folders), read from the settings being loaded: the folders
    the user named are where a model that moved is most likely to be."""
    try:
        from eli.core.model_folders import model_folders
        return list(model_folders(settings, include_loaded=False))
    except (ImportError, OSError, RuntimeError, ValueError) as failure:
        log.debug("[SETTINGS] model folders unavailable to the path healer: %s", failure)
        return []


_HEAL_MISSES: set = set()


def _heal_model_paths(settings: Dict[str, Any]) -> tuple[Dict[str, Any], bool]:
    """
    Detect stale absolute paths (e.g. from a different machine) and relocate
    them by searching for the same filename under the current project root and
    in every model folder the user named (eli/core/model_folders).
    Returns (healed_settings, changed).
    """
    global _HEAL_LOGGED
    gguf_search = [
        PROJECT_ROOT / "models" / "gguf" / "base",
        PROJECT_ROOT / "models" / "gguf",
        PROJECT_ROOT / "models",
    ]
    image_search = [
        PROJECT_ROOT / "models" / "image",
        PROJECT_ROOT / "models",
    ]

    changed = False
    out = dict(settings)
    folders = None

    for key in _MODEL_PATH_KEYS:
        val = out.get(key, "")
        if not val or not isinstance(val, str):
            continue
        p = Path(val)
        if not p.is_absolute() or p.exists():
            continue

        filename = p.name
        if not filename:
            continue
        if folders is None:
            folders = _model_folders_for(settings)
        miss = (key, val, tuple(str(f) for f in folders))
        if miss in _HEAL_MISSES:
            continue

        dirs = (image_search if key == "image_model_path" else gguf_search) + folders
        found: str | None = None

        for d in dirs:
            candidate = d / filename
            if candidate.exists():
                found = str(candidate)
                break
            if key == "image_model_path" and d.exists():
                for item in d.iterdir():
                    if item.name == filename and item.is_dir():
                        found = str(item)
                        break
            if found:
                break

        if found:
            if not _HEAL_LOGGED:
                log.debug(f"[SETTINGS] Healed stale path '{key}': {val} → {found}")
            out[key] = found
            changed = True
        else:
            _HEAL_MISSES.add(miss)

    mp = out.get("model_path", "")
    if not mp or (mp and not Path(mp).exists()):
        for fallback in ("custom_model_path", "bundled_model_path", "gguf_model_path"):
            fb_val = out.get(fallback, "")
            if fb_val and Path(fb_val).exists():
                out["model_path"] = fb_val
                changed = True
                break

    if changed and not _HEAL_LOGGED:
        _HEAL_LOGGED = True

    return out, changed


def _load_settings_unsanitized(*, apply_env_overlay: bool = True) -> Dict[str, Any]:
    global _MIGRATION_LOGGED, _LAST_LOAD_SETTINGS_FILE_CORRUPT
    settings = dict(DEFAULTS)
    settings_file = _settings_file()

    raw: Dict[str, Any] = {}
    read_text = ""
    _LAST_LOAD_SETTINGS_FILE_CORRUPT = False
    if settings_file.exists():
        try:
            read_text = settings_file.read_text(encoding="utf-8")
            parsed = json.loads(read_text)
            if isinstance(parsed, dict):
                raw = parsed
            else:
                _LAST_LOAD_SETTINGS_FILE_CORRUPT = True
        except Exception as exc:
            _LAST_LOAD_SETTINGS_FILE_CORRUPT = True
            log.warning(
                "[SETTINGS] %s exists but could not be parsed (%s) — falling back "
                "to built-in defaults, NOT your saved configuration",
                settings_file, exc,
            )

    migrated_data, migrated_keys = _bring_up_to_date(raw)
    if migrated_keys and raw:
        try:
            settings_file.parent.mkdir(parents=True, exist_ok=True)
            from eli.core.secure_io import secure_write_text as _secure_write
            with _FILE_LOCK:
                if settings_file.read_text(encoding="utf-8") == read_text:
                    _secure_write(settings_file, json.dumps(migrated_data, indent=2, ensure_ascii=False), mode=0o600)
            if not _MIGRATION_LOGGED:
                log.debug(f"[SETTINGS] Migrated {len(migrated_keys)} legacy keys: {migrated_keys}")
                _MIGRATION_LOGGED = True
        except Exception as e:
            log.debug(f"[SETTINGS] Migration save failed (non-fatal): {e}")

    settings.update(migrated_data)

    settings = _resolve_relative_model_paths(settings)

    settings, healed = _heal_model_paths(settings)
    if healed:
        try:
            _persist_healed_paths(settings, settings_file)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    if apply_env_overlay:
        for env_name, key in ENV_TO_KEY.items():
            val = os.environ.get(env_name)
            if val not in (None, ""):
                settings[key] = _coerce_value(key, val)

    settings["n_threads"] = int(settings.get("n_threads", DEFAULTS["n_threads"]))
    settings["n_gpu_layers"] = int(settings.get("n_gpu_layers", DEFAULTS["n_gpu_layers"]))
    for _key in ("n_gpu_layers", "vision_n_gpu_layers", "vision_fast_n_gpu_layers"):
        try:
            if int(settings.get(_key) or 0) == _LEGACY_ALL_GPU_LAYERS:
                settings[_key] = ALL_GPU_LAYERS
        except (TypeError, ValueError):
            log.debug("unreadable %s", _key, exc_info=True)
    settings["gpu_layers"] = settings["n_gpu_layers"]

    if not settings.get("model_path"):
        settings["model_path"] = (
            settings.get("custom_model_path")
            or settings.get("bundled_model_path")
            or ""
        )

    return settings


def _persist_healed_paths(settings: Dict[str, Any], settings_file: Path) -> None:
    """Write healed model paths back into the settings file."""
    with _FILE_LOCK:
        _persist_healed_paths_locked(settings, settings_file)


def _persist_healed_paths_locked(settings: Dict[str, Any], settings_file: Path) -> None:
    existing: Dict[str, Any] = {}
    if settings_file.exists():
        try:
            parsed = json.loads(settings_file.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                existing = parsed
        except Exception:
            log.debug("suppressed exception", exc_info=True)
    for key in _MODEL_PATH_KEYS:
        if key in settings:
            existing[key] = settings[key]
    existing = _portable_settings_for_storage(existing)
    settings_file.parent.mkdir(parents=True, exist_ok=True)
    from eli.core.secure_io import secure_write_text as _secure_write
    _secure_write(settings_file, json.dumps(existing, indent=2, ensure_ascii=False), mode=0o600)


_FILE_LOCK = threading.RLock()


def save_settings(settings: Dict[str, Any]) -> None:
    """Merge-save: read current file, apply updates, strip legacy keys, write back.

    Pass only the keys being changed. A whole load_settings() view handed back writes every
    default, every one-session environment override (ELI_N_CTX, ELI_MODEL_PATH...) and every
    derived value into the file as if the user had chosen them."""
    with _FILE_LOCK:
        _save_settings_locked(settings)


def _save_settings_locked(settings: Dict[str, Any]) -> None:
    settings_file = _settings_file()

    existing: Dict[str, Any] = {}
    if settings_file.exists():
        try:
            parsed = json.loads(settings_file.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                existing = parsed
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    existing, _ = _bring_up_to_date(existing)

    for k, v in settings.items():
        if k in LEGACY_KEY_MIGRATIONS:
            existing[LEGACY_KEY_MIGRATIONS[k]] = v
        else:
            existing[k] = v

    existing = _portable_settings_for_storage(existing)

    if "n_threads" in existing:
        try: existing["n_threads"] = int(existing["n_threads"])
        except Exception: pass
    if "n_gpu_layers" in existing:
        try:
            existing["n_gpu_layers"] = int(existing["n_gpu_layers"])
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    settings_file.parent.mkdir(parents=True, exist_ok=True)
    from eli.core.secure_io import secure_write_text as _secure_write
    _secure_write(settings_file, json.dumps(existing, indent=2, ensure_ascii=False), mode=0o600)

    try:
        apply_env(dict(existing))
    except Exception:
        log.debug("[SETTINGS] apply_env after save failed", exc_info=True)


def load_settings_from_disk() -> Dict[str, Any]:
    """Load settings.json without letting process model-path env vars win (the *saved* selection)."""
    return load_settings(apply_env_overlay=False)


def update_settings(**kwargs: Any) -> Dict[str, Any]:
    """Convenience: save specific keys, return the full new state."""
    save_settings(kwargs)
    return load_settings()


LIVE_KEYS: set = {
    "max_tokens", "temperature", "top_p", "top_k", "repeat_penalty",
    "stop_sequences",
}

RELOAD_KEYS: set = {
    "provider", "model_path", "custom_model_path", "bundled_model_path",
    "gguf_model_path", "ollama_host", "ollama_model",
    "n_ctx", "n_threads", "n_gpu_layers", "batch_size",
    "cache_type_k", "cache_type_v",
    "use_mmap", "use_mlock",
}


def apply_runtime_settings(delta: Dict[str, Any], *, do_reload: bool = True) -> Dict[str, Any]:
    """Apply a settings delta and classify what action it requires.

    Saves the delta to settings.json (merged with existing). Returns:
      {
        "applied_live": [keys that take effect on next inference call],
        "requires_reload": [keys that require a Llama rebuild],
        "reload_triggered": bool,
        "reload_result": dict | None,
      }

    When `do_reload=True` and any RELOAD_KEYS changed, this triggers
    `gguf_inference.reload_model()` synchronously. Set `do_reload=False`
    to defer reload (e.g. when batching multiple calls).
    """
    existing = load_settings() or {}
    save_settings(delta)

    applied_live: list = []
    requires_reload: list = []
    for k, v in delta.items():
        if k in LIVE_KEYS:
            applied_live.append(k)
        elif k in RELOAD_KEYS and existing.get(k) != v:
            requires_reload.append(k)

    out: Dict[str, Any] = {
        "applied_live": applied_live,
        "requires_reload": requires_reload,
        "reload_triggered": False,
        "reload_result": None,
    }

    if do_reload and requires_reload:
        try:
            from eli.cognition import gguf_inference as _gi
            out["reload_result"] = _gi.reload_model(await_completion=True)
            out["reload_triggered"] = True
        except Exception as exc:
            out["reload_result"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    return out


def load_runtime_settings() -> Dict[str, Any]:
    return load_settings()


def _resolve_gpu_split(s):
    """Resolve (tensor_split, main_gpu, split_mode) for multi-GPU.

    Precedence: explicit settings/env values win; otherwise the active profile from
    config/gpu_profiles.json (or ELI_GPU_PROFILES_FILE). Returns ("", None, "") when no
    split is configured. Mirrors the model-catalog override pattern; fully local.
    """
    ts = str(s.get("tensor_split", "") or "").strip()
    main_gpu = s.get("main_gpu")
    sm = str(s.get("split_mode", "") or "").strip()
    if ts:
        return ts, main_gpu, sm
    try:
        candidates = []
        envp = (os.environ.get("ELI_GPU_PROFILES_FILE") or str(s.get("gpu_profiles_file", "") or "")).strip()
        if envp:
            candidates.append(Path(envp).expanduser())
        candidates.append(_eli_runtime_physical_project_root() / "config" / "gpu_profiles.json")
        for p in candidates:
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                profs = data.get("profiles", data) if isinstance(data, dict) else data
                for prof in (profs or []):
                    if isinstance(prof, dict) and prof.get("enabled") and prof.get("tensor_split"):
                        _ts = prof["tensor_split"]
                        _ts = ",".join(str(x) for x in _ts) if isinstance(_ts, (list, tuple)) else str(_ts)
                        return _ts.strip(), prof.get("main_gpu", main_gpu), str(prof.get("split_mode", sm) or "").strip()
                break
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    return ts, main_gpu, sm


def apply_env(settings=None):
    s = dict(load_settings() if settings is None else settings)

    n_ctx = int(s.get("n_ctx") or 0)
    n_batch = int(s.get("batch_size", DEFAULTS["batch_size"]) or DEFAULTS["batch_size"])
    n_threads = int(s.get("n_threads") or 0)
    max_tokens = int(s.get("max_tokens", DEFAULTS["max_tokens"]) or DEFAULTS["max_tokens"])

    if n_ctx > 0:
        os.environ["ELI_GGUF_N_CTX"] = str(n_ctx)
    else:
        os.environ.pop("ELI_GGUF_N_CTX", None)
    os.environ["ELI_GGUF_N_BATCH"] = str(n_batch)
    for _env in ("ELI_GGUF_THREADS", "ELI_N_THREADS"):
        if n_threads > 0:
            os.environ[_env] = str(n_threads)
        else:
            os.environ.pop(_env, None)
    os.environ["ELI_MAX_TOKENS"] = str(max_tokens)

    if n_ctx > 0:
        os.environ["ELI_N_CTX"] = str(n_ctx)
    else:
        os.environ.pop("ELI_N_CTX", None)
    os.environ["ELI_BATCH_SIZE"] = str(n_batch)

    os.environ["ELI_GGUF_USE_MMAP"] = "1" if bool(s.get("use_mmap", True)) else "0"
    os.environ["ELI_GGUF_USE_MLOCK"] = "1" if bool(s.get("use_mlock", False)) else "0"

    _gpu_ts, _gpu_main, _gpu_sm = _resolve_gpu_split(s)
    if _gpu_ts:
        os.environ["ELI_GGUF_TENSOR_SPLIT"] = str(_gpu_ts)
        if _gpu_main not in (None, ""):
            os.environ["ELI_GGUF_MAIN_GPU"] = str(_gpu_main)
        if _gpu_sm:
            os.environ["ELI_GGUF_SPLIT_MODE"] = str(_gpu_sm)
    else:
        for _k in ("ELI_GGUF_TENSOR_SPLIT", "ELI_GGUF_MAIN_GPU", "ELI_GGUF_SPLIT_MODE"):
            os.environ.pop(_k, None)

    if "ELI_MODEL_THINK" not in os.environ:
        os.environ["ELI_MODEL_THINK"] = "1" if bool(s.get("model_thinking", False)) else "0"

    model_path = str(
        s.get("model_path", "")
        or s.get("custom_model_path", "")
        or s.get("bundled_model_path", "")
    ).strip()
    if model_path:
        os.environ["ELI_GGUF_MODEL_PATH"] = model_path

    return s

_ROOT_KEYS = ("project_root", "root", "base_dir", "base_path")
_INSTALL_PATH_KEYS = (
    "artifacts_dir", "config_dir", "runtime_snapshot", "state", "user_profile", "world_model",
    "last_trace", "user_db", "agent_db", "memory_db", "models_dir",
)


def _eli_runtime_physical_project_root():
    """This install's project root from this file's physical location, not ELI_PROJECT_ROOT (copied
    installs inherit stale environment variables). Frozen builds use ELI_PROJECT_ROOT, which the
    bundle's runtime hook pins to the per-user root (the bundle itself is read-only)."""
    import os
    import sys
    from pathlib import Path
    if getattr(sys, "frozen", False):
        env = str(os.environ.get("ELI_PROJECT_ROOT") or "").strip()
        if env:
            return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def _eli_runtime_is_relative_to(child, parent) -> bool:
    try:
        child.resolve(strict=False).relative_to(parent.resolve(strict=False))
        return True
    except Exception:
        return False


def _eli_runtime_truthy(value) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _eli_runtime_key_is_pathlike(key: str) -> bool:
    k = str(key or "").lower()
    markers = (
        "path", "dir", "folder", "file", "root",
        "db", "database", "sqlite", "faiss", "pkl",
        "artifact", "runtime", "config", "state",
        "persona", "profile", "model", "output",
        "log", "cache", "index",
    )
    return any(m in k for m in markers)


def _eli_runtime_external_path_to_current_install(candidate, root):
    """
    Map stale absolute project paths into the current install when the suffix is
    recognisably project-local.

    Example:
      /opt/example-eli/artifacts/db/user.sqlite3
      -> <current-root>/artifacts/db/user.sqlite3
    """
    from pathlib import Path

    parts = list(candidate.parts)
    project_tops = {
        "eli", "config", "artifacts", "bin", "scripts", "tests",
        "plugins", "ops", "outputs", "packaging", "docs",
        "models", "blueprints", "reports", "test_reports",
    }

    for i in range(len(parts) - 2, -1, -1):
        if parts[i] in project_tops:
            try:
                return root / Path(*parts[i:])
            except Exception:
                return None

    return None


def _eli_runtime_sanitize_path_string(key: str, value: str):
    import os
    from pathlib import Path

    root = _eli_runtime_physical_project_root()
    key_s = str(key or "")
    key_l = key_s.lower()
    raw = str(value or "").strip()

    if not raw:
        return value

    if not _eli_runtime_key_is_pathlike(key_s):
        return value

    try:
        candidate = Path(raw).expanduser()
    except Exception:
        return ""

    if not candidate.is_absolute():
        return value

    try:
        resolved = candidate.resolve(strict=False)
    except Exception:
        resolved = candidate

    if _eli_runtime_is_relative_to(resolved, root):
        return str(resolved)

    allow_external_models = _eli_runtime_truthy(os.getenv("ELI_ALLOW_EXTERNAL_MODEL_PATHS"))
    model_key = "model" in key_l

    if model_key:
        if allow_external_models or resolved.is_file() or resolved.is_dir():
            return str(resolved)

        mapped = _eli_runtime_external_path_to_current_install(resolved, root)
        if mapped is not None and mapped.exists():
            return str(mapped.resolve(strict=False))

        return ""

    if key_l in _ROOT_KEYS:
        return str(root)

    mapped = _eli_runtime_external_path_to_current_install(resolved, root)
    if mapped is not None:
        return str(mapped.resolve(strict=False))

    return ""


def _inside_another_eli_tree(path) -> bool:
    """Whether a path is an ELI install other than this one (a folder holding the `eli` package,
    eli.core.paths._is_eli_root) or lies in one of the folders it keeps its state in
    (paths.INSTALL_STATE_FOLDERS)."""
    from eli.core.paths import INSTALL_STATE_FOLDERS, _is_eli_root
    state = {folder for _key, folder in INSTALL_STATE_FOLDERS}
    for parent in (path, *path.parents):
        if _is_eli_root(parent):
            inside = path.relative_to(parent).parts
            if not inside or inside[0] in state:
                return True
    return False


def _eli_runtime_clear_stale_env_paths():
    """
    Remove stale env path overrides: ones a copied install inherited that point into another ELI
    install. A folder outside every install (a launcher's root, a test's sandbox) is set on purpose and
    kept. External model paths remain allowed only when ELI_ALLOW_EXTERNAL_MODEL_PATHS=1.
    """
    import os
    from pathlib import Path

    root = _eli_runtime_physical_project_root()
    allow_external_models = _eli_runtime_truthy(os.getenv("ELI_ALLOW_EXTERNAL_MODEL_PATHS"))

    env_keys = (
        "ELI_PROJECT_ROOT",
        "ELI_ARTIFACTS_DIR",
        "ELI_CONFIG_DIR",
        "ELI_RUNTIME_DIR",
        "ELI_STATE_DIR",
        "ELI_USER_DB",
        "ELI_AGENT_DB",
        "ELI_MEMORY_DB",
        "ELI_VECTOR_DIR",
        "ELI_FAISS_INDEX",
        "ELI_FAISS_META",
        "ELI_GGUF_MODEL",
        "ELI_GGUF_MODEL_PATH",
        "ELI_MODEL_PATH",
        "ELI_MODEL",
        "ELI_CUSTOM_MODEL_PATH",
        "ELI_BUNDLED_MODEL_PATH",
    )

    for env_key in env_keys:
        raw = str(os.getenv(env_key) or "").strip()
        if not raw:
            continue

        try:
            candidate = Path(raw).expanduser()
        except Exception:
            os.environ.pop(env_key, None)
            continue

        if not candidate.is_absolute():
            continue

        try:
            resolved = candidate.resolve(strict=False)
        except Exception:
            resolved = candidate

        if _eli_runtime_is_relative_to(resolved, root):
            continue

        if "MODEL" in env_key and (allow_external_models or resolved.exists()):
            continue

        if "MODEL" not in env_key and not _inside_another_eli_tree(resolved):
            continue

        os.environ.pop(env_key, None)



_STALE_ENV_CHECKED = False


def _eli_portability_load_settings(*args, **kwargs):
    global _STALE_ENV_CHECKED
    if not _STALE_ENV_CHECKED:
        _STALE_ENV_CHECKED = True
        _eli_runtime_clear_stale_env_paths()
    settings = _load_settings_unsanitized(*args, **kwargs)
    explicit_settings_file = bool(
        str(os.environ.get("ELI_SETTINGS_FILE") or os.environ.get("ELI_SETTINGS_PATH") or "").strip()
    )
    if not explicit_settings_file and isinstance(settings, dict):
        for key in _INSTALL_PATH_KEYS:
            val = settings.get(key)
            if isinstance(val, str) and val.strip():
                settings[key] = _eli_runtime_sanitize_path_string(key, val)

    try:
        root = _eli_runtime_physical_project_root()
        if isinstance(settings, dict):
            for k in _ROOT_KEYS:
                if k in settings:
                    settings[k] = str(root)
    except Exception:
        log.debug("suppressed exception", exc_info=True)

    return settings

try:
    _eli_load_settings_before_final_portability_wrapper = _eli_portability_load_settings
except NameError:
    _eli_load_settings_before_final_portability_wrapper = None


def _eli_final_project_root() -> Path:
    try:
        return Path(__file__).resolve().parents[2]
    except Exception:
        return Path.cwd().resolve()


def _eli_final_clean_path_value(value):
    """A model path must lead to a model: a relative one stays under models/, a full one must exist,
    wherever the user chose it. This pass also required it inside the install folder, which wiped
    every model chosen outside it, and it ignored ELI_ALLOW_EXTERNAL_MODEL_PATHS."""
    s = str(value or "").strip()
    if not s:
        return ""
    p = Path(s).expanduser()
    if p.is_absolute():
        return s if p.exists() or _eli_runtime_truthy(os.getenv("ELI_ALLOW_EXTERNAL_MODEL_PATHS")) else ""
    norm = s.replace("\\", "/")
    return norm if norm.startswith("models/") and ".." not in Path(norm).parts else ""


def _eli_final_sanitize_loaded_settings(settings):
    if not isinstance(settings, dict):
        return settings

    explicit_settings_file = bool(
        str(os.environ.get("ELI_SETTINGS_FILE") or os.environ.get("ELI_SETTINGS_PATH") or "").strip()
    )
    if not explicit_settings_file:
        for key in (
            "model_path",
            "custom_model_path",
            "bundled_model_path",
            "gguf_model_path",
            "image_model_path",
        ):
            if key in settings:
                settings[key] = _eli_final_clean_path_value(settings.get(key))

    root = _eli_final_project_root().resolve()
    for key in ("project_root",) + _INSTALL_PATH_KEYS:
        if key not in settings:
            continue

        val = settings.get(key)
        if val in (None, ""):
            continue

        try:
            p = Path(str(val)).expanduser()
            if not p.is_absolute():
                continue
            resolved = p.resolve(strict=False)
            try:
                resolved.relative_to(root)
            except Exception:
                settings[key] = None
        except Exception:
            settings[key] = None

    return settings


def load_settings(*args, **kwargs):
    if _eli_load_settings_before_final_portability_wrapper is None:
        return _eli_final_sanitize_loaded_settings({})
    return _eli_final_sanitize_loaded_settings(
        _eli_load_settings_before_final_portability_wrapper(*args, **kwargs)
    )
