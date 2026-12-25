"""Ollama host handling: scheme-less hosts, custom ports, IPv6 fallback, LAN access.

Ollama's own docs/installers set OLLAMA_HOST without a scheme ("127.0.0.1:11434"),
and users type "localhost:11434" into the host box. urllib rejects both with
"unknown url type", which silently broke Ollama support on every OS.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from eli.integrations.ollama import client


@pytest.mark.parametrize("raw,expected", [
    ("127.0.0.1:11434", "http://127.0.0.1:11434"),
    ("0.0.0.0:11434", "http://0.0.0.0:11434"),
    ("localhost:11434", "http://localhost:11434"),
    ("localhost", "http://localhost:11434"),
    ("192.168.1.5", "http://192.168.1.5:11434"),
    ("192.168.1.5:11434", "http://192.168.1.5:11434"),
    ("10.0.0.7:1234", "http://10.0.0.7:1234"),
    ("http://box.lan:9999", "http://box.lan:9999"),
    ("http://localhost:11434/", "http://localhost:11434"),
    ("https://ollama.box.lan", "https://ollama.box.lan:11434"),
    ("[::1]:11434", "http://[::1]:11434"),
    ("[2001:db8::1]", "http://[2001:db8::1]:11434"),
    ("  10.0.0.7:1234  ", "http://10.0.0.7:1234"),
    ("", client.DEFAULT_HOST),
    (None, client.DEFAULT_HOST),
])
def test_normalise_host(raw, expected):
    assert client.normalise_host(raw) == expected


def test_env_host_without_scheme_is_usable(monkeypatch):
    monkeypatch.setenv("OLLAMA_HOST", "127.0.0.1:11434")
    assert client._host() == "http://127.0.0.1:11434"


def test_configured_host_without_scheme_is_usable(monkeypatch):
    monkeypatch.delenv("OLLAMA_HOST", raising=False)
    monkeypatch.setattr(client, "_host", lambda: client.normalise_host("box.lan:9999"))
    assert client.candidate_hosts()[0] == "http://box.lan:9999"


def test_localhost_falls_back_to_ipv4():
    """localhost resolves to ::1 first on many Windows boxes while Ollama binds
    IPv4 — without this fallback that reads as 'Ollama is not running'."""
    assert client.candidate_hosts("localhost:11434") == [
        "http://localhost:11434", "http://127.0.0.1:11434"]


def test_explicit_ipv4_has_no_redundant_fallback():
    assert client.candidate_hosts("127.0.0.1:11434") == ["http://127.0.0.1:11434"]


def test_custom_port_is_preserved_in_fallback():
    assert client.candidate_hosts("localhost:9999") == [
        "http://localhost:9999", "http://127.0.0.1:9999"]


def test_lan_host_is_registered_with_netguard():
    """Ollama on another machine is a deliberate local service, not internet access;
    offline-by-default previously blocked it with no explanation."""
    from eli.core import netguard
    host = "192.168.77.88"
    netguard.unregister_local_service(host)
    client._registered_hosts.discard(f"http://{host}:11434")
    assert not netguard._is_local_host(host)
    client._allow_via_netguard(f"http://{host}:11434")
    assert netguard._is_local_host(host)
    netguard.unregister_local_service(host)


def test_install_hint_is_os_specific(as_host):
    for plat, needle in (("macos", "brew"), ("windows", "Start menu"), ("linux", "systemctl")):
        as_host(plat)
        assert needle in client.install_hint()


def test_gui_query_normalises_the_same_way(monkeypatch):
    """The startup picker/wizard must accept exactly what the client accepts."""
    try:
        from eli.gui.panels import startup
    except Exception as exc:
        pytest.skip(f"GUI panels unavailable here: {exc}")
    seen = []

    def fake_urlopen(url, timeout=0):
        seen.append(url)
        raise OSError("no server")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr("eli.integrations.ollama.client.ensure_server_running", lambda *a, **k: None)
    names, err = startup._query_ollama_tags("localhost:11434", timeout=1)
    assert names is None and err is not None
    assert seen and seen[0] == "http://localhost:11434/api/tags"


def test_startup_listing_registers_a_lan_host_with_the_network_guard(monkeypatch):
    """The start-up window and the wizard read /api/tags with a call of their own that skipped the
    guard's registration, so a LAN Ollama typed there was blocked while the message said ELI allows
    it. They read through the window's one reader, which registers the address first."""
    try:
        from eli.gui.panels import startup
    except Exception as exc:
        pytest.skip(f"GUI panels unavailable here: {exc}")
    import io
    order = []
    monkeypatch.setattr("eli.integrations.ollama.client._allow_via_netguard",
                        lambda base: order.append(("allow", base)))

    def fake_urlopen(url, timeout=0):
        order.append(("open", url, timeout))
        return io.BytesIO(b'{"models": [{"name": "zeta:1"}, {"name": "alpha:2"}, {"size": 3}]}')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    names, err = startup._query_ollama_tags("http://192.0.2.10:11434", timeout=3)
    assert (names, err) == (["alpha:2", "zeta:1"], None)
    assert order[:2] == [("allow", "http://192.0.2.10:11434"),
                         ("open", "http://192.0.2.10:11434/api/tags", 3)]


def test_ollama_never_starts_or_answers_unless_it_is_the_chosen_backend(monkeypatch):
    """An earlier release started `ollama serve` at launch with a GGUF model in use. Ollama is the user's choice:
    started only when chosen (or while being chosen in the GUI / start-up), never a fallback."""
    import subprocess
    from eli.integrations.ollama import client
    spawned = []
    monkeypatch.delenv("ELI_OLLAMA_AUTOSTART", raising=False)
    monkeypatch.setattr(client, "is_running", lambda: False)
    monkeypatch.setattr(client, "ollama_chosen", lambda: False)
    monkeypatch.setattr(client, "_autostart_tried", False)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ollama")
    monkeypatch.setattr(client, "candidate_hosts", lambda *a, **k: ["http://127.0.0.1:11434"])
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: spawned.append(a))
    assert client.ensure_server_running(timeout=0.1) is False
    with pytest.raises(RuntimeError, match="not ELI's selected backend"):
        client.ask("any-model", [{"role": "user", "content": "hi"}], timeout=1)
    assert not spawned
    client.ensure_server_running(timeout=0.1, user_choice=True)
    assert spawned


@pytest.fixture
def an_ollama(tmp_path, monkeypatch):
    """A server on this machine answering as Ollama does, with ELI's settings in a folder of their own: the paths
    each call reached, and the server's address to set as the host."""
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    for name in ("OLLAMA_HOST", "ELI_OLLAMA_HOST", "ELI_PROVIDER", "ELI_OLLAMA_AUTOSTART"):
        monkeypatch.delenv(name, raising=False)
    reached = []
    answers = {"/api/version": {"version": "0"},
               "/api/ps": {"models": [{"name": "kestrel:1b", "model": "kestrel:1b", "digest": "d1"}]},
               "/api/chat": {"message": {"role": "assistant", "content": "persona ok"}, "done": True}}

    class Ollama(BaseHTTPRequestHandler):
        def _answer(self):
            reached.append(self.path)
            body = json.dumps(answers.get(self.path, {})).encode()
            self.send_response(200 if self.path in answers else 404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._answer()

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._answer()

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Ollama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield reached, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def test_the_executor_asks_ollama_nothing_unless_it_is_the_chosen_backend(an_ollama, monkeypatch):
    """Status and the persona lock asked Ollama what it had loaded whatever backend was chosen."""
    from eli.core.runtime_settings import update_settings
    reached, host = an_ollama
    monkeypatch.setenv("OLLAMA_HOST", host)
    from eli.execution import executor_enhanced as ex
    update_settings(provider="bundled_gguf", ollama_host=host)
    assert ex.get_status()["ollama_ps"] == {"models": []}
    ex.persona_lock_set("kestrel:1b")
    assert reached == []


def test_the_executor_reaches_ollama_at_the_host_set_in_settings(an_ollama):
    """The executor read the host from the environment alone, so a host set in Settings went unused."""
    from eli.core.runtime_settings import update_settings
    from eli.execution import executor_enhanced as ex
    reached, host = an_ollama
    update_settings(provider="ollama", ollama_host=host)
    assert ex.get_status()["ollama_ps"]["models"][0]["digest"] == "d1"
    assert ex.persona_lock_set("kestrel:1b")["lock"]["ollama_digest"] == "d1"
    assert ex._ollama_chat_raw("say it", temperature=0.0, num_predict=4)["content"] == "persona ok"
    assert {"/api/ps", "/api/chat"} <= set(reached)
