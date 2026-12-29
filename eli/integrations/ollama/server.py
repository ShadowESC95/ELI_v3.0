"""The Ollama server on this computer: started when the user chose Ollama, stopped when they ask, and stopped when ELI
closes if ELI is what started it. A server that was already running (a system service, Ollama's own app) is another's:
ELI leaves it running and takes out only the model it loaded there (model.OllamaModel.close)."""
from __future__ import annotations

import atexit
import json
import os
import socket
import subprocess
import time
from typing import Any, Dict, List
from urllib.parse import urlsplit

from eli.integrations.ollama import client
from eli.utils.log import get_logger
from eli.utils.programs import find_program

log = get_logger(__name__)

_tried = False


def is_local() -> bool:
    """Whether ELI's Ollama address is this computer."""
    import psutil
    mine = {a.address.partition("%")[0].lower() for on in psutil.net_if_addrs().values() for a in on}
    return urlsplit(client.candidate_hosts()[0]).hostname in {"localhost", socket.gethostname().lower(), *mine}


def is_installed() -> bool:
    return bool(find_program("ollama"))


def no_answer() -> str:
    """Why Ollama does not answer and what helps, for the user."""
    from eli.core.netguard import should_block_network
    at = client.get_active_host()
    if is_local():
        return f"Ollama is not running at {at}." if is_installed() else client.install_hint()
    if should_block_network() and not client.on_this_network():
        return f"{at} was not found on your own network. While the Net toggle is off, ELI asks nothing outside it."
    return (f"Nothing answers at {at}. On that computer, start Ollama with OLLAMA_HOST=0.0.0.0 and let its port through "
            "the firewall.")


def _port() -> int:
    return urlsplit(client.candidate_hosts()[0]).port or client.DEFAULT_PORT


def _service(verb: str) -> bool:
    """Ask the system for its Ollama service (Ollama's Linux installer makes one, on the usual port): it holds the
    models, so it is the one started, not a second server with an empty folder of its own."""
    systemctl = find_program("systemctl")
    return bool(systemctl) and _port() == client.DEFAULT_PORT and subprocess.run(
        [systemctl, verb, "ollama"], capture_output=True).returncode == 0


# What of Ollama is ELI's to end, on disk so that a crash does not turn it into another's: the server it started
# ("pid", "since" or "service") and the model it loaded ("model").

def _kept_in():
    from eli.core.paths import data_dir
    return data_dir() / "ollama_server.json"


def kept() -> Dict[str, Any]:
    try:
        return dict(json.loads(_kept_in().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def keep(**changes: Any) -> None:
    now = {k: v for k, v in {**kept(), **changes}.items() if v is not None}
    if now:
        _kept_in().write_text(json.dumps(now), encoding="utf-8")
    else:
        _kept_in().unlink(missing_ok=True)


def start(timeout: float = 60.0, *, user_choice: bool = False) -> bool:
    """Make Ollama answer if it is on this computer: only when the user chose it, and once a run unless they press
    Start (`user_choice`). ELI_OLLAMA_AUTOSTART=0 turns starting it off."""
    global _tried
    if not (user_choice or client.ollama_chosen()):
        return False
    if client.is_running():
        if kept().keys() & {"pid", "service"}:
            atexit.register(stop_ours)
        return True
    if (os.environ.get("ELI_OLLAMA_AUTOSTART", "1").strip().lower() in {"0", "false", "no", "off"}
            or (_tried and not user_choice) or not is_local()):
        return False
    _tried = True
    exe = find_program("ollama")
    if not exe:
        return False
    made = None
    try:
        if _service("cat"):
            if not _service("start"):
                return False
            keep(service=True)
        else:
            import psutil
            made = subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    stdin=subprocess.DEVNULL, start_new_session=True,
                                    env={**os.environ, "OLLAMA_HOST": urlsplit(client.get_active_host()).netloc})
            keep(pid=made.pid, since=psutil.Process(made.pid).create_time())
        atexit.register(stop_ours)
        log.info("ollama: local server started")
    except Exception:   # noqa: BLE001 - the caller says that Ollama does not answer
        log.warning("ollama: the local server did not start", exc_info=True)
        return False
    until = time.monotonic() + timeout
    while time.monotonic() < until and (made is None or made.poll() is None):   # it looks for the graphics cards first
        if client.is_running():
            return True
        time.sleep(0.3)
    return client.is_running()


def _end(processes: List[Any]) -> None:
    """Each process and what it runs: asked to end, then ended."""
    import psutil
    everyone = [q for p in processes for q in [p, *p.children(recursive=True)]]
    for p in everyone:
        try:
            p.terminate()
        except psutil.NoSuchProcess:
            log.debug("ollama: a process had ended already")
    for p in psutil.wait_procs(everyone, timeout=5)[1]:
        p.kill()


def stop_ours() -> None:
    """At ELI's close: the server ELI started."""
    import psutil
    ours = kept()
    try:
        if ours.get("service"):
            _service("stop")
        elif ours.get("pid"):
            server = psutil.Process(int(ours["pid"]))
            if server.create_time() == ours.get("since"):
                _end([server])
                log.info("ollama: the server ELI started was stopped")
    except psutil.Error:
        log.debug("ollama: the server ELI started had ended already", exc_info=True)
    keep(pid=None, since=None, service=None)


def _serving() -> List[Any]:
    """The Ollama processes that answer at ELI's Ollama address, with Ollama's own app where that runs them (it would
    start the server again)."""
    import psutil
    port, found = _port(), []
    for p in psutil.process_iter():
        try:
            if p.name().lower().startswith("ollama") and any(
                    c.status == psutil.CONN_LISTEN and c.laddr.port == port for c in p.net_connections(kind="tcp")):
                while (above := p.parent()) is not None and above.name().lower().startswith("ollama"):
                    p = above
                found.append(p)
        except psutil.Error:
            continue
    return found


def stop() -> Dict[str, Any]:
    """The Stop button: the Ollama server at ELI's Ollama address, whoever started it. {"ok", "error"}."""
    if not is_local():
        return {"ok": False, "error": f"Ollama runs on another computer ({client.get_active_host()}); stop it there."}
    if client.is_running():
        ours = _serving()
        if ours:
            _end(ours)
        else:
            _service("stop")
        if client.is_running():
            return {"ok": False, "error": "Ollama belongs to the system here, and the system did not let ELI stop it."}
    keep(pid=None, since=None, service=None)
    return {"ok": True}
