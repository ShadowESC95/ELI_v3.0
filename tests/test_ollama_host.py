"""Ollama host handling: scheme-less hosts, custom ports, IPv6 fallback, LAN access.

Ollama's own docs/installers set OLLAMA_HOST without a scheme ("127.0.0.1:11434"),
and users type "localhost:11434" into the host box. urllib rejects both with
"unknown url type", which silently broke Ollama support on every OS.
"""
from __future__ import annotations

import os
import socket

import pytest

from eli.integrations.ollama import client
from tests._an_ollama import CLOUD, EMBEDS, MODEL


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


def test_lan_host_is_registered_with_netguard(monkeypatch):
    """Ollama on another machine is a deliberate local service, not internet access;
    offline-by-default previously blocked it with no explanation."""
    from eli.core import netguard
    host = "192.168.77.88"
    monkeypatch.setattr(netguard, "_LOCAL_SERVICES", set())
    client._registered_hosts.discard(f"http://{host}:11434")
    assert not netguard._is_local_host(host)
    client._allow_via_netguard(f"http://{host}:11434")
    assert netguard._is_local_host(host)


def test_install_hint_is_os_specific(as_host):
    for plat, needle in (("macos", "brew"), ("windows", "Start menu"), ("linux", "systemctl")):
        as_host(plat)
        assert needle in client.install_hint()


@pytest.fixture
def an_ollama(tmp_path, monkeypatch):
    """A server answering as Ollama does (tests/_an_ollama.py), with ELI's settings in a folder of their own."""
    from tests._an_ollama import AnOllama
    from tests._state_env import state_env
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    for name in ("OLLAMA_HOST", "OLLAMA_MODEL", "ELI_CHAT_MODEL", "ELI_PROVIDER", "ELI_NETWORK_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    client._runs_here.clear()
    ollama = AnOllama()
    yield ollama
    from eli.cognition import gguf_inference
    gguf_inference.unload_model()
    ollama.close()


def _use(ollama, model=MODEL, **settings):
    from eli.core.runtime_settings import update_settings
    update_settings(provider="ollama", ollama_host=ollama.host, ollama_model=model, **settings)


def _load():
    from eli.cognition import gguf_inference
    return gguf_inference.load_model(force_reload=True)


def test_a_file_is_the_default_and_ollama_is_then_asked_nothing(an_ollama, monkeypatch):
    """Status, the persona lock and the chat fallback asked Ollama whatever model was chosen."""
    from eli.core.runtime_settings import DEFAULTS, update_settings
    from eli.execution import executor_enhanced as ex
    assert "gguf" in DEFAULTS["provider"]
    update_settings(provider="bundled_gguf", ollama_host=an_ollama.host, ollama_model=MODEL)
    ex.get_status()
    ex.persona_lock_set()
    assert ex.chat("hello there", skip_router=True)["error"] == "model_not_loaded"
    assert client.chosen_model() == "" and client.digest_of(MODEL) == ""
    assert an_ollama.asked == []


def test_the_chosen_model_answers_as_the_loaded_one(an_ollama):
    """With Ollama chosen, only the window's bare chat used it: commands, memory and reasoning had no model."""
    from eli.cognition import gguf_inference as g
    from eli.execution import executor_enhanced as ex
    _use(an_ollama)
    _load()
    assert g.chat_completion("how are you?", system="You are Pip.") == "Good morning."
    assert "".join(c["response"] for c in g.generate(prompt="again", system="You are Pip.", stream=True)) == "Good morning."
    path, body = an_ollama.asked[-1]
    assert path == "/api/generate" and (body["system"], body["prompt"]) == ("You are Pip.", "again") and "raw" not in body
    assert ex.get_status()["model"] == MODEL == str(g.get_model_path())
    assert g.get_effective_runtime_report()["provider"] == "ollama"
    assert ex.persona_lock_set()["lock"]["ollama_digest"] == "d1"
    assert g.context_window() == g.get_effective_runtime_report()["n_ctx"] == an_ollama.loaded[MODEL]


def test_it_runs_with_room_for_elis_own_prompt(an_ollama):
    """Ollama's own choice of context can be smaller than ELI's persona."""
    from eli.core.startup_hardware_optimizer import prompt_floor_tokens
    _use(an_ollama)
    assert _load().n_ctx() >= prompt_floor_tokens() > 0
    _use(an_ollama, n_ctx=9000, n_ctx_model=MODEL)
    assert _load().n_ctx() == 9000
    _use(an_ollama, n_ctx=7000, n_ctx_model="some-file.gguf")
    assert _load().n_ctx() != 7000, "a context typed for another model"


def test_reasoning_is_asked_for_and_kept_out_of_the_reply(an_ollama):
    from eli.cognition import gguf_inference as g
    _use(an_ollama)
    llm = _load()
    an_ollama.thinks = ["They greet ", "me."]
    on, off = ("".join(piece["choices"][0]["text"] for piece in llm(
        g._format_chat("You are Pip.", "hi", think=think), temperature=0, max_tokens=9, top_p=1, top_k=1, repeat_penalty=1,
        stop=[], stream=True)) for think in (True, False))
    assert on == "<think>They greet me.</think>Good morning." and off == "Good morning."
    assert g.chat_completion("hi") == "Good morning."


def test_a_constrained_answer_is_asked_for_in_ollamas_words(an_ollama):
    from eli.cognition import gguf_inference as g
    from eli.cognition.llm_intent import _action_grammar
    _use(an_ollama)
    _load()
    an_ollama.says = ['{"area": "music", "confidence": 0.9}']
    g.chat_completion("which?", grammar=g.label_grammar("area", ["music", "files"]))
    held_to = an_ollama.asked[-1][1]["format"]
    assert held_to["properties"]["area"] == {"enum": ["music", "files"]} and held_to["required"] == ["area", "confidence"]
    g.chat_completion("which?", grammar=_action_grammar(["OPEN_APP", "CHAT"]))
    calls = {tuple(c["properties"]["action"]["enum"]): c["properties"].get("args") for c in an_ollama.asked[-1][1]["format"]["anyOf"]}
    assert calls.pop(("CHAT",)) is None, "nothing is read after CHAT"
    assert list(next(args for names, args in calls.items() if "OPEN_APP" in names)["properties"]) == ["name", "file"]


def test_stop_ends_it_in_ollama_too(an_ollama):
    """The connection stayed open behind a stopped reply: Ollama wrote on, and the next turn waited for it."""
    from eli.cognition import gguf_inference as g
    _use(an_ollama)
    _load()
    an_ollama.hold = True
    reply = g.generate(prompt="a long story", stream=True)
    next(reply)
    g.request_cancel_generation()
    try:
        list(reply)
        assert an_ollama.dropped.wait(5)
    finally:
        g.clear_cancel_generation()


def test_a_prompt_too_long_is_shortened_by_ollamas_own_count(an_ollama):
    from eli.cognition import gguf_inference as g
    _use(an_ollama, n_ctx=2048, n_ctx_model=MODEL)
    llm = _load()
    llm._bytes_a_token = 40.0   # as after prose, when dense text follows
    assert g.chat_completion("tide 3.2m; " * 4000, system="You are Pip.") == "Good morning."


def test_an_embedding_model_is_refused_by_name(an_ollama):
    _use(an_ollama, model=EMBEDS)
    with pytest.raises(ValueError, match="not a chat model"):
        _load()


def test_a_cloud_model_waits_for_the_net_toggle(an_ollama, monkeypatch):
    """Ollama answers on this computer and passes a cloud model's conversation on, which the network guard cannot see."""
    from eli.core.netguard import OfflineError
    monkeypatch.delenv("ELI_OFFLINE", raising=False)
    _use(an_ollama, model=CLOUD, network_enabled=False)
    assert client.installed() == [MODEL, EMBEDS]
    with pytest.raises(OfflineError, match="Net toggle"):
        _load()
    assert "/api/generate" not in an_ollama.paths()
    _use(an_ollama, model=CLOUD, network_enabled=True)
    assert CLOUD in client.installed() and _load() is not None
    from eli.cognition import gguf_inference as g
    _use(an_ollama, model=CLOUD, network_enabled=False)
    before = len(an_ollama.asked)
    with pytest.raises(OfflineError):
        g.chat_completion("a private thing")
    assert "/api/generate" not in an_ollama.paths()[before:]


def test_only_a_model_eli_loaded_is_taken_out_of_ollama(an_ollama):
    from eli.cognition import gguf_inference as g
    from eli.integrations.ollama import server
    _use(an_ollama)
    _load()
    assert an_ollama.asked[-2][1]["keep_alive"] == -1 and server.kept() == {"model": MODEL}
    g.unload_model()
    assert an_ollama.loaded == {} and server.kept() == {}
    an_ollama.loaded[MODEL] = 32768
    _load()
    g.unload_model()
    assert an_ollama.loaded == {MODEL: 32768}, "it was there for another program"


def test_the_windows_unload_button_frees_the_model(an_ollama):
    """It only let go of the window's own reference: the model, a file's too, kept its memory behind "Not loaded"."""
    from eli.cognition import gguf_inference as g
    from eli.gui.main_window.models import LocalModelManager
    _use(an_ollama)
    window = LocalModelManager()
    assert window.load_from_ollama() and MODEL in window.status_line() and an_ollama.loaded
    window.unload()
    assert g._llm is None and an_ollama.loaded == {} and not window.is_loaded


OLLAMA = """#!/usr/bin/env python3
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(json.dumps({k: os.environ.get(k) for k in ("OLLAMA_NO_CLOUD", "OLLAMA_MODELS", "OLLAMA_NOPRUNE")}).encode())
    def log_message(self, *a): pass
if sys.argv[1] == "--version":
    sys.exit()
assert sys.argv[1] == "serve"
host, port = os.environ["OLLAMA_HOST"].split(":")
HTTPServer((host, int(port)), H).serve_forever()
"""


@pytest.fixture
def its_program(an_ollama, tmp_path, monkeypatch, request):
    """An Ollama program that is installed here and off, at an address of its own."""
    if os.name == "nt":
        pytest.skip("the stand-in program is a script")
    from eli.integrations.ollama import server
    program = tmp_path / "bin" / "ollama"
    program.parent.mkdir()
    program.write_text(OLLAMA, encoding="utf-8")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path / "models"))
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    request.addfinalizer(server.stop)
    from eli.core.runtime_settings import update_settings
    update_settings(provider="ollama", ollama_host=f"http://127.0.0.1:{port}", ollama_model=MODEL)
    return program


def test_only_the_switch_starts_ollama(its_program):
    """It was started as ELI's chosen model loaded, and when the start-up window showed it."""
    import psutil
    from eli.gui.panels.model_choice import _ollama_names
    from eli.integrations.ollama import server
    with pytest.raises(ConnectionError, match="Switch it on"):
        _load()
    assert _ollama_names(client.get_active_host()) == [] and not client.is_running()
    assert server.start() and server.is_ours()
    assert any(str(its_program) in p.cmdline() for p in psutil.Process(server._ours.pid).children()), "not one installed here"
    assert server.stop() == {"ok": True} and not client.is_running() and not server.is_ours()
    assert server.start() and server.stop() == {"ok": True}


def test_one_that_runs_already_is_not_elis(an_ollama):
    from eli.integrations.ollama import server
    _use(an_ollama)
    assert server.start() and not server.is_ours()


def test_the_server_eli_started_ends_when_eli_is_killed(its_program, request):
    import subprocess
    import sys
    import time
    from pathlib import Path
    eli = subprocess.Popen([sys.executable, "-c", "import time; from eli.integrations.ollama import server; "
                            "print(server.start(), flush=True); time.sleep(600)"],
                           stdout=subprocess.PIPE, text=True, cwd=Path(__file__).resolve().parents[1])
    request.addfinalizer(eli.kill)
    assert "True" in (line.strip() for line in eli.stdout) and client.is_running()
    eli.kill()
    eli.wait()
    until = time.monotonic() + 60
    while client.is_running() and time.monotonic() < until:
        time.sleep(0.2)
    assert not client.is_running()


@pytest.mark.parametrize("net_on", [False, True])
def test_with_net_off_the_server_eli_starts_stays_off_the_internet_too(its_program, monkeypatch, net_on):
    """Started plainly, Ollama asks ollama.com by itself which models to recommend."""
    from eli.core.runtime_settings import update_settings
    from eli.integrations.ollama import server
    monkeypatch.delenv("ELI_OFFLINE", raising=False)
    update_settings(network_enabled=net_on)
    assert server.start()
    assert client._get("/api/version")["OLLAMA_NO_CLOUD"] == (None if net_on else "1")


def test_the_models_of_the_systems_service_are_found_and_only_read(its_program, tmp_path, monkeypatch):
    """Ollama's Linux installer keeps them in the service's folder: a server started by hand showed none."""
    from eli.integrations.ollama import server
    monkeypatch.delenv("OLLAMA_MODELS")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    services = tmp_path / "its folder"
    (services / "manifests").mkdir(parents=True)
    systemctl = its_program.with_name("systemctl")
    systemctl.write_text(f"#!/bin/sh\necho User=ollama\necho 'Environment=PATH=/usr/bin \"OLLAMA_MODELS={services}\"'\n")
    systemctl.chmod(0o755)
    assert client.ollama_models_dir() == services
    services.chmod(0o555)
    try:
        assert server.start()
        told = client._get("/api/version")
        assert told["OLLAMA_MODELS"] == str(services) and told["OLLAMA_NOPRUNE"] == "1"
    finally:
        services.chmod(0o755)
    mine = tmp_path / "home" / ".ollama" / "models"
    (mine / "manifests" / "registry" / "library" / "kestrel" / "1b").mkdir(parents=True)
    assert client.ollama_models_dir() == mine, "the user's own come first"


def test_a_server_on_another_computer_is_neither_started_nor_stopped(monkeypatch):
    """Once the network guard let ELI reach it, it counted as this computer: Start made a second server here."""
    from eli.integrations.ollama import server
    monkeypatch.setenv("OLLAMA_HOST", "192.0.2.10:11434")
    client._allow_via_netguard(client.get_active_host())
    assert client.on_this_network() and not server.is_local()
    assert server.stop()["ok"] is False and "OLLAMA_HOST=0.0.0.0" in server.no_answer()


def test_this_computer_by_any_of_its_addresses(monkeypatch):
    import psutil
    from eli.integrations.ollama import server
    mine = [a.address for on in psutil.net_if_addrs().values() for a in on if a.family == socket.AF_INET]
    for name in ("localhost", "0.0.0.0", socket.gethostname(), *mine):
        monkeypatch.setenv("OLLAMA_HOST", f"{name}:11434")
        assert server.is_local(), name
    monkeypatch.setenv("OLLAMA_HOST", "0.0.0.0:11434")
    assert client.candidate_hosts() == ["http://127.0.0.1:11434"], "Windows cannot connect to 0.0.0.0"


def test_a_server_on_the_internet_waits_for_the_net_toggle(an_ollama, monkeypatch):
    from eli.core.netguard import install_socket_guard
    from eli.core.runtime_settings import update_settings
    monkeypatch.setenv("ELI_OFFLINE", "1")
    install_socket_guard()
    _use(an_ollama)
    update_settings(ollama_host="http://93.184.216.34:11434")
    with pytest.raises(ConnectionError, match="Net toggle is off"):
        _load()
    assert not client.on_this_network()
