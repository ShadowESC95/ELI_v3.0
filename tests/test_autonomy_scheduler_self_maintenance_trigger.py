"""ELI decides by itself when to update and when to train in goal_driven mode, and says so in the others. The update and the training go
through the same scheduled task kinds, with the same gates, as when the owner asks for them."""
import pytest

from eli.planning import autonomy_scheduler as sched


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    """Never touch the real artifacts dir / operator policy / attention log."""
    monkeypatch.setattr(sched, "scheduler_state_path", lambda: tmp_path / "autonomy_scheduler.json")
    monkeypatch.setattr(sched, "append_attention", lambda **kw: None)
    monkeypatch.setattr(sched, "_released_looked_up", False)


def _scheduled(monkeypatch):
    asked = []
    monkeypatch.setattr("eli.runtime.scheduled_tasks.schedule_request",
                        lambda request, **kw: asked.append((kw["kind"], request)) or {"ok": True, "job_id": "x"})
    return asked


def _patch_self_upgrader(monkeypatch, *, local="2.4.48", latest="v2.4.48"):
    class _FakeUpgrader:
        def _local_version(self):
            return local

        def _latest_tag(self):
            return latest

    import eli.kernel.self_upgrade as su
    monkeypatch.setattr(su, "SelfUpgrader", _FakeUpgrader)
    import eli.core.config as cfg
    monkeypatch.setattr(cfg, "network_allowed", lambda: True)


def test_an_update_is_scheduled_once_for_each_release_and_looked_up_once_in_a_run(monkeypatch):
    asked, state = _scheduled(monkeypatch), {}
    _patch_self_upgrader(monkeypatch, local="2.4.48", latest="v2.4.48")
    assert sched._maybe_check_self_upgrade(state) == 0 and asked == [], "this is the newest"
    _patch_self_upgrader(monkeypatch, local="2.4.48", latest="v2.4.50")
    assert sched._maybe_check_self_upgrade(state) == 0, "already looked up since ELI started"

    def restarted():
        monkeypatch.setattr(sched, "_released_looked_up", False)
        return sched._maybe_check_self_upgrade(state)
    assert restarted() == 1 and asked[0][0] == "self_upgrade" and "v2.4.50" in asked[0][1]
    assert restarted() == 0 and len(asked) == 1, "that release was scheduled already"
    _patch_self_upgrader(monkeypatch, local="2.4.48", latest="v2.4.51")
    assert restarted() == 1 and "v2.4.51" in asked[1][1]


def test_a_release_is_looked_up_when_the_net_comes_on(monkeypatch):
    asked = _scheduled(monkeypatch)
    _patch_self_upgrader(monkeypatch, local="2.4.48", latest="v2.4.50")
    monkeypatch.setattr("eli.core.config.network_allowed", lambda: False)
    assert sched._maybe_check_self_upgrade({}) == 0 and asked == []
    monkeypatch.setattr("eli.core.config.network_allowed", lambda: True)
    assert sched._maybe_check_self_upgrade({}) == 1


def test_self_upgrade_never_raises_on_internal_failure(monkeypatch):
    class _BoomUpgrader:
        def _local_version(self):
            raise RuntimeError("boom")
    monkeypatch.setattr("eli.kernel.self_upgrade.SelfUpgrader", _BoomUpgrader)
    monkeypatch.setattr("eli.core.config.network_allowed", lambda: True)
    assert sched._maybe_check_self_upgrade({}) == 0


def test_training_waits_for_examples_it_was_not_trained_on(monkeypatch, tmp_path):
    """"Ready" said only that the programs and the base model were there: it trained every week on the same examples."""
    asked, state = _scheduled(monkeypatch), {}
    examples = tmp_path / "eli_phi.trainable.jsonl"
    report = {"target": "eli_phi", "can_train": False, "guard_plan": {"resolved_paths": {"dataset_path": str(examples)}}}
    monkeypatch.setattr("eli.learning.training_preflight.preflight_all", lambda: {"reports": [report]})
    examples.write_text('{"a": 1}\n')
    assert sched._maybe_check_lora_retrain(state) == 0, "it cannot train"
    report["can_train"] = True
    assert sched._maybe_check_lora_retrain(state) == 1 and asked == [("lora", asked[0][1])] and "eli_phi" in asked[0][1]
    assert sched._maybe_check_lora_retrain(state) == 0, "the same examples"
    examples.write_text('{"a": 1}\n{"b": 2}\n')
    assert sched._maybe_check_lora_retrain(state) == 1 and len(asked) == 2
    examples.unlink()
    assert sched._maybe_check_lora_retrain(state) == 0, "nothing to train on"


def test_where_the_examples_are_comes_from_the_trainers_own_plan():
    from eli.learning.lora_trainer_guard import build_training_plan
    assert build_training_plan("eli_phi")["resolved_paths"]["dataset_path"].endswith("eli_phi.trainable.jsonl")


def test_in_every_other_mode_new_examples_are_said_once_and_nothing_starts(monkeypatch, tmp_path):
    """Outside goal_driven nobody was ever told that there was something to train on."""
    from eli.execution.operator_policy import set_policy_mode
    from eli.planning import attention_queue
    asked = _scheduled(monkeypatch)
    monkeypatch.setattr("eli.core.config.network_allowed", lambda: False)
    monkeypatch.setattr(sched, "append_attention", attention_queue.append_attention)
    examples = tmp_path / "mine.jsonl"
    examples.write_text('{"a": 1}\n')
    report = {"target": "mine", "can_train": True, "guard_plan": {"resolved_paths": {"dataset_path": str(examples)}}}
    monkeypatch.setattr("eli.learning.training_preflight.preflight_all", lambda: {"reports": [report]})
    set_policy_mode("proposal_only")
    assert [sched.scheduler_tick()["attention_added"] for _ in range(2)] == [1, 0]
    examples.write_text('{"a": 1}\n{"b": 2}\n')
    assert sched.scheduler_tick()["attention_added"] == 1, "there are more of them"
    told = attention_queue.standing()[-1]
    assert told["kind"] == "lora_ready" and "'mine'" in told["title"] and asked == []
    set_policy_mode("goal_driven")
    sched._maybe_check_lora_retrain(sched.load_scheduler_state())
    assert [kind for kind, _ in asked] == ["lora"], "what was only said is still to be trained"


def test_in_every_other_mode_a_new_release_is_said_in_the_chat_once_and_only_with_net_on(monkeypatch):
    """Whoever did not set ELI to work through goals was never told of a newer ELI."""
    from eli.execution.operator_policy import set_policy_mode
    from eli.planning import attention_queue
    from eli.planning.proactive_daemon import get_daemon
    asked, heard = _scheduled(monkeypatch), get_daemon().suggestion_queue
    monkeypatch.setattr(sched, "append_attention", attention_queue.append_attention)
    monkeypatch.setattr(sched, "_maybe_check_lora_retrain", lambda state, by_itself: 0)
    set_policy_mode("proposal_only")
    attention_queue.no_longer("release")

    def started(latest, net=True):
        while not heard.empty():
            heard.get()
        _patch_self_upgrader(monkeypatch, local="2.4.48", latest=latest)
        monkeypatch.setattr("eli.core.config.network_allowed", lambda: net)
        monkeypatch.setattr(sched, "_released_looked_up", False)
        sched.scheduler_tick()
        return [heard.get()[1]["suggestion"] for _ in range(heard.qsize())]
    assert started("v2.4.50", net=False) == [] and not sched._released_looked_up
    said = started("v2.4.50")
    assert len(said) == 1 and "2.4.50" in said[0] and "2.4.48" in said[0] and "upgrade yourself" in said[0]
    assert started("v2.4.50") == [], "said already"
    assert started("v2.4.48") == [], "this is the newest"
    assert len(started("v2.4.51")) == 1 and asked == [], "nothing is installed unasked"


def test_scheduler_tick_checks_self_maintenance_in_goal_driven_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(sched, "load_policy", lambda: {"mode": "goal_driven"})
    monkeypatch.setattr(sched, "safe_proposal_summary", lambda: {})
    monkeypatch.setattr(sched, "safe_goal_summary", lambda: {})

    calls = []
    monkeypatch.setattr(sched, "_maybe_check_self_upgrade", lambda *a, **k: calls.append("upgrade") or 0)
    monkeypatch.setattr(sched, "_maybe_check_lora_retrain", lambda *a, **k: calls.append("lora") or 0)

    import eli.planning.goal_tick as gt
    monkeypatch.setattr(gt, "governed_goal_tick", lambda now: {"ok": True, "count": 0, "items": []})

    sched.scheduler_tick(now=1_000_000.0)
    assert calls == ["upgrade", "lora"]


def test_what_waits_for_the_owner_is_filed_once_until_it_changes(monkeypatch):
    from eli.planning import attention_queue
    monkeypatch.setattr(sched, "append_attention", attention_queue.append_attention)
    monkeypatch.setattr(sched, "load_policy", lambda: {"mode": "proposal_only"})
    monkeypatch.setattr("eli.planning.goal_tick.governed_goal_tick", lambda now: {"ok": True, "count": 0, "items": []})
    counts = {}
    monkeypatch.setattr(sched, "safe_proposal_summary", lambda: {"counts": dict(counts)})
    filed = []
    for waiting in (1, 1, 2, 0, 2):
        counts["pending_confirmation"] = waiting
        filed.append(sched.scheduler_tick()["attention_added"])
    assert filed == [1, 0, 1, 0, 1]


def test_the_next_goal_to_fall_due_is_known_so_nothing_is_polled(monkeypatch):
    from eli.planning import goal_store
    goals = [goal_store.GoalSpec(goal_id=str(n), title="x", objective="x", cadence_sec=60, last_tick_at=at) for n, at in enumerate((10.0, 100.0, 900.0))]
    monkeypatch.setattr(goal_store, "load_goals", lambda: goals)
    assert goal_store.next_due(now=100.0) == 160.0 and goal_store.next_due(now=5000.0) == float("inf")
