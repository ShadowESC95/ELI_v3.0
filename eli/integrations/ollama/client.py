"""What ELI asks an Ollama server, and which one: its address, its models and which one ELI uses, downloading one. Starting and
stopping it is server.py; answering with one of its models is model.py. Ollama is optional: ELI's own provider is a GGUF file,
and nothing here is asked until the user chooses Ollama.

Settings `ollama_host` and `ollama_model`; the environment's OLLAMA_HOST and OLLAMA_MODEL or ELI_CHAT_MODEL come first."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional


DEFAULT_PORT = 11434
DEFAULT_HOST = f"http://127.0.0.1:{DEFAULT_PORT}"

_log = logging.getLogger("eli.ollama")


def normalise_host(raw: str) -> str:
    """Turn anything a user (or Ollama itself) might supply into a usable base URL.

    OLLAMA_HOST is often set without a scheme, which urllib rejects.

        127.0.0.1:11434   -> http://127.0.0.1:11434
        localhost         -> http://localhost:11434
        192.168.1.5:11434 -> http://192.168.1.5:11434
        [::1]:11434       -> http://[::1]:11434
        https://box/      -> https://box:11434
    """
    h = str(raw or "").strip().rstrip("/")
    if not h:
        return DEFAULT_HOST
    if "://" not in h:
        h = "http://" + h
    scheme, _, rest = h.partition("://")
    if not rest:
        return DEFAULT_HOST
    hostport, slash, path = rest.partition("/")
    if hostport.startswith("["):
        has_port = "]:" in hostport
    else:
        has_port = ":" in hostport
    if not has_port:
        hostport = f"{hostport}:{DEFAULT_PORT}"
    return f"{scheme}://{hostport}" + (("/" + path) if slash and path else "")


def _host() -> str:
    """Resolve the Ollama base URL. Precedence: OLLAMA_HOST env → the user's
    configured ``ollama_host`` setting (so a non-default host/port set in the GUI
    is honoured everywhere, including the toolbar selector) → the local default."""
    env = os.environ.get("OLLAMA_HOST")
    if env:
        return normalise_host(env)
    try:
        from eli.core import config
        h = config.get("ollama_host")
        if h:
            return normalise_host(h)
    except Exception:
        _log.debug("ollama_host config read failed", exc_info=True)
    return DEFAULT_HOST


def candidate_hosts(host: Optional[str] = None) -> List[str]:
    """The base URLs to try, in order: ``localhost`` may resolve to ``::1`` while Ollama binds IPv4, so the IPv4 literal
    comes second. 0.0.0.0, where a server listens on every address, is asked at this computer's own."""
    primary = re.sub(r"://(0\.0\.0\.0|\[::\]):", "://127.0.0.1:", normalise_host(host) if host else _host())
    out = [primary]
    scheme, _, rest = primary.partition("://")
    hostport, _, _ = rest.partition("/")
    name, _, port = hostport.rpartition(":")
    if name.lower() in ("localhost", "[::1]", "::1"):
        alt = f"{scheme}://127.0.0.1:{port or DEFAULT_PORT}"
        if alt not in out:
            out.append(alt)
    return out


_registered_hosts: set = set()


def _allow_via_netguard(base: str) -> None:
    """Let NetGuard reach the Ollama the user set up on another computer of this network with the Net toggle off."""
    if base in _registered_hosts:
        return
    try:
        hostport = base.partition("://")[2].partition("/")[0]
        name = hostport.rsplit(":", 1)[0] if not hostport.startswith("[") \
            else hostport.partition("]")[0] + "]"
        from eli.core import netguard
        if netguard.register_local_service(name):
            _registered_hosts.add(base)
    except Exception:
        _log.debug("netguard registration for %s failed", base, exc_info=True)


def on_this_network() -> bool:
    """Whether the guard found ELI's Ollama address on this network when it was last asked."""
    return candidate_hosts()[0] in _registered_hosts


def install_hint() -> str:
    """Per-OS guidance for getting Ollama running (shown when it's unreachable)."""
    from eli.utils.platform_compat import normalize_platform
    where = normalize_platform()
    if where == "macos":
        return ("Install Ollama from https://ollama.com/download (or `brew install ollama`), "
                "then open the Ollama app — it runs in the menu bar. "
                "Pull a model with `ollama pull <model>`.")
    if where == "windows":
        return ("Install Ollama from https://ollama.com/download — it starts automatically "
                "and lives in the system tray. If it isn't running, launch \"Ollama\" from "
                "the Start menu. Pull a model with `ollama pull <model>`.")
    return ("Install Ollama with `curl -fsSL https://ollama.com/install.sh | sh`, then start it "
            "with `systemctl start ollama` (or run `ollama serve`). "
            "Pull a model with `ollama pull <model>`.")


def _get(path: str, timeout: int = 10, host: Optional[str] = None) -> Dict[str, Any]:
    last: Optional[Exception] = None
    bases = candidate_hosts(host)
    for base in bases:
        _allow_via_netguard(base)
        url = base + path
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="ignore"))
        except urllib.error.URLError as e:
            last = e
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Ollama returned invalid JSON from {path}: {e}") from e
    raise ConnectionError(f"Ollama unreachable at {bases[0]}: {last}") from last


def _post(path: str, payload: Dict[str, Any], timeout: int = 120, host: Optional[str] = None) -> Dict[str, Any]:
    last: Optional[Exception] = None
    bases = candidate_hosts(host)
    body = json.dumps(payload).encode("utf-8")
    for base in bases:
        _allow_via_netguard(base)
        url = base + path
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="ignore")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            raw = ""
            try:
                raw = e.read().decode("utf-8", errors="ignore")
            except Exception:
                _log.debug("could not read Ollama error body", exc_info=True)
            raise RuntimeError(f"Ollama HTTP {e.code} on {path}: {raw[:300]}") from e
        except urllib.error.URLError as e:
            last = e
    raise ConnectionError(f"Ollama unreachable at {bases[0]}: {last}") from last


def is_running() -> bool:
    """Return True if Ollama is reachable."""
    try:
        _get("/api/version", timeout=3)
        return True
    except Exception:
        return False


def ollama_chosen() -> bool:
    """Whether the user chose an Ollama model as ELI's backend (in the GUI or at start-up): the saved
    provider is "ollama" (ELI_PROVIDER=ollama sets it too). Only then does ELI use Ollama at all —
    never as a fallback, never because a server happens to be running (another app's, say)."""
    try:
        from eli.core.runtime_settings import load_runtime_settings
        return str((load_runtime_settings() or {}).get("provider") or "").strip().lower() == "ollama"
    except Exception:
        return False


def chosen_model() -> str:
    """The Ollama model ELI uses, "" while its provider is a GGUF file (the default)."""
    return (get_active_model() or "") if ollama_chosen() else ""


def installed(host: Optional[str] = None, timeout: float = 5) -> List[str]:
    """The models an Ollama server offers, in its order, its cloud models only while the Net toggle is on. Raises when
    it does not answer."""
    from eli.core.netguard import should_block_network
    offline = should_block_network()
    return [m["name"] for m in _get("/api/tags", timeout=timeout, host=host).get("models") or []
            if isinstance(m, dict) and m.get("name") and not (offline and runs_elsewhere(m))]


def list_models() -> List[str]:
    """The installed models by name; [] if Ollama is not running or has none. Never raises or starts the server."""
    try:
        return sorted(installed())
    except Exception:
        return []


def runs_elsewhere(about: Dict[str, Any]) -> str:
    """Where Ollama sends a model's conversations when it does not run the model itself (its cloud models), from what
    /api/tags, /api/show or a reply says of it; "" for a model that runs where Ollama does."""
    return str((about or {}).get("remote_host") or (about or {}).get("remote_model") or "")


def check_allowed(model: str, host: Optional[str] = None) -> None:
    """Raise OfflineError for a cloud model while the Net toggle is off, before a word is sent: Ollama answers on this
    computer and passes the conversation on, which the network guard cannot see. A model that runs where Ollama does is
    asked about once; one the server says nothing of is not used offline."""
    from eli.core.netguard import OfflineError, should_block_network
    key = (candidate_hosts(host)[0], model)
    if key in _runs_here or not should_block_network():
        return
    held = [m for m in _get("/api/tags", host=host).get("models") or [] if isinstance(m, dict)]
    about = next((m for m in held if m.get("name") in (model, f"{model}:latest")), None)
    where = runs_elsewhere(about if about is not None else _post("/api/show", {"model": model}, timeout=10, host=host))
    if where:
        raise OfflineError(f"{model} is a cloud model: Ollama sends the conversation to {where}. The Net toggle is off, "
                           "so nothing was sent. Turn it on to use this model, or choose one that runs on this computer.")
    _runs_here.add(key)


_runs_here: set = set()


def set_active_model(model: str) -> None:
    """Persist model selection to ELI config."""
    try:
        from eli.core import config
        config.set("ollama_model", model)
    except Exception:
        _log.debug("ollama_model config write failed", exc_info=True)


def set_active_host(host: str) -> None:
    """Persist Ollama host URL to ELI config."""
    try:
        from eli.core import config
        config.set("ollama_host", normalise_host(host))
    except Exception:
        _log.debug("ollama_host config write failed", exc_info=True)


def get_active_host() -> str:
    """Return the configured Ollama base URL."""
    return _host()


def ollama_models_dir() -> Path:
    """Where Ollama's models are: the folder set, the user's own, or, while that holds none, the one the system's service
    keeps (Ollama's Linux installer makes one, with models of its own)."""
    if os.environ.get("OLLAMA_MODELS"):
        return Path(os.environ["OLLAMA_MODELS"]).expanduser().resolve()
    own = Path.home() / ".ollama" / "models"
    return own if any(own.glob("manifests/*/*/*/*")) else _the_services_folder() or own


def _the_services_folder() -> Optional[Path]:
    import shlex
    import subprocess
    from eli.utils.programs import find_program
    systemctl = find_program("systemctl")
    if not systemctl:
        return None
    said = subprocess.run([systemctl, "show", "ollama", "-p", "User", "-p", "Environment"], capture_output=True, text=True).stdout
    about = dict(line.split("=", 1) for line in said.splitlines() if "=" in line)
    named = dict(pair.split("=", 1) for pair in shlex.split(about.get("Environment", "")) if "=" in pair).get("OLLAMA_MODELS")
    folder = Path(named or (os.path.expanduser(f"~{about['User']}/.ollama/models") if about.get("User") else ""))
    return folder if folder.is_absolute() and os.access(folder / "manifests", os.R_OK | os.X_OK) else None


def open_models_folder() -> bool:
    """Open the Ollama models directory in the system file manager."""
    try:
        from eli.utils.platform_compat import open_file
        d = ollama_models_dir()
        if not d.is_dir():
            d.mkdir(parents=True)
        return bool(open_file(d))
    except Exception:
        _log.debug("open_models_folder failed", exc_info=True)
        return False


POPULAR_OLLAMA_MODELS = (
    "llama3.2:3b",
    "llama3.2:1b",
    "mistral",
    "gemma3:4b",
    "qwen2.5:7b",
    "phi3:mini",
    "codellama",
    "deepseek-r1:7b",
)


def get_active_model() -> Optional[str]:
    """
    Return the currently selected Ollama model.
    Resolution order: OLLAMA_MODEL env → ELI_CHAT_MODEL env → config → first installed → None
    """
    for env in ("OLLAMA_MODEL", "ELI_CHAT_MODEL"):
        v = os.environ.get(env)
        if v:
            return v

    try:
        from eli.core import config
        v = config.get("ollama_model")
        if v:
            return v
    except Exception:
        pass

    models = list_models()
    return models[0] if models else None


def pull_model(
    model: str,
    progress_cb: Optional[Callable[[str, int], None]] = None,
) -> Dict[str, Any]:
    """
    Pull a model from Ollama registry.
    progress_cb(status_str, percent_int) called during download.
    Runs synchronously — call in a thread for large models.
    Returns {"ok": True/False, "model": ..., "error": ...}
    """
    url = candidate_hosts()[0] + "/api/pull"
    _allow_via_netguard(candidate_hosts()[0])
    body = json.dumps({"name": model, "stream": True}).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            while True:
                line = resp.readline()
                if not line:
                    break
                try:
                    chunk = json.loads(line.decode("utf-8", errors="ignore"))
                except Exception:
                    continue
                status = chunk.get("status", "")
                total = chunk.get("total", 0)
                completed = chunk.get("completed", 0)
                pct = int(completed / total * 100) if total > 0 else 0
                if progress_cb:
                    progress_cb(status, pct)
                if chunk.get("status") == "success":
                    break
        return {"ok": True, "model": model}
    except Exception as e:
        return {"ok": False, "model": model, "error": str(e)}


def pull_model_async(
    model: str,
    progress_cb: Optional[Callable[[str, int], None]] = None,
    done_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> threading.Thread:
    """
    Pull a model in a background thread.
    Returns the Thread (already started).
    done_cb(result_dict) called when finished.
    """
    def _run():
        result = pull_model(model, progress_cb=progress_cb)
        if done_cb:
            done_cb(result)

    t = threading.Thread(target=_run, daemon=True, name=f"ollama-pull-{model}")
    t.start()
    return t


def digest_of(model: str) -> str:
    """Ollama's fingerprint of an installed model, "" when it has none such, does not answer or is not in use."""
    try:
        held = _get("/api/tags").get("models") or [] if ollama_chosen() else []
    except (OSError, RuntimeError):
        return ""
    return next((str(m.get("digest") or "") for m in held if m.get("name") in (model, f"{model}:latest")), "")
