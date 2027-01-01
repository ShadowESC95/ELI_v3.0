# ELI v3 — public launch copy-paste

> **Current release: v3.0.204.** What it changed is in its notes on the release page.

## Links (share these)

- **Repo:** https://github.com/ShadowESC95/ELI_v3.0
- **Release v3.0.204:** https://github.com/ShadowESC95/ELI_v3.0/releases/tag/v3.0.204
- **Mobile companion (optional):** [`clients/mobile/README.md`](../clients/mobile/README.md)
- **License:** proprietary — the [ELI End User Licence Agreement](../COMMERCIAL_EULA.md) (paid, one-time purchase)

## Easiest install — Linux

```bash
# AppImage (recommended)
wget https://github.com/ShadowESC95/ELI_v3.0/releases/download/v3.0.204/ELI_v3-3.0.204-x86_64.AppImage
chmod +x ELI_v3-3.0.204-x86_64.AppImage
./ELI_v3-3.0.204-x86_64.AppImage
```

```bash
# Portable tarball (source + voices)
wget https://github.com/ShadowESC95/ELI_v3.0/releases/download/v3.0.204/ELI_v3.0-3.0.204-linux-portable.tar.gz
tar -xzf ELI_v3.0-3.0.204-linux-portable.tar.gz && cd ELI_v3.0-3.0.204-linux-portable
chmod +x ELI_Setup.sh && ./ELI_Setup.sh
```

**Requires:** Linux x86_64 (glibc). NVIDIA GPU recommended; AMD Vulkan and CPU-only supported.

**Phone / tablet (LAN):** after install, run `./scripts/eli_serve.sh --lan` (add `--https` for
mobile-browser mic). Optional native shell: build or sideload from `clients/mobile/` — still a
thin client; inference stays on this PC.

## Easiest install — Windows

1. Download `ELI-Setup-3.0.204.exe` or `ELI_v3-3.0.204-windows-x64.zip` from the release page
2. Install or extract → run **ELI**. ELI isn't code-signed yet: where **Smart App Control** is on,
   Windows may refuse its programs (Setup warns on its first page, and ELI says so when it opens);
   it has to be off for ELI to run there (Windows Security → App & browser control → Smart App
   Control; on some versions of Windows it can only be switched back on by resetting Windows)
3. Set your headset **Chat** mic as the default recording device if voice input is silent

## Easiest install — macOS

1. Download `ELI_v3-3.0.204-macos-arm64.dmg` for a Mac with an Apple chip, or the `-macos-intel.dmg` for an Intel one
   (Apple menu → About This Mac says "Chip" or "Processor")
2. Drag to Applications and open it; macOS says it cannot verify ELI (not notarized): click Done, then
   System Settings → Privacy & Security → Open Anyway
3. Grant mic access when prompted; AirPods work when set as system input

## Hacker News / Reddit one-liner

> **ELI v3.0.204.** Local-first AI assistant: GGUF models on your own GPU or CPU, voice, memory, tools and a desktop GUI, offline by default; optional mobile LAN companion. https://github.com/ShadowESC95/ELI_v3.0/releases/tag/v3.0.204

## What to say it is

ELI is a **local cognitive assistant**: chat, voice, memory, tools, and a desktop GUI — powered by GGUF models on your GPU/CPU. Not a ChatGPT wrapper; the full stack runs on your hardware.

## Honest limits (say these upfront)

- Best human-run-tested: **Linux + NVIDIA**; Windows and macOS are checked on every release by CI builds and smoke tests, with less use on real hardware
- **Mobile companion** does not run the model on the phone — it connects to ELI on your PC over LAN
