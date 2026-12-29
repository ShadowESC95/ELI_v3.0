"""A speech program of the user's own: any voice or speech recognition model it runs speaks for ELI or hears for it. ELI asks it
through the calls such programs share, OpenAI's /v1/audio/speech and /v1/audio/transcriptions (Speaches, Kokoro-FastAPI,
Chatterbox's server, LocalAI, whisper.cpp's). Optional: ELI has its own voices and Whisper, and asks nothing here until the user
saves an address in `speech_server` (several, with a space between). The Net toggle decides as for everything else: while it is
off, only a program on this computer or this network is asked."""
from __future__ import annotations

import io
import json
import logging
import re
import threading
import urllib.request
import uuid
from urllib.parse import urlsplit
from typing import Any, Dict, List, Optional

log = logging.getLogger("eli.speech_server")

PREFIX = "own:"                  # of a voice or a speech model of this program: own:<voice>@<model>, own:<model>
SETTING = "speech_server"
_LOOK_SECONDS = 3.0              # to list what it has: it answers at once or is not there
_WORK_SECONDS = 300.0            # to speak or hear one passage, on whatever it runs on
_WINDOW_WAITS = 0.4              # a window that lists the voices; what comes later is in the next list
_A_VOICE_OF_EVERY_ONE = "alloy"  # OpenAI's first, which a program that lists none knows by name

_KNOWN: Dict[str, Dict[str, str]] = {"voices": {}, "hears": {}}   # {what is chosen: the address that has it}
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # what is on this network is asked itself, not through a proxy
_LOOKED: List[str] = []           # the addresses the last look asked
_FAILED = ""


def addresses() -> List[str]:
    from eli.core import config
    said = re.split(r"[\s,;]+", str(config.get(SETTING) or "").strip())
    return [re.sub(r"/v1$", "", (a if "://" in a else f"http://{a}").rstrip("/")) for a in said if a]


def last_error() -> str:
    return _FAILED


def _ask(url: str, body: Optional[bytes] = None, kind: str = "application/json", seconds: float = _LOOK_SECONDS) -> bytes:
    from eli.core import netguard
    request = urllib.request.Request(url, data=body, headers={"Content-Type": kind} if body is not None else {})
    host = urlsplit(url).hostname or ""
    near = netguard._is_local_host(host) or netguard.register_local_service(host)
    # one outside is refused here while Net is off: through a proxy on this computer the socket guard would see only the proxy
    with (_DIRECT.open if near else netguard.guarded_urlopen)(request, timeout=seconds) as reply:
        return reply.read()


def _listed(address: str, path: str, under: str) -> List[Dict[str, Any]]:
    """What a list of the program holds, each as {"id", ...}; none when it has no such list."""
    try:
        held = json.loads(_ask(address + path))
    except (OSError, ValueError, RuntimeError):
        return []
    held = held.get(under) if isinstance(held, dict) else held
    named = [{"id": item} if isinstance(item, str) else item for item in held or [] if isinstance(item, (str, dict))]
    return [{**item, "id": str(item.get("id") or item.get("name") or item.get("voice_id"))} for item in named
            if item.get("id") or item.get("name") or item.get("voice_id")]


def _look_at(address: str) -> Dict[str, List[str]]:
    models = _listed(address, "/v1/models", "data")
    try:
        does = set((json.loads(_ask(address + "/openapi.json")).get("paths") or {}))
    except (OSError, ValueError, AttributeError, RuntimeError):
        does = set()              # it does not say what it can do
    of = lambda job, path: [m["id"] for m in models if (job in str(m["task"]) if m.get("task") else not does or path in does)]
    speak, hear = of("speech", "/v1/audio/speech"), of("recognition", "/v1/audio/transcriptions")
    voices = [f"{v['id']}@{m['id']}" for m in _listed(address, "/v1/audio/models", "models") for v in _voices_of(m)]
    if not voices and (speak or not models):
        names = _listed(address, "/v1/audio/voices", "voices") or _listed(address, "/voices", "voices")
        model = speak[0] if speak else ""
        voices = [f"{n['id']}@{n.get('model') or model}" for n in names] or [f"{_A_VOICE_OF_EVERY_ONE}@{m}" for m in speak]
    return {"voices": voices, "hears": hear}


def _voices_of(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    held = [{"id": v} if isinstance(v, str) else v for v in model.get("voices") or []]
    return [{"id": str(v.get("id") or v.get("name"))} for v in held if v.get("id") or v.get("name")]


def look() -> Dict[str, List[str]]:
    """Ask every address saved what it has: {"voices": [...], "hears": [...]}, as they are chosen in the settings."""
    global _FAILED
    found: Dict[str, Dict[str, str]] = {"voices": {}, "hears": {}}
    _FAILED = ""
    for address in addresses():
        try:
            _ask(address + "/v1/models")
        except (OSError, ValueError, RuntimeError) as failure:
            if not hasattr(failure, "code"):       # an error page is an answer: it is there
                _FAILED = f"{address} does not answer ({getattr(failure, 'reason', failure)})"
                log.warning("[SPEECH_SERVER] %s", _FAILED)
                continue
        for what, names in _look_at(address).items():
            for name in names:
                found[what].setdefault(PREFIX + name.rstrip("@"), address)
    _LOOKED[:] = addresses()
    _KNOWN.update(found)
    return {what: list(names) for what, names in found.items()}


def _known(what: str) -> Dict[str, str]:
    """What the last look found; one for new addresses is taken aside, so a window that lists the voices waits for no computer
    that is off."""
    here = addresses()
    if here != _LOOKED:
        _LOOKED[:] = here
        for found in _KNOWN.values():
            found.clear()
        looking = threading.Thread(target=look, name="speech-server-look", daemon=True)
        looking.start()
        looking.join(_WINDOW_WAITS)
    return _KNOWN[what]


def voices() -> List[str]:
    return list(_known("voices"))


def hearing_models() -> List[str]:
    return list(_known("hears"))


def label(chosen: str) -> str:
    name, _, model = str(chosen)[len(PREFIX):].partition("@")
    return f"Your speech server: {name}" + (f" ({model})" if model else "")


def _at(what: str, chosen: str) -> str:
    here = addresses()
    return _known(what).get(chosen) or (here[0] if here else "")


def speak(text: str, voice: str, speed: float = 1.0) -> Optional[bytes]:
    """`text` in one of its voices, as WAV; None when it could not be had (last_error says why)."""
    global _FAILED
    name, _, model = str(voice)[len(PREFIX):].partition("@")
    address = _at("voices", voice)
    if not address:
        _FAILED = "no speech server is set up"
        return None
    asked = {"model": model or "tts-1", "input": text, "voice": name, "response_format": "wav", "speed": round(speed, 2), "stream": False}
    try:
        wav = _as_wav(_ask(address + "/v1/audio/speech", json.dumps(asked).encode(), seconds=_WORK_SECONDS))
    except (OSError, ValueError, RuntimeError) as failure:
        _FAILED = f"{address} did not speak it ({getattr(failure, 'reason', '') or failure})"
        return None
    _FAILED = ""
    return wav


def _as_wav(sound: bytes) -> bytes:
    """What it sent as a PCM WAV: one written as it was spoken says no length, and some send MP3 whatever was asked."""
    from eli.perception.audio_samples import pcm_wav_mono
    from eli.perception.tts_kokoro import to_wav
    try:
        samples, rate = pcm_wav_mono(sound)
    except Exception:   # noqa: BLE001 - not a PCM WAV
        import soundfile
        samples, rate = soundfile.read(io.BytesIO(sound), dtype="float32", always_2d=True)
        samples = samples.mean(axis=1)
    if not len(samples):
        raise ValueError("it sent no sound")
    return to_wav(samples, rate)


def hear(samples: Any, rate: int, model: str, language: str = "", words: str = "") -> Optional[str]:
    """What is said in `samples`, by one of its speech recognition models; `words` are names it may hear. None when it could not
    be had (last_error says why)."""
    global _FAILED
    from eli.perception.tts_kokoro import to_wav
    address = _at("hears", model)
    if not address:
        _FAILED = "no speech server is set up"
        return None
    edge = uuid.uuid4().hex
    fields = {"model": str(model)[len(PREFIX):], "response_format": "json", "language": language, "prompt": words}
    parts = [f'--{edge}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items() if v]
    parts += [f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="said.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode(),
              to_wav(samples, rate), f"\r\n--{edge}--\r\n".encode()]
    try:
        heard = json.loads(_ask(address + "/v1/audio/transcriptions", b"".join(parts), f"multipart/form-data; boundary={edge}", _WORK_SECONDS))
        text = str(heard["text"]).strip()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as failure:
        _FAILED = f"{address} did not hear it ({getattr(failure, 'reason', '') or failure})"
        return None
    _FAILED = ""
    return text


__all__ = ["PREFIX", "SETTING", "addresses", "hear", "hearing_models", "label", "last_error", "look", "speak", "voices"]
