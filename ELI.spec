# -*- mode: python ; coding: utf-8 -*-
"""
ELI v3 — PyInstaller build specification (Windows / macOS / Linux).

Build:  pyinstaller --noconfirm ELI.spec
Output: dist/ELI/            (onedir bundle; dist/ELI.app on macOS)

Design notes
------------
* One-dir build. The full dependency stack is multi-GB; a one-file build
  would re-extract it on every launch.
* Version, metadata and the Windows version resource are all derived from
  pyproject.toml — nothing is hardcoded here.
* Data files are taken from `git ls-files` ONLY. The working tree contains
  user-personal files (config/settings.json, config/api_token, certs) and
  ~100 GB of local models that must never ship; the git index is the
  authoritative "safe to redistribute" manifest.
* The eli/ source tree ships as data as well as compiled modules: ELI
  self-inspects its own code (code examiner, truth report, plugin discovery,
  self-upgrade) and resolves its project root by locating that tree.
* GGUF models and diffusion weights are runtime downloads — never bundled
  (size). The Kokoro voice's files
  are bundled (tts_kokoro/, fetched pinned by CI before the build).
* Mutable-state routing for frozen installs lives in
  packaging/pyinstaller/rthook_eli_frozen_paths.py.
"""

import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

ROOT = Path(SPECPATH).resolve()  # noqa: F821 — SPECPATH is provided by PyInstaller
sys.path.insert(0, str(ROOT))

APP_NAME = "ELI"


def _fail(msg: str) -> None:
    raise SystemExit(f"\n[ELI.spec] BUILD FAILED: {msg}\n")


# ── Version — single source of truth is pyproject.toml ──────────────────────
sys.path.insert(0, str(ROOT / "packaging" / "pyinstaller"))
import gen_version_info  # noqa: E402

APP_VERSION = gen_version_info.project_version(ROOT)
print(f"[ELI.spec] building {APP_NAME} {APP_VERSION}")

# ── Sanity checks (fail early, fail loud) ────────────────────────────────────
if not (ROOT / "eli" / "gui" / "app.py").is_file():
    _fail(f"eli package not found under {ROOT} — run PyInstaller from the repo root.")

# No package under the GPL, checked before anything is collected. ELI v3 is sold under its own
# licence and passes none on, and PyInstaller collects whatever the environment holds that is
# imported. PyAutoGUI declares three (MouseInfo, PyMsgBox, python3-xlib) that ELI runs without: the
# release workflow takes them out with `python packaging/gpl_sources.py --leave-out` after its last
# install, and their modules are excluded below too. Any GPL package still installed (the build's
# own tools aside) stops the build, as does a stand-in whose files are not its own: python3-xlib
# overwrites python-xlib's Xlib package, which is what PyAutoGUI's X11 backend has to find in the
# frozen app.
import importlib.util as _ilu  # noqa: E402

_gs_spec = _ilu.spec_from_file_location("eli_gpl_sources", ROOT / "packaging" / "gpl_sources.py")
gpl_sources = _ilu.module_from_spec(_gs_spec)
_gs_spec.loader.exec_module(gpl_sources)
_gpl = gpl_sources.gpl_distributions()
if _gpl:
    _fail("packages under the GPL are installed in the build environment, and ELI v3 passes on none: "
          + ", ".join(f"{p['name']} {p['version']} ({p['licence']})" for p in _gpl)
          + ". Run `python packaging/gpl_sources.py --leave-out` for the ones packaging/gpl_sources.py "
          "LEFT_OUT names; any other has to be replaced or taken out of ELI's requirements first.")
_stand_in_problems = gpl_sources.stand_in_problems()
if _stand_in_problems:
    _fail("; ".join(_stand_in_problems))
# Nor anything else a closed, paid product may not pass on: a package under another strong copyleft or a
# non-commercial licence, one carrying a native library under the GPL whatever its own metadata says
# (PyAV's x264 and x265, OpenCV's on macOS), or one whose licence nothing says until it is found by hand
# (KNOWN_LICENCES in packaging/gpl_sources.py).
_breach = gpl_sources.breach_distributions()
if _breach:
    _fail("packages a closed, paid product may not pass on are installed in the build environment: "
          + "; ".join(f"{p['name']} {p['version']} ({p['class']}: {p['licence']})" for p in _breach))
# Files of a package ELI keeps that no release carries (openWakeWord's non-commercial wake-word models,
# SpeechRecognition's GPL FLAC programs), which the same --leave-out step deletes.
_left_out_files = gpl_sources.left_out_files()
if _left_out_files:
    _fail("files no release carries are installed: " + "; ".join(
        f"{d.metadata['Name']}: {', '.join(f)}" for d, f in _left_out_files)
        + ". Run `python packaging/gpl_sources.py --leave-out`.")

ICON_ICO = ROOT / "packaging" / "desktop" / "Eli_Icon.ico"
ICON_ICNS = ROOT / "packaging" / "desktop" / "Eli_Icon.icns"
for icon in (ICON_ICO, ICON_ICNS):
    if not icon.is_file():
        _fail(f"application icon missing: {icon}")

ENTRY = ROOT / "packaging" / "pyinstaller" / "eli_entry.py"
RTHOOK = ROOT / "packaging" / "pyinstaller" / "rthook_eli_frozen_paths.py"
for req in (ENTRY, RTHOOK):
    if not req.is_file():
        _fail(f"required build file missing: {req}")


# macOS refuses a protected resource (and ends the app at a Bluetooth scan) when Info.plist gives no reason
# for it: the build stops, before anything is collected, when the code reaches one that
# packaging/pyinstaller/macos_info_plist.py does not describe.
import macos_info_plist  # noqa: E402 — packaging/pyinstaller is on sys.path (above)

if sys.platform == "darwin":
    _undescribed = macos_info_plist.missing_usage_keys(ROOT)
    if _undescribed:
        _fail("the code reaches resources macOS protects with no reason in the app's Info.plist "
              "(packaging/pyinstaller/macos_info_plist.py USAGE): "
              + "; ".join(f"{key} ({where[0]})" for key, where in sorted(_undescribed.items())))


# ── Data files — git index is the redistribution manifest ───────────────────
def _tracked(prefix: str) -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z", "--", prefix],
            capture_output=True, text=True, check=True, cwd=ROOT,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        _fail(
            "data-file manifest requires `git ls-files` (the working tree holds "
            f"personal files that must not ship). git failed: {exc}"
        )
    return [ROOT / rel for rel in out.split("\0") if rel]


DATA_PREFIXES = [
    "eli",                # source tree — self-inspection + project-root detection
    "api",                # REST server + web chat UI (api.server)
    "config",             # tracked seeds only: settings.example.json, templates/, gpu_profiles.json
    "blueprints",         # capability/actions reference read at runtime
    "docs",               # user docs surfaced from the GUI
    "packaging/desktop",  # app icons (eli/gui/branding.py)
    "pyproject.toml",     # runtime version detection (_eli_app_version)
    "LICENSE",
    "COMMERCIAL_EULA.md",  # the agreement LICENSE points to; printed by --license
    "NOTICE",
    "THIRD_PARTY_NOTICES.md",
    "README.md",
    "models/README.txt",
    "models/MODEL_LICENSES.md",
]

datas: list[tuple[str, str]] = []
for prefix in DATA_PREFIXES:
    files = [f for f in _tracked(prefix) if f.is_file() and f.suffix != ".pyc"
             and not f.is_relative_to(ROOT / "blueprints" / "records")]   # the project's history, not a guide
    if not files:
        _fail(f"no git-tracked files found for required data prefix: {prefix!r}")
    for f in files:
        datas.append((str(f), str(f.parent.relative_to(ROOT)) or "."))

# Generated (untracked) manifests ELI's introspection reads at runtime. Fresh
# checkouts create them with `python tools/bootstrap_claims_artifacts.py`
# (release.yml does this before building); absent files only degrade
# introspection detail, so warn instead of failing.
for name in ("capability_manifest.json", "capability_inventory.generated.json"):
    gen = ROOT / name
    if gen.is_file():
        datas.append((str(gen), "."))
    else:
        print(f"[ELI.spec] WARNING: {name} missing — run tools/bootstrap_claims_artifacts.py to bundle it")

# Which source this bundle was built from. The runtime hook copies eli/ into the user's data folder
# once per bundle; keyed on the version alone, a second build under the same number (a dry run, a
# release rebuilt under its tag) found the first one's copy and ran its code.
def _build_stamp() -> str:
    def _git(*args: str) -> str:
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT).stdout
        except OSError:
            return ""
    stamp = _git("rev-parse", "HEAD").strip() or "unknown"
    changed = _git("diff", "HEAD")
    if changed:
        import hashlib
        stamp += "-" + hashlib.sha1(changed.encode("utf-8", "replace")).hexdigest()[:12]
    return stamp


import tempfile as _tempfile
_stamp_file = Path(_tempfile.mkdtemp(prefix="eli_stamp_")) / "build_stamp.txt"
_stamp_file.write_text(_build_stamp() + "\n", encoding="utf-8")
datas.append((str(_stamp_file), "."))

# The Kokoro voice (ELI's speech out) ships in the bundle, so a packaged ELI speaks without going
# online. Its files are NOT in git (the model is 325 MB); CI fetches them, pinned and checksum-checked,
# with ELI's own fetcher into tts_kokoro/ before building (`python -m eli.runtime.voice_assets
# --kokoro-to tts_kokoro`), and the app reads them there in place (eli/runtime/voice_assets.py).
# ELI_REQUIRE_VOICES=1 (set in CI) makes a build without them a hard failure.
_voice_dir = ROOT / "tts_kokoro"
_voice_files = sorted(p for p in _voice_dir.rglob("*") if p.is_file()) if _voice_dir.is_dir() else []
if not (_voice_dir / "model.onnx").is_file() or not (_voice_dir / "voices").is_dir():
    if os.environ.get("ELI_REQUIRE_VOICES") == "1":
        _fail("ELI_REQUIRE_VOICES=1 but tts_kokoro/ lacks the Kokoro model or its voices — "
              "run: python -m eli.runtime.voice_assets --kokoro-to tts_kokoro")
    print("[ELI.spec] WARNING: no Kokoro files in tts_kokoro/ — the bundle will fetch them on first use")
for f in _voice_files:
    datas.append((str(f), str(Path("tts_kokoro") / f.parent.relative_to(_voice_dir))))

# Text embedder (nomic-embed, ~84 MB) — REQUIRED for memory / RAG / knowledge-graph
# recall. Not in git (a GGUF weight); CI downloads it to models/embeddings/ before
# building. Bundling it means the packaged app has working semantic memory offline
# instead of degrading to keyword-only ("Embed model not found"). vector_store
# searches the frozen-bundle location when the writable data-dir copy is absent.
_embed_file = ROOT / "models" / "embeddings" / "nomic-embed-text-v1.5.Q4_K_M.gguf"
if _embed_file.is_file():
    datas.append((str(_embed_file), "models/embeddings"))
elif os.environ.get("ELI_REQUIRE_EMBEDDER") == "1":
    _fail("ELI_REQUIRE_EMBEDDER=1 but models/embeddings/nomic-embed-text-v1.5.Q4_K_M.gguf "
          "is missing — run: python -m eli.core.model_download --aux")
else:
    print("[ELI.spec] WARNING: no embedder in models/embeddings — packaged memory "
          "will fall back to keyword recall until the model is downloaded at runtime")

# GPU acceleration packs (CUDA/Vulkan llama-cpp wheels) — bundled for offline-first
# install on frozen builds. CI downloads these into gpu-packs/ before PyInstaller.
_gpu_pack_dir = ROOT / "gpu-packs"
_gpu_pack_files = sorted(_gpu_pack_dir.glob("*.whl")) if _gpu_pack_dir.is_dir() else []
if _gpu_pack_files:
    for f in _gpu_pack_files:
        datas.append((str(f), "gpu-packs"))
    print(f"[ELI.spec] bundling {len(_gpu_pack_files)} GPU pack wheel(s)")
elif os.environ.get("ELI_REQUIRE_GPU_PACKS") == "1":
    _fail("ELI_REQUIRE_GPU_PACKS=1 but gpu-packs/*.whl missing — "
          "run: gh release download gpu-packs --pattern '*.whl' --dir gpu-packs")
else:
    print("[ELI.spec] WARNING: no gpu-packs/*.whl — AppImage will download GPU pack at first launch")


# ── Hidden imports ───────────────────────────────────────────────────────────
def _optional_collect(package: str, *, data: bool = False, libs: bool = False):
    """Collect an optional dependency if installed; report and skip otherwise."""
    try:
        __import__(package)
    except Exception:
        print(f"[ELI.spec] optional dependency not installed — skipped: {package}")
        return []
    if libs:
        return collect_dynamic_libs(package)
    if data:
        return collect_data_files(package)
    return collect_submodules(package)


hiddenimports = []
# ELI loads its own modules dynamically everywhere (plugin loader via
# pkgutil.iter_modules, kernel pipeline, executor via importlib) — collect all.
hiddenimports += collect_submodules("eli")
hiddenimports += collect_submodules("api")
# numpy 2.x: the standard hook missed numpy._core._exceptions on Linux and
# the frozen app died importing numpy — collect the whole package explicitly.
hiddenimports += collect_submodules("numpy")
# The whole standard library: scripts ELI writes and the tests it runs on them go through this app's own Python,
# which had only what ELI's code imports. Less the parts left out below, and the ones only Python's own developers use.
for _top in sorted(m for m in sys.stdlib_module_names if m[0] != "_"):
    if _top in ("tkinter", "turtle", "turtledemo", "idlelib", "lib2to3", "ensurepip", "test", "antigravity", "this", "readline", "pydoc_data"):
        continue
    _at = _ilu.find_spec(_top)
    if _at is not None:
        hiddenimports += collect_submodules(_top) if _at.submodule_search_locations else [_top]
# Dynamic-dispatch third-party packages PyInstaller cannot trace statically.
for pkg in ("pyttsx3", "plyer.platforms", "uvicorn"):
    hiddenimports += _optional_collect(pkg)
# Scientific / simulation + 3D-mesh stack: meshio loads a submodule per file
# format at runtime and matplotlib/plotly/pandas pull dynamic backends, so the
# standard hooks miss pieces and the frozen app's mesh analysis / plotting /
# simulations would fail. Collect them whole so 2D/3D/(time-evolving) 4D plots,
# graphs and mesh inspection work in the packaged build, not just from source.
for pkg in ("meshio", "matplotlib", "mpl_toolkits", "pandas", "plotly", "scipy"):
    hiddenimports += _optional_collect(pkg)
# `transformers` uses a LAZY module system: submodules are declared in `_import_structure` and imported
# on attribute access, which PyInstaller cannot trace (image generation's pipelines reach for it that
# way). soundfile and num2words are read the same way by ELI's audio and the Kokoro voice's numbers.
# Coqui XTTS-v2 (coqui-tts), which these lines once collected, is no engine of v3: its model is
# non-commercial.
_NEURAL_PKGS = ("transformers", "num2words", "soundfile")
for pkg in _NEURAL_PKGS:
    hiddenimports += _optional_collect(pkg)
# The Kokoro voice (eli/perception/tts_kokoro.py) imports these lazily, on the first reply spoken.
for pkg in ("misaki", "spacy", "thinc", "srsly", "cymem", "preshed", "murmurhash", "blis",
            "spacy_legacy", "spacy_loggers", "pycrfsuite", "num2words", "onnxruntime",
            "langdetect", "jieba", "pypinyin", "cn2an", "proces", "ordered_set"):
    hiddenimports += _optional_collect(pkg)
if sys.platform == "win32":
    hiddenimports += ["pyttsx3.drivers.sapi5", "comtypes.stream"]
elif sys.platform == "darwin":
    hiddenimports += ["pyttsx3.drivers.nsss"]
else:
    hiddenimports += ["pyttsx3.drivers.espeak"]
hiddenimports = [h for h in hiddenimports if h]

# `backports` is a NAMESPACE package PyInstaller cannot trace: jaraco.context
# (pulled in via the setuptools/pkg_resources chain) does
# `from backports import tarfile` on Python < 3.12, and the v2.1.0 AppImage
# shipped without it and crashed at boot (ModuleNotFoundError: backports).
# requirements-build.txt guarantees it is installed in the build venv.
for mod in ("backports", "backports.tarfile"):
    try:
        __import__(mod)
        hiddenimports.append(mod)
    except ImportError:
        if sys.version_info < (3, 12):
            _fail(f"{mod} not installed in the build venv — install requirements-build.txt")

# Native/data payloads of optional runtime deps (each has a hook in
# pyinstaller-hooks-contrib; these are belt-and-braces for hook gaps).
binaries = []
binaries += _optional_collect("llama_cpp", libs=True)

# Windows: ship the MSVC runtime app-locally. CI runners have the VC++
# redistributable installed globally, so the selftest passes there — but a
# clean end-user machine without it cannot load llama.dll/onnxruntime
# ("Could not find module ... or one of its dependencies"). App-local CRT
# deployment is Microsoft-sanctioned; the installer additionally runs
# vc_redist.x64.exe for the UCRT on older Windows 10.
if sys.platform == "win32":
    _sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    for _dll in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll",
                 "msvcp140_1.dll", "msvcp140_2.dll", "concrt140.dll", "vcomp140.dll"):
        _p = _sys32 / _dll
        if _p.is_file():
            binaries.append((str(_p), "."))
        else:
            print(f"[ELI.spec] WARNING: {_dll} not found in System32 — relying on vc_redist at install time")

# Linux: Qt 6.5+ loads its xcb platform plugin (libqxcb.so), which links a whole
# family of xcb-util helper libraries at RUNTIME. None are link-time deps of the
# Python executable, and PyInstaller's PySide6 hook does NOT resolve the plugin's
# own NEEDED libs — so on a lean end-user distro (minimal Arch, Debian netinst,
# a bare desktop) that lacks them the GUI dies at startup. Qt's error message is
# misleading — it always says "libxcb-cursor0 is needed" no matter which member
# is actually missing (verified on Arch: the real culprit was libxcb-icccm.so.4).
#
# Force-bundle the full xcb-util family, placed in the Qt lib dir the plugin
# actually searches — PySide6/Qt/lib (its RUNPATH resolves them as
# plugins/platforms/../../lib/<lib>). v2.1.20 shipped only libxcb-cursor and put
# it in the bundle ROOT, which the plugin never searches, so it still failed.
# The base libxcb / libX11-xcb libs are intentionally NOT bundled — they are
# standard on every X system and mixing them with the host's risks conflicts.
if sys.platform.startswith("linux"):
    _qt_lib_dest = os.path.join("PySide6", "Qt", "lib")
    # Which ones: what the plugin itself links, read from it. A hand-written list of six missed
    # libxcb-shape (PySide6 6.11's libQt6XcbQpa needs it), so the GUI could not start on an X11 desktop
    # without it, and the xcb selftest failed the first time it really started Qt.
    import PySide6 as _pyside
    from PyInstaller.depend.bindepend import get_imports as _needed_libs
    _qt_dir = Path(_pyside.__file__).parent / "Qt"
    _xcb_needed: dict = {}
    for _so in (_qt_dir / "lib" / "libQt6XcbQpa.so.6", _qt_dir / "plugins" / "platforms" / "libqxcb.so"):
        if _so.is_file():
            for _name, _path in _needed_libs(str(_so)):
                if re.match(r"lib(?:xcb-|xkbcommon)", _name):
                    _xcb_needed.setdefault(_name, _path)
    _missing = sorted(n for n, p in _xcb_needed.items() if not p)
    if _missing:
        _fail("Qt's xcb plugin links " + ", ".join(_missing) + ", not installed on this build host; install "
              "them (Debian/Ubuntu: the matching libxcb-* / libxkbcommon packages) or the app will not start on "
              "an X11 desktop that lacks them")
    for _name, _path in sorted(_xcb_needed.items()):
        binaries.append((str(_path), _qt_lib_dest))
        print(f"[ELI.spec] bundling Qt xcb dependency: {_path} -> {_qt_lib_dest}")

# faster-whisper imports PyAV at the top of its audio module, and no build carries PyAV (its FFmpeg holds
# x264, under the GPL: packaging/gpl_sources.py, LEFT_OUT); imported the way ELI imports it, with a
# placeholder for PyAV, the probe below finds it and its data (Silero's VAD model) is collected.
try:
    from eli.perception.local_whisper_stt import faster_whisper as _faster_whisper  # noqa: E402
    _faster_whisper()
except Exception as _e:
    print(f"[ELI.spec] faster-whisper did not import ({_e}); speech input's data may be skipped")
for pkg in ("llama_cpp", "faster_whisper"):
    datas += _optional_collect(pkg, data=True)
# openWakeWord: none of its package's model files (CC BY-NC-SA 4.0, non-commercial, by its own note).
# ELI runs its own two feature models, which the eli/ tree above carries (eli/perception/wake_features/,
# built by packaging/wake_features.py).
# The Kokoro voice's text side: misaki reads its dictionaries (misaki/data/*.json) as package data,
# spaCy and thinc register their parts through entry points read from the dist-info metadata, and
# load the tagger's components by name, so all of it is collected whole.
for pkg in ("misaki", "spacy", "thinc", "num2words", "langdetect", "jieba", "pypinyin", "cn2an", "proces"):
    datas += _optional_collect(pkg, data=True)
for _m in ("spacy", "spacy-legacy", "spacy-loggers", "thinc", "misaki", "confection", "catalogue", "weasel"):
    try:
        datas += copy_metadata(_m)
    except Exception as _e:
        print(f"[ELI.spec] no metadata for {_m}: {_e}")
for pkg in _NEURAL_PKGS:
    datas += _optional_collect(pkg, data=True)
# dist-info metadata for anything queried via importlib.metadata at import (transformers asks for
# torchcodec's version, and reads a missing one as a failed import of what it was loading). It and
# diffusers check the version of every package on their own lists that is there.
_asked_for = {"torchcodec", "torch", "torchaudio", "transformers", "diffusers", "numpy"}
for _pkg in ("transformers", "diffusers"):
    try:
        _asked_for |= set(importlib.import_module(f"{_pkg}.dependency_versions_table").deps)
    except Exception as _e:
        print(f"[ELI.spec] {_pkg}'s list of what it checks was not read: {_e}")
for _m in sorted(_asked_for - {"python"}):
    try:
        datas += copy_metadata(_m)
    except Exception as _e:
        print(f"[ELI.spec] no metadata for {_m} (optional): {_e}")

excludes = [
    # PyQt is GPL: a PyQt installed on the build machine must never reach the bundle.
    "PyQt5", "PyQt6", "PySide2",
    "tkinter", "IPython", "jupyter", "pytest",
    # Python's readline module links GNU Readline (GPL-3.0) on a Linux build machine, and PyInstaller
    # took it (and libreadline) along with the standard library modules that import it when they can
    # (cmd, pdb, code); ELI never edits lines at a terminal prompt, and those modules run without it.
    "readline",
    # GNU dbm is under the GPL and Berkeley DB under its maker's terms; dbm.sqlite3 and dbm.dumb need neither.
    "_gdbm", "dbm.gnu", "_dbm", "dbm.ndbm",
]

if sys.platform == "darwin":
    # yara-python's wheel brings its own libcrypto.3.dylib. In the .app a dylib is found by its install
    # name, so Python's _ssl (through OpenCV's bundled libssl) bound to yara's older libcrypto and
    # the app stopped at launch ("Symbol not found: _CRYPTO_calloc"). The macOS app ships without
    # YARA, and its security scan says "yara-python is not installed".
    excludes.append("yara")
    # OpenCV's macOS wheels link an FFmpeg with x264 and x265 (GPL) into cv2; pyproject.toml leaves it out
    # on a Mac, and the macOS app never carries it even where a build machine has it.
    excludes.append("cv2")

# PyAutoGUI's GPL dependencies, which the check above found uninstalled: not collected even so
excludes += gpl_sources.left_out_modules()

# The LGPL packages stay files a user can replace with a changed version (LGPL-2.1 section 6, LGPL-3.0
# section 4): their modules go beside the program as plain .py files, not into its archive.
_lgpl_modules = gpl_sources.lgpl_modules()

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT), str(ROOT / "packaging" / "pyinstaller")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + ["eli_gpu_pack"],
    hookspath=[],
    runtime_hooks=[str(RTHOOK)],
    excludes=excludes,
    noarchive=False,
    # llama_cpp must live as REAL FILES on disk (not in the frozen archive):
    # the NVIDIA GPU pack shadows it via sys.path priority (see
    # rthook_eli_frozen_paths.py / eli_gpu_pack.py), which only works with
    # normal path-based imports.
    module_collection_mode={"llama_cpp": "py", **{_m: "py" for _m in _lgpl_modules}},
)
_archived = sorted({_n.split(".")[0] for _n, _s, _t in a.pure if _n.split(".")[0] in _lgpl_modules})
if _archived:
    _fail("LGPL packages compiled into the program's archive, where a user cannot replace them: "
          + ", ".join(f"{_m} ({_lgpl_modules[_m]})" for _m in _archived))

# ── Each model the bundle carries, with its licence beside it ───────────────────
# Every model or weight file in the bundle (the voice's, the embedder, the wake word's feature models,
# the VAD inside faster-whisper, CMU's model inside SpeechRecognition) has an entry in
# eli/runtime/model_licences.py under a licence a closed, paid product may pass on, and its licence
# text sits in its folder or one above it (tts_kokoro/ has the voice's from voice_assets). A model
# file with no entry, or one in a licence class no release carries, stops the build.
from eli.runtime import model_licences as _model_licences  # noqa: E402
_licence_tmp = Path(_tempfile.mkdtemp(prefix="eli_licences_"))
_bundled_names = {_d.replace("\\", "/") for _d, _s, _t in a.datas}
_model_problems = []
for _dest, _src, _typ in list(a.datas):
    _dest = _dest.replace("\\", "/")
    if not _dest.lower().endswith(_model_licences.MODEL_SUFFIXES) or _dest.startswith("torch/"):
        continue
    _model = _model_licences.for_file(_dest)
    if _model is None:
        _model_problems.append(f"{_dest}: no entry in eli/runtime/model_licences.py")
        continue
    if gpl_sources.licence_text_class(_model.licence) in gpl_sources.BREACH:
        _model_problems.append(f"{_dest}: {_model.licence}, which a closed, paid product may not pass on")
        continue
    _folder = Path(_dest).parent.as_posix()
    _name = _model_licences.licence_file(_model.key)
    if not _model_licences.licensed_in(_dest, _model.key, _bundled_names):
        _written = _model_licences.place(_model.key, _licence_tmp / _folder)
        if _written is None:
            _model_problems.append(f"{_dest}: its licence could not be written")
            continue
        a.datas.append((f"{_folder}/{_name}", str(_written), "DATA"))
        _bundled_names.add(f"{_folder}/{_name}")
        print(f"[ELI.spec] {_model.licence} licence beside {_folder}/ ({_model.key})")
if _model_problems:
    _fail("models without a licence a closed, paid product may pass on: " + "; ".join(_model_problems))

# ── Each third-party component the bundle carries, with its own licence and notice files ─────────
# Every file collected is traced to what it belongs to (an installed package, the Python runtime, a library
# from this machine, or one a wheel copied in from another project), and that component's own licence,
# copyright and notice files go in THIRD_PARTY_LICENSES/ with INDEX.md (packaging/gpl_sources.py,
# carried_components). The GPU packs ride along as wheels and are listed with what is inside them. A
# component whose notices cannot be found stops the build.
_collected = [(_d, _s) for _d, _s, _t in list(a.pure) + list(a.binaries) + list(a.datas) if _t != "SYMLINK"]
_components, _notice_problems = gpl_sources.carried_components(_collected)
if _gpu_pack_files:
    _pack_components, _pack_problems = gpl_sources.wheel_components(_gpu_pack_dir)
    _components += _pack_components
    _notice_problems += _pack_problems
if _notice_problems:
    _fail("components without the licence or notice files they ask to be passed on with: "
          + "; ".join(_notice_problems))
_notices_tmp = Path(_tempfile.mkdtemp(prefix="eli_notices_")) / gpl_sources.NOTICES_DIR
for _rel, _written in gpl_sources.write_notices(
        _components, _notices_tmp, f"ELI {APP_VERSION} for {sys.platform}",
        "The models it carries are listed in models/MODEL_LICENSES.md, each with its licence in its folder."):
    a.datas.append((f"{gpl_sources.NOTICES_DIR}/{_rel}", str(_written), "DATA"))
print(f"[ELI.spec] {len(_components)} third-party components, their notices in {gpl_sources.NOTICES_DIR}/")

pyz = PYZ(a.pure)

# Windows version resource — generated from pyproject.toml at build time.
version_rc = None
if sys.platform == "win32":
    version_rc = str(gen_version_info.generate(ROOT / "build" / "version.rc"))

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,               # UPX corrupts Qt/CUDA DLLs — never enable
    console=False,           # GUI app; use ELI_PROJECT_ROOT + a terminal run for debugging
    icon=str(ICON_ICO if sys.platform == "win32" else ICON_ICNS),
    version=version_rc,
)

# Second executable, same code: the phone/web server with a REAL console so
# users can see logs + the phone-connect URL. eli_entry.py dispatches to
# api.server:main when the exe name ends in "server" (or --server is passed).
exe_server = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=f"{APP_NAME}-Server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon=str(ICON_ICO if sys.platform == "win32" else ICON_ICNS),
    version=version_rc,
)

coll = COLLECT(
    exe,
    exe_server,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(ICON_ICNS),
        bundle_identifier="com.shadowesc95.eli",
        version=APP_VERSION,
        info_plist=macos_info_plist.info_plist(APP_NAME, APP_VERSION),
    )
