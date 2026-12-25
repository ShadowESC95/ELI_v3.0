import pytest
from eli.cognition.output_governor import validate_against_evidence, govern_output

def test_validate_against_evidence_ok():
    r = validate_against_evidence("The file /home/user/test.py exists.", "The file /home/user/test.py exists.")
    assert r["ok"] is True

def test_validate_against_evidence_fabricated_path():
    r = validate_against_evidence("I found /home/user/secret.txt", "No files mentioned.")
    assert r["ok"] is False
    assert "fabricated_path" in [v["kind"] for v in r["violations"]]

def test_validate_against_evidence_fabricated_runtime():
    evidence = "context size: 4096"
    output = "context size: 16384"
    r = validate_against_evidence(output, evidence)
    assert r["ok"] is False
    assert "fabricated_runtime_value" in [v["kind"] for v in r["violations"]]

@pytest.mark.parametrize("said", ["I'm running 32 gpu layers right now.", "The batch size is 512 at the moment.",
                                  "It holds 19 gpu layers."])
def test_a_runtime_figure_is_checked_in_whatever_order_it_is_said(said):
    """Only "gpu layers: 32" was read: "32 gpu layers" or "the batch size is 512" against a load of 20 layers and a
    batch of 256 went out unchecked, and a made-up 19 passed because the evidence's 8192 held it."""
    ev = "runtime: n_gpu_layers=20 n_batch=256 n_ctx=8192"
    r = validate_against_evidence(said, ev)
    assert [v["kind"] for v in r["violations"]] == ["fabricated_runtime_value"]
    assert r["sanitized"] == ""
    marked = validate_against_evidence(said, ev, mode="mark_inline")["sanitized"]
    assert "<unverified: " in marked and marked.replace("<unverified: ", "").replace(">", "") == said
    assert validate_against_evidence("I'm running 20 gpu layers with a batch size of 256.", ev)["ok"] is True


def test_validate_against_evidence_scaffolding():
    r = validate_against_evidence("1. Approach A\nCore Idea: ...\nFeasibility: 8/10", "")
    assert r["ok"] is False
    assert "scaffolding_leakage" in [v["kind"] for v in r["violations"]]

def test_validate_against_evidence_fabricated_reliability_percentage():
    """A diagnostic answer gave MEDIA_CONTROL a '~51% success rate' that nothing in its evidence worked out."""
    ev = "route current_action META_DIAGNOSTIC agents_used orchestrator knowledge_graph"
    out = "My MEDIA_CONTROL agent has been unreliable recently (~51% success rate across recent runs)."
    r = validate_against_evidence(out, ev)
    assert r["ok"] is False
    assert "fabricated_figure" in [v["kind"] for v in r["violations"]]

def test_govern_output_cleans_ai_prefix():
    assert "As an AI assistant" not in govern_output("As an AI assistant, I will help you.")

def test_govern_output_strips_hr_phrases():
    assert "I'd be happy" not in govern_output("I'd be happy to help.").lower()
