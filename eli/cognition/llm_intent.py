#!/usr/bin/env python3
"""Model-grounded intent resolver (local GGUF, model-agnostic).

The fallback for a request the deterministic router did not match. It is grounded in ELI's real
action catalogue (``SUPPORTED_ACTIONS``), so the model can only resolve to actions that exist, and
it answers CHAT for genuine conversation.
"""
import hashlib
import json
import re
from functools import lru_cache
import threading
from typing import Any, Dict, List, Optional

from . import gguf_inference
from eli.execution.effectors.registry import Declared as _Declared, facets_of

from eli.utils.log import get_logger
log = get_logger(__name__)

_cache: Dict[str, Any] = {}
_cache_lock = threading.Lock()
_CACHE_MAX = 256

_INTERNAL_ACTIONS = _Declared("offered", False, extra=("ANSWER", "DIRECT_RESPONSE", "TEMPLATE", "SEQUENCE_STEP"))


_EXPLICIT_ONLY_ACTIONS = _Declared("explicit")


_ASKED_FOR_ACTIONS = _Declared("offered", "asked")


def _catalogue(own_step: bool = False) -> List[str]:
    """The live action catalogue without the internal, confirm-only and explicit-only actions, and without the second
    names of one it has (LAUNCH_APP): those are not described. `own_step`: what a
    step of ELI's own work can be, commands included (the authority gate decides on those). Imported late to keep
    out of an import cycle."""
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        from eli.tools.registry.capabilities_doc import _C
        acts = [a for a in SUPPORTED_ACTIONS
                if a in _C and a not in _INTERNAL_ACTIONS and not (own_step and a in _ASKED_FOR_ACTIONS)
                and (a not in _EXPLICIT_ONLY_ACTIONS or (own_step and a == "SHELL_EXEC"))]
        seen, out = set(), []
        for a in acts:
            if a not in seen:
                seen.add(a); out.append(a)
        return out
    except Exception:
        return []


_NOTHING_FITS = "NO_ACTION_CAN"

# Grammar-constrained decoding: only a well-formed object with a catalogue action; free text where unsupported.
_GRAMMAR_CACHE: Dict[str, Any] = {}
_ONE_VALUE = {"type": ["string", "number", "boolean", "null"]}
_PLACES = ("path", "file", "folder", "to", "source", "paths")   # the arguments that are a file or folder


def _action_grammar(catalogue: List[str], own_step: bool = False, meaning_first: bool = False):
    """A GBNF grammar admitting only {"action": <one of catalogue>, "args": {...},
    "confidence": <number>}, with the arguments that action takes and no others, each one value unless it holds many, and
    in a step of ELI's own work those it needs (a person is asked for what they left out). CHAT ends the answer: nothing is
    read after it. `meaning_first`: the answer begins with what the message means. Cached per catalogue signature; None if
    unavailable."""
    if not catalogue:
        return None
    names = sorted(set(catalogue) - {"CHAT"} | ({_NOTHING_FITS} if own_step else set()))
    said = {a: facets_of(a) for a in names}
    takes = {a: None if f.get("takes") is None else (tuple(f["takes"]), tuple(f.get("needs") or ()) if own_step else (), tuple(f.get("many") or ()))
             for a, f in said.items()}
    key = hashlib.sha1(json.dumps([own_step, meaning_first, takes]).encode()).hexdigest()
    if key in _GRAMMAR_CACHE:
        return _GRAMMAR_CACHE[key]
    grammar = None
    try:
        from llama_cpp import LlamaGrammar
        alike: Dict[Any, List[str]] = {}
        for a, given in takes.items():
            alike.setdefault(given, []).append(a)
        calls, rules = [], ""
        for n, (given, these) in enumerate(alike.items()):
            args = "object" if given is None else f"args{n}x" if given[0] else '"{" ws "}"'
            calls.append("( " + " | ".join('"\\"%s\\""' % a for a in these) + f' ) ws "," ws "\\"args\\":" ws {args}')
            if given and given[0]:
                keys, needed = [*given[1], *(k for k in given[0] if k not in given[1])], len(given[1])
                for i in range(-1, len(keys)):
                    then = range(i + 1, i + 2) if i + 1 < needed else range(i + 1, len(keys))
                    comma = '"," ws ' if i >= 0 else ""
                    one_of = " | ".join(f'{comma}"\\"{keys[j]}\\":" ws {"value" if keys[j] in given[2] else "one"} ws args{n}x{j}' for j in then)
                    follows = f"( {one_of} )" + ("" if i + 1 < needed else "?") if one_of else '""'
                    rules += (f'args{n}x ::= "{{" ws {follows} "}}"\n' if i < 0 else f"args{n}x{i} ::= {follows}\n")
        gbnf = (
            'root    ::= "{" ws ' + ('"\\"means\\":" ws string ws "," ws ' if meaning_first else "")
            + '"\\"action\\":" ws ' + ("" if own_step else '( "\\"CHAT\\"" | ') + 'call ws "," ws "\\"confidence\\":" ws sure '
            + ("" if own_step else ") ") + 'ws "}"\n'
            'call    ::= ' + " | ".join(calls) + '\n' + rules +
            'object  ::= "{" ws ( string ":" ws value ("," ws string ":" ws value)* )? "}"\n'
            'value   ::= object | array | one\n'
            'one     ::= string | number | "true" | "false" | "null"\n'
            'array   ::= "[" ws ( value ("," ws value)* )? "]"\n'
            'string  ::= "\\"" ([^"\\\\] | "\\\\" ["\\\\/bfnrt])* "\\""\n'
            'number  ::= "-"? [0-9]+ ("." [0-9]+)?\n'
            'sure    ::= "0" ("." [0-9] [0-9]?)? | "1" (".0")?\n'
            'ws      ::= " "?\n'   # with no end to it, a small model wrote blanks until its room ran out
        )
        grammar = LlamaGrammar.from_string(gbnf, verbose=False)
        means = {"means": {"type": "string"}} if meaning_first else {}
        grammar.json_schema = {"anyOf": [gguf_inference.json_object(
            **means, action={"enum": these}, confidence=gguf_inference.SHARE,
            args={"type": "object"} if given is None else gguf_inference.json_object(given[1], **{k: {} if k in given[2] else _ONE_VALUE for k in given[0]}))
            for given, these in alike.items()] + ([] if own_step else [gguf_inference.json_object(**means, action={"enum": ["CHAT"]})])}
    except Exception:
        log.debug("llm_intent: grammar unavailable — using free-text JSON", exc_info=True)
        grammar = None
    _GRAMMAR_CACHE[key] = grammar
    return grammar


def _catalogue_prompt_lines(catalogue: List[str], with_args: bool = False) -> str:
    """"NAME: description" for each action, from the map the capabilities doc is written from: with bare names the
    model could not tell near neighbours apart (ANALYZE_PDF and SUMMARIZE_FILE, FIX_FILE and CODE_SOLVE).
    `with_args`: what each takes too."""
    from eli.tools.registry.capabilities_doc import _C
    lines = []
    for a in catalogue:
        desc = _C.get(a, (None, None, None))[1]
        line = f"{a}: {desc}" if desc else a
        if with_args and facets_of(a).get("takes"):
            line += " (" + "; ".join(f"{k}: {said}" for k, said in facets_of(a)["takes"].items()) + ")"
        lines.append(line)
    return "\n".join(lines)


_EXAMPLES = (   # what is said, what it means, the action, its arguments, how sure
    ("what day is it", "today's date", "DATE", {}, 0.95),
    ("set the volume to 40 percent", "set the sound level", "VOLUME", {"level": 40}, 0.95),
    ("how loud is it now", "the sound level now", "VOLUME", {"direction": "get"}, 0.9),
    ("open the communication hub", "open the communication hub", "OPEN_COMMUNICATION_HUB", {}, 0.9),
    ("solve /home/u/x.py", "fix the fault in that file", "FIX_FILE", {"path": "/home/u/x.py"}, 0.9),
    ("what is in the note you just wrote", "read their notes", "LIST_NOTES", {}, 0.8),
    ("i am so happy to be alive", "they share a feeling", "CHAT", {}, 0.95),
    ("good morning", "a greeting", "CHAT", {}, 0.95),
    ("hey eli", "a greeting", "CHAT", {}, 0.95),
    ("do you remember what we talked about last week", "recall an earlier conversation", "MEMORY_RECALL",
     {"query": "last week conversation topics"}, 0.9),
)


def _examples(meaning_first: bool) -> str:
    return "".join(json.dumps({"q": said, **({"means": means} if meaning_first else {}), "action": action, "args": args, "confidence": sure},
                              separators=(",", ":")) + "\n" for said, means, action, args, sure in _EXAMPLES)


_ARG_ALIASES: Dict[str, tuple] = {
    "name":    ("app_name", "application", "app", "program", "target", "title"),
    "path":    ("file_path", "filepath", "file", "directory", "folder", "dir", "location"),
    "query":   ("search_query", "search", "q", "topic", "question"),
    "message": ("text", "content", "body"),
    "level":   ("value", "amount", "percent", "percentage", "volume"),
    "url":     ("link", "address", "website", "site"),
    "command": ("cmd",),
    "device":  ("device_name",),
}


def normalize_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """Fill in canonical arg names alongside whatever the model called them."""
    if not isinstance(args, dict) or not args:
        return args if isinstance(args, dict) else {}
    out = dict(args)
    for canonical, aliases in _ARG_ALIASES.items():
        if str(out.get(canonical) or "").strip():
            continue
        for alias in aliases:
            val = out.get(alias)
            if val is not None and str(val).strip():
                out[canonical] = val
                break
    if str(out.get("name") or "").strip() and not str(out.get("target") or "").strip():
        out["target"] = out["name"]
    return out


@lru_cache(maxsize=1)
def _catalogue_words() -> frozenset:
    """Every word in what ELI can do: the action names, what each does, how it is asked for."""
    from eli.execution.route_contracts import _GRAMMAR
    from eli.tools.registry.capabilities_doc import _C, action_words
    words = set()
    for name in _C:
        words.update(re.findall(r"[a-z]{3,}", action_words(name)))
    return frozenset(words - _GRAMMAR - _SAID_OF_ANYTHING)


_SAID_OF_ANYTHING = frozenset("good well nice great fine one two get got see thing things way back right".split())


def shares_with_catalogue(text: str) -> bool:
    """Whether the message has a word in common with anything ELI can do."""
    known = _catalogue_words()
    return any(w in known or (w.endswith("s") and w[:-1] in known) for w in re.findall(r"[a-z]{3,}", str(text or "").lower()))


_SOCIAL_OPENER = re.compile(
    r"^\s*(?:good\s+)?(?:morning|afternoon|evening|night|hi|hey|hello|hiya|yo|howdy|sup)\b"
    r"|\b(?:(?:are\s+)?you\s+(?:back|there|awake|alive|up|ok|okay|alright|good|well)"
    r"|how\s+(?:are|r)\s+(?:you|ya|u)|how'?s\s+(?:it\s+going|the\s+head|you)"
    r"|what'?s\s+up|how\s+have\s+you\s+been)\b", re.I)
_ACTION_WORD = re.compile(
    r"\b(?:open|close|play|pause|stop|skip|set|search|find|look|show|read|start|turn|remind|"
    r"timer|alarm|volume|news|weather|file|folder|app|launch|send|create|write|make|delete|"
    r"install|run|check|fetch|download|summari[sz]e|translate|convert)\b", re.I)


def is_social_checkin(text: str) -> bool:
    """A greeting or a how-are-you with nothing to act on, which does not need the resolver's long catalogue prompt."""
    t = " ".join(str(text or "").split())
    return (len(t.split()) <= 12 and bool(_SOCIAL_OPENER.search(t))
            and not _ACTION_WORD.search(t))


def is_plain_statement(text: str) -> bool:
    """Conversation by its words, not a command: no question, and no sentence that starts with a command's verb or is framed
    as a request; a short one also shares no word with anything ELI can do ("fire up spotify"). For what follows a reply (a
    lookup, a command run): the words miss a request put another way ("poke me in ten minutes"), so what a message asks is
    never decided by this."""
    from eli.runtime.command_splitter import without_correction_lead
    t = " ".join(without_correction_lead(str(text or "")).split())
    if not t or "?" in t:
        return False
    if any(tag in t for tag in ("[Image:", "[File:", "[PDF:")):
        return False
    from eli.runtime.command_splitter import is_request, sentences, starts_with_command
    if re.search(r"\bplease\b", t, re.I) or any(
            is_request(part) or starts_with_command(part, after_lead=True) for part in sentences(t)):
        return False
    return len(t.split()) >= 6 or not shares_with_catalogue(t)


def _answer_room(catalogue: List[str], text: str, context: str, own_step: bool = False) -> int:
    """The most tokens one action with its arguments can need: they are taken from what was said and what it is read
    against, and a token is at least one character. A step of ELI's own work may write a file's text: a reply's
    share of the context."""
    from eli.cognition.context_budget import output_reserve_tokens
    from eli.execution.effectors.registry import facet_values
    longest = {"action": max(catalogue, key=len), "args": max(facet_values("takes").values(), key=lambda t: len(json.dumps(t))),
               "confidence": 0.99}
    room = len(json.dumps(longest)) + len(text) + len(context)
    window = gguf_inference.context_window() if own_step else 0
    return max(room, output_reserve_tokens(0, window)) if window else room


def _decide(prompt: str, system: str, grammar: Any, room: int) -> tuple:
    """The JSON object the model answers with, and whether the decoder was held to `grammar` (free text where the
    backend takes none), always the likeliest, so the same words are read the same way: (None, False) when there is no
    object in it, (why, None) when the model was not asked or was stopped."""
    response = None
    if grammar is not None:
        try:
            response = gguf_inference.chat_completion(prompt, system=system, max_tokens=room, temperature=0.0, grammar=grammar)
        except TypeError:
            log.debug("llm_intent: the backend takes no grammar")
        except Exception as exc:
            if _was_stopped(exc):
                return _held_back() or "the model was stopped", None
            log.debug("llm_intent: grammar decode failed — falling back", exc_info=True)
    held = response is not None
    if not held:
        response = gguf_inference.chat_completion(prompt, system=system, max_tokens=room, temperature=0.0)
    if not response and _held_back():
        return _held_back(), None
    found = re.search(r"\{.*\}", re.sub(r"```(?:json)?|```", " ", response or ""), re.DOTALL)
    return (json.loads(found.group(), strict=False) if found else None), held


def next_step(towards: str, so_far: str, without: str = "", only: str = "") -> Dict[str, Any]:
    """The one action that brings `towards`, a thing ELI works towards by itself, further: {"action", "args",
    "confidence", "lessons"} (those shown for it when it was chosen), CHAT, with "why" in the model's words, when
    nothing ELI can do would. `without`: an action that has got it nowhere. First the area is chosen, then the action
    among that area's: every action with its arguments would fill a small context window. `only`: the action that does
    it is known already, and only its arguments are asked for."""
    from eli.tools.registry.capabilities_doc import _C
    areas: Dict[str, List[str]] = {}
    for a in _catalogue(own_step=True):
        if a != without:
            areas.setdefault(_C[a][0], []).append(a)
    nothing = {"action": "CHAT", "args": {}, "confidence": 0.5}
    if _in_background():
        from eli.cognition.inference_broker import background_turn
        why = background_turn()
        if why:
            return _deferred(towards, why)
    asked = f"{so_far}\n\nTHE THING IT WORKS TOWARDS NOW: {towards}\n".lstrip()
    try:
        if only:
            found = _action_among([only], asked, towards, so_far)
            return found or nothing
        for _ in ("first", "second"):
            said, held = _area_among(areas, asked, towards)
            if held is None:
                return _deferred(towards, said)
            names = areas.pop(str((said or {}).get("area")), None)
            nothing["why"] = str((said or {}).get("next") or "")
            if not names:
                return nothing
            found = _action_among(names, asked + f"WHAT HAS TO HAPPEN NEXT: {said.get('next') or towards}\n", towards, so_far)
            if found:
                return found
            asked += f"None of these does it: {', '.join(names)}.\n"
    except Exception as e:
        if _was_stopped(e):
            return _deferred(towards, _held_back() or "the model was stopped")
        log.debug("[LLM_INTENT] next step failed: %s", e)
    return nothing


_FRAME = "You choose the next action in a task ELI works through by itself. "


def _area_among(areas: Dict[str, List[str]], asked: str, towards: str) -> tuple:
    """What has to happen next and the area of what ELI can do that it belongs to (_decide)."""
    system = (_FRAME + "Read what its steps gave so far, say in a few words what has to happen next, and then name the area "
              "of what ELI can do that it belongs to. A thing that takes several actions is begun with the first of them. "
              f"\"{_NOTHING_FITS}\" only when nothing in any area could ever bring it further. Output "
              'ONE JSON object: {"next": "<what has to happen next>", "area": "<an area>", "confidence": <0..1>}.\n\nAREAS:\n'
              + "\n".join(f"{area}: {', '.join(names)}" for area, names in areas.items()))
    labels = [*areas, _NOTHING_FITS]
    return _decide(asked + "JSON:", system, gguf_inference.label_grammar("area", labels, quoting="next"),
                   gguf_inference.label_budget("area", labels) + len(towards))


def _action_among(names: List[str], asked: str, towards: str, so_far: str) -> Dict[str, Any]:
    """The action among `names` that does what has to happen next, with its arguments; {} when none does. It is chosen
    knowing how often each has worked here and what was learned from it."""
    from eli.runtime.action_outcomes import report
    from eli.runtime.lessons import for_choosing
    learned, shown = for_choosing(names)
    fared = report(action=names, limit=None)
    fared = [line for row, line in zip(fared["actions"], fared["lines"]) if row["ok"] < row["n"]]
    known = ("\n\nHOW THESE HAVE WORKED HERE:\n" + "\n".join(fared) if fared else "") + (f"\n\n{learned}" if learned else "")
    system = (_FRAME + "Name the one action that does what has to happen next, its arguments complete and taken from the "
              f"task or from what the steps gave. {_NOTHING_FITS} when none of these does. Output ONE JSON object: "
              '{"action": <NAME>, "args": {...}, "confidence": <0..1>}.\n\nACTIONS:\n'
              + _catalogue_prompt_lines(names, with_args=True) + known)
    said, held = _decide(asked + "JSON:", system, _action_grammar(names, own_step=True), _answer_room(names, towards, so_far, own_step=True))
    if held is None:
        return _deferred(towards, said)
    if (said or {}).get("action") not in names:
        return {}
    args = said.get("args") if isinstance(said.get("args"), dict) else {}
    return {"action": said["action"], "args": args if held else normalize_args(args),
            "confidence": _sure_of(said), "lessons": shown.get(str(said["action"]).upper(), {})}


def parse_with_llm(text: str, context: str = "", like: str = "", *, meaning_first: Optional[bool] = None) -> Dict[str, Any]:
    """Resolve a free-text request to one of ELI's real actions, or CHAT.

    `context` is what ELI's last reply left open (runtime.pending_proposal.describe_open): the
    question it asked, what it offered, what its last result listed. A message is read against
    it, so an answer to ELI's question or a reaction to what ELI said is conversation, and a
    request to go further into something listed is that request, not a guess from the words
    alone. `like` is how this user's requests most like it were to be read (runtime.readings.alike).
    `meaning_first`: the model says in a few words what is meant before it names the action, which some choose far better
    after; as measured for the loaded one unless given (cognition.action_trust).

    Returns ``{"action", "args", "confidence"}``. The action is one in the live catalogue or ``CHAT``: anything
    else, and any failure (no model loaded), is CHAT."""
    text = str(text or "").strip()
    if not text:
        return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5}

    _tag_m = re.search(r"\[(?:Image|File|PDF):\s*(.+?)\]", text)
    _marker_path = _tag_m.group(1).strip() if _tag_m else None
    if not _marker_path:
        from eli.execution.routing.files import attached_path
        _marker_path = attached_path(text)
    if _marker_path:
        return {"action": "SUMMARIZE_FILE", "args": {"path": _marker_path},
                "confidence": 0.9, "meta": {"matched_by": "llm_intent.file_marker"}}

    catalogue = _catalogue()
    if not catalogue:
        return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5}
    if _in_background():
        from eli.cognition.inference_broker import background_turn
        _why = background_turn()
        if _why:
            return _deferred(text, _why)

    if meaning_first is None:
        from eli.cognition.action_trust import says_the_meaning_first
        meaning_first = says_the_meaning_first()
    valid = set(catalogue) | {"CHAT"}
    try:
        system = (
            "You are ELI's intent resolver. Map the user's message to the single "
            "best matching action from the provided list, extracting any obvious "
            "arguments. If the message is conversation, an opinion, a feeling, a "
            "complaint, small talk, a greeting or salutation (e.g. 'morning', "
            "'good morning', 'hey'), or does not clearly map to an action, answer "
            "CHAT. When the conversation so far is given, read the message against it: an "
            "answer to a question ELI asked, or a reaction to what ELI said, is CHAT; a request "
            "to go further into something ELI's last result listed is the action that does "
            "that. Use ONLY action names from the list. Output ONE JSON object: "
            '{' + ('"means": "<what the user wants, in a few words>", ' if meaning_first else "")
            + '"action": <NAME or CHAT>, "args": {...}, "confidence": <0..1>}.'
            + "\n\nACTIONS (choose exactly one, or CHAT):\n"
            + _catalogue_prompt_lines(catalogue)
            + "\n\nEXAMPLES (format only):\n" + _examples(meaning_first)
        )
        _open = str(context or "").strip()
        prompt = (f"CONVERSATION SO FAR (to read the message against, not to answer):\n{_open}\n\n"
                  if _open else "") + (f"HOW THIS USER'S REQUESTS LIKE IT WERE TO BE READ:\n{like}\n\n" if like else ""
                                       ) + f'USER: "{text}"\nJSON:'
        room = _answer_room(catalogue, text, _open) + (len(text) if meaning_first else 0)
        parsed, held = _decide(prompt, system, _action_grammar(catalogue, meaning_first=meaning_first), room)
        if held is None:
            return _deferred(text, parsed)
        if parsed is None:
            return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5}
        action = str(parsed.get("action") or "CHAT").strip().upper()
        if action not in valid:
            action = "CHAT"
        args = parsed.get("args")
        if not isinstance(args, dict):
            args = {}
        if not held or facets_of(action).get("takes") is None:
            args = normalize_args(args)
        args = _places_as_said(action, args, f"{text}\n{_open}")
        conf = _sure_of(parsed)
        if action == "MEMORY_RECALL":
            try:
                from eli.cognition.query_planner import parse_window
                if parse_window(text):
                    action = "CHAT"
            except Exception:
                log.debug("window check failed", exc_info=True)
        if action in ("DATE", "TIME", "GET_DATE", "GET_TIME"):
            try:
                from eli.cognition.query_planner import asks_date_arithmetic
                if asks_date_arithmetic(text):
                    action = "CHAT"
            except Exception:
                log.debug("date check failed", exc_info=True)
        if action == "CHAT":
            args = {"message": text}
        elif action == "MEMORY_RECALL" and not str(args.get("query") or "").strip():
            args["query"] = text
        return {"action": action, "args": args, "confidence": conf,
                "meta": {"matched_by": "llm_intent.resolver"}}
    except Exception as e:
        if _was_stopped(e):
            return _deferred(text, _held_back() or "the model was stopped")
        log.debug(f"[LLM_INTENT] resolve failed: {e}")
        return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5,
                "meta": {"matched_by": "llm_intent.failed"}}


def _places_as_said(action: str, args: Dict[str, Any], said: str) -> Dict[str, Any]:
    """The arguments with each file and folder as the user said it, and those they did not say left out: the action asks."""
    from eli.system.named_files import as_said
    makes = facets_of(action).get("makes") or ()
    out = {}
    for key, value in args.items():
        if key in _PLACES and isinstance(value, (str, list)):
            held = [as_said(str(v), said, new=key in makes) for v in ([value] if isinstance(value, str) else value)]
            value = held[0] if isinstance(value, str) else [v for v in held if v]
            if not value:
                continue
        out[key] = value
    return out


def _sure_of(answer: Dict[str, Any]) -> float:
    """How sure the model was of the action it chose: the chance it gave its name, or what it says of itself."""
    given = getattr(gguf_inference, "chance_written", lambda _value: None)(str(answer.get("action") or ""))
    try:
        return max(0.0, min(1.0, float(answer.get("confidence") or 0.0) if given is None else given))
    except (TypeError, ValueError):
        return 0.0


def _in_background() -> bool:
    fn = getattr(gguf_inference, "is_background_inference", None)
    return bool(fn()) if callable(fn) else False


def _held_back() -> str:
    """Why the model's last call on this thread came back without an answer ('' when it answered)."""
    fn = getattr(gguf_inference, "last_call_held_back", None)
    return str(fn() or "") if callable(fn) else ""


def _was_stopped(exc: BaseException) -> bool:
    """The call was stopped on purpose (llama.cpp's "aborted", code 2: ELI's own abort), not broken."""
    return re.search(r"llama_decode returned 2\b", str(exc)) is not None


DEFERRED = "llm_intent.deferred"


def _deferred(text: str, why: str) -> Dict[str, Any]:
    """The model was not asked, or was stopped before it answered: said in one line, and marked so the
    caller does not read it as the model's CHAT (action trust counted such answers as talk)."""
    log.debug("llm_intent: not resolved now (%s)", why)
    return {"action": "CHAT", "args": {"message": text}, "confidence": 0.0,
            "meta": {"matched_by": DEFERRED, "why": str(why)}}


def parse_cached(text: str, context: str = "", like: str = "") -> Dict[str, Any]:
    """The resolver, cached by the words, what the last reply left open, what requests like it meant and the model that read
    them: the same words mean different things after different replies."""
    from eli.cognition.action_trust import _model_key, says_the_meaning_first
    key = str(text or "").strip().lower() + "\x00" + hashlib.sha1(
        f"{context or ''}\x00{like}\x00{_model_key()}\x00{says_the_meaning_first()}".encode("utf-8")).hexdigest()
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    result = parse_with_llm(text, context, like)
    if (result.get("meta") or {}).get("matched_by") in (DEFERRED, "llm_intent.failed"):
        return result
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            for k in list(_cache.keys())[: _CACHE_MAX // 2]:
                _cache.pop(k, None)
        _cache[key] = result
    return result
