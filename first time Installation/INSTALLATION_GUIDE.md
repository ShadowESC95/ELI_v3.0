# ELI v3 — Installation Guide (every OS / machine / user)

**Version:** 3.0.202  
**Release:** https://github.com/ShadowESC95/ELI_v3.0/releases/tag/v3.0.202

This guide answers: **which download, which first click, and what the wizard actually installs.**

ELI is **local-first**. Inference stays on your machine. Offline-by-default after setup; model / voice / embedder downloads are deliberate one-time steps.

---

## 0. One path

```
GitHub Releases → pick OS asset
        ↓
  Frozen?  → AppImage / ELI-Setup.exe / .dmg / zip→ELI.exe
  Source?  → ./ELI_Setup.sh  |  ELI_Setup.bat  |  ./scripts/eli_setup.sh
        ↓
  GUI wizard → install.sh | install.ps1  (once)
        ↓
  databases + the memory embedder + the Kokoro voice/Whisper + chat GGUF (+ desktop icons)
        ↓
  Launch
```

Legacy names (`INSTALL_ELI.sh`, `install_eli.sh`, `eli_one_click_setup.sh`) only **redirect** here.

---

## 1. Does the wizard install “everything” for full functionality?

**Core product — yes (each stage is retried until it is present):**

| Stage | What you get |
|-------|----------------|
| Core env | `.venv`, PySide6 (GUI), torch, **llama-cpp** matched to hardware (ELI's own build, compiled from `packaging/llama_source.py`), Python deps |
| Databases | Blank local SQLite stores |
| Memory | an **embedder** (nomic-embed-text v1.5 unless another is chosen; `model_download --aux`) |
| Voice | **Kokoro** TTS files (pinned, checksum-checked) + **Whisper** STT cache |
| Chat | A **GGUF** you choose from your hardware tier's fast, normal and large models, with where each runs here (`--auto-model`: the recommended one) — any compatible GGUF later |
| Vision | Optional: a vision model with its projector, chosen the same way (`--choose`) |
| Shortcuts | App menu / Start Menu where the OS supports it |

**Hardware policy (same on every entrypoint):**

| Hardware | Engine |
|----------|---------|
| NVIDIA | CUDA; Vulkan where the driver is too old for it |
| AMD, Intel (Arc, Iris Xe, UHD), Qualcomm, integrated graphics | Vulkan |
| Apple chip | Metal |
| Intel Mac | Vulkan |
| No graphics card | The processor |

The card is used when it gives the same answers as the processor in a short test; otherwise models run on the processor and
the installer says so.

**Best-effort (not hard-fail — may need admin / package manager):**  
OS tools such as `mpv`, `ffmpeg`, `tesseract`, `yt-dlp` (pip), clipboard/screenshot helpers. Installer tries; if the OS blocks them, features that need them show the exact install command when used.

**Not claimed as “100% on every machine”:**

- A chat model larger than your RAM/VRAM will be slow or fail to load — pick a smaller GGUF.
- Optional extras (large vision models, CUDA *toolkit* via `--install-cuda`) are opt-in; the natural voice (Qwen3-TTS) is made where the GPU has room.
- Frozen **AppImage** GPU packs are separate from portable `.venv` Vulkan builds.
- Phones/tablets are **clients** of the PC/laptop web server — not native tablet apps.
- The voice speaks American and British English and Mandarin (Kokoro). On a machine whose NVIDIA GPU has room for it beside the model, the installer also sets up Qwen3-TTS (ten languages, voice cloning; a runtime of its own, a few GB, once); elsewhere replies in other languages use your system's own voices.

So: the wizard makes **chat + memory + voice + GUI** complete and hardware-aware. It does **not** magically install every optional OS package or every optional model on every board.

---

## 2. Pick your download

| You are… | Download | First action |
|----------|----------|--------------|
| Windows, simplest | `ELI-Setup-3.0.202.exe` | Run Setup |
| Windows, unzip | `ELI_v3-*-windows-x64.zip` | `ELI\ELI.exe` |
| Windows, from the source | `*-windows-portable.zip` (packages fetched) or `*-windows-portable-full.zip` (offline) | `ELI_Setup.bat` |
| Linux, simplest | `ELI_v3-*-x86_64.AppImage` | `chmod +x` → run |
| Debian / Ubuntu | `eli-v3_*_amd64.deb` | `sudo apt install ./eli-v3_*_amd64.deb` |
| Linux, editable | `*-linux-portable.tar.gz` | `./ELI_Setup.sh` |
| macOS Apple Silicon | `*-macos-arm64.dmg` | Drag to Applications |
| macOS Intel | `*-macos-intel.dmg` | Drag to Applications |
| Clone / developer | git checkout | `./scripts/eli_setup.sh` |
| Android Termux | tree / clone | `bash scripts/install_android.sh` |

`SHA256SUMS.txt` on the release page holds the checksum of every download.

---

## 3. Step-by-step

### Linux AppImage
```bash
chmod +x ELI_v3-3.0.202-x86_64.AppImage
./ELI_v3-3.0.202-x86_64.AppImage
```

### Linux portable
```bash
tar -xzf ELI_v3.0-3.0.202-linux-portable.tar.gz
cd ELI_v3.0-3.0.202-linux-portable
chmod +x ELI_Setup.sh && ./ELI_Setup.sh
./RUN_ELI.sh
```

### Windows Setup
Run **`ELI-Setup-3.0.202.exe`**. It installs the Microsoft C++ runtime if it is missing. The desktop
shortcut is **ELI** (the Server is in the Start Menu), and a second ELI window is refused. Your data:
`%LOCALAPPDATA%\ELI_v3\`. The GPU pack (llama.cpp built for your card) is fetched by ELI at its first
launch.

**Smart App Control.** ELI's Windows builds are not code-signed yet. Where Smart App Control is on,
Windows runs a program only when it already trusts it or the program is signed, so it may refuse
ELI's programs and its inference engine; Setup's first page says so when it is on, and ELI says so
when it opens. For ELI to run there, turn Smart App Control off: Windows Security → App & browser
control → Smart App Control. Read Windows' note first: on some versions of Windows it can only be
switched on again by resetting Windows.

### macOS
Open the `.dmg`, drag ELI to Applications and open it (Metal on Apple silicon). ELI isn't notarized
yet, so macOS first says it cannot verify it: click **Done**, then **System Settings → Privacy &
Security → Open Anyway**. Allow the microphone, Screen Recording and Accessibility when asked.

### Leave the graphics card alone
```bash
ELI_INSTALL_CPU_ONLY=1 ./ELI_Setup.sh
```

---

## 4. After setup

| Goal | Action |
|------|--------|
| Desktop | `./RUN_ELI.sh` / AppImage / `ELI.exe` |
| Phone on Wi‑Fi | **Settings → Web Server** → **📱 Start (phone / Wi‑Fi)**: a QR code and a token-protected address. The web app's **Home** tab is ELI's own MQTT device server |
| Missing asset | Wizard Retry, or `python -m eli.core.model_download --aux` / `python -m eli.runtime.voice_assets` |
| Status | `python -m eli.setup --status` |

---

## 5. Troubleshooting

| Symptom | Fix |
|---------|-----|
| Windows: ELI or its engine won't start, "Bad Image" boxes, error 4551 | Smart App Control is on and ELI isn't code-signed: see **Windows Setup** above |
| macOS: "cannot verify" ELI | System Settings → Privacy & Security → **Open Anyway** |
| A model loads, but replies take minutes | The load plan's notes (in the log, and in ELI's GPU report) say where it went: with more of the model left in RAM than RAM free, it is read from the disk for every reply. Choose a smaller quantisation, a shorter context, or the **Automatic** GPU split in the start-up window |
| "split into parts and these are missing beside it" | The model is a split GGUF (`-00001-of-0000N`): download every part to the same folder |
| Memory embedder or voice files missing | The wizard retries until they are present; or `python -m eli.core.model_download --aux` / `python -m eli.runtime.voice_assets` |
| Integrated Intel graphics runs out of memory on install | The wizard's CPU policy, or the AppImage, rather than the Vulkan `install.sh` |
| Wrong `eli` command (v2 vs v3) | `bash scripts/fix_eli_shell_env.sh --yes` |
| Stale menu icon, or "Failed to change to directory …/ELI_v*-linux-portable" | The icon points at an old folder: from the new folder, `bash scripts/fix_eli_desktop_icons.sh --install`; for the AppImage, run it with `--integrate` |
| The log shows only `127.0.0.1` and a phone cannot connect | Localhost-only is the default: use **Settings → Web Server → 📱 Start (phone / Wi‑Fi)** or `--lan` for the QR code and the LAN address |
| Voice input is silent | Set your headset's microphone as the system's default recording device, and allow microphone access (macOS) |

Maintainer map: **[ELI_SCRIPT_REFERENCE.md](ELI_SCRIPT_REFERENCE.md)**.
