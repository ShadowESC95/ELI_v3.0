# Licence texts the builds carry for components that bring none

`packaging/gpl_sources.py` writes `THIRD_PARTY_LICENSES/` into every frozen build and wheelhouse from
the licence and notice files each component carries itself. These are the texts it supplies when a
component carries none of its own and its source has none to fetch, each as published at the address
below. They are not changed.

| File | What it is | Fetched from |
|---|---|---|
| `LGPL-3.0-only.txt` | GNU LGPL 3.0 | https://www.gnu.org/licenses/lgpl-3.0.txt |
| `GPL-3.0-only.txt` | GNU GPL 3.0, which LGPL 3.0 is a set of additional permissions to | https://www.gnu.org/licenses/gpl-3.0.txt |
| `LGPL-2.1-only.txt` | GNU LGPL 2.1 | https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt |
| `Apache-2.0.txt` | Apache License 2.0 | https://www.apache.org/licenses/LICENSE-2.0.txt |
| `MPL-2.0.txt` | Mozilla Public License 2.0 | https://www.mozilla.org/media/MPL/2.0/index.txt |
| `gcc-runtime/COPYING.RUNTIME` | GCC Runtime Library Exception 3.1 (libgcc_s, libgomp, libgfortran, libstdc++) | https://raw.githubusercontent.com/gcc-mirror/gcc/releases/gcc-14.2.0/COPYING.RUNTIME |
| `openblas/LICENSE` | OpenBLAS (BSD-3-Clause) | https://raw.githubusercontent.com/OpenMathLib/OpenBLAS/v0.3.30/LICENSE |
| `zlib/LICENSE` | zlib (Zlib), inside the Python runtime the builds carry (its `zlib` module, which Python's own licence does not name) | https://raw.githubusercontent.com/madler/zlib/v1.3.1/LICENSE |
| `portaudio/LICENSE.txt` | PortAudio (MIT), which the Linux build compiles for PyAudio | `portaudio/LICENSE.txt` in https://files.portaudio.com/archives/pa_stable_v190700_20210406.tgz (the archive release.yml builds, sha256 47efbf42…2def) |
| `openssl-1.1/LICENSE` | OpenSSL 1.1 (OpenSSL and SSLeay licences) | https://raw.githubusercontent.com/openssl/openssl/OpenSSL_1_1_1w/LICENSE |
| `openssl-3/LICENSE.txt` | OpenSSL 3 (Apache-2.0) | https://raw.githubusercontent.com/openssl/openssl/openssl-3.0.0/LICENSE.txt |
| `llvm-openmp/LICENSE.TXT` | LLVM's OpenMP runtime, libomp (Apache-2.0 with LLVM Exceptions) | https://raw.githubusercontent.com/llvm/llvm-project/llvmorg-19.1.0/openmp/LICENSE.TXT |
| `intel-openmp/LICENSE.txt` | Intel's OpenMP runtime, libiomp5 (Intel End User License Agreement for Developer Tools, under which it is a redistributable), inside ctranslate2 on Windows and Intel Macs | `intel_openmp-2023.2.0.dist-info/LICENSE.txt` in https://pypi.org/project/intel-openmp/2023.2.0/ (the same build as the one ctranslate2 4.7.1 carries: 5.0.20230428) |
| `intel-openmp/third-party-programs.txt` | what Intel's OpenMP runtime itself holds from others | `data/licensing/compiler/openmp/third-party-programs.txt` in the same package |
| `intel-onemkl/LICENSE.txt` | Intel oneMKL (Intel Simplified Software License), compiled into ctranslate2's x86-64 builds | `mkl-2023.2.0.dist-info/LICENSE.txt` in https://pypi.org/project/mkl/2023.2.0/ |
| `xiph/libogg-COPYING` | libogg 1.3.6 (BSD-3-Clause), built into soundfile's libsndfile | https://raw.githubusercontent.com/xiph/ogg/v1.3.6/COPYING |
| `xiph/libvorbis-COPYING` | libvorbis 1.3.7 (BSD-3-Clause), built into soundfile's libsndfile | https://raw.githubusercontent.com/xiph/vorbis/v1.3.7/COPYING |
| `xiph/flac-COPYING.Xiph` | libFLAC 1.5.0 (BSD-3-Clause), built into soundfile's libsndfile | https://raw.githubusercontent.com/xiph/flac/1.5.0/COPYING.Xiph |
| `xiph/opus-COPYING` | Opus 1.5.2 (BSD-3-Clause), built into soundfile's libsndfile | https://raw.githubusercontent.com/xiph/opus/v1.5.2/COPYING |
