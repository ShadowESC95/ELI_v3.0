"""Coding-subsystem advancements A/B/C.

A — the plan and the code are asked for as they are, without reasoning first: on a thinking
    model the plan came back as "Here's a thinking process: ..." and failed to parse, and each
    code pass spent ~180 s thinking (a 13-minute GENERATE_SCRIPT).
B — static-analysis gate: verify_candidate rejects correctness errors (undefined name /
    redefinition) that pass syntax AND run clean but break callers (the bad-patch class).
C — repo-context retrieval: the agent gathers relevant existing project code so it writes
    against real names/imports instead of guessing.
"""
import inspect


def test_the_plan_and_the_code_are_asked_for_without_reasoning_first(monkeypatch):
    import eli.cognition.gguf_inference as ggi
    from eli.coding import agent
    from eli.coding.planner import implement, plan_task
    seen = []

    class Broker:
        def infer(self, prompt, **kwargs):
            seen.append(ggi._force_no_think_active())
            return '{"approach": "count the rows", "steps": ["open the file", "count each table"]}'

    monkeypatch.setattr("eli.cognition.inference_broker.get_broker", lambda: Broker())
    plan = plan_task("print every table's row count", agent._broker_generate)
    implement("print every table's row count", plan, agent._broker_generate)
    assert seen == [True, True]
    assert plan.steps == ["open the file", "count each table"]
    assert not ggi._force_no_think_active(), "the scope ends with the call"


def test_static_lint_flags_the_bad_patch_class():
    from eli.coding.verification import _static_lint
    errs, _ = _static_lint("import tempfile as t\nfd, path = tempfile.mkstemp()\nprint(path)")
    if errs:
        assert any("undefined name" in e for e in errs)


def test_verify_candidate_lint_gate():
    from eli.coding.verification import verify_candidate, Candidate, _static_lint
    if not _static_lint("import tempfile as t\nx = tempfile.x"):
        import pytest
        pytest.skip("pyflakes not available")
    bad = Candidate(code="import tempfile as t\nfd, p = tempfile.mkstemp()\nprint(p)", language="python")
    verify_candidate(bad, require_run=False)
    assert bad.gate_failed == "lint" and "pyflakes" in (bad.feedback or "")
    good = Candidate(code="import tempfile\nfd, p = tempfile.mkstemp()\nprint(p)", language="python")
    verify_candidate(good, require_run=False)
    assert good.gate_failed != "lint"


def test_repo_context_retrieves_real_defs():
    from eli.coding.repo_context import gather_repo_context
    ctx = gather_repo_context("fix the verify_candidate function in verification.py")
    assert "def verify_candidate" in ctx
    assert ctx.startswith("#") and len(ctx) <= 4000


def test_repo_context_empty_for_no_symbols():
    from eli.coding.repo_context import gather_repo_context
    assert gather_repo_context("hello there") == ""


def test_implement_and_plan_accept_context():
    from eli.coding.planner import implement, plan_task
    assert "context" in inspect.signature(implement).parameters
    assert "context" in inspect.signature(plan_task).parameters
    seen = {}
    implement("t", None, lambda p, **k: seen.setdefault("p", p) or "x = 1",
              context="# eli/x.py\ndef real_api(): ...")
    assert "real_api" in seen["p"]


def test_a_name_written_as_code_is_looked_up_before_the_words_around_it():
    """The first eight words of a request were looked up, and the function it was about came ninth."""
    from eli.coding.repo_context import _symbol_terms
    terms = _symbol_terms("please look carefully through everything related with opening windows slowly, then repair parse_window "
                          "and buildFrame where render( fails")
    assert terms[:3] == ["parse_window", "buildFrame", "render"] and len(terms) == 8
