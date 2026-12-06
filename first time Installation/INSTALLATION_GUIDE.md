# ELI v3 — Installation Guide (every OS / machine / user)

**Version:** 3.0.186  
**Release:** https://github.com/ShadowESC95/ELI_v3.0/releases/tag/v3.0.186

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
  GUI wizard → hardware_policy → install.sh | install.ps1  (once)
        ↓
  databases + nomic + the Kokoro voice/Whisper + chat GGUF (+ desktop icons)
        ↓
  Launch
```

Legacy names (`INSTALL_ELI.sh`, `install_eli.sh`, `eli_one_click_setup.sh`) only **redirect** here.

---

## 1. Does the wizard install “everything” for full functionality?

**Core product — yes (hard-fail until present):**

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

| Hardware | Backend |
|----------|---------|
| NVIDIA | CUDA |
| AMD | ROCm → Vulkan → CPU |
| Intel Arc | Vulkan |
| Apple Silicon | Metal |
| Intel Iris Xe / UHD, ≤8 GB RAM, no discrete GPU | **CPU-only** |
| Headless / no GPU | CPU |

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
| Windows, simplest | `ELI-Setup-3.0.186.exe` | Run Setup |
| Windows, unzip | `ELI_v3-*-windows-x64.zip` | `ELI\ELI.exe` |
| Linux, simplest | `ELI_v3-*-x86_64.AppImage` | `chmod +x` → run |
| Linux, editable | `*-linux-portable.tar.gz` | `./ELI_Setup.sh` |
| macOS Apple Silicon | `*-macos-arm64.dmg` | Drag to Applications |
| Clone / developer | git checkout | `./scripts/eli_setup.sh` |
| Android Termux | tree / clone | `bash scripts/install_android.sh` |

---

## 3. Step-by-step

### Linux AppImage
```bash
chmod +x ELI_v3-3.0.186-x86_64.AppImage
./ELI_v3-3.0.186-x86_64.AppImage
```

### Linux portable
```bash
tar -xzf ELI_v3.0-3.0.186-linux-portable.tar.gz
cd ELI_v3.0-3.0.186-linux-portable
chmod +x ELI_Setup.sh && ./ELI_Setup.sh
./RUN_ELI.sh
```

### Windows Setup
Run **`ELI-Setup-3.0.186.exe`**. Desktop shortcut is **ELI only** (Server in Start Menu). A second GUI instance is refused (singleton). Data: `%LOCALAPPDATA%\ELI_v2\`.

### macOS
Open the `.dmg`, drag to Applications, launch (Metal).

### Override CPU/GPU
```bash
ELI_INSTALL_CPU_ONLY=1 ./ELI_Setup.sh
ELI_INSTALL_CPU_ONLY=0 ./ELI_Setup.sh
# or ELI_FORCE_GPU=1
```

---

## 4. After setup

| Goal | Action |
|------|--------|
| Desktop | `./RUN_ELI.sh` / AppImage / `ELI.exe` |
| Phone on Wi‑Fi | Settings → Web Server (token URL). **Home** tab = MQTT devices, not Home Assistant |
| Missing asset | Wizard Retry, or `python -m eli.core.model_download --aux` / `python -m eli.runtime.voice_assets` |
| Status | `python -m eli.setup --status` |

---

## 5. Troubleshooting

| Symptom | Fix |
|---------|-----|
| Two Windows GUIs | Use 3.0.114+ Setup; close extra; singleton blocks seconds |
| Portable dies mid-scan | Use 3.0.114+ (`_gpu_pipeline`); prefer `./ELI_Setup.sh` |
| Nomic / voice files missing | Wizard hard-fails until fixed — Retry / Fetch |
| Iris Xe OOM on install | Wizard CPU policy, or AppImage — not interactive Vulkan `install.sh` |
| Wrong `eli` / stale menu icon | 3.0.127+ auto-refreshes `.desktop` on version bump; or AppImage `--integrate` |
| “Yes” to install mpv does nothing | 3.0.119+ Phase-45 remediation confirm (first yes runs apt) |
| Check-in invents old GPU layers / denies knowing the day | 3.0.120+ continuity guard + CURRENT TIME day rule |
| “Explain why you used DATE…” returns only the date | 3.0.120+ meta-DATE questions stay CHAT |
| “just checking in / what have you been doing?” → version dump | 3.0.127+ rapport check-in stays CHAT |
| Wrong `eli` command (v2 vs v3) | `bash scripts/fix_eli_shell_env.sh --yes` |

| Big GGUF “loaded” then aborts on first decode (ctx/batch ≫ VRAM) | 3.0.127+ load probe runs when **ctx or batch** exceed smart-fit, not only GPU layers |
| Log shows only `127.0.0.1` / phone cannot connect | Localhost mode is intentional — use **Start (phone / Wi‑Fi)** or `--lan` for QR + LAN |
| Desktop / menu icon: Failed to change to directory `…/ELI_v*-linux-portable` | **Do not click the old icon** (GNOME dies on `Path=` before Exec). From the **NEW** folder: `bash scripts/fix_eli_desktop_icons.sh --install`. AppImage: `--integrate`. |
Maintainer map: **[ELI_SCRIPT_REFERENCE.md](ELI_SCRIPT_REFERENCE.md)**.
