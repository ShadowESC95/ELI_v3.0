# Third-Party Notices — ELI v3

ELI (© 2026 Jason Fitzgibbon Bridgeman, GitHub: ShadowESC95, clearbuild.tech@proton.me) is proprietary software licensed under
the **ELI End User Licence Agreement** (see `LICENSE` and `COMMERCIAL_EULA.md`). This file lists
**third-party** components used at runtime or shipped in release packages,
with their licenses. It accompanies every build, portable tarball, wheel and sdist, and source
checkout. Each build also carries every component's own licence and notice files in its
**`THIRD_PARTY_LICENSES/`** folder (see *Each component's own licence files* below).

> **LGPL note:** PySide6 and some other components are LGPL-licensed. Each stays a separate file in
> every build that you may change or replace with your own version (*Replacing an LGPL component*
> below), the EULA lets you reverse-engineer ELI as far as you need to debug such a change (§7), and
> the directions to their source are in *Source code of the LGPL components* below. If you
> redistribute ELI binaries (only the copyright holder may do so under the EULA), you must comply with
> the LGPL's source and relink requirements for those components.
>
> **GPL note:** no release carries a package under the GPL. ELI's voice is Kokoro-82M
> (Apache-2.0), with misaki (Apache-2.0) for its phonemes, installed without misaki's
> espeak-ng fallback: neither **piper-tts** nor **espeak-ng** (both GPL-3.0-or-later, ELI's
> voice up to 3.0.172) is in v3 any more.
>
> **PyAutoGUI's GPL dependencies are left out.** PyAutoGUI (BSD-3-Clause), which drives
> the keyboard and mouse where no native tool does, declares **MouseInfo** (GPLv3+),
> **PyMsgBox** (GPLv3+ classifier) and, on Linux, **python3-xlib** (GPLv2). No release
> carries them: PyAutoGUI imports the first two only to offer `mouseInfo()` and its
> message boxes, which ELI never calls, and its X11 backend drives **python-xlib**
> (LGPLv2+) instead of python3-xlib. Each build takes them out after installing
> (`packaging/gpl_sources.py --leave-out`), `ELI.spec` stops a frozen build whose
> environment holds any package under the GPL, the wheelhouses are checked the same way,
> and `requirements.lock.txt` pins none of them. ELI's installers take them out of the
> environment they make as well; a `pip install` you run yourself from PyPI still fetches
> them onto your machine, as PyAutoGUI's metadata asks. A wheelhouse a release ships holds, in
> their place (and PyAV's), a placeholder wheel of metadata alone that meets the declaration, so
> an install from it works offline and fetches none of them; the installer's `--leave-out`
> removes the placeholders again.
>
> **Nor anything else a closed, paid product may not pass on.** Each package a build carries
> is sorted into a licence class (permissive, vendor terms, weak copyleft, unknown, strong
> copyleft, non-commercial) from its SPDX expression, License field, classifiers, licence file
> and the native libraries inside it (`packaging/gpl_sources.py`); `ELI.spec` stops on strong
> copyleft, non-commercial and unknown, and each build checks what it built (`--check-bundle`).
> That found and took out: **PyAV**, whose wheels link **x264 and x265 (GPL-2.0)** into their
> FFmpeg on every platform (faster-whisper declares it for opening files; ELI decodes audio
> itself); SpeechRecognition's **FLAC programs (GPL-2.0)**; **GNU Readline (GPL-3.0)** and
> **Berkeley DB 5.3 (Sleepycat)**, which the Linux build took from its build machine (Python's
> `readline` module, and Ubuntu's PortAudio through JACK); **OpenCV on macOS**, whose wheels
> link a GPL FFmpeg; openWakeWord's **non-commercial wake-word models**; Coqui **XTTS-v2**
> (non-commercial model) and **Chatterbox** (pykakasi, GPL-3.0).

---

## Each component's own licence files (`THIRD_PARTY_LICENSES/`)

MIT, BSD and similar licences ask for their copyright and permission notice to go with every copy;
Apache-2.0 for its licence and the project's NOTICE file; the LGPL for its text and the GPL's. Every
frozen build carries a **`THIRD_PARTY_LICENSES/`** folder (Windows and Linux: `_internal/THIRD_PARTY_LICENSES/`
inside the app's folder, in the AppImage under `usr/app/`; macOS: `ELI.app/Contents/Resources/THIRD_PARTY_LICENSES/`),
and **`INDEX.md`** in it lists every component the build carries: its version and licence, which of the
build's files it is, where its text came from, and the folder holding its files.

`ELI.spec` writes it from what the build actually collected (`packaging/gpl_sources.py`,
`carried_components`): each file is traced to the installed package that holds it, the Python runtime,
a library from the build machine, or a library a wheel copied in from another project, and each
component goes with the licence, copyright and notice files it carries itself. A package that carries
none gets its source's (that version's sdist on PyPI, checked against PyPI's sha256, or its repository at
the version's tag); one under a licence whose text names no holder (Qt for Python's LGPL) gets that
licence's published text. A library copied into a wheel (OpenBLAS, the GCC runtime, libquadmath, OpenSSL,
X.Org, PCRE...) that its package's notices do not name goes with the texts stored in
`packaging/notices/` (each with its source in `SOURCES.md`), or the build machine's copyright file for the
same library. **A component whose notices cannot be found stops the build.** The GPU packs the build
carries are listed with what is inside them, and every wheelhouse a release ships has its own
`THIRD_PARTY_LICENSES/` beside the wheels (`--check-wheels`), with the same rule.

---

## Source code of the GPL components

The release builds carry these packages under the GPL, at the versions in
`requirements.lock.txt`: none. Should one ever be added, its exact source, at the versions a
release carries, is attached to that release on GitHub as
**`ELI_v3-<version>-gpl-sources.tar.gz`**, next to the binaries: each package's source
distribution from PyPI (checked against PyPI's digest), the project's repository at the
version's tag where the sdist leaves out the build files of a compiled part, and what a
package's build fetches, listed with where each came from in the `SOURCES.md` inside, which
says so plainly when the builds carry no package under the GPL (as now).
`packaging/gpl_sources.py` makes it in the release workflow, from the packages the build
installed. The build's own tools are not among them: PyInstaller, whose bootloader every
frozen app starts through, is under the GPL with an exception that lets the bootloader go with
any program, and nothing of it is owed.

---

## Source code of the LGPL components

The release builds also carry packages under the LGPL: **PySide6** with
**PySide6_Essentials**, **PySide6_Addons** and **shiboken6** (Qt for Python), the **Qt**
libraries inside those wheels, **zeroconf**, **python-xlib**, **num2words** (misaki's numbers
as words, LGPL-2.1), and any other LGPL package the build installs. Their source is not attached. GPL-3.0 section 6(d), which LGPL-3.0 section 4
applies, lets it be offered from another server when clear directions next to the object
code say where: **`LGPL_SOURCES.md`**, inside `ELI_v3-<version>-gpl-sources.tar.gz` next to
the binaries on each release, names each of those packages, the version the builds carry
and the address of that version's source (its sdist on PyPI with its sha256, or the source
archive its project publishes, and Qt's source at the Qt version the wheels carry), and each
native LGPL library inside the AppImage's bundle: FFmpeg, Qt 5 and libsndfile inside permissive
wheels, at the version each library reports, and the libraries the build machine gave it, by their
Ubuntu source package. `packaging/gpl_sources.py` writes it in the release workflow from the packages
the build installed and the bundle it built; an address PyPI does not list is used only once it
answers, and a build with a package or library whose source it cannot find is not released.

---

## Core Python dependencies (`pip install -e .`; `.[full]` adds the inference engine and image generation)

| Component | License | Notes |
|---|---|---|
| **PySide6** (Qt GUI) | LGPL-3.0 | Canonical Qt binding for packaged ELI |
| **llama-cpp-python** | MIT | GGUF inference; built with llama.cpp (MIT; libmtmd compiles in xxHash, BSD-2-Clause) v1.1.1 by `packaging/llama_source.py` as 0.3.38.4, whose wheel carries llama.cpp's `LICENSE`, `AUTHORS` and the licences of what it compiles in. On an Intel Mac it holds **MoltenVK** (Apache-2.0) |
| **faiss-cpu** | MIT | Vector memory index |
| **faster-whisper** (+ ctranslate2, tokenizers) | MIT | Local speech-to-text. It declares **PyAV**, which no release carries and no installer keeps: PyAV's wheels (BSD-3-Clause) link **x264 and x265 (GPL-2.0)** into their FFmpeg on every platform. ELI decodes a recording itself (WAV, FLAC, Ogg, MP3 through libsndfile; anything else through the system's own `ffmpeg` program when it has one) and hands faster-whisper the samples |
| **SpeechRecognition** | BSD-3-Clause; its package also holds **FLAC encoder programs (GPL-2.0)** and CMU Sphinx's English model (BSD-style) | The microphone and the end of a phrase. The FLAC programs run only for its online recognisers, which ELI never calls; every build, wheelhouse and installer leaves them out (`packaging/gpl_sources.py`, LEFT_OUT_FILES) |
| **onnxruntime** | MIT | Runs the Kokoro voice (text to speech) |
| **misaki** | Apache-2.0 | Kokoro's text to phonemes; installed **without** its `[en]` extra (espeakng-loader, phonemizer-fork: GPL) |
| **spaCy** (+ thinc, srsly, cymem, preshed, murmurhash, blis, wasabi, weasel, confection, catalogue) | MIT / BSD | misaki's English tagger |
| **num2words** | LGPL-2.1 | misaki's numbers as words (pure Python; see the LGPL section) |
| **python-crfsuite** | MIT (CRFsuite: BSD) | Guesses words misaki's dictionaries lack (with gruut's English model, below) |
| **langdetect** (+ six) | Apache-2.0 (six: MIT) | The language of a reply in the Latin script (`eli/perception/reply_language.py`) |
| **jieba**, **pypinyin**, **cn2an** (+ proces), **ordered-set** | MIT | misaki's Chinese G2P for Kokoro's Mandarin voices |
| **FastAPI** / **Starlette** / **uvicorn** | MIT | Web server |
| **paho-mqtt** | EPL-2.0 OR EDL-1.0 (used under EDL-1.0, a BSD-3-Clause licence) | MQTT device server |
| **soundfile** | BSD-3-Clause; its wheels carry **libsndfile** (LGPL-2.1) with its codecs (libogg, libvorbis, libFLAC, libopus: BSD; libmpg123, libmp3lame: LGPL) | Reading and writing sound files |
| **pyttsx3**, **certifi**, **tqdm** | MPL-2.0 (tqdm: MPL-2.0 AND MIT) | System voices, CA certificates, progress bars; unmodified files |
| **zeroconf** | LGPL-2.1+ | mDNS discovery |
| **opencv-python** (Linux and Windows only) | Apache-2.0; its wheels carry FFmpeg built under the **LGPL-2.1** and, on Linux, Qt 5 (**LGPL-3.0**) | Gaze cursor. Not installed or bundled on macOS, where its wheels (and the headless ones) link an FFmpeg with **x264 and x265 (GPL)** into cv2 |
| **playwright** | Apache-2.0 | Browser automation plugin |
| **bleak** | MIT | Bluetooth discovery |
| **openwakeword** | Apache-2.0 code; the **pre-trained models in its package are CC BY-NC-SA 4.0** (non-commercial), per its own licence note | Wake word. Its code runs ELI's own two feature models (`eli/perception/wake_features/`: Google's speech_embedding/1, Apache-2.0, converted from Google's release, and ELI's log-mel frontend) and ELI trains its own detector head; every build, wheelhouse and installer leaves all the package's model files out (`packaging/gpl_sources.py`, LEFT_OUT_FILES) |
| **pychromecast**, **androidtv**, **pyatv** | MIT | Device drivers (Chromecast, Fire TV / Android TV, Apple TV / AirPlay) |
| **adb-shell** | Apache-2.0 | Fire TV / Android TV pairing |
| **PyAutoGUI** | BSD-3-Clause | Keyboard and mouse where no native tool does; its GPL dependencies are left out (see the GPL note above) |
| **python-xlib** | LGPLv2+ | The Xlib PyAutoGUI drives on Linux |
| **yara-python** | Apache-2.0 | The plugin scanner's YARA engine (the user's own rules) |
| **numpy**, **Pillow**, **requests**, **pydantic**, etc. | BSD/MIT/Apache-2.0 | See installed package metadata |

Full pinned versions: `requirements-full.txt`, `requirements.lock.txt`.

---

## Replacing an LGPL component

Every LGPL component stays a separate file you may change or replace with your own version of the same
release (a library must keep its interface, a build of the same version is the safe choice):

| What | Windows (`ELI\_internal\`) and Linux (`_internal/`) | macOS (`ELI.app/Contents/`) |
|---|---|---|
| LGPL Python packages (PySide6's and shiboken6's Python, zeroconf, python-xlib, num2words) | plain `.py` files in `_internal/<package>/` (never compiled into the program's archive: `ELI.spec` stops a build that would) | `Resources/<package>/` |
| Qt (inside PySide6) | `_internal\PySide6\Qt6*.dll`; Linux `_internal/PySide6/Qt/lib/libQt6*.so.6` | `Frameworks/PySide6/Qt/lib/Qt*.framework` |
| FFmpeg and Qt 5 inside OpenCV (Linux, Windows) | Linux `_internal/opencv_python.libs/`; Windows `_internal\cv2\opencv_videoio_ffmpeg*.dll` | not carried |
| libsndfile (inside soundfile) | `_internal/_soundfile_data/` | `Frameworks/_soundfile_data/` |
| libquadmath (inside numpy, scipy; faiss on Linux) | Linux `_internal/numpy.libs/`, `scipy.libs/`, `faiss_cpu.libs/` | `Frameworks/numpy/.dylibs/`, `Frameworks/scipy/.dylibs/` |
| Libraries from the Linux build machine (GLib, alsa-lib...) | `_internal/` | not carried |

The AppImage is a compressed image: `./ELI_v3-<version>-x86_64.AppImage --appimage-extract`, change the
files under `squashfs-root/usr/app/_internal/`, and run `squashfs-root/AppRun`. On macOS a changed file
breaks the app's ad-hoc signature: sign it again with `codesign --force --deep --sign - ELI.app`. A
Windows install is the same folder as the portable zip (`ELI\_internal\`).

---

## Weak copyleft kept, and why that is fine

These are under the LGPL, the MPL or the EPL, which let a closed program use them as long as they stay
separate, replaceable files (a Python package, a shared library loaded at run time) and their source is
offered: none is changed, linked statically into ELI's code or merged into it.

- **LGPL Python packages** (whole packages as plain files, replaceable in place; directions to each one's source in
  `LGPL_SOURCES.md` on every release): PySide6, PySide6_Essentials, PySide6_Addons and shiboken6 (Qt for
  Python, LGPL-3.0, with the Qt libraries inside them), zeroconf (LGPL-2.1+), python-xlib (LGPL-2.1+,
  Linux), num2words (LGPL-2.1); soxr (LGPL-2.1) only in Qwen3-TTS's own runtime, never in a release.
- **LGPL shared libraries inside permissive wheels**: opencv-python's FFmpeg (LGPL-2.1) and, on Linux, Qt 5
  (LGPL-3.0); soundfile's libsndfile (LGPL-2.1, with mpg123 and LAME compiled in); GCC's libquadmath
  (LGPL-2.1) inside numpy's and scipy's Linux and macOS wheels and faiss-cpu's Linux wheel. `LGPL_SOURCES.md` lists
  each at the version the library itself reports (FFmpeg's `av_version_info`, libsndfile's
  `sf_version_string`, Qt's own file name) with that version's source (`NATIVE_LIBRARIES` in
  `packaging/gpl_sources.py`, read from the AppImage's bundle). The wheels' copies of libquadmath are
  stripped of the GCC release that built them, so its line gives the library's own number and
  libquadmath's source in GCC's repository (gcc.gnu.org, or GCC's own mirror on GitHub).
- **LGPL system libraries** the Linux AppImage takes from its Ubuntu build machine (GLib, alsa-lib,
  libgcrypt, libgpg-error, libsystemd, libquadmath and any other whose package's copyright names the LGPL
  or the GPL): `LGPL_SOURCES.md` lists each Ubuntu source package at the version the build machine had,
  with Ubuntu's page for that version's source (found by dpkg, not by a list).
- **MPL-2.0 files** (certifi, tqdm, pyttsx3): file-level copyleft, kept as their own unmodified files.

## Vendor runtimes (their own licence lets an application carry them)

- The **CUDA runtime** libraries (`cudart`, `cublas`, `cublasLt`) are in no release and in no GPU pack
  (`.github/workflows/gpu-packs.yml`). When a CUDA pack is installed on a machine with an NVIDIA GPU
  (the installer, the model load screen or `ELI --install-gpu-pack`), `eli_gpu_pack.py` downloads them
  on that machine from NVIDIA's own wheels on PyPI (`nvidia-cuda-runtime-cu12`, `nvidia-cublas-cu12`),
  at the CUDA version the pack was built with, under NVIDIA's terms for those wheels, and keeps the
  licence each wheel carries beside the libraries (`nvidia-cuda-runtime-cu12-<version>.License.txt`). The release
  builds' own Python environments carry no NVIDIA package (the Linux build fails on an `nvidia-*` wheel).
- The **Microsoft Visual C++ runtime** DLLs in the Windows build and its installer's `vc_redist`:
  Microsoft's redistributable code.

---

## Optional extras (built for, or chosen by, the machine's GPU)

| Component | License | Used for |
|---|---|---|
| **diffusers**, **accelerate**, **safetensors** | Apache-2.0 | Local image generation |
| **qwen-tts** 0.1.1 + PyTorch, in Qwen3-TTS's own runtime | Apache-2.0 / BSD | The GPU voice: Qwen3-TTS natural voices and voice cloning. Not in the release builds and not in ELI's environment: on a machine whose GPU has room ELI fetches a pinned **uv** (Astral, MIT or Apache-2.0) and makes a runtime with its own Python, PyTorch for the card's CUDA, transformers 4.57.3, accelerate 1.12.0, librosa, soundfile, torchaudio, sox (Python wrapper, BSD), einops and onnxruntime, all permissive but **soxr** (LGPL-2.1), and qwen-tts without its demo's gradio (`eli/perception/qwen3_runtime.py`) |

---

## Native / system dependencies (not bundled)

Installed by `install.sh` or the OS package manager as needed:

- **CUDA / Vulkan / Metal** — GPU drivers (vendor terms)
- **ffmpeg**, **pandoc**, **LibreOffice** — system packages (various OSS licenses)
- **Graphviz** (EPL-1.0) — draws the diagrams in replies and documents (`eli/runtime/graphs.py`). ELI runs its
  `dot` program, unchanged, as a program of its own, with file loading off; it is never linked into ELI or
  carried in a release. The installers add it from the system's packages (winget on Windows, Homebrew on
  macOS); its source is at https://gitlab.com/graphviz/graphviz
- The operating system's own speech voices (`sys:` voices through pyttsx3, MPL-2.0: SAPI on
  Windows, NSSpeech on macOS, a system-installed espeak on Linux) are used only when one is
  chosen; ELI ships none of them

---

## Do not ship in official builds

| Component | License | Reason |
|---|---|---|
| **PyQt6 / PyQt5** | GPL-3.0 | Would copyleft shipped binaries |
| **QScintilla** (with PyQt) | GPL | Optional dev UI only |
| **MouseInfo**, **PyMsgBox**, **python3-xlib** | GPL | PyAutoGUI declares them; ELI never uses what needs them, and python-xlib (LGPL) is the Xlib it drives (see the GPL note above) |
| **PyAV** (`av`) | BSD-3-Clause, with **x264 and x265 (GPL-2.0)** linked into its FFmpeg | faster-whisper declares it for opening files; ELI hands it samples it decoded itself (`packaging/gpl_sources.py`, LEFT_OUT) |
| **GNU Readline**, **Berkeley DB**, any library or program under the GPL | GPL-3.0, Sleepycat | What a Linux build machine would add: `ELI.spec` leaves Python's `readline` module out, the Linux build compiles PyAudio against a PortAudio built without JACK (which links Berkeley DB), and every build's `--check-bundle` step stops on such a library or program (`NATIVE_LIBRARIES`) |
| **opencv-python** on macOS | Apache-2.0, with **x264, x265 and other GPL parts** in the FFmpeg its macOS wheels link into cv2 | Not installed or bundled on macOS (the gaze cursor says why); its Linux and Windows wheels carry an LGPL FFmpeg |
| **coqui-tts** (XTTS-v2) | MPL-2.0 code; the model is under the **Coqui Public Model License** (non-commercial) | No engine of v3: ELI agreed to that licence for the user and fetched the model |
| **chatterbox-tts** | MIT, but it brings **pykakasi (GPL-3.0)** | No extra and no engine of v3 |
| openWakeWord's **pre-trained models**, its feature models among them | CC BY-NC-SA 4.0 | Left out of every build, wheelhouse and install (`LEFT_OUT_FILES`); ELI ships its own feature models |
| SpeechRecognition's **FLAC programs** | GPL-2.0 | Left out of every build, wheelhouse and install (`LEFT_OUT_FILES`) |

Experimental trees under `experimental/` may reference PyQt6 — they are **not**
part of the supported release.

---

## Model and voice weights

Third-party **model and voice files** are **not** ELI code. Each one ELI bundles or fetches is named,
with its licence and source, in **`models/MODEL_LICENSES.md`**, and carries its own licence beside its
files wherever they are kept (`LICENSE.<key>.txt`, written by `eli/runtime/model_licences.py`). The
release builds carry the voice's files (Kokoro-82M, Apache-2.0; spaCy's en_core_web_sm, MIT; gruut's
English G2P model, MIT) in `tts_kokoro/`, the embedder (nomic-embed-text v1.5, Apache-2.0), the wake word's
two feature models (Google's speech_embedding/1, Apache-2.0, and ELI's own log-mel frontend), Silero's VAD (MIT, inside
faster-whisper) and CMU Sphinx's English model (BSD-2-Clause, inside SpeechRecognition). Whisper's models
(MIT) and Qwen3-TTS's weights (Apache-2.0, on a GPU machine only) are fetched on the user's machine. GGUF
chat models are downloads, never bundled in a release build; a portable package bundles a starter only
when its licence is permissive.

---

## Obtaining license texts

- A build: **`THIRD_PARTY_LICENSES/INDEX.md`** (see above) lists every component with its folder.
- PyPI packages: `pip show <package>` → **License** field; or the package's
  `LICENSE` / `METADATA` in `.venv/lib/.../site-packages/`.
- PySide6 LGPL: https://www.qt.io/licensing/
- This file is in every build, in release tarballs produced by `scripts/package_desktop_app.sh`, and in
  ELI's own wheel and sdist (`pyproject.toml`, `license-files`, checked by the release).

Questions: **clearbuild.tech@proton.me**
