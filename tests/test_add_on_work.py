"""ELI asks an add-on to do work and follows it: a real program stands in for an add-on's, in a store of its own."""
from __future__ import annotations

import json
import sys
import time

import pytest

from eli.bundles import registry_dirs, work
from eli.execution.effectors import registry
from eli.execution.route_contracts import changes_something, fits
from eli.kernel.stages.fast_actions import _is_soft_informational_action
from eli.runtime.background_tasks import get_background_tasks

PROGRAM = '''
import json, sys, time
ask = json.load(open(sys.argv[1], encoding="utf-8"))
def tell(**said):
    with open(ask["report"], "a", encoding="utf-8") as out:
        out.write(json.dumps(said) + "\\n")
if ask["do"] == "crack":
    sys.exit("the kiln is cold")
if ask["do"] == "glaze":
    tell(progress=0.1, stage="Glazing")
    time.sleep(600)
tell(progress=0.5, stage="Firing")
made = sys.argv[1] + ".pot"
open(made, "w").write(ask["args"]["shape"])
import shutil; kept = shutil.copy(made, __file__ + ".pot")
tell(said="Fired a " + ask["args"]["shape"], files=[kept])
'''


@pytest.fixture
def kiln(tmp_path):
    """A third-party add-on, registered as one installed on its own registers itself."""
    program, record = tmp_path / "kiln.py", registry_dirs()[0] / "kiln.json"
    program.write_text(PROGRAM, encoding="utf-8")

    def describe(**changed) -> None:
        record.write_text(json.dumps({
            "contract": 1, "id": "kiln", "title": "Kiln", "version": "1.0", "command": [sys.executable],
            "work_command": [sys.executable, str(program)],
            "work": [{"id": "pot", "about": "Fire a pot in Kiln", "say": ["fire a tall pot in Kiln"],
                      "takes": {"shape": "the pot's shape"}, "needs": ["shape"]},
                     {"id": "glaze", "about": "Glaze a pot in Kiln"}, {"id": "crack", "about": "Crack a pot in Kiln"},
                     {"about": "no id, so it is passed over"}], **changed}), encoding="utf-8")
    record.parent.mkdir(parents=True, exist_ok=True)
    describe()
    work.offer()
    yield describe
    record.unlink(missing_ok=True)
    work.offer()


def _asked(action: str, **args) -> dict:
    return registry.get(action)(action, args)


def _ended(started: dict) -> dict:
    assert started["background"], started
    return get_background_tasks().wait(started["job_id"], timeout=60)


def test_what_an_add_on_can_be_asked_for_is_told_first(kiln):
    from eli.execution.executor_enhanced import execute
    told = execute("LIST_CAPABILITIES", {})["content"]
    assert "- Fire a pot in Kiln: “fire a tall pot in Kiln”" in told.split("Everything else")[0]


def test_an_add_ons_work_is_an_action_of_elis_while_the_add_on_is_here(kiln):
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    assert {"KILN_POT", "KILN_GLAZE", "KILN_CRACK"} <= set(SUPPORTED_ACTIONS)
    assert registry.facets_of("KILN_POT")["takes"] == {"shape": "the pot's shape"} and "KILN_POT" in registry.CATALOGUE
    kiln(work=[{"id": "stock", "about": "Say what Kiln has fired", "reads": True}, {"id": "pot", "about": "Fire a pot in Kiln"}])
    work.offer()
    assert changes_something("KILN_POT") and not changes_something("KILN_STOCK")
    assert fits("what has Kiln fired?", {"action": "KILN_STOCK"}) and not fits("what has Kiln fired?", {"action": "KILN_POT"})
    assert not _is_soft_informational_action("KILN_POT"), "work asked for was turned into talk when memory knew nothing of it"
    kiln(work=[{"id": "pot", "about": "Fire a pot or a tile in Kiln", "takes": {"shape": "pot or tile"}}])
    assert work.offer() == ["KILN_POT"]
    assert registry.facets_of("KILN_POT")["takes"] == {"shape": "pot or tile"} and "KILN_GLAZE" not in SUPPORTED_ACTIONS


def test_the_work_is_done_by_the_add_on_and_what_it_made_is_told(kiln):
    job = _ended(_asked("KILN_POT", shape="tall vase", colour="not one of its arguments"))
    assert job["status"] == "done" and "Fired a tall vase" in job["result"]["content"]
    assert job["progress"]["stage"] == "Firing" and open(job["result"]["document_path"]).read() == "tall vase"


def test_what_is_missing_is_asked_and_a_failure_says_why(kiln):
    assert "the pot's shape" in _asked("KILN_POT")["content"]
    job = _ended(_asked("KILN_CRACK"))
    assert job["status"] == "failed" and "the kiln is cold" in job["error"]


def test_work_is_stopped_when_asked(kiln):
    jobs, started = get_background_tasks(), _asked("KILN_GLAZE")
    until = time.time() + 30
    while jobs.get(started["job_id"])["progress"].get("stage") != "Glazing" and time.time() < until:
        time.sleep(0.05)
    assert jobs.cancel(started["job_id"])
    assert jobs.wait(started["job_id"], timeout=30)["status"] == "cancelled" and not work._running


def test_eli_legal_is_never_worked_from_here(kiln):
    assert not work._may_be_worked("legal") and work._may_be_worked("creation") and work._may_be_worked("cax")
