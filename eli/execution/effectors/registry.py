"""Action → handler registry, and what is declared of each action.

Each effector registers handlers for the actions it owns at import; adding an action is a handler in
an effector module and a `register()` call saying what it is. A handler is
`(action: str, args: dict) -> dict` and returns the StructuredResult.

What is declared of an action (keyword arguments to `register`, or to `declare` for an
action whose handler is not an effector's, as the catalogue in
eli/tools/registry/capabilities_doc.py does for the actions it describes):

  about     (category, description, [example phrases]): its entry in the catalogue (`CATALOGUE`)
  shown     "always": its result is the reply in every reasoning mode; "quick": in Quick, and
            worded by the model in the others; "raw": one of ELI's diagnostics of itself, worded by the
            model in every mode unless the raw data, logs or dump is asked for; unset: worded by the model
  direct    its result is returned straight from the executor, never handed back through the
            agent bus and chat path (kernel/stages/fast_actions)
  offered   False: never offered to the model's guess at an intent (a yes or no to something ELI
            asked, an internal step): it is reached through its own flow (cognition/llm_intent).
            "asked": only for what a person says, not as a step of ELI's own work: it sets other actions going, or tells
            how that work goes. "step": only as such a step (a person who asks for it is answered in the chat, and an MCP
            client is given it by name)
  explicit  only from the user's own words, never from a model's guess: it renames the user,
            changes ELI's setup or code, or erases data (cognition/llm_intent)
  by_name   given to an MCP client only by its name, never with its category: it reaches further than the rest of it.
  open      offered to an MCP client without the control opt-in: it only reads, and nothing of
            the user's own (integrations/mcp/server)
  reports   {"your memories": {args}, "my nickname": {args}}: the things of ELI's or the user's that
            the action reports, and the arguments for each; a question asking for one of them is
            that report (execution/routing/command_parser.route_report_question); "own errors" is ELI's only
            when "your" says so, where "your memories" may be "the memories"
  counts    {"memories": {args}}: the things of ELI's the action counts, and the arguments for each; a
            question asking how many of one there are is that count, unless it names someone else's
  state_of  {"gpu": {args}, "ram": {args}}: what a question about this machine or ELI asks the state of,
            for this report, and the arguments for each ("how many layers are you running on the gpu?",
            "is the gpu being used?", "how much ram are you using?")
  explains  ("slow", "response time", ...): what a question asking why ELI is as it is names, for the
            action that explains it from the runtime ("why are you so slow?")
  runs      {"health check": {args}, ...}: the tasks this action carries out, as the object of "run",
            "start" or "do" ("run a health check" is the audit, not an app called that)
  changed   {"improved": {args}, ...}: what ELI has done to itself that this action reports, as said after "have you" or
            "are you" ("are you getting better at anything?", "what have you learned lately?"), not of a subject named
  parts     ("memory", "knowledge graph", ...): the parts of ELI whose workings this action explains ("how does your
            memory work internally?", "is the vector index healthy?", execution/routing/own_parts)
  whole     ("catch me up", ...) or {"memory count": {args}}: sayings that name this action when they are the
            whole message, though their words are not the action's own (the parser's literals)
  ways      {"on pomodoro": {args}, "list notes": {}, "find note about {rest}": {}}: a way ("on", "off", "list", "find", "add",
            "remove", "change", ... or a verb of its own) and the thing it is done to; routing/own_things.py knows how each way is said
  searches  ("plugins", "notes", ...): what this action searches, as the object of a search verb ("search
            plugins for weather" is the plugin search, not the web)
  effect    what carrying it out by itself does, for the approval engine (runtime/approval_engine.ACTION_CLASSES),
            where its reading name does not say it: "external-network" asks the web, "memory-write" adds to
            ELI's own memory, "self-modification" changes ELI (planning/goal_execution.classify_action), "observe-only"
            reads (an add-on's action, whose name says nothing of it)
  takes     {"path": "the file", ...}: the arguments its handler reads, each in a person's words, the main one
            first; {} when it takes none. The model can name no other (cognition/llm_intent) and an MCP client is told
            them
  many      ("steps",): those of them that hold more than one value, a list or a table; every other is one value, and the
            model can write nothing else for it (cognition/llm_intent)
  makes     ("path",): those of them that name what it makes, which ELI may name itself; any other file or folder is one
            the user named (system/named_files.as_said)
  needs     ("path", "content"): those of them it can do nothing without: a step ELI plans for itself has them, and
            the window asks for them
  details   True: once picked, its arguments are read from the message in a look of their own, with what each means in
            front of the model (cognition/llm_intent): an add-on's work is nothing a model has met

Every list of actions sharing one of these is read from here (`Declared`).
"""
from __future__ import annotations

import traceback
from collections import OrderedDict
from collections.abc import Sequence, Set
from typing import Any, Callable, Dict, Iterator, List, Tuple

Handler = Callable[[str, Dict[str, Any]], Dict[str, Any]]

_HANDLERS: Dict[str, Handler] = {}

FACETS = ("about", "shown", "direct", "offered", "explicit", "by_name", "open", "reports", "counts", "state_of", "explains", "runs", "changed", "parts", "whole", "ways", "searches", "effect", "takes", "needs", "many", "makes", "details")
_SHOWN = (None, "always", "quick", "raw")
_DECLARED: Dict[str, Dict[str, Any]] = {}
CATALOGUE: "OrderedDict[str, tuple]" = OrderedDict()
_VERSION = [0]


def _key(action: str) -> str:
    return str(action).strip().upper()


def declare(action: str, **facets: Any) -> None:
    """Say what an action is (see the module docstring). Each facet is said once: a second,
    different value for one is an error, so an action is described in one place."""
    name = _key(action)
    unknown = set(facets) - set(FACETS)
    if unknown:
        raise TypeError(f"{name}: no such facet {sorted(unknown)}; the facets are {FACETS}")
    if facets.get("shown") not in _SHOWN:
        raise ValueError(f"{name}: shown is one of {_SHOWN}")
    held = _DECLARED.setdefault(name, {})
    for facet, value in facets.items():
        if facet == "about":
            cat, desc, phrases = value
            value = (cat, desc, list(phrases))
        if facet in held and held[facet] != value:
            raise ValueError(f"{name}: {facet} is declared twice ({held[facet]!r} and {value!r})")
        held[facet] = value
        if facet == "about":
            CATALOGUE[name] = value
    _VERSION[0] += 1


def register(action: str, fn: Handler, **facets: Any) -> None:
    """Register `fn` as the handler for `action` (case-insensitive key), with what is declared of it."""
    _HANDLERS[_key(action)] = fn
    if facets:
        declare(action, **facets)
    else:
        _VERSION[0] += 1


def withdraw(action: str) -> None:
    """Take back an action that is no longer there (an add-on that was removed)."""
    for held in (_HANDLERS, _DECLARED, CATALOGUE):
        held.pop(_key(action), None)
    _VERSION[0] += 1


def handler(action: str, **facets: Any) -> Callable[[Handler], Handler]:
    """Decorator form: `@handler("PLAY_MEDIA", direct=True)`."""
    def deco(fn: Handler) -> Handler:
        register(action, fn, **facets)
        return fn
    return deco


def raised(action: str, error: Exception, said: str | None = None) -> Dict[str, Any]:
    """The result of an action that raised: the error in its own words, or `said`, and where in the code it happened, which
    the failure record keeps for the repair (executor_enhanced._finish_run takes it off the result)."""
    words = str(error) or type(error).__name__
    said = words if said is None else said
    return {"ok": False, "action": action, "error": words, "content": said, "response": said,
            "traceback": "".join(traceback.format_exception(error))}


def get(action: str) -> Handler | None:
    """The handler for `action`, or None if the legacy if-chain should handle it."""
    return _HANDLERS.get(_key(action))


def registered_actions() -> set[str]:
    return set(_HANDLERS)


def facets_of(action: str) -> Dict[str, Any]:
    _complete()
    return dict(_DECLARED.get(_key(action)) or {})


_COMPLETE = [False]


def _complete() -> None:
    """Every declaration made: the catalogue's and every effector's (both declare at import)."""
    if _COMPLETE[0]:
        return
    _COMPLETE[0] = True
    try:
        import importlib
        importlib.import_module("eli.tools.registry.capabilities_doc")
        from eli.execution.effectors import load_all
        load_all()
    except BaseException:
        _COMPLETE[0] = False
        raise


def with_facet(facet: str, *values: Any) -> frozenset:
    """The actions declared with `facet` set to one of `values` (True when none are given)."""
    if facet not in FACETS:
        raise TypeError(f"no such facet {facet!r}")
    _complete()
    wanted = values or (True,)
    return frozenset(name for name, held in _DECLARED.items() if facet in held and held[facet] in wanted)


def facet_values(facet: str) -> Dict[str, Any]:
    """{action: its value} for every action declaring `facet`, in the order declared (the catalogue's)."""
    if facet not in FACETS:
        raise TypeError(f"no such facet {facet!r}")
    _complete()
    return {name: held[facet] for name, held in _DECLARED.items() if facet in held}


def declared_wordings() -> List[Tuple[str, str]]:
    """Every wording an action is known by, as (action, wording): the catalogue's examples and its declared sayings."""
    from eli.tools.registry.capabilities_doc import _C
    return [(name, said) for name, sayings in facet_values("whole").items() for said in sayings] + [
        (name, said.strip("“”\"' ")) for name, (_kind, _what, examples) in _C.items() for said in examples]


class Declared(Set):
    """The live set of actions declared with a facet, for a module constant that was a hand-kept
    list: `_DIRECT_RESULT_ACTIONS = Declared("shown", "quick", "always")`. Read when first used, so
    a module that defines one does not import every effector when it is itself imported."""

    def __init__(self, facet: str, *values: Any, extra: tuple = ()) -> None:
        self._facet, self._values, self._extra = facet, values, frozenset(_key(a) for a in extra)
        self._seen = (-1, frozenset())

    def _items(self) -> frozenset:
        if self._seen[0] != _VERSION[0]:
            items = with_facet(self._facet, *self._values) | self._extra
            self._seen = (_VERSION[0], items)
        return self._seen[1]

    @classmethod
    def _from_iterable(cls, it) -> frozenset:
        return frozenset(it)

    def __contains__(self, action: object) -> bool:
        return isinstance(action, str) and _key(action) in self._items()

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self._items()))

    def __len__(self) -> int:
        return len(self._items())

    def __repr__(self) -> str:
        return f"Declared({self._facet}={self._values or (True,)}: {len(self)} actions)"


class SupportedActions(Sequence):
    """The executor's SUPPORTED_ACTIONS: the actions it answers itself (`own`), then every action an
    effector registers, read live. The list held every registered action by hand as well, so a new
    action had to be written into it too, or the intent resolver and MCP could not reach it."""

    def __init__(self, own) -> None:
        self._own = tuple(dict.fromkeys(_key(a) for a in own))
        self._seen: tuple = (-1, (), frozenset())

    def _items(self) -> tuple:
        if self._seen[0] != _VERSION[0]:
            items = self._own + tuple(sorted(set(_HANDLERS) - set(self._own)))
            self._seen = (_VERSION[0], items, frozenset(items))
        return self._seen[1]

    def own(self) -> tuple:
        return self._own

    def __getitem__(self, index):
        return self._items()[index]

    def __len__(self) -> int:
        return len(self._items())

    def __contains__(self, action: object) -> bool:
        self._items()
        return isinstance(action, str) and _key(action) in self._seen[2]

    def __repr__(self) -> str:
        return f"SupportedActions({len(self)} actions, {len(self._own)} the executor's own)"


__all__ = ["Handler", "register", "handler", "get", "registered_actions", "declare", "facets_of",
           "with_facet", "withdraw", "Declared", "SupportedActions", "CATALOGUE", "FACETS"]
