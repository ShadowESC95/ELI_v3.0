"""
eli/runtime/pending_proposal.py
================================
What ELI's last reply left open, so the user's next message can be read against it.

Five things can be open:

- steps ELI offered ("Want me to set a reminder?", a numbered list followed by "shall I go
  ahead with these?"). Each is either an action the router has a rule for, or a task ELI does
  by writing (explain, draft, compare, plan). "yes", "do 1-3", "the second one" run them.
- a shell command the reply gave (eli.runtime.shell_followup): "yes", "run it" or the chat's Run button runs
  it, and one that can't be put back waits for "confirm".
- a question ELI asked. A short reply is its answer; the engine tells the model so.
- a detail an action asked for ("When is it?"). The reply completes the original request.
- what an action's result listed (headlines, search results, notes, files), with how to go
  further into one of them (follow_up_on). A listing is kept apart from offered steps, so "yes"
  never opens every headline, and it outlives replies that list nothing new.

Distinct from runtime.grounded_remediation (which handles "install X?" repair offers).

State is one JSON file per conversation (the user and session of the turn, _conversation()),
replaced by every reply except for its listing, with a time limit. What ELI offers outside any
turn is kept in a slot of its own, which only the desktop conversation reads.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

# How long an offer stays open; every reply replaces it, and reading a long answer takes time.
_TTL_SECONDS = 1800.0


_DESKTOP = "\x1f"          # the desktop's own conversation: no user and no session given
_ELIS_OWN = "proactive"     # what ELI offered outside any turn


def _conversation() -> str:
    """Whose open offer a read or write is about: the user and session of the turn running in this
    context (an API caller's; the desktop's own when neither is given); outside any turn, ELI's own."""
    from eli.kernel import request_context as rc
    if rc.turn_facts_var.get() is None:
        return _ELIS_OWN
    return f"{rc.user_id_var.get() or ''}\x1f{rc.session_id_var.get() or ''}"


def _path() -> Path:
    """This conversation's file."""
    return _path_of(_conversation())


def _path_of(key: str) -> Path:
    try:
        from eli.core.paths import get_paths
        base = Path(get_paths().artifacts_dir) / "runtime"
    except Exception:
        base = Path(__file__).resolve().parents[2] / "artifacts" / "runtime"
    base.mkdir(parents=True, exist_ok=True)
    if key == _DESKTOP:
        return base / "pending_proposal.json"        # where the desktop's has always been kept
    import hashlib
    own = base / "pending_proposals"
    own.mkdir(parents=True, exist_ok=True)
    return own / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".json")


def _turn() -> tuple:
    """The turn running in this context: its request id and when it began, on the wall clock (its start
    is kept as a process clock reading; the record outlives the process). Outside a turn, now."""
    from eli.kernel import request_context as rc
    facts = rc.turn_facts_var.get()
    facts = facts if isinstance(facts, dict) else {}
    t0 = facts.get("t0")
    began = time.time() - max(0.0, time.perf_counter() - float(t0)) if isinstance(t0, (int, float)) else time.time()
    return str(facts.get("request_id") or ""), began


def _left_by_a_later_turn() -> bool:
    """Whether what is open was left by a turn that began after this one. A reply that comes late (its
    action ran on while the user went on to the next thing) leaves that as it is: "play X" asked "Spotify
    or YouTube?" while an earlier "play Y" ran on, and when that one finished its reply closed the
    question, so the answer "spotify" went to chat."""
    stored = _read(_path()) or {}
    request, began = _turn()
    if not stored.get("turn") or (request and stored.get("request") == request):
        return False
    return float(stored.get("turn") or 0.0) > began


def set_pending_proposal(command: str, summary: str = "", *, items: Optional[List[Dict[str, Any]]] = None,
                         from_reply: bool = False, question: str = "",
                         awaiting: Optional[Dict[str, Any]] = None,
                         listed: Optional[Dict[str, Any]] = None, written: str = "") -> None:
    """Record what ELI's reply left open. `command` is the phrase to re-route if the user
    affirms (e.g. "set a reminder for the puffin cove premiere"); `items` is every step it
    offered, each with the number it was listed under; `question` is the question the reply
    ended on; `awaiting` is {"command", "action"} when an action asked for a missing detail;
    `listed` is what an action's result listed (see listing()). Without `listed`, the listing
    already open is kept. `written` is the reply itself, kept when a step offers to save what it wrote.

    An action that asks for confirmation (forgetting memories) sets its own proposal; that one
    is marked on the turn so the capture of the reply text does not wipe it. What a reply leaves open
    (`from_reply`) never replaces what a turn that began after it left open (_left_by_a_later_turn);
    an action's own question is always kept: it is the last thing asked."""
    if from_reply and _left_by_a_later_turn():
        log.debug("[PENDING_PROPOSAL] kept what a later turn left open; this reply came after it")
        return
    command = (command or "").strip()
    items = [dict(i) for i in (items or []) if isinstance(i, dict) and i.get("command")]
    if not command:
        first = next((i for i in items if i.get("kind") not in ("task", "goal", "shell")), None)
        command = str(first["command"]).strip() if first else ""
    question = " ".join(str(question or "").split())[:400]
    awaiting = dict(awaiting) if isinstance(awaiting, dict) and awaiting.get("command") else None
    listed = listing(listed) if listed is not None else _current_listing()
    if not (command or items or question or awaiting or listed):
        return
    try:
        _retire_elis_own()
        request, began = _turn()
        _path().write_text(
            json.dumps({"command": command, "summary": summary or command, "ts": time.time(),
                        "turn": began, "request": request,
                        "items": items, "question": question, "awaiting": awaiting,
                        "listed": listed,
                        # the reply, when a step offers to save what it wrote ("Want me to save it to ~/x.md?")
                        "written": written if any(destination(i["command"]) for i in items) else ""}),
            encoding="utf-8",
        )
        log.debug("[PENDING_PROPOSAL] stored: %r%s%s%s", (command or question or (items[0]["command"] if items else ""))[:120],
                  f" ({len(items)} steps)" if len(items) > 1 else "", " (awaiting a detail)" if awaiting else "",
                  " (a listing)" if listed and not (command or question) else "")
        if not from_reply:
            from eli.kernel.request_context import note_turn_fact
            note_turn_fact("proposal_set_by_action", True)
    except Exception as e:
        log.debug("[PENDING_PROPOSAL] store failed: %s", e)


def _read(p: Path) -> Optional[Dict[str, Any]]:
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _stored() -> Optional[Dict[str, Any]]:
    """This conversation's open state. The desktop conversation also sees what ELI offered outside a
    turn, when that is the newer: it was the last thing ELI said there."""
    data = _read(_path())
    if _conversation() == _DESKTOP:
        own = _read(_path_of(_ELIS_OWN))
        if own and not _lapsed(own.get("ts")) and float(own.get("ts") or 0) > float((data or {}).get("ts") or 0):
            return dict(own, listed=(data or {}).get("listed"))
    return data


def _retire_elis_own() -> None:
    """A desktop reply after ELI's own offer answers or passes it by."""
    if _conversation() == _DESKTOP:
        try:
            _path_of(_ELIS_OWN).unlink(missing_ok=True)
        except OSError:
            log.debug("could not retire ELI's own offer", exc_info=True)


def _lapsed(ts: Any) -> bool:
    return time.time() - float(ts or 0) > _TTL_SECONDS


def _current_listing() -> Optional[Dict[str, Any]]:
    """The listing still open, or None. It keeps the time it was listed, not the last reply's."""
    listed = (_stored() or {}).get("listed")
    if not isinstance(listed, dict) or _lapsed(listed.get("ts")):
        return None
    return listed


def get_follow_up() -> Optional[Dict[str, Any]]:
    """Everything still open (steps, a question, a detail asked for, a listing), or None."""
    data = _stored()
    if data is None:
        return None
    listed = _current_listing()
    if _lapsed(data.get("ts")):
        # What the last reply offered or asked has lapsed; a listing keeps its own time.
        if not listed:
            clear_pending_proposal()
            return None
        data = {"command": "", "summary": "", "ts": data.get("ts"), "items": [],
                "question": "", "awaiting": None}
    data["listed"] = listed
    if not (data.get("command") or data.get("items") or data.get("question") or data.get("awaiting")
            or listed):
        return None
    return data


def has_a_reader() -> bool:
    """Whether what ELI left open has a reader of its own for the user's next message: an offer to agree to, a detail
    an action asked for, or a listing to go further into. A question a reply only closed on ("what's next?", "how
    can I help?") has none: the answer to it is conversation."""
    data = get_follow_up()
    return bool(data and (data.get("command") or data.get("items") or data.get("awaiting") or data.get("listed")))


def get_pending_proposal() -> Optional[Dict[str, Any]]:
    """Return the live pending proposal dict, or None if absent/expired or it offers no command."""
    data = get_follow_up()
    return data if data and data.get("command") else None


def clear_pending_proposal(*, from_reply: bool = False) -> None:
    """Close what the last reply offered or asked. A listing stays until the next replaces it. A reply
    that offers nothing (`from_reply`) closes nothing a turn that began after it left open."""
    if from_reply and _left_by_a_later_turn():
        log.debug("[PENDING_PROPOSAL] kept what a later turn left open; this reply came after it")
        return
    try:
        listed = _current_listing()
        _retire_elis_own()
        p = _path()
        if listed:
            request, began = _turn()
            p.write_text(json.dumps({"command": "", "summary": "", "ts": time.time(), "turn": began,
                                     "request": request, "items": [],
                                     "question": "", "awaiting": None, "listed": listed}),
                         encoding="utf-8")
        elif p.exists():
            p.unlink()
    except Exception:
        log.debug("suppressed exception", exc_info=True)


# What a result listed: `listed` items and a `follow_up` declared as an action and its arguments, never a phrase.

_MAX_LISTED = 20


def listing(raw: Any) -> Optional[Dict[str, Any]]:
    """A result's listing in the stored shape: {"action", "items", "follow_up", "ts"}, or None
    when it lists nothing usable or does not say how to follow one up."""
    if not isinstance(raw, dict):
        return None
    follow = raw.get("follow_up")
    if not (isinstance(follow, dict) and follow.get("action") and follow.get("arg")):
        return None
    items: List[Dict[str, Any]] = []
    for item in raw.get("items") or []:
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            continue
        entry: Dict[str, Any] = {"n": len(items) + 1, "title": " ".join(str(item["title"]).split())[:300]}
        for key in ("ref", "summary", "source"):
            if str(item.get(key) or "").strip():
                entry[key] = " ".join(str(item[key]).split())[:600]
        items.append(entry)
        if len(items) >= _MAX_LISTED:
            break
    if not items:
        return None
    return {
        "action": str(raw.get("action") or "").upper(),
        "items": items,
        "follow_up": {"action": str(follow["action"]).upper(), "arg": str(follow["arg"]),
                      "field": str(follow.get("field") or "title"),
                      "args": dict(follow.get("args") or {})},
        "ts": float(raw.get("ts") or time.time()),
    }


# Offer extraction from an ELI response: the proposed command phrase, or "".
import re as _re

# Strong offer stems; question form is enforced per sentence by the caller, and the phrase stops at the first clause boundary.
_STRONG_OFFER_RE = _re.compile(
    r"\b(?:want me to|shall i|should i|would you like me to|do you want me to|do you need me to|need me to|"
    r"like me to|how about i|why don'?t i|would it help if i)\s+"
    r"(.+?)(?:[.?!]|,| or |$)",
    _re.I,
)

# An offer made as a statement ("let me know if you'd like me to draft it"): "yes" can only answer it.
_STATED_OFFER_RE = _re.compile(
    r"\b(?:let me know if you(?:'d| would)? (?:like|want|need) me to|"
    r"if you(?:'d| would)? (?:like|want|prefer)(?: me to)?,?\s+i(?: can| could| will|'ll)|"
    r"(?:just )?say the word and i(?:'ll| will| can))\s+(?P<a>.+?)(?:[.!]|,| or |$)"
    r"|\b(?:i (?:can|could)(?: also)?|i(?:'ll| will)|i(?:'d| would) be (?:happy|glad|pleased) to|happy to|glad to)\s+(?P<b>.+?)"
    r"\s+if you(?:'d| would)? (?:like|want)(?: me to)?\b",
    _re.I,
)
# "Can I help with anything else?" offers nothing in particular: there is nothing to carry out.
_VACUOUS_OFFER = _re.compile(
    r"^(?:help|assist|do)(?: you)?(?: with| on)?(?: anything| something)?(?: else| further| more)?$"
    r"|\banything else\b|\bsomething else\b", _re.I)

# Weak declarative stems ("I can ...", "I'll ...") are an offer only when their own clause ends with "?".
_WEAK_OFFER_RE = _re.compile(
    r"\b(?:i can|i could|i'?ll|i'd be happy to|happy to)\s+([^,;?!.]+)\?",
    _re.I,
)

# A queued action phrase is short and imperative; a runaway capture is prose.
_MAX_PROPOSAL_WORDS = 12

# Sentence boundaries, so question form is judged per sentence.
_SENTENCES_RE = _re.compile(r"(?<=[.!?])\s+")

# Phrases that are conversational, not real actions worth queuing.
_NON_ACTION = _re.compile(
    r"^(help|assist|explain|tell you|let you know|clarify|answer|continue|"
    r"keep going|elaborate|go on|see|check back|be here|appreciate|understand|"
    r"remember|think|know|be honest|admit|note|"
    # Grounded remediation owns "Would you like me to download/install it?".
    r"download/?install(?:\s+it)?|install it|download it)\b",
    _re.I,
)


def extract_proposal(response_text: str) -> str:
    """Pull the first concrete actionable offer out of an ELI reply, if any.

    Only genuine offers the user can affirm are returned: question-form "want me
    to …" / "shall I …", or a declarative "I can/I'll …" clause that is itself a
    question. Declarative narrative is never treated as a queued action."""
    text = (response_text or "").strip()
    if not text:
        return ""
    for sentence in _SENTENCES_RE.split(text):
        sentence = sentence.strip()
        # Only a question can be answered "yes"; a declarative with an offer stem is ELI describing.
        if not sentence.endswith("?"):
            continue
        m = _STRONG_OFFER_RE.search(sentence) or _WEAK_OFFER_RE.search(sentence)
        if not m:
            continue
        phrase = " ".join(m.group(1).split()).strip(" .,;:")
        if not phrase or len(phrase) < 3:
            continue
        if len(phrase.split()) > _MAX_PROPOSAL_WORDS:
            continue
        if _NON_ACTION.match(phrase):
            continue
        return phrase
    return ""


# Every step a reply offers

_FENCED = _re.compile(r"```[^\n`]*\n(.*?)```", _re.S)
_LIST_MARK = _re.compile(r"^(?P<indent>\s*)(?:(?P<n>\d{1,2})[.)]|[-*•])\s+")
_BOLD_LEAD = _re.compile(r"^\*\*([^*\n]{1,80})\*\*\s*(.*)$")
_PLAIN_LABEL = _re.compile(r"^[A-Z][\w '&/-]{1,40}:\s+(?=[A-Z])")
_COMMIT_LEAD = _re.compile(
    r"^(?:(?:for thoroughness|first(?:ly)?|then|next|also|finally|to help(?: you)?(?: with this)?)[,:]?\s+)?"
    r"(?:i'?ll|i will|i can|i could|let'?s|let me|we'?ll|we can|consider|you (?:can|could|might))\b", _re.I)
_MAX_ITEMS = 8
# A list item is a step when it says what to do; a field and its value, a dated record or a named thing is not.
_FIELD_LINE = _re.compile(r"^(?:[a-z][a-z0-9_ ]{0,30}:\s+\S|\[[^\]]{1,40}\]\s|`[^`]+`(?:\s*(?:,|and|or)\s*`[^`]+`)*\s*[:—–-]\s)",
                          _re.I)
_DESCRIBES = _re.compile(
    r"^(?:i(?!'ll\b|\s+will\b|\s+can\b|\s+could\b)\b|i'm|i've|i'd|my|me|we(?!'ll\b|\s+can\b)\b|our|you|"
    r"your|it|its|it's|this|that|these|those|there|here|a|an|the|since|if|when|while|because|"
    r"as|so|but|and|or|which|what|why|how|who|maybe|perhaps)\b", _re.I)
# Never run because ELI offered it: these change ELI or the system and need the user's own words.
_NOT_OFFERABLE = frozenset((
    "CHAT", "UNKNOWN", "NOOP", "MULTI_COMMAND", "SEQUENCE", "TIME", "DATE", "GET_TIME", "GET_DATE",
    "SELF_REPORT", "RUNTIME_STATUS", "ROUTING_FAULT_EXPLAIN", "DETERMINISTIC_INTROSPECTION", "MEMORY_STATUS",
    "PERSONAL_MEMORY_SUMMARY", "USER_IDENTITY_SUMMARY", "EXPLAIN_MEMORY_RUNTIME", "EXPLAIN_COGNITION_RUNTIME",
    "AWARENESS_STATUS", "META_DIAGNOSTIC", "SELF_ANALYZE", "RUNTIME_AUDIT", "REASONING_MODE_STATUS",
    "EXPLAIN_ALL_REASONING_MODES", "CAPABILITY", "CAPABILITY_STATUS", "LIST_CAPABILITIES", "HABIT_STATUS",
    "ORCHESTRATION_STATUS", "EXAMINE_CODE", "FILE_AUDIT", "HELP", "PERSONAL_MEMORY_DEEP_EXPLAIN",
))
# An offer that points at what was just listed rather than naming a thing of its own.
_REFERS_BACK = _re.compile(
    r"\b(?:these|those|them|that|this|it|any of|either|both|all of|one of|the above|the following|each)\b", _re.I)
_BARE_GO_AHEAD = _re.compile(
    r"^(?:proceed|go ahead|continue|carry on|go on|start|begin|get started|do (?:that|so|it|this)|help)\b", _re.I)
_WHICH_ONE = _re.compile(
    r"\b(?:which (?:one|of (?:these|those|them)|option|would|should)|shall we|should we)\b", _re.I)
# Grounded remediation owns "Would you like me to download/install it?".
_REMEDIATION = _re.compile(r"^(?:download/?install(?:\s+it)?|install it|download it)\b", _re.I)


# A question that only asks for a go-ahead ("Deal?"): a "yes" agrees to what the reply said it would do.
_GO_AHEAD_TAG = _re.compile(
    r"^\W*(?:deal|ok(?:ay)?|alright|sound(?:s)?\s+(?:good|ok(?:ay)?|fair|right)|agreed|happy\s+with\s+that|"
    r"does\s+that\s+(?:sound|work)(?:\s+(?:good|ok(?:ay)?|for\s+you))?|(?:is\s+)?that\s+ok(?:ay)?|"
    r"(?:does\s+that\s+)?work\s+for\s+you|shall\s+(?:i|we)(?:\s+go\s+ahead)?|go\s+ahead)\W*\?\W*$", _re.I)

_NOT_AN_ACTION = ("", "CHAT", "UNKNOWN", "NOOP")
# Things only an action can reach: a task needing one with no action is not something ELI can do by writing.
_NEEDS_THE_MACHINE = _re.compile(
    r"\b(?:logs?|log\s+files?|terminal|console|stdout|stderr|shell|command\s+line|traceback|stack\s+trace|"
    r"files?|folders?|director(?:y|ies)|disk|drives?|partitions?|process(?:es)?|services?|daemons?|registry|"
    r"database|screen|screenshot|window|browser|tabs?|network|ports?|devices?|sensors?|"
    r"camera|microphone|clipboard|downloads?|installed|packages?|drivers?)\b", _re.I)
# A line that introduces a list as what ELI offers to do; its items are steps.
_OFFERS_THE_LIST = _re.compile(
    r"\b(?:i|we)\s+(?:can|could|will)\b|\bi['’]ll\b|\blet\s+me\b|\boptions?\b|\bnext\s+steps?\b", _re.I)
# A question the user is meant to answer: an offer, a question about what to do or a detail, or one asked outright.
_ASKS_THE_USER = _re.compile(
    r"^\W*(?:what|which|when|where|who|whom|whose|how|why)\b"
    r"|^\W*(?:do|did|does|would|could|can|should|shall|will|are|were|is|was|have|has)\s+(?:you|i|we|that|this|it)\b",
    _re.I)


def asks_the_user(sentence: str) -> bool:
    """Whether a reply's closing question asks the user for a decision or a detail."""
    s = str(sentence or "").strip()
    return bool(s.endswith("?") and (_ASKS_THE_USER.search(s) or _STRONG_OFFER_RE.search(s)
                                     or _WEAK_OFFER_RE.search(s) or _GO_AHEAD_TAG.match(s)))
# A compound of several commands is never taken from ELI's own question.
_NOT_FROM_A_QUESTION = frozenset(("MULTI_COMMAND", "SEQUENCE"))
# A wh-question asks for a choice or a detail; "yes" does not answer it.
_WH_BEFORE_OFFER = _re.compile(
    r"\b(?:which|what|how|when|where|who|whom|whose|why)\b[^?]*?"
    r"\b(?:want me to|shall i|should i|would you like me to|do you want me to|do you need me to|need me to|"
    r"like me to|how about i|why don'?t i|would it help if i|i can|i could|i'?ll)\b", _re.I)


def _explicit_only(action: str) -> bool:
    try:
        from eli.cognition.llm_intent import _EXPLICIT_ONLY_ACTIONS
        return str(action or "").upper() in _EXPLICIT_ONLY_ACTIONS
    except Exception:
        return True


def _offerable(action: str) -> bool:
    act = str(action or "").upper()
    return bool(act) and act not in _NOT_OFFERABLE and not _explicit_only(act)


def _route_of(phrase: str) -> Dict[str, Any]:
    """What the router's own rules make of a phrase."""
    try:
        from eli.execution.router_enhanced import route
        return route(phrase) or {}
    except Exception:
        log.debug("[PENDING_PROPOSAL] route probe failed", exc_info=True)
        return {}


def _routed(phrase: str) -> Optional[Dict[str, Any]]:
    """The action the router's own rules give this phrase, if it is one ELI may offer."""
    got = _route_of(phrase)
    return got if _offerable(got.get("action")) else None


def _unlabel(text: str) -> tuple:
    """(what the line says, its label). "**Schedule check**: look at the calendar" says the
    second part; "**Draft the abstract**" on its own is only a label, and may be the step."""
    text = str(text or "").strip()
    m = _BOLD_LEAD.match(text)
    if m:
        head, rest = m.group(1).strip(), m.group(2).strip()
        if not rest or rest in (":", "-", "–", "—"):
            return "", head
        if rest[0] in ":-–—":
            return rest.lstrip(":-–— ").strip(), head
        return f"{head} {rest}".strip(), ""
    return _PLAIN_LABEL.sub("", text), ""


_OBJECT_YOU = _re.compile(
    r"\b(for|to|with|through|give|show|tell|send|walk|help|remind|take|bring|get|teach|guide|ask|email|message|"
    r"update|keep|write|draft|find|make|build|talk|point|fill|let)\s+you\b", _re.I)


# A name in Markdown emphasis ("*The Long Road*", "**Harbour Bells**") is the name.
_EMPHASIS = _re.compile(r"(?<!\w)(\*{1,2}|_{1,2})(?=\S)([^*_\n]+?)(?<=\S)\1(?!\w)")
# "have Spotify queue up X", "get Firefox to open the page": the act, done in the app named.
_CAUSATIVE = _re.compile(r"^(?:have|get|make)\s+(?P<app>[A-Z][\w.&'-]*(?:\s+[A-Z][\w.&'-]*){0,2})\s+(?:to\s+)?(?P<act>\S.*)$")
# "again" in ELI's offer points back at the conversation; the request it stands for is the act itself.
_AGAIN_AT_END = _re.compile(r"\s+(?:again|once\s+more|one\s+more\s+time)$", _re.I)


def _as_request(text: str) -> str:
    """ELI's offer in the user's voice: "walk you through your options" is "walk me through my
    options" when the user is the one asking for it, and "have Spotify queue up *The Long Road*
    again" is "queue up The Long Road on Spotify"."""
    out = _COMMIT_LEAD.sub("", str(text or "").strip(), count=1).strip() or str(text or "").strip()
    out = _AGAIN_AT_END.sub("", _EMPHASIS.sub(r"\2", out).strip(" .,;:")).strip()
    done_by = _CAUSATIVE.match(out)
    if done_by:
        out = f"{done_by.group('act').strip()} on {done_by.group('app')}"
    out = _OBJECT_YOU.sub(lambda m: f"{m.group(1)} me", out)
    out = _re.sub(r"\byourself\b", "myself", out, flags=_re.I)
    out = _re.sub(r"\byours\b", "mine", out, flags=_re.I)
    out = _re.sub(r"\byour\b", "my", out, flags=_re.I)
    return out.strip(" .,;:")


def read_reply(response_text: str, *, offers_only: bool = False) -> Dict[str, Any]:
    """What a reply leaves open: {"items": [...], "question": str}.

    An item is a step ELI offered. kind "action": the router has a rule for it and it runs
    through the executor. kind "task": ELI does it by writing (explain, draft, compare), so it
    is carried out by a turn of its own whose message is the task. Each keeps the number it was
    listed under, so "do 2 and 3" can pick.

    A step with an action is kept where ELI offers it or says it will do it ("I'll check the
    calendar"); a list item only when the reply's question points at the list ("Shall I go ahead
    with any of these?"): a line of a description the router could route ("`tools/`: web search,
    files") is not a step. A task is kept only where ELI asked for a go-ahead: its own offer ("Want
    me to walk you through it?"), or the items of a list its question points at, and only when ELI
    can do it by writing: one that needs something on the machine (_NEEDS_THE_MACHINE) has no
    action to do it. A list of facts followed by an unrelated offer is not a set of tasks.
    kind "explicit": ELI offered something that changes ELI or the system. A "yes" never runs
    those and never has the model pretend to; the user is told the words to say.
    kind "shell": a command the reply gave (shell_followup.proposed). What is inside a code block is
    never a step of its own.

    `offers_only` is for the result of an action: "I'll remind you at 19:00" there reports what
    was done, so only a question counts as an offer.

    `question` is the question the reply ends on, when it asks the user something (asks_the_user)."""
    cands: List[Dict[str, Any]] = []
    points_back = False
    number: Optional[int] = None
    last_sentence = ""
    offer_q = 0          # the offers the reply asks about, counted: a "yes" answers the last
    # Stored replies have their blank lines closed up, so list items are split back out; patterns use the plain apostrophe.
    laid_out = _re.sub(r"(?<=[:.!?])[ \t]+(?=\d{1,2}[.)][ \t]+\S)", "\n",
                       _FENCED.sub("\n", str(response_text or "")).replace("’", "'"))
    for line in laid_out.splitlines():
        if not line.strip():
            continue
        mark = _LIST_MARK.match(line)
        if not mark and line.rstrip().endswith(":") and _OFFERS_THE_LIST.search(line):
            points_back = True    # the list below is what ELI offers to do
        if mark:
            if mark.group("n") and not mark.group("indent"):
                number = int(mark.group("n"))
        elif not line.startswith((" ", "\t")):
            number = None  # back to prose: no longer under a numbered item
        body, label = _unlabel(_LIST_MARK.sub("", line).strip())
        if label and not body and mark:
            cands.append({"n": number, "text": label, "src": "label"})
        first = True
        for sentence in _SENTENCES_RE.split(body):
            # a list flattened onto one line leaves its dashes and labels inside the sentence
            inline = bool(_re.match(r"\s*[-*•]\s+", sentence))
            sentence, inner = _unlabel(sentence.strip().lstrip("-*• ").strip())
            named = (label if first else "") or inner
            first_of_line, first = first, False
            if sentence:
                last_sentence = sentence
            if len(sentence) < 8:
                continue
            if sentence.endswith("?"):
                if mark and not first_of_line:
                    number = None      # a question after a list item's own sentence closes the list
                m = _STRONG_OFFER_RE.search(sentence) or _WEAK_OFFER_RE.search(sentence)
                if _WH_BEFORE_OFFER.search(sentence) or (not m and _WHICH_ONE.search(sentence)):
                    points_back = points_back or bool(_WHICH_ONE.search(sentence))
                elif m:
                    offer_q += 1
                    phrase = " ".join(m.group(1).split()).strip(" .,;:")
                    if phrase and not _REMEDIATION.match(phrase) and not _VACUOUS_OFFER.search(phrase):
                        cands.append({"n": number, "text": phrase, "src": "offer", "said": sentence, "q": offer_q})
            elif _STATED_OFFER_RE.search(sentence):
                st = _STATED_OFFER_RE.search(sentence)
                phrase = " ".join((st.group("a") or st.group("b") or "").split()).strip(" .,;:")
                if phrase and not _REMEDIATION.match(phrase) and not _VACUOUS_OFFER.search(phrase):
                    cands.append({"n": None, "text": phrase, "src": "offer", "said": sentence})
            elif (not offers_only and (mark or inline) and not _DESCRIBES.match(sentence.lstrip("*_ "))
                  and not _FIELD_LINE.match(sentence)):
                cands.append({"n": number, "text": sentence.rstrip(".! "), "src": "list", "said": sentence,
                              "label": named})
            elif not offers_only and _COMMIT_LEAD.match(sentence):
                cands.append({"n": number, "text": sentence.rstrip(".! "), "src": "said", "said": sentence})

    if _GO_AHEAD_TAG.match(last_sentence):
        # "I'll draft the patch ... Deal?": what it said it would do is what it asked about
        for c in cands:
            plain = _re.sub(r"^(?:\W*\w+[,:]\s+)?(?:i['’]ll|i\s+will|i\s+can|i\s+could|let['’]?s|let\s+me|we['’]ll|we\s+can)\s+",
                            "", c["text"], flags=_re.I)
            if c["src"] == "said" and not _NON_ACTION.match(plain):
                c["src"] = "offer"
                c["text"] = _re.sub(r"^(?:\W*\w+[,:]\s+)?(?:i['’]ll|i\s+will|i\s+can|i\s+could|let['’]?s|let\s+me|we['’]ll|we\s+can)\s+",
                                   "", c["text"], flags=_re.I)

    # "Want me to open the website instead? ... Do you want me to inspect the logs instead?": a "yes" answers the
    # later offer, and it ran the first. A numbered step keeps its number to be picked by.
    cands = [c for c in cands if c.get("q") in (None, offer_q) or c["n"] is not None]
    listed = [c for c in cands if c["src"] in ("list", "label")]
    for c in cands:
        if c["src"] == "offer" and listed and (_REFERS_BACK.search(c["text"]) or _BARE_GO_AHEAD.match(c["text"])):
            c["points_back"] = True
            points_back = True

    from eli.runtime import shell_followup as _shell
    items: List[Dict[str, Any]] = _shell.as_offers(_shell.proposed(response_text, labelled=offers_only))
    seen = set()

    def _task(c: Dict[str, Any]) -> None:
        text = c["text"]
        if _NEEDS_THE_MACHINE.search(text) or _NEEDS_THE_MACHINE.search(str(c.get("label") or "")):
            log.debug("[PENDING_PROPOSAL] not kept, no action of ELI's does it: %r", text[:80])
            from eli.kernel.request_context import note_turn_fact
            note_turn_fact("offered_without_action", text[:200])
            return
        if c.get("label") and c["label"].lower() not in text.lower():
            text = f"{c['label']}: {text}"      # "Write the abstract: about 200 words"
        task = _as_request(text)
        key = ("CHAT", _re.sub(r"\W+", " ", task.lower()).strip()[:60])
        if task and key not in seen:
            seen.add(key)
            items.append({"n": c["n"], "command": task, "action": "CHAT", "kind": "task",
                          "said": str(c.get("said") or c["text"])[:300]})

    for c in cands:
        text = c["text"]
        if not text or len(text.split()) > 40:
            continue
        if c["src"] == "said" and _NON_ACTION.match(_as_request(text) or "continue"):
            # ELI saying the two of them will go on talking ("let's continue to work together seamlessly") is nothing to
            # do: read with its lead, "continue" was taken for a request to resume a task
            continue
        asked = c["src"] == "offer"
        if c["src"] == "label" and any(o is not c and o["n"] == c["n"] and o["src"] == "list" for o in cands):
            continue  # the label of a step whose lines say what the step is
        route = {} if (asked and _NON_ACTION.match(text)) else _route_of(text)
        act = str(route.get("action") or "").upper()
        if asked and act in _NOT_AN_ACTION and not _NON_ACTION.match(text):
            # An offer in ELI's own voice routes only as the request it stands for.
            request = _as_request(text)
            again = _route_of(request) if request and request != text else {}
            if _offerable(again.get("action")):
                text, route, act = request, again, str(again["action"]).upper()
        if act in _NOT_AN_ACTION:
            # something ELI does by writing: only where it asked for a go-ahead
            if asked and not c.get("points_back"):
                _task(c)
            elif c["src"] in ("list", "label") and points_back and not offers_only:
                _task(c)
        elif asked and act in ("SHELL_EXEC", "RUN_CMD"):
            # "Want me to run `git status`?": that command, as if it had been given in a block
            line = str((route.get("args") or {}).get("cmd") or "").strip(" `")
            items += [i for i in _shell.as_offers(_shell.proposed(f"```\n{line}\n```"))
                      if not any(i["command"] == had["command"] for had in items)]
        elif _explicit_only(act):
            key = (act, "")
            if asked and key not in seen:
                seen.add(key)
                items.append({"n": c["n"], "command": _as_request(text), "action": act, "kind": "explicit"})
        elif (asked and act not in _NOT_FROM_A_QUESTION) or (
                act not in _NOT_OFFERABLE and (c["src"] not in ("list", "label") or points_back)):
            key = (act, _re.sub(r"\W+", " ", text.lower()).strip()[:60])
            same_read = (act, "") if act in ("LIST_EVENTS", "NEWS_FETCH") else key
            if key in seen or same_read in seen:
                continue
            seen.update((key, same_read))
            items.append({"n": c["n"], "command": text, "action": act, "kind": "action"})
        if len(items) >= _MAX_ITEMS:
            break
    return {"items": items, "question": last_sentence if asks_the_user(last_sentence) else ""}


def actionable_items(response_text: str, *, offers_only: bool = False) -> List[Dict[str, Any]]:
    """The steps in a reply that have a real action behind them (see read_reply)."""
    return [{"n": i["n"], "command": i["command"], "action": i["action"]}
            for i in read_reply(response_text, offers_only=offers_only)["items"] if i["kind"] == "action"]


# The user's reply to it

_CONSENT_WORDS = _re.compile(
    r"\b(?:yes|yeah|yep|yup|aye|sure|ok|okay|alright|please|pls|do|did|go|ahead|proceed|carry|on|it|that|them|those|this|"
    r"all|of|the|both|every|one|ones|steps?|items?|options?|numbers?|i|said|already|told|you|just|then|now|so|and|to|"
    r"through|with|for|me|eli|first|second|third|fourth|fifth|last|three|two|four|five|six|thanks|thank|go|run|"
    r"sounds|good|great|perfect|fine|definitely|absolutely|correct|right|yea|ya|works|would|be|i'd|like|love|confirm|confirmed|"
    r"brilliant|grand|lovely|agreed|deal|let's|lets|if|could|can|will)\b", _re.I)
_CONSENT_CUE = _re.compile(
    r"\b(?:yes|yeah|yep|yup|aye|sure|ok|okay|alright|do|go|proceed|please|definitely|absolutely|agreed|deal|both|confirm|"
    r"confirmed|sounds (?:good|great|fine|perfect|lovely)|that works|works for me|perfect|brilliant|"
    r"i'?d (?:like|love) that|that would be (?:good|great|lovely|perfect)|let'?s do (?:it|that|them|this))\b", _re.I)
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6}
_ASKING = _re.compile(
    r"^(?:what|why|how|when|where|who|which|whose|is|are|was|were|can|could|do|does|did|will|would|should|shall)\b", _re.I)
_PICK_FILLER = _re.compile(
    r"\b(?:the|a|an|one|ones|option|options|number|numbers|item|items|step|steps|first|second|third|fourth|fifth|"
    r"sixth|and|just|only|go|with|for|me|let'?s|i'?ll|take|pick|choose|have|do|please|then|that|this)\b", _re.I)


_ALWAYS = _re.compile(r"\b(?:always|from now on|every time|(?:and )?do(?:n'?t| not) ask(?: me)?(?: about (?:it|that|this))?"
                      r" (?:again|any ?more)|without asking)\b", _re.I)


def says_always(text: str) -> bool:
    """A yes for good: "yes, always", "go on, and don't ask me again"."""
    return bool(_ALWAYS.search(str(text or "").replace("’", "'"))) and is_consent(text)


def is_consent(text: str) -> bool:
    """The message agrees to what was offered and asks for nothing new: "yes please", "I said
    yes already", "YES! DO 1-3", "do it then", "sounds good", "go ahead with all of them"."""
    low = _re.sub(r"\s+", " ", str(text or "").strip().lower())
    low = _re.sub(r"\bwhy not\b", "yes", _ALWAYS.sub("yes", low.replace("’", "'")))
    if not low or len(low.split()) > 12:
        return False
    if not _CONSENT_CUE.search(low):
        return False
    rest = _re.sub(r"[\d\-–,.!?&/+]+", " ", _CONSENT_WORDS.sub(" ", low))
    rest = _re.sub(r"['’][a-z]{0,2}\b", " ", rest)          # what is left of "i'd", "that's", "let's"
    return not rest.strip()


_DECLINE_CUE = _re.compile(
    r"\b(?:no|nope|nah|never\s*mind|no\s+need|not\s+now|don'?t\s+bother|pass|"
    r"i'?m\s+(?:good|fine|ok|okay|alright|all\s+set))\b", _re.I)
_DECLINE_WORDS = _re.compile(
    r"\b(?:no|nope|nah|not|now|never|mind|nevermind|need|thanks|thank|you|ta|cheers|i|am|good|fine|ok|okay|alright|"
    r"all|set|that|it|is|maybe|later|another|time|today|for|leave|forget|skip|don't|dont|bother|pass|worries|problem|"
    r"cool|really|just|anyway|though|eli|mate|man|dude|bro|buddy|bud|pal|sir)\b", _re.I)


def declines(text: str) -> bool:
    """The message turns down what was offered and asks for nothing new: "no thank you", "no, I'm good",
    "nah, maybe later", "never mind", "no need". "no, firefox" or "no dude, ORBIT and Northwind" names
    something else: a correction, not a refusal."""
    low = _re.sub(r"\s+", " ", str(text or "").strip().lower())
    if not low or "?" in low or len(low.split()) > 12 or not _DECLINE_CUE.search(low):
        return False
    rest = _re.sub(r"[\d\-–,.!&/+]+", " ", _DECLINE_WORDS.sub(" ", low))
    rest = _re.sub(r"['’][a-z]{0,2}\b", " ", rest)          # what is left of "i'm", "that's", "it's"
    return not rest.strip()


def chosen_numbers(text: str) -> Optional[set]:
    """The list numbers a reply picks ("1-3", "2 and 3", "the second one"); None when it picks none."""
    low = str(text or "").lower()
    picked: set = set()
    for a, b in _re.findall(r"\b(\d{1,2})\s*(?:-|–|to|through)\s*(\d{1,2})\b", low):
        lo, hi = sorted((int(a), int(b)))
        if hi - lo <= 12:
            picked.update(range(lo, hi + 1))
    for n in _re.findall(r"(?<![\d:.])\b(\d{1,2})\b(?![\d:.]|\s*(?:am|pm))", low):
        picked.add(int(n))
    for word, n in _ORDINALS.items():
        if _re.search(rf"\b{word}\b", low):
            picked.add(n)
    return picked or None


def _offered(prop: Dict[str, Any]) -> List[Dict[str, Any]]:
    items = [dict(i) for i in (prop.get("items") or []) if isinstance(i, dict) and i.get("command")]
    if not items and str(prop.get("command") or "").strip():
        items = [{"n": None, "command": str(prop["command"]).strip(), "kind": "action"}]
    return items


def _words(text: str) -> set:
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in _re.findall(r"[a-z0-9']{2,}", str(text or "").lower())}


def _by_number(items: List[Dict[str, Any]], picked: set) -> List[Dict[str, Any]]:
    if any(i.get("n") is not None for i in items):
        return [i for i in items if i.get("n") in picked]
    return [i for at, i in enumerate(items, 1) if at in picked]   # an unnumbered list: by position


def _by_name(items: List[Dict[str, Any]], reply: str) -> List[Dict[str, Any]]:
    """The one step the reply names by its own words ("the abstract one"), if exactly one."""
    low = _CONSENT_WORDS.sub(" ", _PICK_FILLER.sub(" ", str(reply or "").lower()))
    said = _words(low)
    if not said:
        return []
    hits = [i for i in items if said <= _words(f"{i.get('command', '')} {i.get('said', '')} {i.get('label', '')}")]
    return hits if len(hits) == 1 else []


def chosen_items(prop: Dict[str, Any], reply: str) -> List[Dict[str, Any]]:
    """What a consent covers: the steps the user picked by number or by name, else all of them."""
    items = _offered(prop)
    if len(items) <= 1:
        return items
    picked = chosen_numbers(reply)
    if picked:
        by_number = _by_number(items, picked)
        if by_number:
            return by_number
    return _by_name(items, reply) or items


def _pick(items: List[Dict[str, Any]], reply: str, *, least: int = 2) -> List[Dict[str, Any]]:
    """The items a short reply picks without saying yes: "the second one", "2 and 3", "the
    abstract one". Empty when the reply is anything else, a question included."""
    low = _re.sub(r"\s+", " ", str(reply or "").strip().lower())
    if not low or "?" in low or len(low.split()) > 8 or _ASKING.match(low):
        return []
    if len(items) < least:
        return []
    picked = chosen_numbers(low)
    if picked and not _re.sub(r"[\d\-–,.!&/+]+", " ", _PICK_FILLER.sub(" ", low)).strip():
        return _by_number(items, picked)
    return _by_name(items, low)


def offer_goal_proposals(proposals: List[Dict[str, Any]]) -> None:
    """Keep open the goal proposals ELI has just asked the user about (planning.goal_tick's
    pending_goal_proposals rows), so a yes or a no to them is their answer (goals_answered)."""
    items = [{"n": n, "command": str(p.get("title") or p.get("objective") or "the goal"), "kind": "goal",
              "action": "CONFIRM_GOAL_PROPOSAL", "proposal_id": str(p.get("proposal_id") or "")}
             for n, p in enumerate(proposals or [], 1) if p.get("proposal_id")]
    if items:
        set_pending_proposal("", "a goal waiting for the user's yes", items=items)


def goals_answered(reply: str) -> Tuple[bool, List[Dict[str, Any]]]:
    """(whether the reply says yes, the goal proposals it answers): those a yes picks, by number or name as any
    offer is picked, and all of them for a no; [] when it answers none."""
    prop = get_follow_up() or {}
    yes = is_consent(reply)
    if not any(i.get("kind") == "goal" for i in (prop.get("items") or [])) or not (yes or declines(reply)):
        return yes, []
    return yes, [i for i in (chosen_items(prop, reply) if yes else _offered(prop)) if i.get("kind") == "goal" and i.get("proposal_id")]


def selection(prop: Dict[str, Any], reply: str) -> List[Dict[str, Any]]:
    """A short reply that picks from what was offered without saying yes (see _pick)."""
    return _pick(_offered(prop), reply)


def commands_for(prop: Dict[str, Any], reply: str) -> List[str]:
    """The commands a consent runs through the executor (see chosen_items)."""
    return [i["command"] for i in chosen_items(prop, reply) if i.get("kind", "action") == "action"]


# "put the code in /home/x/fix.patch", "save it to ~/notes/plan.md": where something written goes.
_GOES_TO = _re.compile(
    r"^\W*(?:put|save|write|store|place|drop|keep|export)\b[^/~]{0,60}?\b(?:in|to|into|at|under|as)\s+[`\"'“]?"
    r"(?P<path>(?:~|\.{0,2})?/[\w./\-]+?)[`\"'”]?\W*$", _re.I)


def destination(step: str) -> str:
    """The file a step says what ELI wrote is to be saved to, or "" (a folder is not a file)."""
    m = _GOES_TO.match(str(step or "").strip())
    return m.group("path") if m and "." in m.group("path").rsplit("/", 1)[-1].strip(".") else ""


# The routes whose "agreed" the engine carries out: a yes to what ELI offered, commands given with talk, and the word to
# run the commands in ELI's reply. Any other route's args are no agreement (what a model reads into a message could carry
# one). The third was missing, and "I confirm: run the commands" was answered six times without running anything.
AGREED_BY = frozenset(("pending_proposal.confirm", "message.instructions_and_talk", "shell.commands_given"))


def agreed(chosen: List[Dict[str, Any]], *, offer: str = "", written: str = "") -> Dict[str, Any]:
    """The steps a "yes" covers, sorted by how each is carried out. A step that saves what ELI
    wrote is a save: of what the other steps write, or else of the reply that offered it."""
    tasks = [i["command"] for i in chosen if i.get("kind") == "task"]
    shell = [dict(i) for i in chosen if i.get("kind") == "shell"]
    return {
        **({"shell": shell} if shell else {}),
        "commands": [i["command"] for i in chosen if i.get("kind", "action") == "action"],
        "tasks": [t for t in tasks if not destination(t)],
        "saves": [destination(t) for t in tasks if destination(t)],
        "written": str(written or ""),
        "explicit": [i["command"] for i in chosen if i.get("kind") == "explicit"],
        "offer": " ".join(str(offer or "").split())[:400],
    }


def what_was_written(reply: str) -> str:
    """The part of a reply that is the thing written: its code blocks when it has any, else all of it."""
    blocks = [b.rstrip() + "\n" for b in _FENCED.findall(str(reply or "")) if b.strip()]
    return "\n".join(blocks) if blocks else str(reply or "").strip() + "\n"


def own_words_line(commands: List[str]) -> str:
    """What ELI says when "yes" was the answer to an offer only the user's own words can start."""
    said = " or ".join(f'"{c}"' for c in commands if c)
    return f"That one I only do on your own words, not on a yes to mine. Say {said} and I will." if said else ""


def task_message(tasks: List[str]) -> str:
    """The message the turn that carries out agreed tasks is run with."""
    tasks = [t.strip() for t in tasks if str(t or "").strip()]
    if len(tasks) == 1:
        return tasks[0]
    return "Do each of these in full, in this order:\n" + "\n".join(f"{n}. {t}" for n, t in enumerate(tasks, 1))


def is_short_answer(text: str) -> bool:
    """A reply short enough to be the answer to a question, and not a question itself."""
    low = _re.sub(r"\s+", " ", str(text or "").strip().lower())
    return bool(low) and "?" not in low and len(low.split()) <= 12 and not _ASKING.match(low)


def is_the_detail(reply: str, needs: str) -> bool:
    """The reply is the detail an action asked for and nothing else. "when": a day or a time
    ("friday at 3pm", "in 20 minutes"), not a request that happens to contain one; "path" or "file":
    a file or folder (detail_of); any other: a short answer that is no yes, no and no new request."""
    if not is_short_answer(reply):
        return False
    if str(needs or "") == "when":
        try:
            from eli.runtime.agenda import parse_when
            when = parse_when(reply)
        except Exception:
            return False
        if when is None:
            return False
        left = str(reply)
        for a, b in sorted(when.spans, reverse=True):
            left = left[:a] + " " + left[b:]
        left = _re.sub(r"\b(?:on|at|in|for|by|the|it'?s|its|it is|make it|say|around|about|maybe|please|then|"
                       r"this|next|coming)\b", " ", left, flags=_re.I)
        return not _re.search(r"[a-z]{2,}", left, _re.I)
    if str(needs or "") == "place":
        low = _re.sub(r"^(?:in|at|near|it'?s|its)\s+", "", str(reply or "").strip().lower()).strip(" .!")
        if not low or len(low.split()) > 4 or not _re.fullmatch(r"[a-z][a-z ,.'-]*", low):
            return False
        return not is_consent(low) and not _re.search(
            r"\b(?:no|nope|nah|never ?mind|cancel|stop|skip|leave it|forget it|nowhere|dunno|idk|what|why|how)\b", low)
    if str(needs or "") in ("path", "file"):
        # A file or a folder answers a path question.
        return bool(detail_of(reply, "path"))
    # Any other detail an action asks for: a short answer that is not a yes, a no, or a new request.
    from eli.runtime.command_splitter import starts_with_command
    low = str(reply or "").strip().lower().strip(" .!")
    return bool(low) and not is_consent(low) and not starts_with_command(low, after_lead=True) and not _re.search(
        r"\b(?:no|nope|nah|never ?mind|cancel|stop|skip|leave it|forget it|nothing|dunno|idk)\b", low)


# What comes before a path in an answer: "it's ~/papers", "in /data/scans", "the folder is ~/x".
_PATH_LEAD = _re.compile(r"^(?:(?:it'?s|its|it\s+is|that'?s|in|at|from|under|use|try|"
                         r"the\s+(?:folder|file|directory|path)(?:\s+is)?)\s+)+", _re.I)


def detail_of(reply: str, needs: str) -> str:
    """The detail a reply gives, as the action takes it. For a path, the file or folder itself, in
    full ("it's ~/papers" -> /home/<user>/papers), or "" when the reply names none: written as a path,
    a name with a file extension, one that is there, or a folder everyone has."""
    import os
    said = str(reply or "").strip()
    if str(needs or "") not in ("path", "file"):
        return said.rstrip("?.!")
    said = _PATH_LEAD.sub("", said).strip().strip("\"'`“”‘’").rstrip(".!,;")
    if not said:
        return ""
    whole = os.path.abspath(os.path.expanduser(said))
    if (os.path.exists(os.path.expanduser(said)) or said.startswith(("~", "/", "./", "../"))
            or "/" in said or "\\" in said or _re.match(r"[A-Za-z]:[\\/]", said)):
        return whole
    from eli.execution.portable_intent_contract import _FILE_EXTENSIONS
    last = said.split()[-1]
    if "." in last and last.rsplit(".", 1)[1].lower() in _FILE_EXTENSIONS:
        return whole
    try:
        from eli.utils.platform_compat import known_user_dir
        known = known_user_dir(said)
    except Exception:
        log.debug("known folder lookup failed", exc_info=True)
        known = ""
    return os.path.abspath(os.path.expanduser(known)) if known else ""


# Going further into something a result listed

def follow_up_on(prop: Optional[Dict[str, Any]], reply: str) -> Optional[Dict[str, Any]]:
    """The follow-up a reply asks for on something the last result listed, as
    {"action", "args", "item", "listed_by"}, or None.

    By the item's number ("the second one"), by its own words ("the tennis one"), or by a "go
    deeper into X" / "tell me more about X", where X names one listed item or else is the subject
    itself (a briefing's subject need not be one of its headlines). Anything else is not a
    follow-up: an answer to ELI's question, an opinion, a complaint."""
    listed = (prop or {}).get("listed")
    if not isinstance(listed, dict) or not listed.get("items"):
        return None
    follow = listed.get("follow_up") or {}
    if not (follow.get("action") and follow.get("arg")):
        return None
    items = [dict(i, command=i.get("title", ""), said=i.get("summary", "")) for i in listed["items"]]
    try:
        from eli.runtime.action_commitment import extract_deepen_topic
        topic = extract_deepen_topic(reply)
    except Exception:
        log.debug("[PENDING_PROPOSAL] deepen probe failed", exc_info=True)
        topic = ""
    if topic:
        hits = _by_name(items, topic)
        item = hits[0] if hits else None
    else:
        picked = _pick(items, reply, least=1)
        if len(picked) != 1:
            return None
        item = picked[0]
    field = str(follow.get("field") or "title")
    value = str((item or {}).get(field) or (item or {}).get("title") or topic).strip()
    if not value:
        return None
    args = dict(follow.get("args") or {})
    args[str(follow["arg"])] = value
    if item is not None:
        item = {k: v for k, v in item.items() if k not in ("command", "said")}
    return {"action": str(follow["action"]).upper(), "args": args, "item": item,
            "listed_by": str(listed.get("action") or "")}


def describe_open(prop: Optional[Dict[str, Any]]) -> str:
    """What is open, in a few lines a model can read the user's next message against."""
    if not prop:
        return ""
    lines: List[str] = []
    listed = prop.get("listed")
    if isinstance(listed, dict) and listed.get("items"):
        lines.append(f"ELI's last result ({listed.get('action') or 'an action'}) listed:")
        lines += [f"  {i.get('n')}. {str(i.get('title') or '')[:110]}" for i in listed["items"][:8]]
    offered = [str(i.get("command") or "") for i in _offered(prop)]
    if any(offered):
        lines.append("ELI offered: " + "; ".join(o[:80] for o in offered[:5] if o))
    if prop.get("question"):
        lines.append(f'ELI\'s last reply ended by asking: "{str(prop["question"])[:240]}"')
    return "\n".join(lines)
