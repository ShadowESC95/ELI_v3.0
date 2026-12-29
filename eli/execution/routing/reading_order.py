"""The order one command is read in: what the conversation left open, the command parser, the readers of one kind of thing each, and what is
left is talk. A message of several commands, or of a command and talk, is whole_message's."""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Dict

from eli.execution.route_contracts import classify_precedence_route
from eli.execution.routing._helpers import _is_likely_url, _mk, _normalize_text, _normalize_url
from eli.execution.routing.about_user import route_about_user_question
from eli.execution.routing.apps import app_state_asked
from eli.execution.routing.calendar_asked import calendar_asked
from eli.execution.routing.command_parser import (
    asking_the_rules, asks_to_go_on, catalogue_phrase, route_command, route_report_question, route_runtime_question, web_search_told)
from eli.execution.routing.courtesy import half_heard
from eli.execution.routing.files import file_work
from eli.execution.routing.intents import INTENT_STAGES
from eli.execution.routing.last_turn import route_last_turn_question
from eli.execution.routing.left_open import answer_to_the_last_reply, commands_given, job_in_hand_asked, task_to_resume
from eli.execution.routing.lookups import changes_out_there, linked_page, looked_up
from eli.execution.routing.named import gives_a_name
from eli.execution.routing.own_changes import route_own_changes_question
from eli.execution.routing.own_code import route_code_question
from eli.execution.routing.own_faults import route_own_faults_question
from eli.execution.routing.own_parts import route_own_part_question
from eli.execution.routing.referring import not_done, of_a_command, of_a_report, the_rest
from eli.execution.routing.remembering import remembered
from eli.execution.routing.talk import known_talk
from eli.execution.routing.voices import way_of_speaking
from eli.execution.routing.when_said import timestamps_to_check
from eli.execution.routing.who import route_who_question
from eli.execution.routing.work_for_later import work_for_later
from eli.utils.log import get_logger

log = get_logger(__name__)


def _the_parser(text: str):
    if asking_the_rules():
        return None
    raw, low = _normalize_text(text)
    return route_command(text, raw, low, low, strict=True)


def _runtime_question(text: str):
    if asking_the_rules():
        return None
    raw, low = _normalize_text(text)
    return route_runtime_question(text, raw, low, low)


def _report_question(text: str):
    """A question one of ELI's own reports answers: its last turn, its parts, its changes, faults and code, the user, who is who."""
    if asking_the_rules():
        return None
    raw, low = _normalize_text(text)
    return (route_last_turn_question(text) or app_state_asked(text) or route_own_part_question(text) or route_about_user_question(text)
            or route_own_changes_question(text) or route_own_faults_question(text) or route_code_question(text) or route_who_question(text)
            or route_report_question(text, raw, low, low))


def _mcp_tool_named(text: str):
    m = re.search(r"\b(?:run|call|use|invoke)\s+(?:the\s+)?mcp\s+tool\s+(?P<tool>[\w.\-]+)(?:\s+with\s+(?P<rest>.+))?$", text, re.I)
    if not m:
        return None
    args: Dict[str, Any] = {"tool": m.group("tool")}
    rest = (m.group("rest") or "").strip()
    if rest:
        try:
            given = json.loads(rest)
        except ValueError:
            given = {"input": rest}
        if isinstance(given, dict):
            args["arguments"] = given
    return _mk("MCP_CALL", args, 0.97, matched_by="mcp.call_explicit")


def _computer_use_named(text: str):
    m = re.match(r"^\s*computer[\s_-]?use\b[:,]?\s*(.+)$", text, re.I)
    goal = m.group(1).strip(" .?!,") if m else ""
    return _mk("COMPUTER_USE", {"goal": goal}, 0.97, matched_by="computer_use.explicit") if goal else None


def _several_commands(text: str):
    from eli.execution.routing.whole_message import several_commands
    return several_commands(text)


def _go_on(text: str):
    return _mk("CHAT", {"message": text}, 0.92, matched_by="eli.followup.go_on", allow_chat_without_evidence=True) if asks_to_go_on(text) else None


def _what_is_left(text: str) -> Dict[str, Any]:
    """What the readers before it left: ELI's rooms, an address on its own, the job in hand, a command said loosely, and talk."""
    raw, low = _normalize_text(text)
    if not raw:
        return _mk("CHAT", {"message": ""}, 0.2, matched_by="empty_input")
    for _stage_name, _stage in INTENT_STAGES:
        _hit = _stage(text, raw, low, low)
        if _hit is not None:
            return _hit
    if _is_likely_url(raw):
        return _mk("OPEN_URL", {"url": _normalize_url(raw)}, 0.99, matched_by="url.bare", entities={"url": _normalize_url(raw)})
    _known = job_in_hand_asked(raw, low) or known_talk(raw)
    if _known is not None:
        return _known
    return _mk("CHAT", {"message": raw}, 0.6, matched_by="fallback.chat")


READERS = (
    ("timestamp_and_shell_followup", lambda t: commands_given(t) or timestamps_to_check(t)),
    ("pending_proposal_confirm", answer_to_the_last_reply),
    ("read_linked_page", linked_page),
    ("of_a_command", lambda t: the_rest(t) or of_a_command(t)),
    ("parser", _the_parser),
    ("runtime_question", _runtime_question),
    ("report_question", _report_question),
    ("mcp_explicit", _mcp_tool_named),
    ("computer_use_explicit", _computer_use_named),
    ("precedence", classify_precedence_route),
    ("agenda", calendar_asked),
    ("resume_task_pre_route", task_to_resume),
    ("multi_command_prepass", _several_commands),
    ("schedule_prepass", work_for_later),
    ("set_user_name", gives_a_name),
    ("set_communication_style", way_of_speaking),
    ("of_a_report", of_a_report),
    ("followup_passthrough", _go_on),
    ("files", file_work),
    ("lookups", lambda t: looked_up(t, alone=False) or web_search_told(t) or changes_out_there(t)),
    ("remembered", remembered),
    ("not_done", not_done),
    ("core_router", _what_is_left),
)
_OF_THE_CONVERSATION = frozenset(("timestamp_and_shell_followup", "pending_proposal_confirm", "read_linked_page"))
_BY_THEIR_WORDS = frozenset((
    "schedule_prepass", "files", "lookups", "remembered", "core_router"))
_TOLD_ALREADY = frozenset((
    "pending_proposal_confirm", "of_a_command", "of_a_report", "not_done", "mcp_explicit", "computer_use_explicit", "multi_command_prepass"))


def _told_to(text, candidate):
    try:
        from eli.execution.route_contracts import fits
        from eli.runtime.command_splitter import without_correction_lead
        return fits(without_correction_lead(text), candidate)
    except Exception:
        log.debug("fits check failed", exc_info=True)
        return True


def _carried_out(stage_name, text, candidate) -> bool:
    """Whether a stage's match is carried out. By what the action does, not only by which
    stage matched it: every stage's rules match words, and "you remind me of my brother" set
    an alarm from a stage the six word-rule stages did not include. An action that changes
    something is carried out only when a sentence of the message tells ELI to do it
    (route_contracts.fits); a word-rule stage's reading action only when it was asked for."""
    if stage_name in _TOLD_ALREADY or not isinstance(candidate, dict):
        return True
    try:
        from eli.execution.route_contracts import (asks_what_was_done, cannot_take, changes_something,
                                                   does_work)
        action = candidate.get("action")
        mismatch = cannot_take(text, candidate)
        if mismatch:
            log.debug("[ROUTER] %s is not for this: %s", action, mismatch)
            return False
        if (changes_something(action) or does_work(action)) and asks_what_was_done(text):
            return False
        if stage_name in _BY_THEIR_WORDS or changes_something(action):
            return _told_to(text, candidate)
    except Exception:
        log.debug("route gate failed", exc_info=True)
    return True


def _finished(raw, out):
    """What every route gets before it is carried out: a fragment settled, and for a question about the user the question
    itself, with what of them it asks. Neither names an action the stages did not."""
    from eli.execution.route_contracts import identity_scope
    out = half_heard(raw, out)
    action = str((out or {}).get("action") or "").upper() if isinstance(out, dict) else ""
    if action in ("PERSONAL_MEMORY_SUMMARY", "USER_IDENTITY_SUMMARY"):
        asked = {"question": str(raw or ""), **({"identity_scope": identity_scope(raw)} if action == "USER_IDENTITY_SUMMARY" else {})}
        out = dict(out, args={**dict(out.get("args") or {}), **asked})
    return out


def read_one(text: str) -> Dict[str, Any]:
    """The message as one command: the first reader that knows it, when the message tells ELI to do what that reader made of it."""
    text = str(text or "")
    traced = os.environ.get("ELI_PIPELINE_TRACE", "").strip().lower() in ("1", "true", "yes", "on")
    began = time.perf_counter()
    result, read_by, not_told = None, "not_an_instruction", None
    for name, reader in READERS:
        try:
            found = reader(text)
        except Exception:
            log.warning("[ROUTER] stage %s failed on this message, the next ones read it", name, exc_info=True)
            continue
        if found is None:
            continue
        if _carried_out(name, text, found):
            result, read_by = found, name
            break
        not_told = not_told or {"action": str(found.get("action") or ""), "stage": name,
                                "matched_by": str((found.get("meta") or {}).get("matched_by") or "")}
    if result is None or not_told and str(result.get("action") or "").upper() in ("", "CHAT", "NOOP"):
        result = _mk("CHAT", {"message": text}, 0.6, matched_by="router.not_an_instruction", allow_chat_without_evidence=True,
                     meta_extra={"not_told": not_told} if not_told else None)
        read_by = "not_an_instruction"
    if read_by not in _OF_THE_CONVERSATION:
        named = catalogue_phrase(text)
        if (named is not None and str(result.get("action") or "").upper() != named["action"]
                and _carried_out("catalogue_phrase", text, named)):
            result, read_by = named, "catalogue_phrase"
    result = _finished(text, result)
    result["meta"] = {"priority_pipeline_stage": read_by, **(result.get("meta") or {})}
    if traced:
        log.debug("[PIPELINE][ROUTER] action=%s confidence=%s stage=%s ms=%.2f", result.get("action"), result.get("confidence"),
                  read_by, (time.perf_counter() - began) * 1000.0)
    return result


__all__ = ["READERS", "read_one"]
