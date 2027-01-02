"""Live session report (2026-10-02): "why the fuck is my LAN server not working" — uvicorn's
WebSocket support needs websockets>=14 (the ServerProtocol class), but websockets was never a
pinned dependency of its own anywhere in the requirements files; uvicorn>=0.27 was listed
unpinned, so whatever websockets happened to already be on the system (here, an old
dist-packages copy) silently won and broke the import uvicorn needs for WS support.

The requirements pin websockets>=14.0, and a server that starts on a machine with an older one installs what it
needs (eli/runtime/package_bootstrap.py), with the net on.
"""
import sys
from pathlib import Path

import pytest

from eli.runtime import package_bootstrap as bootstrap

ROOT = Path(__file__).resolve().parents[1]

REQUIREMENTS_FILES = [
    "requirements.txt",
    "requirements-windows.txt",
    "requirements-macos.txt",
    "requirements-full.txt",
    "requirements-android.txt",
    "requirements-test.txt",
]


def test_every_requirements_file_pins_websockets_explicitly():
    for name in REQUIREMENTS_FILES:
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "websockets>=14.0" in text, f"{name} missing an explicit websockets pin"


def test_pyproject_server_and_test_extras_pin_websockets():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert text.count("websockets>=14.0") >= 2


def test_a_release_too_old_to_have_the_name_counts_as_missing(tmp_path, monkeypatch):
    for package, holds in (("sockets_before", "Server = 1"), ("sockets_since", "ServerProtocol = 1")):
        (tmp_path / package).mkdir()
        (tmp_path / package / "__init__.py").write_text("")
        (tmp_path / package / "server.py").write_text(holds)
    monkeypatch.syspath_prepend(str(tmp_path))
    asked = [f"{p}.server:ServerProtocol" for p in ("sockets_before", "sockets_since", "sockets_never")]
    assert bootstrap.missing_modules(asked) == ["sockets_before", "sockets_never"]
    assert "websockets.server:ServerProtocol" in bootstrap._SERVER_MODULES


@pytest.fixture()
def a_python(tmp_path, monkeypatch):
    """A Python whose pip writes down what it was asked and, as Debian's and Ubuntu's own does, refuses to install
    into the system unless told to."""
    if sys.platform == "win32":
        pytest.skip("the refusal is a Linux system Python's")
    log, program = tmp_path / "asked.txt", tmp_path / "python3"
    program.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\ncase "$*" in *--break-system-packages*) exit 0;; esac\n'
                       'echo "error: externally-managed-environment" >&2\nexit 1\n')
    program.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(program))
    return lambda: log.read_text().splitlines() if log.exists() else []


def test_nothing_is_downloaded_while_the_net_is_off(a_python, monkeypatch):
    """Starting the server with a package missing ran pip whatever the net switch said."""
    from eli.runtime import device_drivers
    monkeypatch.setenv("ELI_OFFLINE", "1")
    assert bootstrap.pip_install("websockets>=14.0") is False
    wanting = next((d["name"] for d in device_drivers.driver_status() if d["pip"] and not d["installed"]), None)
    if wanting:
        refused = device_drivers.install_driver(wanting)
        assert refused["ok"] is False and refused["offline"] and "Net toggle" in refused["error"]
    assert a_python() == []


def test_a_system_python_that_refuses_is_asked_once_more_in_its_own_words(a_python, monkeypatch):
    monkeypatch.setenv("ELI_OFFLINE", "0")
    assert bootstrap.pip_install("websockets>=14.0") is True
    plain = "-m pip install --quiet websockets>=14.0"
    assert a_python() == [plain, plain + " --break-system-packages"]
