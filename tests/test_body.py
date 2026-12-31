"""ELI's body (eli/body): its own code and the machine it lives on. The machine lists are tried with what other systems say, since
the computer a test runs on is only one of the many ELI is used on."""
from __future__ import annotations

import subprocess
import time

import pytest

from eli import body
from eli.body import machine
from eli.body.machine import Thing
from eli.body.source import Source


@pytest.fixture()
def fresh(tmp_path, monkeypatch):
    """A body store of this test's own."""
    from eli.core import paths
    (tmp_path / "db").mkdir()
    monkeypatch.setattr(paths, "db_dir", lambda: tmp_path / "db")
    return tmp_path


@pytest.fixture()
def tree(fresh):
    root = fresh / "code"
    for name, text in {
        "eli/__init__.py": "",
        "eli/hear/__init__.py": '"""What it hears."""\n',
        "eli/hear/ear.py": "from eli.think.mind import ponder\n\n\ndef listen(sound):\n    \"\"\"Take a sound in.\"\"\"\n    return ponder(sound)\n",
        "eli/think/__init__.py": '"""How it thinks."""\n',
        "eli/think/mind.py": "import json\n\n\ndef ponder(what):\n    return json.dumps(what)\n\n\ndef idle():\n    return None\n",
        "eli/think/work_loop.py": "from eli.think import mind\n\n\ndef go():\n    return mind.idle()\n",
    }.items():
        at = root / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text, encoding="utf-8")
    return root


def test_every_function_and_what_it_is_joined_to_is_known(tree):
    s = Source(tree, "1")
    s.look()
    ponder = s.defined(["ponder"])["ponder"]
    assert ponder == ("eli/think/mind.py", "ponder")
    assert ("eli/hear/ear.py", "listen") in s.used_by(ponder)
    assert ("eli/think/mind.py", "idle") in s.uses(("eli/think/work_loop.py", "go")), "an attribute of an imported module"
    assert ("", "json") in s.uses(ponder)
    assert "def ponder(what):" in s.lines(ponder)
    assert {r["path"]: r["about"] for r in s.regions()}["eli/hear"] == "What it hears."


def test_an_everyday_word_is_not_taken_for_a_file(tree):
    s = Source(tree, "1")
    s.look()
    assert s.named("how does hear work with think") == ["eli/hear", "eli/think"]
    assert s.named("what is in work_loop") == ["eli/think/work_loop.py"]


def test_what_a_version_changed_is_known_without_git(tree):
    Source(tree, "1").look()
    (tree / "eli/think/mind.py").write_text("def ponder(what):\n    return repr(what)\n", encoding="utf-8")
    (tree / "eli/think/dream.py").write_text("def dream():\n    return 1\n", encoding="utf-8")
    s = Source(tree, "2")
    assert s.look() == ["eli/think/dream.py", "eli/think/mind.py"]
    changed = {c.path: c for c in s.changed("1", "2")}
    assert changed["eli/think/dream.py"].what == "new"
    assert changed["eli/think/mind.py"].parts == {"new": [], "gone": ["idle"], "changed": ["ponder"]}
    assert "-    return json.dumps(what)" in s.difference("eli/think/mind.py", "1")
    assert s.look() == [], "nothing is read twice"


def test_an_everyday_linux_machine(tmp_path):
    sys_dir, proc = tmp_path / "sys", tmp_path / "proc"
    edid = b"\x00" * 54 + b"\x00\x00\x00\xfc\x00" + b"Desk 27\n     " + b"\x00" * 20
    for name, text in {
        "sys/class/dmi/id/sys_vendor": "Example", "sys/class/dmi/id/product_name": "Notebook 14\n",
        "sys/class/video4linux/video0/name": "Integrated Camera\n", "sys/class/input/input3/name": "Example Touchpad\n",
        "sys/class/input/input4/name": "Speaker Card Front Mic\n", "sys/bus/usb/devices/1-1/product": "Desk Mouse\n",
        "sys/bus/usb/devices/1-1/manufacturer": "Example\n", "sys/bus/usb/devices/usb1/product": "xHCI Host Controller\n",
        "sys/block/nvme0n1/device/model": "Fast Disk 1\n", "sys/block/nvme0n1/size": "2097152\n", "sys/block/nvme0n1/queue/rotational": "0\n",
        "sys/class/drm/card0-eDP-1/status": "connected\n", "sys/class/drm/card0-eDP-1/modes": "1920x1200\n1280x800\n",
        "sys/class/drm/card0-HDMI-A-1/status": "disconnected\n",
        "sys/class/power_supply/BAT0/type": "Battery\n", "sys/class/power_supply/BAT0/model_name": "Pack 9\n",
        "sys/class/power_supply/hid-1/type": "Battery\n", "sys/class/power_supply/hid-1/scope": "Device\n",
        "proc/asound/cards": " 0 [Card           ]: HDA-Intel - Speaker Card\n                      Speaker Card at 0x1\n",
    }.items():
        at = tmp_path / name
        at.parent.mkdir(parents=True, exist_ok=True)
        at.write_text(text, encoding="utf-8")
    (sys_dir / "class/drm/card0-eDP-1/edid").write_bytes(edid)
    (proc / "asound/card0/pcm0p").mkdir(parents=True)
    assert set(machine.linux_things(sys_dir, proc)) == {
        Thing("computer", "Example Notebook 14"), Thing("camera", "Integrated Camera"), Thing("sound device", "Speaker Card", "plays"),
        Thing("input device", "Example Touchpad"), Thing("USB device", "Desk Mouse", "Example"),
        Thing("disk", "Fast Disk 1", "1 GiB, solid state"), Thing("screen", "Desk 27", "eDP-1, 1920x1200"), Thing("battery", "Pack 9")}


def test_a_small_board_and_a_container(tmp_path):
    """An ARM board names itself in its device tree; a container lists nothing, and that is no fault."""
    at = tmp_path / "proc/device-tree/model"
    at.parent.mkdir(parents=True)
    at.write_text("Example Board 5 Rev 1.0\0", encoding="utf-8")
    assert list(machine.linux_things(tmp_path / "sys", tmp_path / "proc")) == [Thing("computer", "Example Board 5 Rev 1.0")]
    assert list(machine.linux_things(tmp_path / "none", tmp_path / "none")) == []


def test_a_mac():
    told = {"SPHardwareDataType": [{"machine_name": "MacBook Air", "machine_model": "Mac14,2", "chip_type": "Apple M2",
                                    "serial_number": "PRIVATE", "platform_UUID": "PRIVATE"}],
            "SPDisplaysDataType": [{"sppci_model": "Apple M2", "spdisplays_ndrvs": [{"_name": "Color LCD", "_spdisplays_resolution": "1470 x 956"}]}],
            "SPUSBDataType": [{"_name": "USB31Bus", "_items": [{"_name": "Hub", "_items": [{"_name": "Desk Mouse"}]}]}, {"_name": "USB30Bus"}],
            "SPCameraDataType": [{"_name": "FaceTime HD Camera"}], "SPNVMeDataType": [{"_name": "Apple SSD", "_items": [{"_name": "APPLE SSD AP0512Z"}]}]}
    things = set(machine.mac_things(told))
    assert things == {Thing("computer", "MacBook Air Mac14,2", "Apple M2"), Thing("screen", "Color LCD", "1470 x 956"),
                      Thing("USB device", "Desk Mouse"), Thing("camera", "FaceTime HD Camera"), Thing("disk", "APPLE SSD AP0512Z")}
    assert "PRIVATE" not in str(things), "a serial number is not kept"


def test_a_windows_pc_in_another_language():
    told = {"computer": "Example Tower", "firmware": "1.2", "parts": [
        {"PNPClass": "Camera", "Name": "Integrierte Kamera", "Manufacturer": "Example"},
        {"PNPClass": "AudioEndpoint", "Name": "Lautsprecher (Example Audio)", "Manufacturer": "Microsoft"},
        {"PNPClass": "System", "Name": "Systemzeitgeber", "Manufacturer": None}, {"PNPClass": None, "Name": None, "Manufacturer": None}]}
    assert list(machine.windows_things(told)) == [
        Thing("computer", "Example Tower", "firmware 1.2"), Thing("camera", "Integrierte Kamera", "Example"),
        Thing("sound device", "Lautsprecher (Example Audio)", "Microsoft")]


def test_the_machine_this_runs_on_lists_itself(fresh):
    """On every system the checks run on: each list answers, or says it can't by an error, never by an empty machine."""
    machine.look()
    with body.connect() as con:
        kinds = {r[0] for r in con.execute("SELECT DISTINCT kind FROM things")}
    assert {"processor", "memory", "system", "drive"} <= kinds


def test_what_is_plugged_in_and_taken_away_is_noticed_and_a_first_look_is_no_news(fresh):
    kinds, mouse, pad = ("USB device",), Thing("USB device", "Desk Mouse"), Thing("USB device", "Game Pad")
    assert machine.keep(kinds, [mouse], now=100.0) == ([], [])
    assert machine.keep(kinds, [mouse, pad], now=200.0) == ([pad], [])
    assert machine.keep(kinds, [mouse], now=300.0) == ([], [pad])
    assert machine.since(150.0) == ([], [pad])
    assert machine.keep(kinds, [mouse, pad], now=400.0) == ([], []), "one that came back is not new"


def test_two_cards_of_one_make_are_two_things(fresh):
    card = Thing("graphics card", "Example 9", "8,192 MiB")
    machine.keep(("graphics card",), [card, card], now=1.0)
    with body.connect() as con:
        assert [r[0] for r in con.execute("SELECT name FROM things ORDER BY name")] == ["Example 9", "Example 9 (2)"]


@pytest.mark.parametrize("fault", [FileNotFoundError("systemctl"), subprocess.CalledProcessError(1, "systemctl"),
                                   subprocess.TimeoutExpired("systemctl", 60), PermissionError(), ValueError("not JSON"), TypeError()])
def test_a_list_the_system_will_not_give_is_unknown_not_gone(fresh, monkeypatch, fault):
    there = [Thing("USB device", "Desk Mouse")]

    def listed():
        if there:
            return there
        raise fault
    monkeypatch.setattr(machine, "_LISTS", ((("USB device",), listed), (("drive",), lambda: [Thing("drive", "/data")])))
    machine.look()
    there = []
    assert machine.look() == ([], [])


def test_only_the_owner_is_told_what_is_installed(fresh, monkeypatch):
    from eli.kernel.request_context import user_id_var
    monkeypatch.setattr(machine, "_LISTS", ((("program",), lambda: [Thing("program", "Tax Papers")]), (("memory",), lambda: [Thing("memory", "16 GiB")])))
    assert "Tax Papers" in machine.told("which programs are installed")
    token = user_id_var.set("a-guest")
    try:
        for asked in ("which programs are installed", "do I have Tax Papers", "", "what's new here"):
            assert "Tax Papers" not in machine.told(asked), asked
        assert "16 GiB" in machine.told("how much memory is there")
        from eli.runtime.awareness_boot import AwarenessState
        state = AwarenessState()
        state.awake_before = 1.0
        machine.keep(("program",), [Thing("program", "Tax Papers"), Thing("program", "Diary")])
        assert state.body_news() == ""
    finally:
        user_id_var.reset(token)
    assert "Diary" in state.body_news()


def test_a_whole_system_upgrade_is_told_in_a_line(fresh, monkeypatch):
    from eli.cognition import context_budget
    monkeypatch.setattr(context_budget, "reply_share", lambda: 2000)
    machine.keep(("program",), [], now=100.0)
    machine.keep(("program",), [Thing("program", f"Program number {n}") for n in range(400)], now=200.0)
    machine.keep(("service",), [], now=100.0)
    machine.keep(("service",), [Thing("service", "printing")], now=200.0)
    said = body.news(150.0)
    assert "Program number 0" in said and "more" in said and len(said) < 2000 / len(machine.KINDS) + 100
    assert "printing" not in said, "services start and stop all day"
    assert body.news(0.0) == "", "the first start has nothing to compare with"


def test_the_look_says_when_eli_was_last_awake(fresh, monkeypatch):
    monkeypatch.setattr(machine, "_LISTS", ())
    assert body.woke() == 0.0
    before = time.time()
    body.look()
    assert body.woke() >= before


def test_the_hardware_answer_names_the_parts_asked_about(fresh, monkeypatch):
    """"Hardware: 12 threads, 31.3GB RAM, one card" was all ELI could say of the machine it lives on."""
    from eli.execution.effectors.status_reports import _h_hardware_profile
    from eli.kernel.request_context import turn_facts_var
    monkeypatch.setattr(machine, "_LISTS", ((("camera",), lambda: [Thing("camera", "Desk Cam")]), (("printer",), lambda: [Thing("printer", "Ink 3")])))
    token = turn_facts_var.set({"user_input": "show my hardware, which webcam is it"})
    try:
        said = _h_hardware_profile("HARDWARE_PROFILE", {})["content"]
    finally:
        turn_facts_var.reset(token)
    assert "Desk Cam" in said and "Ink 3" not in said and "Recommendation" in said
