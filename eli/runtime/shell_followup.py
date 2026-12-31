"""The shell commands in ELI's replies, and the owner's word on them.

A command ELI writes in a reply is one ELI can run: it is never handed back to be copied into a terminal.
What happens to it goes by its class (eli.execution.shell_gate.classify):

    reads       ELI runs it after the reply when the message asked something of the machine (asks_of_the_machine),
                unless the owner asked how it is done (shell_gate.runs_unasked); otherwise shown, as undoable ones are
    undoable    shown, and run on "run it", "yes" or the chat's Run button
    confirm     shown with what makes it serious, and run only on the word "confirm" or the button's own question
    refused     never offered; why is said

What waits is kept with the rest of what a reply leaves open (eli.runtime.pending_proposal, kind "shell").
"""
from __future__ import annotations

import contextvars
import os
import re
from contextlib import nullcontext
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from eli.utils.log import get_logger

log = get_logger(__name__)

_FENCE = re.compile(r"^[ \t]*(?P<mark>`{3,}|~{3,})[ \t]*(?P<lang>[\w+.-]*)[^\n]*\n(?P<body>.*?)^[ \t]*(?P=mark)[ \t]*$",
                    re.S | re.M)
_INLINE = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
_SHELL_LABELS = (frozenset(("cmd", "bat", "batch", "dos", "shell", "console", "terminal")) if os.name == "nt" else
                 frozenset(("bash", "sh", "zsh", "shell", "console", "terminal", "shell-session", "shellsession")))
_PROMPT = re.compile(r"^\s*(?:[$%]|[A-Za-z]:\\[^>\n]*>)\s+")
_HOLE = re.compile(r"<[A-Za-z][\w .:/-]*>|/path/to\b|(?<![\w/-])your[-_]\w+|\bYOUR_\w+|(?<!\S)(?:\.\.\.|…)(?!\S)")
_ONE_PIECE = re.compile(r"^\s*(?:for|while|until|if|case|select|function)\b|^\s*\w+\s*\(\)\s*\{|<<-?\s*['\"]?\w", re.M)
_CHANGE_FOLDER = re.compile(r"cd\s+(?:/d\s+)?(?P<to>\"[^\"]+\"|'[^']+'|\S+)", re.I)


def _lines(body: str) -> List[str]:
    """The commands in a block: one to a line, a line broken with a backslash or inside quotes put together."""
    text = "\n".join(_PROMPT.sub("", ln) for ln in str(body or "").splitlines())
    if _ONE_PIECE.search(text):
        return [text.strip()]
    from eli.execution.shell_gate import read_line
    out: List[str] = []
    held = ""
    for line in re.sub(r"[ \t]*\\\n[ \t]*", " ", text).splitlines():
        if not held and (not line.strip() or line.lstrip().startswith("#")):
            continue
        held = f"{held}\n{line}" if held else line.strip()
        if read_line(held) is not None:
            out.append(held.strip())
            held = ""
    return out + ([held.strip()] if held.strip() else [])


def proposed(reply: Any, *, labelled: bool = False) -> List[Dict[str, Any]]:
    """The commands a reply gives, in order: {"command", "class", "why", "folder", "block"}. Those in shell
    blocks, or in a block with no label whose every line starts with a program on this machine (not with
    `labelled`: the result of an action is output); with no such block, the ones written `inline` ("block"
    False). A line with a hole in it is an example, not a command."""
    from eli.execution.effectors.shell import runnable
    from eli.execution.shell_gate import classify
    text = str(reply or "")
    found: List[Tuple[str, str, bool]] = []
    folder = ""
    for fence in _FENCE.finditer(text):
        label = fence.group("lang").lower()
        lines = _lines(fence.group("body"))
        if label not in _SHELL_LABELS and (label or labelled or not all(runnable(ln) for ln in lines)):
            continue
        for line in lines:
            moved = _CHANGE_FOLDER.fullmatch(line)
            if moved:
                folder = os.path.join(folder, os.path.expanduser(moved.group("to").strip("\"'")))
            elif not _HOLE.search(line):
                found.append((line, folder, True))
    if not found and not labelled:
        found = [(span.strip(), "", False) for span in _INLINE.findall(_FENCE.sub("", text))
                 if " " in span.strip() and runnable(span) and not _HOLE.search(span)]
    out: List[Dict[str, Any]] = []
    for at, (line, where, block) in enumerate(found):
        if not _can_start(line, [before for before, _w, _b in found[:at]]):
            continue
        if not any(o["command"] == line and o["folder"] == where for o in out):
            kind, why = classify(line)
            out.append({"command": line, "class": kind, "why": why, "folder": where, "block": block})
    return out


def _can_start(line: str, before: Sequence[str]) -> bool:
    """Whether a command starts something here, or something a command given before it puts here ("install jq", "jq ."). A
    reply gave "spotify-cli --close" and "Eli close spotify" as commands, and ELI asked to be told to run them."""
    from eli.execution.effectors.shell import runnable
    if _ONE_PIECE.search(line) or runnable(line):
        return True
    head = (line.split() or [""])[0]
    return any(re.search(rf"(?<![\w-]){re.escape(head)}(?![\w-])", said) for said in before)


def gives_commands(reply: Any) -> bool:
    """Whether a reply sets out shell commands to be run."""
    return any(c["block"] for c in proposed(reply))


def as_offers(commands: Sequence[Dict[str, Any]], asked: Optional[str] = None) -> List[Dict[str, Any]]:
    """The commands that can wait for the owner, as steps of what a reply leaves open, each with what they were
    offered for ("asked": the message the reply answered, this turn's unless given), which their output is read
    against once they run (read_back)."""
    from eli.execution.shell_gate import REFUSED
    if asked is None:
        from eli.kernel import request_context as rc
        asked = (rc.agreed_task_var.get() or {}).get("asked") or (rc.turn_facts_var.get() or {}).get("user_input")
    asked = " ".join(str(asked or "").split())[:400]
    return [{"n": None, "command": c["command"], "action": "SHELL_EXEC", "kind": "shell", "class": c["class"],
             "why": c["why"], "folder": c["folder"], "asked": asked} for c in commands if c["class"] != REFUSED]


def read_back(commands: Sequence[Dict[str, Any]]) -> str:
    """The task that follows commands run on the owner's word: what their output shows, for what they were offered
    for. Their output alone was the whole reply, and the owner asked "and, so ??" twice for what it meant."""
    asked = next((str(c.get("asked") or "") for c in commands if c.get("asked")), "")
    return "Tell me what the output of those commands shows" + (f', for what I asked: "{asked}"' if asked else ".")


def may_approve() -> bool:
    """Whether the one asking can say yes to a command on this machine: its owner in a turn of their own, or an
    administrator of the web API. Never a member, another app, a goal or a turn ELI started itself."""
    from eli.kernel import request_context as rc
    from eli.runtime import authority_gate as gate
    facts = rc.turn_facts_var.get()
    if not isinstance(facts, dict) or facts.get("autonomous"):
        return False
    kind, who, _confirmed = gate.caller()
    if kind == gate.OWNER:
        return True
    if kind != gate.API:
        return False
    from eli.runtime.api_users import list_users
    role = next((u["role"] for u in list_users() if u["user_id"] == who), "")
    return role == "admin" or (not role and who == "operator")


def _current_turn() -> tuple:
    """(session id, user id) of the turn being answered: the request's own, else the engine's."""
    try:
        from eli.kernel import request_context as _rc
        session, user = _rc.session_id_var.get(), _rc.user_id_var.get()
        if session is None or user is None:
            import sys
            _eng_mod = sys.modules.get("eli.kernel.engine")
            eng = getattr(_eng_mod, "_engine", None)
            if eng is not None:
                session = session if session is not None else getattr(eng, "session_id", None)
                user = user if user is not None else getattr(eng, "user_id", None)
        return str(session or ""), str(user or "")
    except Exception:
        log.debug("suppressed exception", exc_info=True)
        return "", ""


def _turns() -> List[Dict[str, Any]]:
    """The last turns of this conversation, oldest first. Another session's or another person's words are never
    what "that command" or a folder named earlier points at: with no session known, nothing."""
    session, user = _current_turn()
    if not session:
        return []
    try:
        from eli.memory.memory import get_memory
        return [t for t in (get_memory().get_recent_conversation(limit=12, session_id=session, user_id=user or None) or [])
                if isinstance(t, dict)]
    except Exception:
        log.debug("suppressed exception", exc_info=True)
        return []


def said_in_talk(*roles: str) -> List[str]:
    """What was said in this conversation by these roles, newest first."""
    said = [(str(t.get("role") or "").lower(), str(t.get("content") or "").strip()) for t in reversed(_turns())]
    return [words for role, words in said if role in roles and words]


def printed_in_talk() -> str:
    """The shell commands run since the oldest of those turns and what each printed, from the ledger, where ELI's
    own words never go: what the person has been shown, so what ELI may speak of."""
    from eli.kernel import request_context as rc
    from eli.runtime.action_outcomes import SHELL_ACTIONS
    from eli.runtime.evidence_ledger import executor_runs
    times = [float(t.get("timestamp") or t.get("ts") or 0.0) for t in _turns()]
    since = min((t for t in times if t > 0), default=0.0)
    if not since:
        return ""
    runs = [r for action in SHELL_ACTIONS
            for r in executor_runs(since=since, action=action, session_id=str(rc.session_id_var.get() or ""))]
    return "\n".join(f"{(r['payload'].get('args') or {}).get('cmd') or ''}\n{r['content']}" for r in runs)


def _last_assistant_text() -> str:
    return next(iter(said_in_talk("assistant", "eli")), "")


def folder_in_talk() -> str:
    """The folder the owner last named in this conversation, where a command that names none is run: `git show`
    ran in the home folder three messages after the project's folder was given. "" for the home folder."""
    from eli.kernel import request_context as rc
    from eli.memory.document_index import named_paths
    facts = rc.turn_facts_var.get()
    if not isinstance(facts, dict):
        return ""
    for text in [str(facts.get("user_input") or ""), *said_in_talk("user")]:
        for at in reversed(named_paths(text)):
            folder = at if at.is_dir() else at.parent
            if folder.is_dir() and folder != folder.parent:
                return str(folder)
    return ""


def given() -> List[Dict[str, Any]]:
    """The commands waiting for the owner, else those of ELI's last reply (after a restart, or once the wait
    lapsed)."""
    return waiting() or as_offers(proposed(_last_assistant_text()), "")


def picked(commands: Sequence[Dict[str, Any]], words: str) -> List[Dict[str, Any]]:
    """The commands the owner's words pick: by number ("the second one"), by a word of the command ("the git
    one"), else all of them."""
    from eli.runtime.pending_proposal import chosen_numbers
    numbers = chosen_numbers(words)
    if numbers:
        by_number = [c for at, c in enumerate(commands, 1) if at in numbers]
        if by_number:
            return by_number
    if re.search(r"\blast\b", words) and commands:
        return [commands[-1]]
    named = [c for c in commands if set(re.findall(r"[\w.-]+", words)) & set(re.findall(r"[\w.-]+", c["command"].lower()))]
    return named or list(commands)


_CONFIRMS = re.compile(r"\bconfirm(?:ed)?\b", re.I)


def confirms(said: Any) -> bool:
    from eli.runtime.grounded_remediation import is_negation
    return bool(_CONFIRMS.search(str(said or ""))) and not is_negation(str(said or ""))


def waiting_line(commands: Sequence[Dict[str, Any]]) -> str:
    """What waits, each command with why it does, and what to say to run it."""
    from eli.execution.shell_gate import CONFIRM
    from eli.runtime import authority_gate as gate
    if not commands:
        return ""
    lines = [f"- `{c['command']}`" + (f" ({c['why']})" if c.get("why") else "") for c in commands]
    word = "confirm" if any(c["class"] == CONFIRM for c in commands) else "run it"
    button = ", or press Run," if gate.caller()[0] == gate.OWNER else ""
    return ("Not run yet, waiting for you:\n" + "\n".join(lines)
            + f"\n\nSay \"{word}\"{button} and I'll run {'them' if len(commands) > 1 else 'it'}.")


def _offer(commands: Sequence[Dict[str, Any]]) -> None:
    """These are the commands that wait now, beside whatever else the last reply left open; an action's own offer
    (pending_proposal.offer) is replaced, as any later offer replaces it."""
    from eli.kernel.request_context import note_turn_fact
    from eli.runtime.pending_proposal import clear_pending_proposal, get_follow_up, set_pending_proposal
    open_now = get_follow_up() or {}
    items = [*(i for i in (open_now.get("items") or []) if i.get("kind") != "shell" and "args" not in i), *commands]
    clear_pending_proposal()
    set_pending_proposal("", items=items, question=str(open_now.get("question") or ""),
                         awaiting=open_now.get("awaiting"), written=str(open_now.get("written") or ""))
    note_turn_fact("proposal_set_by_action", True)


def ask_first(line: str) -> str:
    """A command the owner typed that is not one to run unasked: kept for their yes, and what to say. "" when
    it is refused whatever they say, or the one asking has no say over this machine."""
    from eli.execution.shell_gate import REFUSED, classify
    kind, why = classify(line)
    if kind == REFUSED or not may_approve():
        return ""
    item = as_offers([{"command": line, "class": kind, "why": why, "folder": ""}])
    _offer(item)
    return waiting_line(item)


def run(commands: Sequence[Dict[str, Any]], said: Any = "", ran: Optional[List[str]] = None) -> str:
    """Run the commands the owner agreed to, in order, and what each did. One that can't be put back waits for
    the word that confirms it; the commands after it, after one that is refused or after a change that failed,
    were written to follow it, so they wait too. What is left waits for the owner's next message. Each command
    that ran is added to `ran`."""
    from eli.execution.executor_enhanced import execute
    from eli.execution.shell_gate import CONFIRM, READS, REFUSED, classify, consent
    if not commands:
        return "There is no command of mine waiting, so nothing ran."
    _offer([])
    shown: List[str] = []
    left: List[Dict[str, Any]] = []
    for at, item in enumerate(commands):
        line = str(item["command"])
        kind, why = classify(line)
        if kind == REFUSED:
            shown.append(why)
            left = list(commands[at + 1:])
            break
        if kind == CONFIRM and not confirms(said):
            left = list(commands[at:])
            break
        if kind != READS and not may_approve():
            shown.append(f"`{line}` was not run: only the owner of this machine can say yes to it.")
            break
        with consent(line) if said or kind != READS else nullcontext():
            result = execute("SHELL_EXEC", {"cmd": line, **({"cwd": item["folder"]} if item.get("folder") else {})}) or {}
        if ran is not None:
            ran.append(line)
        shown.append(str(result.get("response") or result.get("content") or result.get("error") or "").strip())
        if kind != READS and not result.get("ok"):
            left = list(commands[at + 1:])
            break
    if left:
        _offer(left)
        shown.append(waiting_line(left))
    return "\n\n".join(s for s in shown if s)


def on_the_desktop(do: Callable[[], Any]) -> Any:
    """`do` as the desktop's own conversation (the engine's session, where its replies leave what waits), for the chat
    window, which is outside any turn."""
    from eli.kernel.request_context import turn_facts_var

    def _as_the_desktop() -> Any:
        turn_facts_var.set({"user_input": "", "session_id": _current_turn()[0]})
        return do()
    return contextvars.copy_context().run(_as_the_desktop)


def waiting() -> List[Dict[str, Any]]:
    """The commands waiting for the owner now."""
    from eli.runtime.pending_proposal import get_follow_up
    return [i for i in ((get_follow_up() or {}).get("items") or []) if i.get("kind") == "shell"]


def dismiss() -> None:
    """The owner wants none of the commands that wait."""
    _offer([])


_ASKS_HOW = re.compile(
    r"\bhow\s+(?:do|can|could|would|should|might)\s+(?:i|you|we|one|someone)\b|\bhow\s+to\b"
    r"|\b(?:what|which)(?:'s|\s+is|\s+are|\s+would\s+be)?\s+(?:\w+\s+){0,2}commands?\b"
    r"|\b(?:give|show|write|tell|teach|send)\s+me\s+(?:\w+\s+){0,3}(?:commands?|how|script|one-?liner)\b"
    r"|\bexplain\b|\bwhat\s+(?:does|do)\b.*`", re.I)


def asks_of_the_machine(asked: Any) -> bool:
    """Whether the message a reply answers asks for something to be found out or done: a question or a request that
    is not about ELI itself. "what?", "why did you open all that?" and "WHAT IS HAPPENING?!" were answered
    with a grep of ELI's own source and a search of the home folder; what ELI did is in its record, and talk asks
    nothing of the machine."""
    from eli.cognition.llm_intent import is_plain_statement
    from eli.cognition.self_claims import asks_about_own_behaviour
    said = str(asked or "")
    return bool(said.strip()) and not is_plain_statement(said) and not asks_about_own_behaviour(said)


def after_reply(reply: Any, asked: Any) -> str:
    """What follows a reply that gives commands: the ones that only read are run, from the first up to one that
    is not (under Full Control, one that can't be put back), and the rest wait; all of them wait when the message asked
    nothing of the machine (asks_of_the_machine). A reply about commands that ran names them again: those, and the ones
    still waiting after them, are not offered twice. "" when the reply gives none, or the owner asked for the command
    and not for what it tells (it still waits for "run it")."""
    from eli.execution.shell_gate import READS, UNDOABLE, REFUSED, _full_control, runs_unasked
    from eli.kernel.request_context import agreed_task_var
    agreed = agreed_task_var.get() or {}
    held = waiting() if agreed.get("ran_lines") else []
    said = {*(agreed.get("ran_lines") or []), *(c["command"] for c in held)}
    blocks = [c for c in proposed(reply) if c["block"] and c["command"] not in said]
    if not blocks or _ASKS_HOW.search(str(asked or "")) or not may_approve():
        return ""
    ready = 0
    while asks_of_the_machine(asked) and ready < len(blocks) and (runs_unasked(blocks[ready]["command"])
                                   or (blocks[ready]["class"] in (READS, UNDOABLE) and _full_control())):
        ready += 1
    shown = [run(blocks[:ready])] if ready else []
    rest = blocks[ready:]
    refused = next((at for at, c in enumerate(rest) if c["class"] == REFUSED), len(rest))
    if refused < len(rest):
        shown.append(f"`{rest[refused]['command']}` is not one I can run. {rest[refused]['why']}")
    left = as_offers(rest[:refused])
    _offer([*held, *left])
    if left:
        shown.append(waiting_line(left))
    return "\n\n".join(shown)


__all__ = ["proposed", "gives_commands", "as_offers", "read_back", "may_approve", "folder_in_talk", "given", "picked", "confirms", "waiting_line",
           "ask_first", "run", "asks_of_the_machine", "after_reply", "said_in_talk", "printed_in_talk", "on_the_desktop", "waiting", "dismiss"]
