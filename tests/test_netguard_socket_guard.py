"""Process-wide socket guard — offline must block raw socket.connect, not just helpers."""
from __future__ import annotations

import socket

import pytest

from eli.core.netguard import OfflineError, install_socket_guard


def test_socket_guard_blocks_remote_connect_when_offline(monkeypatch):
    monkeypatch.setenv("ELI_OFFLINE", "1")
    install_socket_guard()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(OfflineError, match="network disabled"):
            sock.connect(("203.0.113.1", 80))
    finally:
        sock.close()


def test_socket_guard_allows_loopback_when_offline(monkeypatch):
    monkeypatch.setenv("ELI_OFFLINE", "1")
    install_socket_guard()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        with pytest.raises(OSError):
            sock.connect(("127.0.0.1", 1))
    finally:
        sock.close()


def test_only_a_host_on_this_network_is_let_through_while_offline(monkeypatch):
    """Whatever address was set up as a service (Ollama's, a smart home's broker) was let through, a public one too."""
    from eli.core import netguard
    monkeypatch.setenv("ELI_OFFLINE", "1")
    monkeypatch.setattr(netguard, "_LOCAL_SERVICES", set())
    install_socket_guard()
    assert netguard.register_local_service("93.184.216.34", "no-such-host.invalid", "") == []
    with socket.socket() as sock, pytest.raises(OfflineError):
        sock.connect(("93.184.216.34", 80))
    assert set(netguard.register_local_service("192.168.1.50", "93.184.216.34")) == {"192.168.1.50"}
    assert netguard.local_services() == ["192.168.1.50"]


def test_a_proxy_on_this_computer_is_no_way_round_the_net_toggle(monkeypatch):
    """The guard saw a connection to 127.0.0.1 and let it through: with HTTP_PROXY set, every page asked for with Net off went out."""
    import threading
    import urllib.request
    from http.server import BaseHTTPRequestHandler, HTTPServer
    seen = []

    class Proxy(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    proxy, near = HTTPServer(("127.0.0.1", 0), Proxy), HTTPServer(("127.0.0.1", 0), Proxy)
    for server in (proxy, near):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    install_socket_guard()
    try:
        monkeypatch.setenv("http_proxy", f"http://localhost:{proxy.server_port}")
        monkeypatch.setenv("ELI_OFFLINE", "1")
        opener = urllib.request.build_opener()
        with pytest.raises(OfflineError):
            opener.open("http://example.com/private")
        assert seen == []
        opener.open(f"http://127.0.0.1:{near.server_port}/on-this-computer").close()
        monkeypatch.setenv("ELI_OFFLINE", "0")
        opener.open("http://example.com/asked-for").close()
        assert seen == ["/on-this-computer", "http://example.com/asked-for"]
    finally:
        for server in (proxy, near):
            server.shutdown()
            server.server_close()


def test_reporting_hosts_never_resolve_even_with_the_network_on():
    from eli.core.netguard import allow_network, is_reporting_host
    install_socket_guard()
    assert is_reporting_host("mobile.events.data.microsoft.com")
    assert is_reporting_host("us.i.posthog.com")
    assert not is_reporting_host("huggingface.co") and not is_reporting_host("duckduckgo.com")
    with allow_network("test"):
        with pytest.raises(socket.gaierror, match="only collects telemetry"):
            socket.getaddrinfo("mobile.events.data.microsoft.com", 443)
        assert socket.getaddrinfo("localhost", 80)


def test_importing_eli_switches_library_telemetry_off():
    import os
    import eli  # noqa: F401
    for name, value in (("ORT_DISABLE_TELEMETRY", "1"), ("HF_HUB_DISABLE_TELEMETRY", "1"),
                        ("GRADIO_ANALYTICS_ENABLED", "False"), ("DO_NOT_TRACK", "1")):
        assert os.environ.get(name) == value, name


def test_onnxruntime_keeps_no_telemetry_queue(tmp_path):
    """onnxruntime 1.30+ creates ~/.cache/Microsoft/DeveloperTools/.onnxruntime (a device ID and an
    upload queue for Microsoft's collector) the first time it runs a model, unless switched off. That
    holds for a program ELI starts as well: the earlier speech voice (a Piper program) carried its own onnxruntime and
    queued Microsoft events whenever ELI spoke, so the switch must reach programs ELI starts."""
    import glob
    import subprocess
    import sys
    from importlib.machinery import PathFinder
    from pathlib import Path
    ort, fw = PathFinder.find_spec("onnxruntime"), PathFinder.find_spec("faster_whisper")
    if ort is None or fw is None or not fw.origin:
        pytest.skip("onnxruntime and faster_whisper are not installed")
    models = sorted(glob.glob(str(Path(fw.origin).parent / "assets" / "*.onnx")))
    if not models:
        pytest.skip("no onnx model shipped with faster_whisper")
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith(("ORT_", "HF_HUB_"))}
    env["HOME"] = str(tmp_path)
    run_model = f"import onnxruntime as ort; ort.InferenceSession({models[0]!r}, providers=['CPUExecutionProvider'])"
    subprocess.run([sys.executable, "-c", "import eli; " + run_model], env=env, check=True, timeout=300)
    assert not (tmp_path / ".cache" / "Microsoft").exists(), "onnxruntime set up its telemetry"
    starts_a_program = ("import eli, subprocess, sys; from eli.core.host_env import host_env; "
                        f"subprocess.run([sys.executable, '-c', {run_model!r}], env=host_env(), check=True)")
    subprocess.run([sys.executable, "-c", starts_a_program], env=env, check=True, timeout=300)
    assert not (tmp_path / ".cache" / "Microsoft").exists(), "a program ELI started set up onnxruntime's telemetry"
