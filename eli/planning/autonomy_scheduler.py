from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict

from eli.core.paths import data_dir as _artifacts_dir
from eli.execution.operator_policy import load_policy
from eli.runtime.operator_state import safe_proposal_summary, safe_goal_summary
from eli.planning.attention_queue import append_attention, no_longer, recent_attention, summarize_attention
from eli.utils.log import get_logger

log = get_logger(__name__)


def scheduler_state_path() -> Path:
    return _artifacts_dir() / "runtime" / "autonomy_scheduler.json"


def load_scheduler_state() -> Dict[str, Any]:
    p = scheduler_state_path()
    if not p.exists():
        return {
            "ok": True,
            "path": str(p),
            "last_run": None,
            "last_mode": None,
            "last_status": "never_run",
            "last_goal_tick_count": 0,
            "last_attention_added": 0,
        }
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raw = {}
    except Exception:
        raw = {}
    raw.setdefault("ok", True)
    raw["path"] = str(p)
    raw.setdefault("last_run", None)
    raw.setdefault("last_mode", None)
    raw.setdefault("last_status", "unknown")
    raw.setdefault("last_goal_tick_count", 0)
    raw.setdefault("last_attention_added", 0)
    return raw


def save_scheduler_state(state: Dict[str, Any]) -> Dict[str, Any]:
    p = scheduler_state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    state = dict(state or {})
    state.setdefault("ok", True)
    state["path"] = str(p)
    p.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return state


def _proposal_counts(summary: Dict[str, Any]) -> Dict[str, int]:
    if not isinstance(summary, dict):
        return {}
    counts = summary.get("counts")
    if isinstance(counts, dict):
        return {str(k): int(v) for k, v in counts.items()}
    return {
        str(k): int(v)
        for k, v in summary.items()
        if isinstance(v, (int, float))
    }


_released_looked_up = False


def _maybe_check_self_upgrade(state: Dict[str, Any], *, by_itself: bool = True) -> int:
    """Schedule the update to a newer release, once for each release; when ELI does not work `by_itself`, say in the chat
    that there is one. Looked up once in a run of ELI, and only with Net on: an update is taken at a start. Returns
    attention items added (0 or 1). Never raises.

    Only decides when to ask: SelfUpgrader and the `self_upgrade` task kind keep their own gates.
    """
    global _released_looked_up
    try:
        from eli.core.config import network_allowed
        if _released_looked_up or not network_allowed():
            return 0
        _released_looked_up = True
        from eli.kernel.self_upgrade import SelfUpgrader, _ver_tuple
        up = SelfUpgrader()
        local_v = up._local_version()
        latest_tag = up._latest_tag()
        if latest_tag == state.get("release_scheduled") or _ver_tuple(latest_tag.lstrip("v")) <= _ver_tuple(local_v):
            return 0
        if not by_itself:
            filed = append_attention(kind="self_upgrade_available", about="release", news=latest_tag,
                                     title=f"Newer ELI release available ({latest_tag} > {local_v})",
                                     metadata={"local_version": local_v, "latest_tag": latest_tag})
            if filed["suppressed"]:
                return 0
            from eli.planning.proactive_daemon import get_daemon
            get_daemon().say(f"ELI {latest_tag.lstrip('v')} is out; this is {local_v}. Say \"upgrade yourself\" when you want it.",
                             title="Update")
            return 1
        from eli.runtime.scheduled_tasks import schedule_request
        res = schedule_request(
            f"Autonomous check: a newer ELI release ({latest_tag}) is available -- "
            f"apply the update.",
            when_spec="now", kind="self_upgrade", recurring=False,
        )
        if not res.get("ok"):
            return 0
        state["release_scheduled"] = latest_tag
        append_attention(
            kind="self_upgrade_available",
            title=f"Newer ELI release available ({latest_tag} > {local_v}) -- upgrade scheduled",
            metadata={"local_version": local_v, "latest_tag": latest_tag, "job": res.get("job_id")},
        )
        return 1
    except Exception:
        log.debug("autonomous self-upgrade check failed", exc_info=True)
        return 0


def _examples_for(report: Dict[str, Any]) -> str:
    """The reviewed examples a target would train on, as a mark that changes when they do; "" when there are none."""
    path = Path(str(((report.get("guard_plan") or {}).get("resolved_paths") or {}).get("dataset_path") or ""))
    if not path.is_file() or not path.stat().st_size:
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _maybe_check_lora_retrain(state: Dict[str, Any], *, by_itself: bool = True) -> int:
    """Schedule a LoRA training pass for a target that can train and has examples it was not trained on yet; when ELI
    does not work `by_itself`, say once that there are such examples. Like _maybe_check_self_upgrade it only decides
    when: the training runs through the scheduled `lora` task kind and its own preflight."""
    try:
        from eli.learning.training_preflight import preflight_all
        trained = state.setdefault("examples_scheduled", {})
        ready = [(str(r["target"]), mark) for r in (preflight_all().get("reports") or []) if r.get("can_train")
                 for mark in [_examples_for(r)] if mark and mark != trained.get(str(r["target"]))]
        if not ready:
            return 0
        target, mark = ready[0]
        if not by_itself:
            filed = append_attention(
                kind="lora_ready", title=f"New examples to train '{target}' on: say \"train a lora overnight\" to use them",
                metadata={"target": target, "ready_targets": [t for t, _ in ready]}, about=f"training:{target}", news=mark)
            return int(not filed["suppressed"])
        from eli.runtime.scheduled_tasks import schedule_request
        res = schedule_request(
            f"Autonomous check: {target} is ready for LoRA training -- run it.",
            when_spec="tonight", kind="lora", recurring=False,
        )
        if not res.get("ok"):
            return 0
        trained[target] = mark
        append_attention(
            kind="lora_ready",
            title=f"LoRA training ready for '{target}' -- run scheduled",
            metadata={"target": target, "ready_targets": [t for t, _ in ready], "job": res.get("job_id")},
        )
        return 1
    except Exception:
        log.debug("autonomous LoRA check failed", exc_info=True)
        return 0


def scheduler_tick(now: float | None = None) -> Dict[str, Any]:
    now = time.time() if now is None else float(now)

    policy = load_policy()
    mode = str(policy.get("mode") or "proposal_only")
    state = load_scheduler_state()

    out: Dict[str, Any] = {
        "ok": True,
        "kind": "autonomy_scheduler_tick",
        "mode": mode,
        "now": now,
        "status": "idle",
        "goal_tick": None,
        "attention_added": 0,
    }

    if mode == "observe_only":
        out["status"] = "observe_only"
        state.update({
            "last_run": now,
            "last_mode": mode,
            "last_status": out["status"],
            "last_goal_tick_count": 0,
            "last_attention_added": 0,
        })
        save_scheduler_state(state)
        return out

    attention_added = 0
    from eli.planning.work_loop import keep_working
    keep_working()

    try:
        from eli.planning.goal_tick import governed_goal_tick
        goal_tick = governed_goal_tick(now=now)
    except Exception as exc:
        goal_tick = {"ok": False, "error": str(exc), "count": 0, "items": []}

    out["goal_tick"] = goal_tick
    emitted = int(goal_tick.get("count") or 0)

    if emitted > 0:
        for item in goal_tick.get("items", []):
            if "record" not in (item.get("emit") or {}):
                continue
            title = str(item.get("title") or item.get("goal_id") or "goal tick")
            append_attention(
                kind="goal_tick",
                title=f"Waiting for your yes: {title}",
                state="pending",
                severity="high" if mode == "goal_driven" else "medium",
                source="autonomy_scheduler",
                metadata={"goal_id": item.get("goal_id")},
                about=f"goal:{item.get('goal_id')}",
            )
            attention_added += 1

    proposal_summary = safe_proposal_summary()
    counts = _proposal_counts(proposal_summary)

    for kind, held, words in (("approval_needed", "pending_confirmation", "awaiting operator confirmation"),
                              ("blocked_proposal", "blocked", "blocked")):
        if not counts.get(held):
            no_longer(kind)
            continue
        filed = append_attention(kind=kind, title=f"{counts[held]} proposal(s) {words}", state=held, severity="high",
                                 metadata={"counts": counts}, about=kind)
        attention_added += not filed["suppressed"]

    attention_added += _maybe_check_self_upgrade(state, by_itself=mode == "goal_driven")
    attention_added += _maybe_check_lora_retrain(state, by_itself=mode == "goal_driven")

    out["proposal_summary"] = proposal_summary
    out["goal_summary"] = safe_goal_summary()
    out["attention_added"] = attention_added
    out["status"] = "ran"

    state.update({
        "last_run": now,
        "last_mode": mode,
        "last_status": out["status"],
        "last_goal_tick_count": emitted,
        "last_attention_added": attention_added,
    })
    save_scheduler_state(state)
    return out


def scheduler_snapshot(limit: int = 25) -> Dict[str, Any]:
    return {
        "ok": True,
        "policy": load_policy(),
        "state": load_scheduler_state(),
        "proposal_summary": safe_proposal_summary(),
        "goal_summary": safe_goal_summary(),
        "attention": recent_attention(limit=limit),
        "attention_summary": summarize_attention(),
    }
