"""Runtime capability enforcement for loaded plugins.

A `sys.addaudithook` hook fires on the operation itself (`socket.connect`, `open`,
`subprocess.Popen`, `os.system`, `ctypes.dlopen`), attributes it to a plugin by walking the stack,
and enforces that plugin's declared capabilities and the operator's consent.

  * It cannot be removed once installed, and importing `socket` directly does not get round it.
  * It does not contain native code (so `ctypes.dlopen` must be declared) or subprocesses
    (`process_exec` is described as unlimited).
  * Threads and pool work a plugin starts run as the plugin; a raw `_thread` start from a plugin
    is refused. Callbacks another framework runs later are not followed.

Only a plugin shipped inside ELI may run without a manifest (eli_plugin.json); any other folder
without a valid one declares nothing and is not loaded. Only ELI's own code is exempt. A plugin that
does not ship with ELI is loaded only while this hook is running (`may_load`).
"""
from __future__ import annotations

import functools
import os
import sys
import threading
from pathlib import Path
from typing import Dict, Optional, Set

from eli.utils.log import get_logger

log = get_logger(__name__)

_installed = False
_enforcing = False                  # the audit hook is in place, not merely asked for
_not_enforcing = "it has not been started"
_install_lock = threading.Lock()

# event name → capability it needs. `open` and `sqlite3.connect` are resolved per call.
_EVENT_CAPABILITY = {
    "socket.connect": "network",
    "socket.sendto": "network",          # UDP needs no connect
    "socket.sendmsg": "network",
    "socket.bind": "network",            # listening for the world
    "socket.getaddrinfo": "network",
    "socket.gethostbyname": "network",
    "socket.gethostbyaddr": "network",
    "urllib.Request": "network",
    "webbrowser.open": "process_exec",   # starts a browser
    "subprocess.Popen": "process_exec",
    "os.kill": "process_exec",           # signals another process
    "os.killpg": "process_exec",
    "os.startfile": "process_exec",      # Windows: opens a file with its program
    "os.system": "process_exec",
    "os.exec": "process_exec",
    "os.spawn": "process_exec",
    "os.posix_spawn": "process_exec",
    "os.fork": "process_exec",
    "os.forkpty": "process_exec",
    "pty.spawn": "process_exec",
    "ctypes.dlopen": "process_exec",
    "ctypes.dlsym": "process_exec",
    "os.remove": "filesystem_write",
    "os.rename": "filesystem_write",
    "os.rmdir": "filesystem_write",
    "os.mkdir": "filesystem_write",
    "os.chmod": "filesystem_write",
    "os.truncate": "filesystem_write",
    "shutil.rmtree": "filesystem_write",
    "shutil.copyfile": "filesystem_write",
    "shutil.move": "filesystem_write",
    "shutil.chown": "filesystem_write",
    "shutil.make_archive": "filesystem_write",
    "shutil.unpack_archive": "filesystem_write",
    "os.symlink": "filesystem_write",
    "os.link": "filesystem_write",
    "os.chown": "filesystem_write",
    "os.chflags": "filesystem_write",
    "os.utime": "filesystem_write",
    "os.setxattr": "filesystem_write",
    "os.removexattr": "filesystem_write",
    # sqlite opens its file in C, so no `open` event fires; read or write is decided from the database argument.
    "sqlite3.connect": "filesystem_write",
}

# A thread being started (3.13 uses start_joinable_thread); the function it runs is the first argument.
_THREAD_EVENTS = ("_thread.start_new_thread", "_thread.start_joinable_thread")

# Loopback is not egress: ELI's model server, local API and MQTT live there.
_LOOPBACK = {"127.0.0.1", "::1", "localhost", "0.0.0.0", ""}

_plugin_roots: Dict[str, str] = {}          # resolved plugin dir -> plugin id
_declared: Dict[str, Set[str]] = {}          # plugin id -> declared capabilities
_frame_cache: Dict[str, Optional[str]] = {}  # code filename -> plugin id or None
_session_allowed: Set[tuple] = set()         # (plugin, capability) consented this session
_cache_lock = threading.RLock()
_acting = threading.local()                  # .plugin: the plugin a handed-off callable runs for; .bounds: entry frames


def plugin_trust(plugin_dir: Path) -> Dict[str, object]:
    """What a plugin directory may do, from where it lives and its own manifest.

    Returns {caps, shipped, loadable, problem}. A plugin that ships inside ELI (a child of ELI's
    own plugins directory, when that is not also the user's) without a manifest predates the
    marketplace and is fully trusted ('*'). Anything else declares its capabilities in a valid
    eli_plugin.json; without one it declares nothing, everything it attempts is refused, and it
    is not loadable.
    """
    from eli.plugins.manifest import MANIFEST_NAME, load_manifest
    child = Path(plugin_dir)
    try:
        from eli.plugins.manager import _bundled_plugins_dir, _plugins_dir
        bundled = _bundled_plugins_dir().resolve()
        user = _plugins_dir().resolve()
        shipped = child.resolve().parent == bundled and bundled != user
    except Exception:
        log.debug("[SANDBOX] plugin directories unavailable", exc_info=True)
        shipped = False
    manifest = child / MANIFEST_NAME
    if manifest.is_file():
        check = load_manifest(manifest)
        if check["ok"]:
            return {"caps": set(check["manifest"].get("permissions") or []), "shipped": shipped,
                    "loadable": True, "problem": ""}
        return {"caps": set(), "shipped": shipped, "loadable": False,
                "problem": f"its manifest is not valid: {'; '.join(check['problems'][:3])}"}
    if shipped:
        return {"caps": {"*"}, "shipped": True, "loadable": True, "problem": ""}
    return {"caps": set(), "shipped": False, "loadable": False,
            "problem": f"it has no {MANIFEST_NAME}, so it declares nothing it may do"}


def may_load(plugin_dir: Path) -> Dict[str, object]:
    """Whether a plugin may be loaded now: {ok, problem}. A plugin that ships with ELI is trusted as it
    is; any other needs a valid manifest and this sandbox running, since nothing else holds it to what
    the manifest declares."""
    trust = plugin_trust(plugin_dir)
    if not trust["loadable"]:
        return {"ok": False, "problem": str(trust["problem"])}
    if not trust["shipped"] and not enforcing():
        return {"ok": False, "problem": f"it does not ship with ELI, and ELI's plugin sandbox is not running "
                                        f"({_not_enforcing}), so nothing would hold it to its permissions"}
    return {"ok": True, "problem": ""}


def enforcing() -> bool:
    """True only while the audit hook is installed and enforcing."""
    return _enforcing


def _refresh_roots() -> None:
    """Map every installed plugin directory to its id and declared capabilities."""
    roots: Dict[str, str] = {}
    declared: Dict[str, Set[str]] = {}
    try:
        from eli.plugins.manager import _plugin_search_dirs
        search = _plugin_search_dirs()
    except Exception:
        log.debug("[SANDBOX] could not list plugin directories", exc_info=True)
        return
    for base in search:
        try:
            if not base.is_dir():
                continue
            for child in base.iterdir():
                if not child.is_dir() or child.name in ("base", "registry", "__pycache__"):
                    continue
                roots[str(child.resolve())] = child.name
                declared[child.name] = set(plugin_trust(child)["caps"])
        except Exception:
            log.debug(f"[SANDBOX] could not scan {base}", exc_info=True)
    with _cache_lock:
        _plugin_roots.clear()
        _plugin_roots.update(roots)
        _declared.clear()
        _declared.update(declared)
        _frame_cache.clear()


def _plugin_for_file(filename: str) -> Optional[str]:
    if not filename:
        return None
    try:
        resolved = str(Path(filename).resolve())
    except Exception:
        resolved = filename
    for root, pid in _plugin_roots.items():
        if resolved.startswith(root + os.sep):
            return pid
    return None


def _plugin_in_stack(frame, stop=None) -> Optional[str]:
    """The innermost plugin whose code is on this stack, walking every frame down to `stop`. Cached per
    code filename (a code object's id is reused once it is freed; its file is not)."""
    while frame is not None and frame is not stop:
        filename = frame.f_code.co_filename
        with _cache_lock:
            cached = _frame_cache.get(filename, ...)
        if cached is ...:
            cached = _plugin_for_file(filename)
            with _cache_lock:
                _frame_cache[filename] = cached
        if cached is not None:
            return cached
        frame = frame.f_back
    return None


def _attribute(frame=None) -> Optional[str]:
    """The plugin responsible for the current call, or None for ELI's own code: a plugin frame on
    this thread's stack, else the plugin a handed-off callable (a thread's run, a pool work item,
    an atexit hook) is running for."""
    if frame is None:
        frame = sys._getframe(2) if hasattr(sys, "_getframe") else None
    bounds = getattr(_acting, "bounds", None)
    stop = bounds[-1] if bounds else None
    pid = _plugin_in_stack(frame, stop)
    if pid is not None:
        return pid
    if stop is not None:
        return None                 # ELI's work behind an entry point the plugin was let through
    return getattr(_acting, "plugin", None)


def _as_plugin(plugin: str, fn):
    """`fn` run as `plugin`'s work: what it does is attributed to the plugin that handed it off."""
    import functools

    @functools.wraps(fn)
    def _run(*args, **kwargs):
        before = getattr(_acting, "plugin", None)
        _acting.plugin = plugin
        try:
            return fn(*args, **kwargs)
        finally:
            _acting.plugin = before
    return _run


def _thread_started(args) -> None:
    """A thread is starting. One started from a plugin frame is the plugin's: what its run()
    does is attributed to the plugin (the Thread's run is wrapped before the thread begins). A
    thread-pool worker is left alone, since its work items carry their own submitter (see
    _install_handoff_tracking). A raw `_thread` start from a plugin cannot be attributed, so it is
    refused."""
    plugin = _attribute(sys._getframe(2) if hasattr(sys, "_getframe") else None)
    if plugin is None:
        return
    fn = args[0] if args else None
    owner = getattr(fn, "__self__", None)
    if isinstance(owner, threading.Thread):
        target = getattr(owner, "_target", None)
        if getattr(target, "__module__", "") == "concurrent.futures.thread":
            return
        owner.run = _as_plugin(plugin, owner.run)
        return
    raise PermissionError(
        f"Plugin '{plugin}' tried to start a raw thread, which ELI cannot attribute. "
        f"Use the threading module. Blocked.")


def _install_handoff_tracking() -> None:
    """Callables a plugin hands to a thread pool or to atexit run as that plugin."""
    import atexit
    import concurrent.futures.thread as _cft

    original_submit = _cft.ThreadPoolExecutor.submit

    def submit(self, fn, /, *args, **kwargs):
        plugin = _attribute(sys._getframe(1))
        return original_submit(self, _as_plugin(plugin, fn) if plugin else fn, *args, **kwargs)
    submit.__wrapped__ = original_submit
    _cft.ThreadPoolExecutor.submit = submit

    original_register = atexit.register

    def register(func, *args, **kwargs):
        plugin = _attribute(sys._getframe(1))
        original_register(_as_plugin(plugin, func) if plugin else func, *args, **kwargs)
        return func
    register.__wrapped__ = original_register
    atexit.register = register


def _capability_for(event: str, args) -> Optional[str]:
    if event == "sqlite3.connect":
        try:
            database = str(args[0]) if args else ""
        except Exception:
            database = ""
        if database in ("", ":memory:") or "mode=memory" in database:
            return None
        return "filesystem_read" if "mode=ro" in database else "filesystem_write"
    if event == "open":
        try:
            mode = str(args[1] or "r") if len(args) > 1 else "r"
        except Exception:
            mode = "r"
        return "filesystem_write" if any(c in mode for c in "wxa+") else "filesystem_read"
    if event == "socket.connect":
        try:
            address = args[1]
            host = address[0] if isinstance(address, (tuple, list)) else address
            if str(host) in _LOOPBACK:
                return None
        except Exception:
            # Unparseable address: require the network capability rather than fail open.
            log.debug("[SANDBOX] could not read connect address", exc_info=True)
        return "network"
    return _EVENT_CAPABILITY.get(event)


def _audit(event: str, args) -> None:
    if event in _THREAD_EVENTS:
        _thread_started(args)
        return
    if event not in _EVENT_CAPABILITY and event != "open":
        return
    plugin = _attribute()
    if plugin is None:
        return                      # ELI's own code — not this hook's business
    _enforce(plugin, event, args)


def _enforce(plugin: str, event: str, args) -> None:
    capability = _capability_for(event, args)
    if capability is not None:
        _require(plugin, capability, event)


def _require(plugin: str, capability: str, what: str) -> None:
    """The plugin must have declared `capability` and the operator must allow it, or PermissionError."""
    with _cache_lock:
        declared = _declared.get(plugin)
        already = (plugin, capability) in _session_allowed
    if already:
        return
    if declared and "*" in declared:
        return                      # shipped with ELI

    if declared is not None and capability not in declared:
        raise PermissionError(
            f"Plugin '{plugin}' attempted {what} which needs the '{capability}' "
            f"permission, and its manifest does not declare it. Blocked.")

    # Declared — now the operator's consent decides, once per session per capability.
    try:
        from eli.plugins.permissions import check
        verdict = check(plugin, capability, f"{what} (enforced at runtime)")
    except Exception as exc:
        raise PermissionError(
            f"Plugin '{plugin}' attempted {what} and consent could not be "
            f"established ({exc}). Blocked.") from None
    if not verdict["allowed"]:
        raise PermissionError(
            f"Plugin '{plugin}' is not permitted to {capability.replace('_', ' ')}. "
            f"{verdict['reason']}")
    with _cache_lock:
        _session_allowed.add((plugin, capability))


def install_plugin_sandbox() -> bool:
    """Install the runtime enforcement hook. Idempotent; cannot be undone.

    Returns True if it was installed by this call. ELI_PLUGIN_SANDBOX=0 leaves it out, and then only
    the plugins that ship with ELI load.
    """
    global _installed, _enforcing, _not_enforcing
    with _install_lock:
        if _installed:
            # Already hooked, but the plugin set may have changed: re-read the roots so no plugin goes unenforced.
            _refresh_roots()
            return False
        if (os.environ.get("ELI_PLUGIN_SANDBOX", "").strip().lower()
                in ("0", "false", "no")):
            _not_enforcing = "ELI_PLUGIN_SANDBOX turned it off"
            log.warning("[SANDBOX] plugin runtime enforcement DISABLED by ELI_PLUGIN_SANDBOX: only the "
                        "plugins that ship with ELI load")
            _installed = True
            return False
        try:
            _refresh_roots()
            _install_handoff_tracking()
            sys.addaudithook(_audit)
        except Exception as exc:
            _not_enforcing = f"it could not be installed: {exc}"
            log.error(f"[SANDBOX] plugin runtime enforcement could not be installed ({exc}): only the plugins "
                      f"that ship with ELI load")
            raise
        _installed = True
        _enforcing = True
        log.info(f"[SANDBOX] runtime capability enforcement active for "
                 f"{len(_plugin_roots)} plugin director(ies)")
        return True


def refresh() -> None:
    """Re-read plugin directories and manifests after an install or uninstall."""
    if _installed:
        _refresh_roots()


def entry_point(capability: str, what: str = ""):
    """Decorates ELI's own functions a plugin can call in-process (memory, the model, the clipboard, the
    screen, the camera, the microphone, input, sound, notifications). A plugin behind the call must have
    declared `capability` and the operator must allow it, or PermissionError; then the function's own
    work (a helper program, a device, a database file) is ELI's, so the one grant is enough. Plugin code
    the function runs back (a callback, an argument's __str__) is still the plugin's. ELI's own calls pass."""
    def wrap(fn):
        @functools.wraps(fn)
        def gated(*args, **kwargs):
            if not _enforcing:
                return fn(*args, **kwargs)
            plugin = _attribute(sys._getframe(1))
            if plugin is None:
                return fn(*args, **kwargs)
            _require(plugin, capability, what or capability)
            bounds = getattr(_acting, "bounds", None)
            if bounds is None:
                bounds = _acting.bounds = []
            bounds.append(sys._getframe(0))
            try:
                return fn(*args, **kwargs)
            finally:
                bounds.pop()
        return gated
    return wrap


def reset_session_grants() -> None:
    with _cache_lock:
        _session_allowed.clear()


def status() -> dict:
    with _cache_lock:
        return {
            "installed": _installed,
            "enforcing": _enforcing,
            "not_enforcing": "" if _enforcing else _not_enforcing,
            "plugins": dict(_plugin_roots),
            "declared": {k: sorted(v) for k, v in _declared.items()},
            "session_allowed": sorted(_session_allowed),
        }


__all__ = ["install_plugin_sandbox", "refresh", "reset_session_grants", "status", "plugin_trust", "entry_point",
           "may_load", "enforcing"]
