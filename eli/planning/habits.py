"""What ELI could do by itself for the user: found in what they ask for, kept as rules, switched on by their yes."""

import json
import time
from collections import Counter
from datetime import datetime
from pathlib import Path
import hashlib

from eli.memory import get_memory
from eli.planning import routine_stats as _rs


from eli.utils.log import get_logger
log = get_logger(__name__)

def offer_habit(rule_id: int, name: str, hour: int, minute: int, command: str = "") -> None:
    """Keep open the offer to switch this detected habit on (pending_proposal.offer): a yes runs CONFIRM_HABIT
    with it, a no DECLINE_HABIT."""
    from eli.runtime.pending_proposal import offer
    offer("CONFIRM_HABIT", {"rule_id": int(rule_id), "name": name, "hour": int(hour), "minute": int(minute),
                            "command": command or ""},
          "add it as a habit", summary=f"add “{name}” as a habit", decline="DECLINE_HABIT")


def habit_offered():
    """The habit whose offer is open ({rule_id, name, hour, minute, command}), or None."""
    from eli.runtime.pending_proposal import offered
    return offered("CONFIRM_HABIT")


def _offered_file() -> Path:
    from eli.core.paths import data_dir
    return data_dir() / "offered_habits.json"


def _offered_ids() -> set:
    p = _offered_file()
    if not p.exists():
        return set()
    try:
        return set(int(x) for x in json.loads(p.read_text(encoding="utf-8")))
    except Exception:
        return set()


def was_offered(rule_id: int) -> bool:
    return int(rule_id) in _offered_ids()


def mark_offered(rule_id: int) -> None:
    ids = _offered_ids()
    ids.add(int(rule_id))
    try:
        from eli.core.secure_io import secure_write_text
        secure_write_text(_offered_file(), json.dumps(sorted(ids)), mode=0o644)
    except OSError:
        log.warning("the habits offered were not saved: the offer may be made again", exc_info=True)


def offer_answers(mem) -> tuple:
    """(yes, no): how the owner answered the habit offers ELI made. A rule they said yes to was switched
    on (CONFIRM_HABIT); one they said no to stays off (DECLINE_HABIT keeps it, so it is not offered
    again). The offer still waiting for an answer is neither."""
    offered = _offered_ids()
    if not offered or mem is None or not hasattr(mem, "get_habit_rules"):
        return 0, 0
    waiting = (habit_offered() or {}).get("rule_id")
    yes = no = 0
    for rule in mem.get_habit_rules(enabled_only=False) or []:
        try:
            rule = dict(rule)
            rid = int(rule.get("id", -1))
        except (TypeError, ValueError):
            continue
        if rid not in offered or rid == waiting:
            continue
        if rule.get("enabled"):
            yes += 1
        else:
            no += 1
    return yes, no


def says_yes(mem) -> float:
    """The chance that they say yes to the next offer, from their answers so far (Laplace: a half with none)."""
    yes, no = offer_answers(mem)
    return (yes + 1) / (yes + no + 2)


def _extract_hour_minute(ts):
    """Return (hour, minute), or None when the timestamp is missing or degenerate.

    Supports real unix timestamps and synthetic HHMM-style test timestamps (1000, 1001, …).
    None for None / unparseable / epoch-0, so callers skip the event instead of making a 00:00 habit.
    """
    if ts is None or ts == "":
        return None
    try:
        iv = int(float(ts))
    except (TypeError, ValueError):
        return None

    if iv <= 0:
        return None

    if iv <= 2359:
        hour, minute = iv // 100, iv % 100
        return (hour, minute) if (0 <= hour <= 23 and 0 <= minute <= 59) else None

    try:
        dt = datetime.fromtimestamp(float(ts))
    except (OverflowError, OSError, ValueError):
        return None
    return dt.hour, dt.minute


def _extract_day_key(ts):
    """Return a calendar-day key (date ordinal) for a REAL unix timestamp, or None
    for synthetic/dateless timestamps. Used to count how many *distinct days* a
    behaviour recurred on — a genuine routine repeats across days, not 3 times in
    one afternoon. Synthetic HHMM test timestamps (<=2359) carry no date, so they
    return None and detection falls back to the raw-count gate."""
    try:
        iv = int(float(ts))
    except (TypeError, ValueError):
        return None
    if iv <= 2359:
        return None
    try:
        return datetime.fromtimestamp(float(ts)).date().toordinal()
    except (OverflowError, OSError, ValueError):
        return None


def detect_habits(days: float = 0, min_occurrences: int = 3, min_days: int = 3):
    """What the user asks for again and again in the last `days` (0: one of their memory half-lives), as disabled rules
    waiting for their yes (routines.find), and as observations of what repeats."""
    from eli.planning import routines
    mem = get_memory()
    try:
        mem.purge_invalid_habit_rules()
    except Exception:
        log.debug("suppressed exception", exc_info=True)
    days = float(days or mem.adaptive_half_life())
    events = mem.get_habit_events(event_type=None, days=days)
    turns = mem.get_recent_conversation(limit=None, since=time.time() - days * 86400.0, role="user")
    is_noise = lambda action: action in mem._HABIT_NOISE_EXACT or bool(mem._HABIT_NOISE_RE.search(action))
    summary = {"suggested": 0, "shifts": [], "lapsed": []}

    made, active = routines.requests_made(events, is_noise)
    at = lambda minute: "%02d:%02d" % _rs.to_hour_minute(minute)
    for request in made.values():
        dated = [(m, d) for m, d, _ in request.uses if d is not None]
        moved = _rs.detect_shift(dated)
        lapsed = not moved and _rs.detect_lapse({d for _, d in dated}, active)
        if not (moved or lapsed):
            continue
        does = request.label or routines.asked_as(turns, request.action, request.uses[-1][2], request.read_by)
        if not does:
            continue
        summary["shifts" if moved else "lapsed"].append(does)
        _note_routine_change(mem, "shift" if moved else "lapse", does, request.command,
                             f"The user's “{does}” used to come around {at(moved['old'])} and lately comes around "
                             f"{at(moved['new'])}." if moved else
                             f"The user's “{does}” came most days they were active and has not lately.")

    from eli.runtime.home_intel import suggestions as at_home
    bar = 1 - says_yes(mem)
    found = [(r.label, r.command, routine.minute, routine.weekdays, routine.trigger, routine.why())
             for r, routine in routines.find(events, turns, bar=bar, min_days=int(min_days),
                                             min_uses=int(min_occurrences), is_noise=is_noise)]
    found += [(h["ask"][:1].upper() + h["ask"][1:], h["ask"], _rs.minute_of_day(h["hour"], h["minute"]), h["weekdays"], "",
               h["why"]) for h in at_home(min_days=int(min_days), days=days) if h["share"] >= bar]
    for label, command, minute, on, trigger, why in found:
        if suggest_habit(mem, label, command, minute=None if minute is None else int(minute) // 5 * 5, days=on,
                         trigger=trigger, why=why):
            summary["suggested"] += 1

    _write_behavior_observations(mem, *_repeated(events), min_occurrences)
    return summary


def suggest_habit(mem, label: str, command: str, *, minute=None, days=None, trigger: str = "", why: str = "") -> int:
    """Keep a request ELI could run by itself as a disabled rule, for the user to say yes to. 0 when a rule for it at
    that time is there already, switched on, off or declined."""
    from eli.planning.routines import when_in_words
    hour, minute = (None, None) if trigger else _rs.to_hour_minute(minute)
    for rule in mem.get_habit_rules(enabled_only=False):
        if (rule["command"].casefold() == command.casefold() and rule["trigger"] == trigger
                and (trigger or _rs.circular_distance(_rs.minute_of_day(rule["hour"], rule["minute"]),
                                                      _rs.minute_of_day(hour, minute)) <= _rs.CLUSTER_GAP_MIN)):
            return 0
    name = f"{label}, " + when_in_words({"hour": hour, "minute": minute, "days": days, "trigger": trigger})
    log.info("[HABIT] suggested, waiting for a yes: %s (%s)", name, why)
    rule_id = mem.add_habit_rule(name, command, hour, minute, days, enabled=False, trigger=trigger, why=why)
    from eli.cognition import thoughts
    thoughts.record("offer", name, why=[why] if why else None, chance=says_yes(mem), decision="proposed", subject=command,
                    ref=f"habit:{rule_id}")
    return rule_id


def next_offer(mem):
    """The oldest suggested rule the user was not asked about yet, as the question to ask: {rule_id, name, suggestion,
    ...}; its answer is waited for from then on. None when there is none, or something else waits for an answer."""
    from eli.planning.routines import when_in_words
    from eli.runtime.pending_proposal import get_follow_up
    if get_follow_up() is not None:
        return None
    for rule in mem.get_habit_rules(enabled_only=False):
        if rule["enabled"] or was_offered(rule["id"]) or rule["command"].casefold() == rule["name"].casefold():
            continue
        offer_habit(rule["id"], rule["name"], rule["hour"], rule["minute"], rule["command"])
        mark_offered(rule["id"])
        why = rule["why"][:1].upper() + rule["why"][1:]
        return {"rule_id": rule["id"], "name": rule["name"], "hour": rule["hour"], "minute": rule["minute"],
                "suggestion": f"I could do this for you {when_in_words(rule)}: “{rule['command']}”. "
                              + (f"{why}. " if why else "") + "Shall I? (yes/no)"}
    return None


def _repeated(events) -> tuple:
    """(how often each thing happened, an example of each) for the observations."""
    counts, examples = Counter(), {}
    for event in events:
        details = event.get("details")
        details = details if isinstance(details, dict) else {}
        etype = str(event.get("event_type") or "").strip()
        action = str(details.get("action") or details.get("command") or details.get("cmd") or etype).strip().upper()
        subject = str(details.get("path") or details.get("target") or details.get("name") or details.get("app")
                      or details.get("topic") or "").strip()
        ok = details.get("ok")
        outcome = "failed" if ok is False or str(details.get("outcome") or "").lower() == "failed" else "ok" if ok is True else ""
        if action:
            key = (etype or "event", action, subject[:120], outcome)
            counts[key] += 1
            examples.setdefault(key, details)
    return counts, examples


def _note_routine_change(mem, kind: str, request: str, command: str, text: str) -> None:
    """Record that a routine moved or stopped, once. A rule the user enabled is never changed on its own."""
    digest = hashlib.sha1(f"{kind}|{request}|{command}|{text}".encode("utf-8", "ignore")).hexdigest()[:10]
    try:
        recent = mem.get_recent_observations(limit=None, category="routine_change") \
            if hasattr(mem, "get_recent_observations") else []
        if any(digest in str((r or {}).get("content") or (r or {}).get("observation") or "") for r in recent if isinstance(r, dict)):
            return
        mem.add_observation("habit", f"[habit-{kind}:{digest}] {text} Suggest reviewing the matching rule.",
                            source="habit_detector", category="routine_change")
    except Exception:
        log.debug("routine change not recorded", exc_info=True)


def _write_behavior_observations(mem, counts: Counter, examples: dict, min_occurrences: int) -> None:
    try:
        existing = mem.get_recent_observations(limit=None, category="behavior_pattern") \
            if hasattr(mem, "get_recent_observations") else []
    except Exception:
        existing = []
    existing_text = "\n".join(str((r or {}).get("content") or (r or {}).get("observation") or "") for r in existing if isinstance(r, dict)).lower()

    for (etype, action, subject, outcome), count in counts.most_common(20):
        if count < int(min_occurrences):
            continue
        if not action:
            continue
        digest = hashlib.sha1(f"{etype}|{action}|{subject}|{outcome}".encode("utf-8", "ignore")).hexdigest()[:10]
        if digest in existing_text:
            continue
        subject_part = f" subject={subject!r}" if subject else ""
        outcome_part = f" outcome={outcome}" if outcome else ""
        observation = (
            f"[habit:{digest}] Repeated runtime pattern seen {count}x in the last window: "
            f"event={etype or 'event'} action={action}{subject_part}{outcome_part}. "
            "Use this as routing context before retrying the same behavior."
        )
        try:
            mem.add_observation("habit", observation, source="habit_detector", category="behavior_pattern")
        except Exception:
            log.debug("suppressed exception", exc_info=True)

