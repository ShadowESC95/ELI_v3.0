"""Natural-language "when" parsing — the single owner for scheduling times.

`now` is injectable, and unparseable input returns None so the caller asks the user rather than
inventing a time; only an explicit "overnight"/"tonight" means 02:00.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timedelta
from typing import Optional

OVERNIGHT_HOUR = 2
_TOMORROW_DEFAULT_HOUR = 9

_IN_DAYS = re.compile(r"\bin (\d+) (day|week)s?\b")
_FROM_NOW = re.compile(r"\b(?:in|from now|after)\b")
_SHORT_DAY = re.compile(r"\b(?:mon|tues?|wed|thurs?|fri|sat|sun)\b")
_LATE = re.compile(r"\b(?:afternoon|evening|tonight|night)\b")


def parse_when(text: str, *, now: Optional[datetime] = None,
               default: Optional[str] = None) -> Optional[float]:
    """Parse `text` into a unix timestamp: an exact date and time, a length from now, or a time of day on the day named with
    it (the agenda's readers say which), an hour without am, pm or a part of the day taken as said.

    Returns None when no time can be determined, or the one named has passed: callers must then ask the user instead of
    inventing one. Pass default="overnight" to keep the legacy next-02:00 behaviour for callers that genuinely want it.
    """
    from eli.execution.routing.command_parser import _DURATION, clock_time, duration_seconds, in_digits
    from eli.runtime import agenda
    t = " ".join(in_digits(str(text or "")).lower().split())
    now = now or datetime.now()
    if not t:
        return _default_ts(now, default)
    if re.match(r"\d{4}-\d\d-\d\d[t ]\d", t):
        try:
            exact = datetime.fromisoformat(t.upper()).timestamp()
            return exact if exact > now.timestamp() else None
        except ValueError:
            pass
    t = _SHORT_DAY.sub(lambda m: next(day for day in agenda._WEEKDAYS if day.startswith(m.group())), t)
    said = f"at {t}" if t.isdigit() else re.sub(r"\baround\b", "at", t)
    clock, length, days = clock_time(said), duration_seconds(t), _IN_DAYS.search(t)
    if clock is None and length and (_FROM_NOW.search(t) or not _DURATION.sub("", t).strip()):
        return now.timestamp() + length
    if clock is None and days:
        return (now + timedelta(**{f"{days.group(2)}s": int(days.group(1))})).timestamp()

    named = agenda.parse_when(said, now)
    dated = named is not None and named.has_date
    tonight = bool(re.search(r"\btonight\b", t))
    overnight = tonight or bool(re.search(r"\bovernight\b", t))
    if clock is not None:
        hh, mm = (int(n) for n in clock.split(":"))
        if hh < 12 and _LATE.search(t) and not (hh < 5 and overnight) and not re.search(r"\d\s*a\.?m\b", t):
            hh += 12
    elif overnight:
        return _overnight_ts(now)
    elif not dated:
        return _default_ts(now, default)
    else:
        hh, mm = (named.start.hour, named.start.minute) if named.has_time else (_TOMORROW_DEFAULT_HOUR, 0)

    target = datetime.combine(named.start.date() if dated else now.date(), time(hh, mm))
    if target <= now and dated and agenda._WEEKDAY.search(t) and not re.search(r"\btoday\b", t):
        target += timedelta(days=7)
    if target > now:
        return target.timestamp()
    if dated and not tonight:
        return None
    return (target + timedelta(days=1)).timestamp()


def _overnight_ts(now: datetime) -> float:
    target = now.replace(hour=OVERNIGHT_HOUR, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return target.timestamp()


def _default_ts(now: datetime, default: Optional[str]) -> Optional[float]:
    if default == "overnight":
        return _overnight_ts(now)
    return None


def describe(ts: float) -> str:
    """Human-readable form for confirmations and task listings."""
    return datetime.fromtimestamp(float(ts)).strftime("%H:%M on %a %d %b")
