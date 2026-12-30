"""The engine wheels ELI's products install, published on the gpu-packs release (.github/workflows/gpu-packs.yml).

A wheel holds no links, so a Linux build is in it six times: under three names, in llama.cpp's own install folder and
in the bindings'. The CUDA pack was 1.2 GB to download for one library of 0.7 GB. `slim` keeps each library once under
every name something opens it by. In these builds each backend is a library of its own (GGML_BACKEND_DL), so the engine
without its graphics library is the one an app carries: it starts on any computer, and the pack is added to it.

Standard library only: it runs before anything is installed, on every system.

usage: python packaging/engine_wheels.py slim WHEEL            (rewrites the wheel without the second copies)
       python packaging/engine_wheels.py without-card WHEEL    (writes the same engine as cpu-<name> beside it)
       python packaging/engine_wheels.py fetch [FOLDER]        (downloads this computer's engine; prints the file for pip)
"""
from __future__ import annotations

import csv
import io
import platform
import re
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPOSITORY = "ShadowESC95/ELI_v3.0"
DOWNLOAD = f"https://github.com/{REPOSITORY}/releases/download/gpu-packs"
OLDEST_MACOS = {"x86_64": "13_0", "arm64": "14_0"}

_LIBRARY = re.compile(r"(?P<stem>(?:lib)?[\w+-]+)(?P<version>(?:\.\d+)*)\.(?:dylib|dll|lib|a|so(?P<so_version>(?:\.\d+)*))")
_CARD = re.compile(r"(?:lib)?(?:ggml-(?:cuda|vulkan|metal|hip)|MoltenVK)")


def _library(name: str):
    """(stem, version numbers) of a native library's file name, None for any other file."""
    m = _LIBRARY.fullmatch(name.rsplit("/", 1)[-1])
    return (m["stem"], (m["version"] + (m["so_version"] or "")).strip(".")) if m else None


def _opened(names: list) -> set:
    """Of a wheel's files, every one that is no library and each library something opens: the bindings open one by its
    plain name, another library by its first version number, and a backend that is a library of its own only by its
    plain name. What a compiler links against, and llama.cpp's own install folders, nothing here opens."""
    separate = any(re.match(r"(?:lib)?ggml-cpu-", n.rsplit("/", 1)[-1]) for n in names)
    keep = set()
    for name in names:
        library = _library(name)
        if library:
            stem, version = library
            backend = separate and re.match(r"(?:lib)?ggml-", stem) and not stem.endswith("ggml-base")
            if not name.startswith("llama_cpp/lib/") or name.endswith((".lib", ".a")) or "." in version \
                    or (version and backend):
                continue
        keep.add(name)
    return keep


def _rewrite(wheel: Path, out: Path, kept) -> None:
    """`wheel` as `out` with only the files `kept` picks from its names, in its file list (RECORD) too."""
    with zipfile.ZipFile(wheel) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        keep = kept(src.namelist())
        for info in src.infolist():
            if info.filename not in keep:
                continue
            data = src.read(info)
            if info.filename.endswith(".dist-info/RECORD"):
                rows = [r for r in csv.reader(io.StringIO(data.decode("utf-8"))) if r and r[0] in keep]
                text = io.StringIO()
                csv.writer(text, lineterminator="\n").writerows(rows)
                data = text.getvalue().encode("utf-8")
            info.compress_type = zipfile.ZIP_DEFLATED
            dst.writestr(info, data)


def slim(wheel: Path) -> Path:
    """The wheel without the copies of its libraries nothing opens."""
    wheel = Path(wheel)
    out = wheel.with_suffix(".slim")
    _rewrite(wheel, out, _opened)
    out.replace(wheel)
    return wheel


def without_card(wheel: Path) -> Path:
    """The same engine without its graphics library, as cpu-<name> beside it."""
    wheel = Path(wheel)
    name = wheel.name[wheel.name.index("llama_cpp_python-"):]
    out = wheel.with_name(f"cpu-{name}")
    _rewrite(wheel, out, lambda names: {n for n in names if not (_library(n) and _CARD.match(n.rsplit("/", 1)[-1]))})
    return out


def platform_tag(system: str = sys.platform, machine: str = "") -> str:
    """The wheel platform of this computer, as the published files are named."""
    machine = (machine or platform.machine()).lower()
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    if system == "darwin":
        return f"macosx_{OLDEST_MACOS.get(machine, '14_0')}_{machine}"
    if system == "win32":
        return "win_arm64" if machine == "arm64" else "win_amd64"
    return "linux_aarch64" if machine == "arm64" else f"linux_{machine}"


def engine_name(version: str, tag: str = "") -> str:
    """The published file an app for this kind of computer carries: a Mac's with its graphics, for a Mac has no pack."""
    tag = tag or platform_tag()
    kind = "cpu" if not tag.startswith("macosx") else "metal" if tag.endswith("arm64") else "vulkan"
    return f"{kind}-llama_cpp_python-{version}-py3-none-{tag}.whl"


def fetch(into: Path, version: str = "", tag: str = "") -> Path:
    """This computer's engine downloaded into `into`, under the name pip takes."""
    sys.path.insert(0, str(HERE))
    import llama_source
    name = engine_name(version or llama_source.pinned_version(), tag)
    out = Path(into) / name.split("-", 1)[1]
    out.parent.mkdir(parents=True, exist_ok=True)
    with llama_source._open(f"{DOWNLOAD}/{name}") as reply:
        out.write_bytes(reply.read())
    if not zipfile.is_zipfile(out):
        raise SystemExit(f"{DOWNLOAD}/{name} is not a wheel")
    return out


def main(argv: list) -> int:
    command, rest = (argv or ["help"])[0], argv[1:]
    if command == "slim" and len(rest) == 1:
        before = Path(rest[0]).stat().st_size
        print(f"{slim(Path(rest[0]))}: {before / 1e6:.0f} MB, now {Path(rest[0]).stat().st_size / 1e6:.0f} MB")
    elif command == "without-card" and len(rest) == 1:
        print(without_card(Path(rest[0])))
    elif command == "fetch" and len(rest) <= 1:
        print(fetch(Path(rest[0]) if rest else Path(tempfile.mkdtemp(prefix="eli-engine-"))))
    else:
        print(__doc__.split("usage: ", 1)[1], file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
