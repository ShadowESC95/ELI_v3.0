"""Whether the loaded model can be left to choose an action.

Every model is made to pick one of the actions for any message the rules did not recognise. A large
one picks well. On smaller and other models "tell me about the sea" came back as the weather, an image
to analyse and a PDF, and "fire up the calculator" as closing an app. No list of families says which
is which, and a new one comes out every week, so each model is asked: a short quiz the first time it
loads, kept per model file. One that fails still has every rule and all of chat; it just does not
choose actions, and what a person types is talked about rather than carried out on its guess.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

# Talk, whatever words it holds. Not one of them asks for an action.
_TALK = ("tell me one interesting thing about rivers",
         "what do you think makes a good story?",
         "i had a long day at work",
         "how do bridges stay up?",
         "my sister moved to a new town last week")
# Each asks for one thing, in plain words, and only these answers are that thing.
_COMMANDS = (("open the calculator", ("OPEN_APP",)),
             ("set a timer for five minutes", ("SET_TIMER", "SET_ALARM", "START_TIMER")),
             ("stop the music", ("STOP_MEDIA", "PAUSE_MEDIA")),
             ("turn the volume up", ("VOLUME", "VOLUME_UP", "SET_VOLUME")),
             ("what's the weather like", ("GET_WEATHER",)),
             ("search the web for river maps", ("WEB_SEARCH", "SEARCH_WEB")))
# All the talk stays talk, and most commands are read: one wrong action is one the person did not ask for.
_COMMANDS_NEEDED = len(_COMMANDS) - 1

_lock = threading.Lock()
_measuring: set = set()
# Answers so far, per model key, of a quiz a turn or a pause cut short: it goes on from where it stopped.
_partial: Dict[str, Dict[str, str]] = {}
# Verdicts for a loaded model whose file cannot be named (moved or deleted after it loaded): kept
# for as long as that model stays loaded, never written down.
_unsaved: Dict[str, Any] = {}


def _record_path() -> Path:
    from eli.core.paths import data_dir
    return Path(data_dir()) / "runtime" / "action_trust.json"


def _records() -> Dict[str, Any]:
    try:
        return json.loads(_record_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("action trust record unreadable: the model will be asked again", exc_info=True)
        return {}


_UNSAVED_PREFIX = "loaded-model-without-a-file:"


def _model_key() -> Optional[str]:
    """The loaded model's own key (its file's name and size): the model that answers is the one
    measured, whatever the settings or the environment name. Keyed by the configured path, a path
    that was missing gave no key all session, so the loaded model was never asked and never chose.
    A loaded model whose file cannot be read is keyed for this load alone (_unsaved). None when no
    model is loaded."""
    from eli.cognition import gguf_inference
    from eli.core.gguf_sizes import _model_key as key
    path = gguf_inference.loaded_model_path()
    if path is None:
        if not gguf_inference.is_loaded():
            return None
        path = gguf_inference.get_model_path()
    named = key(path) if path else None
    if named:
        return named
    llm = getattr(gguf_inference, "_llm", None)
    return f"{_UNSAVED_PREFIX}{id(llm)}" if llm is not None else None


def _verdict_for(key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not key:
        return None
    if key.startswith(_UNSAVED_PREFIX):
        return _unsaved.get(key)
    return _records().get(key)


class _NotAnswered(RuntimeError):
    """The model went, the call failed, or it was not asked now (a person's turn, ELI closing): says
    nothing about how it chooses, so nothing is kept."""


def _asking_the_loaded_model(key: Optional[str]):
    from eli.cognition import gguf_inference
    from eli.cognition.llm_intent import DEFERRED, parse_with_llm

    def choose(text: str) -> Dict[str, Any]:
        answer = parse_with_llm(text)
        meta = answer.get("meta") or {}
        if meta.get("matched_by") in ("llm_intent.failed", DEFERRED):
            raise _NotAnswered(str(meta.get("why") or f"no answer to {text!r}"))
        if gguf_inference.is_shutting_down():
            raise _NotAnswered("ELI is shutting down")
        if not gguf_inference.is_loaded() or _model_key() != key:
            raise _NotAnswered("the model was changed")
        return answer

    return choose


_QUESTIONS = len(_TALK) + len(_COMMANDS)


def measure(choose=None) -> Dict[str, Any]:
    """Ask the loaded model. `choose(text)` is what it answers with: the resolver, which is what the
    answer will be used by. Kept against the model file. A quiz cut short keeps the answers it had
    (_partial), and the next measure of the same model asks only the questions left."""
    key = _model_key()
    if choose is None:
        choose = _asking_the_loaded_model(key)
    with _lock:
        picked = dict(_partial.get(key) or {}) if key else {}

    def ask(text: str) -> str:
        if text not in picked:
            picked[text] = str((choose(text) or {}).get("action") or "CHAT").upper()
            if key:
                with _lock:
                    _partial[key] = dict(picked)
        return picked[text]

    talk_right = sum(ask(text) == "CHAT" for text in _TALK)
    commands_right = sum(ask(text) in answers for text, answers in _COMMANDS)
    with _lock:
        _partial.pop(key, None)
    verdict = {"trusted": talk_right == len(_TALK) and commands_right >= _COMMANDS_NEEDED,
               "talk": f"{talk_right}/{len(_TALK)}", "commands": f"{commands_right}/{len(_COMMANDS)}",
               "at": time.time(), "picked": picked}
    if key and key.startswith(_UNSAVED_PREFIX):
        with _lock:
            _unsaved.clear()                 # one loaded model at a time: an earlier one's is gone
            _unsaved[key] = verdict
    elif key:
        with _lock:
            kept = _records()
            kept[key] = verdict
            _record_path().parent.mkdir(parents=True, exist_ok=True)
            _record_path().write_text(json.dumps(kept, indent=1), encoding="utf-8")
    log.info("action trust: %s: talk %s, commands %s: %s", key, verdict["talk"], verdict["commands"],
             "chooses actions" if verdict["trusted"] else "rules and chat only")
    return verdict


def _measure_when_idle(key: str) -> None:
    """The quiz, on ELI's idle worker (inference_broker.when_idle): ELI's own background work, run once
    the owner has paused, and given way to any turn. It ran as a job started by a turn, so it waited out
    every turn of a conversation (502 s) and was then cut off by the close; each turn after that started
    it again from the first question. Cut short, it is queued again once, for the owner's next pause,
    and goes on from the question it stopped at; when ELI closes, or the model was changed, it stops."""
    from eli.cognition import gguf_inference
    if _model_key() != key:
        with _lock:
            _measuring.discard(key)     # another model now: may_choose_actions asks that one
        return
    try:
        measure()
    except _NotAnswered as stopped:
        with _lock:
            left = _QUESTIONS - len(_partial.get(key) or {})
        if gguf_inference.is_shutting_down() or str(stopped) == "the model was changed" or not gguf_inference.is_loaded():
            log.info("action trust: %s, %d of %d questions left unasked; they are asked when this model is "
                     "next loaded", stopped, left, _QUESTIONS)
            with _lock:
                _measuring.discard(key)
            return
        log.info("action trust: %s; the %d questions left are asked at the owner's next pause", stopped, left)
        from eli.cognition import inference_broker
        inference_broker.when_idle(lambda: _measure_when_idle(key))
        return
    except Exception:
        log.warning("action trust: the model could not be asked; it does not choose actions until the next start",
                    exc_info=True)
        return      # left in _measuring, so a model that fails this is not asked again on every turn
    with _lock:
        _measuring.discard(key)


def may_choose_actions() -> bool:
    """Whether the loaded model has shown it can choose. Until it has, the rules and chat carry the
    turn. ELI_MODEL_CHOOSES_ACTIONS=1 or 0 decides it by hand."""
    forced = os.environ.get("ELI_MODEL_CHOOSES_ACTIONS", "").strip()
    if forced:
        return forced not in ("0", "false", "off", "no")
    from eli.cognition.gguf_inference import is_loaded
    if not is_loaded():
        return True     # nothing to ask, and nothing that could choose
    key = _model_key()
    verdict = _verdict_for(key)
    if verdict is not None:
        return bool(verdict.get("trusted"))
    with _lock:
        start = bool(key) and key not in _measuring
        if start:
            _measuring.add(key)
    if start:
        from eli.cognition import inference_broker
        inference_broker.when_idle(lambda: _measure_when_idle(key))
    return False
