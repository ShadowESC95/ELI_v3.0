"""Tests for llama-cpp CPU compatibility probing."""
from __future__ import annotations

from eli.core import llama_cpu_compat as lcc


def test_i7_8700_does_not_trust_prebuilt_wheel(monkeypatch):
    flags = (
        "flags\t\t: fpu vme de pse tsc msr pae mce cx8 apic sep mtrr pge mca cmov "
        "pat pse36 clflush dts acpi mmx fxsr sse sse2 ss ht tm pbe syscall nx pdpe1gb "
        "rdtscp lm constant_tsc art arch_perfmon pebs bts rep_good nopl xtopology "
        "nonstop_tsc cpuid aperfmperf pni pclmulqdq dtes64 monitor ds_cpl vmx smx est "
        "tm2 ssse3 sdbg fma cx16 xtpr pdcm pcid sse4_1 sse4_2 x2apic movbe popcnt "
        "tsc_deadline_timer aes xsave avx f16c rdrand lahf_lm abm 3dnowprefetch "
        "cpuid_fault epb pti ssbd ibrs ibpb stibp tpr_shadow flexpriority ept vpid "
        "ept_ad fsgsbase tsc_adjust bmi1 avx2 smep bmi2 erms invpcid mpx rdseed adx "
        "smap clflushopt intel_pt xsaveopt xsavec xgetbv1 xsaves dtherm ida arat pln "
        "pts hwp hwp_notify hwp_act_window hwp_epp vnmi md_clear flush_l1d arch_capabilities"
    )

    class _FakePath:
        def read_text(self, **_kw):
            return f"model name\t: Intel(R) Core(TM) i7-8700\n{flags}\n"

    monkeypatch.setattr(lcc, "Path", lambda *_a, **_k: _FakePath())
    assert lcc.cpu_supports_prebuilt_llama_wheel() is False


def test_alder_lake_trusts_prebuilt_wheel(monkeypatch):
    flags = "flags\t\t: fpu avx avx2 avx_vnni sse4_2"

    class _FakePath:
        def read_text(self, **_kw):
            return flags

    monkeypatch.setattr(lcc, "Path", lambda *_a, **_k: _FakePath())
    assert lcc.cpu_supports_prebuilt_llama_wheel() is True


def test_safe_cmake_flags_use_avx2_baseline(monkeypatch):
    flags = "flags\t\t: fpu avx avx2 sse4_2"

    class _FakePath:
        def read_text(self, **_kw):
            return flags

    monkeypatch.setattr(lcc, "Path", lambda *_a, **_k: _FakePath())
    out = lcc.safe_source_cmake_flags()
    assert "x86-64-v3" in out
    assert "GGML_NATIVE=OFF" in out


def test_linux_installer_builds_cuda_on_the_cpu_safe_baseline():
    """The prebuilt CUDA wheel tuned for AVX-VNNI is no longer taken (it was never ELI's build): the
    CUDA build of the pin is made here, on the CPU-safe baseline, on every CPU."""
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "install.sh").read_text(encoding="utf-8")
    assert "_cpu_trusts_prebuilt_llama_wheel" in text
    nvidia = text[text.index("# NVIDIA: a CUDA build of the pin"):]
    assert "CPU-safe source build" in nvidia and "CPU-safe flags" in nvidia
    assert '-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=$_ARCHS $_safe' in nvidia


def test_startup_probes_llama_before_launch():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / "scripts" / "eli_startup.sh").read_text(
        encoding="utf-8"
    )
    assert "llama_backend_init" in text
    assert "repairing CPU backend" in text


# ── preflight: report an incompatible CPU instead of dying with SIGILL ─────────

import pytest as _pytest


@_pytest.fixture
def _preflight_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_CPU_PREFLIGHT", "1")
    monkeypatch.setattr(lcc, "_cache_file", lambda: tmp_path / "smoke.json")
    monkeypatch.setattr(lcc, "_memo", {})
    return tmp_path


def test_illegal_instruction_blocks_with_a_plain_message(_preflight_env, monkeypatch):
    monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: (False, "illegal instruction (x)"))
    msg = lcc.preflight_runtime()
    assert msg and "missing an instruction" in msg
    # the rebuild it names is of ELI's own build, with this CPU's flags
    assert "eli_env.py llama" in msg and "--force-reinstall" in msg and "cmake-flags" in msg


def test_a_healthy_runtime_passes(_preflight_env, monkeypatch):
    monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: (True, "ok"))
    assert lcc.preflight_runtime() is None


def test_an_inconclusive_failure_never_blocks(_preflight_env, monkeypatch):
    for detail in ("timeout", "ImportError: libfoo", ""):
        monkeypatch.setattr(lcc, "_memo", {})
        monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: (False, detail))
        assert lcc.preflight_runtime() is None


def test_the_verdict_is_cached_across_processes(_preflight_env, monkeypatch):
    calls = []
    monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: calls.append(1) or (False, "illegal instruction"))
    first = lcc.preflight_runtime()
    monkeypatch.setattr(lcc, "_memo", {})          # a fresh process: memo empty, file present
    assert lcc.preflight_runtime() == first and len(calls) == 1


def test_it_can_be_switched_off(_preflight_env, monkeypatch):
    monkeypatch.setenv("ELI_CPU_PREFLIGHT", "0")
    monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: (False, "illegal instruction"))
    assert lcc.preflight_runtime() is None


def test_the_gguf_loader_raises_instead_of_crashing(_preflight_env, monkeypatch, tmp_path):
    import eli.cognition.gguf_inference as gi
    model = tmp_path / "m.gguf"
    model.write_bytes(b"GGUF" + b"\0" * 64)
    monkeypatch.setattr(gi, "get_model_path", lambda: model)
    monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: (False, "illegal instruction"))
    monkeypatch.setattr(gi, "_llm", None)
    from eli.cognition.model_load_diagnostics import ModelLoadError
    with _pytest.raises(ModelLoadError) as ei:
        gi.load_model(force_reload=True)
    assert "missing an instruction" in str(ei.value)


def test_a_rebuilt_engine_is_told_from_the_one_before_without_importing_it(_preflight_env, monkeypatch):
    """The packaged apps' engine was built again for every level of processor under the same version:
    a verdict keyed by the version alone was kept for a build it never measured. The identity is read
    from the native libraries, without the import (which starts the engine)."""
    pkg = _preflight_env / "llama_cpp"
    (pkg / "lib").mkdir(parents=True)
    (pkg / "__init__.py").write_text("raise SystemExit('imported')\n", encoding="utf-8")
    (pkg / "lib" / "libggml-cpu.so").write_bytes(b"x")
    before = lcc.runtime_identity(pkg)
    (pkg / "lib" / "libggml-cpu-x64.so").write_bytes(b"xy")
    assert before and lcc.runtime_identity(pkg) != before
    assert lcc.runtime_identity(_preflight_env / "nowhere") == ""
    calls = []
    monkeypatch.setattr(lcc, "runtime_smoke_test", lambda **k: calls.append(1) or (True, "ok"))
    for identity in ("one build", "one build", "the same version, built again"):
        monkeypatch.setattr(lcc, "runtime_identity", lambda *a, **k: identity)
        monkeypatch.setattr(lcc, "_memo", {})
        assert lcc.preflight_runtime() is None
    assert len(calls) == 2
