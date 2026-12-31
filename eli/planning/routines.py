"""What the user asks for so regularly that ELI could do it by itself: at a clock time, or whenever they start.

A request is a routine at a cue when it came at most of the chances that cue gave: the days they used ELI, the times they
started it. How sure it must be comes from how they answer such offers (habits.offer_answers)."""
from __future__ import annotations

import contextvars
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from eli.planning import routine_stats as rs
from eli.utils.log import get_logger

log = get_logger(__name__)

AT_START = "start"
_KEPT_ELSEWHERE = frozenset(("OPEN_APP", "SMART_HOME"))
"""Actions whose uses have a record of their own: an app's launches, a device's uses (runtime/home_intel)."""
_WEEK = ((0, 1, 2, 3, 4, 5, 6), (0, 1, 2, 3, 4), (5, 6), *((d,) for d in range(7)))
_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass
class Request:
    """One thing asked for, each time it was: (minute of the day, day or None, when)."""
    label: str
    command: str
    action: str = ""
    read_by: str = ""
    uses: List[Tuple[float, Optional[int], float]] = field(default_factory=list)


@dataclass
class Routine:
    done: int
    chances: int
    trigger: str = ""
    minute: Optional[float] = None
    weekdays: Optional[List[int]] = None

    @property
    def share(self) -> float:
        """The chance of it at the next such chance, from those there were (Laplace)."""
        return (self.done + 1) / (self.chances + 2)

    def why(self) -> str:
        if not self.chances:
            return ""
        if self.trigger == AT_START:
            return f"you asked for it {self.done} of the last {self.chances} times you started"
        if self.weekdays is None:
            return f"you did it on {self.done} of the last {self.chances} days you used ELI"
        return f"you did it on {self.done} of the last {self.chances} {_days_in_words(self.weekdays)} you used ELI"


def _days_in_words(days: Iterable[int]) -> str:
    which = tuple(sorted(set(days)))
    return {(0, 1, 2, 3, 4): "weekdays", (5, 6): "weekend days"}.get(which) or ", ".join(_DAY_NAMES[d] + "s" for d in which)


def when_in_words(rule: Dict[str, Any]) -> str:
    """When a habit rule runs, as every place that shows one says it."""
    if str(rule.get("trigger") or "") == AT_START:
        return "whenever ELI starts"
    at = "%02d:%02d" % (int(rule.get("hour") or 0), int(rule.get("minute") or 0))
    days = [int(d) for d in (rule.get("days") or []) if str(d).isdigit() and 0 <= int(d) < 7]
    if not days or len(set(days)) == 7:
        return f"every day at {at}"
    return f"on {_days_in_words(days)} at {at}"


def about(rule: Dict[str, Any]) -> str:
    """A habit rule in a sentence or two: when it runs, and what it was suggested from."""
    return " ".join(f"{part[:1].upper()}{part[1:]}." for part in (when_in_words(rule), str(rule.get("why") or "")) if part)


def clock_routine(uses: Sequence[Tuple[float, Optional[int]]], active: Set[int], min_days: int,
                  min_uses: int) -> List[Routine]:
    """The clock times a request comes at, each on the days of the week it fits best. Uses without a date (none in a
    real store) count by their number alone."""
    out: List[Routine] = []
    for cluster in rs.cluster_times(uses):
        days = {d for d in cluster.days if d is not None}
        if not days:
            if len(cluster.minutes) >= min_uses:
                out.append(Routine(len(cluster.minutes), 0, minute=cluster.centre))
            continue
        best: Optional[Routine] = None
        for week in _WEEK:
            on = {d for d in days if date.fromordinal(d).weekday() in week}
            if len(on) < min_days:
                continue
            chances = {d for d in active | days if d >= min(days) and date.fromordinal(d).weekday() in week}
            found = Routine(len(on), len(chances), minute=cluster.centre, weekdays=None if len(week) == 7 else list(week))
            if best is None or found.share > best.share:
                best = found
        if best:
            out.append(best)
    return out


def start_routine(times: Sequence[float], starts: Sequence[float], min_days: int) -> Optional[Routine]:
    """The request as something asked for soon after starting ELI."""
    near = rs.CLUSTER_GAP_MIN * 60.0
    first = min(times, default=0.0)
    chances = [s for s in starts if s + near >= first]
    done = [s for s in chances if any(0.0 <= t - s <= near for t in times)]
    if len({datetime.fromtimestamp(s).date() for s in done}) < min_days:
        return None
    return Routine(len(done), len(chances), trigger=AT_START)


def asked_as(turns: Sequence[Dict[str, Any]], action: str, when: float, read_by: str = "") -> str:
    """The words the user asked for `action` with: the message before `when`, or the part of it that asks for that and
    nothing else. "" when those words alone would not ask for it again ("yes", "do it"). Words the model read
    (`read_by`) are left to it again when they are an instruction by their form."""
    from eli.runtime.command_splitter import read_message, tells_by_form
    said = next((str(t.get("content") or "") for t in reversed(turns) if float(t.get("timestamp") or 0) <= when), "")
    if not said:
        return ""
    parts = [p["tells"] or p["said"] for p in read_message(said, chains=True)]
    for part in [said] + (parts if len(parts) > 1 else []):
        reads = _reads_as(part)
        if reads == action or (reads == "CHAT" and read_by.startswith("llm_intent") and tells_by_form(part)):
            return " ".join(part.split()).rstrip(" .!?")
    return ""


def _reads_as(words: str) -> str:
    """The action these words ask for on their own: read in no conversation, so nothing left open answers them."""
    from eli.execution.router_enhanced import route
    from eli.kernel import request_context as rc

    def alone() -> str:
        rc.user_id_var.set("routines")
        rc.session_id_var.set("routines")
        rc.turn_facts_var.set({"autonomous": True})
        return str((route(words) or {}).get("action") or "").upper()
    return contextvars.copy_context().run(alone)


def asks_for(words: str, can: Iterable[str]) -> bool:
    """Whether these words, on their own, ask ELI for one of the actions in `can`, or for something it tells or writes."""
    from eli.runtime.command_splitter import read_message
    reads = _reads_as(words)
    return reads in can or (reads == "CHAT" and all(p["tells"] for p in read_message(words)))


def requests_made(events: Iterable[Dict[str, Any]], is_noise) -> Tuple[Dict[tuple, Request], Set[int]]:
    """(what was asked for and worked, the days ELI was used) from the habit events."""
    from eli.planning.habits import _extract_day_key, _extract_hour_minute
    made: Dict[tuple, Request] = {}
    active: Set[int] = set()
    for event in events:
        details = event.get("details")
        if not isinstance(details, dict):
            continue
        ts = event.get("timestamp")
        day, at = _extract_day_key(ts), _extract_hour_minute(ts)
        if day is not None:
            active.add(day)
        if at is None:
            continue
        kind, app = str(event.get("event_type") or ""), str(details.get("app") or "")
        action = str(details.get("action") or "").upper()
        if kind == "app_launch" and app:
            cmd = details.get("cmd")
            command = " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd or app)
            held = made.setdefault(("OPEN_APP", app, command), Request(f"Open {app}", command))
        elif kind == "command_result" and action and action not in _KEPT_ELSEWHERE and details.get("ok") is True \
                and details.get("found") is not False and not is_noise(action):
            args = json.dumps(details.get("args") or {}, sort_keys=True, default=str)
            held = made.setdefault((action, args), Request("", "", action))
            held.read_by = str(details.get("matched_by") or "")
        else:
            continue
        held.uses.append((rs.minute_of_day(*at), day, float(ts)))
    return made, active


def usual_hours(turns: Sequence[Dict[str, Any]]) -> List[Tuple[int, float]]:
    """The hours of the day the user talks to ELI, each with the share of their days it was so, the surest first."""
    days: Dict[int, Set[date]] = {}
    for turn in turns:
        if turn.get("timestamp"):
            at = datetime.fromtimestamp(float(turn["timestamp"]))
            days.setdefault(at.hour, set()).add(at.date())
    every = len(set().union(*days.values())) if days else 0
    return sorted(((h, len(d) / every) for h, d in days.items()), key=lambda x: (-x[1], x[0]))


def session_starts(turns: Sequence[Dict[str, Any]]) -> List[float]:
    """When each conversation began: the first message of each."""
    first: Dict[str, float] = {}
    for turn in turns:
        at = float(turn.get("timestamp") or 0)
        key = str(turn.get("session_id") or "")
        if key and at:
            first[key] = min(at, first.get(key, at))
    return sorted(first.values())


def find(events: Iterable[Dict[str, Any]], turns: Sequence[Dict[str, Any]], *, bar: float, min_days: int,
         min_uses: int, is_noise) -> List[Tuple[Request, Routine]]:
    """Each request with the routines it is sure enough to be offered as (share at least `bar`)."""
    made, active = requests_made(events, is_noise)
    active |= {datetime.fromtimestamp(float(t["timestamp"])).date().toordinal() for t in turns if t.get("timestamp")}
    starts = session_starts(turns)
    out: List[Tuple[Request, Routine]] = []
    for request in made.values():
        found = clock_routine([(m, d) for m, d, _ in request.uses], active, min_days, min_uses)
        opening = start_routine([t for _, _, t in request.uses], starts, min_days)
        found = [r for r in found + ([opening] if opening else []) if not r.chances or r.share >= bar]
        if not found:
            continue
        if opening in found and any(r is not opening for r in found):
            found = [max(found, key=lambda r: r.share)]
        if request.action:
            request.command = asked_as(turns, request.action, request.uses[-1][2], request.read_by)
            request.label = request.command[:1].upper() + request.command[1:]
        if request.command:
            out += [(request, routine) for routine in found]
    return out

