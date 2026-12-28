"""One llama.cpp build per process, on every OS.

A release crashed on launch wherever a GPU pack was installed:
  libllama.so: undefined symbol: ggml_rope_set_offset
The release resolved "llama-cpp-python>=0.2" to the newest upstream (0.3.36,
published 2026-10-01) while the GPU packs were built at 0.3.35. A pack and the
bundled runtime share native library names, so once one libggml is loaded it
serves both. Then the failed activation deleted the pack's verified marker.

Fixed at both ends: releases pin the bundled version to the packs', and at runtime
a pack is only activated, accepted as installed, or downloaded when it is the
bundled runtime's exact version.
"""
import json
import re
import sys
import types
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONSTRAINTS = ROOT / "packaging" / "llama_cpp_constraints.txt"


def _pinned() -> str:
    pins = re.findall(r"^llama-cpp-python==(\S+)\s*$", CONSTRAINTS.read_text(), re.M)
    assert len(pins) == 1, pins
    return pins[0]


# ── the pin, everywhere it has to agree ──────────────────────────────────────

def test_release_builds_install_the_pinned_runtime():
    wf = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
    assert any(f.endswith("/packaging/llama_cpp_constraints.txt") for f in wf["env"]["PIP_CONSTRAINT"].split())


def test_release_builds_keep_to_the_lock_and_every_job_writes_it_before_pip():
    """2.5.11's bundle took the newest PyAV, which refuses an argument faster-whisper 1.2.1 passes:
    every transcription in the packaged app failed. The build now installs under the lock."""
    wf = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())
    files = wf["env"]["PIP_CONSTRAINT"].split()
    # absolute: one step builds from a clean export of the committed tree, where this file is not
    assert "${{github.workspace}}/.build-constraints/lock.txt" in files
    for name, job in wf["jobs"].items():
        runs = [str(step.get("run") or "") for step in job.get("steps", [])]
        uses_pip = [i for i, r in enumerate(runs) if "pip " in r or "build_packages.sh" in r]
        if not uses_pip:
            continue
        writes = [i for i, r in enumerate(runs) if "lock_constraints.py .build-constraints/lock.txt" in r]
        assert writes and writes[0] < uses_pip[0], f"{name} runs pip before the lock constraints are written"


def test_the_lock_constraints_leave_out_only_what_the_build_tools_do_not_allow(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("lock_constraints", ROOT / "packaging" / "lock_constraints.py")
    lc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lc)
    lock = tmp_path / "lock.txt"
    lock.write_text('av==17.0.1\nsetuptools==81.0.0\nPillow==11.0.0\ncomtypes==1.4.17 ; sys_platform == "win32"\n')
    build = tmp_path / "build.txt"
    build.write_text("# tools\npyinstaller>=6.13,<7\nsetuptools>=70,<81\nPillow>=10.0\n")
    assert lc.constraints(lock, build) == ["av==17.0.1", "Pillow==11.0.0", 'comtypes==1.4.17 ; sys_platform == "win32"']
    real = lc.constraints(ROOT / "requirements.lock.txt", ROOT / "requirements-build.txt")
    assert any(x.startswith("faster-whisper==") for x in real) and not any(x.startswith("setuptools==") for x in real)
    # PyAV, whose version 18 broke faster-whisper 1.2.1, is in no build any more (its FFmpeg holds x264,
    # under the GPL: packaging/gpl_sources.py, LEFT_OUT), so the lock holds no pin of it
    assert not any(x.startswith("av==") for x in real)


@pytest.mark.parametrize("path", [".github/workflows/release.yml"])
def test_the_runtime_goes_in_before_the_extra_that_asks_for_it(path):
    """Held to a version PyPI does not have, the llm extra only finds it already installed."""
    lines = (ROOT / path).read_text().splitlines()
    source = [i for i, line in enumerate(lines) if 'llama_src="$(python packaging/llama_source.py)"' in line]
    extras = [i for i, line in enumerate(lines) if "REQUIRED_EXTRAS | tr" in line]
    assert len(source) == len(extras) and all(0 < e - s <= 2 for s, e in zip(source, extras))


def test_the_project_asks_for_the_pin_itself_and_nothing_else_of_llama_cpp_python():
    """The llm extra took "llama-cpp-python>=0.2": every pip route that had not installed ELI's own
    build first (an editable install's [full], the release wheel's [full]) took PyPI's newest."""
    import tomllib
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    asked = [r for reqs in [project["dependencies"], *project["optional-dependencies"].values()] for r in reqs
             if re.match(r"llama[-_]cpp[-_]python\b", r, re.I)]
    assert asked == [f"llama-cpp-python=={_pinned()}"] == project["optional-dependencies"]["llm"]


def _source_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("llama_source", ROOT / "packaging" / "llama_source.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_pin_is_not_a_version_upstream_publishes_and_every_parser_reads_it():
    """Under upstream's number an installed pack of the old build would look current and be mixed in."""
    sys.path.insert(0, str(ROOT / "packaging" / "pyinstaller"))
    import eli_gpu_pack as gp
    pin = _source_module().pinned_version()
    # upstream numbers its releases with three parts; ELI's build of one carries a fourth
    assert pin == _pinned() and len(pin.split(".")) == 4
    assert ".".join(str(n) for n in gp._ver_tuple(pin)) == pin
    assert re.fullmatch(r"\d+(?:\.\d+)+", pin)  # the wheel patterns in eli_gpu_pack stop at anything else


def test_a_download_is_tried_again_when_the_server_is_down_and_not_when_the_file_is_missing(monkeypatch):
    """One 504 from a download server ended the Linux job of a release."""
    from urllib.error import HTTPError
    source = _source_module()
    monkeypatch.setattr(source.time, "sleep", lambda _s: None)
    answers = [504, 503, None]

    def opened(url, timeout=None):
        code = answers.pop(0)
        if code:
            raise HTTPError(url, code, "x", {}, None)
        return "the file"
    monkeypatch.setattr(source.urllib.request, "urlopen", opened)
    assert source._open("https://files.example/a") == "the file"
    answers[:] = [404, None]
    with pytest.raises(HTTPError):
        source._open("https://files.example/b")


def test_the_gpu_pack_is_switched_on_before_the_model_library_is_loaded():
    """ELI without its window (the terminal, the API) loaded the processor-only library first, and a GPU pack that was
    installed was never used."""
    import subprocess
    import sys
    seen = subprocess.run([sys.executable, "-c", (
        "import sys\n"
        "from eli.core import gpu_pack_runtime as pack\n"
        "pack.try_activate_gpu_pack = lambda **k: print('switched on', 'llama_cpp' in sys.modules)\n"
        "import eli.cognition.gguf_inference\n")], capture_output=True, text=True, cwd=ROOT)
    assert "switched on False" in seen.stdout, seen.stdout + seen.stderr


def test_a_binding_change_that_no_longer_applies_stops_the_build(tmp_path):
    source = _source_module()
    (tmp_path / "llama_cpp").mkdir()
    for name, old, _new in source.BINDING_CHANGES:
        path = tmp_path / name
        path.write_text((path.read_text() if path.exists() else "") + old)
    source.apply_binding_changes(tmp_path)
    with pytest.raises(SystemExit):
        source.apply_binding_changes(tmp_path)


def test_the_engine_wheel_carries_llama_cpps_licence():
    """Upstream's wheel holds the bindings' LICENSE.md alone, while libllama, libggml and libmtmd are llama.cpp's
    (MIT, and xxHash's BSD inside libmtmd): every bundle and GPU pack passed them on without their notices.
    The source the builds use names them as the wheel's licence files, and no pack is published without them."""
    source = _source_module()
    (change,) = [new for name, _old, new in source.BINDING_CHANGES if name == "pyproject.toml"]
    assert "wheel.license-files" in change
    assert all(f in change for f in ('"vendor/llama.cpp/LICENSE"', '"vendor/llama.cpp/licenses/*"', "vendor/**/LICEN"))
    packs = (ROOT / ".github" / "workflows" / "gpu-packs.yml").read_text(encoding="utf-8")
    assert packs.count("python packaging/gpl_sources.py --check-wheels wheelhouse") == 2     # Vulkan and CUDA


@pytest.mark.parametrize("filters", [True, False])
def test_the_source_unpacks_with_or_without_extraction_filters(tmp_path, monkeypatch, filters):
    """The last 3.10 with installers (macOS, Windows) has no filter=, and the source was never unpacked there."""
    import io
    import tarfile
    source = _source_module()
    if not filters:
        monkeypatch.delattr(tarfile, "data_filter")

    def archive(name, *entries):
        path = tmp_path / name
        with tarfile.open(path, "w:gz") as tar:
            for entry, data in entries:
                tar.addfile(entry, io.BytesIO(data) if data else None)
        return path

    def entry(name, data=b"", link=""):
        info = tarfile.TarInfo(name)
        info.size = len(data)
        if link:
            info.type, info.linkname = tarfile.SYMTYPE, link
        return info, data

    source._unpack(archive("good.tar.gz", entry("top/setup.py", b"x"), entry("top/latest", link="setup.py")),
                   tmp_path / "out")
    assert (tmp_path / "out" / "top" / "setup.py").read_bytes() == b"x"
    for bad in (entry("../escaped", b"z"), entry("top/away", link="../../escaped")):
        with pytest.raises((SystemExit, tarfile.TarError)):
            source._unpack(archive("bad.tar.gz", bad), tmp_path / "bad")
    assert not (tmp_path / "escaped").exists()


GPU_PACKS = ROOT / ".github" / "workflows" / "gpu-packs.yml"


def test_offline_fallback_assets_are_the_packs_the_workflow_publishes_for_the_pin(monkeypatch):
    """The names were a hand-kept list of every version ever built; they are now this runtime's,
    as gpu-packs.yml names them, and none when the runtime's version is not known."""
    sys.path.insert(0, str(ROOT / "packaging" / "pyinstaller"))
    import eli_gpu_pack as gp
    plan = GPU_PACKS.read_text(encoding="utf-8")
    platforms = set(re.findall(r"=(\w+_(?:x86_64|amd64))\b", plan))
    assert platforms == set(gp._PACK_PLATFORMS)
    assert sorted(gp._fallback_assets(_pinned())) == sorted(
        f"{kind}-llama_cpp_python-{_pinned()}-py3-none-{plat}.whl" for kind in ("cuda", "vulkan") for plat in platforms)
    monkeypatch.setattr(gp, "_wanted_pack_version", lambda: None)
    assert gp._fallback_assets() == []


def test_v3_builds_its_own_packs_and_takes_them_from_its_own_release():
    """v3 took ELI v2's packs; v2 keeps a llama.cpp of its own, so v3's newer pin found none there."""
    sys.path.insert(0, str(ROOT / "packaging" / "pyinstaller"))
    import eli_gpu_pack as gp
    assert gp.PACK_REPOSITORY == "ShadowESC95/ELI_v3.0"
    assert gp.VULKAN_RELEASE_API.endswith(f"/repos/{gp.PACK_REPOSITORY}/releases/tags/gpu-packs")
    assert gp.GPU_PACKS_DOWNLOAD.endswith(f"/{gp.PACK_REPOSITORY}/releases/download/gpu-packs")
    assert "ELI_v2.0" not in (ROOT / "packaging" / "pyinstaller" / "eli_gpu_pack.py").read_text(encoding="utf-8")
    wf = yaml.safe_load(GPU_PACKS.read_text(encoding="utf-8"))
    steps = [s for job in wf["jobs"].values() for s in job.get("steps", [])]
    published = [s for s in steps if "action-gh-release" in str(s.get("uses"))]
    # both backends, to this repository's own release (no other repository named)
    assert sorted(s["with"]["files"] for s in published) == ["wheelhouse/cuda-*.whl", "wheelhouse/vulkan-*.whl"]
    assert all(s["with"]["tag_name"] == "gpu-packs" and "repository" not in s["with"] for s in published)
    # each build is checked for its backend's library: every wheel carries include/ggml-vulkan.h,
    # so a check for any name with "vulkan" in it passed a processor-only build as a Vulkan pack
    sanity = [str(s["run"]) for s in steps if str(s.get("name", "")).startswith("Sanity")]
    assert len(sanity) == 2 and all('endswith((".so", ".dll"))' in run for run in sanity)
    # every pack from the one source and the one pin
    runs = "\n".join(str(s.get("run") or "") for s in steps)
    assert runs.count('llama_src="$(python packaging/llama_source.py)"') == 2
    assert "packaging/llama_source.py --pin" in runs and "LLAMA_VERSION" in runs


def test_a_release_is_stopped_without_the_packs_of_its_pin_and_the_appimage_carries_none():
    """A pack inside the AppImage took it past GitHub's 2 GiB asset limit: this llama.cpp's Linux CUDA
    pack is over 1 GiB on its own. The packs stay on the gpu-packs release, and ELI installs the one
    for the GPU at first launch."""
    wf = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
    guard = "\n".join(str(s.get("run") or "") for s in wf["jobs"]["guard"]["steps"])
    assert "llama_source.py --pin" in guard and "releases/tags/gpu-packs" in guard
    assert "refs/tags/*" in guard and "exit 1" in guard
    fetched = [s.get("name") for job in wf["jobs"].values() for s in job.get("steps", [])
               if "gh release download gpu-packs" in str(s.get("run"))]
    assert fetched == []


def test_every_llama_cpp_build_option_eli_passes_is_one_the_pin_is_checked_to_define():
    """llama.cpp renamed GGML_HIPBLAS to GGML_HIP and CMake took the old name without a word, so
    install.sh's ROCm build went on succeeding as a processor-only one. Every -DGGML_/-DLLAMA_ flag in
    the installers, workflows, scripts and ELI's own advice is one BUILD_OPTIONS names, which the build
    of the pinned source checks llama.cpp still defines."""
    import subprocess
    src = _source_module()
    listed = subprocess.run(["git", "ls-files", "install.sh", "install.ps1", ".github/workflows", "scripts",
                             "packaging", "eli", "requirements*.txt"], cwd=ROOT, capture_output=True, text=True)
    files = [ROOT / f for f in listed.stdout.split() if f.endswith((".sh", ".ps1", ".yml", ".py", ".txt"))]
    assert files and (ROOT / "install.sh") in files
    passed = {m for f in files if f.is_file()
              for m in re.findall(r"-D((?:GGML|LLAMA)_[A-Z0-9_]+)=", f.read_text(encoding="utf-8", errors="replace"))}
    assert passed and passed <= set(src.BUILD_OPTIONS), sorted(passed - set(src.BUILD_OPTIONS))


def test_the_packaged_apps_carry_cpu_code_for_the_processor_they_run_on():
    """Every release job sets SOURCE_DATE_EPOCH, which turns llama.cpp's tuning for the build machine
    off, and nothing else named a target: the bundled engine ran SSE2 code only on Linux and Windows
    (an embedding about 15 times slower than with AVX2) and had no dot-product instructions on a Mac.
    The GPU packs keep their backends linked in: their CPU code is built for AVX2."""
    wf = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))

    def engine_install(job):
        runs = "\n".join(str(step.get("run") or "") for step in wf["jobs"][job]["steps"])
        (line,) = [ln for ln in runs.splitlines() if ln.rstrip().endswith('"$llama_src"')]
        return line

    assert "-DGGML_NATIVE=OFF ${{ matrix.engine }}" in engine_install("build-macos")
    for job in ("build-linux", "build-windows"):
        line = engine_install(job)
        assert all(flag in line for flag in ("-DGGML_BACKEND_DL=ON", "-DGGML_CPU_ALL_VARIANTS=ON",
                                             "-DGGML_NATIVE=OFF")), (job, line)
    macs = {m["kind"]: m["engine"] for m in wf["jobs"]["build-macos"]["strategy"]["matrix"]["include"]}
    assert all(f"-DCMAKE_{c}_FLAGS=-mcpu=apple-m1" in macs["arm64"] and f"-DCMAKE_{c}_FLAGS=-march=x86-64-v3" in macs["intel"]
               for c in ("C", "CXX")) and "GGML_METAL" not in macs["arm64"]
    assert "GGML_BACKEND_DL" not in (ROOT / ".github/workflows/gpu-packs.yml").read_text(encoding="utf-8")


def test_a_llama_cpp_that_no_longer_defines_a_build_option_eli_passes_stops_the_build(tmp_path):
    src = _source_module()
    (tmp_path / "ggml").mkdir()
    (tmp_path / "ggml" / "CMakeLists.txt").write_text(
        "".join(f'option({n} "example" OFF)\n' for n in src.BUILD_OPTIONS if n != "GGML_HIP"))
    (tmp_path / "CMakeLists.txt").write_text("llama_option_depr(WARNING LLAMA_HIP GGML_HIP)\n")
    assert src.missing_build_options(tmp_path) == ["GGML_HIP"]      # an alias that only maps does not count
    (tmp_path / "ggml" / "CMakeLists.txt").write_text(
        "".join(f'option({n} "example" OFF)\n' for n in src.BUILD_OPTIONS))
    assert src.missing_build_options(tmp_path) == []


# ── the bindings against the headers of the llama.cpp they are built with ──────

def _installed_runtime():
    """(the folder llama_cpp is installed in, its include folder) for the real llama-cpp-python, found
    without importing it; skipped when there is none or it carries no headers."""
    import importlib.machinery
    spec = importlib.machinery.PathFinder.find_spec("llama_cpp")
    if spec is None or not spec.origin:
        pytest.skip("no llama-cpp-python installed")
    root = Path(spec.origin).resolve().parent.parent
    include = root / "include"
    if not (include / "llama.h").is_file():
        pytest.skip("this llama-cpp-python carries no headers")
    return root, include


def test_the_installed_bindings_agree_with_the_headers_they_were_built_with():
    """Upstream's bindings are not always right for the llama.cpp they ship: 0.3.38's said
    LLAMA_STATE_SEQ_VERSION 3 where its llama.h says 4, and 0.3.36's mtmd bindings were behind its
    structures. Every structure, bound function and constant is held to the installed headers."""
    root, include = _installed_runtime()
    source = _source_module()
    installed = re.search(r'__version__ = "([^"]+)"', (root / "llama_cpp" / "__init__.py").read_text())
    if not installed or installed.group(1) != _pinned():
        pytest.skip(f"the installed llama-cpp-python is not the pin {_pinned()} (python packaging/llama_source.py)")
    assert source.check_bindings(root, [include]) == []


def _ctype_class(t):
    import ctypes
    if t is None:
        return None
    if t in (ctypes.c_void_p, ctypes.c_char_p) or issubclass(t, (ctypes._Pointer, ctypes._CFuncPtr)):
        return "ptr"
    if issubclass(t, ctypes.Structure):
        return f"struct:{t.__name__}"
    return ("f" if t in (ctypes.c_float, ctypes.c_double) else "i") + str(ctypes.sizeof(t))


def test_elis_own_declarations_agree_with_the_installed_headers():
    """What ELI declares for itself, beside the bindings: the MoE expert override table, the libggml
    device functions the load planner calls, and the device types it reads."""
    _root, include = _installed_runtime()
    from eli.core import load_plan, moe_offload
    headers = _source_module().header_declarations([include])
    c = headers["structs"]["llama_model_tensor_buft_override"]
    assert c == [(name, _ctype_class(t)) for name, t in moe_offload.BufferOverride._fields_]
    for fn, (_lib, restype, argtypes) in load_plan.GGML_FUNCTIONS.items():
        assert headers["functions"][fn] == (_ctype_class(restype), [_ctype_class(a) for a in argtypes]), fn
    assert (load_plan._TYPE_GPU, load_plan._TYPE_IGPU) == (
        headers["constants"]["GGML_BACKEND_DEVICE_TYPE_GPU"], headers["constants"]["GGML_BACKEND_DEVICE_TYPE_IGPU"])


_HEADER = """
#define LLAMA_STATE_SEQ_VERSION 4
#ifdef __cplusplus
extern "C" {
#endif
    enum llama_kind { LLAMA_KIND_A = -1, LLAMA_KIND_B, LLAMA_KIND_C = 1 << 3 };
    typedef int32_t llama_token;
    typedef bool (*llama_progress)(float progress, void * user_data);
    struct llama_params {
        int32_t n_ctx;          // a comment; with a semicolon
        size_t  cache;          /* and { a brace */
        llama_progress progress;
        char    key[16];
        union {
            int64_t val_i64;
            double  val_f64;
        };
    };
    LLAMA_API struct llama_params llama_params_default(void);
    DEPRECATED(LLAMA_API int32_t llama_count(const struct llama_params * p, llama_token t),
            "use llama_params_default() instead");
#ifdef __cplusplus
}
#endif
"""

_BINDINGS = """
import ctypes
LLAMA_STATE_SEQ_VERSION = 4
LLAMA_KIND_A = -1
LLAMA_KIND_B = 0
LLAMA_KIND_C = 8
llama_token = ctypes.c_int32
llama_progress = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_float, ctypes.c_void_p)
class llama_params_value(ctypes.Union):
    _fields_ = [("val_i64", ctypes.c_int64), ("val_f64", ctypes.c_double)]
class llama_params(ctypes.Structure):
    _fields_ = [
        ("n_ctx", ctypes.c_int32),
        ("cache", ctypes.c_size_t),
        ("progress", llama_progress),
        ("key", ctypes.c_char * 16),
        ("value", llama_params_value),
    ]
@ctypes_function("llama_params_default", [], llama_params)
def llama_params_default(): ...
@ctypes_function("llama_count", [ctypes.POINTER(llama_params), llama_token], ctypes.c_int32)
def llama_count(p, t): ...
"""


def _bound(tmp_path, bindings: str):
    (tmp_path / "include").mkdir(exist_ok=True)
    (tmp_path / "include" / "llama.h").write_text(_HEADER, encoding="utf-8")
    (tmp_path / "llama_cpp").mkdir(exist_ok=True)
    (tmp_path / "llama_cpp" / "llama_cpp.py").write_text(bindings, encoding="utf-8")
    (tmp_path / "llama_cpp" / "mtmd_cpp.py").write_text("", encoding="utf-8")
    return _source_module().check_bindings(tmp_path, [tmp_path / "include"])


def test_bindings_that_agree_with_their_header_pass(tmp_path):
    assert _bound(tmp_path, _BINDINGS) == []


@pytest.mark.parametrize("old, new, said", [
    ('        ("n_ctx", ctypes.c_int32),\n        ("cache", ctypes.c_size_t),\n',
     '        ("cache", ctypes.c_size_t),\n        ("n_ctx", ctypes.c_int32),\n', "struct llama_params"),
    ('("cache", ctypes.c_size_t)', '("cache", ctypes.c_int32)', "struct llama_params"),
    ('("key", ctypes.c_char * 16)', '("key", ctypes.c_char * 8)', "struct llama_params"),
    ('        ("value", llama_params_value),\n', "", "struct llama_params"),
    ("LLAMA_STATE_SEQ_VERSION = 4", "LLAMA_STATE_SEQ_VERSION = 3", "LLAMA_STATE_SEQ_VERSION"),
    ("LLAMA_KIND_C = 8", "LLAMA_KIND_C = 4", "LLAMA_KIND_C"),
    ("[ctypes.POINTER(llama_params), llama_token]", "[ctypes.POINTER(llama_params)]", "llama_count"),
    ('[], llama_params)', '[], ctypes.c_int)', "llama_params_default"),
    ('"llama_count", ', '"llama_counted", ', "llama_counted"),
])
def test_a_binding_that_disagrees_with_its_header_is_named(tmp_path, old, new, said):
    assert _BINDINGS.count(old) == 1
    problems = _bound(tmp_path, _BINDINGS.replace(old, new))
    assert len(problems) == 1 and said in problems[0], problems


def test_the_build_stops_on_a_disagreement(tmp_path, monkeypatch):
    source = _source_module()
    monkeypatch.setattr(source, "_fetch", lambda _src, into: into.mkdir(parents=True))
    monkeypatch.setattr(source, "apply_binding_changes", lambda root: None)
    monkeypatch.setattr(source, "check_bindings", lambda root, dirs: ["struct llama_params: differs"])
    with pytest.raises(SystemExit, match="llama_params"):
        source.prepare(tmp_path / "src")


# ── the runtime guard ────────────────────────────────────────────────────────

@pytest.fixture()
def gp(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "packaging" / "pyinstaller"))
    import eli_gpu_pack
    meipass = tmp_path / "bundle"
    (meipass / "llama_cpp").mkdir(parents=True)
    (meipass / "llama_cpp" / "__init__.py").write_text('__version__ = "0.3.36"\n')
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass), raising=False)
    # not through ELI_PROJECT_ROOT: the process's first load_settings() removes a path outside the install
    monkeypatch.setattr(eli_gpu_pack, "_eli_root", lambda: tmp_path / "root")
    return eli_gpu_pack


def _pack(root: Path, version: str, marker: bool = True) -> Path:
    dest = root / "root" / "runtime" / "gpu"
    (dest / "llama_cpp" / "lib").mkdir(parents=True)
    (dest / "llama_cpp" / "__init__.py").write_text(f'__version__ = "{version}"\n')
    (dest / "llama_cpp" / "lib" / "libggml-cuda.so").write_bytes(b"")
    (dest / ".gpu_pack.json").write_text(json.dumps({"version": version, "backend": "cuda"}))
    if marker:
        (dest / ".gpu_pack_ok").write_text("verified")
    return dest


def test_a_mismatched_pack_is_never_loaded_into_the_process(gp, tmp_path, monkeypatch):
    dest = _pack(tmp_path, "0.3.35")
    monkeypatch.setattr(gp, "preload_native_libs",
                        lambda *_: pytest.fail("loaded a mismatched pack's native libraries"))
    before = list(sys.path)
    assert gp.activate_gpu_pack_runtime(dest, verify=True) is False
    assert sys.path == before
    assert (dest / ".gpu_pack_ok").is_file()  # verified once; left alone


def test_a_mismatched_pack_does_not_count_as_installed(gp, tmp_path):
    dest = _pack(tmp_path, "0.3.35")
    assert gp.pack_matches_runtime(dest) is False
    assert gp.gpu_pack_looks_installed(dest) is False
    assert gp.gpu_pack_operational(dest) is False


def test_a_matching_pack_counts_as_installed(gp, tmp_path):
    dest = _pack(tmp_path, "0.3.36")
    assert gp.pack_matches_runtime(dest) is True
    assert gp.gpu_pack_looks_installed(dest) is True


def test_only_the_runtime_version_is_downloaded(gp, monkeypatch):
    assets = {"assets": [
        {"name": "cuda-llama_cpp_python-0.3.35-py3-none-linux_x86_64.whl", "browser_download_url": "u35"},
        {"name": "cuda-llama_cpp_python-0.3.36-py3-none-linux_x86_64.whl", "browser_download_url": "u36"},
        {"name": "cuda-llama_cpp_python-0.3.37-py3-none-linux_x86_64.whl", "browser_download_url": "u37"},
    ]}

    class _Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(assets).encode()

    monkeypatch.setattr(gp, "_platform_tag", lambda: "linux_x86_64")
    with patch.object(gp.urllib.request, "urlopen", lambda *a, **k: _Resp()), \
            patch.object(gp.json, "load", lambda r: assets):
        assert gp._pick_vulkan_wheel(prefer_cuda=True) == ("0.3.36", "u36")  # not the newest, 0.3.37


def test_run_from_source_a_pack_is_held_to_the_runtime_installed_for_eli(tmp_path, monkeypatch):
    """Outside a frozen build the runtime's version was unknown, so every pack matched: one left from
    an earlier llama.cpp was put in front of the newer runtime packaging/llama_source.py installed,
    and the models only that runtime reads failed as before."""
    sys.path.insert(0, str(ROOT / "packaging" / "pyinstaller"))
    import eli_gpu_pack as gp
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(gp, "_eli_root", lambda: tmp_path / "root")
    site = tmp_path / "site-packages"
    (site / "llama_cpp").mkdir(parents=True)
    (site / "llama_cpp" / "__init__.py").write_text('__version__ = "0.3.38.1"\n')
    dest = _pack(tmp_path, "0.3.36.1")
    # an activated pack is first on sys.path; the runtime is what is found past it
    monkeypatch.setattr(sys, "path", [str(dest.resolve()), str(site)] + list(sys.path))
    monkeypatch.setattr(gp, "preload_native_libs", lambda *_: pytest.fail("loaded an older pack's libraries"))
    assert gp.bundled_runtime_version() == "0.3.38.1"
    assert gp.outdated_pack(dest) == "0.3.36.1" and not gp.gpu_pack_looks_installed(dest)
    assert gp.activate_gpu_pack_runtime(dest, verify=True) is False
    assert gp._fallback_assets()[0] == "vulkan-llama_cpp_python-0.3.38.1-py3-none-linux_x86_64.whl"


def test_a_lost_marker_is_restored_by_reverifying_not_by_downloading(gp, tmp_path, monkeypatch):
    dest = _pack(tmp_path, "0.3.36", marker=False)
    monkeypatch.setattr(gp, "_verify", lambda *a, **k: (True, "ok"))
    assert gp.gpu_pack_operational(dest) is True
    assert (dest / ".gpu_pack_ok").is_file()


def test_a_pack_is_not_loaded_over_a_different_build_already_running(gp, tmp_path, monkeypatch):
    dest = _pack(tmp_path, "0.3.36")
    running = types.ModuleType("llama_cpp")
    running.__file__ = str(tmp_path / "elsewhere" / "llama_cpp" / "__init__.py")
    running.__version__ = "0.3.35"
    monkeypatch.setitem(sys.modules, "llama_cpp", running)
    monkeypatch.setattr(gp, "preload_native_libs",
                        lambda *_: pytest.fail("loaded a second build into the process"))
    before = list(sys.path)
    assert gp.activate_gpu_pack_runtime(dest, verify=True) is False
    assert sys.path == before and sys.modules["llama_cpp"] is running


def test_activation_is_idempotent(gp, tmp_path, monkeypatch):
    dest = _pack(tmp_path, "0.3.36")
    fake = types.ModuleType("llama_cpp")
    fake.__file__ = str(dest.resolve() / "llama_cpp" / "__init__.py")
    monkeypatch.setitem(sys.modules, "llama_cpp", fake)
    monkeypatch.setattr(gp, "preload_native_libs",
                        lambda *_: pytest.fail("re-activated an already active pack"))
    assert gp.activate_gpu_pack_runtime(dest, verify=True) is True


def test_a_failed_activation_no_longer_deletes_the_marker():
    src = (ROOT / "packaging" / "pyinstaller" / "eli_entry.py").read_text()
    i = src.index("def _first_run_gpu_offer(")
    body = src[i:src.index("\ndef ", i + 10)]
    assert '".gpu_pack_ok").unlink' not in body, "a pack verified in its own process keeps its marker"


def test_a_pack_from_an_earlier_version_is_named_as_such(gp, tmp_path):
    dest = _pack(tmp_path, "0.3.35")
    assert gp.outdated_pack(dest) == "0.3.35"
    (dest / "llama_cpp" / "__init__.py").write_text('__version__ = "0.3.36"\n')
    assert gp.outdated_pack(dest) is None


_OFFER = """
import importlib.util, json, sys
s = importlib.util.spec_from_file_location("eli_entry", sys.argv[1])
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
sys.frozen, sys._MEIPASS = True, sys.argv[2]
gp, calls = m._gpu_pack_module(), []
def install(argv):
    calls.append(argv)
    return 1
def dialog(*, title, label, work_fn, indeterminate=False):
    calls.append(label)
    return work_fn({})
gp.install, m._run_progress_dialog = install, dialog
m._message_box_ask = lambda **k: calls.append("asked")
m._message_box_warning = lambda *a: None
m._first_run_gpu_offer()
print(json.dumps(calls))
"""


def _offer(tmp_path, backend, choice):
    import os
    import subprocess
    dest = _pack(tmp_path, "0.3.35")
    (dest / ".gpu_pack.json").write_text(json.dumps({"version": "0.3.35", "backend": backend}))
    (dest.parent / ".gpu_choice").write_text(choice)
    entry = ROOT / "packaging" / "pyinstaller" / "eli_entry.py"
    out = subprocess.run([sys.executable, "-c", _OFFER, str(entry), sys._MEIPASS],
                         env={**os.environ, "ELI_PROJECT_ROOT": str(tmp_path / "root")},
                         capture_output=True, text=True, timeout=120, cwd=ROOT, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1]), (dest.parent / ".gpu_choice").read_text()


@pytest.mark.parametrize("backend, argv", [("cuda", ["--force"]), ("vulkan", ["--vulkan", "--force"])])
def test_an_update_brings_the_pack_up_to_date_without_asking_again(gp, tmp_path, backend, argv):
    """A new runtime asked a GPU user the first-install question again."""
    if sys.platform == "darwin":
        pytest.skip("macOS builds carry Metal, no pack")
    calls, choice = _offer(tmp_path, backend, "gpu")
    assert "asked" not in calls and calls[1] == argv
    assert "0.3.35 → 0.3.36" in calls[0]
    # the download failed (the fake returns 1): still the person's GPU choice, tried again next start
    assert choice == "gpu"


def test_a_failed_update_recorded_as_cpu_is_tried_again(gp, tmp_path):
    """A failed pack download was recorded as a CPU choice and every start after stayed on the CPU."""
    if sys.platform == "darwin":
        pytest.skip("macOS builds carry Metal, no pack")
    calls, _choice = _offer(tmp_path, "cuda", "cpu-install-failed")
    assert calls[1] == ["--force"] and "asked" not in calls


# ── the pinned runtime run through ELI's own calls ───────────────────────────

# a head of 32 values: the quantised caches store blocks of 32 (q8_0), which must divide it
_TINY = {"n_embd": 64, "n_ff": 128, "n_head": 2, "n_block": 2, "n_ctx": 128}


def _tiny_llama_gguf(path: Path) -> Path:
    """A two-block llama model of a few hundred KB, made here: llama.cpp loads it like any model."""
    import array
    import math
    import struct
    n_embd, n_ff, n_head, n_block, n_ctx = (_TINY[k] for k in ("n_embd", "n_ff", "n_head", "n_block", "n_ctx"))
    tokens = ["<unk>", "<s>", "</s>"] + [f"<0x{b:02X}>" for b in range(256)] + ["▁a", "▁b", "a", "b", "▁"]
    kinds = [2, 3, 3] + [6] * 256 + [1] * 5         # unknown, control, byte, normal

    def text(s: str) -> bytes:
        raw = s.encode("utf-8")
        return struct.pack("<Q", len(raw)) + raw

    u32 = lambda v: (4, struct.pack("<I", v))           # noqa: E731
    meta = {
        "general.architecture": (8, text("llama")),
        "llama.context_length": u32(n_ctx), "llama.embedding_length": u32(n_embd),
        "llama.block_count": u32(n_block), "llama.feed_forward_length": u32(n_ff),
        "llama.attention.head_count": u32(n_head), "llama.attention.head_count_kv": u32(n_head),
        "llama.rope.dimension_count": u32(n_embd // n_head),
        "llama.attention.layer_norm_rms_epsilon": (6, struct.pack("<f", 1e-5)),
        "tokenizer.ggml.model": (8, text("llama")),
        "tokenizer.ggml.tokens": (9, struct.pack("<IQ", 8, len(tokens)) + b"".join(text(t) for t in tokens)),
        "tokenizer.ggml.scores": (9, struct.pack("<IQ", 6, len(tokens)) + array.array("f", [0.0] * len(tokens)).tobytes()),
        "tokenizer.ggml.token_type": (9, struct.pack("<IQ", 5, len(kinds)) + array.array("i", kinds).tobytes()),
        "tokenizer.ggml.unknown_token_id": u32(0), "tokenizer.ggml.bos_token_id": u32(1),
        "tokenizer.ggml.eos_token_id": u32(2),
    }
    shapes = [("token_embd.weight", (n_embd, len(tokens))), ("output_norm.weight", (n_embd,)),
              ("output.weight", (n_embd, len(tokens)))]
    for i in range(n_block):
        shapes += [(f"blk.{i}.attn_norm.weight", (n_embd,)), (f"blk.{i}.ffn_norm.weight", (n_embd,))]
        shapes += [(f"blk.{i}.attn_{p}.weight", (n_embd, n_embd)) for p in ("q", "k", "v", "output")]
        shapes += [(f"blk.{i}.ffn_gate.weight", (n_embd, n_ff)), (f"blk.{i}.ffn_up.weight", (n_embd, n_ff)),
                   (f"blk.{i}.ffn_down.weight", (n_ff, n_embd))]
    align = 32
    pad = lambda n: -n % align                           # noqa: E731
    infos, blobs, offset = [], [], 0
    for k, (name, dims) in enumerate(shapes):
        count = math.prod(dims)
        values = [1.0] * count if name.endswith("norm.weight") else [0.02 * math.sin(i * 0.37 + k) for i in range(count)]
        blob = array.array("f", values).tobytes()
        infos.append(text(name) + struct.pack("<I", len(dims)) + struct.pack(f"<{len(dims)}Q", *dims)
                     + struct.pack("<IQ", 0, offset))                       # type 0: F32
        blobs.append(blob + b"\0" * pad(len(blob)))
        offset += len(blobs[-1])
    head = b"GGUF" + struct.pack("<IQQ", 3, len(shapes), len(meta))
    head += b"".join(text(key) + struct.pack("<I", kind) + value for key, (kind, value) in meta.items())
    head += b"".join(infos)
    path.write_bytes(head + b"\0" * pad(len(head)) + b"".join(blobs))
    return path


@pytest.fixture()
def real_runtime(tmp_path):
    """The installed llama.cpp itself (a test elsewhere may stand a Mock in for it) and a tiny model."""
    from unittest.mock import Mock
    try:
        import llama_cpp
        from llama_cpp import llama_cpp as lc
    except Exception as exc:                  # no runtime installed, or one that cannot load here
        pytest.skip(f"no llama.cpp runtime: {exc}")
    if isinstance(llama_cpp, Mock) or isinstance(lc, Mock):
        pytest.skip("llama_cpp is a stand-in in this process")
    return lc, _tiny_llama_gguf(tmp_path / "tiny.gguf")


def test_the_runtime_plans_loads_and_keeps_state_through_elis_own_calls(real_runtime):
    """A field ELI writes at the wrong offset (no_alloc, load_mode, tensor_buft_overrides,
    flash_attn_type, the cache types) or a state of another layout fails here, on the processor."""
    lc, model = real_runtime
    from llama_cpp import Llama
    from eli.cognition import gguf_inference as gi
    from eli.core import gguf_sizes, load_plan
    weights = gguf_sizes.weights(str(model))
    units = _TINY["n_block"] + 1                               # the blocks, then the output head
    for experts_in_ram in (None, _TINY["n_block"]):           # the second passes the MoE override table
        fp = load_plan.simulate(str(model), n_ctx=_TINY["n_ctx"], n_batch=32, n_gpu_layers=0, split_mode=0,
                                main_gpu=0, tensor_split=None, type_k=lc.GGML_TYPE_Q8_0, type_v=lc.GGML_TYPE_Q8_0,
                                flash_attn=True, experts_in_ram=experts_in_ram, weights=weights, gpu_names=[])
        assert fp.ok, fp.error
        assert fp.layer_dev == {u: "CPU" for u in range(units)}
        assert sorted(fp.layer_kv_mb) == list(range(_TINY["n_block"])) and fp.host_kv_mb > 0
        assert fp.host_compute_mb > 0 and fp.flash_attn is True
    # the trailing fields, past every one that moved between llama.cpp versions, read as their defaults
    cp, mp = lc.llama_context_default_params(), lc.llama_model_default_params()
    assert not cp.samplers and cp.n_samplers == 0 and not cp.ctx_other and cp.n_seq_max == 1
    assert not mp.devices and not mp.tensor_buft_overrides and not mp.kv_overrides and mp.no_alloc is False
    llm = Llama(model_path=str(model), n_ctx=_TINY["n_ctx"], n_batch=32, n_gpu_layers=0, verbose=False)
    try:
        gi._install_llama_abort_callback(llm)
        tokens = llm.tokenize(b"a b a b", add_bos=True)
        llm.eval(tokens)
        saved = gi._save_seq_state(llm)
        assert saved and saved[1] > 0
        llm.reset()
        llm._ctx.kv_cache_clear()
        assert gi._load_seq_state(llm, saved, tokens) and llm.n_tokens == len(tokens)
        llm.eval(llm.tokenize(b" a", add_bos=False))          # decodes on from the restored state
    finally:
        llm.close()


def test_elis_own_ggml_calls_reach_the_registry_and_buffer_type_llama_cpp_uses(real_runtime, monkeypatch):
    """A wheel and a packaged app hold each ggml library under several file names (libggml-base.so,
    .so.1, .so.1.1.1), and one opened by name is another copy than the one libllama is linked with.
    The planner's copy of libggml had a registry of its own: with the backends in libraries of their
    own (the Linux and Windows apps' runtime) it held no device at all, not even the processor. The
    MoE table's copy of libggml-base had a CPU buffer type at another address, which llama.cpp, which
    recognises its own by address, did not take for its CPU buffer type."""
    lc, _model = real_runtime
    from eli.core import load_plan, moe_offload
    monkeypatch.setattr(load_plan, "_libs", {})
    monkeypatch.setattr(moe_offload, "_tables", {})
    ggml = load_plan._ggml()
    devices = [ggml.ggml_backend_dev_get(i) for i in range(int(ggml.ggml_backend_dev_count()))]
    cpu = [d for d in devices if ggml.ggml_backend_dev_name(d) == b"CPU"]
    assert cpu, [ggml.ggml_backend_dev_name(d) for d in devices]
    if sys.platform != "win32":           # Windows: one ggml-base.dll, whatever opens it
        import ctypes
        dev_buffer_type = lc._lib["ggml_backend_dev_buffer_type"]
        dev_buffer_type.restype, dev_buffer_type.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        assert moe_offload.override_table(1)[0].buft == dev_buffer_type(cpu[0])


# ── moving to another llama.cpp release ─────────────────────────────────────────────────────────────────────────

def test_what_a_llama_cpp_release_reads_comes_from_its_own_source():
    source = _source_module()
    arch = '{ LLM_ARCH_LLAMA,   "llama"   },\n    { LLM_ARCH_NEW_ONE, "new-one" },'
    vocab = 'if (tokenizer_pre == "llama-bpe" ||\n    tokenizer_pre == "fresh") {'
    assert source.runtime_names(arch, vocab) == {"architectures": ["llama", "new-one"], "pre_tokenizers": ["fresh", "llama-bpe"]}


def test_a_proposed_release_moves_the_pin_the_label_and_says_what_it_adds(tmp_path):
    """--propose is the change the owner makes to move to another llama.cpp: the archive and its digest, the
    release's name, and the build's label one up (installed packs are replaced when it moves)."""
    import shutil
    source = _source_module()
    (tmp_path / "packaging").mkdir()
    for name in ("llama_source.py", "llama_cpp_constraints.txt"):
        shutil.copy(ROOT / "packaging" / name, tmp_path / "packaging" / name)
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    pin = source.pinned_version()

    def names(tag):
        new = tag == "v99.0.0"
        return source.runtime_names('{ LLM_ARCH_LLAMA, "llama" }' + (' { LLM_ARCH_X, "x-arch" }' if new else ""),
                                    'tokenizer_pre == "llama-bpe"' + (' tokenizer_pre == "x-pre"' if new else ""))

    out = source.propose("v99.0.0", tmp_path, commit=lambda tag: "c" * 40,
                         archive=lambda c: (f"https://github.com/ggml-org/llama.cpp/archive/{c}.tar.gz", "d" * 64),
                         names=names)
    head, _, last = pin.rpartition(".")
    assert out["version"] == f"{head}.{int(last) + 1}" and out["from"] == source.LLAMA_CPP_TAG and out["to"] == "v99.0.0"
    assert out["architectures_added"] == ["x-arch"] and out["pre_tokenizers_added"] == ["x-pre"]
    moved = (tmp_path / "packaging" / "llama_source.py").read_text(encoding="utf-8")
    assert 'LLAMA_CPP_TAG = "v99.0.0"' in moved and "c" * 40 in moved and "d" * 64 in moved
    assert f"llama-cpp-python=={out['version']}" in (tmp_path / "packaging" / "llama_cpp_constraints.txt").read_text(
        encoding="utf-8")
    # pyproject moves with it where it names the build exactly (v3); a lower bound (v2's >=) is left as it is
    if f"llama-cpp-python=={pin}" in (ROOT / "pyproject.toml").read_text(encoding="utf-8"):
        assert f"llama-cpp-python=={out['version']}" in (tmp_path / "pyproject.toml").read_text(encoding="utf-8")
