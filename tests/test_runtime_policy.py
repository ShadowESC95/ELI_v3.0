"""The output governor: what it lets through and what it flags against the evidence."""
from __future__ import annotations

from pathlib import Path as _GovernorPath

from eli.cognition.output_governor import validate_against_evidence


def _foreign_home_path(suffix: str = "bin/script.py") -> str:
    """Build `/home/<other_user>/...` guaranteed not to match the live user.

    Used so governor fixtures stay portable: no test ever pins a literal
    home directory under a specific username, which would only catch
    hallucinations on one developer's machine. The cross-user check in the
    governor resolves the live user via `Path.home().name` at runtime.
    """
    live = (_GovernorPath.home().name or "_unknown_") + "_NOT"
    return f"/home/{live}/{suffix}"


def test_governor_passes_grounded_text():
    r = validate_against_evidence(
        "ELI is loaded with n_ctx: 8192 and the model at /repo/models/foo.gguf.",
        "n_ctx: 8192\nmodel_path: /repo/models/foo.gguf",
    )
    assert r["ok"]
    assert not r["unsafe"]
    assert r["violations"] == []


def test_governor_flags_generic_fabricated_signature():
    """Generic system-prefix and filename signatures are flagged on any host."""
    r = validate_against_evidence(
        "Resolved paths:\n- /usr/local/lib/eli/packages/gpu_status.so\n- All checks pass.",
        "project_root: /repo",
    )
    assert r["unsafe"]
    kinds = {v["kind"] for v in r["violations"]}
    assert "fabricated_signature" in kinds
    assert "gpu_status.so" not in r["sanitized"]


def test_governor_flags_cross_user_home_path():
    """Paths under `/home/<other_user>/` not in evidence are catastrophic.
    Detector resolves the live user at runtime so the governor stays portable."""
    foreign = _foreign_home_path()
    r = validate_against_evidence(
        f"Resolved paths:\n- {foreign}\n- All checks pass.",
        "project_root: /repo",
    )
    assert r["unsafe"]
    kinds = {v["kind"] for v in r["violations"]}
    assert "fabricated_signature" in kinds
    assert foreign not in r["sanitized"]


def test_governor_passes_live_user_home_path_in_evidence():
    """Paths under the live user's home directory that are also in evidence pass cleanly."""
    own = f"/home/{_GovernorPath.home().name}/proj/example/file.py"
    r = validate_against_evidence(
        f"The file lives at {own}.",
        f"path: {own}",
    )
    assert r["ok"]
    assert not r["unsafe"]


def test_governor_flags_scaffolding_leakage():
    r = validate_against_evidence(
        "1. Detailed Pipeline Explanation\n   Core Idea: Provide a detailed.\n   Feasibility: 8/10",
        "evidence: any",
    )
    assert r["unsafe"]
    kinds = {v["kind"] for v in r["violations"]}
    assert "scaffolding_leakage" in kinds


def test_governor_flags_fabricated_runtime_value():
    r = validate_against_evidence(
        "The model is loaded with n_ctx=99999 layers.",
        "n_ctx: 8192",
    )
    assert any(v["kind"] == "fabricated_runtime_value" for v in r["violations"])


def test_governor_flags_evasive_phrase_as_unsafe():
    r = validate_against_evidence(
        "What specific information were you looking for?",
        "evidence available",
    )
    assert r["unsafe"]
    kinds = {v["kind"] for v in r["violations"]}
    assert "evasive_phrase" in kinds


def test_governor_flags_truncated_output():
    truncated = "This is the answer and it goes on for many words but then suddenly cuts mid-thoug"
    r = validate_against_evidence(truncated, "evidence")
    kinds = {v["kind"] for v in r["violations"]}
    assert "truncated" in kinds


def test_governor_strip_silent_removes_violating_lines():
    foreign = _foreign_home_path("bin/foo.py")
    out = (
        "Resolved paths:\n"
        f"- {foreign}\n"
        "- /repo/eli/kernel/engine.py\n"
        "All checks passed."
    )
    ev = "project_root: /repo\n/repo/eli/kernel/engine.py"
    r = validate_against_evidence(out, ev, mode="strip_silent")
    assert foreign not in r["sanitized"]
    assert "/repo/eli/kernel/engine.py" in r["sanitized"]
    assert "All checks passed." in r["sanitized"]


def test_governor_mark_inline_wraps_violators():
    foreign = _foreign_home_path("bin/foo.py")
    r = validate_against_evidence(
        f"I checked {foreign} earlier.",
        "project_root: /repo",
        mode="mark_inline",
    )
    assert "<unverified:" in r["sanitized"]


def test_governor_empty_output_is_unsafe():
    r = validate_against_evidence("", "evidence here")
    assert r["unsafe"]
    assert r["violations"][0]["kind"] == "empty"
