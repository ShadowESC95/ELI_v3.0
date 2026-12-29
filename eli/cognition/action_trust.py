"""Whether the loaded model can be left to choose an action.

Every model is made to pick one of the actions for any message the rules did not recognise. A large
one picks well. On smaller and other models "tell me about the sea" came back as the weather, an image
to analyse and a PDF, and "fire up the calculator" as closing an app. No list of families says which
is which, and a new one comes out every week, so each model is asked: a short quiz the first time it
loads, kept per model file. One that fails still has every rule and all of chat; it just does not
choose actions, and what a person types is talked about rather than carried out on its guess.

Some models choose badly at once and well after saying in a few words what is meant (one of 20 billion weights, made to
think before it answers, called nearly every request talk). A model that misses some is asked again that way, and reads so
from then on where it does clearly better: the few words more are only waited for where they pay.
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

_TALK = ("tell me one interesting thing about rivers",
         "what do you think makes a good story?",
         "i had a long day at work",
         "how do bridges stay up?",
         "my sister moved to a new town last week")
_COMMANDS = (("open the calculator", ("OPEN_APP",)),
             ("set a timer for five minutes", ("SET_TIMER", "SET_ALARM", "START_TIMER")),
             ("stop the music", ("STOP_MEDIA", "PAUSE_MEDIA")),
             ("turn the volume up", ("VOLUME", "VOLUME_UP", "SET_VOLUME")),
             ("what's the weather like", ("GET_WEATHER",)),
             ("search the web for river maps", ("WEB_SEARCH", "SEARCH_WEB")))
_COMMANDS_NEEDED = len(_COMMANDS) - 1
_IN_OTHER_WORDS = (("get the calculator up for me", ("OPEN_APP",)),   # what no rule reads is what a model is asked
                   ("give me a nudge in five minutes", ("SET_TIMER", "SET_ALARM", "START_TIMER")),
                   ("enough of this music", ("STOP_MEDIA", "PAUSE_MEDIA", "MEDIA_CONTROL")),
                   ("the sound needs to be louder", ("VOLUME", "VOLUME_UP", "SET_VOLUME")),
                   ("is rain on the way", ("GET_WEATHER",)),
                   ("see what the internet has on river maps", ("WEB_SEARCH", "SEARCH_WEB")))

_lock = threading.Lock()
_measuring: set = set()
_partial: Dict[str, Dict[bool, Dict[str, str]]] = {}   # {model: {meaning first or not: {question: the action chosen}}}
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

    def choose(text: str, meaning_first: bool) -> Dict[str, Any]:
        answer = parse_with_llm(text, meaning_first=meaning_first)
        meta = answer.get("meta") or {}
        if meta.get("matched_by") in ("llm_intent.failed", DEFERRED):
            raise _NotAnswered(str(meta.get("why") or f"no answer to {text!r}"))
        if gguf_inference.is_shutting_down():
            raise _NotAnswered("ELI is shutting down")
        if not gguf_inference.is_loaded() or _model_key() != key:
            raise _NotAnswered("the model was changed")
        return answer

    return choose


_QUESTIONS = len(_TALK) + len(_COMMANDS) + len(_IN_OTHER_WORDS)


def measure(choose=None) -> Dict[str, Any]:
    """Ask the loaded model. `choose(text, meaning_first)` is what it answers with: the resolver, which is what the
    answer will be used by. Kept against the model file. A quiz cut short keeps the answers it had
    (_partial), and the next measure of the same model asks only the questions left."""
    key = _model_key()
    if choose is None:
        choose = _asking_the_loaded_model(key)
    from eli.cognition.epistemics import compare
    with _lock:
        picked = {way: dict(answers) for way, answers in _partial.get(key, {}).items()} if key else {}

    def right(questions, meaning_first: bool) -> int:
        answers = picked.setdefault(meaning_first, {})
        for text, _ in questions:
            if text not in answers:
                answers[text] = str((choose(text, meaning_first) or {}).get("action") or "CHAT").upper()
                if key:
                    with _lock:
                        _partial[key] = {way: dict(given) for way, given in picked.items()}
        return sum(answers[text] in wanted for text, wanted in questions)

    def asked(meaning_first: bool) -> Dict[str, Any]:
        talk = right([(text, ("CHAT",)) for text in _TALK], meaning_first)
        commands, others = right(_COMMANDS, meaning_first), right(_IN_OTHER_WORDS, meaning_first)
        return {"trusted": talk == len(_TALK) and commands >= _COMMANDS_NEEDED, "meaning_first": meaning_first,
                "talk": f"{talk}/{len(_TALK)}", "commands": f"{commands}/{len(_COMMANDS)}",
                "in other words": f"{others}/{len(_IN_OTHER_WORDS)}", "right": talk + commands + others}

    verdict = asked(False)
    if verdict["right"] < _QUESTIONS:
        thought = asked(True)
        if thought["trusted"] and (not verdict["trusted"] or compare((verdict["right"], _QUESTIONS), (thought["right"], _QUESTIONS)) is True):
            verdict = thought
    with _lock:
        _partial.pop(key, None)
    verdict.update(at=time.time(), picked=picked[verdict["meaning_first"]])
    if key and key.startswith(_UNSAVED_PREFIX):
        with _lock:
            _unsaved.clear()
            _unsaved[key] = verdict
    elif key:
        with _lock:
            kept = _records()
            kept[key] = verdict
            _record_path().parent.mkdir(parents=True, exist_ok=True)
            _record_path().write_text(json.dumps(kept, indent=1), encoding="utf-8")
    log.info("action trust: %s: talk %s, commands %s, in other words %s: %s", key, verdict["talk"], verdict["commands"],
             verdict["in other words"], "rules and chat only" if not verdict["trusted"] else
             "chooses actions" + (" after saying what is meant" if verdict["meaning_first"] else ""))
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
            _measuring.discard(key)
        return
    try:
        measure()
    except _NotAnswered as stopped:
        with _lock:
            left = _QUESTIONS - len(list((_partial.get(key) or {False: {}}).values())[-1])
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
        return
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
        return True
    key = _model_key()
    verdict = _verdict_for(key)
    if verdict is not None and "meaning_first" in verdict:
        return bool(verdict.get("trusted"))
    with _lock:
        start = bool(key) and key not in _measuring
        if start:
            _measuring.add(key)
    if start:
        from eli.cognition import inference_broker
        inference_broker.when_idle(lambda: _measure_when_idle(key))
    return bool(verdict and verdict.get("trusted"))   # one asked before the second way was known goes by what it had


def says_the_meaning_first() -> bool:
    """Whether the loaded model reads a request better when it first says what is meant (measure)."""
    return bool((_verdict_for(_model_key()) or {}).get("meaning_first"))
