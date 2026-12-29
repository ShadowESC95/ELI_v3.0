"""A speech program for tests: a server on this machine that takes OpenAI's speech calls and lists what it has in one of the ways
such programs do (`lists`). It speaks a tone and hears whatever `hears_as` says. `asked` is each request's path and body, in order."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Tuple

import numpy as np

RATE = 24000
VOICE, SPEAKS, HEARS = "kestrel", "wren-tts", "heron-asr"

LISTS: Dict[str, Dict[str, Any]] = {
    "by model": {"/v1/models": {"data": [{"id": SPEAKS, "task": "text-to-speech"}, {"id": HEARS, "task": "automatic-speech-recognition"}]},
                 "/v1/audio/models": {"models": [{"id": SPEAKS, "voices": [{"name": VOICE}]}]}},
    "voices": {"/v1/models": {"data": [{"id": SPEAKS}]}, "/v1/audio/voices": {"voices": [{"id": VOICE, "name": VOICE}]},
               "/openapi.json": {"paths": {"/v1/audio/speech": {}}}},
    "names only": {"/voices": {"voices": [VOICE]}},
    "models only": {"/v1/models": {"data": [{"id": SPEAKS}]}},
}


def tone() -> np.ndarray:
    return (0.5 * np.sin(2 * np.pi * 440.0 * np.arange(RATE // 2) / RATE)).astype("float32")


class ASpeechServer:
    def __init__(self, lists: str = "by model") -> None:
        self.asked: List[Tuple[str, bytes]] = []
        self.hears_as = "Open the harbour plans."
        self.sound = b""
        server = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                server.asked.append((self.path, b""))
                held = LISTS[lists].get(self.path)
                self._send(200 if held is not None else 404, "application/json", json.dumps(held or {}).encode())

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                server.asked.append((self.path, body))
                if self.path == "/v1/audio/speech":
                    self._send(200, "audio/wav", server.sound or _wav(tone()))
                else:
                    self._send(200, "application/json", json.dumps({"text": server.hears_as}).encode())

            def _send(self, code, kind, body):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def bodies(self, path: str) -> List[bytes]:
        return [body for asked, body in self.asked if asked == path]


def _wav(samples: np.ndarray) -> bytes:
    from eli.perception.tts_kokoro import to_wav
    return to_wav(samples, RATE)
