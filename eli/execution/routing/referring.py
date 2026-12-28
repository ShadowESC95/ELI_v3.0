"""What a message says of the commands before it: the same again, the last one with something changed ("no, 20 minutes", "and another one for 5
minutes", "and ~/Music?"), a thing an earlier one was about ("show me that first folder again"), that it was not done, or doubt of what it reported."""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

from eli.execution.routing._helpers import _mk

_SO = r"^\W*(?:(?:ok(?:ay)?|yes|yeah|and|also|plus|now|then|eli|please|right|well|oh|so|just|cool|great)\W+)*"
_POLITELY = r"(?:[\s,.!]+(?:please|mate|eli|thanks|then|too|as\s+well|for\s+me|now))*[\s.!?]*$"
_SAME_AGAIN = re.compile(
    _SO + r"(?:(?:the\s+)?same(?:\s+(?:thing|one|again|as\s+(?:before|last\s+time)))+|(?:do|run|try|play)\s+(?:that|it|the\s+same(?:\s+thing)?)\s+(?:again|once\s+more|one\s+more\s+time)"
    r"|again|once\s+more|one\s+more(?:\s+time)?|another(?:\s+one)?)" + _POLITELY, re.I)
_IN_A_WORD = re.compile(_SO + r"(?:again|once\s+more|one\s+more(?:\s+time)?|another(?:\s+one)?)" + _POLITELY, re.I)
_ONE_MORE = re.compile(
    _SO + r"(?:(?:make|set|do|add|write|give\s+me|i\s+(?:need|want))\s+)?(?:another(?:\s+one)?|one(?:\s+more)?|a\s+second\s+one|the\s+same(?:\s+one)?)\s+"
    r"(?P<joint>for|at|of|about|in|saying|that\s+says|to\s+say|on|from|by)\s+(?P<new>\S.*?)" + _POLITELY, re.I)
_AND_THIS = re.compile(r"^\W*(?:(?:ok(?:ay)?|eli)\W+)*(?:and(?:\s+(?:what|how)\s+about)?|(?:what|how)\s+about)\s+(?:(?:for|at|in|on|to)\s+)?(?P<new>\S.*?)" + _POLITELY, re.I)
_I_MEANT = r"(?:i\s+(?:\w+ly\s+)?(?:meant|said|want(?:ed)?)|make\s+(?:it|that)|change\s+(?:it|that)\s+to|let'?s\s+(?:say|make\s+it))"
_RATHER = re.compile(rf"^\W*(?:(?:(?:no+|nope|nah|sorry|oops|wait|actually|hang\s+on|not\s+that)\W+)+(?P<meant>{_I_MEANT}\W+)?|(?P<told>{_I_MEANT}\W+))(?:(?:for|at|in|on)\s+)?(?P<new>\S.*?)(?:\s+(?:instead|rather))?" + _POLITELY, re.I)
_LEFT_OF_A_TIME = re.compile(r"(?<=\d)[ap]\.?m\b\.?|\b(?:for|at|in|of|and|to|on|a|an|the|just|about|only|more|like|am|pm|o'?clock|half|quarter|past|noon|midnight|hours?|hrs?|minutes?|mins?|seconds?|secs?)\b|[\d\W_]", re.I)
_BARE_HOUR = re.compile(r"^(\d{1,2})(?::(\d{2}))?$")
_A_DAY = re.compile(r"^(?:today|tonight|tomorrow(?:\s+\w+)?|(?:this|next|on|over)?\s*(?:the\s+)?(?:week(?:end)?|(?:mon|tues|wednes|thurs|fri|satur|sun)day)(?:\s+\w+)?)$", re.I)
_A_REMARK = re.compile(r"\b(?:you(?:r|rs)?|is|are|was|were|am|has|have|had|will|would|can|could|do|does|did|\w+n't|\w+'(?:s|re|ve|ll|d|m))\b|^(?:i|we|he|she|they|it|there|that|this|then|so|if|when|because)\b", re.I)
_A_LEVEL = re.compile(r"^(\d{1,3})\s*(?:%|per\s?cent)?$", re.I)
_ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1, "latest": -1, "previous": -2, "other": -2}
_AN_EARLIER_ONE = re.compile(rf"\b(?:that|the)\s+(?P<which>{'|'.join(_ORDINALS)})\s+(?P<kind>folder|directory|file|document|song|track|video|film|app|site|page)\b"
                             r"(?:\s+(?:again|(?:that\s+)?(?:i|we|you)\s+(?:\w+\s+){1,3}?(?:for|at|up)?))?(?=[\s.!?]*$)", re.I)
_DOUBTS = re.compile(
    r"\b(?:(?:are\s+)?you\s+(?:(?:really|quite|absolutely)\s+)?(?:sure|certain)|(?:are\s+)?you(?:\s+are|'?re)?\s+(?:lying|lieing|lied)|mak(?:e|ing)\s+(?:shit|stuff|things?|that|it)\s+up"
    r"|you\s+(?:made\s+(?:that|it)\s+up|(?:invented|fabricated)\s+(?:that|it))|that(?:'?s|\s+is)\s+(?:wrong|false|incorrect|funny\s+because|not\s+(?:right|correct|true|what\s+i\s+(?:asked|wanted)))"
    r"|(?:verify|(?:double[-\s]?)?check)\s+that|look\s+again|(?:you\s+(?:really\s+)?think|does)\s+(?:that|this|the)\b.{0,60}?\b(?:checks?\s+out|right|correct|true|makes?\s+sense|adds?\s+up))\b", re.I)
_THE_THING = re.compile(r"\b(?:the|those|these|that|this)\s+([a-z][\w-]*)(?:\s+([a-z][\w-]*))?", re.I)
_ASKS_FOR = re.compile(r"^\W*(?:and\s+|so\s+|ok(?:ay)?\s+)*(?:show|tell|give|list|point)\b", re.I)
_OF_A_PERSON = frozenset(("SELF_REPORT", "USER_IDENTITY_SUMMARY"))
_KINDS = {"directory": "folder", "document": "file", "track": "song", "video": "song", "film": "song", "page": "site"}


def _changed(last: Dict[str, Any], new: str, joint: str = "") -> Optional[Dict[str, Any]]:
    """The last command's arguments with the one `new` is a value of put in its place; None when it is a value of none of them."""
    from eli.execution.app_aliases import is_app_name
    from eli.execution.effectors.registry import facets_of
    from eli.execution.route_contracts import changes_something
    from eli.execution.routing.command_parser import _PRONOUN, clock_time, duration_seconds, in_digits, known_user_dir
    from eli.memory.salience import is_question
    from eli.runtime.command_splitter import starts_with_command
    action = str(last.get("action") or "").upper()
    takes = facets_of(action).get("takes") or {}
    kept = {k: v for k, v in (last.get("args") or {}).items() if not str(k).startswith("_") and v != last.get("input")}
    new = new.strip(" .,!?\"'")
    if not new or _PRONOUN.match(new):
        return None
    if not _LEFT_OF_A_TIME.sub("", in_digits(new)):
        length, hour = duration_seconds(new), clock_time(new)
        if length and "duration" in takes:
            return {**kept, "duration": length}
        bare = _BARE_HOUR.match(in_digits(new))
        if bare and not bare.group(2) and isinstance(kept.get("duration"), (int, float)):   # "sorry, 15" of a timer for 10 minutes
            return {**kept, "duration": int(bare.group(1)) * next(unit for unit in (3600, 60, 1) if kept["duration"] % unit == 0)}
        if bare and not hour and int(bare.group(1)) < 24:
            hour = f"{int(bare.group(1)):02d}:{bare.group(2) or '00'}"
        if hour and "time" in takes:
            was = str(kept.get("time") or "")
            if bare and int(hour[:2]) < 12 and was[:2].isdigit() and int(was[:2]) >= 12:
                hour = f"{int(hour[:2]) + 12}{hour[2:]}"   # "no, 8" of an alarm set for 7pm
            return {**kept, "time": hour}
        level = _A_LEVEL.match(new)
        return {"level": int(level.group(1)), "percent": int(level.group(1)), "mode": "absolute", "direction": "set"} if level and "level" in takes else None
    if "path" in takes:
        new = re.sub(r"^(?:the|my)\s+|\s+(?:folder|directory)$", "", new, flags=re.I)
        known = known_user_dir(new.lower())
        named = known or os.path.expanduser(new)
        return {**kept, "path": named} if known or os.path.exists(named) or re.match(r"^(?:~|\.{0,2}/)\S", new) else None
    if joint.lower() in ("saying", "that says", "to say"):
        return {**kept, "text": new} if "text" in takes else None
    if "name" in takes and is_app_name(new):
        return {**kept, "name": new, **({"target": new} if "target" in kept else {})}
    key = next((k for k in ("location", "query", "topic") if k in takes), None)
    if not key or is_question(new) or starts_with_command(new, after_lead=True) or _A_REMARK.search(new) or (changes_something(action) and joint.lower() != "by"):
        return None
    if key == "location" and _A_DAY.match(new):
        return {**kept, "_raw_user_text": f"the weather {new}"}
    return {**kept, key: new}


def _an_earlier_one(text: str) -> str:
    """The message with the thing it points at among this conversation's commands put in ("that first folder" is ~/Documents); "" when there is none."""
    said = _AN_EARLIER_ONE.search(text)
    if not said:
        return ""
    from eli.kernel.request_context import turn_facts_var
    from eli.runtime.evidence_ledger import executor_runs
    session = str((turn_facts_var.get() or {}).get("session_id") or "")
    kind = said.group("kind").lower()
    kind = _KINDS.get(kind, kind)
    things: List[str] = []
    for run in executor_runs(since=0.0, session_id=session) if session else ():
        args = run["payload"].get("args") if isinstance(run["payload"].get("args"), dict) else {}
        path = os.path.expanduser(str(args.get("path") or ""))
        a_folder = os.path.isdir(path) or not os.path.splitext(path)[1]
        thing = {"folder": path if a_folder else "", "file": "" if a_folder else path, "site": args.get("url"),
                 "app": args.get("name") if "APP" in run["action"] else "", "song": args.get("query") if "PLAY" in run["action"] else ""}[kind]
        if thing and thing not in things:
            things.append(str(thing))
    at = _ORDINALS[said.group("which").lower()]
    return f"{text[:said.start()]}{things[at]}" if -len(things) <= at < len(things) else ""


def _instead(last: Dict[str, Any]) -> Dict[str, Any]:
    """What tells an action that can take back what it set to do so."""
    from eli.execution.effectors.registry import facets_of
    return {"instead": True} if "instead" in (facets_of(str(last["action"])).get("takes") or {}) else {}


def of_a_command(text: str) -> Optional[Dict[str, Any]]:
    """The route of a message that asks for an earlier command again, with something changed or as it was; None for any other."""
    from eli.execution.routing.command_parser import _last_command
    raw = str(text or "").strip()
    pointed = _an_earlier_one(raw)
    if pointed:
        from eli.execution.router_enhanced import route
        found = route(pointed)
        if str(found.get("action") or "CHAT").upper() != "CHAT":
            return found
    last = _last_command()
    if not last:
        return None
    action, since = str(last["action"]).upper(), int(last.get("turns_since") or 0)

    def again(args: Dict[str, Any], by: str) -> Dict[str, Any]:
        args = {k: v for k, v in args.items() if k != "confirm"}   # a yes was to that one
        return _mk(action, args, 0.93, matched_by=f"parser.{by}", meta_extra={"redo_of_last_action": action, "spoken_as_remark": True})

    if _SAME_AGAIN.match(raw):
        return None if last.get("asked_since") or (since and _IN_A_WORD.match(raw)) else again(dict(last.get("args") or {}), "same_again")
    more = _ONE_MORE.match(raw)
    if more:
        args = _changed(last, more.group("new"), more.group("joint"))
        return again(args, "one_more") if args else None
    rather = _RATHER.match(raw)
    if rather and (rather.group("meant") or not since):
        args = _changed(last, rather.group("new"))
        if args:
            return again({**args, **_instead(last)}, "rather")
    this_too = _AND_THIS.match(raw)
    args = _changed(last, this_too.group("new")) if this_too and not since else None
    return again(args, "and_this") if args else None


_THE_REST = re.compile(
    r"^\W*(?:(?:so|and|but|ok(?:ay)?|eli|now|then|well)\W+)*(?:(?:where|what|how)(?:\s+(?:is|are|about)|['’]?s)\s+)?(?:(?:can|could|will)\s+you\s+)?"
    r"(?:(?:do|finish|answer|carry\s+out|go\s+on\s+with)\s+)?(?:the\s+)?(?:rest|others?|other\s+(?:parts?|things?|bits?|half))"
    r"(?:\s+(?:of\s+(?:it|them|that|my\s+message|what\s+i\s+(?:asked|said))|then|please|now))*\W*$"
    r"|\byou\s+(?:only\s+(?:did|answered|read)|missed|left\s+out|forgot|skipped|ignored)\s+(?:(?:\w+\s+){0,2}(?:rest|half|part|parts|one|others?|bits?)|some)\b", re.I)


def the_rest(text: str) -> Optional[Dict[str, Any]]:
    """The route of a message that asks for what was left of the one before it ("where is the rest?"): the commands in that one
    that did not run, and what it asked when no reply was written. It was looked up on the web."""
    from eli.execution.route_contracts import is_command
    from eli.execution.router_enhanced import route
    from eli.kernel.request_context import turn_facts_var
    from eli.runtime.command_splitter import read_message, sentences
    last = (turn_facts_var.get() or {}).get("last_message") or {}
    if not last.get("said") or not any(_THE_REST.search(s) for s in sentences(str(text or ""))):
        return None
    ran, commands, talk = [str(a).upper() for a in last.get("ran") or []], [], []
    for part in read_message(str(last["said"]), chains=True):
        told = route(part["tells"]) if part["tells"] else None
        action = str((told or {}).get("action") or "").upper()
        if told and is_command(told) and action in ran:
            ran.remove(action)
        elif told and is_command(told):
            commands.append(part["tells"].rstrip(" .!"))
        elif not last.get("answered"):
            talk.append(part["said"])
    by = {"matched_by": "parser.the_rest", "meta_extra": {"spoken_as_remark": True}}
    if talk:
        return _mk("CHAT", {"message": str(last["said"]), "agreed": {"commands": commands, "tasks": [" ".join(talk)], "offer": "",
                                                                    "rest_of_message": True}}, 0.95, matched_by="message.instructions_and_talk")
    if len(commands) > 1:
        return _mk("MULTI_COMMAND", {"commands": commands, "raw": str(last["said"])}, 0.93, **by)
    return dict(route(commands[0])) if commands else None


def not_done(text: str) -> Optional[Dict[str, Any]]:
    """The route of a message that says the last command was not carried out ("you didn't open it", "did you actually check?"), or was carried out on the
    wrong thing ("no, the kite shop"): that command again (eli.runtime.action_commitment)."""
    from eli.execution.routing.command_parser import _last_command
    from eli.runtime.action_commitment import corrected_action, redo_applies
    last = _last_command()
    if last and redo_applies(text, last):
        return _mk(str(last["action"]), {**(last.get("args") or {}), **_instead(last)}, 0.9, matched_by="parser.not_done", meta_extra={"redo_of_last_action": last["action"], "spoken_as_remark": True})
    fixed = corrected_action(text, last)
    return _mk(fixed["action"], fixed["args"], 0.9, matched_by="parser.corrected", meta_extra={"redo_of_last_action": fixed["action"], "spoken_as_remark": True}) if fixed else None


def of_a_report(text: str) -> Optional[Dict[str, Any]]:
    """The route of a message that comes back to what the turn before it reported: doubts it ("are you sure?"), asks for more of it, or asks about a thing
    named in it ("where are the duplicates?"). The report is read again, so the answer rests on what is there and not on ELI's last words. A report is an
    action that changes nothing and takes nothing but the question."""
    from eli.execution.effectors.registry import facets_of
    from eli.execution.route_contracts import changes_something
    from eli.execution.routing.command_parser import asks_to_go_on
    from eli.kernel.request_context import turn_facts_var
    from eli.memory.salience import is_question
    last = (turn_facts_var.get() or {}).get("last_report") or {}
    action = str(last.get("action") or "").upper()
    takes = set(facets_of(action).get("takes") or {})
    if action in ("", "CHAT", "NOOP") or changes_something(action) or takes - {"question", "path", "apply"}:
        return None
    raw = str(text or "").strip()
    doubts = bool(_DOUBTS.search(raw))
    if not doubts:
        if asks_to_go_on(raw):
            if action in _OF_A_PERSON or "question" not in takes:
                return None
        elif not (is_question(raw) or _ASKS_FOR.match(raw)) or not {w.lower() for two in _THE_THING.findall(raw) for w in two} & set(
                re.findall(r"[a-z][\w-]{3,}", str(last.get("response_text") or "").lower())):
            return None
    said_of = {k: v for k, v in (last.get("args") or {}).items() if k in ("path", "file", "folder", "url") and v}
    return _mk(action, {**said_of, "question": raw, "followup_kind": "challenge" if doubts else "detail", **({"instruction": raw} if said_of else {})}, 0.98,
               matched_by="parser.of_a_report", need_grounding=True, allow_chat_without_evidence=False, task_family="grounded_status",
               meta_extra={"spoken_as_remark": True})
