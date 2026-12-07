ELI v3 release artifacts (organised copy)

Use these folders by target platform (<version> is the release, such as 3.0.186):

Windows/
  ELI-Setup-<version>.exe               Run it (the simplest way)
  ELI_v3-<version>-windows-x64.zip      Unzip, then run ELI\ELI.exe
  ELI_v3-<version>-windows-portable.zip From the source: extract, then run ELI_Setup.bat
  (Not code-signed yet: where Smart App Control is on, Windows may refuse ELI; see the README.)

Linux/
  ELI_v3-<version>-x86_64.AppImage      chmod +x it and run it
  eli-v3_<version>_amd64.deb            sudo apt install ./eli-v3_<version>_amd64.deb
  (Up to 3.0.171 the package was named eli-mkxi; installing eli-v3 replaces it.)
  ELI_v3.0-<version>-linux-portable.tar.gz
                                        Extract, then ./ELI_Setup.sh and ./RUN_ELI.sh
  (Best tested on Linux x86_64 + NVIDIA.)

macOS/
  ELI_v3-<version>-macos-arm64.dmg      Open it and drag ELI to Applications; the first time,
                                        System Settings -> Privacy & Security -> Open Anyway

Python/
  eli_v3-<version>-py3-none-any.whl
  python -m pip install eli_v3-<version>-py3-none-any.whl

Models and voice/
  Not in the release files. ELI's model chooser downloads the chat, vision and memory models for
  your hardware from their makers or unsloth on Hugging Face, each pinned to a revision and checked by
  its SHA-256 (python -m eli.core.model_download --choose); the Kokoro voice is fetched the same way
  on install or first use. Their licences are in models/MODEL_LICENSES.md.

Checksums/
  SHA256SUMS.txt on the release page
