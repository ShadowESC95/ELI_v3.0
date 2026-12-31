"""The machine ELI lives on, known down to each part: the computer and what is built into it or plugged in, its drives and
network connections, the programs installed and the services running. Each is kept with when ELI first and last saw it, so what
was plugged in, installed or taken away since is known. Every system lists its own parts; ELI reads that list."""
from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Tuple

from eli.body import connect
from eli.kernel.request_context import user_scope
from eli.utils.log import get_logger
from eli.utils.programs import find_program

log = get_logger(__name__)


class Thing(NamedTuple):
    kind: str
    name: str
    detail: str = ""


def _ran(argv: List[str], timeout: float = 60.0) -> str:
    """What a program of the system printed. One that is not here or failed is an error: an empty list would read as all gone."""
    exe = find_program(argv[0])
    if not exe:
        raise FileNotFoundError(argv[0])
    return subprocess.run([exe, *argv[1:]], capture_output=True, text=True, errors="replace", timeout=timeout, check=True).stdout


def _read(path: Any) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip("\0 \n")
    except OSError:
        return ""


# The parts, as each system lists them

def screen_name(edid: bytes) -> str:
    """The name a screen gives itself in the block of facts it sends the computer (EDID, tag 0xFC)."""
    at = edid.find(b"\x00\x00\x00\xfc\x00")
    return edid[at + 5:at + 18].split(b"\n")[0].decode("ascii", "replace").strip() if at >= 0 else ""


_LEFT_BLANK = re.compile(r"system (?:manufacturer|product name)|to be filled|default string|o\.e\.m", re.I)   # by who built the PC


def linux_things(sys_dir: Path = Path("/sys"), proc: Path = Path("/proc")) -> Iterator[Thing]:
    dmi = sys_dir / "class/dmi/id"
    model = " ".join(x for x in (_read(dmi / "sys_vendor"), _read(dmi / "product_name")) if x and not _LEFT_BLANK.search(x)) or \
        _read(proc / "device-tree/model")
    board = " ".join(x for x in (_read(dmi / "board_vendor"), _read(dmi / "board_name")) if x)
    if model or board:
        yield Thing("computer", model or board, ", ".join(x for x in (board and f"board {board}", _read(dmi / "bios_version") and
                                                                     f"firmware {_read(dmi / 'bios_version')}") if x))
    for at in sorted(sys_dir.glob("class/video4linux/*/name")):
        yield Thing("camera", _read(at))
    sound = set()
    for at, name in re.findall(r"^\s*(\d+) \[.*?\]: .*? - (.+)$", _read(proc / "asound/cards"), re.M):
        ways = [way for way, there in (("plays", "pcm*p"), ("records", "pcm*c")) if any((proc / f"asound/card{at}").glob(there))]
        sound.add(name)
        yield Thing("sound device", name, " and ".join(ways))
    for at in sorted(sys_dir.glob("class/input/input*/name")):
        name = _read(at)
        if not any(name.startswith(card) for card in sound):   # a jack of a sound card, not a thing of its own
            yield Thing("input device", name)
    for at in sorted(sys_dir.glob("bus/usb/devices/*/product")):
        maker = _read(at.parent / "manufacturer")
        if "Host Controller" not in _read(at):
            yield Thing("USB device", _read(at), maker)
    for at in sorted(sys_dir.glob("block/*/device/model")):
        gib = int(_read(at.parents[1] / "size") or 0) * 512 / 2 ** 30
        yield Thing("disk", _read(at), f"{gib:,.0f} GiB, {'spinning' if _read(at.parents[1] / 'queue/rotational') == '1' else 'solid state'}")
    for at in sorted(sys_dir.glob("class/drm/card*-*/status")):
        if _read(at) == "connected":
            try:
                edid = (at.parent / "edid").read_bytes()
            except OSError:
                edid = b""
            port = at.parent.name.partition("-")[2]
            yield Thing("screen", screen_name(edid) or port, ", ".join(x for x in (port, _read(at.parent / "modes").split("\n")[0]) if x))
    for at in sorted(sys_dir.glob("class/power_supply/*/type")):
        if _read(at) == "Battery" and _read(at.parent / "scope") != "Device":
            yield Thing("battery", _read(at.parent / "model_name") or at.parent.name)
    for at in sorted(sys_dir.glob("class/bluetooth/hci*")):
        yield Thing("Bluetooth adapter", at.name.partition(":")[0])


_MAC_KINDS = {"SPUSBDataType": "USB device", "SPUSBHostDataType": "USB device", "SPCameraDataType": "camera",
              "SPAudioDataType": "sound device", "SPNVMeDataType": "disk", "SPSerialATADataType": "disk",
              "SPPrintersDataType": "printer", "SPBluetoothDataType": "Bluetooth device"}


def mac_things(told: Dict[str, Any]) -> Iterator[Thing]:
    """The parts in what `system_profiler -json` says."""
    for item in told.get("SPHardwareDataType") or []:
        yield Thing("computer", " ".join(str(item.get(k) or "") for k in ("machine_name", "machine_model")).strip(),
                    str(item.get("chip_type") or item.get("cpu_type") or ""))
    for card in told.get("SPDisplaysDataType") or []:
        for screen in card.get("spdisplays_ndrvs") or []:
            yield Thing("screen", str(screen.get("_name") or "screen"), str(screen.get("_spdisplays_resolution") or ""))

    def leaves(item: Any) -> Iterator[str]:
        below = [v for v in item.values() if isinstance(v, list) and v and isinstance(v[0], dict)] if isinstance(item, dict) else []
        if below:
            for one in below:
                for inner in one:
                    yield from leaves(inner)
        elif isinstance(item, dict):
            yield str(item.get("_name") or next(iter(item)))
    for data_type, kind in _MAC_KINDS.items():
        for item in told.get(data_type) or []:
            yield from (Thing(kind, name) for name in leaves(item) if not name.startswith(("USB30Bus", "USB31Bus", "bluetooth_")))


_WINDOWS_KINDS = {"Camera": "camera", "Image": "camera", "AudioEndpoint": "sound device", "Keyboard": "input device", "Mouse":
                  "input device", "Monitor": "screen", "DiskDrive": "disk", "Battery": "battery", "PrintQueue": "printer",
                  "USB": "USB device", "Bluetooth": "Bluetooth device"}
_WINDOWS_ASKS = ("$c = Get-CimInstance Win32_ComputerSystem; $b = Get-CimInstance Win32_BIOS; @{ computer = \"$($c.Manufacturer) $($c.Model)\"; "
                 "firmware = $b.SMBIOSBIOSVersion; parts = @(Get-CimInstance Win32_PnPEntity | Where-Object Present | "
                 "Select-Object PNPClass, Name, Manufacturer) } | ConvertTo-Json -Compress -Depth 4")


def windows_things(told: Dict[str, Any]) -> Iterator[Thing]:
    """The parts in what Windows' own list of devices says (_WINDOWS_ASKS)."""
    if str(told.get("computer") or "").strip():
        yield Thing("computer", str(told["computer"]).strip(), f"firmware {told['firmware']}" if told.get("firmware") else "")
    for part in told.get("parts") or []:
        kind = _WINDOWS_KINDS.get(str(part.get("PNPClass") or ""))
        if kind and part.get("Name"):
            yield Thing(kind, str(part["Name"]), str(part.get("Manufacturer") or ""))


def _devices() -> List[Thing]:
    import json
    if sys.platform == "darwin":
        told = _ran(["system_profiler", "-json", "SPHardwareDataType", "SPDisplaysDataType", *_MAC_KINDS])
        return list(mac_things(json.loads(told)))
    if os.name == "nt":
        from eli.utils.platform_compat import powershell
        return list(windows_things(json.loads(powershell(_WINDOWS_ASKS, timeout=60.0).stdout)))
    return list(linux_things())


def _processor() -> List[Thing]:
    import psutil
    if sys.platform == "darwin":
        chip = _ran(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
    elif os.name == "nt":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            chip = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    else:
        named = re.search(r"^(?:model name|Model|Hardware)\s*:\s*(.+)$", _read("/proc/cpuinfo"), re.M)
        chip = named[1] if named else ""
    cores, threads = psutil.cpu_count(logical=False), psutil.cpu_count()
    return [Thing("processor", chip or platform.processor() or platform.machine(),
                  ", ".join(x for x in (cores and f"{cores} cores", threads and f"{threads} threads", platform.machine()) if x))]


def _memory() -> List[Thing]:
    import psutil
    return [Thing("memory", f"{psutil.virtual_memory().total / 2 ** 30:.0f} GiB")]


def _system() -> List[Thing]:
    name = f"{platform.system()} {platform.release()}"
    if sys.platform == "darwin":
        name = f"macOS {platform.mac_ver()[0]}"
    elif sys.platform.startswith("linux"):
        try:
            name = platform.freedesktop_os_release().get("PRETTY_NAME") or name
        except OSError:
            log.debug("this Linux does not say which one it is", exc_info=True)
    return [Thing("system", name, platform.version() if os.name == "nt" else f"kernel {platform.release()}")]


def _cards() -> List[Thing]:
    from eli.core.hardware_profile import detect_hardware
    hw = detect_hardware()
    cards = hw.gpus or ([{"name": hw.gpu_name, "total_mb": hw.total_vram_mb, "integrated": hw.gpu_integrated}] if hw.gpu_name else [])
    return [Thing("graphics card", str(g.get("name") or "graphics card"), ", ".join(x for x in (
        int(g.get("total_mb") or 0) and f"{int(g['total_mb']):,} MiB", g.get("integrated") and "shares the computer's memory") if x)) for g in cards]


def _drives() -> List[Thing]:
    import psutil
    parts = {part.device: part for part in reversed(psutil.disk_partitions())
             if part.fstype != "squashfs" and not part.mountpoint.startswith("/System/Volumes/")}
    return [Thing("drive", part.mountpoint, f"{part.fstype or 'nothing in it'}, on {part.device}") for part in parts.values()]


def _connections() -> List[Thing]:
    import psutil
    return [Thing("network connection", name) for name in psutil.net_if_addrs() if not _COMES_AND_GOES.match(name)]


def _programs() -> List[Thing]:
    from eli.system.portable_app_control import iter_installed_apps
    return [Thing("program", app.name, " ".join(app.command or []) or str(app.package or app.app_id or "")) for app in iter_installed_apps()
            if app.name.strip()]


def _services() -> List[Thing]:
    import psutil
    if os.name == "nt":
        out = []
        for one in psutil.win_service_iter():
            try:
                if one.status() == "running":
                    out.append(Thing("service", one.name(), one.display_name()))
            except psutil.Error:   # one this account may not ask about
                log.debug("a service could not be read", exc_info=True)
        return out
    if sys.platform == "darwin":
        return [Thing("service", line.split("\t")[2]) for line in _ran(["launchctl", "list"]).splitlines()[1:]
                if line.count("\t") == 2 and line.split("\t")[0].isdigit()]
    if _SYSTEMD.is_dir():
        return _systemd("service")
    return [Thing("service", p.info["name"]) for p in psutil.process_iter(["name", "ppid", "terminal"])   # what another init started
            if p.info["ppid"] == 1 and not p.info["terminal"] and p.info["name"]]


def _user_services() -> List[Thing]:
    return _systemd("user service", "--user") if _SYSTEMD.is_dir() else []


def _systemd(kind: str, *whose: str) -> List[Thing]:
    told = _ran(["systemctl", *whose, "list-units", "--type=service", "--state=running", "--no-legend", "--plain"])
    return [Thing(kind, bits[0].removesuffix(".service"), bits[4] if len(bits) > 4 else "") for line in told.splitlines()
            if (bits := line.split(None, 4))]


_SYSTEMD = Path("/run/systemd/system")   # there only while systemd runs this machine (sd_booted)
_COMES_AND_GOES = re.compile(r"lo\d*$|veth|br-|docker|utun|Loopback", re.I)   # made by programs, not by the machine

# Each list stands by itself: one this system will not give leaves the others as they are.
_LISTS: Tuple[Tuple[Tuple[str, ...], Callable[[], List[Thing]]], ...] = (
    (("computer", "camera", "sound device", "input device", "USB device", "disk", "screen", "battery", "Bluetooth adapter",
      "Bluetooth device", "printer"), _devices),
    (("processor",), _processor), (("memory",), _memory), (("system",), _system), (("graphics card",), _cards), (("drive",), _drives),
    (("network connection",), _connections), (("program",), _programs), (("service",), _services), (("user service",), _user_services))
RUNNING = ("service", "user service")   # these start and stop all day: never news by themselves
KINDS = tuple(kind for kinds, _of in _LISTS for kind in kinds)


# What is there, and since when

def keep(kinds: Iterable[str], there: Iterable[Thing], now: Optional[float] = None) -> Tuple[List[Thing], List[Thing]]:
    """Note what is there now of these kinds; what is new since the last look, and what is gone. The first look finds nothing new."""
    now, kinds, here = float(now or time.time()), tuple(kinds), {}
    for t in there:   # two cards of one make are two things
        alike = sum(1 for kind, name in here if kind == t.kind and re.sub(r" \(\d+\)$", "", name) == t.name)
        t = t._replace(name=f"{t.name} ({alike + 1})") if alike else t
        if t.name:
            here[(t.kind, t.name)] = t
    marks = ",".join("?" * len(kinds))
    with connect() as con:
        had = {(r["kind"], r["name"]): r["gone"] for r in con.execute(f"SELECT kind, name, gone FROM things WHERE kind IN ({marks})", kinds)}
        looked = con.execute("SELECT 1 FROM looks WHERE kinds=?", (",".join(kinds),)).fetchone()
        con.execute("INSERT OR IGNORE INTO looks VALUES(?, ?)", (",".join(kinds), now))
        for key, t in here.items():
            con.execute("INSERT INTO things VALUES(?, ?, ?, ?, ?, NULL) ON CONFLICT(kind, name) DO UPDATE SET detail=excluded.detail, "
                        "last_seen=excluded.last_seen, gone=NULL", (*t, now if looked else 0.0, now))
        gone = [key for key, since in had.items() if key not in here and since is None]
        con.executemany("UPDATE things SET gone=? WHERE kind=? AND name=?", [(now, *key) for key in gone])
    return [t for key, t in here.items() if looked and key not in had], [Thing(*key) for key in gone]


def look(of: Iterable[str] = ()) -> Tuple[List[Thing], List[Thing]]:
    """Look over the machine, or only the lists that hold these kinds: what is new since the last look, and what is gone. A list
    the system would not give changes nothing: what was on it is not gone for that."""
    new, gone, of = [], [], set(of)
    for kinds, listed in _LISTS:
        if of and not of & set(kinds):
            continue
        try:
            there = listed()
        except Exception:   # whatever a machine ELI has never seen answers
            log.debug("the %s could not be listed", " and ".join(kinds), exc_info=True)
            continue
        came, went = keep(kinds, there)
        new, gone = [*new, *came], [*gone, *went]
    return new, gone


def since(when: float) -> Tuple[List[Thing], List[Thing]]:
    """What came and what went since then, from what is kept."""
    with connect() as con:
        came = con.execute("SELECT kind, name, detail FROM things WHERE first_seen > ? AND gone IS NULL", (when,)).fetchall()
        went = con.execute("SELECT kind, name, detail FROM things WHERE gone > ?", (when,)).fetchall()
    return [Thing(*r) for r in came], [Thing(*r) for r in went]


def _now(thing: Thing) -> str:
    """What a part is doing at this moment: room on a drive, charge in a battery, a connection's address."""
    import psutil
    try:
        if thing.kind == "drive":
            u = psutil.disk_usage(thing.name)
            return f"{u.free / 2 ** 30:,.0f} of {u.total / 2 ** 30:,.0f} GiB free"
        if thing.kind == "battery" and (b := psutil.sensors_battery()):
            return f"{b.percent:.0f}% charged, {'plugged in' if b.power_plugged else 'on its own power'}"
        if thing.kind == "network connection":
            up = psutil.net_if_stats().get(thing.name)
            at = [a.address for a in psutil.net_if_addrs().get(thing.name, []) if a.family.name == "AF_INET"]
            return " ".join(["up" if up and up.isup else "down", *at])
        if thing.kind == "memory":
            return f"{psutil.virtual_memory().available / 2 ** 30:.1f} GiB of it free"
    except (OSError, KeyError):
        log.debug("no live reading of %s", thing.name, exc_info=True)
    return ""


_CALLED = {"camera": "webcam", "screen": "monitor display", "sound device": "microphone mic speaker headphone headset sound audio",
           "input device": "keyboard mouse controller gamepad joystick", "graphics card": "gpu graphics", "processor": "cpu chip", "memory": "ram",
           "disk": "ssd drive storage", "drive": "disk storage partition space", "program": "app application software installed",
           "service": "daemon background", "user service": "daemon background service", "network connection": "network wifi ethernet internet ip", "USB device": "usb plugged",
           "system": "os operating kernel", "Bluetooth adapter": "bluetooth", "Bluetooth device": "bluetooth", "computer": "motherboard board model firmware bios"}
_NEWS = re.compile(r"\b(?:new|chang\w*|differ\w*|gone|missing|added|removed|uninstalled|unplugged|appeared|disappeared|lately|recently|since)\b", re.I)


def told(question: str = "") -> str:
    """The machine in words, looked over now: the parts a question names by kind or by name, what is new or gone when it asks that,
    else all of it, programs and services by number."""
    words = {w.removesuffix("s") for w in re.findall(r"\w+", question.lower())}
    kinds = [k for k in KINDS if words & {w.removesuffix("s") for w in f"{k} {_CALLED.get(k, '')}".lower().split()
                                          if w not in ("device", "connection", "card", "user")}]
    look(kinds)
    yours = user_scope() is None   # another account on this ELI is not told what its owner has installed and running
    if not yours and kinds and not set(kinds) - {"program", *RUNNING}:
        return "What is installed and running on this machine is for its owner to see."
    with connect() as con:
        rows = [(Thing(*r[:3]), r["first_seen"], r["gone"]) for r in
                con.execute("SELECT kind, name, detail, first_seen, gone FROM things ORDER BY kind, name COLLATE NOCASE")
                if yours or r[0] not in ("program", *RUNNING)]
        first = con.execute("SELECT MIN(at) FROM looks WHERE kinds != 'body'").fetchone()[0] or time.time()

    def day(ts: float) -> str:
        return time.strftime("%a %d %b %Y at %H:%M", time.localtime(ts))

    def line(t: Thing, came: float, went: Optional[float]) -> str:
        facts = [f for f in (t.detail, "" if went else _now(t), f"first seen {day(came)}" if came else "", f"gone since {day(went)}" if went else "") if f]
        return f"- {t.name}" + (f" ({'; '.join(facts)})" if facts else "")
    if _NEWS.search(question):
        news = [r for r in rows if (r[1] or r[2]) and (r[0].kind in kinds if kinds else r[0].kind not in RUNNING)]
        if not news:
            return f"Nothing on this machine is new or gone since I first looked it over, on {day(first)}."
        news.sort(key=lambda r: -(r[2] or r[1]))
        return f"What came to this machine or went since I first looked it over, on {day(first)}:\n" + "\n".join(
            f"{line(*r)}, {r[0].kind}" for r in news)
    here = [r for r in rows if not r[2]]
    named = [r for r in rows if len(r[0].name) > 2 and re.search(rf"(?<!\w){re.escape(r[0].name.lower())}(?!\w)", question.lower())]
    if named:
        return "\n".join(f"{line(*r)}, {r[0].kind}" for r in named)
    shown = kinds or KINDS
    said = []
    for kind in shown:
        some = [r for r in here if r[0].kind == kind]
        if not some:
            continue
        if not kinds and kind in ("program", *RUNNING):
            said.append(f"{kind}s: {len(some)}, named when asked for")
        else:
            said.append(f"{kind}{'s' if len(some) > 1 and kind != 'memory' else ''}:\n" + "\n".join(line(*r) for r in some))
    return "\n".join(said) or f"This machine lists no {' or '.join(kinds)}."
