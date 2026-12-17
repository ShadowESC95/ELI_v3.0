from __future__ import annotations

import json
import re
import os
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Any, Optional

from eli.planning.goal_models import GoalSpec
from eli.utils.log import get_logger

log = get_logger(__name__)

# One read-modify-write of goals.json at a time in this process; several parts of ELI write it.
_STORE_LOCK = threading.RLock()


class GoalStoreUnreadable(RuntimeError):
    """goals.json is there but is not a list of goals. It is left as it is (a copy is kept aside) and
    nothing is written over it: a writer that read it as empty used to save a store holding only
    its own goal, and every other goal and task was gone."""


def _default_goal_store() -> Path:
    env = os.environ.get("ELI_GOAL_STORE", "").strip()
    if env:
        return Path(env).expanduser()
    from eli.core.paths import get_paths
    return Path(get_paths().artifacts_dir) / "runtime" / "goals.json"


def goal_store_path() -> Path:
    path = _default_goal_store()
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _atomic_write(path: Path, text: str) -> None:
    """A scratch file of its own for every write, then one rename: a shared goals.json.tmp let two
    writers interleave on it and leave a partial file."""
    fd, scratch = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(scratch, path)
    except BaseException:
        try:
            os.unlink(scratch)
        except OSError:
            pass
        raise


def _read(path: Path) -> List[GoalSpec]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise GoalStoreUnreadable(f"{path} could not be read as goals ({type(exc).__name__}: {exc})") from exc
    items = raw if isinstance(raw, list) else (raw.get("goals") if isinstance(raw, dict) else None)
    if not isinstance(items, list):
        raise GoalStoreUnreadable(f"{path} does not hold a list of goals")
    return [GoalSpec.from_any(x) for x in items if isinstance(x, dict)]


def _keep_aside(path: Path, why: GoalStoreUnreadable) -> None:
    """A copy of the unreadable store beside it, once per version of the file."""
    try:
        copy = path.with_name(f"{path.name}.unreadable-{int(path.stat().st_mtime)}")
        if not copy.exists():
            shutil.copy2(path, copy)
            log.warning("the goal store could not be read; it is left in place, a copy is at %s, and no goal is "
                        "written until it is fixed (%s)", copy, why)
    except OSError:
        log.warning("the goal store could not be read, nor copied aside (%s)", why, exc_info=True)


def load_goals() -> List[GoalSpec]:
    """Every goal and task, for reading. A store that cannot be read reads as none (see editing for
    writers, which refuse instead)."""
    path = goal_store_path()
    try:
        return _read(path)
    except GoalStoreUnreadable as exc:
        _keep_aside(path, exc)
        return []


def _dump(goals: List[GoalSpec]) -> str:
    return json.dumps([g.to_dict() for g in goals], indent=2, sort_keys=True) + "\n"


@contextmanager
def editing() -> Iterator[List[GoalSpec]]:
    """The goal list for one read-modify-write, held against every other writer in this process and
    written back (only if it changed) when the block ends without an error. Raises
    GoalStoreUnreadable, writing nothing, when the store on disk cannot be read."""
    with _STORE_LOCK:
        path = goal_store_path()
        try:
            goals = _read(path)
        except GoalStoreUnreadable as exc:
            _keep_aside(path, exc)
            raise
        before = _dump(goals)
        yield goals
        after = _dump(goals)
        if after != before:
            _atomic_write(path, after)


def save_goals(goals: List[GoalSpec]) -> Path:
    """Write the whole list. Refuses (GoalStoreUnreadable) to replace a store that cannot be read."""
    with _STORE_LOCK:
        path = goal_store_path()
        try:
            _read(path)
        except GoalStoreUnreadable as exc:
            _keep_aside(path, exc)
            raise
        _atomic_write(path, _dump(goals))
    return path


def update_goal(goal_id: str, change: Callable[[GoalSpec], Any]) -> Optional[GoalSpec]:
    """Change one goal in place on the stored record (`change(goal)`), so a writer holding an older
    copy never puts back fields another writer changed since. The goal as stored, or None."""
    with editing() as goals:
        for goal in goals:
            if goal.goal_id == goal_id:
                change(goal)
                goal.updated_at = time.time()
                return goal
    return None


def upsert_goal(goal: Dict[str, Any] | GoalSpec) -> GoalSpec:
    spec = GoalSpec.from_any(goal)
    now = time.time()
    spec.updated_at = now
    with editing() as goals:
        for i, cur in enumerate(goals):
            if cur.goal_id == spec.goal_id:
                spec.created_at = cur.created_at
                goals[i] = spec
                break
        else:
            if not spec.created_at:
                spec.created_at = now
            goals.append(spec)
    return spec


def list_active_goals() -> List[GoalSpec]:
    return [
        g for g in load_goals()
        if g.enabled and g.status.lower() in {"active", "queued", "running"}
    ]


def due_goals(now: float | None = None) -> List[GoalSpec]:
    now = time.time() if now is None else float(now)
    goals = list_active_goals()
    scored = []
    for g in goals:
        due = (g.last_tick_at + max(1, int(g.cadence_sec))) <= now
        if due:
            age = max(0.0, now - float(g.last_tick_at or 0.0))
            score = (float(g.priority) * 1000.0) + min(age, 86400.0)
            scored.append((score, g))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [g for _, g in scored]


def next_due(now: float) -> float:
    """When the next goal that is not due yet will be; infinity when there is none."""
    return min((at for g in list_active_goals() for at in [g.last_tick_at + max(1, int(g.cadence_sec))] if at > now),
               default=float("inf"))


def mark_goal_tick(goal_id: str, when: float | None = None) -> bool:
    when = time.time() if when is None else float(when)

    def _tick(goal: GoalSpec) -> None:
        goal.last_tick_at = when

    return update_goal(goal_id, _tick) is not None


def summarize_goals() -> Dict[str, Any]:
    goals = load_goals()
    active = [g for g in goals if g.enabled and g.status == "active"]
    return {
        "ok": True,
        "path": str(goal_store_path()),
        "total": len(goals),
        "active": len(active),
        "titles": [g.title for g in active[:10]],
    }


_TASK_LISTS = {"decision": "decisions", "artifact": "artifacts", "step_done": "steps_done",
               "question": "open_questions", "constraint": "constraints"}


def _notify_world(event_type: str, summary: str, payload: Dict[str, Any]) -> None:
    """Fire-and-forget task<->World bridge — a broken World must never block a task."""
    try:
        from eli.world.local_world_bridge import append_event
        append_event(event_type, "goal_store", summary, payload)
    except Exception:
        pass


def open_task(title: str, objective: str = "", constraints: List[str] | None = None) -> GoalSpec:
    """A unit of work that outlives a conversation. A task is a goal the scheduler does not tick."""
    for g in load_goals():
        if "task" in g.tags and g.status == "active" and g.title.strip().lower() == title.strip().lower():
            return g
    goal = upsert_goal({"title": title, "objective": objective, "constraints": list(constraints or []), "tags": ["task"],
                        "enabled": False, "autonomy_mode": "none", "metadata": {"task": True}})
    _notify_world("task_opened", f"Task opened: {goal.title}", {"goal_id": goal.goal_id, "title": goal.title})
    return goal


def close_task(goal_id: str) -> bool:
    """Explicitly mark a task done and retire its World object. Never inferred from idle time."""
    closed = None
    with editing() as goals:
        for g in goals:
            if g.goal_id == goal_id and "task" in g.tags and g.status == "active":
                g.status = "done"
                g.updated_at = time.time()
                closed = g
                break
    if closed is None:
        return False
    _notify_world("task_closed", f"Task closed: {closed.title}", {"goal_id": closed.goal_id, "title": closed.title})
    return True


def tasks_in_mind(now: float | None = None) -> List[GoalSpec]:
    """The unfinished tasks that still come to mind, the one touched last first: the more was recorded in one and the
    later it was touched, the longer it stays, by the rule ELI's memories fade by (memory/policy.base_activation)."""
    from eli.memory.policy import ACTR_THRESHOLD, DAY, base_activation
    now = time.time() if now is None else float(now)

    def stays(g: GoalSpec) -> bool:
        uses = 1 + len(g.constraints) + sum(len(g.metadata.get(k) or []) for k in _TASK_LISTS.values() if k != "constraints")
        ages = [(now - t) / DAY for t in {g.updated_at, g.created_at or g.updated_at}]
        return base_activation(uses, max(ages), ages) >= ACTR_THRESHOLD
    return sorted((g for g in load_goals() if "task" in g.tags and g.status == "active" and stays(g)),
                  key=lambda g: g.updated_at, reverse=True)


def current_task(now: float | None = None) -> Optional[GoalSpec]:
    """The task in hand: the one touched last, while it comes to mind."""
    return next(iter(tasks_in_mind(now)), None)


def record_task_event(goal_id: str, kind: str, text: str) -> bool:
    """Add a decision, artifact, finished step, open question or constraint to a task. A question is closed by resolving it."""
    text = " ".join(str(text or "").split())
    if not text or kind not in _TASK_LISTS and kind != "question_resolved":
        return False
    with editing() as goals:
        for g in goals:
            if g.goal_id != goal_id:
                continue
            meta = g.metadata
            if kind == "question_resolved":
                key = "open_questions"
                meta[key] = [q for q in meta.get(key, []) if q.lower() != text.lower()]
            elif kind == "constraint":
                if text not in g.constraints:
                    g.constraints.append(text)
            else:
                lst = meta.setdefault(_TASK_LISTS[kind], [])
                if text not in lst:
                    lst.append(text)
            g.updated_at = time.time()
            return True
    return False


def task_brief_for(g: GoalSpec, *, whole: bool = True) -> str:
    """One task's line: constraints, decisions, what is done, artifacts, what is still open. Not `whole`: what binds it
    now (its constraints and what is open), and the last of what was decided, done and made."""
    m = g.metadata
    bits = [(label, m.get(k) or (g.constraints if k == "constraints" else [])) for label, k in (
        ("constraints", "constraints"), ("decided", "decisions"), ("done", "steps_done"), ("artifacts", "artifacts"), ("open", "open_questions"))]
    detail = "; ".join(f"{label}: {', '.join(v if whole or label in ('constraints', 'open') else v[-1:])}" for label, v in bits if v)
    return f"  Unfinished task: {g.title}" + (f" — {detail}" if detail else "")


def task_brief(now: float | None = None) -> str:
    """What is unfinished and still comes to mind, for the next session."""
    return "\n".join(task_brief_for(g, whole=False) for g in tasks_in_mind(now))


def goal_named(words: str, goals: Optional[List[GoalSpec]] = None) -> Optional[GoalSpec]:
    """The goal (the newest of `goals`, every stored one when not given) whose title, objective or id is these words."""
    said = " ".join(str(words or "").casefold().split())
    return next((g for g in reversed(load_goals() if goals is None else goals) if said and said in (
        " ".join(str(t).casefold().split()) for t in (g.goal_id, g.title, g.objective))), None)


def find_task(query: str) -> Optional[GoalSpec]:
    """Look up an unfinished task by title/objective match, also one that no longer comes to mind."""
    from eli.cognition.scoring import term_overlap
    q = str(query or "").strip()
    if not q:
        return None
    best: Optional[GoalSpec] = None
    best_score = 0.0
    for g in load_goals():
        if "task" not in g.tags or g.status != "active":
            continue
        score = max(term_overlap(q, g.title), term_overlap(q, g.objective))
        if score > best_score:
            best, best_score = g, score
    return best if best_score > 0.0 else None


_CUES = (
    ("constraint", re.compile(r"\b(?:the\s+constraint\s+is|constraint:|must\s+not|must\s+never|has\s+to\s+(?:stay|be|work)|needs\s+to\s+(?:stay|be|work))\b[^.?!]*", re.I)),
    ("decision", re.compile(r"\b(?:we\s+decided(?:\s+to)?|i\s+decided(?:\s+to)?|let'?s\s+go\s+with|the\s+plan\s+is(?:\s+to)?|we(?:'ll|\s+will)\s+use)\b[^.?!]*", re.I)),
    ("step_done", re.compile(r"\b(?:i\s+(?:have\s+)?(?:finished|completed|done)|that(?:'s|\s+is)\s+done|we(?:'ve|\s+have)\s+(?:finished|completed))\b[^.?!]*", re.I)),
    ("question", re.compile(r"\b(?:still\s+need\s+to|we\s+still\s+have\s+to|open\s+question:|next\s+step\s+is|todo:)\b[^.?!]*", re.I)),
)
_START = re.compile(r"\b(?:let'?s\s+(?:work\s+on|start|begin)|i(?:'m|\s+am)\s+(?:working\s+on|building|starting)|the\s+task\s+is|our\s+project\s+is)\s+(?:the\s+|a\s+|an\s+|my\s+)?([^.?!,;]{4,80})", re.I)


def capture_task_events(user_text: str) -> int:
    """Notes what a user message adds to the task in hand, or starts one. Only clear phrasings count."""
    text = str(user_text or "").strip()
    if len(text.split()) < 4 or text.endswith("?"):
        return 0
    task = current_task()
    m = _START.search(text)
    if m and (task is None or m.group(1).strip().lower() not in task.title.lower()):
        task = open_task(m.group(1).strip().rstrip(" ."))
    if task is None:
        return 0
    n = 0
    for kind, pat in _CUES:
        hit = pat.search(text)
        if hit and record_task_event(task.goal_id, kind, hit.group(0)):
            n += 1
    return n
