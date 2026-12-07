# ELI v3 — First-Time Installation

**Current release: 3.0.186** — https://github.com/ShadowESC95/ELI_v3.0/releases/tag/v3.0.186

| Document | Who it's for |
|----------|----------------|
| **[INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md)** | Everyone — downloads, wizard completeness, hardware matrix |
| **[ELI_SCRIPT_REFERENCE.md](ELI_SCRIPT_REFERENCE.md)** | Maintainers — every script entry |

### Fastest paths

| You have… | Run this first |
|-----------|----------------|
| Windows | **`ELI-Setup-*.exe`** (see Smart App Control in the guide if Windows refuses it) |
| Windows zip (frozen) | **`ELI\ELI.exe`** |
| macOS (Apple silicon) | **`.dmg`** (then Privacy & Security → Open Anyway the first time) |
| Linux, nothing to build | **AppImage** |
| Debian / Ubuntu | **`.deb`** |
| Linux portable | **`./ELI_Setup.sh`** |
| Git clone | **`./scripts/eli_setup.sh`** |
| Android Termux | **`bash scripts/install_android.sh`** |

**What the wizard installs:** the Python environment, llama.cpp for your hardware, the databases, the
memory embedder, the Kokoro voice and Whisper, and the chat model you choose, each retried until it is
present. OS extras (mpv, tesseract, …) are best-effort. On Windows the desktop gets one ELI icon, and
a second ELI window is refused.
