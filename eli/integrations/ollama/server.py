"""The Ollama server on this computer, the user's to switch on and off (the toolbar's switch, the set-up window). Nothing else
starts it, and one ELI started ends with ELI, however ELI ends. One that was running already (a system service, Ollama's own
app) is switched off like any other; when ELI closes it is left, without the model ELI loaded there (model.OllamaModel.close)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from eli.integrations.ollama import client
from eli.utils.log import get_logger
from eli.utils.programs import find_program

log = get_logger(__name__)

_ours: Optional[subprocess.Popen] = None


def is_local() -> bool:
    """Whether ELI's Ollama address is this computer."""
    import psutil
    mine = {a.address.partition("%")[0].lower() for on in psutil.net_if_addrs().values() for a in on}
    return urlsplit(client.candidate_hosts()[0]).hostname in {"localhost", socket.gethostname().lower(), *mine}


def is_ours() -> bool:
    """Whether ELI started the server that runs."""
    return _ours is not None and _ours.poll() is None


def is_installed() -> bool:
    return bool(find_program("ollama"))


def no_answer() -> str:
    """Why Ollama does not answer and what helps, for the user."""
    from eli.core.netguard import should_block_network
    at = client.get_active_host()
    if is_local():
        return f"Ollama is off (nothing answers at {at})." if is_installed() else client.install_hint()
    if should_block_network() and not client.on_this_network():
        return f"{at} was not found on your own network. While the Net toggle is off, ELI asks nothing outside it."
    return (f"Nothing answers at {at}. On that computer, start Ollama with OLLAMA_HOST=0.0.0.0 and let its port through "
            "the firewall.")


def _port() -> int:
    return urlsplit(client.candidate_hosts()[0]).port or client.DEFAULT_PORT


def _service(verb: str) -> bool:
    """Ask the system for its Ollama service (Ollama's Linux installer makes one, on the usual port)."""
    systemctl = find_program("systemctl")
    return bool(systemctl) and _port() == client.DEFAULT_PORT and subprocess.run(
        [systemctl, verb, "ollama"], capture_output=True).returncode == 0


# The model ELI loaded in a server, on disk: after a crash it is still ELI's to take out.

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


# The server waits on a pipe ELI holds: it closes when ELI ends, killed or crashed too, and the server is ended.
_TIED = 'exec 3<&0; "$0" serve 3<&- </dev/null & p=$!; (read -r _ <&3; kill $p) & w=$!; wait $p; kill $w'


def _run(exe: str) -> subprocess.Popen:
    from eli.core.netguard import should_block_network
    from eli.plugins.subprocess_sandbox import windows_job
    models = client.ollama_models_dir()
    env = {**os.environ, "OLLAMA_HOST": urlsplit(client.get_active_host()).netloc, "OLLAMA_MODELS": str(models)}
    if models.is_dir() and not os.access(models, os.W_OK):
        env["OLLAMA_NOPRUNE"] = "1"   # the service's own folder, only read from
    if should_block_network():
        env["OLLAMA_NO_CLOUD"] = "1"   # else it asks ollama.com what to recommend, with nobody asking
    windows = os.name == "nt"
    made = subprocess.Popen([exe, "serve"] if windows else ["/bin/sh", "-c", _TIED, exe], env=env, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    if windows:
        made.job = windows_job(made)  # type: ignore[attr-defined]
    return made


def start(timeout: float = 60.0) -> bool:
    """The switch turned on. Only a press of it comes here: whether the server runs is the user's to say."""
    global _ours
    if client.is_running():
        return True
    exe = find_program("ollama") if is_local() else None
    if not exe:
        return False
    try:
        _ours = _run(exe)
    except OSError:
        log.warning("ollama: the local server did not start", exc_info=True)
        return False
    until = time.monotonic() + timeout
    while time.monotonic() < until and _ours.poll() is None:   # it looks for the graphics cards first
        if client.is_running():
            log.info("ollama: local server started")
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
    """The switch turned off: the Ollama server at ELI's Ollama address, whoever started it. {"ok", "error"}."""
    import psutil
    if not is_local():
        return {"ok": False, "error": f"Ollama runs on another computer ({client.get_active_host()}); stop it there."}
    if is_ours():
        _end([psutil.Process(_ours.pid)])
        _ours.wait()
    if client.is_running():
        serving = _serving()
        if serving:
            _end(serving)
        else:
            _service("stop")
        if client.is_running():
            return {"ok": False, "error": "Ollama belongs to the system here, and the system did not let ELI stop it."}
    return {"ok": True}
