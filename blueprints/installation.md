# Installing ELI v3

Which file to take, what the installer does, and what each script in the Linux package is for. Step by step in
plain words: [full_setup_guide.md](full_setup_guide.md). Every script and option:
`first time Installation/ELI_SCRIPT_REFERENCE.md`. When something goes wrong:
[common_errors_and_fixes.md](common_errors_and_fixes.md).

## Which file to take

From the [newest release](https://github.com/ShadowESC95/ELI_v3.0/releases/latest); `SHA256SUMS.txt` holds each
file's checksum.

| File | For | About | Holds |
|---|---|---|---|
| `ELI-Setup-<v>.exe` | Windows | 1 GB | the installer: ELI goes to `%LOCALAPPDATA%\Programs\ELI_v3` |
| `ELI_v3-<v>-windows-x64.zip` | Windows, without installing | 1.1 GB | unzip and start `ELI\ELI.exe` |
| `ELI_v3-<v>-macos-arm64.dmg` | Macs with an Apple chip, macOS 14 or newer | 1.1 GB | the app |
| `ELI_v3-<v>-macos-intel.dmg` | Intel Macs, macOS 13.5 or newer | 1 GB | the app |
| `ELI_v3-<v>-x86_64.AppImage` | Linux with glibc 2.39 or newer | 1.2 GB | the app in one file |
| `eli-v3_<v>_amd64.deb` | Debian, Ubuntu | 0.3 GB | the source package in `/opt/eli-v3`, with the `eli-v3` command and a menu entry |
| `ELI_v3.0-<v>-linux-portable.tar.gz` | older Linux systems | 0.7 GB | the source with its installer |
| `ELI_v3-<v>-windows-arm64-portable.zip` | Windows on ARM | 0.6 GB | the source with its installer |

- The apps (`.exe`, `.dmg`, `.AppImage`, `windows-x64.zip`) bring their own Python, the memory embedder and the
  voice. The source packages fetch those while they install.
- None holds a chat model: the first start lists the models that suit your computer and fetches the one you choose.
- On a computer with a graphics card, ELI offers its engine for that card at the first start. On an Apple chip it is
  already inside.
- **The AppImage needs glibc 2.39 or newer** (`ldd --version`): Ubuntu 24.04, Debian 13, Fedora 40, Linux Mint 22,
  RHEL 10 or later, or Arch. Where the system is older it says so, and the portable package works there.
- ARM Linux has no ready-made app: install from source.

On Linux:

```bash
chmod +x ELI_v3-*-x86_64.AppImage && ./ELI_v3-*-x86_64.AppImage     # the app
sudo apt install ./eli-v3_*_amd64.deb                               # or the package for Debian and Ubuntu
tar -xzf ELI_v3.0-*-linux-portable.tar.gz && cd ELI_v3.0-*-linux-portable && ./ELI_Setup.sh   # or from source
```

The AppImage offers to add itself to the applications menu at its first start. `--integrate` does it at any time and
`--uninstall` takes it out again. Start the `.AppImage` file itself: an unpacked `AppRun` has no file for the menu to
point at. A double click may need `libfuse2` (`sudo apt install libfuse2t64` on Ubuntu 24.04).

## From source

```bash
git clone https://github.com/ShadowESC95/ELI_v3.0.git && cd ELI_v3.0
bash install.sh              # Linux, macOS
install.bat                  # Windows
bash scripts/install_android.sh     # Android (Termux): no window, on the processor
```

| `install.sh` | `install.bat` | What it does |
|---|---|---|
| `--yes` | | asks nothing, and fetches the recommended model |
| `--cpu-only` | `/cpu` | leaves the graphics card alone |
| `--latest` | `/latest` | newest versions in place of the tested, locked ones |
| `--skip-torch` | | leaves out PyTorch, which training needs |
| `--auto-model`, `--choose-model`, `--model=KEY`, `--no-model` | | the recommended model, a choice, that one, or none |

What it does, in order:

1. **Python.** Takes the installed Python (3.11 or 3.12) that most of ELI's packages come ready-made for; `PYTHON=...`
   decides otherwise. Where there is none, it fetches 3.12 for ELI alone, checked by its SHA-256.
2. **System packages.** Looks for what the install and the window need, adds it where that takes no password, and
   otherwise prints the one command. Also the helpers in the table below.
3. **The workspace** `.venv`, inside ELI's folder.
4. **PyTorch** for the card: CUDA, ROCm or XPU, tried on it, and the processor's build when none runs. On a Mac it uses
   the Apple chip; Intel Macs have none.
5. **The engine.** ELI's own build of llama.cpp, ready-made for the kind of computer: CUDA for NVIDIA, Vulkan for AMD,
   Intel, Qualcomm, integrated graphics and Intel Macs, Metal for Apple chips. It is compiled only where there is no
   ready-made one. Each card is tested against the processor before it is used.
6. **ELI and its packages** at the locked versions (`requirements.lock.txt`), without the GPL packages PyAutoGUI asks
   for and ELI does not need.
7. **Settings and empty databases**: `user`, `body`, `coding_memory` and `agent`, with nothing about anybody in them.
   The programs on this computer are listed once, so that "open Firefox" works.
8. **A check** from outside the folder that ELI, its packages and the window's toolkit load. An install with errors says
   so and does not exit with 0.
9. **The memory embedder**, the **voice** and the speech-input model, and the **chat model** you chose.

| Helper | For | Linux | macOS | Windows |
|---|---|---|---|---|
| `mpv`, `yt-dlp` | YouTube | yes | yes | yes |
| `tesseract` | reading the screen | yes | yes | yes |
| `ffmpeg` | sound and video | yes | yes | yes |
| `playerctl` | play and pause | yes | yes | the media keys |
| `xdotool`, `ydotool` | mouse and keyboard | X11, Wayland | through PyAutoGUI | through PyAutoGUI |
| `grim`, `slurp`, `scrot` | screenshots | yes | its own | its own |

`ydotool` needs its service, `ydotoold`. What works on which desktop: `../docs/CROSS_PLATFORM.md`.

## The scripts in the Linux package

| Script | What it is for |
|---|---|
| `./ELI_Setup.sh` | install and set up; `./INSTALL_ELI.sh` is the same |
| `./RUN_ELI.sh` | start ELI, installing first if that was not done. `--safe-mode` leaves out what ELI starts by itself, `--trace` writes more to the log, `--no-setup` never installs |
| `./eli.sh` | start ELI and nothing else |
| `eli-v3` | the same from any folder, once installed |
| `./scripts/eli_serve.sh --lan --https` | open ELI on a phone in your own network |
| `./scripts/eli_launch.sh both --lan` | the window and the server together |
| `./scripts/eli_uninstall.sh` | take ELI out again |
| `build_packages.sh` | for making releases, not for using ELI |

To leave the graphics card alone: `ELI_INSTALL_CPU_ONLY=1 ./ELI_Setup.sh`. Logs of each start are in
`artifacts/startup/logs/`.

## Models

| | Where | Size |
|---|---|---|
| Memory embedder (needed) | `models/embeddings/` | 70 to 640 MB |
| Chat model (one or more) | `models/chat/`; a file put in `models/` is found too | 1.3 to 77 GB |
| Vision model | `models/vision/<key>/` | 0.7 to 17.5 GB |
| Voice, speech input | `models/tts/kokoro/`, faster-whisper | 340 MB, 464 MB |

```bash
.venv/bin/python -m eli.core.model_download --list      # what there is
.venv/bin/python -m eli.core.model_download --auto      # the recommended chat model and the embedder
.venv/bin/python -m eli.core.model_download --choose    # choose chat, vision and memory
.venv/bin/python -m eli.runtime.voice_assets            # the voice
```

Each model's licence is in `models/MODEL_LICENSES.md`. A model that fits the card answers quickest; a mixture of experts
can keep its experts in the computer's memory. The list says where each would run on yours.

## Where your data is

An installed app keeps it outside the program, so an update leaves it alone: `~/.local/share/ELI_v3` on Linux,
`~/Library/Application Support/ELI_v3` on a Mac, `%LOCALAPPDATA%\ELI_v3` on Windows. From source it is in ELI's own
folder: `artifacts/`, `config/` and `models/`. `--fresh-start` empties an installed app's data.

## Optional

- **Training** uses `peft`, `datasets` and, on NVIDIA cards, `bitsandbytes`, which lets a smaller card train. They come with
  an install from source.
- **Plugins** are checked by ELI itself, and also by ClamAV (`clamscan`) and YARA (`yara-python`, with rules in
  `plugin_yara_rules.yar` in the config folder) where they are installed. ELI says when they are not.
- **MCP servers** are programs of their own; most need `npx` (Node.js) or `uvx` (uv). ELI says which is missing.
