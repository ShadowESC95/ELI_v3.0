"""Best-effort pip bootstrap for optional ELI runtime and test packages.

Installers (`install.sh`, `install.ps1`) and `run_tests.sh` pre-install these
deps into the project venv. When someone runs pytest or starts the API server
with a bare interpreter, this module can self-heal by pip-installing the same
pinned lists — no machine-specific paths or manual copy-paste steps.
"""
from __future__ import annotations

import importlib
import os
import subprocess
import sys
from typing import Sequence

from eli.utils.log import get_logger

log = get_logger(__name__)

_SERVER_MODULES = (
    "fastapi",
    "uvicorn",
    "websockets.server:ServerProtocol",
    "httpx",
    "paho",
    "zeroconf",
    "segno",
    "cryptography",
)
def _bootstrap_disabled() -> bool:
    return str(os.environ.get("ELI_NO_PACKAGE_BOOTSTRAP", "")).strip().lower() in {
        "1", "true", "yes", "on",
    }


def missing_modules(modules: Sequence[str]) -> list[str]:
    """Those that do not import. "package.module:Name" also asks for the name, which an older release lacks."""
    out: list[str] = []
    for wanted in modules:
        module, _, name = str(wanted or "").strip().partition(":")
        if not module:
            continue
        try:
            found = importlib.import_module(module if name else module.split(".", 1)[0])
            if name and not hasattr(found, name):
                raise ImportError(wanted)
        except Exception:
            out.append(module.split(".", 1)[0])
    return out


def pip_install(*packages: str, timeout_s: int = 600) -> bool:
    """Install into the Python ELI runs on, unless the net is switched off. A system Python that refuses (PEP 668) is
    asked once more in the words it wants."""
    if not packages:
        return True
    from eli.core.netguard import should_block_network
    if should_block_network():
        log.warning("not installed, the net is off: %s", ", ".join(packages))
        return False
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", *packages]
    try:
        done = subprocess.run(cmd, timeout=timeout_s, capture_output=True, text=True)
        if done.returncode and "externally-managed-environment" in (done.stderr or ""):
            done = subprocess.run([*cmd, "--break-system-packages"], timeout=timeout_s, capture_output=True, text=True)
    except Exception:
        log.warning("pip did not run for %s", ", ".join(packages), exc_info=True)
        return False
    if done.returncode:
        log.warning("pip could not install %s: %s", ", ".join(packages), (done.stderr or "").strip())
        return False
    return True


def ensure_server_packages(*, force: bool = False) -> bool:
    """Install REST/web-app server deps (fastapi, uvicorn, LAN HTTPS helpers)."""
    if _bootstrap_disabled() and not force:
        return not missing_modules(_SERVER_MODULES)
    missing = missing_modules(_SERVER_MODULES)
    if not missing:
        return True
    log.info("Installing server dependencies: %s", ", ".join(missing))
    ok = pip_install(
        "fastapi>=0.110",
        "uvicorn[standard]>=0.27",
        "websockets>=14.0",
        "httpx>=0.27",
        "paho-mqtt>=1.6,<3",
        "zeroconf>=0.70",
        "bleak>=0.21",
        "segno>=1.5",
        "cryptography>=41",
        "python-multipart>=0.0.9",
    )
    for name in [m for m in sys.modules if m.split(".", 1)[0] in missing]:
        del sys.modules[name]
    importlib.invalidate_caches()
    return ok and not missing_modules(_SERVER_MODULES)
