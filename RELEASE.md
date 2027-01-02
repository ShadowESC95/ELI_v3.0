# ELI v3 — cutting a download-and-run release

> Maintainer: **ShadowESC95/ELI_v3.0** on GitHub  
> **New users:** **`first time Installation/INSTALLATION_GUIDE.md`**

Current semver: **`pyproject.toml`** → **3.0.206** (tag **`v3.0.206`**).

## 1. Build packages

**Local Linux portable:**

```bash
bash scripts/package_desktop_app.sh
# Output: dist/app_packages/ELI_v3.0-3.0.206-linux-portable.tar.gz
```

Optional full bundle (local models — very large):

```bash
bash scripts/package_desktop_app.sh --with-assets
```

## 2. What each asset is for

| Asset | Use |
|---|---|
| `ELI-Setup-<v>.exe` | Windows installer (frozen app): installs the Microsoft C++ runtime if missing; one ELI window at a time |
| `ELI_v3-<v>-windows-x64.zip` | Windows, no installer: unzip and run `ELI\ELI.exe` |
| `ELI_v3-<v>-windows-portable.zip` · `-windows-portable-full.zip` · `-windows-arm64-portable.zip` | Windows from the source: the lean zip (source and ELI's wheel) fetches its packages when installed, the `-full` one carries every package for an offline install, and the Arm64 one is for Windows on Arm (experimental) |
| `ELI_v3-<v>-macos-arm64.dmg`, `-macos-intel.dmg` | macOS 14 or later on an Apple chip (M1 or later); macOS 13.5 or later on an Intel processor (ad-hoc signed) |
| `ELI_v3-<v>-x86_64.AppImage` | Linux, double-click (frozen app) |
| `eli-v3_<v>_amd64.deb` | Debian / Ubuntu package |
| `ELI_v3.0-<v>-linux-portable.tar.gz` | Linux from the source: `./ELI_Setup.sh` runs the hardware-aware wizard |
| `eli_v3-<v>-py3-none-any.whl` · `eli_v3-<v>.tar.gz` | The Python wheel and source distribution |
| `ELI_v3-<v>-wheelhouse.tar.gz` · `-wheelhouse-arm64.tar.gz` | Every dependency as a wheel, for installing with no network; the Arm64 one for Windows on Arm (`WHEELHOUSE*.txt` list them) |
| `ELI_v3-<v>-gpl-sources.tar.gz` | Where the source of each (L)GPL component the builds carry is |
| `SHA256SUMS.txt` | The SHA-256 of every asset |
| `RELEASE_NOTES.md` | What the release changed |

**One installer:** `./ELI_Setup.sh` / `ELI_Setup.bat` / `ELI-Setup-*.exe` → GUI wizard → one `install.sh`/`install.ps1`, which picks the engine for this computer's card. Core stages (environment, database, the memory embedder, voice, a chat model) are retried until present; OS tools (mpv, tesseract, …) are best-effort. The GPU pack (llama.cpp built for the card) is fetched by ELI at first launch, not by the installer.

## 3. Tag and publish

```bash
git tag v<version> && git push origin v<version>     # <version>: pyproject.toml's
```

The tag is refused unless `full-suite`, `cross-platform-smoke` and `installer-smoke` each passed on
that commit; start any that did not run with `gh workflow run <name>.yml --ref main`, and run the
release once by hand first (`gh workflow run release.yml --ref main`, a dry run that publishes nothing).

Activate a paid license when prompted (v3 only). **Most-tested path:** Linux x86_64 + NVIDIA; every release also builds and self-tests the Windows, macOS and Linux packages (see [docs/RELEASE_PIPELINE.md](docs/RELEASE_PIPELINE.md)).
