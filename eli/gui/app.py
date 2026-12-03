"""
ELI Launcher — hardware-aware model selector with auto-tuned parameters.
"""
from __future__ import annotations
import json
import multiprocessing
import sys
from pathlib import Path

from eli.core.runtime_settings import _settings_file, load_settings, save_settings


from eli.utils.log import get_logger
log = get_logger(__name__)

CFG_PATH = _settings_file()


# ── Tuning ──

def _auto_tune(model_path: Path) -> dict:
    """What this model loads with on this machine now: the plan gguf_inference.load_model uses
    (eli/core/load_plan.py), as the values the setup screen shows and saves."""
    from eli.cognition.gguf_inference import load_request
    from eli.core import load_plan
    from eli.core.hardware_profile import detect_hardware, mlock_holds
    from eli.core.mem_units import file_size_gib
    plan = load_plan.plan(load_request(model_path)) or load_plan.as_asked(load_request(model_path))
    hw = detect_hardware()
    return {
        "n_ctx":        plan.n_ctx,
        "n_gpu_layers": plan.n_gpu_layers,
        "n_threads":    plan.n_threads,
        "batch_size":   plan.n_batch,
        "max_tokens":   -1,      # a ceiling only: each reply is sized from the window
        "temperature":  0.7,
        "use_mmap":     True,
        "use_mlock":    mlock_holds(file_size_gib(model_path), float(hw.available_ram_gb)),
        "cache_type_k": plan.cache_type_k,
        "cache_type_v": plan.cache_type_v,
    }


# ── UI helpers ──

def _print_header():
    print("\n╔══════════════════════════════════════════════════════╗")
    print("║           ELI  ·  Model & Runtime Setup              ║")
    print("╚══════════════════════════════════════════════════════╝")


def _pick_model(models: list[Path]) -> Path:
    print("\n  Available Models")
    print("  " + "─" * 54)
    from eli.core.mem_units import bytes_to_gib
    for i, m in enumerate(models):
        print(f"  [{i+1}]  {m.name}")
        print(f"        {bytes_to_gib(m.stat().st_size):.2f} GB")
    print("  " + "─" * 54)
    while True:
        try:
            raw = input("\n  Pick model number: ").strip()
            idx = int(raw) - 1
            if 0 <= idx < len(models):
                return models[idx]
        except (ValueError, KeyboardInterrupt):
            print("\nAborted.")
            sys.exit(0)
        print(f"  Please enter 1–{len(models)}")


def _confirm_params(model_path: Path, params: dict) -> dict:
    """Show auto-tuned params, let user edit any."""
    from eli.core.hardware_profile import detect_hardware
    from eli.core.mem_units import bytes_to_gib
    hw = detect_hardware()
    gb = bytes_to_gib(model_path.stat().st_size)
    print(f"\n  Selected:  {model_path.name}")
    print(f"\n  Hardware:  {hw.gpu_name or 'CPU'}  ·  "
          f"VRAM {hw.free_vram_mb} MB free  ·  RAM {hw.ram_gb:.1f} GB  ·  "
          f"{hw.cpu_cores or hw.cpu_threads} cores")

    PARAM_KEYS = [
        ("n_ctx",        "Context window (tokens)"),
        ("n_gpu_layers", "GPU-layer load parameter (-1 = every layer)"),
        ("n_threads",    "CPU threads"),
        ("batch_size",   "Batch size"),
        ("max_tokens",   "Max tokens per response"),
        ("temperature",  "Temperature  (0=precise 2=creative)"),
    ]

    while True:
        print(f"\n  Parameters  (auto-tuned · {gb:.2f} GB)")
        print("  " + "─" * 54)
        for i, (k, desc) in enumerate(PARAM_KEYS):
            print(f"  [{i+1}]  {k:<16}  {str(params[k]):<10}  {desc}")
        print("  " + "─" * 54)
        raw = input("\n  Enter to confirm  or  param number to edit: ").strip()
        if raw == "":
            break
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(PARAM_KEYS):
                key, desc = PARAM_KEYS[idx]
                new_val = input(f"  New value for {key} [{params[key]}]: ").strip()
                if new_val:
                    params[key] = type(params[key])(new_val)
        except (ValueError, KeyboardInterrupt):
            log.debug("suppressed exception", exc_info=True)

    print("  ✓  Parameters confirmed.\n")
    return params


# ── Config I/O ──

def _load_config() -> dict:
    try:
        return load_settings()
    except Exception:
        if CFG_PATH.exists():
            try:
                return json.loads(CFG_PATH.read_text())
            except Exception:
                log.debug("suppressed exception", exc_info=True)
        return {}


def _save_config(changes: dict):
    """Save only the keys this launch chose (no legacy names). The whole _load_config() view handed
    back wrote every default and every one-session environment override (ELI_N_CTX,
    ELI_MODEL_PATH...) into the file as if they had been chosen."""
    changes = dict(changes)
    for legacy_key in ("gpu_layers", "cpu_threads", "n_batch", "context_size"):
        changes.pop(legacy_key, None)
    save_settings(changes)


# ── Main ──

def pin_this_install() -> None:
    """Pin THIS install's root for the console scripts (`eli`, `eli-v3`, `eli-cli` through
    eli/__main__.console_main, `eli-gui` here). They are not started by a launcher that exports
    ELI_PROJECT_ROOT, so without this the runtime paths resolve via _find_project_root() and can leak
    into ANOTHER ELI checkout on the same machine. Derive the root from the venv running us
    (…/<root>/.venv/bin/python → <root>) and pin it."""
    try:
        import os as _os, sys as _sys
        from pathlib import Path as _P
        # NOT .resolve(): the venv's bin/python is a symlink to the system python.
        _root = _P(_sys.executable).parents[2]  # bin/python → .venv → root
        if (_root / "eli" / "gui").is_dir() and _os.environ.get("ELI_PROJECT_ROOT", "") != str(_root):
            # The venv launched owns the root: overwrite any stale ELI_PROJECT_ROOT from the shell.
            _os.environ["ELI_PROJECT_ROOT"] = str(_root)
            _os.environ["ELI_DATA_DIR"] = str(_root / "artifacts")
            _os.environ["ELI_CONFIG_DIR"] = str(_root / "config")
            _os.environ["ELI_MODELS_DIR"] = str(_root / "models")
    except Exception:
        log.debug("suppressed exception", exc_info=True)


def main():
    # An extension that drops references to None cannot abort the window (eli/core/singleton_refs.py).
    try:
        from eli.core.singleton_refs import pin_singletons
        pin_singletons()
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    pin_this_install()
    # Native faults: every thread's stack goes to logs/eli-crash.log and the next start says so (eli/utils/log.py); once the folders are pinned.
    try:
        from eli.utils.log import keep_crash_record
        keep_crash_record()
    except Exception:
        log.debug("crash record not kept", exc_info=True)
    # ── Commercial license gate (retail / ELI_REQUIRE_LICENSE builds) ──
    try:
        from eli.licensing.launch_gate import ensure_license_or_exit
        ensure_license_or_exit(allow_gui_prompt=True)
    except Exception as exc:
        from eli.licensing.activation import LicenseRequiredError
        if isinstance(exc, LicenseRequiredError):
            print(exc, file=sys.stderr)
            sys.exit(1)
        raise

    # ELI's console in a file of its own (eli/utils/log.py), once this install's folders are pinned (the console scripts enter here).
    try:
        from eli.utils.log import keep_console_log
        keep_console_log()
    except Exception:
        log.debug("console log not kept", exc_info=True)

    # ── First-run/boot DB + machine-inventory bootstrap (the console scripts bypass eli.__main__); idempotent, never fatal ──
    try:
        from eli.core.init_data import bootstrap_once
        bootstrap_once()
    except Exception:
        import logging
        logging.getLogger("eli.boot").debug("GUI boot bootstrap skipped", exc_info=True)

    # A database folder this user cannot write (a sudo install) is said plainly, not as a raw sqlite3 traceback.
    try:
        from eli.core.init_data import store_blocker
        _blocker = store_blocker()
    except Exception:
        _blocker = None
    if _blocker:
        print(f"\n{_blocker}\n", file=sys.stderr)
        try:  # windowed launches (AppImage, desktop icon) have no visible stderr
            from PySide6.QtWidgets import QApplication, QMessageBox
            _app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "ELI — cannot write to its data folder", _blocker)
        except Exception:
            log.debug("could not show data-folder blocker dialog", exc_info=True)
        return 1

    # ── A bundle in place of ELI v3's window: with separate ELI applications installed, ask which to open unless remembered ──
    try:
        from eli.bundles.chooser import target_at_startup

        _bundle = target_at_startup(sys.argv[1:])
    except SystemExit:
        raise
    except Exception:
        log.warning("bundle chooser unavailable; opening ELI v3", exc_info=True)
        _bundle = None
    if _bundle:
        from eli.bundles import launch as _launch_bundle

        return _launch_bundle(_bundle, [])

    # ── Load config first: it decides whether setup UI is needed ──
    cfg         = _load_config()
    saved_model = cfg.get("model_path") or cfg.get("bundled_model_path") or ""
    first_run   = not cfg.get("first_run_complete", False)

    # Activate GPU pack before any code imports bundled llama_cpp (AppImage/portable).
    try:
        from eli.core.gpu_pack_runtime import try_activate_gpu_pack
        try_activate_gpu_pack(verify=True)
    except Exception:
        log.debug("GPU pack early activation skipped", exc_info=True)

    # The GUI startup picker owns model selection, hardware tuning and load: no terminal pre-load.
    if cfg.get("show_startup_model_picker", True) and "--setup" not in sys.argv:
        import eli.gui.main_window as _gui_mod
        _gui_mod.main()
        return

    saved_path  = Path(saved_model) if saved_model else None
    force_setup = "--setup" in sys.argv
    silent      = (not first_run) and (not force_setup) and (saved_path is not None) and saved_path.exists()

    # The chat models in every model folder (eli/core/model_folders), as the window offers them.
    from eli.core.model_folders import chat_models, model_folders
    models = list(chat_models().values())
    if not models:
        print("❌  No GGUF models found in " + ", ".join(str(folder) for folder in model_folders()))
        sys.exit(1)

    # Silent (returning) launch: the persisted config is the source of truth.
    if silent:
        model_path = saved_path
        params = _auto_tune(model_path)
        for key in ("n_ctx", "n_gpu_layers", "n_threads", "batch_size",
                    "max_tokens", "temperature", "use_mmap", "use_mlock",
                    "cache_type_k", "cache_type_v"):
            if key in cfg:
                params[key] = cfg[key]
        if "n_batch" in cfg and "batch_size" not in cfg:
            params["batch_size"] = cfg["n_batch"]
        # No interactive prompts — just print a one-liner and continue
        print(f"⏳  ELI  ·  {model_path.name}  "
              f"(ctx={params['n_ctx']} gpu={params['n_gpu_layers']} "
              f"threads={params['n_threads']} batch={params['batch_size']})")
        print(f"    Settings: GUI ⚙ Settings → Runtime  |  "
              f"New model: run with --setup")
    else:
        # ── First run, or saved model file missing: show interactive setup ──
        _print_header()
        model_path = _pick_model(models)
        params     = _auto_tune(model_path)
        params     = _confirm_params(model_path, params)

    # Persist what the setup chose; a returning launch chose nothing, and the file keeps what it had.
    if not silent:
        chosen = dict(params)
        chosen["model_path"]          = str(model_path)
        chosen["bundled_model_path"]  = str(model_path)
        chosen["custom_model_path"]   = str(model_path)
        chosen["gguf_model_path"]     = str(model_path)
        chosen["first_run_complete"]  = True
        cfg.update(chosen)
        _save_config(chosen)

    # The same load the window and the server make: the plan for this machine now, the saved
    # values as the request (gguf_inference.load_model writes what loaded to runtime_snapshot.json).
    from eli.cognition import gguf_inference as _gi
    from eli.core.runtime_settings import DEFAULTS as _setting_defaults
    print(f"⏳  Loading {model_path.name} ...")
    request = _gi.load_request(
        model_path,
        n_ctx=int(params.get("n_ctx") or 0),
        n_gpu_layers=int(params["n_gpu_layers"]) if params.get("n_gpu_layers") is not None else None,
        n_batch=int(params.get("batch_size") or _setting_defaults["batch_size"]),
        n_threads=int(params.get("n_threads") or 0),
        cache_type_k=str(params.get("cache_type_k") or ""),
        cache_type_v=str(params.get("cache_type_v") or ""),
        use_mmap=bool(params.get("use_mmap", True)),
        use_mlock=bool(params.get("use_mlock", False)),
    )
    _gi.load_model(force_reload=True, request=request)
    _report = _gi.get_effective_runtime_report()
    print(f"✅  {model_path.name} loaded: {(_report.get('load_plan') or {}).get('text', '')}\n")

    # Pre-warm the embedder in the background, so the first request does not pay its cold load.
    def _prewarm_embed():
        try:
            from eli.memory.vector_store import get_vector_store as _gvs
            _vs = _gvs()
            if _vs is not None:
                _emb = _vs._get_embedder()
                if _emb is not None:
                    _emb._get_llm()   # triggers lazy load
                    print("✅ nomic-embed model pre-warmed (background)")
        except Exception as _pe:
            print(f"⚠️  embed pre-warm: {_pe}")

    import threading as _thr
    _thr.Thread(target=_prewarm_embed, daemon=True, name="embed-prewarm").start()

    import eli.gui.main_window as _gui_mod

    # User-info startup refresh and its background updater. Not in a test run (ELI_TEST_MODE).
    from eli.core.paths import test_mode as _test_mode
    if not _test_mode():
        try:
            from eli.cognition.user_info_builder import (
                ensure_user_info_background_updater,
                register_user_info_exit_flush,
            )
            register_user_info_exit_flush()
            ensure_user_info_background_updater(1800)
        except Exception as _ui_e:
            log.debug(f"[GUI] user-info background updater not started: {_ui_e}")

    _gui_mod.main()


if __name__ == "__main__":
    main()
