"""
Habit scheduler – runs in background and executes habit rules at the correct times.
"""

import time
import threading
import re
import sqlite3
from datetime import datetime, timedelta
from typing import Dict, Optional
from eli.memory import get_memory
from eli.planning.routine_stats import CLUSTER_GAP_MIN
from eli.planning.routines import AT_START

from eli.utils.log import get_logger
log = get_logger(__name__)


def slot_today(rule: Dict) -> Optional[datetime]:
    """When a rule with a clock time runs today; None for one without, or not on this day of the week."""
    try:
        due = datetime.now().replace(hour=int(rule['hour']), minute=int(rule['minute']), second=0, microsecond=0)
    except (KeyError, TypeError, ValueError):
        return None
    if rule.get('trigger') or (rule.get('days') and due.weekday() not in rule['days']):
        return None
    return due


class HabitScheduler:
    def __init__(self):
        self.memory = get_memory()
        try:
            _n = self.memory.disable_invalid_habit_rules()
            if _n:
                log.info(f"[SCHEDULER] Disabled {_n} invalid/legacy habit rule(s) "
                         f"(no valid scheduled time or bare-token command)")
        except Exception as e:
            log.debug(f"[SCHEDULER] habit self-heal skipped: {e}")
        self.running = True
        self._started_rules = False
        self._fired_keys: set = self._load_fired()
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def _run_loop(self):
        """Every 30 seconds, the rules that are due: at their time, or within CLUSTER_GAP_MIN of it when ELI was closed
        or at work on another then."""
        while self.running:
            now = datetime.now()
            self._fired_keys = {k for k in self._fired_keys if k[1][:8] == now.strftime("%Y%m%d")}

            try:
                rules = self.memory.get_habit_rules(enabled_only=True)
            except sqlite3.OperationalError as e:
                if "no such table" in str(e):
                    rules = []
                else:
                    raise

            if not self._started_rules and self._ready():
                self._started_rules = True
                for rule in rules:
                    if rule.get('trigger') == AT_START:
                        self._execute_rule(rule)

            for rule in rules:
                due = slot_today(rule)
                if due is None or not due <= now <= due + timedelta(minutes=CLUSTER_GAP_MIN):
                    continue
                _key = (rule.get('id'), due.strftime("%Y%m%d%H%M"))
                if _key in self._fired_keys:
                    continue
                self._fired_keys.add(_key)
                self._save_fired()
                self._execute_rule(rule)

            time.sleep(30)

    @staticmethod
    def _ready() -> bool:
        """Whether ELI can answer yet: a model is loaded, or somebody is talking to it without one."""
        from eli.cognition.inference_broker import model_ready, seconds_since_foreground
        return model_ready() or seconds_since_foreground() < time.monotonic()

    @staticmethod
    def _fired_path():
        from eli.core.paths import data_dir
        return data_dir() / "habit_fired.json"

    def _load_fired(self) -> set:
        try:
            import json
            return {(k[0], k[1]) for k in json.loads(self._fired_path().read_text(encoding="utf-8"))}
        except Exception:
            return set()

    def _save_fired(self) -> None:
        try:
            import json
            from eli.core.secure_io import secure_write_text
            secure_write_text(self._fired_path(), json.dumps(sorted(self._fired_keys, key=str)), mode=0o644)
        except Exception:
            log.debug("habit run keys not saved", exc_info=True)

    def _execute_rule(self, rule: Dict):
        """Run a habit rule and record its execution."""
        try:
            command = rule['command']
        except (KeyError, TypeError):
            log.debug(f"[SCHEDULER] Skipping malformed rule (missing command): {rule!r}")
            return

        _cmd = str(command).strip()
        if _cmd and re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", _cmd):
            log.debug(f"[SCHEDULER] Skipping bare ACTION-token rule "
                      f"'{rule.get('name','?')}' (command={_cmd!r} is not a routine)")
            return

        from eli.execution.shell_gate import check_command, written_for_the_shell
        refused = None
        if written_for_the_shell(_cmd):
            from eli.core.runtime_settings import load_settings
            if not (load_settings() or {}).get("habit_shell_enabled", True):
                refused = {"content": "habit_shell_enabled is off, so a habit's shell line is not run"}
            else:
                refused = check_command(_cmd)
        if refused:
            why = str(refused.get("content") or "refused by the shell gate")
            log.warning("[SCHEDULER] habit '%s' was not run: %s", rule.get("name", "?"), why)
            print(f"   ⛔ Refused: habit '{rule.get('name', '?')}' was not run ({why})")
            return

        log.debug(f"[SCHEDULER] Executing habit '{rule.get('name', '?')}': {command}")

        try:
            from eli.kernel.engine import get_engine
            engine = get_engine()
            result = engine.process(command, source="habit")
            if isinstance(result, dict):
                _ok = bool(result.get("ok"))
                _content = str(
                    result.get("content")
                    or result.get("response")
                    or result.get("message")
                    or result.get("text")
                    or ""
                )
                _error = str(result.get("error") or "Unknown error")
            else:
                _content = str(result or "")
                _ok = False
                _error = "no structured result, so the run is unverified"

            self._tell(rule, _content if _ok else _error, _ok)
            if _ok:
                print(f"   ✅ Success: {_content[:60]}")
            elif not isinstance(result, dict):
                print(f"   ⚠️ Unverified: {_error}")
            else:
                print(f"   ❌ Failed: {_error}")
        except Exception as e:
            print(f"   ❌ Error: {e}")

        self.memory.record_habit_run(rule['id'])

    @staticmethod
    def _tell(rule: Dict, said: str, ok: bool) -> None:
        """Say in the chat what came of a habit: it ran for the user, who saw nothing of it but the terminal's line."""
        from eli.planning.proactive_daemon import get_daemon, is_running
        if said and is_running()["running"]:
            get_daemon().say(said, kind="habit_result", name=str(rule.get("name") or ""), ok=ok)

    def run_now(self, rule: Dict) -> None:
        """Fire a rule immediately, off-thread. Used for catch-up when a habit is
        confirmed AFTER its scheduled time has already passed today — so the user
        doesn't wait until tomorrow for the habit they just approved. Reuses the
        same execution + run-record path; runs in a daemon thread so it never blocks
        the confirming turn (and avoids re-entrancy with the calling engine.process)."""
        due = slot_today(rule)
        if due:
            self._fired_keys.add((rule.get('id'), due.strftime("%Y%m%d%H%M")))
            self._save_fired()
        threading.Thread(target=self._execute_rule, args=(rule,),
                         daemon=True, name="eli-habit-runnow").start()

    def stop(self):
        self.running = False

_scheduler = None
def get_scheduler():
    global _scheduler
    if _scheduler is None:
        _scheduler = HabitScheduler()
    return _scheduler
