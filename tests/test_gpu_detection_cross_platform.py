"""GPU detection must work on every OS, not just the one it was written on.

Reported: "the OS not recognising and using the GPU (this worked around 20/30
releases ago)". It is a real regression and it was one line.

`detect_hardware()` reads free VRAM from `nvidia-smi`. When that call fails --
which on Windows it routinely does, because the driver installs nvidia-smi into
System32 and the CUDA toolkit into its own directory, and neither is reliably
on PATH inside a frozen app -- the code fell through to a fallback gated on:

    if not hw.has_gpu and sys.platform.startswith("linux") and _nvidia_driver_loaded():

Every signal behind that gate is Linux-only (/proc/driver/nvidia,
/sys/module/nvidia, /sys/bus/pci). So off Linux there was NO fallback at all:
has_gpu stayed False, the smart loader sized 0 offloaded layers, and a working
card ran on CPU. The kernel-signal rewrite made Linux robust and silently left
Windows and macOS with nothing.
"""
import os
import sys
from pathlib import Path

import pytest

from eli.core import hardware_profile as hp


@pytest.mark.parametrize("fn,empty", [("_windows_dxgi_adapters", None), ("_macos_gpus", []),
                                      ("_macos_accelerators", None), ("_linux_drm_gpus", [])])
def test_native_enumerators_are_safe_off_platform(fn, empty):
    """Each must no-op rather than raise on the wrong OS -- they run inside
    detect_hardware() on every start."""
    own = {"_windows_dxgi_adapters": "win32", "_macos_gpus": "darwin", "_macos_accelerators": "darwin",
           "_linux_drm_gpus": "linux"}[fn]
    if not sys.platform.startswith(own):
        assert getattr(hp, fn)() == empty


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands where the driver's program is")
@pytest.mark.parametrize("smi,cards", [
    ("echo 'NVIDIA GeForce RTX 2060 SUPER, 8192, 100, 8092, 3, 40, 12, 175, 595.91'", 1),
    ("echo 'Failed to initialize NVML: Driver/library version mismatch'; echo 'NVML library version: 595.91'; exit 18", 0),
    ("echo \"NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver.\"; exit 9", 0),
    ("echo 'NVML library version: 595.91'", 0),
    ("echo 'No devices were found'", 0),
])
def test_what_a_broken_driver_says_is_never_a_card(tmp_path, monkeypatch, smi, cards):
    """Its second line was taken for a card's name, and a CUDA engine was built for it."""
    (tmp_path / "nvidia-smi").write_text(f"#!/bin/sh\n{smi}\n")
    (tmp_path / "nvidia-smi").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert len(hp._nvidia_cards() or []) == cards


def test_detect_hardware_reports_consistently():
    hw = hp.detect_hardware()
    assert hw.cpu_threads >= 1
    if hw.has_gpu:
        assert hw.gpu_name, "GPU reported with no name"
        assert hw.free_vram_mb > 0, "GPU reported with no usable VRAM"
        assert hw.free_vram_mb <= hw.total_vram_mb, "free VRAM exceeds total"


def test_confirmed_no_gpu_is_not_marked_uncertain(monkeypatch, quiet_gpu_sources):
    monkeypatch.setattr(sys, "platform", "linux")

    hw = hp._detect_hardware_impl()
    assert hw.has_gpu is False
    assert hw.gpu_detection_uncertain is False, (
        "a genuinely GPU-less machine must not be flagged uncertain"
    )
    assert hw.gpu_name == "CPU only"


def test_probe_failure_with_real_gpu_present_is_marked_uncertain(monkeypatch, quiet_gpu_sources):
    """A GPU PCI device exists (kernel sees it) but every vendor-specific probe
    above failed to characterize it (here an AMD card whose driver counters cannot be read) --
    this must NOT be reported the same way as a confirmed GPU-less machine."""
    monkeypatch.setattr(hp, "_linux_drm_gpus", lambda: [("amd", Path("/nonexistent/0000:03:00.0"))])
    monkeypatch.setattr(sys, "platform", "linux")

    hw = hp._detect_hardware_impl()
    assert hw.has_gpu is False, "still safe to default to no-offload when uncertain"
    assert hw.gpu_detection_uncertain is True, (
        "a real GPU PCI device that no probe could characterize must be "
        "flagged uncertain, not silently reported as 'no GPU'"
    )
    assert hw.gpu_name != "CPU only", (
        "an uncertain detection must not use the same label as a confirmed negative"
    )


def test_gpu_detection_uncertain_defaults_false_and_round_trips_to_dict():
    hw = hp.HardwareProfile()
    assert hw.gpu_detection_uncertain is False
    assert hp.HardwareProfile(gpu_detection_uncertain=True).to_dict()["gpu_detection_uncertain"] is True
