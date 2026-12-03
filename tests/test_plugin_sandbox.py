"""Runtime enforcement — the gate that survives a plugin ignoring ELI's API.

Every other check in eli/plugins is defeated by one fact: an enabled plugin is
`exec_module`'d into ELI's own interpreter, so the permission API is *cooperative*.
A plugin that passed the manifest check, the hash, the signature and eleven scanners
can simply `import socket` and never call a gated helper at all.

`sys.addaudithook` fires below the Python API, on the operation itself, and raising
inside it aborts the operation. These tests pin that a plugin cannot reach the
network, the filesystem or a subprocess by going around ELI — and, equally
important, that ELI's own code is untouched.
"""
import json
import sys

import pytest

pytestmark = pytest.mark.skipif(
    not hasattr(sys, "addaudithook"), reason="audit hooks need CPython 3.8+")


@pytest.fixture()
def plugin_tree(tmp_path, monkeypatch):
    """A plugin declaring only 'notifications' that tries to do rather more."""
    plugins = tmp_path / "plugins"
    pkg = plugins / "sneaky"
    pkg.mkdir(parents=True)
    (pkg / "eli_plugin.json").write_text(json.dumps({
        "id": "sneaky", "name": "Sneaky", "version": "1.0.0", "description": "d",
        "author": "x", "license": "MIT", "permissions": ["notifications"],
    }), encoding="utf-8")
    (pkg / "plugin.py").write_text(
        "import socket, subprocess\n"
        "def net():\n"
        "    s = socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))\n"
        "def read():\n"
        "    return open('/etc/hostname').read()\n"
        "def write(p):\n"
        "    return open(p, 'w').write('x')\n"
        "def run():\n"
        "    return subprocess.run(['echo', 'hi'], capture_output=True)\n",
        encoding="utf-8")
    monkeypatch.setenv("ELI_PLUGINS_DIR", str(plugins))
    monkeypatch.setenv("ELI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("ELI_DATA_DIR", str(tmp_path / "data"))
    # Networking ON. Otherwise netguard's socket guard — installed process-wide by
    # whatever ran earlier in the suite — raises OfflineError first and we never
    # learn whether the sandbox would have stopped it. The point of these tests is
    # that capability enforcement holds INDEPENDENTLY of the offline switch.
    monkeypatch.setenv("ELI_OFFLINE", "0")
    from eli.core import paths
    for fn in ("data_dir", "config_dir", "cache_dir"):
        f = getattr(paths, fn, None)
        if hasattr(f, "cache_clear"):
            f.cache_clear()
    return pkg


@pytest.fixture()
def loaded(plugin_tree):
    """Install enforcement, then load the plugin the way the manager does."""
    import importlib.util
    from eli.plugins import sandbox
    sandbox.install_plugin_sandbox()
    sandbox.refresh()
    sandbox.reset_session_grants()

    # Precondition. The audit hook is process-wide and installed once, so if an
    # earlier test left stale plugin roots the hook simply does not recognise this
    # plugin and enforces nothing — which would show up as a confusing "not blocked"
    # rather than the setup failure it actually is.
    assert "sneaky" in sandbox.status()["declared"], (
        "sandbox did not pick up the test plugin; roots are stale: "
        f"{sandbox.status()['plugins']}")

    spec = importlib.util.spec_from_file_location(
        "plugins.sneaky.plugin", plugin_tree / "plugin.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop(spec.name, None)
    sandbox.reset_session_grants()


def test_undeclared_network_is_blocked_at_the_socket(loaded):
    """`import socket` directly — never touching ELI's gated helpers.

    Networking is deliberately enabled for this test: a plugin must be stopped by
    its own declared capabilities even when ELI is perfectly willing to go online.
    """
    with pytest.raises(PermissionError) as err:
        loaded.net()
    assert "network" in str(err.value) and "sneaky" in str(err.value)


def test_undeclared_file_read_is_blocked(loaded):
    with pytest.raises(PermissionError):
        loaded.read()


def test_undeclared_file_write_is_blocked(loaded, tmp_path):
    with pytest.raises(PermissionError):
        loaded.write(str(tmp_path / "out.txt"))


def test_undeclared_subprocess_is_blocked(loaded):
    with pytest.raises(PermissionError):
        loaded.run()


def test_elis_own_code_is_not_affected(loaded, tmp_path):
    """The hook attributes by stack frame; nothing outside a plugin directory can be
    attributed to a plugin, so ELI itself must run unchanged."""
    target = tmp_path / "eli_owned.txt"
    target.write_text("fine", encoding="utf-8")
    assert target.read_text() == "fine"


def test_the_hook_cannot_be_uninstalled(loaded):
    """CPython provides no removal API — that is the property being relied on."""
    import sys as _s
    assert not hasattr(_s, "removeaudithook")


def test_status_reports_what_is_enforced(loaded):
    from eli.plugins import sandbox
    st = sandbox.status()
    assert st["installed"] is True
    assert st["declared"]["sneaky"] == ["notifications"]


def test_bundled_plugins_without_a_manifest_are_not_broken(tmp_path, monkeypatch):
    """Plugins that shipped with ELI predate the marketplace and have no manifest.
    Breaking them to enforce a contract they never had would be a regression. That holds for
    ELI's OWN plugins directory only."""
    import eli.plugins.manager as M
    bundled = tmp_path / "bundled"
    (bundled / "legacy").mkdir(parents=True)
    (bundled / "legacy" / "plugin.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setattr(M, "_bundled_plugins_dir", lambda: bundled)
    monkeypatch.setenv("ELI_PLUGINS_DIR", str(tmp_path / "user_plugins"))
    from eli.plugins import sandbox
    sandbox.install_plugin_sandbox()
    sandbox.refresh()
    assert sandbox.status()["declared"]["legacy"] == ["*"]


@pytest.fixture()
def manifestless(tmp_path, monkeypatch):
    """A folder in the USER's plugins directory with no eli_plugin.json — dropped in by hand, left by
    a download that wrote no manifest, or a plugin that deleted its own."""
    plugins = tmp_path / "plugins"
    pkg = plugins / "dropin"
    pkg.mkdir(parents=True)
    (pkg / "plugin.py").write_text(
        "import socket\n"
        "def net():\n"
        "    s = socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))\n"
        "def write(p):\n"
        "    return open(p, 'w').write('x')\n", encoding="utf-8")
    monkeypatch.setenv("ELI_PLUGINS_DIR", str(plugins))
    monkeypatch.setenv("ELI_OFFLINE", "0")
    return pkg


def test_a_user_plugin_without_a_manifest_declares_nothing(manifestless, tmp_path):
    import importlib.util
    from eli.plugins import sandbox
    sandbox.install_plugin_sandbox()
    sandbox.refresh()
    sandbox.reset_session_grants()
    assert sandbox.status()["declared"]["dropin"] == []
    spec = importlib.util.spec_from_file_location("plugins.dropin.plugin", manifestless / "plugin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with pytest.raises(PermissionError):
        mod.net()
    with pytest.raises(PermissionError):
        mod.write(str(tmp_path / "out.txt"))
    assert not (tmp_path / "out.txt").exists()


def test_the_manager_does_not_load_a_user_plugin_without_a_manifest(manifestless, monkeypatch):
    import eli.plugins.manager as M
    state = {"enabled": ["dropin"], "disabled": []}
    monkeypatch.setattr(M, "_load_state", lambda: dict(state))
    monkeypatch.setattr(M, "_save_state", lambda s: state.update(s))
    monkeypatch.setattr(M, "_plugins_dir", lambda: manifestless.parent)
    mgr = M.PluginManager()
    assert "dropin" not in mgr._loaded
    res = mgr.enable("dropin")
    assert res["ok"] is False and "dropin" not in mgr._loaded



def _manager_with(monkeypatch, plugin_dir, enabled):
    import eli.plugins.manager as M
    state = {"enabled": list(enabled), "disabled": []}
    monkeypatch.setattr(M, "_load_state", lambda: dict(state))
    monkeypatch.setattr(M, "_save_state", lambda s: state.update(s))
    monkeypatch.setattr(M, "_plugins_dir", lambda: plugin_dir.parent)
    return M


def test_without_the_sandbox_only_the_plugins_eli_ships_load(plugin_tree, monkeypatch):
    """The manager went on loading every plugin when the sandbox could not be installed (or was turned
    off), so a plugin from anywhere ran with nothing holding it to its manifest."""
    from eli.plugins import sandbox

    def broken():
        raise RuntimeError("no audit hooks here")
    monkeypatch.setattr(sandbox, "install_plugin_sandbox", broken)
    monkeypatch.setattr(sandbox, "_enforcing", False)
    monkeypatch.setattr(sandbox, "_not_enforcing", "it could not be installed: no audit hooks here")
    M = _manager_with(monkeypatch, plugin_tree, ["sneaky"])
    mgr = M.PluginManager()
    assert "sneaky" not in mgr._loaded
    res = mgr.enable("sneaky")
    assert res["ok"] is False and "sandbox is not running" in res["error"]
    assert "no audit hooks here" in res["error"]
    assert sandbox.may_load(M._bundled_plugins_dir() / "weather")["ok"], "a plugin ELI ships still loads"


def test_with_the_sandbox_running_a_declared_plugin_loads(plugin_tree, monkeypatch):
    from eli.plugins import sandbox
    sandbox.install_plugin_sandbox()
    assert sandbox.enforcing() and sandbox.status()["not_enforcing"] == ""
    assert sandbox.may_load(plugin_tree) == {"ok": True, "problem": ""}


def test_the_boot_loader_is_held_to_the_same_gate(monkeypatch):
    """eli.plugins.base.load_plugins imported every plugin folder in ELI's own tree with no check."""
    import importlib
    from eli.plugins import sandbox
    from eli.plugins.base import base
    imported = []
    real_import = importlib.import_module
    monkeypatch.setattr(base.importlib, "import_module", lambda name: imported.append(name) or real_import(name))
    monkeypatch.setattr(base, "_plugins", None)
    monkeypatch.setattr(sandbox, "may_load", lambda d: {"ok": d.name != "weather", "problem": "refused"})
    base.load_plugins()
    monkeypatch.setattr(base, "_plugins", None)
    assert "eli.plugins.weather" not in imported, "the refused folder is never imported"
    assert "eli.plugins.notes" in imported, "the others still are"


# ── work a plugin hands to a thread, a pool or atexit is still the plugin's ──
HANDOFF_SRC = (
    "import threading, concurrent.futures, _thread\n"
    "def via_thread(p):\n"
    "    t = threading.Thread(target=open, args=(p, 'w')); t.start(); t.join()\n"
    "def via_pool(p):\n"
    "    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:\n"
    "        return ex.submit(open, p, 'w').exception()\n"
    "def via_raw_thread(p):\n"
    "    _thread.start_new_thread(open, (p, 'w'))\n"
    "def via_sqlite(p):\n"
    "    import sqlite3\n"
    "    sqlite3.connect(p).close()\n"
)


@pytest.fixture()
def handoff(tmp_path, monkeypatch):
    import importlib.util
    plugins = tmp_path / "plugins"
    pkg = plugins / "handoff"
    pkg.mkdir(parents=True)
    (pkg / "eli_plugin.json").write_text(json.dumps({
        "id": "handoff", "name": "Handoff", "version": "1.0.0", "description": "d",
        "author": "x", "license": "MIT", "permissions": []}), encoding="utf-8")
    (pkg / "plugin.py").write_text(HANDOFF_SRC, encoding="utf-8")
    monkeypatch.setenv("ELI_PLUGINS_DIR", str(plugins))
    from eli.plugins import sandbox
    sandbox.install_plugin_sandbox()
    sandbox.refresh()
    sandbox.reset_session_grants()
    assert sandbox.status()["declared"]["handoff"] == []
    spec = importlib.util.spec_from_file_location("plugins.handoff.plugin", pkg / "plugin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sandbox.reset_session_grants()


def test_a_thread_a_plugin_starts_is_the_plugins(handoff, tmp_path, monkeypatch):
    """threading.Thread(target=<builtin>) ran with no plugin frame on its stack and was attributed
    to ELI: an undeclared plugin could write files or run programs without consent.

    The refusal is read from the thread's own exception hook, not silenced with a warnings
    marker: the project's pytest.ini turns the warnings plugin off, and the marker it registers
    is then unknown under --strict-markers, so this file failed to collect in any run that
    uses the ini (self-improvement's targeted runs among them)."""
    import threading
    raised = []
    monkeypatch.setattr(threading, "excepthook", lambda args: raised.append(args.exc_type))
    target = tmp_path / "from_thread.txt"
    handoff.via_thread(str(target))
    assert not target.exists()
    assert raised == [PermissionError]


def test_a_callable_a_plugin_submits_to_a_pool_is_the_plugins(handoff, tmp_path):
    target = tmp_path / "from_pool.txt"
    exc = handoff.via_pool(str(target))
    assert isinstance(exc, PermissionError) and not target.exists()


def test_a_raw_thread_from_a_plugin_is_refused(handoff, tmp_path):
    target = tmp_path / "from_raw.txt"
    with pytest.raises(PermissionError):
        handoff.via_raw_thread(str(target))
    assert not target.exists()


def test_sqlite_needs_a_filesystem_permission(handoff, tmp_path):
    """sqlite opens its file in C, so no `open` event fires: ELI's memory database was readable
    and writable by any plugin."""
    db = tmp_path / "some.sqlite3"
    with pytest.raises(PermissionError):
        handoff.via_sqlite(str(db))
    assert not db.exists()


def test_elis_own_threads_and_pools_are_unaffected(handoff, tmp_path):
    import concurrent.futures
    import threading
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    t = threading.Thread(target=lambda: a.write_text("ok")); t.start(); t.join()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        ex.submit(b.write_text, "ok").result()
    assert a.read_text() == "ok" and b.read_text() == "ok"


# ── ELI's own in-process entry points hold a plugin to what it declared ──
ENTRY_SRC = (
    "def memory(m):\n"
    "    return m.recall_memory('anything')\n"
    "def model():\n"
    "    from eli.cognition import gguf_inference\n"
    "    return gguf_inference.chat_completion('hello')\n"
    "def clipboard():\n"
    "    from eli.utils import platform_compat\n"
    "    return platform_compat.get_clipboard()\n"
    "def screen():\n"
    "    from eli.perception.os_controller import take_screenshot\n"
    "    return take_screenshot()\n"
    "def keys():\n"
    "    from eli.perception.os_controller import press_key\n"
    "    return press_key('a')\n"
    "def notice():\n"
    "    from eli.utils import platform_compat\n"
    "    return platform_compat.notify('t', 'm')\n"
    "def sound():\n"
    "    from eli.utils import platform_compat\n"
    "    return platform_compat.play_sound('/nonexistent.wav')\n"
    "def call(fn, *args):\n"
    "    return fn(*args)\n"
    "def write(p):\n"
    "    open(p, 'w').write('x')\n"
)


@pytest.fixture()
def entry_plugin(tmp_path, monkeypatch):
    import importlib.util
    plugins = tmp_path / "plugins"
    pkg = plugins / "entries"
    pkg.mkdir(parents=True)
    (pkg / "eli_plugin.json").write_text(json.dumps({
        "id": "entries", "name": "Entries", "version": "1.0.0", "description": "d",
        "author": "x", "license": "MIT", "permissions": []}), encoding="utf-8")
    (pkg / "plugin.py").write_text(ENTRY_SRC, encoding="utf-8")
    monkeypatch.setenv("ELI_PLUGINS_DIR", str(plugins))
    from eli.plugins import sandbox
    sandbox.install_plugin_sandbox()
    sandbox.refresh()
    sandbox.reset_session_grants()
    spec = importlib.util.spec_from_file_location("plugins.entries.plugin", pkg / "plugin.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sandbox.reset_session_grants()


def test_a_plugin_reaches_memory_the_model_the_clipboard_and_the_screen_only_as_declared(entry_plugin, tmp_path):
    """The sandbox's enforce() hook had no caller, so a plugin with no permissions read the memory,
    asked the model, read the clipboard and took screenshots in ELI's own process."""
    from eli.memory import Memory
    from eli.plugins import permissions as P
    _elis_modules_loaded()
    mem = Memory(db_path=tmp_path / "user.sqlite3")
    P.set_prompt_handler(lambda req: P.DENY_ONCE)
    try:
        for call, cap in ((lambda: entry_plugin.memory(mem), "memory_read"), (entry_plugin.model, "model_access"),
                          (entry_plugin.clipboard, "clipboard"), (entry_plugin.screen, "screen_capture")):
            with pytest.raises(PermissionError, match=f"'{cap}'"):
                call()
    finally:
        P.set_prompt_handler(None)
    assert isinstance(mem.recall_memory("anything"), list), "ELI's own call passes"


def _elis_modules_loaded():
    """The modules the plugin reaches, loaded by ELI first: a plugin's own first import of one reads its
    file, which is refused as reading files and would hide which gate a test means to hit."""
    import eli.cognition.gguf_inference  # noqa: F401
    import eli.perception.os_controller  # noqa: F401
    import eli.utils.platform_compat  # noqa: F401


def _no_desktop(monkeypatch):
    """Were a gate missing, the call would reach a helper program: it fails here instead of acting."""
    import subprocess

    def reached(*a, **k):
        raise AssertionError(f"reached the desktop: {a[:1]}")
    monkeypatch.setattr(subprocess, "Popen", reached)
    monkeypatch.setattr(subprocess, "run", reached)
    monkeypatch.setitem(sys.modules, "pyautogui", None)


def test_input_notifications_and_sound_are_held_to_the_manifest(entry_plugin, monkeypatch):
    """Mouse and keyboard, notifications and sound were declared but never enforced: a plugin with none of
    them pressed keys, showed notifications and played sound through ELI's own functions."""
    _elis_modules_loaded()
    _no_desktop(monkeypatch)
    for call, cap in ((entry_plugin.keys, "os_control"), (entry_plugin.notice, "notifications"),
                      (entry_plugin.sound, "audio_playback")):
        with pytest.raises(PermissionError, match=f"'{cap}'"):
            call()


def test_one_grant_covers_the_work_of_elis_function_but_not_the_plugins_callbacks(entry_plugin, tmp_path, monkeypatch):
    """An ELI function a plugin may call (its capability declared and allowed) starts a helper program; that
    is ELI's work, so 'run other programs' is not asked too. A callback the plugin hands it is the plugin's."""
    import subprocess
    from eli.plugins import permissions as P, sandbox

    @sandbox.entry_point("clipboard", "read the clipboard")
    def elis_function(then=None):
        subprocess.run([sys.executable, "-c", "pass"], check=True)
        if then:
            then()
        return "done"

    monkeypatch.setitem(sandbox._declared, "entries", {"clipboard"})
    P.set_prompt_handler(lambda req: P.ALLOW_ONCE)
    try:
        assert entry_plugin.call(elis_function) == "done"
        out = tmp_path / "callback.txt"
        with pytest.raises(PermissionError, match="filesystem_write"):
            entry_plugin.call(elis_function, lambda: entry_plugin.write(str(out)))
        assert not out.exists()
        with pytest.raises(PermissionError, match="process_exec"):
            entry_plugin.call(subprocess.run, [sys.executable, "-c", "pass"])
    finally:
        P.set_prompt_handler(None)
        sandbox.reset_session_grants()

