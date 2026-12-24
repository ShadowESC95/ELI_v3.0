"""#14 — self-patch CI-grade verification: run the patched module's tests and
revert on a genuine regression, but NEVER false-revert on tooling gaps.

The critical safety invariant: a self-modifying engine must not block/revert on
its own tooling failing (no matching tests, timeout, infra error). Only a real
test failure (ran=True, passed=False) should trigger a revert.
"""
from pathlib import Path

from eli.runtime.self_improvement import _run_targeted_tests


def test_no_matching_tests_is_tolerated():
    ran, passed, _ = _run_targeted_tests(Path("eli/core/zzz_does_not_exist.py"), timeout=20)
    assert ran is False
    assert passed is True


def test_clean_module_with_tests_passes():
    ran, passed, detail = _run_targeted_tests(Path("eli/cognition/scoring.py"), timeout=120)
    assert passed is True, detail
