"""Timers effector: SET_ALARM, SET_TIMER, TIMER_STATUS. A timer and an alarm are reminders of the agenda (eli/runtime/agenda.py): they ring on
the second, outlive a restart, and are listed and cancelled like any other."""
from __future__ import annotations

import time

from eli.execution.effectors._base import asked_for
from eli.utils.log import get_logger

log = get_logger(__name__)


def _length(seconds: int) -> str:
    """600 is "10 minutes", 5400 is "1 hour 30 minutes"."""
    parts = [(seconds // 3600, "hour"), (seconds % 3600 // 60, "minute"), (seconds % 60, "second")]
    return " ".join(f"{n} {unit}{'s' if n != 1 else ''}" for n, unit in parts if n) or "0 seconds"


def _set(a, args, title: str, at_ts: float, said: str):
    """The reminder kept, in place of the one just set when the user corrects it."""
    from eli.runtime import agenda
    who = agenda.turn_context(args)[0]
    was = agenda.latest_reminder((a,), user_id=who) if args.get("instead") else None
    item = agenda.add_reminder(title, at_ts, user_id=who, source=a)
    if was:
        agenda.cancel([was["id"]], user_id=who)
        said = f"{said.rstrip('.')}, instead of the {was['title'][:1].lower()}{was['title'][1:]}."
    return {"ok": True, "action": a, "content": said, "response": said, "reminder": item}


def _h_timer_status(a, args):
    from eli.runtime import agenda
    now = time.time()
    rows = [r for r in agenda.between(now, float("inf"), user_id=agenda.turn_context(args)[0], kinds=("reminder",)) if r["source"] == "SET_TIMER"]
    msg = "\n".join(f"{r['title']}: {_length(int(round(r['start_ts'] - now)))} left, it rings at {time.strftime('%H:%M', time.localtime(r['start_ts']))}." for r in rows)
    msg = msg or "No timer is running."
    return {"ok": True, "action": a, "content": msg, "response": msg, "timers": rows}


def _h_set_alarm(a, args):
    if a == "SET_ALARM" and str(args.get("text") or "").strip():
        try:
            from eli.runtime import agenda as _agenda
            _who, _earlier = _agenda.turn_context(args)
            return _agenda.do_remind(args, user_id=_who, earlier=_earlier)
        except Exception as e:
            log.debug("reminder failed", exc_info=True)
            msg = f"The reminder could not be saved: {e}"
            return _raised(a, e, msg)
    try:
        duration = args.get("duration") or args.get("seconds")
        alarm_time = str(args.get("time") or args.get("alarm_time") or "").strip()

        if duration:
            from eli.execution.routing.command_parser import duration_seconds
            secs = duration_seconds(str(duration)) or int(float(duration))
            label = str(args.get("label") or "").strip()
            return _set(a, args, f"{label[:1].upper()}{label[1:]} timer ({_length(secs)})" if label else f"Timer ({_length(secs)})", time.time() + secs, f"Timer set for {_length(secs)}.")

        elif alarm_time:
            from eli.core.when import parse_when
            from eli.runtime import agenda
            day = str(args.get("day") or "").strip()
            said = f"{'at ' if alarm_time[:1].isdigit() else ''}{alarm_time} {day}" if day else alarm_time
            at, now = parse_when(said), time.time()
            if at is None:
                return asked_for(a, f"“{said}” names no time that is still to come. When should it ring?", "set an alarm for {answer}", "time")
            clock = time.strftime("%H:%M", time.localtime(at))
            secs = max(60, int(at - now) // 60 * 60)
            rings = f"{clock}, {_length(secs)} from now" if secs < 86400 else agenda.describe(at)
            return _set("SET_ALARM", args, args.get("label") or f"Alarm ({clock})", at, f"Alarm set for {rings}.")
        else:
            return (asked_for(a, "For how long?", "set a timer for {answer}", "duration") if a == "SET_TIMER" else
                    asked_for(a, "When should it ring?", "set an alarm for {answer}", "time"))
    except Exception as e:
        return _raised(a, e)


from eli.execution.effectors.registry import raised as _raised, register as _register

for _action, _fn in {
    "SET_ALARM": _h_set_alarm,
    "SET_TIMER": _h_set_alarm,
    "TIMER_STATUS": _h_timer_status,
}.items():
    _register(_action, _fn)
