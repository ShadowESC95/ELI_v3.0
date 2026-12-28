"""A message that comes back to what ELI has just reported reads the report again (eli/execution/routing/referring.py), and a reply claims only what the
evidence holds (eli/cognition/output_governor.py)."""
from __future__ import annotations

import contextvars

import pytest

from eli.cognition.output_governor import validate_against_evidence
from eli.execution.router_enhanced import route

AUDIT = {"action": "RUNTIME_AUDIT", "response_text": "FAIL router.py\n  - line 4422 route also defined at lines [631, 4422]: 2 duplicates found"}
GPU = {"action": "GPU_STATUS", "response_text": "GPU: 6 GB in use of 12 GB, 41 layers on the card"}


def _after(report, said):
    from eli.kernel.request_context import turn_facts_var

    def run():
        turn_facts_var.set({"last_report": report})
        return route(said)
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("report, said, kind", [
    (AUDIT, "are you lieing to me?", "challenge"), (GPU, "are you sure about that?", "challenge"), (GPU, "And you think the maths checks out??", "challenge"),
    (GPU, "that's wrong", "challenge"), (GPU, "tell me more", "detail"), (AUDIT, "what are the exact lines of the duplicates, can you fix it?", "detail"),
    ({"action": "BACKGROUND_JOBS", "response_text": "1 job: the index rebuild, 40% done"}, "how long will the rebuild take?", "detail"),
])
def test_a_report_is_read_again_when_it_is_doubted_or_asked_about(report, said, kind):
    got = _after(report, said)
    assert (got["action"], got["args"]["question"], got["args"]["followup_kind"]) == (report["action"], said, kind)
    assert got["meta"]["need_grounding"] is True and got["meta"]["allow_chat_without_evidence"] is False


@pytest.mark.parametrize("report, said", [
    (AUDIT, "how was your evening?"), (GPU, "what file format is best for photos?"), (GPU, "sure, thanks"), (AUDIT, "tell me more"),
    ({"action": "SELF_REPORT", "response_text": "I run on this machine."}, "tell me more"), ({"action": "OPEN_APP", "response_text": "Opened."}, "are you sure?"), ({}, "are you sure?"),
])
def test_other_talk_after_a_report_is_talk(report, said):
    assert _after(report, said)["action"] == "CHAT"


def test_a_command_after_a_report_is_that_command():
    assert _after(AUDIT, "open spotify")["action"] == "OPEN_APP"


def test_phase19_output_governor_allows_evidenced_line_numbers():
    evidence = "FAIL router_enhanced.py\n  - line 4422 route also defined at lines [631, 4422]"
    verdict = validate_against_evidence("The duplicate route definitions are reported at lines 631 and 4422.",
                                        evidence, mode="strip_silent")
    assert not verdict["unsafe"]


def test_phase19_output_governor_rejects_wrong_line_numbers():
    evidence = "FAIL router_enhanced.py\n  - line 4422 route also defined at lines [631, 4422]"
    verdict = validate_against_evidence(
        "The duplicates are at lines 42 and 56.",
        evidence,
        mode="strip_silent",
    )
    assert verdict["unsafe"] is True
    assert any(v["kind"] == "fabricated_line_reference" for v in verdict["violations"])


def test_phase19_output_governor_rejects_fake_mutation_claims():
    verdict = validate_against_evidence(
        "I'll delete the duplicate now.",
        "Runtime audit evidence only; no mutation executor action occurred.",
        mode="strip_silent",
    )
    assert verdict["unsafe"] is True
    assert any(v["kind"] == "unsupported_mutation_claim" for v in verdict["violations"])
