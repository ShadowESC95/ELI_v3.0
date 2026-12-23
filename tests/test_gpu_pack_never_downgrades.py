"""A GPU pack must never leave a user worse off than no pack at all.

Shipped defect, seen on a machine whose GPU worked minutes earlier:

    [21:20:17] llama.cpp GPU offload support: False
    [21:20:17] GPU offload unavailable at runtime -> forcing CPU-safe tuning
               (gpu_layers=0, batch<=128)

The tuner had already computed the right answer in the same log --
"gpu_layers=29 for 6442MB free VRAM" -- and then forced 0 because the runtime
said offload was unavailable.

Cause: `preload_native_libs()` preloaded only the CUDA libraries. A Vulkan pack
needs the system Vulkan LOADER (libvulkan.so.1), which the pack cannot ship
because it belongs to the GPU driver. Outside the bundle it resolved normally;
inside, where LD_LIBRARY_PATH points at the app's own libraries, it did not, so
ggml dropped the Vulkan backend. The pack then shadowed a BUNDLED runtime that
was both newer and able to run the model -- the user lost the GPU *and* model
support in one step.

Two independent layers now prevent that, because this ships to arbitrary users
on arbitrary hardware and neither layer alone is enough:

  1. install time  -- a pack that cannot offload is rejected and deleted.
  2. every start   -- a pack that cannot offload HERE is unloaded and the
                      bundled runtime takes over. Install-time checks run in
                      the installing shell; the app runs inside the bundle,
                      and those are different environments.
"""
from pathlib import Path

import pytest

PACK = Path("packaging/pyinstaller/eli_gpu_pack.py")
HOOK = Path("packaging/pyinstaller/rthook_eli_frozen_paths.py")


def _code(p: Path) -> str:
    return "\n".join(l for l in p.read_text(encoding="utf-8").splitlines()
                     if not l.strip().startswith("#"))


# ── the Vulkan loader must be preloaded, not just CUDA ─────────────────────
def test_preloader_loads_the_vulkan_loader():
    code = _code(PACK)
    body = code[code.index("def preload_native_libs"):]
    assert "libvulkan.so.1" in body, \
        "only the CUDA libs are preloaded; a Vulkan pack cannot bind its loader"
    assert "find_library" in body, "no portable lookup for the driver's loader"


def test_preloader_loads_the_ggml_backends():
    """A backend that cannot find libggml-base is skipped silently, which is
    indistinguishable from 'this machine has no GPU'."""
    body = _code(PACK)
    body = body[body.index("def preload_native_libs"):]
    for lib in ("libggml-base.so*", "libggml-vulkan.so*", "libggml-cuda.so*"):
        assert lib in body, f"{lib} is not preloaded"


def test_windows_preloads_the_vulkan_runtime_too():
    body = _code(PACK)
    body = body[body.index("def preload_native_libs"):]
    assert "vulkan-1.dll" in body


# ── layer 1: install must prove offload, not just import ───────────────────
def test_install_verify_requires_actual_offload():
    body = _code(PACK)
    probe = body[body.index("def _verify("):]
    assert "llama_supports_gpu_offload()" in probe, \
        "install verification still passes a pack that cannot use the GPU"
    assert "gpu-pack-verify-no-offload" in probe


def test_install_verify_preloads_vulkan_before_probing():
    """The probe must set up the same environment the app will, or it proves
    nothing about the app."""
    body = _code(PACK)
    probe = body[body.index("def _verify("):]
    assert "libvulkan.so.1" in probe
    assert "libggml-base.so*" in probe


def test_a_pack_that_cannot_offload_is_removed_and_explained():
    body = PACK.read_text(encoding="utf-8")
    assert "shadow the bundled" in body, \
        "the failure message does not say why keeping the pack would be worse"


# ── layer 2: every start must re-prove it, in THIS environment ─────────────
def test_activation_verifies_offload_in_this_environment():
    code = _code(HOOK)
    assert "activate_gpu_pack_runtime" in code, \
        "the pack is activated on an install-time marker alone"
    assert "_pack_live" in code
    pack_code = PACK.read_text(encoding="utf-8")
    assert "llama_supports_gpu_offload()" in pack_code
    assert "llama_backend_init()" in pack_code


def test_a_dead_pack_is_removed_from_path_and_module_cache():
    """Dropping it from sys.path is not enough: the already-imported copy would
    keep serving from sys.modules."""
    code = _code(HOOK)
    assert "deactivate_gpu_pack_runtime" in code
    pack_code = PACK.read_text(encoding="utf-8")
    assert "sys.path.remove" in pack_code
    assert "sys.modules.pop" in pack_code
    assert 'k.startswith("llama_cpp.")' in pack_code


def test_fallback_tells_the_user_what_happened():
    body = HOOK.read_text(encoding="utf-8")
    assert "using bundled CPU runtime" in body
    assert "--install-gpu-pack --force" in body, "no remedy offered"


@pytest.mark.parametrize("outdated,warned", [("0.3.36.1", False), (None, True)])
def test_the_retry_warning_is_only_for_a_pack_the_start_up_will_not_update(tmp_path, monkeypatch, outdated, warned):
    """A pack of an earlier ELI's llama.cpp drew "installed but not active ... Retry ... --force", and the start-up then
    updated it by itself and used it: the warning is for a pack of this build's runtime that still did not start."""
    import importlib.util
    import sys
    import types
    spec = importlib.util.spec_from_file_location("rthook_under_test", HOOK)
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    root = tmp_path / "ELI_v3"
    (root / "runtime" / "gpu" / "llama_cpp").mkdir(parents=True)
    (root / "runtime" / "gpu" / ".gpu_pack_ok").write_text("ok")
    (root / "runtime" / ".gpu_choice").write_text("gpu-vulkan")
    pack = types.SimpleNamespace(activate_gpu_pack_runtime=lambda *a, **k: False, outdated_pack=lambda *a: outdated,
                                 deactivate_gpu_pack_runtime=lambda *a: None)
    monkeypatch.setitem(sys.modules, "eli_gpu_pack", pack)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("ELI_PROJECT_ROOT", raising=False)
    monkeypatch.delenv("ELI_DISABLE_GPU_PACK", raising=False)
    said = []
    for name, value in (("_ensure_safe_cwd", lambda: None), ("_user_root", lambda: root), ("_seed", lambda *a: None),
                        ("_bundle_dir", lambda: tmp_path), ("_pin_env_for_root", lambda *a: None), ("_warn", said.append)):
        monkeypatch.setattr(hook, name, value)
    hook._pin_frozen_root()
    assert any("not active this session" in w for w in said) is warned, said


def test_the_opt_out_still_exists():
    """A user must still be able to bypass a pack deliberately."""
    assert "ELI_DISABLE_GPU_PACK" in _code(HOOK)


# ── live: the pack installed on this machine must satisfy the contract ─────
def test_installed_pack_reports_offload_after_preload(machine_gpu):
    """In a process of its own: a pack's native libraries never leave the process that loads them, and
    this run has others. Two builds in one process end in a double free."""
    import subprocess
    import sys
    gpu_dir = Path.home() / ".local/share/ELI_v2/runtime/gpu"
    if not (gpu_dir / "llama_cpp").is_dir():
        pytest.skip("no GPU pack installed on this machine")
    check = ("import sys; sys.path.insert(0, sys.argv[1]); import eli_gpu_pack as g; g.preload_native_libs(sys.argv[2]); "
             "ok, detail = g._verify(__import__('pathlib').Path(sys.argv[2])); print(detail[:200]); sys.exit(0 if ok else 1)")
    done = subprocess.run([sys.executable, "-c", check, str(PACK.parent), str(gpu_dir)],
                          capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, f"the installed pack fails its own contract: {done.stdout[-200:]} {done.stderr[-200:]}"


# ── layer 3: a pack that cannot READ the model must step aside by itself ───


def test_deactivation_is_a_noop_when_no_pack_is_active(monkeypatch):
    """Must be safe to call on a plain pip install with no pack at all."""
    import sys as _s
    from eli.cognition import model_load_diagnostics as mld
    monkeypatch.setattr(_s, "path", [p for p in _s.path if "runtime/gpu" not in p])
    assert mld.deactivate_gpu_pack() is False


def test_loader_retries_on_the_bundle_instead_of_instructing_the_user():
    src = Path("eli/cognition/gguf_inference.py").read_text(encoding="utf-8")
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
    assert "deactivate_gpu_pack" in code, \
        "an unreadable-model failure still ends in an error instead of a retry"
    assert "gpu_pack_is_too_old" in code, "the retry is not conditioned on the pack"


def test_the_bundle_retry_is_not_attempted_for_recoverable_failures(monkeypatch):
    """Out of memory is planned again; dropping the GPU pack for it would turn a memory problem into a
    permanent slowdown. Only a file the pack cannot read drops it (gguf_inference._build_with_plan)."""
    import pytest
    from eli.cognition import model_load_diagnostics as mld
    from tests.test_model_load_diagnostics import _failing_load, _fake_plan
    dropped = []
    gi, calls = _failing_load(monkeypatch, ["cudaMalloc failed: out of memory"])
    monkeypatch.setattr(mld, "gpu_pack_is_too_old", lambda: True)
    monkeypatch.setattr(mld, "deactivate_gpu_pack", lambda: dropped.append(1) or True)
    with pytest.raises(mld.ModelLoadError):
        gi._build_with_plan(_fake_plan(), object(), "m.gguf")
    assert dropped == [] and len(calls) == 3
