"""A model Ollama runs, called the way ELI calls one it loaded itself. eli.cognition.gguf_inference holds it as the loaded
model, so every stage, command and agent uses it and none of them knows of Ollama. Ollama fills in the model's own chat
format: ELI's prompt comes as its parts (PARTS) and is handed over as those."""
from __future__ import annotations

import http.client
import json
import os
import queue
import re
import socket
import threading
from typing import Any, Dict, Iterator, List, Optional
from urllib.parse import urlsplit

from eli.integrations.ollama import client, server
from eli.utils.log import get_logger

log = get_logger(__name__)

_POLL_S = 0.1
_BETWEEN = "\u2063ELI-PART-7f3a\u2063"
_THINK = ("<think>", "</think>")

# The chat template ELI fills in for these models (eli/cognition/chat_template.py): the system words, the person's, and
# whether to reason, side by side.
PARTS = """{%- set system = messages[0]['content'] if messages[0]['role'] == 'system' else '' -%}
{%- set said = messages | selectattr('role', 'equalto', 'user') | first -%}
{{- system + BETWEEN + said['content'] + BETWEEN + SWITCH -}}
{%- if messages[-1]['role'] == 'assistant' -%}
{{- ('<think>' + messages[-1]['thinking'] + '</think>' if messages[-1]['thinking'] and THINKS else '') + messages[-1]['content'] -}}
{%- endif -%}"""


class OllamaModel:
    n_batch = 0
    keeps_its_state = True   # its cache and its scores stay in Ollama: ELI neither saves the one nor reads the other

    def __init__(self, name: str, n_ctx: int = 0) -> None:
        client.check_allowed(name)
        self.name = self.model_path = name
        self.host = client.candidate_hosts()[0]
        about = client._post("/api/show", {"model": name, "verbose": True}, timeout=60)
        info = dict(about.get("model_info") or {})
        self._tokens: List[str] = info.pop("tokenizer.ggml.tokens", None) or []
        self._kinds: List[int] = info.pop("tokenizer.ggml.token_type", None) or []
        does = about.get("capabilities") or ["completion"]
        if "completion" not in does:
            raise ValueError(f"{name} is not a chat model: Ollama lists it for {', '.join(does)}. Choose another one.")
        self.thinks = "thinking" in does
        self.metadata: Dict[str, Any] = {
            **{k: v for k, v in info.items() if not isinstance(v, (list, dict)) and v is not None},
            "tokenizer.chat_template": PARTS.replace("BETWEEN", json.dumps(_BETWEEN)).replace(
                "THINKS", str(self.thinks).lower()).replace(
                "SWITCH", "('on' if enable_thinking is not defined or enable_thinking else 'off')" if self.thinks else "''")}
        already = self._running()
        self._anothers = bool(already) and server.kept().get("model") != name
        self._ask_ctx = n_ctx or self._fitting(int(already.get("context_length") or 0), about)
        self._bytes_a_token = 0.0
        sample = self._sample()
        self._bytes_a_token = len(sample.encode("utf-8")) / max(1, self._count(sample))
        now = self._running()
        self.on_gpu = bool(now.get("size_vram"))
        self._ctx = int(now.get("context_length") or 0) or self._ask_ctx or self._trained()
        if not self._anothers:
            server.keep(model=name)

    def _running(self) -> Dict[str, Any]:
        """What Ollama says of this model while it holds it in memory; {} when it does not."""
        return next((m for m in client._get("/api/ps").get("models") or [] if m.get("name") in (self.name, f"{self.name}:latest")), {})

    def _trained(self) -> int:
        return int(self.metadata.get(f"{self.metadata.get('general.architecture')}.context_length") or 0)

    def _fitting(self, running: int, about: Dict[str, Any]) -> int:
        """The context to ask for when the user set none: the one it runs with if ELI's prompt fits it, else what fits
        this machine as for a model file (Ollama names the file, when it is here), else what the prompt needs. Ollama's
        own choice can be less than ELI's prompt."""
        from eli.cognition.gguf_inference import load_request
        from eli.core import load_plan
        from eli.core.startup_hardware_optimizer import prompt_floor_tokens
        needed = int(prompt_floor_tokens() or 0)
        if running and running >= needed:
            return running
        file = next((line[5:].strip() for line in str(about.get("modelfile") or "").splitlines() if line.startswith("FROM ")), "")
        plan = load_plan.plan(load_request(file, {}, n_ctx=0)) if os.access(file, os.R_OK) else None
        wanted = max(plan.n_ctx if plan else 0, needed)
        return min(wanted, self._trained() or wanted)

    @staticmethod
    def _sample() -> str:
        """Words of the kind ELI's prompts are made of, to learn how many bytes this model's tokens hold."""
        from eli.tools.registry.capabilities_doc import _C
        return " ".join(" ".join(what for _kind, what, _asked in list(_C.values())[:40]).split())

    def _count(self, text: str) -> int:
        """Load the model, and have it say how many tokens a text is."""
        return int(client._post("/api/generate", {**self._about(num_predict=1), "prompt": text, "raw": True, "stream": False},
                                timeout=600).get("prompt_eval_count") or 0)

    def _about(self, **options: Any) -> Dict[str, Any]:
        """The model and its settings, kept in memory while ELI runs unless it was there for another program."""
        return {"model": self.name, "options": {**({"num_ctx": self._ask_ctx} if self._ask_ctx else {}), **options},
                **({} if self._anothers else {"keep_alive": -1})}

    # What ELI asks of a model it loaded. Ollama keeps its tokens to itself, so a "token" here is as many bytes of text
    # as one of the model's holds (measured, and again at every reply), carried in the number itself.

    def n_ctx(self) -> int:
        return self._ctx

    def n_vocab(self) -> int:
        return len(self._tokens)

    def token_bos(self) -> int:
        return -1

    def token_eos(self) -> int:
        return int(self.metadata.get("tokenizer.ggml.eos_token_id", -1))

    def control_tokens(self) -> List[str]:
        from llama_cpp import LLAMA_TOKEN_TYPE_CONTROL
        return [t for t, kind in zip(self._tokens, self._kinds) if kind == LLAMA_TOKEN_TYPE_CONTROL]

    def tokenize(self, text: bytes, add_bos: bool = True, special: bool = False) -> List[int]:
        size = max(1.0, self._bytes_a_token)
        cuts = [int(i * size) for i in range(int(len(text) / size) + 1)] + [len(text)]
        return [self._held(text[a:b]) for a, b in zip(cuts, cuts[1:]) if b > a]

    @staticmethod
    def _held(piece: bytes) -> int:
        return -int.from_bytes(b"\x01" + piece, "big")

    def detokenize(self, tokens: List[int], prev_tokens: Optional[List[int]] = None, special: bool = False) -> bytes:
        return b"".join((-t).to_bytes((-t).bit_length() // 8 + 1, "big").lstrip(b"\x00")[1:] if t < 0
                        else self._tokens[t].encode("utf-8") for t in tokens)

    def close(self) -> None:
        """Take the model out of Ollama's memory, unless it was there before ELI used it."""
        if self._anothers:
            return
        try:
            client._post("/api/generate", {"model": self.name, "keep_alive": 0}, timeout=10)
        except (OSError, RuntimeError):
            log.debug("ollama: %s not unloaded", self.name, exc_info=True)
        server.keep(model=None)

    def __call__(self, prompt: str, *, temperature: float, max_tokens: int, top_p: float, top_k: int, repeat_penalty: float,
                 stop: List[str], stream: bool = False, grammar: Any = None, stopping_criteria: Any = None, **_: Any) -> Any:
        client.check_allowed(self.name)
        asked = {**self._about(temperature=temperature, num_predict=max_tokens, top_p=top_p, top_k=top_k,
                               repeat_penalty=repeat_penalty, stop=list(stop or [])), "stream": True, "truncate": False}
        *system, said, think = prompt.split(_BETWEEN) if _BETWEEN in prompt else (prompt, None)
        if think is None:
            asked.update(prompt=said, raw=True)
        else:
            asked.update(prompt=said, **({"system": system[0]} if system else {}), **({"think": think == "on"} if think else {}))
        if grammar is not None:
            asked.update(format=getattr(grammar, "json_schema", None) or "json", logprobs=True)
        pieces = self._pieces(asked, stopping_criteria)
        if stream:
            return ({"choices": [{"text": p["text"]}]} for p in pieces if p["text"])
        said_back, last, written = [], {}, []
        for last in pieces:
            said_back.append(last["text"])
            written += [(bytes(t.get("bytes") or ()), float(t["logprob"])) for t in last.get("logprobs") or [] if not last.get("thinking")]
        return {"choices": [{"text": "".join(said_back), "written": written}],
                "usage": {"prompt_tokens": last.get("prompt_eval_count"), "completion_tokens": last.get("eval_count")}}

    def _pieces(self, asked: Dict[str, Any], stopping: Any) -> Iterator[Dict[str, Any]]:
        """The reply as Ollama writes it, its reasoning marked as reasoning. ELI's stopping checks run while the prompt is
        read too: the connection is closed when one says stop, and Ollama then stops the model."""
        at = urlsplit(self.host)
        kind = http.client.HTTPSConnection if at.scheme == "https" else http.client.HTTPConnection
        line_up: "queue.Queue[Any]" = queue.Queue()
        connection = kind(at.hostname, at.port)
        connection.connect()
        line = connection.sock

        def read() -> None:
            try:
                connection.request("POST", at.path + "/api/generate", json.dumps(asked).encode("utf-8"),
                                   {"Content-Type": "application/json"})
                for piece in connection.getresponse():
                    line_up.put(json.loads(piece))
            except Exception as failure:   # noqa: BLE001 - handed to the call that waits for it
                line_up.put(failure)
            line_up.put(None)

        threading.Thread(target=read, name="eli-ollama-read", daemon=True).start()
        written: List[int] = []
        reasoning = False
        try:
            while True:
                try:
                    piece = line_up.get(timeout=_POLL_S)
                except queue.Empty:
                    if stopping is not None and stopping(written, None):
                        return
                    continue
                if piece is None:
                    return
                if isinstance(piece, Exception):
                    raise piece
                if piece.get("error"):
                    raise RuntimeError(self._refused(asked, str(piece["error"])))
                if piece.get("done") and piece.get("prompt_eval_count"):
                    self._learn(asked, int(piece["prompt_eval_count"]))
                thought, words = piece.get("thinking") or "", piece.get("response") or ""
                opens, closes = bool(thought) and not reasoning, reasoning and bool(words or piece.get("done"))
                reasoning = (reasoning or opens) and not closes
                text = (_THINK[0] if opens else "") + thought + (_THINK[1] if closes else "") + words
                yield {**piece, "text": text}
                if text:
                    written.append(self._held(text.encode("utf-8")))
                if piece.get("done") or (stopping is not None and stopping(written, None)):
                    return
        finally:
            try:
                line.shutdown(socket.SHUT_RDWR)   # closing alone leaves it open while the reader holds it, and Ollama writing
            except OSError:
                log.debug("ollama: the connection had ended already")
            connection.close()

    def _learn(self, asked: Dict[str, Any], tokens: int) -> None:
        """How many bytes a token holds, from the prompt just counted (dense text holds half of what prose does). A
        prompt that still turns out too long is refused at once, with its count, and shortened."""
        self._bytes_a_token = max(1.0, len((str(asked.get("system") or "") + asked["prompt"]).encode("utf-8")) / tokens)

    def _refused(self, asked: Dict[str, Any], error: str) -> str:
        """Ollama's words for a prompt too long in llama.cpp's, which ELI's retry knows; the count they give is learnt, so
        the retry shortens the prompt by enough."""
        if "context" not in error.lower() or "exceed" not in error.lower():
            return error
        counted = re.search(r"(\d+) tokens", error)
        if counted:
            self._learn(asked, int(counted.group(1)))
        return f"Requested tokens exceed context window: {error}"


def chosen() -> str:
    """The name of the Ollama model the user chose, when Ollama is there to run it. ELI does not switch Ollama on."""
    name = client.chosen_model()
    if not name:
        raise RuntimeError("No Ollama model is chosen: open Ollama's set-up and choose or download one.")
    if not client.is_running():
        raise ConnectionError(f"{server.no_answer()} Switch it on in the toolbar, or choose one of ELI's own models.")
    return name


def load(name: str) -> OllamaModel:
    from eli.core.runtime_settings import load_runtime_settings
    saved = load_runtime_settings() or {}
    return OllamaModel(name, int(saved.get("n_ctx") or 0) if saved.get("n_ctx_model") == name else 0)
