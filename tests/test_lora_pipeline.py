"""LoRA wiring tests — pipeline DAG, model-agnostic target modules, actions, routing.

Model-free (torch is mocked by conftest). Asserts the pipeline is WIRED and runs the
correct stages in order as a dry-run, never training. The actual fine-tune
(execute=True) is exercised only by the overnight `lora` scheduled task.
"""
from __future__ import annotations

import pytest


def test_target_modules_honours_explicit_override():
    from eli.learning.lora_trainer import _resolve_target_modules
    assert _resolve_target_modules(object(), {"target_modules": ["qkv_proj"]}) == ["qkv_proj"]


def test_target_modules_falls_back_to_all_linear_when_unknown():
    from eli.learning.lora_trainer import _resolve_target_modules
    assert _resolve_target_modules(object(), {}) == "all-linear"


def test_pipeline_runs_stages_in_order_dry_run():
    from eli.learning.lora_pipeline import run_pipeline
    r = run_pipeline("eli_phi", execute=False)
    assert r["dry_run"] is True and r["executed"] is False
    order = [s["stage"] for s in r["stages"]]
    assert order[:2] == ["preflight", "build_job"]
    assert "train" in order and "eval" in order


def test_pipeline_does_not_train_in_dry_run():
    from eli.learning.lora_pipeline import run_pipeline
    r = run_pipeline("eli_phi", execute=False)
    train = next(s for s in r["stages"] if s["stage"] == "train")
    assert train["detail"].get("skipped") is True


def test_pipeline_bad_target_handled():
    from eli.learning.lora_pipeline import run_pipeline
    r = run_pipeline("not_a_real_target", execute=False)
    assert isinstance(r, dict) and "stages" in r and r["dry_run"] is True


def test_lora_status_action_reports_readiness():
    from eli.execution.executor_enhanced import execute
    r = execute("LORA_STATUS", {})
    assert r["ok"] is True and "readiness" in r["content"].lower()
    assert r.get("evidence_source") == "lora_preflight"


def test_lora_train_action_dry_run_by_default():
    from eli.execution.executor_enhanced import execute
    r = execute("LORA_TRAIN", {})
    assert "action" in r and r["action"] == "LORA_TRAIN"
    assert (r.get("result") or {}).get("dry_run") is True
    assert (r.get("result") or {}).get("executed") is False


def test_lora_actions_supported():
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    assert "LORA_STATUS" in SUPPORTED_ACTIONS and "LORA_TRAIN" in SUPPORTED_ACTIONS


@pytest.mark.parametrize("phrase,expected", [
    ("lora status", "LORA_STATUS"),
    ("is lora ready", "LORA_STATUS"),
    ("train a lora", "LORA_TRAIN"),
    ("fine-tune yourself", "LORA_TRAIN"),
    ("run lora training", "LORA_TRAIN"),
])
def test_lora_routing(phrase, expected):
    from eli.execution.router_enhanced import route
    assert route(phrase).get("action") == expected


def test_lora_scheduled_kind_and_worker():
    from eli.runtime.scheduled_tasks import infer_kind, _WORKERS
    assert infer_kind("train a lora overnight") == "lora"
    assert "lora" in _WORKERS and callable(_WORKERS["lora"])


def test_the_target_trained_is_the_one_named_never_always_the_same():
    """The nightly job trained eli_phi whatever the autonomy scheduler had found ready and announced."""
    from eli.execution.executor_enhanced import execute
    from eli.learning.training_preflight import targets_to_train
    assert targets_to_train("Autonomous check: eli_phi_ultra is ready for LoRA training -- run it.") == ["eli_phi_ultra"]
    assert targets_to_train("train eli_phi_ultra, then eli_phi") == ["eli_phi_ultra", "eli_phi"]
    assert execute("LORA_TRAIN", {"target": "eli_phi_ultra"})["result"]["target"] == "eli_phi_ultra"


def test_a_dry_run_keeps_its_dataset_where_eli_keeps_training_never_in_the_install(tmp_path, monkeypatch):
    """The dataset a dry run builds, and its report, went to <install>/training/datasets: a test run
    wrote them into the checkout, and a packaged ELI could not write there. They are training state,
    kept under learning_dir()."""
    from eli.core.paths import project_root
    from eli.learning.lora_pipeline import run_pipeline

    def installed():
        folder = project_root() / "training" / "datasets"
        return {p: p.stat().st_mtime_ns for p in folder.glob("*")} if folder.is_dir() else {}

    monkeypatch.setenv("ELI_LEARNING_DIR", str(tmp_path / "training"))
    before = installed()
    run_pipeline("eli_phi", execute=False)
    assert sorted(p.name for p in (tmp_path / "training" / "datasets").glob("*")) == [
        "eli_supervised_v0.eli_phi.trainable.jsonl", "eli_supervised_v0.report.json"]
    assert installed() == before
