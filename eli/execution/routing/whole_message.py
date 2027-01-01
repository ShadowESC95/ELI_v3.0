"""A whole message, which may hold a paste, a greeting, several commands and talk: what each part tells ELI to do is carried out, in order, and
the rest is answered. `route` is where every message comes in."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from eli.cognition.correction_patterns import split_pasted
from eli.cognition.self_claims import about_eli
from eli.cognition.supplied_in_message import supplied_as_data, without_supplied_text
from eli.execution.effectors.registry import facets_of
from eli.execution.route_contracts import (
    TARGET_ARGS, WRITES_IT, asks_for_work_here, changes_something, goes_by_what_was_found, is_command, points_at_the_reply)
from eli.execution.routing import command_parser
from eli.execution.routing._helpers import _mk
from eli.execution.routing.courtesy import ADDRESSED, without_courtesy
from eli.execution.routing.reading_order import read_one
from eli.memory.salience import is_question
from eli.runtime import command_splitter as said_as
from eli.runtime.pending_proposal import get_follow_up
from eli.utils.log import get_logger

log = get_logger(__name__)

_THEN_OPENED = re.compile(r"^\W*(?:then\s+)?(?:open|show)\s+(?:me\s+)?(?:it|that|this)(?:\s+(?:up|for\s+me))?[\s.!]*$", re.I)


def route(text: str = "") -> Dict[str, Any]:
    """The action a message asks for, with its arguments: CHAT when it asks for none."""
    text = str(text or "")
    put_right = said_as.correction(text)
    if put_right and said_as.starts_with_command(put_right, after_lead=True) and not get_follow_up():
        text = put_right
    own, pasted = split_pasted(text)
    return _own_words_of_a_paste(text, own) if pasted else _read_said(text)


def _own_words_of_a_paste(raw: str, own: str) -> Dict[str, Any]:
    """A message holding pasted text (after an arrow or "here's what it said:"): what is carried out is what the
    person's own words ask, and the paste only what it is about. A pasted critique that named ELI's memory got
    the memory report. The whole message's route stands when it is the action the own words ask for, so the
    paste can be what that action works on."""
    mine = _read_said(own) if own else None
    asked = str((mine or {}).get("action") or "").upper()
    if asked in ("", "CHAT", "NOOP"):
        return _mk("CHAT", {"message": raw}, 0.9, matched_by="router.own_words_of_a_paste",
                   allow_chat_without_evidence=True)
    whole = _read_said(raw)
    return whole if str((whole or {}).get("action") or "").upper() == asked else mine


def _read_said(said: str) -> Dict[str, Any]:
    whole = read_without_courtesy(said)
    spelt = said_as.command_words_spelt(said)
    if spelt != said and (is_command(right := _read_said(spelt)) or (right.get("args") or {}).get("agreed")):
        return _read_as(right, f"misspelt: {spelt}")
    for otherwise in (_instructions_and_talk, _work_to_do, _said_as_talk, _misspelt_command):
        try:
            read = otherwise(said, whole)
        except Exception:   # noqa: BLE001 - what one of them cannot read, the others and the whole message still can
            log.warning("[ROUTER] %s failed on this message", otherwise.__name__, exc_info=True)
            continue
        if read:
            return read
    return whole


def _work_to_do(said: str, whole: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if is_command(whole) or supplied_as_data(said) or not asks_for_work_here(said):
        return None
    return _mk("EXECUTE_GOAL", {"goal": said}, 0.9, matched_by="message.task")


def _said_as_talk(said: str, whole: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    talked = command_parser.read_as_talk(said, whole)
    return talked if talked is not whole else None


def _is_talk(read: Dict[str, Any]) -> bool:
    return str(read.get("action") or "").upper() in ("", "CHAT")


def read_without_courtesy(text: str) -> Dict[str, Any]:
    """One command, read without the please and thanks around it; as it was said when that leaves only talk."""
    clean = without_courtesy(text)
    if clean != text and not _is_talk(out := read_one(clean)):
        return out
    out = read_one(text)
    addressed = ADDRESSED.match(text)
    if addressed and _is_talk(out) and len(addressed.group("cmd").split()) == 1:
        alone = read_one(addressed.group("cmd"))
        return alone if is_command(alone) else out
    return out


def several_commands(text: str) -> Optional[Dict[str, Any]]:
    """Several commands in one sentence ("close steam and set an alarm for 7am"), run in order; one command said two ways
    ("purge the stale context and update the active profile") is that command. Before the schedule is read, so each part has its own time."""
    segs = said_as.split_commands(text)
    if not segs:
        return None
    routes = [route(seg) for seg in segs]
    if not any(map(is_command, routes)):
        return None
    if all((r.get("action"), r.get("args")) == (routes[0].get("action"), routes[0].get("args")) for r in routes):
        return routes[0]
    each = [c for seg, r in zip(segs, routes) for c in (r["args"]["commands"] if r.get("action") == "MULTI_COMMAND" else [seg])]
    return _mk("MULTI_COMMAND", {"commands": each, "raw": text}, 0.92, matched_by="multi_command.prepass")


def _agreed(text: str, commands: List[str], rest: str, **more: Any) -> Dict[str, Any]:
    """The commands of a message carried out and the rest of it answered."""
    return _mk("CHAT", {"message": text, "agreed": {"commands": commands, "tasks": [rest], "offer": "", **more, "rest_of_message": True}},
               0.95, matched_by="message.instructions_and_talk")


def _instructions_and_talk(text: str, whole: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A message of several sentences or instructions that is not one command: the ones that tell ELI to do something are
    carried out, and the rest is talk to be answered. "see, you can do it! open spotify" was answered by the model alone, which
    wrote that it had opened Spotify, and a complaint ending in "open nasa website" never opened anything."""
    if supplied_as_data(text) or (whole.get("meta") or {}).get("matched_by") == "parser.saying":
        return None
    own_words = without_supplied_text(text)
    parts = said_as.read_message(own_words, chains=True)
    if not 2 <= len(parts) <= 12:
        return None
    routed = [(part["tells"], read_without_courtesy(part["tells"]) if part["tells"] else None) for part in parts]
    parts, routed = _what_it_points_back_at(parts, routed)
    routed = _said_to_eli(parts, routed)
    if goes_by_what_was_found(routed):
        return _mk("EXECUTE_GOAL", {"goal": own_words}, 0.92, matched_by="message.task")
    told_parts, talk, after, writes = [], [], [], False
    for part, (tells, told) in zip(parts, routed):
        writes = writes or bool(tells) and not is_command(told) and _starts_by_telling(tells)
        if writes and points_at_the_reply(told):
            after.append(tells.rstrip(" .!"))
        elif after and _THEN_OPENED.match(tells or ""):
            continue
        elif tells and is_command(told):
            told_parts.append((tells, told))
        elif not said_as._A_BARE_SEARCH.match(part["said"].strip(" .,!")):
            talk.append(part["said"])
    if told_parts and asks_for_work_here(" ".join(talk)):   # "remember that the code is 4530. Now copy ..." stored the copying too
        return _mk("EXECUTE_GOAL", {"goal": own_words}, 0.92, matched_by="message.task")
    steps = [tells.rstrip(" .!") for tells, _told in told_parts]
    if not steps and (asked := _a_report_and_a_question(text, whole, parts)):
        return asked
    if not steps and not after and not is_command(whole):
        return _asked_last(parts[-1]["said"], [p["said"] for p in parts[:-1]])
    if not (steps or after) or len(steps) > 5:
        return None
    to_write = whole.get("action") == "MULTI_COMMAND" and any(WRITES_IT.match(said_as.instruction(said)) for said in talk)
    if (is_command(whole) and not after and not to_write and not _target_took_the_rest(whole)
            and all(_carried_by(tells, told, whole, told_parts, text) for tells, told in told_parts)):
        return None
    rest = " ".join(talk).strip()
    if not after and len(re.findall(r"[A-Za-z0-9']+", without_courtesy(rest))) < 3:
        rest = ""
    if (rest and not after and len(told_parts) == 1 and not changes_something(told_parts[0][1].get("action"))
            and not re.search(r"\b(?:this|that|these|those|it|them)\b", told_parts[0][0], re.I)):
        return _read_as(told_parts[0][1], "message.read_and_answer")
    if rest:
        return _agreed(text, steps, rest, **({"after": after} if after else {}))
    if len(steps) == 1:
        return _read_as(read_without_courtesy(steps[0]), "message.instructions")
    return _mk("MULTI_COMMAND", {"commands": steps, "raw": text}, 0.92, matched_by="message.instructions")


def _read_as(read: Dict[str, Any], how: str) -> Dict[str, Any]:
    return {**read, "meta": {**(read.get("meta") or {}), "read_as": how}}


def _a_report_and_a_question(text: str, whole: Dict[str, Any], parts: List[Dict[str, str]]) -> Optional[Dict[str, Any]]:
    """A question one of ELI's reports answers, beside another that is only talk: the report is given and the other answered."""
    facets = facets_of(str(whole.get("action") or ""))
    if not is_command(whole) or changes_something(whole.get("action")) or facets.get("takes") != {} or not facets.get("direct"):
        return None
    asked = [p["said"] for p in parts if not p["tells"] and str(read_without_courtesy(p["said"]).get("action")) == str(whole.get("action"))]
    others = [p["said"] for p in parts if p["said"] not in asked]
    if len(asked) == 1 and any(is_question(o) and command_parser.talk(o) for o in others):
        return _agreed(text, asked, " ".join(others).strip())
    return None


def _starts_by_telling(tells: str) -> bool:
    return said_as.starts_with_command(tells, after_lead=True) or said_as.is_request(tells)


def _what_it_points_back_at(parts, routed):
    """"..., and yes - keep March 3rd as the boiler service day, remember that": an instruction whose object only
    points back ("remember that", "write that down") is about the clause said just before it, when what it then
    routes to keeps words (the catalogue says it takes a text). Read alone, "remember that" asked for ELI's last
    reply, and the birthday was never stored. The clause it takes is no longer talk."""
    parts, routed = [dict(p) for p in parts], list(routed)
    for at in range(1, len(parts)):
        ask = said_as.POINTS_BACK_ONLY.match(without_courtesy(parts[at]["tells"] or ""))
        before, read_so = routed[at - 1]
        if not ask or not parts[at - 1]["said"].strip() or before and (is_command(read_so) or _starts_by_telling(before)):
            continue
        clause = said_as._LEAD.sub("", said_as._CLAUSE_END.split(parts[at - 1]["said"].strip(" ,;.!"))[-1], count=1).strip(" ,;.!")
        if not clause:
            continue
        filled = f"{ask.group('verb')}{ask.group('down') or ''} that {clause}"
        told = read_without_courtesy(filled)
        if is_command(told) and "text" in (facets_of(str(told.get("action") or "")).get("takes") or {}):
            routed[at] = (filled, told)
            parts[at] = {"said": f"{parts[at - 1]['said']} {parts[at]['said']}", "tells": filled}
            parts[at - 1] = {"said": "", "tells": ""}
    return parts, routed


def _said_to_eli(parts, routed):
    """"WHY ARE YOU STILL OPENING THINGS I NEVER ASKED FOR?! STOP!!": a verb with nothing to act on, beside
    talk about what ELI is doing, is said to ELI about that, and is answered with the rest. Read alone, "STOP"
    stopped the film in the browser. Said beside anything else ("ugh, this song. stop") it is carried out."""
    talk = " ".join(p["said"] for p, (t, o) in zip(parts, routed) if not (t and is_command(o))).strip()
    if not talk or not about_eli(talk):
        return routed
    out = []
    for tells, told in routed:
        said = command_parser.read(without_courtesy(tells)) if tells and is_command(told) else None
        out.append((tells, None) if said is not None and not said.object and not said.modifiers else (tells, told))
    return out


def _asked_last(said: str, before: List[str]) -> Optional[Dict[str, Any]]:
    """The route of the question a message ends on, when ELI looks its answer up: "the old one is broken now anyway. What's the
    morning report?" asks for the report. One that points back at the rest ("how much does it weigh?"), or is worked out from
    figures the rest gives, is answered with it."""
    from eli.execution.routing.lookups import worked_from
    if not is_question(said) or re.search(r"\b(?:this|that|these|those|it|its|them|they|he|she|him|her|one)\b", said, re.I):
        return None
    asked = read_without_courtesy(said)
    if not is_command(asked) or changes_something(asked.get("action")) or float(asked.get("confidence") or 0) <= .5:
        return None
    if asked.get("action") == "WEB_SEARCH" and worked_from(before, said):
        return None
    return _read_as(asked, "message.asked_last")


def _target_took_the_rest(whole: Dict[str, Any]) -> bool:
    """Whether a command took the rest of the message as its target: "open steam, set an
    alarm for 30 minutes, and tell me the meaning of life" opened an app by that whole
    name, and "look up the tide tables and tell me what you can see" searched for the instruction."""
    args = whole.get("args") or {}
    return any(isinstance(args.get(k), str) and said_as.holds_more_than_one(args[k]) for k in TARGET_ARGS)


def _carried_by(tells: str, told: Dict[str, Any], whole: Dict[str, Any], told_parts=(), text: str = "") -> bool:
    """Whether the command the whole message routed to carries this instruction: it is that
    command with what the instructions name ("write a note saying buy milk", "open the
    browser and search kite"), or the instruction is inside what it was given ("call mom" in
    the note's text). "open steam, set an alarm for 30 minutes" set the timer and left "open
    steam" out. The same command is not enough: "<a complaint> man.. play <song> by <artist>"
    played a search for the complaint and the song together, because the whole message had
    also routed to a play. What the whole command was given has to be said by the
    instructions that are that command (`told_parts`, with this one), unless this one left it to the
    conversation ("do a web search" of "do a web search and get some reviews"). An argument that is the whole
    message carries only what is looked at and told for it, unless it is the work itself ("write a function
    that sorts a list and test it"), and one the whole command was not given is another act
    ("type hello and press enter", "read the screen and click the send button"). Nor does it carry a look asked for before its own
    part was said: "check my schedule. please analyse the RAIMS folder" lost the schedule to the folder."""
    words = lambda t: re.findall(r"[a-z0-9']+", str(t).lower())   # noqa: E731
    whole_args, told_args = whole.get("args") or {}, told.get("args") or {}
    action, told_action = str(whole.get("action") or "").upper(), str(told.get("action") or "").upper()
    if action == "EXECUTE_GOAL" and (whole.get("meta") or {}).get("matched_by") != "parser.done_by_hand":
        return True
    if told_action == action:
        if set(told_args) - set(whole_args) and not set(whole_args) & set(told_args):
            return False
        if not set(words(told_args.get("query") or "")) <= set(words(tells)):
            return True
        said = set()
        for part_tells, part_told in [(tells, told), *told_parts]:
            if str(part_told.get("action") or "").upper() != action:
                continue
            part_args = part_told.get("args") or {}
            said |= set(words(part_tells)) | {w for k in TARGET_ARGS if isinstance(part_args.get(k), str)
                                              for w in words(part_args[k])}
        return all(w in said for k in TARGET_ARGS if isinstance(whole_args.get(k), str)
                   for w in words(whole_args[k]))
    all_of_it = " ".join(words(text))
    held = [v for arg in whole_args.values() for v in (arg if isinstance(arg, list) else [arg]) if isinstance(v, str)]
    given = " ".join(v for v in held if " ".join(words(v)) != all_of_it)
    looks = (said_as.asks_to_be_told(tells) or told_action == "SCREENSHOT" or not (changes_something(told_action) or told_args.get("click"))
             or action != "EXECUTE_GOAL" and changes_something(action))
    acts = [str(r.get("action") or "").upper() for _tells, r in told_parts]
    looks = looks and not (is_command(told) and action in acts and acts.index(told_action) < acts.index(action))
    return bool(words(tells)) and (" ".join(words(tells)) in " ".join(words(given))
                                   or looks and any(" ".join(words(v)) == all_of_it for v in held))


def _misspelt_command(text: str, whole: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A short message that is a command with a letter wrong ("vol don"): the one reading with a word corrected that routes to a
    command. It went to chat, which wrote "Volume down again." while nothing ran."""
    if is_command(whole) or (whole.get("meta") or {}).get("matched_by") == "chat.greeting":
        return None
    found = []
    for reading, corrected in said_as.misspelt_commands(text):
        out = read_without_courtesy(reading)
        given = " ".join(str(v) for k, v in (out.get("args") or {}).items() if k in (*TARGET_ARGS, "text", "message", "content") and isinstance(v, str))
        target = re.findall(r"[a-z]+", given.lower())
        if is_command(out) and corrected not in target and not (target and set(target) <= set(said_as.COMPLETERS)):
            found.append((reading, out))
    if len({str(out.get("action")) for _reading, out in found}) != 1:
        return None
    return _read_as(found[0][1], f"misspelt: {found[0][0]}")


__all__ = ["read_without_courtesy", "route", "several_commands"]
