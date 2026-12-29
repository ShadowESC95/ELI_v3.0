"""What the conversation has left open: an offer or question of ELI's last reply, the commands it gave, a job that runs, a task to go on with."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from eli.execution.routing._helpers import _mk
from eli.runtime.pending_proposal import ORDINALS

_JOB_PROGRESS = re.compile(
    r"\b(?:eta(?!\s+(?:on|for|of)\s+(?!(?:it|that|this|the\s+job)\b))|how\s+much\s+longer|how\s+far\s+along|time\s+(?:left|remaining)|any\s+progress|"
    r"how\s+long\s+(?:left|to\s+go|(?:will|does|is|should)\s+(?:it|that|this)(?:\s+(?:take|be))?)|"
    r"(?:is\s+(?:it|that)|it'?s)\s+(?:done|finished|ready)(?:\s+yet)?|"
    r"how'?s\s+(?:it|that)\s+(?:going|coming\s+along))\b")
_RESUME_TASK_RX = re.compile(
    r"\b(?:continue|resume|pick\s+(?:back\s+)?up|go\s+back\s+to|get\s+back\s+to)\s+"
    r"(?:working\s+on\s+)?(?:the\s+|my\s+|that\s+|our\s+)?"
    r"([^.?!,;]{2,80}\b(?:project|task|work|assignment|plan|build|effort)\b[^.?!,;]{0,30})",
    re.I,
)


def commands_given(text: str) -> Optional[Dict[str, Any]]:
    """"Run the commands yourself", "run it", "run the git one": the commands ELI gave, carried out by the engine
    (_carry_out_agreed, eli.runtime.shell_followup). Read before any offer or app is: what is said beside it in the
    message is answered after."""
    from eli.execution.routing.command_parser import AGREED_FIRST, points_at_commands, shell_line
    from eli.runtime.command_splitter import read_message
    from eli.runtime.shell_followup import given, picked
    parts = read_message(text)
    for at, part in enumerate(parts):
        told = part["said"] if AGREED_FIRST.match(part["said"]) else part["tells"]
        pointed = points_at_commands(told) if told else None
        if pointed is None:
            continue
        commands = given()
        if not commands and (not pointed[1] or shell_line(told)):
            return None
        rest = " ".join(p["said"] for i, p in enumerate(parts) if i != at).strip()
        asks = rest if len(re.findall(r"[A-Za-z0-9']+", rest)) >= 3 and "?" in rest else ""
        return _mk("CHAT", {"message": text, "agreed": {"shell": picked(commands, pointed[0]), "tasks": [asks] if asks else [],
                                                       "rest_of_message": bool(asks), "offer": ""}},
                   0.97, matched_by="shell.commands_given")
    return None


def _turned_down(low: str, prop: Dict[str, Any]) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """(whether the reply says no, the item of the offer that has something to do when it is refused)."""
    from eli.runtime.grounded_remediation import is_affirmation, is_negation
    from eli.runtime.pending_proposal import declines
    said = low.split()
    first = lambda reader: next((n for n in range(1, len(said) + 1) if reader(" ".join(said[:n]))), None)
    if declines(low):
        return True, next((i for i in prop.get("items") or [] if i.get("decline")), None)
    no, yes = first(is_negation), first(is_affirmation)
    return no is not None and (yes is None or no < yes), None


def _what_was_agreed(text: str, chosen: List[Dict[str, Any]], prop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from eli.execution.routing.whole_message import route
    from eli.runtime.pending_proposal import agreed
    by = "pending_proposal.confirm"
    as_offered = next((i for i in chosen if isinstance(i.get("args"), dict)), None)
    if as_offered:
        return _mk(as_offered["action"], {**as_offered["args"], "message": text}, 0.97, matched_by=by)
    got = agreed(chosen, offer=prop.get("question") or prop.get("summary") or "", written=prop.get("written") or "")
    commands = got["commands"]
    if got["tasks"] or got["explicit"] or got["saves"] or got.get("shell"):
        return _mk("CHAT", {"message": text, "agreed": got}, 0.95, matched_by=by)
    if len(commands) == 1:
        read = route(commands[0])
        return {**read, "meta": {**(read.get("meta") or {}), "matched_by": by, "rerouted_from_proposal": commands[0]}}
    return _mk("MULTI_COMMAND", {"commands": commands, "raw": " and ".join(commands), "results_only": True}, 0.95, matched_by=by) if commands else None


def _the_detail(text: str, waiting: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from eli.execution.routing.whole_message import route
    from eli.runtime.pending_proposal import detail_of
    by, asked, detail = "pending_proposal.answer", str(waiting.get("command") or ""), detail_of(text, waiting.get("needs"))
    action = str(waiting.get("action") or "").upper()
    if waiting.get("arg") and action:
        return _mk(action, {**dict(waiting.get("args") or {}), str(waiting["arg"]): detail}, 0.95, matched_by=by)
    read = route(asked.replace("{answer}", detail) if "{answer}" in asked else f"{asked} {detail}".strip())
    return {**read, "meta": {**(read.get("meta") or {}), "matched_by": by}} if str(read.get("action") or "").upper() == action else None


_A_PICK = re.compile(rf"\b(?:the\s+)?(?:(?:{'|'.join(ORDINALS)}|\d{{1,2}}(?:st|nd|rd|th))(?:\s+(?:one|file|folder|note|result|link|page|item|song|story))?|(?:number|item|file|result)\s+\d{{1,2}})"
                     r"(?=\s+(?:to|in|into|on|with|from|as|for|and|please)\b|[\s.!?]*$)", re.I)


def _done_to_the_pick(text: str, prop: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """"Delete the second one", "open number 3 in firefox": what is told, read with the thing listed in the place of its number."""
    from eli.execution.routing.whole_message import route
    from eli.runtime.pending_proposal import chosen_numbers
    said = _A_PICK.search(text)
    wanted = chosen_numbers(re.sub(r"(?<=\d)(?:st|nd|rd|th)\b", "", said[0])) if said and text[:said.start()].strip() else None
    item = next((i for i in (prop.get("listed") or {}).get("items") or [] if i.get("n") in (wanted or ())), None)
    named = str((item or {}).get("ref") or (item or {}).get("title") or "")
    if not named or _A_PICK.search(named):
        return None
    read = route(f"{text[:said.start()]}{named}{text[said.end():]}")
    if read.get("action") == "CHAT":
        return None
    return {**read, "meta": {**(read.get("meta") or {}), "follow_up_of": prop["listed"].get("action"), "follow_up_item": item.get("n")}}


def answer_to_the_last_reply(text: str) -> Optional[Dict[str, Any]]:
    """The message read against what ELI's last reply left open (eli.runtime.pending_proposal): a "yes" runs what was offered, a
    pick ("the second one", "do 1-3") runs those steps, an answer to a detail an action asked for completes that request. A
    decline clears it and goes on to chat."""
    from eli.runtime import pending_proposal
    prop = pending_proposal.get_follow_up()
    if not prop:
        return None
    low = " ".join(text.lower().split())
    refused, instead = _turned_down(low, prop)
    if refused:
        pending_proposal.clear_pending_proposal()
        return _mk(instead["decline"], {**dict(instead.get("args") or {}), "message": text}, 0.97,
                   matched_by="pending_proposal.decline") if instead else None
    offered = bool(prop.get("command") or prop.get("items"))
    agrees = offered and pending_proposal.is_consent(low)
    chosen = pending_proposal.chosen_items(prop, low) if agrees else pending_proposal.selection(prop, low) if offered else []
    if chosen:
        pending_proposal.clear_pending_proposal()
        return _what_was_agreed(text, chosen, prop)
    waiting = prop.get("awaiting")
    if isinstance(waiting, dict) and pending_proposal.is_the_detail(text, waiting.get("needs")):
        pending_proposal.clear_pending_proposal()
        return _the_detail(text, waiting)
    follow = pending_proposal.follow_up_on(prop, text)
    if follow:
        return _mk(follow["action"], follow["args"], 0.9, matched_by="pending_proposal.follow_up",
                   meta_extra={"follow_up_of": follow["listed_by"], "follow_up_item": (follow.get("item") or {}).get("n")})
    if agrees:
        pending_proposal.clear_pending_proposal()
    return _done_to_the_pick(text, prop)


def job_in_hand_asked(raw: str, low: str) -> Optional[Dict[str, Any]]:
    """"how much longer", "results?": a question only a background job answers, while there is one."""
    from eli.runtime.background_tasks import get_background_tasks, job_in_hand
    if _JOB_PROGRESS.search(low) and get_background_tasks().list(limit=1, status="running"):
        return _mk("CHECK_JOB", {"job_id": None, "text": raw}, 0.9, matched_by="dev.running_job_progress")
    if re.fullmatch(r"\W*(?:(?:and|so|any|the|my)\s+)*results?\W*", low):
        in_hand = job_in_hand()
        if in_hand:
            return _mk("CHECK_JOB", {"job_id": in_hand["id"], "text": raw}, 0.9, matched_by="dev.job_results_in_hand")
    return None


def task_to_resume(text: str) -> Optional[Dict[str, Any]]:
    """"continue working on the harbour project": the task it names, picked up where it was left."""
    named = _RESUME_TASK_RX.search(text.strip().lower())
    topic = named.group(1).strip().rstrip(" .") if named else ""
    return _mk("RESUME_TASK", {"topic": topic, "question": text.strip()}, 0.9, matched_by="resume_task.explicit_continue",
               need_grounding=True) if topic else None


__all__ = ["answer_to_the_last_reply", "commands_given", "job_in_hand_asked", "task_to_resume"]
