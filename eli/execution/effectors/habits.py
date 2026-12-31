"""Habits effector — CONFIRM_HABIT, DECLINE_HABIT (habit-offer yes/no)."""
from __future__ import annotations



from eli.utils.log import get_logger

log = get_logger(__name__)


def _h_confirm_habit(a, args):
    from eli.planning.habits import habit_offered
    from eli.memory import get_memory as _get_mem
    from eli.runtime.pending_proposal import withdraw
    pending = dict(args) if isinstance(args, dict) and args.get('rule_id') is not None else habit_offered()
    withdraw('CONFIRM_HABIT')
    if not pending:
        msg = "There's no habit offer waiting for a yes/no right now."
        return {'ok': True, 'action': a, 'content': msg, 'response': msg}
    rid = int(pending.get('rule_id', -1))
    mem = _get_mem()
    rule = next((r for r in mem.get_habit_rules(enabled_only=False) if r['id'] == rid), pending)
    name = rule.get('name') or 'that habit'
    from eli.cognition import thoughts
    thoughts.settle(f"habit:{rid}", "accepted" if a == 'CONFIRM_HABIT' else "declined", how="the user said so")
    try:
        if a == 'CONFIRM_HABIT':
            ok = mem.set_habit_rule_enabled(rid, True) if hasattr(mem, 'set_habit_rule_enabled') else False
            if not ok:
                msg = "I couldn't enable that habit (it may have been removed). Nothing activated."
                return {'ok': False, 'action': a, 'content': msg, 'response': msg,
                        'evidence_source': 'habit_confirm'}
            from datetime import datetime
            from eli.planning.habits_scheduler import get_scheduler, slot_today
            from eli.planning.routines import when_in_words
            when = when_in_words(rule)
            due = slot_today(rule)
            missed = bool(due and due < datetime.now())
            if missed:
                get_scheduler().run_now(rule)
            msg = (f"Done. I'll do “{rule.get('command') or name}” {when} from now on. "
                   + ("Today's time has passed already, so I'm doing it now. " if missed else "")
                   + "You can change it or turn it off in the Habits tab.")
            return {'ok': True, 'action': a, 'content': msg, 'response': msg,
                    'evidence_source': 'habit_confirm'}
        else:
            msg = f"No problem — I won't add “{name}”. I'll stop suggesting it."
            return {'ok': True, 'action': a, 'content': msg, 'response': msg,
                    'evidence_source': 'habit_decline'}
    except Exception as _hx:
        msg = f"Habit update failed: {_hx}"
        return _raised(a, _hx, msg)


from eli.execution.effectors.registry import raised as _raised, register as _register

for _action, _fn in {
    "CONFIRM_HABIT": _h_confirm_habit,
    "DECLINE_HABIT": _h_confirm_habit,
}.items():
    _register(_action, _fn)
