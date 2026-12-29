"""Locks on suppressing C-level stderr, and on not over-suppressing it.

A launch of the shipped AppImage printed, before ELI had done anything wrong:
the ALSA/JACK enumeration storm from PortAudio, "neural backend unavailable"
six times, and ~20 copies of llama.cpp's "init: embeddings required but some
input tokens were not marked as outputs -> overriding". Every one of those is
harmless, and together they made a completely healthy boot read as a crash.

None of it is reachable from Python: llama.cpp, PortAudio and JACK write to
fd 2 from C, below anything sys.stderr or a `verbose=False` flag controls.

The risk in fixing it is obvious and is what most of these tests are about —
a suppressor that leaks, that swallows a real diagnosis, or that eats the
return value is worse than the noise it removes.
"""
import os
import subprocess
import sys

import pytest

from eli.utils.native_io import quiet_native_stderr

_WRITER = (
    "import os,sys;"
    "os.write(2, b'NATIVE_NOISE\\n');"
    "os.write(1, b'REAL_RESULT\\n')"
)


def _run(code: str):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)


def test_native_stderr_is_actually_silenced():
    out = _run(
        "from eli.utils.native_io import quiet_native_stderr\n"
        f"with quiet_native_stderr():\n    {_WRITER}\n"
    )
    assert "NATIVE_NOISE" not in out.stderr, "fd-2 write escaped the suppressor"


def test_stdout_is_untouched():
    """The mic probe reports LIVE/DEAD on stdout from inside the guard."""
    out = _run(
        "from eli.utils.native_io import quiet_native_stderr\n"
        f"with quiet_native_stderr():\n    {_WRITER}\n"
    )
    assert "REAL_RESULT" in out.stdout


def test_stderr_works_again_afterwards():
    """A leaked descriptor would silently blind the whole process."""
    out = _run(
        "from eli.utils.native_io import quiet_native_stderr\n"
        "import os\n"
        "with quiet_native_stderr():\n    os.write(2, b'INSIDE\\n')\n"
        "os.write(2, b'AFTER\\n')\n"
    )
    assert "AFTER" in out.stderr
    assert "INSIDE" not in out.stderr


def test_stderr_is_restored_even_when_the_body_raises():
    out = _run(
        "from eli.utils.native_io import quiet_native_stderr\n"
        "import os\n"
        "try:\n"
        "    with quiet_native_stderr():\n        raise ValueError('boom')\n"
        "except ValueError:\n    pass\n"
        "os.write(2, b'AFTER\\n')\n"
    )
    assert "AFTER" in out.stderr


def test_exceptions_propagate():
    """Silencing output must not silence failures."""
    with pytest.raises(ValueError):
        with quiet_native_stderr():
            raise ValueError("boom")


def test_disabled_passes_stderr_through():
    out = _run(
        "from eli.utils.native_io import quiet_native_stderr\n"
        f"with quiet_native_stderr(enabled=False):\n    {_WRITER}\n"
    )
    assert "NATIVE_NOISE" in out.stderr


def test_nesting_restores_correctly():
    out = _run(
        "from eli.utils.native_io import quiet_native_stderr\n"
        "import os\n"
        "with quiet_native_stderr():\n"
        "    with quiet_native_stderr():\n        os.write(2, b'INNER\\n')\n"
        "    os.write(2, b'OUTER\\n')\n"
        "os.write(2, b'AFTER\\n')\n"
    )
    assert "AFTER" in out.stderr
    assert "INNER" not in out.stderr and "OUTER" not in out.stderr


def test_does_not_leak_descriptors():
    """Called once per embedding — a leak here exhausts the process."""
    before = len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else None
    if before is None:
        pytest.skip("no /proc/self/fd on this platform")
    for _ in range(200):
        with quiet_native_stderr():
            pass
    after = len(os.listdir("/proc/self/fd"))
    assert after <= before + 1, f"descriptor leak: {before} -> {after}"


def test_embedding_prints_nothing_and_loading_is_not_hushed(tmp_path, monkeypatch, capfd):
    """llama.cpp writes a line for every text it embeds; what it says while loading is kept, or a failed load is silent."""
    import inspect
    pytest.importorskip("llama_cpp")
    from eli.memory import vector_store
    from tests._tiny_embedder import use
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(vector_store, "_store", None)
    store = use(monkeypatch, tmp_path / "wren.gguf")
    capfd.readouterr()
    assert store.embed_text("the tide tables", role="document") and store.embed_text("when is high tide?")
    assert capfd.readouterr().err == ""
    store.close()
    assert inspect.getsource(vector_store).count("with quiet_native_stderr():") == 1


def test_mic_probe_runs_under_the_alsa_guard():
    """_run_probe was the one PyAudio construction in mic_resolver not wrapped,
    and it is the probe that actually runs at startup."""
    import inspect

    from eli.perception import mic_resolver

    src = inspect.getsource(mic_resolver._run_probe)
    guard_at = src.index("_quiet_alsa()")
    audio_at = src.index("pyaudio.PyAudio()")
    assert guard_at < audio_at, "PyAudio is constructed outside the ALSA guard"
