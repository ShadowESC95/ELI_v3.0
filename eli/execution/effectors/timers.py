"""Timers effector: SET_ALARM, SET_TIMER, TIMER_STATUS. A timer and an alarm are reminders of the agenda (eli/runtime/agenda.py): they ring on
the second, outlive a restart, and are listed and cancelled like any other."""
from __future__ import annotations

import time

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
        alarm_time = args.get("time") or args.get("alarm_time")

        if duration:
            secs = int(duration)
            label = str(args.get("label") or "").strip()
            return _set(a, args, f"{label[:1].upper()}{label[1:]} timer ({_length(secs)})" if label else f"Timer ({_length(secs)})", time.time() + secs, f"Timer set for {_length(secs)}.")

        elif alarm_time:
            from datetime import datetime as _dt, timedelta as _td
            import re as _re_alarm
            now = _dt.now()
            try:
                _s = str(alarm_time).strip().lower()
                _force_tomorrow = "tomorrow" in _s
                _s = _re_alarm.sub(r"\b(tomorrow|at|hours|hrs|o'?clock)\b", " ", _s)
                if "noon" in _s:
                    target_h, target_m = 12, 0
                elif "midnight" in _s:
                    target_h, target_m = 0, 0
                else:
                    _ampm = "pm" if _re_alarm.search(r"\bpm\b|pm$", _s) else (
                        "am" if _re_alarm.search(r"\bam\b|am$", _s) else None)
                    _s2 = _s.replace("am", " ").replace("pm", " ").replace(".", ":")
                    _m = _re_alarm.search(r"(\d{1,2})(?::(\d{1,2}))?", _s2)
                    if not _m:
                        raise ValueError(f"no recognisable time in {alarm_time!r}")
                    target_h = int(_m.group(1))
                    target_m = int(_m.group(2) or 0)
                    if _ampm == "pm" and target_h < 12:
                        target_h += 12
                    elif _ampm == "am" and target_h == 12:
                        target_h = 0
                if not (0 <= target_h <= 23 and 0 <= target_m <= 59):
                    raise ValueError(f"time out of range: {target_h:02d}:{target_m:02d}")
                target = now.replace(hour=target_h, minute=target_m, second=0, microsecond=0)
                if _force_tomorrow or target <= now:
                    target = target + _td(days=1)
                alarm_time = f"{target_h:02d}:{target_m:02d}"
                secs = int((target - now).total_seconds())
                return _set("SET_ALARM", args, args.get("label") or f"Alarm ({alarm_time})", target.timestamp(),
                            f"Alarm set for {alarm_time}, {_length(max(60, secs // 60 * 60))} from now.")
            except Exception as e:
                return {"ok": False, "action": a, "error": f"Bad time format: {e}", "content": f"Bad time format: {alarm_time}", "response": f"Bad time format: {alarm_time}"}
        else:
            return {"ok": False, "action": a, "error": "No duration or time specified", "content": "No duration or time specified", "response": "No duration or time specified"}
    except Exception as e:
        return _raised(a, e)


from eli.execution.effectors.registry import raised as _raised, register as _register

for _action, _fn in {
    "SET_ALARM": _h_set_alarm,
    "SET_TIMER": _h_set_alarm,
    "TIMER_STATUS": _h_timer_status,
}.items():
    _register(_action, _fn)
