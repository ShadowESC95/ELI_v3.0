# Cross-platform capability coverage

ELI is **model-, user-, and hardware-agnostic** and runs on **Linux, macOS, Windows, and
Android/Termux**, plus **headless / via the web server (FastAPI)**. This document is the honest
map of how each capability family behaves on each target.

## Tested on — what's actually been run (2026-12-07, v3.0.186)

The matrix below is **code coverage** — how each capability is *implemented* per OS. This bit is
separate and more honest: what I've genuinely **run**.

- **Run-verified, end to end:** **Linux (x86_64) + NVIDIA.** Install, first-run, the full test
  suite, voice (cross-platform mic auto-resolve),
  vision, the server — all of it. This is the tested path.
- **AppImage engine run-verified across the mainstream distros (2026-07-18, v2.1.18):** the shipped
  `.AppImage` was extracted and driven through a **real chat turn** (full router → agent bus →
  memory → persona → streaming pipeline, bundled embedder loaded) in fresh containers of
  **Arch, Ubuntu, Debian, Fedora, and openSUSE Tumbleweed** — all pass, all on the AppImage's own
  bundled Python 3.11 (so Arch's system Python 3.14 is irrelevant), no generator-repr leak. The
  AppImage is self-contained; it does not use the host's Python or package manager. *Note: this was
  the **headless engine** path — it never loads the Qt GUI's xcb platform plugin, which is why the
  GUI-only `libxcb-cursor` gap below went unnoticed until v2.1.20.*
- **AppImage desktop GUI verified on Arch (2026-07-21, v2.1.21):** ran the graphical app on a clean
  Arch VM (XFCE). Confirmed the engine loads and the local database initialises with no error. Found
  and fixed a real gap: the Qt 6.5+ **xcb platform plugin (`libqxcb.so`) links the whole xcb-util
  family** — `libxcb-cursor`, `libxcb-icccm`, `libxcb-image`, `libxcb-keysyms`, `libxcb-render-util`,
  `libxcb-util` — none of which a lean Arch/Debian install ships, and which PyInstaller's PySide6 hook
  does not bundle. Qt's error is **misleading**: it always says *"libxcb-cursor0 is needed"* whichever
  member is actually missing (on this VM the real culprit was `libxcb-icccm.so.4`). v2.1.20 bundled
  only `libxcb-cursor` and put it in the wrong directory, so it still failed; **v2.1.21 bundles the
  full family into `PySide6/Qt/lib`** (the dir the plugin's RUNPATH searches). The list is now read
  from the plugin itself at build time (PySide6 6.11 added `libxcb-shape` and other xcb extension
  libraries), CI asserts each is present there, and the virtual-X selftest starts Qt for real (it
  only imported it before, so it could not catch a missing library). The AppImage now
  launches out of the box on minimal distros with no `pacman`/`apt` needed.
- **Database on WAL-hostile filesystems fixed (2026-07-20, v2.1.19):** the portable build stores its
  database under the folder it is extracted to. On filesystems that don't support SQLite's
  write-ahead-log locking — **NTFS/exFAT/FAT, and network mounts** (common for a `~/Downloads` on a
  dual-boot data drive) — this failed with *"attempt to write a readonly database"*. ELI now detects
  a WAL-hostile filesystem and falls back to a rollback journal, so it works wherever it is placed.
- **Every push and every release, on all three desktops:** each push builds and smoke-tests ELI on
  Linux, macOS and Windows and runs the whole test suite on Linux. Each release builds the Windows
  installer, the macOS disk image and the Linux AppImage, starts each one and runs its self-test (on
  Windows after a silent install, the way a user installs it).
- **Run by testers:** **Windows** (a PC with a 4 GB GPU, a laptop with no GPU) and **macOS**, on
  v3.0.183. What they hit is handled in v3.0.186: Smart App Control refused ELI's inference engine
  without a word (now the installer and ELI say so, below), and one small model was offered for a
  4 GB card (now several fast, normal and large models for each kind of computer).
- **Code-verified, not yet run on real hardware:** **AMD (ROCm), Android.** The installers, per-OS
  requirements, paths, GPU detection (NVIDIA / AMD / Apple), and the abstraction layer below are all
  present and read line-by-line — but "correct in the code" isn't the same as "confirmed on the
  metal," and I won't pretend it is. Run ELI on one of these and send me the result (working or
  broken) — that's the fastest way to close the gap for everyone.

A few edges worth knowing going in:
- **Windows: Smart App Control.** ELI's Windows builds are not code-signed yet. Where Smart App
  Control is on, Windows runs a program only when it already trusts it or the program is signed, and
  may refuse ELI's programs and its inference engine (error 4551, or "Bad Image" boxes). Setup warns
  on its first page when it is on, and ELI says so when it opens, rather than quietly running on the
  processor. For ELI to run there it has to be off (Windows Security → App & browser control → Smart
  App Control); on some versions of Windows it can only be switched on again by resetting Windows.
- **macOS: Gatekeeper.** ELI isn't notarized yet, so the first open says macOS cannot verify it:
  click **Done**, then System Settings → Privacy & Security → **Open Anyway**. Screen Recording,
  Accessibility and the microphone are asked for when first needed.
- **What the Linux AppImage takes from the system.** Its graphics libraries (`libGL`,
  `libEGL`, the base `libxcb`), which belong to the GPU driver and the display server and are on
  every desktop; a server or container without them gets one sentence naming each missing
  library and the command that installs it, where it used to say "Please install PySide6".
  Everything else it carries, GLib and GTK included. That has one visible cost on a distribution
  newer than the build image: GLib loads the system's GIO modules, which are built for the
  system's newer GLib, and prints `undefined symbol: g_variant_builder_init_static` twice at
  start. Harmless. Using the system's GLib instead was tried (2026-10-06) and withdrawn: the
  system's `libgio` then needs a newer `libmount` than the one the AppImage carries, and GTK
  stops loading.
- **The Linux AppImage needs glibc 2.39 or newer.** A Linux program asks the system library
  (glibc) of the machine it runs on for the versions of the functions it was built against, and
  the release is built on Ubuntu 24.04. That is Ubuntu 24.04+, Debian 13+, Fedora 40+, Linux Mint 22+, Pop!_OS 24.04+, RHEL / AlmaLinux / Rocky 10+, openSUSE Leap 16+ and Tumbleweed, Arch. On an older system
  (Ubuntu 22.04 has glibc 2.35, Debian 12 has 2.36, RHEL 9 has 2.34) the loader refuses it:
  `version 'GLIBC_2.38' not found`. Check yours with `ldd --version`. On an older system install
  from source (the `linux-portable` package, or a clone and `bash install.sh`), which builds
  against the libraries the system has. The AppImage says this in a sentence, and in a dialog
  when started from a file manager, instead of leaving the loader's message. The build image is
  named in the release workflow (`ubuntu-24.04`, never `ubuntu-latest`) so the floor cannot move
  without a change to it; see `docs/RELEASE_PIPELINE.md`.
- **musl distros (Alpine) need a glibc shim.** The Linux `.AppImage` is glibc-linked (built on
  Ubuntu), like essentially every AppImage. On a musl-libc distro such as **Alpine** the bundled
  binary won't start — you get a misleading `no such file or directory` on the launcher (that's the
  glibc dynamic linker being absent, not a missing file). Install the `gcompat` glibc-compat layer,
  or run ELI from source in a `python:3` (glibc) image instead. Every mainstream desktop
  distro (Arch, Ubuntu/Debian, Fedora, openSUSE, Mint, Pop!_OS, …) is glibc and, at a current
  release (glibc 2.39 or newer, see above), runs the AppImage directly — see the run-verified list
  above.
- **Running from source (not the AppImage) needs the Qt xcb libs** — the self-contained AppImage
  bundles the full xcb-util family as of v2.1.21, but a **source / portable** install uses your
  system's Qt libraries. On a minimal desktop the GUI may need the xcb-util family installed:
  Debian/Ubuntu `libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0
  libxcb-util1 libxcb-shape0`; Arch `xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil
  xcb-util`. The AppImage does not — it ships them itself.
- **AMD voice is CPU-only** — the speech-to-text engine (CTranslate2) has no ROCm support, so on an
  AMD GPU it stays on the CPU (works, just not accelerated). The main model + vision use the AMD GPU
  via hipBLAS.
- **Windows secret-file permissions are best effort** — `0600` is a Unix bit Windows ignores, so on
  Windows ELI removes inherited permissions and grants only your account (`icacls`, in
  `eli/core/secure_io.py`); if that call fails, the file keeps its folder's permissions — for an
  installed ELI, your private `%LOCALAPPDATA%\ELI_v3`.
- **Big models can be slow to load or run out of memory** — a large model takes a minute on first
  use, and if VRAM/RAM is tight the server can drop mid-reply. Run the server on its own (not
  alongside the desktop app) so the model loads once.

## The backbone (why it's portable)
Every OS-touching operation routes through one of three cross-platform layers — never a raw
Linux call:
- **`eli/utils/platform_compat.py`** — open URL/file/app, notifications, clipboard, volume/mute,
  play-sound, key/type, user dirs. Branches for Linux / macOS / Windows / Android(Termux) / BSD,
  each guarded with `shutil.which` and degrading gracefully.
- **`eli/core/paths.py`** — all data/config/cache/log/models paths via `platformdirs`
  (XDG on Linux, `~/Library` on macOS, `%APPDATA%`/`%LOCALAPPDATA%` on Windows, sdcard on Android).
- **`eli/perception/os_controller.py`** / **`eli/system/portable_app_control.py`** — screenshots,
  app enumeration/control with per-OS implementations.

**No capability hard-crashes off Linux** — anything platform-specific is guarded and returns a
clean "unavailable" result instead of raising.

## Legend
✅ full · ⚠️ Linux/desktop-primary, graceful degrade elsewhere · 🖥️ needs a desktop (display/
input) — not on a headless server or Android · ➖ N/A on that platform

| Capability family | Linux | macOS | Windows | Android/Termux | Headless / Web API |
|---|:--:|:--:|:--:|:--:|:--:|
| Chat, reasoning, memory, RAG, KG, User Model | ✅ | ✅ | ✅ | ✅ | ✅ |
| Web search / news synthesis | ✅ | ✅ | ✅ | ✅ | ✅ |
| Code examine / repair / file analysis | ✅ | ✅ | ✅ | ✅ | ✅ |
| File ops + paths (data/config/models) | ✅ | ✅ | ✅ | ✅ | ✅ |
| Open URL / file / app | ✅ | ✅ | ✅ | ✅ (termux) | ✅ (URL/file) |
| Desktop notifications | ✅ | ✅ | ✅ (plyer) | ✅ (termux) | ➖ |
| Clipboard get/set | ✅ | ✅ | ✅ | ✅ (termux) | ➖ |
| Volume / mute | ✅ (wpctl/pactl/amixer) | ✅ (osascript) | ✅ (pycaw) | ➖ | ➖ |
| YouTube background (mpv+yt-dlp) | ✅ | ⚠️ (needs mpv) | ⚠️ (needs mpv) | ➖ | ➖ |
| Play sound | ✅ | ✅ | ✅ | ✅ (termux) | ➖ |
| Screenshot | ✅ | ✅ | ✅ | 🖥️ | ➖ |
| Type text / key press | ✅ | ✅ (pyautogui) | ✅ (pyautogui) | 🖥️ | ➖ |
| Voice STT / TTS | ✅ | ✅ | ✅ | ⚠️ (audio dev) | ➖ |
| Media control (play/pause/next) | ✅ (playerctl) | ⚠️ | ⚠️ | ⚠️ (termux) | ➖ |
| Window management (focus/move/tile) | ✅ (wmctrl) | ⚠️ | ⚠️ | ➖ | ➖ |
| Gaze cursor / AR avatar | ✅ | ➖ (no OpenCV: GPL FFmpeg) | ⚠️ | ➖ | ➖ |
| GUI (PySide6 desktop app) | ✅ | ✅ | ✅ | ➖ | ➖ |
| Web app / REST API (FastAPI server) | ✅ | ✅ | ✅ | ✅ (client) | ✅ |
| Scheduling, habits, proactive, reflection, self-improve | ✅ | ✅ | ✅ | ✅ | ✅ |
| LoRA fine-tuning (`eli/learning/`) | ✅ | ⚠️ (CPU/MPS) | ✅ | ➖ | ✅ |

## Notes on the ⚠️ rows (honest limitations)
- **Startup capability report** — at boot, ELI logs what works on *this* machine (GPU,
  YouTube mpv readiness, browsers found, volume backend, window-control tools). Visible
  in logs and via `SELF_TEST` / awareness briefing. Configure media with `ELI_BROWSER`,
  `ELI_YT_PLAYER_CLIENTS`, etc. (see `.env.full.example`).
- **Media control** uses `playerctl` (MPRIS) on Linux; macOS uses AppleScript + URI
  schemes for Spotify and virtual media keys for transport; Windows uses URI schemes +
  virtual media keys; Android/Termux uses `termux-open-url` / intents for Spotify and
  browser YouTube. Deep playlist control is best on Linux; other platforms open the
  correct Spotify context and nudge play via native hooks. (Media *playback* via
  `play_sound` is fully cross-platform.)
- **YouTube background** plays a video's sound through `mpv` with `yt-dlp`. Every install and release build
  carries `yt-dlp` (one of ELI's dependencies); `mpv` is a system program. Both fetch the stream themselves,
  past ELI's own network guard, so with the Net toggle off they are not started and ELI says the
  play did not happen because it is offline.
- **One window at a time** in the packaged app is kept by an OS lock on a file (`msvcrt` on
  Windows, `fcntl` elsewhere), released by the system when the process ends, a crash included.
  `ELI_ALLOW_MULTI_INSTANCE=1` lifts it.
- **Window management** (`wmctrl`/`xdotool`) is X11/Linux-centric; on macOS/Windows these actions
  degrade gracefully (return "not available") — they don't crash.
- **Gaze/AR** needs a camera + display and `opencv`; desktop-only, Linux-tested. ELI does not install OpenCV on macOS: its macOS wheels link an FFmpeg with x264 (GPL) into `cv2`, which ELI may not pass on.
- These are *guarded* — they never raise; they return a clean unavailable result and ELI says so.

## The "Flask" (headless / web server) axis
The FastAPI server (`api/server.py`, see `docs/SERVER_AND_WEB_APP.md`) exposes `POST /v1/chat`
and `POST /v1/execute`. Through it, **every capability that doesn't require a local display or
input device works** — chat, memory, search, code, file ops, scheduling, status, open-URL. The
🖥️ rows (screenshot, type, gaze, window-mgmt, GUI) inherently need a desktop session and so are
not available over a remote/headless API — by nature, not by bug. A phone talking to a
desktop-hosted server gets the full *assistant*; the desktop-control actions run on the host.

## System dependencies (the binaries pip can't install)
**Core ELI — chat, memory, RAG, GGUF inference, the GUI, and the web server — needs only the
pip packages** and works right after install with no system tools. Some *optional* features need
OS-level binaries; the installers handle these best-effort:

| Feature | System dep | Linux (`install.sh`) | macOS (`install.sh`) | Windows (`install.ps1`) |
|---|---|---|---|---|
| Screen OCR | `tesseract` | apt/dnf/pacman | brew | winget (UB-Mannheim) |
| Voice input (mic) | PortAudio + ranked auto-resolve (`mic_resolver.py`) | apt/dnf/pacman | brew | bundled in PyAudio wheel; tries the system's chosen input first, then ranks USB/headset/Bluetooth before built-in |
| Media playback / Whisper | `ffmpeg`, `mpv` | apt/dnf/pacman | brew | winget (FFmpeg) |
| Desktop control | xdotool, wmctrl, scrot, xclip/wl-clipboard, libnotify | apt/dnf/pacman | native APIs | native APIs |
| GPU offload | CUDA / **AMD ROCm** / Metal | CUDA `--install-cuda`; **AMD auto-detected → ROCm/hipBLAS build** | Metal (built in) | CUDA `/cuda` (winget) |
| Web automation | playwright browsers | `playwright install` | `playwright install` | `playwright install` |
| Volume / clipboard / notifications | — | system tools above | native (osascript/pbcopy) | native (pycaw/clip/plyer) |

## Desktop control — every OS (honest matrix)

ELI never assumes one Linux stack. Each platform gets the tools that actually work there; missing tools are detected **after** a failed attempt and offered for install — never as a manual prerequisite.

| Capability | Linux X11 | Linux Wayland | Windows | macOS | Android/Termux |
|---|:---:|:---:|:---:|:---:|:---:|
| Mouse / keyboard inject | xdotool → PyAutoGUI | **ydotool + ydotoold** → xdotool (XWayland only) → PyAutoGUI | PyAutoGUI | PyAutoGUI (+ Accessibility permission) | ➖ (intents only) |
| Screenshot | scrot / PyAutoGUI | **grim** (+ slurp for region) | Pillow ImageGrab | screencapture | ➖ |
| Click by **text label** | AT-SPI → OCR (tesseract) | same | OCR (tesseract) | OCR (tesseract) | ➖ |
| Click **icon / non-text UI** | optional **VL ground** (Phi-Ground/OS-Atlas/UGround/HTTP) | same | same | same | ➖ |
| Multi-step “use app like a human” | optional **UI-TARS-2** agent HTTP | same | same | same | ➖ |
| Window focus / tile | wmctrl / xdotool | partial (XWayland); kdotool/wlrctl best-effort | PowerShell focus | osascript | ➖ |

**Wayland note:** `xdotool` does **not** drive native Wayland windows. Use `ydotool` with the `ydotoold` daemon, or rely on AT-SPI/OCR/VL-grounding.

**Vision split (by design):**
- **Moondream / Qwen-VL** — describe what's on screen (fast glance, fusion with OCR).
- **Phi-Ground / OS-Atlas / UGround** — optional precision `(x,y)` grounding for “click the blue icon” via **local GGUF** (`ui_ground_backend=local_gguf` or `auto`).
- **UI-TARS-2** — optional computer-use agent loop for arbitrary software (`computer_use_backend=local_gguf` or `auto`).

Configure on the **Screen tab** (🖥️ Screen) or in `settings.json`: `ui_ground_backend`, `computer_use_backend`, `screen_analysis_depth`, `screen_analysis_use_memory`, `screen_analysis_use_research`. **100% local** — no HTTP endpoints, no cloud; inference stays on-device.

## Distribution — no user-managed virtualenvs

End users should **never** create or manage a Python virtualenv manually:

| Install path | What the user sees |
|---|---|
| **AppImage / PyInstaller** | Self-contained bundled Python — double-click and run |
| **One-click archive** | `install.sh` / `install.ps1` creates an isolated Python env automatically |
| **Developers** | Optional `.venv` in source tree only |

Python packages (`yt-dlp`, `pyautogui`, etc.) install into **ELI's bundled interpreter** via pip during first-run setup. OS binaries (`mpv`, `tesseract`, `ydotool`, …) are installed by the system package manager when admin is available, or offered via grounded remediation after ELI tries and fails.

The installer installs these **when a package manager + sudo/admin is available**; otherwise it
**prints the exact command** so you can run it. None are required for ELI to start — missing ones
only disable that one optional feature (gracefully).

## Verifying on your platform
- `python -c "from eli.utils.platform_compat import normalize_platform; print(normalize_platform())"`
  → prints `linux`/`macos`/`windows`/`android`.
- Each OS-action returns `{"ok": false, ...}` with a clear reason when a backend is missing — so
  you can see degradation explicitly rather than guessing.
