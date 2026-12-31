# ELI v3 — Release Pipeline

Tag-triggered, three-OS release automation built on PyInstaller. Pushing a
version tag builds everything in parallel on GitHub Actions and attaches the
artifacts to the GitHub Release for that tag.

```
git tag v<version>          # <version>: pyproject.toml's
git push origin v<version>
```

produces on the Release page:

| Asset | Contents |
|---|---|
| `ELI-Setup-<v>.exe` | Windows installer (Inno Setup, per-user, no admin) |
| `ELI_v3-<v>-windows-x64.zip` | Windows portable — unzip, run `ELI\ELI.exe` |
| `ELI_v3-<v>-macos-arm64.dmg` | macOS 14 or later on an Apple chip (M1 or later): drag ELI.app to Applications |
| `ELI_v3-<v>-macos-intel.dmg` | macOS 13.5 or later on an Intel processor: the same, without image generation (PyTorch has no Intel Mac build); models run on its graphics card through Vulkan when ELI's test of it passes, otherwise on the processor |
| `ELI_v3-<v>-x86_64.AppImage` | Linux — `chmod +x` and run (needs glibc 2.39 or newer; needs libfuse2, or `--appimage-extract-and-run`) |
| `ELI_v3.0-<v>-linux-portable.tar.gz` | classic source tarball incl. voices (previous-release format) |
| `ELI_v3-<v>-gpl-sources.tar.gz` | the exact source of any GPL package the builds carry (none: Piper is gone and PyAutoGUI's GPL helpers are left out), listed in its `SOURCES.md` (which says so plainly when there is none), and `LGPL_SOURCES.md` beside it: each LGPL package the builds carry (Qt for Python and the Qt inside it, zeroconf, python-xlib, num2words, ...), its version and the address of that version's source (`packaging/gpl_sources.py`) |
| `SHA256SUMS.txt` | checksums for all of the above |

All frozen bundles include the Kokoro voice (fetched at build time, pinned and
checksum-checked, by `python -m eli.runtime.voice_assets --kokoro-to tts_kokoro`) and a second `ELI-Server`
executable (console) for the phone/web server. GGUF chat/vision/image model
weights remain first-run downloads into the per-user `ELI_v3` root.

## Moving parts

| File | Role |
|---|---|
| `ELI.spec` | PyInstaller spec — one-dir build, all platforms. Data files come from `git ls-files` only (personal files/models can never leak). Version read from `pyproject.toml`. |
| `packaging/pyinstaller/eli_entry.py` | Frozen entry script → `eli.gui.app:main`. Also dispatches `ELI-Server`/`--server` → `api.server:main`; ELI's own commands (`--bundle`, `--bundles`, `--mcp-server`, `--mcp-config`, `--headless`, `--trust-agent`) → `eli/__main__.py`, as in a source tree; a python command line (`-c`, `-m`, a `.py` script) runs as python; and `--selftest` (real import-stack boot check CI runs on every built bundle; it fails when an action module under `eli/execution/effectors/` did not import, `effectors.failed()`). Keeps one window at a time with an OS file lock (`_gui_singleton_or_exit`), released by the system however the process ends. |
| `packaging/pyinstaller/use_check.py` | Run by each build on the BUILT app after `--selftest` (`<app> -I packaging/pyinstaller/use_check.py <whisper model> <report>`): in one process, through ELI's own code, the bundled embedder embeds on the processor (and the CPU code llama.cpp chose is printed and must use AVX2, or on a Mac the dot-product instructions, where the processor has them), Kokoro speaks into memory, faster-whisper transcribes it (with `Systran/faster-whisper-tiny`, which the job fetches and the app never carries), the wake word's feature models run, the memory index finds a passage, PyTorch runs an operation, then the embedder and speech input run again. Its report is printed; a failure or a crash fails the build. |
| `packaging/pyinstaller/rthook_eli_frozen_paths.py` | Runtime hook: pins `ELI_PROJECT_ROOT`/data/config/models to the per-user root — `%LOCALAPPDATA%\ELI_v3`, `~/Library/Application Support/ELI_v3`, `~/.local/share/ELI_v3` — the same place previous ELI releases used, so models/settings carry over on upgrade. `ELI_PROJECT_ROOT` env overrides. |
| `packaging/pyinstaller/gen_version_info.py` + `packaging/windows/version.rc.in` | Generates `build/version.rc` (Windows version resource) from `pyproject.toml`. |
| `packaging/windows/installer.iss` | Inno Setup installer for the frozen bundle (the older `ELI_Setup.iss` still serves the source-portable flow). |
| `packaging/pyinstaller/macos_info_plist.py` | The macOS app's `Info.plist`: its names, and a usage description for every resource macOS protects that the shipped code reaches (Bluetooth, microphone, camera, Apple events, local network). `ELI.spec` stops a macOS build whose code reaches one with no description; macOS ends an app that scans Bluetooth without one. |
| `packaging/macos/build-dmg.sh` | Ad-hoc signs `dist/ELI.app`, builds the `.dmg`. |
| `packaging/linux/build-appimage-pyinstaller.sh` | Wraps `dist/ELI` into an AppImage (pinned appimagetool 13). Writes the glibc floor into it and the launcher that checks it. |
| `packaging/linux/glibc_floor.py` | Reads the oldest glibc a built bundle starts on out of its binaries. |
| `packaging/gpl_sources.py` | `--leave-out`, in each build right after its last install: uninstalls the GPL packages PyAutoGUI declares and ELI runs without (MouseInfo, PyMsgBox, python3-xlib; `LEFT_OUT`) and reinstalls python-xlib, whose Xlib python3-xlib overwrote. `ELI.spec` then stops a build whose environment still holds a package under the GPL (the build's own tools aside) or whose python-xlib is not intact. `ELI.spec` also writes `THIRD_PARTY_LICENSES/` from what the build collected (`carried_components`: every package, the Python runtime, the build machine's libraries and the libraries wheels copy in, each with its own licence and notice files, `INDEX.md` listing them) and stops on a component it finds no notice for; it collects every LGPL package as plain `.py` files (`lgpl_modules`) and stops a build that archived one. `--check-wheels` refuses a wheelhouse holding a GPL package or a wheel without notices and writes the wheelhouse's own `THIRD_PARTY_LICENSES/` (the GPU-pack workflow runs it on each pack), `--check-legal` refuses ELI's own wheel or sdist without the files `pyproject.toml`'s `license-files` names (LICENSE, the EULA, NOTICE, the third-party notices), and `--kept-dependencies` names what PyAutoGUI needs on Windows besides them. Run in the Linux build: fetches the exact source of every GPL package the build carries (and what their builds compile in) and lists where each LGPL package's source is, for the release's `gpl-sources` archive; a source it cannot get stops the release. |
| `requirements-build.txt` | Pinned build tooling (PyInstaller etc.) for reproducible builds. |
| `.github/workflows/release.yml` | The pipeline: version guard → 3 parallel builds → Release upload. |
| `.github/workflows/gpu-packs.yml` | The engine for each kind of computer, published to this repository's `gpu-packs` pre-release ("The engines before the tag"). Builds only those the version does not have yet; never replaces a published one. |

## The engines before the tag

`gpu-packs.yml` builds one engine per kind of computer from `packaging/llama_source.py` and publishes them to this
repository's `gpu-packs` release, each at the version in `packaging/llama_cpp_constraints.txt`:

| File | For |
|---|---|
| `vulkan-…linux_x86_64`, `…win_amd64` | AMD, Intel and Qualcomm cards, integrated graphics, and NVIDIA cards whose driver is too old for CUDA; the installers' ready-made engine |
| `vulkan-…linux_aarch64` | ARM Linux |
| `vulkan-…macosx_13_0_x86_64` | Intel Macs: Vulkan through MoltenVK, which is inside. llama.cpp's Metal code is written for Apple's chips |
| `metal-…macosx_14_0_arm64` | Macs with an Apple chip |
| `cuda-…linux_x86_64`, `…win_amd64` | NVIDIA cards. Vulkan is inside for another maker's card beside one, and is loaded only then |

Installed apps, the installers and the Mac builds take theirs from there. When the pin moves, run
`gh workflow run gpu-packs.yml --ref main` (a push to `main` that changes the pin or `llama_source.py` starts it too), wait
for it (the CUDA builds take longest), then tag: the version guard stops a tag whose files are not all published. Run on
another branch it builds and starts them all and publishes nothing.

## The engine's CPU code

An engine built with nothing said has one CPU library per processor level (x86-64 and ARM Linux: `GGML_BACKEND_DL`,
`GGML_CPU_ALL_VARIANTS`), and ggml loads the best this processor runs; on an Apple chip it is built for the M1
(`-mcpu=apple-m1`), which every later one runs. `packaging/llama_source.py` sets this, installs the libraries into
`llama_cpp/lib` and has the bindings load them. An installer that compiles on the user's machine passes `-DGGML_NATIVE=ON`.

`BUILD_OPTIONS` in `llama_source.py` holds every llama.cpp option ELI passes (`-DGGML_...`), so a llama.cpp that drops one
stops the build. `use_check.py` fails a build whose CPU code does not use AVX2 (or, on a Mac, the dot-product
instructions) on a runner that has them.

## A card is asked before it is used

`eli/core/card_check.py` runs a small model on each graphics card and on the processor, in a process of its own, and compares
the answers. A card that gives others, or ends the test, is left out and the rest are used; the verdict is kept in
`artifacts/card_check.json` until the engine or a driver changes. `python -m eli.core.card_check` says what it found.

## The Linux build image decides who can run the download

Every Linux job in `release.yml` runs on **`ubuntu-24.04`**, by name. A Linux program only starts
where the system library (glibc) is at least as new as the one it was built against, so the
AppImage built there needs **glibc 2.39** or newer. `ubuntu-latest` is not a version: GitHub
repoints it to a newer Ubuntu from time to time, and the same workflow would then produce an
AppImage that no longer starts on the systems it runs on today, with nothing in the repository
to show for it.

- `LINUX_GLIBC_FLOOR` in `release.yml` declares the floor. The Linux job runs
  `packaging/linux/glibc_floor.py dist/ELI --max $LINUX_GLIBC_FLOOR`, which reads what every
  binary in the bundle asks for and fails the build if any asks for more.
- The AppImage ships the measured number (`usr/share/eli/min-glibc`). Its launcher compares it
  with the system and, on one too old, says so in a sentence (and a dialog when there is no
  terminal) instead of the loader's `version 'GLIBC_2.38' not found`.
- The GPU packs are loaded into the app and use the C++ runtime it ships, so they have to be
  built on the same image. A pack built on a newer one would fail to load in every app already
  installed.
- The release notes and `docs/CROSS_PLATFORM.md` state the floor.

To move the floor on purpose, change together: the image in the workflow, `LINUX_GLIBC_FLOOR`,
and the distributions named in `docs/CROSS_PLATFORM.md`. `tests/test_linux_build_baseline.py`
fails when they disagree or when a build job goes back to a `-latest` image. The test matrix in
`cross-platform-smoke.yml` stays on `ubuntu-latest` on purpose: that one should follow the newest
system.

## What is (deliberately) not bundled

* **GGUF models, embeddings, diffusion weights** — up to 100 GB; the app
  downloads what the user picks on first run.
* **The GPU voice (Qwen3-TTS)** — GPU-bound (PyTorch with CUDA, 2.5-4.5 GB of weights). Every build,
  frozen or not, makes its runtime on a machine whose GPU has room for it (`eli/perception/qwen3_runtime.py`:
  a pinned uv, its own Python and pins) and fetches the weights on first use.
* **PyQt** — GPL; the frozen bundle is PySide6-only (excluded in `ELI.spec`).
* **Everything ELI needs to run its features is bundled.** Voice input and output, the
  window, the server, documents, vision, web search, wake words, the device drivers and
  yt-dlp are `pyproject.toml`'s dependencies, so every build installs them and fails if one
  cannot be installed. The extras are what is built for, or chosen by, the machine's GPU:
  `llm` (the inference engine) is in `REQUIRED_EXTRAS`; `image` in `OPTIONAL_EXTRAS`. `tests/claims/test_runtime_dependencies.py` fails when ELI imports a
  package that is not declared this way.
* **Optional extras without wheels for a platform** — each `OPTIONAL_EXTRAS`
  group in `release.yml` installs independently; a group with no wheels for
  that OS is skipped with a workflow warning and ELI degrades cleanly
  (same behaviour as a source install without that extra).

## Local builds

```
python3.12 -m venv .venv-build && source .venv-build/bin/activate   # the release builds on 3.12 (release.yml PYTHON_VERSION)
pip install -r requirements-build.txt
pip install ".[llm]"      # ELI's dependencies and the engine (install packaging/llama_source.py's build first, with release.yml's CMAKE_ARGS for the release's CPU code); + optional extras you want bundled
pyinstaller --noconfirm --clean ELI.spec

# then, per platform:
iscc packaging\windows\installer.iss /DMyAppVersion=<version>   # Windows installer
bash packaging/macos/build-dmg.sh                               # macOS dmg
bash packaging/linux/build-appimage-pyinstaller.sh              # Linux AppImage
```

## Cutting a release

1. Bump `[project].version` in `pyproject.toml` (also
   `_DEFAULT_RELEASE_TAG` in `eli/kernel/self_upgrade.py` and the pin in
   `tests/test_pyproject_packaging.py`).
2. Commit, push, tag `v<version>`, push the tag. The `guard` job fails fast
   if the tag and `pyproject.toml` disagree.
3. Watch: `gh run watch` / Actions tab. The Release is created automatically
   with generated notes + artifacts.

`workflow_dispatch` runs the same builds without publishing a Release
(artifacts land on the workflow run) — use it to dry-run pipeline changes.

## Publishing what the dry run built

A tag builds everything a second time, and GitHub may have no free Apple-chip Mac for hours. `publish.yml` puts
the files of a dry run that passed on a draft release instead, so the files people download are the ones that were
tested. It refuses a run with a job that did not pass, or a commit whose checks did not. The three commands are at the
top of the workflow. With `without_mac=true` it leaves the Mac apps out.

## Manual steps that remain (signing)

Unsigned builds work but trip OS trust prompts:

* **Windows**: SmartScreen shows "unknown publisher", and **Smart App Control** (or an organisation's
  Application Control policy) refuses unsigned files outright: a tester's PC refused
  `llama_cpp\lib\llama.dll` with `WinError 4551`, so no model could load
  (`blueprints/records/fixed_errors.md`). Smart App Control checks every file a process loads, so
  signing has to cover **every unsigned PE in the bundle** (`ELI.exe`, each `.dll` and `.pyd` under
  `dist\ELI\`, the GPU packs' libraries), then the produced `ELI-Setup-*.exe`, with an **RSA**
  certificate from a provider Windows trusts (it does not count ECC signatures or self-signed
  certificates). The certificate is the owner's decision still open:
  - **Azure Artifact Signing** (formerly Trusted Signing): a signing service for CI. Individual
    developers must be in the US or Canada; organisations in the regions Microsoft lists.
  - **An OV code-signing certificate from a CA**: since 2023 its key is kept on a hardware token or a
    cloud HSM (the CA's own signing service), whose tool `release.yml` would call for each file.
  Signed files still build reputation with SmartScreen over time; signing is what Smart App Control
  requires first.
* **macOS**: the .app is ad-hoc signed only; Gatekeeper stops it the first time, and from macOS 15 a
  right-click → Open no longer lets it through: System Settings → Privacy & Security → Open Anyway (the
  dmg carries "Read me first - opening ELI.txt" saying so). Proper distribution needs an Apple
  Developer ID Application certificate + `codesign --options runtime`, then
  `xcrun notarytool submit … --wait` and `xcrun stapler staple` on the dmg.
* **Linux**: no signing required; verify via `SHA256SUMS.txt`.

## The installers are run, not only the packages

`installer-smoke.yml` runs `install.sh --cpu-only --yes --no-model` on Ubuntu 22.04, Ubuntu 24.04
and macOS, and `install.ps1 -CpuOnly -Yes -NoModel` on Windows, on a clean runner, whenever an
installer, a requirement file or the environment script changes, and once a week (a new Python or
a new wheel upstream can break an installer with no commit here). It then checks the environment
holds ELI and what it cannot run without (`scripts/eli_env.py verify --strict`: also no package
left behind that was built for another version of one installed), starts the window toolkit and
starts the server. Not covered there: a GPU build, a model load, and the packaged apps, which
`release.yml` builds and starts.

## The whole suite on a runner

`cross-platform-smoke.yml` runs a chosen set of test files on three systems. `full-suite.yml`
runs every test on one clean Linux runner (`ubuntu-24.04`, Python 3.12, no display, CPU only) on
each push to `main` that changes more than PDFs (the tests read the documents), and on demand.

A tag is released only when `full-suite`, `cross-platform-smoke` and `installer-smoke` each passed
on its commit: the release's version guard looks, and stops the tag if one did not (a dry run only
warns). A push of documents only starts no `cross-platform-smoke`, and `installer-smoke` starts by itself
only when an installer or a requirement file changed, so start those on `main` before tagging (`gh workflow run <name>.yml --ref main`).

On Linux the release removes GTK and GLib's I/O library from the bundle before it is started
and packed (`packaging/linux/trim_bundle.py`), and fails if either plug-in that brings them in
is still there.
