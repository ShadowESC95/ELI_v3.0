"""System volume: Linux's fallback chain, and Windows' default output device through pycaw
(faked as the pinned release shapes it, so it runs on every OS)."""
from __future__ import annotations

import os
import sys

import pytest
import shutil


def test_linux_set_volume_tries_wpctl_first(monkeypatch, as_host):
    from eli.utils import platform_compat as pc
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        class R:
            returncode = 0
        return R()

    as_host("linux")
    monkeypatch.setattr(shutil, "which", lambda name: name == "wpctl")
    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    assert pc.set_volume(50) is True
    assert calls[0][0] == "wpctl"


def test_linux_set_volume_falls_back_to_amixer(monkeypatch, as_host):
    from eli.utils import platform_compat as pc
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        class R:
            returncode = 0
        return R()

    as_host("linux")
    monkeypatch.setattr(shutil, "which", lambda name: name == "amixer")
    monkeypatch.setattr(pc.subprocess, "run", fake_run)
    assert pc.set_volume(40) is True
    assert calls[0][0] == "amixer"


class _Endpoint:
    """IAudioEndpointVolume as Windows answers it: a 0.0-1.0 level and a mute flag."""

    def __init__(self, level):
        self.level, self.muted = level, 0

    def GetMasterVolumeLevelScalar(self):
        return self.level

    def SetMasterVolumeLevelScalar(self, level, context):
        self.level = level

    def SetMute(self, muted, context):
        self.muted = muted

    def GetMute(self):
        return self.muted


def _as_windows(monkeypatch, get_speakers, *, installed=True):
    """pycaw and comtypes stood in for, no Windows behind them; `get_speakers` is GetSpeakers."""
    import sys
    import types
    from eli.utils import platform_compat as pc
    for flag, on in (("WINDOWS", True), ("LINUX", False), ("MACOS", False), ("ANDROID", False)):
        monkeypatch.setattr(pc, flag, on)
    monkeypatch.setattr(pc, "windows_press_keys", lambda *a, **k: False)
    comtypes = types.ModuleType("comtypes")
    comtypes.CLSCTX_ALL = object()
    comtypes.CoInitialize = lambda: None
    pycaw = types.ModuleType("pycaw.pycaw")
    pycaw.IAudioEndpointVolume = type("IAudioEndpointVolume", (), {"_iid_": object()})
    pycaw.AudioUtilities = types.SimpleNamespace(GetSpeakers=get_speakers)
    monkeypatch.setitem(sys.modules, "comtypes", comtypes)
    monkeypatch.setitem(sys.modules, "pycaw", types.ModuleType("pycaw"))
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", pycaw if installed else None)
    return pc, pycaw


def test_windows_volume_reaches_the_device_pinned_pycaw_hands_back(monkeypatch):
    """The pinned pycaw's GetSpeakers() is an AudioDevice with an EndpointVolume and no Activate: ELI
    called Activate, the AttributeError was swallowed, and the volume was never read, set or muted
    (the wake word's duck lowered nothing)."""
    endpoint = _Endpoint(0.42)

    class AudioDevice:
        @property
        def EndpointVolume(self):
            return endpoint

    pc, _ = _as_windows(monkeypatch, AudioDevice)
    assert pc.get_volume() == 42
    assert pc.set_volume(30) is True and endpoint.level == 0.30
    assert pc.set_muted(True) is True and endpoint.muted == 1
    assert pc.set_muted(None) is True and endpoint.muted == 0, "turned to the other"
    assert pc.volume_problem() == {"reason": "", "install": None}


def test_windows_volume_still_reaches_the_device_older_pycaw_hands_back(monkeypatch):
    endpoint = _Endpoint(0.5)
    activated = []

    class IMMDevice:
        def Activate(self, iid, context, params):
            activated.append(iid)
            return type("Unknown", (), {"QueryInterface": lambda self, iface: endpoint})()

    pc, pycaw = _as_windows(monkeypatch, IMMDevice)
    assert pc.get_volume() == 50
    assert activated == [pycaw.IAudioEndpointVolume._iid_]


def test_a_windows_volume_failure_says_what_failed(monkeypatch):
    """Every failure said "Install pycaw/comtypes", to people who had them installed."""
    from eli.integrations.mpris import playerctl_backend as pb
    monkeypatch.setattr(pb, "_has", lambda tool: False)

    def no_device():
        raise OSError("Element not found")

    _as_windows(monkeypatch, no_device)
    for res in (pb.get_volume(), pb.set_volume(20), pb.mute(True)):
        assert res["ok"] is False
        assert "could not be opened" in res["error"] and "Element not found" in res["error"]
        assert "install" not in res["error"].lower() and not res.get("install_hint")

    _as_windows(monkeypatch, no_device, installed=False)
    res = pb.set_volume(20)
    assert "not installed" in res["error"] and res["install_hint"] == "pip install pycaw comtypes"


def test_windows_outputs_are_its_render_endpoints_with_its_default_marked(monkeypatch):
    """The list of outputs was Plug and Play's audio endpoints with the first marked the default, and
    that could be a microphone."""
    import types

    class AudioDevice:
        def __init__(self, endpoint, name):
            self.id, self.FriendlyName = endpoint, name

    default = AudioDevice("{0.0.0.00000000}.{b}", "Headphones (Studio)")
    asked = []
    pc, pycaw = _as_windows(monkeypatch, lambda: default)
    pycaw.EDataFlow = types.SimpleNamespace(eRender=types.SimpleNamespace(value=0))
    pycaw.DEVICE_STATE = types.SimpleNamespace(ACTIVE=types.SimpleNamespace(value=1))
    pycaw.AudioUtilities.GetAllDevices = lambda flow, state: asked.append((flow, state)) or [
        AudioDevice("{0.0.0.00000000}.{a}", "Speakers (USB DAC)"), default]
    assert pc.windows_output_devices() == [
        {"endpoint": "{0.0.0.00000000}.{a}", "name": "Speakers (USB DAC)", "is_default": False},
        {"endpoint": "{0.0.0.00000000}.{b}", "name": "Headphones (Studio)", "is_default": True}]
    assert asked == [(0, 1)], "not the active render endpoints alone"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="wpctl is Linux's")
def test_a_level_said_is_set_and_held_to_the_scale(monkeypatch, tmp_path):
    """"Volume to 40" comes from the parser as a level with no direction, which set nothing once the voice
    layer that caught it was gone. A wpctl of the test's own, first on PATH, takes the level and reads it back."""
    from eli.execution.executor_enhanced import execute
    wpctl = tmp_path / "wpctl"
    wpctl.write_text(f"#!{sys.executable}\nimport pathlib, sys\nheld = pathlib.Path(__file__).with_name('level')\n"
                     "if sys.argv[1] == '--version':\n    print('wpctl')\nelif sys.argv[1] == 'set-volume':\n    held.write_text(sys.argv[3].rstrip('%'))\n"
                     "else:\n    print('Volume: %.2f' % (int(held.read_text()) / 100))\n", encoding="utf-8")
    wpctl.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    said = execute("VOLUME", {"level": 40, "percent": 40, "mode": "absolute"})
    assert said["ok"] and said["content"] == "Volume set to 40%" and (tmp_path / "level").read_text() == "40"
    assert execute("VOLUME", {"level": 150})["content"] == "Volume set to 100%"
    assert execute("VOLUME", {})["content"] == "Volume is 100%"
