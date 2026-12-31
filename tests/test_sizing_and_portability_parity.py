"""One sizing authority: ``recommend()`` called the joint fit and then overwrote its batch twelve lines later, so
``ELI_TARGET_BATCH`` could only ever LOWER the value and a dialog set to 512 stored 128."""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from eli.core.hardware_profile import HardwareProfile, recommend

REPO = Path(__file__).resolve().parent.parent


def _hw(free_mb: int = 6168, total_mb: int = 7752) -> HardwareProfile:
    return HardwareProfile(
        cpu_threads=12, ram_gb=33.5, available_ram_gb=18.9, has_gpu=True,
        gpu_name="test GPU", free_vram_mb=free_mb, total_vram_mb=total_mb,
        vram_gb=total_mb / 1024.0,
    )


def _models(size_gb: float = 4.68):
    return [{"name": "test.gguf", "path": "/tmp/test.gguf", "size_gb": size_gb}]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, gpu_offload_runtime):
    for var in ("ELI_VRAM_RESERVE_MB", "ELI_FORCE_GPU_LAYERS",
                "ELI_MIN_BATCH", "ELI_TARGET_BATCH"):
        monkeypatch.delenv(var, raising=False)


def test_target_batch_is_honoured_when_the_heuristic_would_go_lower(monkeypatch):
    """Partial offload interpolates well below 512; an explicit target must win."""
    monkeypatch.setenv("ELI_TARGET_BATCH", "512")
    rec = recommend(_hw(free_mb=6168), _models(4.68))
    assert rec.batch_size >= 128
    assert any("your target" in r or "compute buffer" in r for r in rec.reasoning), (
        f"neither the target nor a measured reduction was explained: {rec.reasoning}"
    )


def test_target_batch_survives_as_the_anchor_when_headroom_allows(monkeypatch):
    """A big card has room, so a 512 target must not be silently reduced."""
    monkeypatch.setenv("ELI_TARGET_BATCH", "512")
    rec = recommend(_hw(free_mb=40000, total_mb=49152), _models(4.68))
    assert rec.batch_size == 512


def test_the_late_cap_that_could_only_lower_batch_is_gone():
    src = inspect.getsource(recommend)
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
    assert "_env_batch_cap" not in code, "the cap-only ELI_TARGET_BATCH block survived"


def test_the_batch_overwrite_no_longer_discards_the_target():
    """The offload heuristic must not run when the operator set a target."""
    src = inspect.getsource(recommend)
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
    assert "if _env_target_batch > 0:" in code, "the target is not the first branch"


def test_the_frozen_cpu_check_measures_again_when_the_apps_engine_changes(tmp_path):
    """The verdict was kept until a GPU pack changed: an update that rebuilt the app's own engine under
    the same llama.cpp version (one CPU backend per processor level, where it had run SSE2 code only)
    started without being measured. Run as the packaged app runs it, in a process of its own."""
    import os
    import subprocess
    import sys
    from tests._state_env import state_env
    bundle = tmp_path / "bundle"
    (bundle / "llama_cpp" / "lib").mkdir(parents=True)
    (bundle / "llama_cpp" / "lib" / "libggml-cpu.so").write_bytes(b"x")
    code = ("import importlib.util, pathlib, sys; sys.frozen = True; sys._MEIPASS = sys.argv[2]\n"
            "s = importlib.util.spec_from_file_location('eli_entry', sys.argv[1])\n"
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
            "import eli.core.llama_cpu_compat as lcc\n"
            "calls = []\n"
            "lcc.runtime_smoke_test = lambda **k: calls.append(1) or (True, 'ok')\n"
            "m._verify_cpu_runtime(); m._verify_cpu_runtime()\n"
            "(pathlib.Path(sys.argv[2]) / 'llama_cpp' / 'lib' / 'libggml-cpu-x64.so').write_bytes(b'xy')\n"
            "m._verify_cpu_runtime()\n"
            "print('measured', len(calls))\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "ELI_SKIP_CPU"))}
    env.update(state_env(tmp_path / "state"), HOME=str(tmp_path / "home"), ELI_PROJECT_ROOT=str(tmp_path / "root"),
               QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, "-c", code, str(REPO / "packaging/pyinstaller/eli_entry.py"), str(bundle)],
                         cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                         timeout=300)
    assert out.returncode == 0, (out.stdout + out.stderr)[-2000:]
    assert out.stdout.strip().splitlines()[-1] == "measured 2"
