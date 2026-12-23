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
from typing import Dict, Any, List

from . import gguf_inference
from eli.execution.effectors.registry import Declared as _Declared, facets_of

from eli.utils.log import get_logger
log = get_logger(__name__)

_cache: Dict[str, Any] = {}
_cache_lock = threading.Lock()
_CACHE_MAX = 256  # prevent unbounded growth

# Actions not offered to the model (offered=False in effectors/registry.py) and the router's non-action answers.
_INTERNAL_ACTIONS = _Declared("offered", False, extra=("ANSWER", "DIRECT_RESPONSE", "TEMPLATE", "SEQUENCE_STEP"))


# Actions that change identity, setup, code or the machine, or erase data, need the user's exact words.
_EXPLICIT_ONLY_ACTIONS = _Declared("explicit")


# What only a person sets going: a step of ELI's own work is one action, not a chain of them.
_ASKED_FOR_ACTIONS = _Declared("offered", "asked")


def _catalogue(own_step: bool = False) -> List[str]:
    """The live action catalogue, minus internal/confirm surfaces and explicit-only
    actions. `own_step`: what a step of ELI's own work can be, commands among it, which the authority gate
    decides on. Lazy import avoids a circular dependency at module load."""
    try:
        from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
        acts = [a for a in SUPPORTED_ACTIONS
                if a not in _INTERNAL_ACTIONS and not (own_step and a in _ASKED_FOR_ACTIONS)
                and (a not in _EXPLICIT_ONLY_ACTIONS or (own_step and a == "SHELL_EXEC"))]
        # stable, de-duplicated
        seen, out = set(), []
        for a in acts:
            if a not in seen:
                seen.add(a); out.append(a)
        return out
    except Exception:
        return []


# A step of ELI's own work that no action can take (a person's message that asks for none is CHAT).
_NOTHING_FITS = "NO_ACTION_CAN"

# Grammar-constrained decoding: only a well-formed object with a catalogue action; free text where unsupported.
_GRAMMAR_CACHE: Dict[str, Any] = {}


def _action_grammar(catalogue: List[str], own_step: bool = False):
    """A GBNF grammar admitting only {"action": <one of catalogue>, "args": {...},
    "confidence": <number>}, with the arguments that action takes and no others, and in a step of ELI's
    own work those it needs (a person is asked for what they left out). Cached per catalogue signature; None if
    unavailable."""
    if not catalogue:
        return None
    # Admit exactly what the resolver accepts: the catalogue plus CHAT, or small talk becomes unrepresentable.
    names = sorted(set(catalogue) | {_NOTHING_FITS if own_step else "CHAT"})
    said = {a: facets_of(a) for a in names}
    takes = {a: None if f.get("takes") is None else (tuple(f["takes"]), tuple(f.get("needs") or ()) if own_step else ())
             for a, f in said.items()}
    key = hashlib.sha1(json.dumps(takes).encode()).hexdigest()
    if key in _GRAMMAR_CACHE:
        return _GRAMMAR_CACHE[key]
    grammar = None
    try:
        from llama_cpp import LlamaGrammar
        alike: Dict[Any, List[str]] = {}             # actions taking the same arguments share their rules
        for a, given in takes.items():
            alike.setdefault(given, []).append(a)
        calls, rules = [], ""
        for n, (given, these) in enumerate(alike.items()):
            args = "object" if given is None else f"args{n}x" if given[0] else '"{" ws "}"'
            calls.append("( " + " | ".join('"\\"%s\\""' % a for a in these) + f' ) ws "," ws "\\"args\\":" ws {args}')
            if given and given[0]:
                # Each is given once, those it needs first: `args<n>x<i>` is what may follow the i-th. With no end to them
                # a model wrote the same one for two and a half minutes.
                keys, needed = [*given[1], *(k for k in given[0] if k not in given[1])], len(given[1])
                for i in range(-1, len(keys)):
                    then = range(i + 1, i + 2) if i + 1 < needed else range(i + 1, len(keys))
                    comma = '"," ws ' if i >= 0 else ""
                    one_of = " | ".join(f'{comma}"\\"{keys[j]}\\":" ws value ws args{n}x{j}' for j in then)
                    follows = f"( {one_of} )" + ("" if i + 1 < needed else "?") if one_of else '""'
                    rules += (f'args{n}x ::= "{{" ws {follows} "}}"\n' if i < 0 else f"args{n}x{i} ::= {follows}\n")
        gbnf = (
            'root    ::= "{" ws "\\"action\\":" ws call ws "," ws "\\"confidence\\":" ws number ws "}"\n'
            'call    ::= ' + " | ".join(calls) + '\n' + rules +
            'object  ::= "{" ws ( string ":" ws value ("," ws string ":" ws value)* )? "}"\n'
            'value   ::= object | array | string | number | "true" | "false" | "null"\n'
            'array   ::= "[" ws ( value ("," ws value)* )? "]"\n'
            'string  ::= "\\"" ([^"\\\\] | "\\\\" ["\\\\/bfnrt])* "\\""\n'
            'number  ::= "-"? [0-9]+ ("." [0-9]+)?\n'
            'ws      ::= [ \\t\\n]*\n'
        )
        grammar = LlamaGrammar.from_string(gbnf, verbose=False)
    except Exception:
        log.debug("llm_intent: grammar unavailable — using free-text JSON", exc_info=True)
        grammar = None
    _GRAMMAR_CACHE[key] = grammar
    return grammar


def _catalogue_prompt_lines(catalogue: List[str], with_args: bool = False) -> str:
    """"NAME: description" per action, from the same curated map the capabilities
    doc renders from — bare names alone left near-neighbours (ANALYZE_PDF vs
    SUMMARIZE_FILE, FIX_FILE vs CODE_SOLVE) indistinguishable to the model. `with_args`: what each takes too."""
    try:
        from eli.tools.registry.capabilities_doc import _C
    except Exception:
        _C = {}
    lines = []
    for a in catalogue:
        desc = _C.get(a, (None, None, None))[1]
        line = f"{a}: {desc}" if desc else a
        if with_args and facets_of(a).get("takes"):
            line += " (" + "; ".join(f"{k}: {said}" for k, said in facets_of(a)["takes"].items()) + ")"
        lines.append(line)
    return "\n".join(lines)


# A few diverse format examples (arg extraction, the CHAT default), not a routing table.
_FEW_SHOT = (
    '{"q":"what day is it","action":"DATE","args":{},"confidence":0.95}\n'
    '{"q":"set the volume to 40 percent","action":"VOLUME",'
    '"args":{"level":40},"confidence":0.95}\n'
    '{"q":"how loud is it now","action":"VOLUME","args":{"direction":"get"},"confidence":0.9}\n'
    '{"q":"open the communication hub","action":"OPEN_COMMUNICATION_HUB",'
    '"args":{},"confidence":0.9}\n'
    '{"q":"solve /home/u/x.py","action":"FIX_FILE",'
    '"args":{"path":"/home/u/x.py"},"confidence":0.9}\n'
    '{"q":"what is in the note you just wrote","action":"LIST_NOTES",'
    '"args":{},"confidence":0.8}\n'
    '{"q":"i am so happy to be alive","action":"CHAT","args":{},"confidence":0.95}\n'
    '{"q":"good morning","action":"CHAT","args":{},"confidence":0.95}\n'
    '{"q":"hey eli","action":"CHAT","args":{},"confidence":0.95}\n'
    '{"q":"do you remember what we talked about last week","action":"MEMORY_RECALL",'
    '"args":{"query":"last week conversation topics"},"confidence":0.9}\n'
)


# Canonical arg key -> names a model plausibly invents (the grammar constrains only the action); additive only.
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
    # An app/file target is "target" to some effectors and "name" to others: mirror it.
    if str(out.get("name") or "").strip() and not str(out.get("target") or "").strip():
        out["target"] = out["name"]
    return out


@lru_cache(maxsize=1)
def _catalogue_words() -> frozenset:
    """Every word in what ELI can do: the action names, what each does, how it is asked for."""
    try:
        from eli.execution.route_contracts import _GRAMMAR
        from eli.tools.registry.capabilities_doc import _C, action_words
    except Exception:
        return frozenset()
    words = set()
    for name in _C:
        words.update(re.findall(r"[a-z]{3,}", action_words(name)))
    return frozenset(words - _GRAMMAR - _SAID_OF_ANYTHING)


# In the catalogue's own example phrases ("good morning", "well done") and in any remark.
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
    """A greeting or how-are-you with nothing to act on. The resolver's catalogue prompt
    is ~3k tokens: "afternoon, you back yet?" spent over half a minute in it before the
    reply even started (35B MoE)."""
    t = " ".join(str(text or "").split())
    return (len(t.split()) <= 12 and bool(_SOCIAL_OPENER.search(t))
            and not _ACTION_WORD.search(t))


def is_plain_statement(text: str) -> bool:
    """Conversation, not a command: no question, and no sentence that tells ELI to do something
    (it starts with a command's verb, or is framed as a request). Nothing for an intent model to resolve.

    A message leading with chat can still carry an attachment worth resolving, and a short one is
    resolved only when it shares a word with something ELI can do ("fire up spotify").
    """
    from eli.runtime.command_splitter import without_correction_lead
    # "i said play X", "no, i meant open downloads": the instruction is what follows the correction's lead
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
    share of the context. A fixed 200 cut a longer file in the middle, and the whole action was lost."""
    from eli.cognition.context_budget import output_reserve_tokens
    from eli.execution.effectors.registry import facet_values
    longest = {"action": max(catalogue, key=len), "args": max(facet_values("takes").values(), key=lambda t: len(json.dumps(t))),
               "confidence": 0.99}
    room = len(json.dumps(longest)) + len(text) + len(context)
    window = gguf_inference.context_window() if own_step else 0
    return max(room, output_reserve_tokens(0, window)) if window else room


def _decide(prompt: str, system: str, grammar: Any, room: int) -> tuple:
    """The JSON object the model answers with, and whether the decoder was held to `grammar` (free text where the
    backend takes none): (None, False) when there is no object in it, (why, None) when the model was not asked or
    was stopped."""
    response = None
    if grammar is not None:
        try:
            response = gguf_inference.chat_completion(prompt, system=system, max_tokens=room, temperature=0.1, grammar=grammar)
        except TypeError:
            log.debug("llm_intent: the backend takes no grammar")
        except Exception as exc:
            # A stopped decode is not a grammar failure: one line, and no second call.
            if _was_stopped(exc):
                return _held_back() or "the model was stopped", None
            log.debug("llm_intent: grammar decode failed — falling back", exc_info=True)
    held = response is not None
    if not held:
        response = gguf_inference.chat_completion(prompt, system=system, max_tokens=room, temperature=0.1)
    if not response and _held_back():
        return _held_back(), None
    # Markdown-fenced JSON and a real newline inside a string are read too.
    found = re.search(r"\{.*\}", re.sub(r"```(?:json)?|```", " ", response or ""), re.DOTALL)
    return (json.loads(found.group(), strict=False) if found else None), held


def next_step(towards: str, so_far: str, without: str = "") -> Dict[str, Any]:
    """The one action that brings `towards`, a thing ELI works towards by itself, further: {"action", "args",
    "confidence", "lessons"} (those shown for it when it was chosen), CHAT, with "why" in the model's words, when
    nothing ELI can do would. `without`: an action that has
    got it nowhere. First the area it is in is chosen, then the action among those of that area: every action with its
    arguments filled a small context window, and the answer was cut in the middle."""
    from eli.tools.registry.capabilities_doc import _C
    areas: Dict[str, List[str]] = {}
    for a in _catalogue(own_step=True):
        if a in _C and a != without:
            areas.setdefault(_C[a][0], []).append(a)
    nothing = {"action": "CHAT", "args": {}, "confidence": 0.5}
    if _in_background():
        from eli.cognition.inference_broker import background_turn
        why = background_turn()
        if why:
            return _deferred(towards, why)
    asked = f"{so_far}\n\nTHE THING IT WORKS TOWARDS NOW: {towards}\nJSON:".lstrip()
    frame = "You choose the next action in a task ELI works through by itself. "
    try:
        # A second look is taken in another area; going through all eighteen took minutes and found nothing more.
        for _ in ("first", "second"):
            system = (frame + "Read what its steps gave so far, say in a few words what has to happen next, and then name the area "
                      "of what ELI can do that it belongs to. A thing that takes several actions is begun with the first of them. "
                      f"\"{_NOTHING_FITS}\" only when nothing in any area could ever bring it further. Output "
                      'ONE JSON object: {"next": "<what has to happen next>", "area": "<an area>", "confidence": <0..1>}.\n\nAREAS:\n'
                      + "\n".join(f"{area}: {', '.join(names)}" for area, names in areas.items()))
            labels = [*areas, _NOTHING_FITS]
            said, held = _decide(asked, system, gguf_inference.label_grammar("area", labels, quoting="next"),
                                 gguf_inference.label_budget("area", labels) + len(towards))
            if held is None:
                return _deferred(towards, said)
            names = areas.pop(str((said or {}).get("area")), None)
            nothing["why"] = str((said or {}).get("next") or "")
            if not names:
                return nothing
            from eli.runtime.lessons import for_choosing
            learned, shown = for_choosing(names)
            system = (frame + "Name the one action that does what has to happen next, its arguments complete and taken from the "
                      f"task or from what the steps gave. {_NOTHING_FITS} when none of these does. Output ONE JSON object: "
                      '{"action": <NAME>, "args": {...}, "confidence": <0..1>}.\n\nACTIONS:\n'
                      + _catalogue_prompt_lines(names, with_args=True) + (f"\n\n{learned}" if learned else ""))
            said, held = _decide(asked.removesuffix("JSON:") + f"WHAT HAS TO HAPPEN NEXT: {said.get('next') or towards}\nJSON:", system, _action_grammar(names, own_step=True), _answer_room(names, towards, so_far, own_step=True))
            if held is None:
                return _deferred(towards, said)
            asked = asked.removesuffix("JSON:") + f"None of these does it: {', '.join(names)}.\nJSON:"
            if (said or {}).get("action") in names:
                args = said.get("args") if isinstance(said.get("args"), dict) else {}
                return {"action": said["action"], "args": args if held else normalize_args(args),
                        "confidence": max(0.0, min(1.0, float(said.get("confidence") or 0.0))),
                        "lessons": shown.get(str(said["action"]).upper(), {})}
    except Exception as e:
        if _was_stopped(e):
            return _deferred(towards, _held_back() or "the model was stopped")
        log.debug("[LLM_INTENT] next step failed: %s", e)
    return nothing


def parse_with_llm(text: str, context: str = "") -> Dict[str, Any]:
    """Resolve a free-text request to one of ELI's real actions, or CHAT.

    `context` is what ELI's last reply left open (runtime.pending_proposal.describe_open): the
    question it asked, what it offered, what its last result listed. A message is read against
    it, so an answer to ELI's question or a reaction to what ELI said is conversation, and a
    request to go further into something listed is that request, not a guess from the words
    alone.

    Returns ``{"action", "args", "confidence"}``. The action is guaranteed to be
    a member of the live catalogue or ``CHAT`` (anything else is coerced to
    CHAT). Degrades to CHAT on any failure (e.g. model not loaded)."""
    text = str(text or "").strip()
    if not text:
        return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5}

    # A real file marker is a deterministic fact: SUMMARIZE_FILE's own extension dispatch handles it, not a model guess.
    _tag_m = re.search(r"\[(?:Image|File|PDF):\s*(.+?)\]", text)
    _marker_path = _tag_m.group(1).strip() if _tag_m else None
    if not _marker_path:
        try:
            from eli.execution.router_enhanced import _attachment_marker_path
            _marker_path = _attachment_marker_path(text)
        except Exception:
            _marker_path = None
    if _marker_path:
        return {"action": "SUMMARIZE_FILE", "args": {"path": _marker_path},
                "confidence": 0.9, "meta": {"matched_by": "llm_intent.file_marker"}}

    catalogue = _catalogue()
    if not catalogue:
        return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5}
    # ELI's own background work asks only when it may use the model; not asked is "deferred", not CHAT.
    if _in_background():
        from eli.cognition.inference_broker import background_turn
        _why = background_turn()
        if _why:
            return _deferred(text, _why)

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
            '{"action": <NAME or CHAT>, "args": {...}, "confidence": <0..1>}.'
            # The list and examples are the same every call, so they sit in the prompt part whose model state is kept (gguf_inference).
            + "\n\nACTIONS (choose exactly one, or CHAT):\n"
            + _catalogue_prompt_lines(catalogue)
            + "\n\nEXAMPLES (format only):\n" + _FEW_SHOT
        )
        # The open record goes in the user turn: it changes every turn, and the system prompt's state is kept.
        _open = str(context or "").strip()
        prompt = (f"CONVERSATION SO FAR (to read the message against, not to answer):\n{_open}\n\n"
                  if _open else "") + f'USER: "{text}"\nJSON:'
        room = _answer_room(catalogue, text, _open)
        parsed, held = _decide(prompt, system, _action_grammar(catalogue), room)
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
        if not held or facets_of(action).get("takes") is None:     # held to its real arguments, it needs no other names
            args = normalize_args(args)
        try:
            conf = float(parsed.get("confidence", 0.6))
        except Exception:
            conf = 0.6
        conf = max(0.0, min(1.0, conf))
        if action == "MEMORY_RECALL":
            # A question about a period is answered by the chat path, which reads every turn in it; MEMORY_RECALL has no dates.
            try:
                from eli.cognition.query_planner import parse_window
                if parse_window(text):
                    action = "CHAT"
            except Exception:
                log.debug("window check failed", exc_info=True)
        if action in ("DATE", "TIME", "GET_DATE", "GET_TIME"):
            # The clock action answers the date only; "how many days ago was ..." needs chat.
            try:
                from eli.cognition.query_planner import asks_date_arithmetic
                if asks_date_arithmetic(text):
                    action = "CHAT"
            except Exception:
                log.debug("date check failed", exc_info=True)
        if action == "CHAT":
            args = {"message": text}
        elif action == "MEMORY_RECALL" and not str(args.get("query") or "").strip():
            # Grammar allows {} but MEMORY_RECALL requires a query — use the user turn.
            args["query"] = text
        return {"action": action, "args": args, "confidence": conf,
                "meta": {"matched_by": "llm_intent.resolver"}}
    except Exception as e:
        if _was_stopped(e):
            return _deferred(text, _held_back() or "the model was stopped")
        log.debug(f"[LLM_INTENT] resolve failed: {e}")
        return {"action": "CHAT", "args": {"message": text}, "confidence": 0.5,
                "meta": {"matched_by": "llm_intent.failed"}}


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


def parse_cached(text: str, context: str = "") -> Dict[str, Any]:
    """Cached resolver (avoids re-inferring identical phrasings in the same situation). The
    same words can mean different things after different replies, so the key is both."""
    key = str(text or "").strip().lower() + "\x00" + hashlib.sha1(
        str(context or "").encode("utf-8")).hexdigest()
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    result = parse_with_llm(text, context)
    if (result.get("meta") or {}).get("matched_by") in (DEFERRED, "llm_intent.failed"):
        return result               # no answer: the same words are asked again next time
    with _cache_lock:
        if len(_cache) >= _CACHE_MAX:
            for k in list(_cache.keys())[: _CACHE_MAX // 2]:
                _cache.pop(k, None)
        _cache[key] = result
    return result
