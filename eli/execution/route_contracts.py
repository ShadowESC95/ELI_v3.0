from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


def _low(text: Any) -> str:
    try:
        return str(text or "").lower()
    except Exception:
        return ""


def wants_memory_internals(text: Any) -> bool:
    low = _low(text)
    return (
        "memory" in low
        and (
            "internally" in low
            or "internal" in low
            or "internals" in low
            or "memory system" in low
            or "db table" in low
            or "db tables" in low
            or "sqlite" in low
            or "which files" in low
            or "which db" in low
            or "which functions" in low
            or "files, which db tables" in low
            or "tables, which functions" in low
        )
    )


def wants_personal_memory(text: Any) -> bool:
    low = _low(text)
    return (
        "memory" in low
        and (
            "about me" in low
            or "remember about me" in low
            or "actually remember about me" in low
            or "what you remember" in low
            or "what do you know about me" in low
            or "my memory" in low
            or "personal memory" in low
            or "personalised" in low
            or "personalized" in low
        )
    )


def wants_personal_memory_deep_explain(text: Any) -> bool:
    if wants_memory_internals(text) and wants_personal_memory(text):
        return True
    return wants_user_model_provenance(text)


_USER_MODEL_SUBJECT = re.compile(
    r"\babout me\b|\bwho i am\b|\b(?:understanding|picture|model|view|knowledge|memory|memories|profile|image|idea)"
    r"\s+of me\b|\bwhat you (?:know|remember|think|have|hold|store)\b[^.?!]{0,30}\babout me\b"
    r"|\bmy\s+(?:(?:user|personal)\s+)?(?:profile|preferences?|info|information|details|persona|user model)\b"
    r"|\buser\s+(?:info|information|profile|model)\b", re.I)
_STATIC_MARKER = re.compile(r"\b(?:hard[\s-]?coded|templates?|templated|stubs?|static|canned|fixed text)\b", re.I)
_DYNAMIC_MARKER = re.compile(
    r"\b(?:dynamic(?:ally)?|emergent|evolv(?:e|es|ed|ing)|update[sd]? these preferences?|actually remember"
    r"|not updating)\b", re.I)


def wants_user_model_provenance(text: Any) -> bool:
    """Static template vs dynamic/evolving understanding of the user: whether what ELI holds about
    the user is fixed text or learned. Whole words only ("aerodynamic" is not "dynamic")."""
    low = _low(text)
    if not low or not _USER_MODEL_SUBJECT.search(low):
        return False
    return bool(_STATIC_MARKER.search(low) or _DYNAMIC_MARKER.search(low))


def personal_memory_deep_route(text: Any) -> Dict[str, Any]:
    return {
        "action": "PERSONAL_MEMORY_DEEP_EXPLAIN",
        "args": {"question": str(text or ""), "detail": "full"},
        "confidence": 0.995,
        "meta": {
            "matched_by": "eli.route_contracts.personal_memory_deep_explain",
            "need_grounding": True,
            "allow_chat_without_evidence": False,
            "task_family": "personal_memory",
            "response_contract": "personal_memory_deep_explain_with_runtime_and_user_memory",
        },
    }


def classify_precedence_route(text: Any) -> Optional[Dict[str, Any]]:
    """
    Canonical precedence contract: a hybrid question (memory internals + what you remember about me)
    is PERSONAL_MEMORY_DEEP_EXPLAIN; pure internals stay EXPLAIN_MEMORY_RUNTIME and pure personal
    memory PERSONAL_MEMORY_SUMMARY elsewhere.
    """
    if wants_personal_memory_deep_explain(text):
        return personal_memory_deep_route(text)
    return None


__all__ = [
    "wants_memory_internals",
    "wants_personal_memory",
    "wants_personal_memory_deep_explain",
    "wants_user_model_provenance",
    "personal_memory_deep_route",
    "classify_precedence_route",
]


TARGET_ARGS = ("name", "target", "app", "url", "path", "query", "title", "song", "artist", "device")


def is_command(intent: Any) -> bool:
    """Whether the router's answer for a message is an action to carry out: a rule matched
    (not the chat fallback) and what it names is neither conversation nor nothing."""
    if not isinstance(intent, dict):
        return False
    action = str(intent.get("action") or "").upper()
    matched = str((intent.get("meta") or {}).get("matched_by") or "")
    try:
        confident = float(intent.get("confidence") or 0) > 0.5
    except (TypeError, ValueError):
        confident = False
    return confident and action not in ("", "CHAT", "NOOP") and matched != "fallback.chat"


_READS_START = ("GET_", "LIST_", "CHECK_", "EXPLAIN_", "SHOW_", "READ_", "ANALYZE_", "ANALYSE_", "SUMMARIZE_",
                "SUMMARISE_", "SEARCH_", "FIND_", "EXAMINE_", "RESOLVE_", "DIAGNOSE_", "OCR_", "TRANSCRIBE")
_READS_END = ("_STATUS", "_STATS", "_USAGE", "_AUDIT", "_REPORT", "_SUMMARY", "_LOG", "_DIAGNOSTICS", "_DIAG",
              "_EXPLAIN", "_LIST", "_TOOLS", "_DOCTOR", "_SEARCH", "_QUERY", "_GRAPH", "_PROFILE", "_FETCH",
              "_RECALL", "_LOCATE", "_PLAYING", "_CHANGES", "_PROPOSALS", "_JOBS", "_PLAYBOOK", "_PROGRESS", "_READ_ANALYZE")
_READS_NAMED = frozenset(("", "CHAT", "ANSWER", "NOOP", "UNKNOWN", "HELP", "TIME", "DATE", "CAPABILITY",
                          "DIRECT_RESPONSE", "ASK_CLARIFY", "CALCULATE", "WORK_OUT", "SELF_ANALYZE", "SELF_TEST", "MESSAGE_TIME_QUERY"))


def changes_something(action: Any) -> bool:
    """Whether carrying this action out changes anything: the machine, an app, a file, what is
    playing, what ELI is set to. Reading and reporting does not."""
    from eli.execution.effectors.registry import facets_of
    name = str(action or "").strip().upper()
    if facets_of(name).get("effect") == "observe-only":
        return False
    return not (name in _READS_NAMED or name.startswith(_READS_START) or name.endswith(_READS_END))


@lru_cache(maxsize=1)
def _reading_verbs() -> frozenset:
    """The verbs that mostly start the asking for something to be read or reported, in the catalogue's own phrases."""
    from eli.tools.registry.capabilities_doc import _C
    said: Dict[str, List[bool]] = {}
    for action, (_category, _what, phrases) in _C.items():
        for phrase in phrases:
            for verb in re.findall(r"[a-z]+", phrase.lower())[:1]:
                said.setdefault(verb, []).append(changes_something(action))
    return frozenset(verb for verb, changes in said.items() if changes.count(False) >= changes.count(True))


_BRINGS_SOME = re.compile(r"(?:get|bring|fetch|grab)\s+(?:me\s+|us\s+)?(?:some|any|more|a\s+few)\b", re.I)


def _reads(said: str) -> bool:
    """Whether an instruction asks for something to be read or reported, by its verb, or for some of a thing ("get some reviews")."""
    from eli.runtime.command_splitter import instruction
    told = instruction(said)
    return bool(_BRINGS_SOME.match(told) or set(re.findall(r"[a-z]+", told.lower())[:1]) & _reading_verbs())


_POINTS_AT_FOUND = re.compile(r"\b(?:this|that|these|those|it|them|ones?|results?|both|each|all)\b", re.I)
_STANDS_FOR_IT = re.compile(r"\b(?:this|that|these|those|it|them|what|which)\b", re.I)


BY_HAND = frozenset(("EXECUTE_GOAL", "COMPUTER_USE"))
WRITES_IT = re.compile(r"^(?:write|draft|compose|dictate|make|create|generate|prepare|think|come\s+up|work\s+(?:it\s+)?out|"
                        r"figure\s+(?:it\s+)?out|calculate|compute|tell|say|explain|describe|give|help|imagine|pretend)\b", re.I)
_TYPED_OR_TOLD = re.compile(r"^(?:(?:write|draft|compose|dictate|type|enter)\s+(?!me\b|us\b)|(?:tell|ask)\s+(?!me\b|us\b|you\b|yourself\b))\S", re.I)
_HOLDS_BACK = re.compile(r"^(?:stop|quit|don'?t|do\s+not|never|avoid|leave|wait|forget)\b", re.I)
_SAID_THERE = re.compile(r"^(?:say|tell|ask|let|thank|wish)\s+(?!me\b|us\b)\S", re.I)
_MAKES_FILES = frozenset(("Vision & screen", "Generation (docs/code)"))
_ITS_OBJECT_POINTS = re.compile(r"^(?P<verb>[a-z]+)(?:\s+(?!that\b|this\b)[a-z]+)?\s+(?:it|them|this|that|these|those|(?:the\s+)?(?:first|last|best|newest|latest)"
                                r"(?:\s+one)?)(?=[\s.!,]*$|\s+(?:down|out|up|through|over|to|in|into|on|onto|as|with|from|for|by|off|away|back)\b)", re.I)


def points_at_the_reply(route: Any) -> bool:
    """Whether a command is to be done to what ELI said or wrote last ("save it as a pdf", "copy that to the clipboard", "store it")."""
    args = (route or {}).get("args") or {}
    return is_command(route) and (args.get("referent") == "last_reply" or bool(re.fullmatch(r"\W*(?:it|this|that|them)\W*", str(args.get("text") or ""), re.I)))


def points_at_what_came_before(said: str) -> bool:
    """Whether an instruction is to be done to something the words before it name ("move them into ~/kite")."""
    from eli.runtime.command_splitter import instruction
    return bool(_ITS_OBJECT_POINTS.match(instruction(said)))


def goes_by_what_was_found(told: List[Tuple[str, Any]]) -> bool:
    """Whether one of the instructions of a message (each with its route) can only be carried out on what one before it
    finds out: ELI has no command for it as it stands ("list the files in ~/kite and delete the empty ones"), or it is
    to be done to what was found ("find my notes about the garden and open them"). The second was left out, or done to
    the word itself. Nor is one to be done in what was just opened ("open my email and reply to Dana"), or to what one
    ELI has no command for gives ("download the report and summarise it"), or to a file one made. A reply ("and tell me what it says") is not such a one, nor is what ELI can say from what it knows
    ("explain recursion and write an example"): nothing was looked up."""
    from eli.cognition.correction_patterns import complains_about_eli
    from eli.cognition.self_claims import SAYING_VERBS
    from eli.memory.document_index import paths_said
    from eli.runtime.command_splitter import asks_to_be_told, instruction, is_request, starts_with_command
    from eli.tools.registry.capabilities_doc import _C
    found = looked_up = opened = undone = by_hand = wrote = made = False
    verbs: Set[str] = set()
    for said, route in told:
        if not said or asks_to_be_told(said) or complains_about_eli(said) or not (
                is_command(route) or starts_with_command(said, after_lead=True) or is_request(said)):
            continue
        action = str((route or {}).get("action") or "").upper()
        told_to = instruction(said)
        points = _ITS_OBJECT_POINTS.match(told_to)
        if by_hand and (_SAID_THERE.match(told_to) or points and not is_command(route)):
            return True
        if made and (action in BY_HAND or points_at_the_reply(route)):
            return True
        if opened and (action in BY_HAND or not is_command(route) and (
                _TYPED_OR_TOLD.match(told_to) or not _reads(said) and not WRITES_IT.match(told_to))):
            return True
        if points and (action in BY_HAND and (undone or found or wrote) or not is_command(route) and (
                undone or found and points.group("verb").lower() not in verbs)):
            return True
        verbs.add((re.findall(r"[a-z]+", told_to.lower()) or [""])[0])
        opened = action.startswith("OPEN_") or action == "FOCUS_APP" or opened and not is_command(route)
        by_hand = by_hand or action in BY_HAND
        wrote = wrote or not is_command(route) and bool(WRITES_IT.match(told_to))
        made = is_command(route) and _C.get(action, ("",))[0] in _MAKES_FILES and not points_at_the_reply(route)
        undone = undone or not is_command(route) and " " in told_to.strip() and not (
            _reads(said) or WRITES_IT.match(told_to) or _HOLDS_BACK.match(told_to))
        changes = changes_something((route or {}).get("action"))
        if found and is_command(route):
            given = [v for k, v in ((route or {}).get("args") or {}).items() if isinstance(v, str) and not k.startswith("_")]
            if changes and any(_STANDS_FOR_IT.search(v) for v in [" ".join(instruction(said).split()[1:2]), *given]):
                return True
        elif found and not _reads(said) and (looked_up or _POINTS_AT_FOUND.search(instruction(said))):
            return True
        found = found or _reads(said) or (is_command(route) and not changes)
        verb = (re.findall(r"[a-z]+", instruction(said).lower()) or [""])[0]
        looked_up = looked_up or (is_command(route) and not changes) or bool(paths_said(said)) or (_reads(said) and verb not in SAYING_VERBS)
    return False


_INTO_A_FILE = re.compile(r"\b(?:to|into|in|as)\s+[\"'`]?[\w-]+\.[A-Za-z][A-Za-z0-9]{0,4}\b(?!\.\w)")


def asks_for_work_here(text: str) -> bool:
    """Whether a message no command of ELI's takes as it stands tells it to do something to files on this machine
    ("delete every .tmp file in ~/kite"): a task to work out, not talk. The instruction may come after a sentence that
    sets it up ("the codes in ~/kite follow one rule. Work it out and write ...") or after a phrase that says what to
    use ("using ~/kite/gate.txt, write a notice ..."): both were answered in the chat, and nothing was written."""
    from eli.memory.document_index import paths_said
    from eli.runtime.command_splitter import (after_phrase_in_front, asks_to_be_told, instructions_in, is_request, sentences,
                                              starts_with_command)
    if not paths_said(text) and not any(_INTO_A_FILE.search(part) for s in sentences(text) for part in instructions_in(s)[1:]):
        return False
    return any((starts_with_command(said, after_lead=True) or is_request(said)) and not asks_to_be_told(said)
               and not _reads(said)
               for sentence in sentences(text) for said in filter(None, (*instructions_in(sentence), after_phrase_in_front(sentence))))


_WORKS_START = ("EXAMINE_", "ANALYZE_", "ANALYSE_", "DIAGNOSE_", "AUTOPILOT_", "SUMMARIZE_", "SUMMARISE_", "OCR_",
                "TRANSCRIBE")
_WORKS_END = ("_AUDIT", "_DOCTOR", "_DIAGNOSTICS", "_DIAG", "_READ_ANALYZE", "_GRAPH")


def does_work(action: Any) -> bool:
    """Whether carrying a reading action out does work to find its answer (scans, lints, runs,
    analyses) rather than reading a state ELI keeps."""
    name = str(action or "").strip().upper()
    return name.startswith(_WORKS_START) or name.endswith(_WORKS_END)


_GRAMMAR = frozenset("""a an the this that these those my your his her its our their me you u i it he she we they them us
to of in on at by for with from into onto over under about as and or but if then so because while when where which who
whom whose what why how not no nor do does did done doing is are was were be been being am have has had having will
would shall should can could may might must just only also very really quite too more most much many some any each
every all both either neither own same such than now here there again ever never always still yet already please pls
thanks thank ok okay hey hi hello eli up down out off bit little moment second sec minute quick quickly""".split())
_WORD = re.compile(r"[a-z0-9']+")


def _words(value: Any) -> Iterable[str]:
    if isinstance(value, dict):
        for inner in value.values():
            yield from _words(inner)
    elif isinstance(value, (list, tuple, set)):
        for inner in value:
            yield from _words(inner)
    elif value is not None and not isinstance(value, bool):
        yield from _WORD.findall(str(value).lower())


_AN_ENDING = re.compile(r"[ey]|e?s|ies|ied|iers?|e?[dr]s?|(?:ing|ed|er)s?|(?:at|it|s|t)?ions?|e?ments?|al|s?is|tics?|"
                        r"er(?:y|ies)|est|ful|ness")
_AN_ENDING_OF_A_LONGER_WORD = re.compile(r"ly|ors?|[ai]ble|nce|nts?|it(?:y|ies)|ives?")  # "apply" is not app, nor "mayor" may


@lru_cache(maxsize=1 << 14)
def _stems(word: str) -> frozenset:
    """What is left of a word when an ending is taken off, for every ending it may have: "stopped" is stopp and stop."""
    word = word.replace("z", "s")
    found = {word}
    for cut in range(3, len(word)):
        if _AN_ENDING.fullmatch(word[cut:]) or cut > 3 and _AN_ENDING_OF_A_LONGER_WORD.fullmatch(word[cut:]):
            found.add(word[:cut])
            if word[cut - 1] == word[cut - 2] and cut > 3:
                found.add(word[:cut - 1])
    return frozenset(found)


def _same_word(a: str, b: str) -> bool:
    """One word in two forms: play/playing, stop/stopped, minimise/minimize, learns/learning."""
    return min(len(a), len(b)) >= 3 and not _stems(a).isdisjoint(_stems(b))


_NEEDS_A_TIME = frozenset(("SET_ALARM", "SET_TIMER", "START_TIMER", "POMODORO"))
_NAMES_A_TIME = re.compile(
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|half|quarter|an?\s+(?:hour|minute)|"
    r"hours?|minutes?|mins?|seconds?|tomorrow|tonight|morning|noon|midnight|evening)\b", re.I)


def has_what_it_needs(text: Any, intent: Any) -> bool:
    """Whether the model's choice of action has anything to act on, and can act on what it has (cannot_take).
    Chosen for "clock off", an alarm had no time, and the person was told "No duration or time specified" for
    something never asked. A sum is in the message or nowhere (one figure is none): chosen for "what is the capital of France?", the calculator
    asked "Which sum?"."""
    from eli.runtime.command_splitter import instruction, sentences
    action = str((intent or {}).get("action") or "") if isinstance(intent, dict) else ""
    if action == "CALCULATE" and not re.search(r"[^\d\s.,]", str((intent.get("args") or {}).get("sum") or "")) and not any(map(instruction, sentences(str(text or "")))):
        return False
    return (action not in _NEEDS_A_TIME or bool(_NAMES_A_TIME.search(str(text or "")))) and not cannot_take(text, intent)


def fits(text: Any, intent: Any) -> bool:
    """Whether a message is telling ELI to do what the router matched in it.

    For actions that change something, two tests of form: a sentence of the message is an instruction
    (command_splitter.instruction), and beyond the command's own words (its verb, its action, what it
    captured) the message says little. A rule that passes the whole message as an argument is held to
    the first test only. A reading action only has to be asked for. An action asked for in a remark by
    nature (meta "spoken_as_remark": "I give up", "let's play") is tested by its own vocabulary alone. A
    message whose every instruction asks to be told something ("tell me a story") asks for the reply: no
    action that changes something fits it (the model chose a document for that)."""
    from eli.runtime.command_splitter import (asks_to_be_told, instruction, says_rather_than_asks, sentences,
                                              starts_with_command, tells_by_form)
    if not isinstance(intent, dict):
        return True
    if (intent.get("meta") or {}).get("spoken_as_remark"):
        return True
    if not changes_something(intent.get("action")):
        return not (str(intent.get("action") or "") not in ("", "CHAT") and says_rather_than_asks(str(text or "")))
    own = set(_words(intent.get("args"))) | set(_words((intent.get("meta") or {}).get("entities")))
    own |= set(str(intent.get("action") or "").lower().split("_"))
    said, instructions = [], []
    every = sentences(str(text or ""))
    named = set(str(intent.get("action") or "").lower().split("_"))
    for sentence in every:
        told = instruction(sentence)
        words = [w for w in _WORD.findall((told or sentence).lower()) if w not in _GRAMMAR]
        if told and len(every) > 1 and not (tells_by_form(sentence)
                                             or words[:1] and any(_same_word(words[0], n) for n in named)):
            told = ""
        if told and (words or starts_with_command(told)):
            instructions.append(told)
            own.update(words[:1])
        said += words
    if not instructions or all(asks_to_be_told(told) for told in instructions):
        return False
    spare = [w for w in said if w not in own and not any(_same_word(w, o) for o in own)]
    return len(spare) < 6 or len(spare) <= len(said) - len(spare)


_WEB_SAID = re.compile(r"\b(?:web|internet|online|google|bing|duckduckgo|wikipedia|youtube|browser|web\s?sites?)\b", re.I)
_ON_THIS_MACHINE = re.compile(
    r"(?<![\w:/])(?:~[/\\]|/home/|/Users/|[A-Za-z]:[\\/])"
    r"|(?:^|\b(?:in|on|through|inside|within|across)\s+)my\s+(?:\w+\s+)?(?:files?|folders?|director(?:y|ies)|documents?|"
    r"desktop|downloads|computer|pc|laptop|disks?|drives?|machine|repo(?:sitory)?)(?=\s*(?:$|[,.?!]|for\b|about\b))", re.I)


def on_this_machine(text: Any) -> bool:
    """Whether words name a place on this machine: a path that is here or could only be here, or the
    user's own files."""
    import os
    said = str(text or "")
    if _ON_THIS_MACHINE.search(said):
        return True
    if any(os.path.isdir(root) for root in re.findall(r"(?<![\w:/.])(/[\w.-]+)/[\w.-]", said)):
        return True
    from eli.memory.document_index import named_paths
    return bool(named_paths(said))


def cannot_take(text: Any, intent: Any) -> str:
    """Why the action chosen for a message cannot act on what it was given, or "" when it can. By the
    argument's own kind, so it holds for every action that has one: an app is a name, a path is a place and not
    a line for the shell, and what is looked up on the web is words, never a place on this machine (which would
    also send the user's folder names to a search engine) unless the message says the web."""
    if not isinstance(intent, dict):
        return ""
    action = str(intent.get("action") or "").upper()
    args = intent.get("args") if isinstance(intent.get("args"), dict) else {}
    if action in ("", "CHAT", "SHELL_EXEC", "RUN_CMD"):
        return ""
    given = {k: args[k].strip() for k in TARGET_ARGS if isinstance(args.get(k), str) and args[k].strip()}
    from eli.execution.shell_gate import written_for_the_shell
    for key in ("name", "app", "target", "path"):
        value = given.get(key, "")
        if value and " " in value and written_for_the_shell(value) and not _is_here(value) and not _place_with_spaces(value):
            return f"{value!r} is a line for the shell, not a {'place' if key == 'path' else 'name'}"
    if action.endswith("_APP") and _is_folder(given.get("name", "")):
        return f"{given['name']!r} is a folder, not an app"
    query = given.get("query", "")
    if query and _looks_online(action) and on_this_machine(query) and not _WEB_SAID.search(str(text or "")):
        return f"{query!r} is on this machine, not on the web"
    return ""


def _place_with_spaces(value: str) -> bool:
    """A path not there yet whose name holds spaces ("make a folder called blue boat"): its first word is no program on this
    machine, and without its slashes nothing in it is the shell's."""
    import os
    import shutil
    from eli.execution.shell_gate import written_for_the_shell
    from eli.runtime.command_splitter import holds_more_than_one
    return not holds_more_than_one(value) and bool(re.match(r"~|\.{0,2}[\\/]|[A-Za-z]:[\\/]", value)) and not shutil.which(os.path.expanduser(value.split()[0])) \
        and not written_for_the_shell(re.sub(r"[\\/]+", " ", value))


def _looks_online(action: str) -> bool:
    return action in ("OPEN_BROWSER", "WEB_FETCH", "NEWS_FETCH") or action.startswith("WEB_")


def _is_here(value: str) -> bool:
    import os
    try:
        return os.path.exists(os.path.expanduser(value))
    except (OSError, ValueError):
        return False


def _is_folder(value: str) -> bool:
    import os
    return value.startswith(("/", "~", "./", "../")) and os.path.isdir(os.path.expanduser(value)) \
        and not value.rstrip("/").endswith(".app")


_ADDRESSED = re.compile(r"\b(?:you|your|yours|yourself|eli|eli's|eli’s)\b"
                        r"|\bself[- ]?(?:updat|improv|test|patch|repair|upgrad|fix|heal|maintenan|analy[sz]|report)\w*", re.I)
_ASKING_FRAME = re.compile(
    r"\b(?:can|could|would|will|won'?t)\s+you\b(?:\s+(?:please|kindly|just|maybe|possibly|now|also|quickly))*"
    r"|\b(?:do|did|does|would|could|can)\s+you\s+(?:(?:please|just|actually|really|even|ever|happen\s+to)\s+)*"
    r"(?:think|know|reckon|believe|suppose|guess|feel|mind)\b"
    r"|\bi(?:'d|\s+would)\s+(?:like|love)\s+(?:you|for\s+you)\s+to\b|\bi\s+(?:want|need)\s+you\s+to\b"
    r"|\b(?:thank|thanks)\s+you\b|\bare\s+you\s+able\s+to\b",
    re.I)
_SOURCE_PATH = re.compile(r"(?:^|[\s\"'(\[])(?:\./)?eli/[\w./-]+|\b([\w-]+)\.py\b", re.I)
_IDENTIFIER = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b", re.I)
_ELI_SOURCE_NAMES: Optional[frozenset] = None


def _eli_source_names() -> frozenset:
    """The names of ELI's own source files, without ".py"."""
    global _ELI_SOURCE_NAMES
    if _ELI_SOURCE_NAMES is None:
        try:
            from pathlib import Path
            root = Path(__file__).resolve().parents[1]
            _ELI_SOURCE_NAMES = frozenset(p.stem.lower() for p in root.rglob("*.py") if p.stem != "__init__")
        except Exception:
            _ELI_SOURCE_NAMES = frozenset()
    return _ELI_SOURCE_NAMES


def names_eli(text: Any) -> bool:
    """Whether a message names ELI as what it is about: "your", "you" (past the frame that asks
    something of ELI: "can you", "do you know"), "ELI", or one of ELI's own source files
    ("route_contracts", "eli/core/paths.py", "executor_enhanced.py")."""
    said = _ASKING_FRAME.sub(" ", str(text or ""))
    if _ADDRESSED.search(said):
        return True
    names = _eli_source_names()
    for m in _SOURCE_PATH.finditer(said):
        if m.group(1) is None or m.group(1).lower() in names:
            return True
    return any(m.group(0).lower() in names for m in _IDENTIFIER.finditer(said))


def asks_about_eli(text: Any) -> bool:
    """Whether a question is about ELI itself, for the rules of ELI's diagnostic reports: ELI is named
    in it (`names_eli`), or it is about ELI's own doing (self_claims.about_eli, which also reads what
    ELI just did). "how many memories can a human brain hold" is about the world."""
    if names_eli(text):
        return True
    try:
        from eli.cognition import self_claims
        reader = getattr(self_claims, "about_eli", None)
        return bool(reader(text)) if callable(reader) else False
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        return False


_DONE_YOU = re.compile(
    r"^\s*(?:(?:so|and|but|wait|well|ok|okay|hey|eli|hold on|sorry)[,\s]+)*"
    r"(?:did|didn'?t|have|haven'?t|has|hasn'?t|had|hadn'?t|were|weren'?t|was|wasn'?t)\s+(?:you|eli)\b(?!\s+(?:to|got\s+to)\b)",
    re.I)
_DONE_OTHER = re.compile(
    r"^\s*(?:(?:so|and|but|wait|well|ok|okay|hey|eli|hold on|sorry)[,\s]+)*"
    r"(?:did|didn'?t|has|hasn'?t|had|hadn'?t|were|weren'?t|was|wasn'?t)\s+(?:it|that|this|they|those|these|the\b)",
    re.I)


def asks_what_was_done(text: Any) -> bool:
    """Whether a message only asks whether something was done, every sentence of it."""
    from eli.runtime.command_splitter import sentences
    parts = sentences(str(text or ""))
    return bool(parts) and all(
        _DONE_YOU.match(part) or (_DONE_OTHER.match(part) and part.rstrip(" )\"'’”").endswith("?"))
        for part in parts)


_USERS_NAME = re.compile(
    r"\bmy\s+(?:(?:first|full|last|real|preferred|user)\s+)?name\b|\bwhat\s+(?:you\s+)?call\s+me\b"
    r"|\bwho\s+i\s+am\b|\bthe\s+user'?s\s+name\b", re.I)
_NAME_SOURCE = re.compile(
    r"\bhow\s+(?:do|did|does)\s+you\s+know\b|\bwhere\b[^.?!]*\b(?:files?|located|stored|saved|kept|comes?\s+from|"
    r"get|got|learn\w*|find|found|read)\b|\bwhich\s+(?:files?|database|db|table|store)\b|\bwhere\s+(?:does|did)\b",
    re.I)


def asks_where_the_name_comes_from(text: Any) -> bool:
    """Whether a message asks where ELI's knowledge of the user's name comes from."""
    said = str(text or "")
    return bool(_USERS_NAME.search(said) and _NAME_SOURCE.search(said))


_ASKS_MY_NAME = re.compile(r"\b(?:what is my name|what'?s my name|do you know my name)\b")
_ASKS_MY_NAME_ALONE = re.compile(r"\s*(?:and|but|so|ok|okay|well|hmm?)?[,\s]*(?:what(?:'s| is| about)?\s+)?my name\s*\??\s*")
_ASKS_WHO_I_AM = re.compile(
    r"\b(?:who am i|do you know who i am|you do not know who i am|you don'?t know who i am|don'?t you know who i am"
    r"|you have no idea who i am|what do you remember of me)\b|^(?:(?:show|tell) me |what(?:'s| is) )?my (?:persona|ethos)$")
_ASKS_IF_KNOWN = re.compile(r"\b(?:do you know me|do you remember me|don'?t you know me|you don'?t know me)\b")
_ASKS_FOR_THE_REPORT = re.compile(
    r"\b(?:show user info|user info report|profile report|dump (?:my )?(?:user )?(?:profile|info|memory)"
    r"|show (?:my|the) stored memor(?:y|ies)(?: about me)?|what do you know from memory)\b")
_REMAKE = re.compile(r"\b(?:refresh|rebuild|update|regenerate|redo)\b")


def identity_scope(text: Any) -> str:
    """Which part of who the user is a question asks for: "name_only", "memory_presence_only" (whether
    ELI knows them at all) or "identity_only"."""
    low = re.sub(r"\s+", " ", _low(text)).strip(" .,!?:;")
    if _ASKS_MY_NAME.search(low) or _ASKS_MY_NAME_ALONE.fullmatch(low):
        return "name_only"
    if re.search(r"\b(?:who am i|who i am)\b", low):
        return "identity_only"
    if _ASKS_IF_KNOWN.search(low):
        return "memory_presence_only"
    return "identity_only"


def identity_question(text: Any) -> Optional[Dict[str, Any]]:
    """{"action", "args", "matched_by"} for a question about who the user is, else None: the report
    of what ELI keeps on them ("show user info", "dump my profile") is USER_INFO_REPORT; who they are,
    their name, or whether ELI knows them is USER_IDENTITY_SUMMARY with its identity_scope."""
    low = re.sub(r"\s+", " ", _low(text)).strip(" .,!?:;")
    if _ASKS_FOR_THE_REPORT.search(low):
        if _REMAKE.search(low):
            return None
        return {"action": "USER_INFO_REPORT", "args": {"reason": "identity_query"},
                "matched_by": "identity.user_info.report"}
    if (_ASKS_MY_NAME.search(low) or _ASKS_MY_NAME_ALONE.fullmatch(low) or _ASKS_WHO_I_AM.search(low)
            or _ASKS_IF_KNOWN.search(low)):
        return {"action": "USER_IDENTITY_SUMMARY", "args": {"question": str(text or ""),
                                                            "identity_scope": identity_scope(text)},
                "matched_by": "identity.final_user_summary"}
    return None


__all__ += ["TARGET_ARGS", "is_command", "changes_something", "has_what_it_needs", "fits", "cannot_take",
            "on_this_machine",
            "does_work", "names_eli", "asks_about_eli", "asks_what_was_done", "asks_where_the_name_comes_from",
            "identity_question", "identity_scope"]
