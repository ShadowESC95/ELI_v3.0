"""The macOS app's Info.plist (ELI.spec's BUNDLE), with a description for every protected resource the
code reaches.

macOS asks the user before an app reaches a protected resource, and shows the app's own reason from its
Info.plist. An app that reaches one with no reason there is refused, and for Bluetooth it is ended:
CoreBluetooth stops a bundled app at its first scan (macOS 11 and later), which Bleak's scans start.
The plist had the microphone, camera and Apple-events reasons and none for Bluetooth or the local
network.

Each key is held to the code that reaches it: REACHED_BY names, for every resource Apple gives a key,
the modules whose import reaches it, the programs whose run reaches it and the text (an address) whose
use reaches it. `missing_usage_keys` reads the code the app ships for them, and ELI.spec stops a macOS
build that reaches a resource without its reason here (tests/test_frozen_install_redistributability.py
runs the same check), so a new use cannot ship without one. A reason the code no longer needs is named
too, so the app does not ask for what it never uses.

Not here, because Apple gives them no key: screen recording, Accessibility and Input Monitoring are
granted in System Settings › Privacy & Security, and ELI says so when it finds one refused
(eli/perception/os_controller.py for screen recording). ELI neither advertises a Bonjour service nor
browses through the system's Bonjour API (zeroconf sends its own multicast queries, which the local
network reason covers), so there is no NSBonjourServices list.
"""
from __future__ import annotations

import ast
import os
import platform
from pathlib import Path
from typing import Dict, Iterable, List

# The packages the app ships as code (ELI.spec collects their submodules); what they import is what
# the app can reach.
SHIPPED_CODE = ("eli", "api")

# Apple's usage-description keys, each with what in the code reaches its resource.
REACHED_BY: Dict[str, Dict[str, tuple]] = {
    "NSBluetoothAlwaysUsageDescription": {"modules": ("bleak", "CoreBluetooth", "IOBluetooth"),
                                          "programs": ("blueutil",)},
    "NSMicrophoneUsageDescription": {"modules": ("sounddevice", "pyaudio", "speech_recognition",
                                                 "AVFoundation")},
    "NSCameraUsageDescription": {"modules": ("cv2", "eli_gaze_core", "picamera", "AVFoundation")},
    "NSAppleEventsUsageDescription": {"modules": ("appscript", "ScriptingBridge"), "programs": ("osascript",)},
    "NSLocalNetworkUsageDescription": {"modules": ("zeroconf", "paho", "pychromecast", "pyatv"),
                                       "text": ("239.255.255.250",)},   # SSDP's multicast address
    "NSSpeechRecognitionUsageDescription": {"modules": ("Speech",)},     # Apple's own speech recognition
    "NSLocationUsageDescription": {"modules": ("CoreLocation",)},
    "NSLocationWhenInUseUsageDescription": {"modules": ("CoreLocation",)},
    "NSContactsUsageDescription": {"modules": ("Contacts", "AddressBook")},
    "NSCalendarsUsageDescription": {"modules": ("EventKit",)},
    "NSCalendarsFullAccessUsageDescription": {"modules": ("EventKit",)},
    "NSRemindersUsageDescription": {"modules": ("EventKit",)},
    "NSRemindersFullAccessUsageDescription": {"modules": ("EventKit",)},
    "NSPhotoLibraryUsageDescription": {"modules": ("Photos",)},
}

# What the user is told when macOS asks, for each resource the code reaches.
USAGE: Dict[str, str] = {
    "NSBluetoothAlwaysUsageDescription":
        "ELI looks for Bluetooth lights, speakers and other devices near you and controls the ones you ask it to.",
    "NSMicrophoneUsageDescription":
        "ELI uses the microphone for voice conversations and wake-word listening.",
    "NSCameraUsageDescription":
        "ELI uses the camera only when you turn on gaze control.",
    "NSAppleEventsUsageDescription":
        "ELI automates apps you ask it to control.",
    "NSLocalNetworkUsageDescription":
        "ELI finds the devices on your home network, controls the ones you ask it to, and serves its "
        "phone and web app to your own devices.",
}


def _module_hit(imported: str, module: str) -> bool:
    return imported == module or imported.startswith(module + ".")


def reached(root: Path, packages: Iterable[str] = SHIPPED_CODE) -> Dict[str, List[str]]:
    """Each key whose resource the code under `root`/<package> reaches, with where (file:line, what)."""
    root = Path(root)
    found: Dict[str, List[str]] = {}
    for package in packages:
        for path in sorted((root / package).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"), filename=rel)
            for node in ast.walk(tree):
                imported, text = [], None
                if isinstance(node, ast.Import):
                    imported = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    imported = [node.module]
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    text = node.value
                else:
                    continue
                for key, by in REACHED_BY.items():
                    hits = [f"imports {name}" for name in imported
                            if any(_module_hit(name, m) for m in by.get("modules", ()))]
                    if text is not None:
                        hits += [f"runs {p}" for p in by.get("programs", ()) if text == p]
                        hits += [f"uses {t}" for t in by.get("text", ()) if t in text]
                    if hits:
                        found.setdefault(key, []).extend(f"{rel}:{node.lineno} {h}" for h in hits)
    return found


def missing_usage_keys(root: Path, packages: Iterable[str] = SHIPPED_CODE) -> Dict[str, List[str]]:
    """Each key the code reaches that USAGE gives no reason for, with where it is reached."""
    return {key: where for key, where in reached(root, packages).items() if not USAGE.get(key)}


def unneeded_usage_keys(root: Path, packages: Iterable[str] = SHIPPED_CODE) -> List[str]:
    """Each reason USAGE gives for a resource nothing in the code reaches."""
    used = reached(root, packages)
    return sorted(key for key in USAGE if key not in used)


def info_plist(bundle_name: str, version: str) -> dict:
    """The Info.plist entries ELI.spec gives the app bundle. The name Finder and the Dock show is the
    product's own (eli.gui.branding.APP_NAME, the window's title too): it was typed here as "ELI v2.0".
    The oldest macOS it opens on is the one it was built for, which packaging/macos/app_check.py holds every
    file in it to: it was typed here as 12.0, and the parts inside needed 14 and 26."""
    from eli.gui.branding import APP_NAME as shown_name

    return {
        "CFBundleName": bundle_name,
        "CFBundleDisplayName": shown_name,
        "CFBundleShortVersionString": version,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": os.environ.get("MACOSX_DEPLOYMENT_TARGET") or ".".join(platform.mac_ver()[0].split(".")[:2]),
        **USAGE,
    }
