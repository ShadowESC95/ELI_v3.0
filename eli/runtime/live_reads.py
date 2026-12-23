"""What ELI can read about the present in a moment, read for the turn that is about it.

Facts that were one tool call away were denied ("I don't have a live feed of your screen") until the
person called the tool themselves. Each read here is cheap and changes nothing, and runs only when the
message is about what it reads, so the rest of the time the prompt is as it was.
"""
from __future__ import annotations

import re
from typing import Any, List

from eli.utils.log import get_logger

log = get_logger(__name__)

_ABOUT_MEDIA = re.compile(
    r"\b(?:watch\w*|playing|listening|song|track|album|film|movie|series|episode|show|music|spotify|youtube|paused|feed)\b",
    re.I)
_ABOUT_WORK = re.compile(
    r"\b(?:pdfs?|jobs?|folders?|files?|documents?|papers?|background|progress|eta|remaining|finish\w*|done|started|running|"
    r"working\s+on|queue\w*|them)\b", re.I)


_ASKS_WHAT_WAS_FOUND = re.compile(r"\b(?:find|found|say|says|said|conclu\w*|results?|findings?|summary|report)\b", re.I)
_NAMES_OWN_WORK = re.compile(
    r"\b(?:the|my|your|those|these|that|this|them)\s+(?:\w+\s+)?(?:pdfs?|jobs?|papers?|folders?|documents?|analysis|scan|files?)\b",
    re.I)


# ELI's own databases. Asked to pull its own records, it wrote a script that searched the home folder for "the four
# stores by name" and read the blank templates kept beside them: where they are is one read of its paths.
_ABOUT_OWN_STORES = re.compile(
    r"\b(?:databases?|dbs?|sqlite\w*|(?:user|agent|memory|data|your|my|own|the|these|those)\s+stores?)\b", re.I)


def _stores_line() -> str:
    from eli.core.paths import agent_db_path, db_dir, user_db_path
    folder = db_dir()
    names = sorted(p.name for p in folder.glob("*.sqlite3")) if folder.is_dir() else []
    return (f"ELI's own databases, where this install keeps them (read from its paths now): {folder}"
            + (f", holding {', '.join(names)}" if names else ", which holds none yet")
            + f". The user's memory is {user_db_path()} and ELI's own is {agent_db_path()}. A copy under "
            "config/templates/db is a blank one a new install starts from, with no rows in it.")


def about_own_work(text: Any) -> bool:
    """A message about work ELI has on record: the answer is in the job record, not out in the world."""
    if not _NAMES_OWN_WORK.search(str(text or "")):
        return False
    from eli.runtime.background_tasks import work_block
    return bool(work_block())


def _media_line() -> str:
    from eli.execution.effectors.media import now_playing
    return str((now_playing() or {}).get("content") or "").strip()


def measured_health(evidence: Any) -> str:
    """What the status report's own check found. It said "All core systems nominal" whatever that was."""
    concerns = ((evidence or {}).get("runtime_health") or {}).get("concerns") if isinstance(evidence, dict) else None
    if not concerns:
        return ""
    if len(concerns) == 1 and str(concerns[0]).startswith("none"):
        return "The running settings are within what the hardware profile recommends."
    return "Concerns: " + "; ".join(str(c) for c in concerns) + "."


def live_facts(text: Any) -> str:
    """The reads this message is about, as lines for the prompt; empty when it is about none."""
    said = str(text or "")
    out: List[str] = []
    from eli.cognition.supplied_in_message import worked_out
    sums = worked_out(said)
    if sums:
        out.append(f"Worked out from the numbers in this message, so state these as they are: {sums}.")
    if _ABOUT_MEDIA.search(said):
        try:
            line = _media_line()
            if line:
                out.append(f"Playing on this machine right now, read from its media session this moment: {line}")
        except Exception as e:
            log.debug("media read skipped", exc_info=True)
            out.append(f"The media session on this machine could not be read just now ({e}).")
    # Asked about its own speed, model, hardware or load: the loader's report and the model file's own facts.
    from eli.cognition.self_claims import asks_about_own_runtime
    if asks_about_own_runtime(said):
        try:
            from eli.runtime.truth_report import load_record_lines
            lines = load_record_lines()
            if lines:
                out.append("ELI's model and its load, from the loader's own report of the load in force (state "
                           "these as they are; a figure or a cause that is not here or in the turn record is not "
                           "known):\n" + "\n".join(lines))
        except Exception as e:
            log.debug("load read skipped", exc_info=True)
            out.append(f"The loader's report could not be read just now ({e}).")
    if _ABOUT_OWN_STORES.search(said):
        try:
            out.append(_stores_line())
        except Exception as e:
            log.debug("store paths read skipped", exc_info=True)
            out.append(f"Where ELI keeps its databases could not be read just now ({e}).")
    if _ABOUT_WORK.search(said):
        try:
            from eli.runtime.background_tasks import latest_report, work_block
            block = work_block()
            if block:
                out.append(block)
            report = latest_report() if _ASKS_WHAT_WAS_FOUND.search(said) else ""
            if report:
                out.append(f"What the last finished job reported:\n{report}")
        except Exception as e:
            log.debug("job read skipped", exc_info=True)
            out.append(f"The job record could not be read just now ({e}).")
    return "\n\n".join(out)
