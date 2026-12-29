"""An Ollama for tests: a server on this machine that answers over HTTP what Ollama answers, holding a small chat model, an
embedding model and a cloud model. `asked` is each request's path and body, in order; `hold` keeps a reply from ending."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Tuple

MODEL, EMBEDS, CLOUD = "kestrel:1b", "wren-embed:latest", "heron:400b-cloud"
CONTEXT = 4096
_BYTES = 4


class AnOllama:
    def __init__(self) -> None:
        self.asked: List[Tuple[str, Dict[str, Any]]] = []
        self.says, self.thinks = ["Good ", "morning."], []
        self.sure = 0.0   # the log of the chance each piece it says had
        self.hold = False
        self.dropped = threading.Event()
        self.loaded: Dict[str, int] = {}
        ollama = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self._answer({})

            def do_POST(self):
                self._answer(json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"))

            def _answer(self, body):
                ollama.asked.append((self.path, body))
                try:
                    ollama.answer(self, body)
                except (BrokenPipeError, ConnectionResetError):
                    ollama.dropped.set()

            def log_message(self, *a):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.host = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.hold = False
        self._server.shutdown()
        self._server.server_close()

    def paths(self) -> List[str]:
        return [path for path, _body in self.asked]

    @staticmethod
    def _send(to, code: int, *lines: Dict[str, Any]) -> None:
        to.send_response(code)
        to.send_header("Content-Type", "application/x-ndjson")
        to.end_headers()
        for line in lines:
            to.wfile.write(json.dumps(line).encode() + b"\n")
            to.wfile.flush()

    def answer(self, to, body: Dict[str, Any]) -> None:
        name = str(body.get("model") or "")
        if to.path == "/api/version":
            self._send(to, 200, {"version": "0"})
        elif to.path == "/api/tags":
            self._send(to, 200, {"models": [{"name": MODEL, "digest": "d1"}, {"name": EMBEDS, "digest": "d2"},
                                            {"name": CLOUD, "remote_host": "https://ollama.com:443", "remote_model": "heron:400b"}]})
        elif to.path == "/api/ps":
            self._send(to, 200, {"models": [{"name": n, "context_length": c, "size_vram": 1} for n, c in self.loaded.items()]})
        elif to.path == "/api/show":
            self._send(to, 200, {"capabilities": ["embedding"] if name == EMBEDS else ["completion", "thinking"],
                                 "modelfile": "FROM /not/readable/here", "model_info": {
                                     "general.architecture": "kestrel", "kestrel.context_length": 32768,
                                     "tokenizer.ggml.eos_token_id": 2, "tokenizer.ggml.tokens": ["a", "<|say|>", "<|end|>"],
                                     "tokenizer.ggml.token_type": [1, 3, 3]}})
        elif to.path == "/api/pull":
            self._send(to, 200, {"status": "pulling", "total": 10, "completed": 5})
            while self.hold:
                self._line(to, {"status": "pulling", "total": 10, "completed": 5})
            self._line(to, {"status": "success"})
        elif to.path == "/api/generate" and body.get("keep_alive") == 0:
            self.loaded.pop(name, None)
            self._send(to, 200, {"done": True})
        elif to.path == "/api/generate":
            room = int((body.get("options") or {}).get("num_ctx") or CONTEXT)
            self.loaded[name] = room
            tokens = len((str(body.get("system") or "") + str(body.get("prompt") or "")).encode()) // _BYTES + 1
            if tokens > room:
                self._send(to, 400, {"error": f"request ({tokens} tokens) exceeds the available context size ({room} tokens)"})
                return
            done = {"done": True, "prompt_eval_count": tokens, "eval_count": len(self.says)}
            if body.get("stream") is False:
                self._send(to, 200, {"response": "".join(self.says), **done})
                return
            self._send(to, 200)
            for thought in self.thinks if body.get("think") else []:
                self._line(to, {"thinking": thought, "response": ""})
            for word in self.says:
                self._line(to, {"response": word, **({"logprobs": [{"token": word, "logprob": self.sure, "bytes": list(word.encode())}]}
                                                     if body.get("logprobs") else {})})
            while self.hold:
                self._line(to, {"response": "and "})
            self._line(to, {"response": "", **done})
        else:
            self._send(to, 404, {"error": "not found"})

    def _line(self, to, piece: Dict[str, Any]) -> None:
        to.wfile.write(json.dumps(piece).encode() + b"\n")
        to.wfile.flush()
        time.sleep(0.01)
