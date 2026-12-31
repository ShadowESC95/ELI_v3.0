# ELI v3.0 — New User Installation Guide

> One hardware-aware GUI wizard.  
> Releases: https://github.com/ShadowESC95/ELI_v3.0/releases/tag/v3.0.203  
> Full guide: **`first time Installation/INSTALLATION_GUIDE.md`**

**Version:** 3.0.203

**The apps** (`.exe`, Windows zip, `.dmg`, AppImage) hold everything but two things, which they offer
on the first start: the graphics engine for your card and a chat model that fits your memory.

Env + llama-cpp (CPU/CUDA/Vulkan/Metal by hardware; on the portable Linux package and a git clone, ELI's own pinned build compiled from `packaging/llama_source.py`, which needs a connection to github.com once) + databases + **nomic** + **Kokoro/Whisper** + starter **chat GGUF**. Those stages **hard-fail** until present. Desktop shortcuts where supported. OS extras (mpv, OCR, …) are best-effort.

## Pick a package

| Package | First click |
|---------|-------------|
| AppImage (Linux) | `chmod +x` → run |
| `ELI-Setup-*.exe` (Windows) | Run Setup |
| Frozen Windows zip | `ELI\ELI.exe` |
| `.dmg` (macOS) | Applications |
| Portable Linux | `./ELI_Setup.sh` |
| Git clone | `./scripts/eli_setup.sh` |

## Windows note

Desktop icon is **ELI only**. Server is Start Menu only. Second GUI instance is blocked.

## Phone / tablet

Use Settings → Web Server on the host PC. **Home** tab = MQTT devices (not Home Assistant).
