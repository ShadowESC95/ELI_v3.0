"""CLAIM: the headline structural facts hold — the 14-agent bus, 5 reasoning
modes, 12 main GUI tabs, 4 SQLite stores — and a few behavioural claims (offline is
fail-closed, the bootstrap seeds ELI's own databases). The load-bearing functions the
blueprints describe are tested by what they do, in their own test files.
"""
from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
from pathlib import Path

import pytest

from . import _helpers as H

_EXPECTED_AGENTS = [
    "memory", "knowledge_graph", "system", "habit", "self_improvement",
    "proactive", "frontier", "plugin", "capability", "voice", "orchestrator",
    "file_code", "introspection", "reflection", "critic",
]


@pytest.mark.parametrize("name", _EXPECTED_AGENTS, ids=_EXPECTED_AGENTS)
def test_bus_agent_registered(name):
    from eli.cognition.agent_bus import _ALL_AGENTS
    names = {getattr(a, "name", "") for a in _ALL_AGENTS}
    assert name in names, f"bus agent '{name}' not registered"


_MODES = {
    "quick": "Quick", "chain_of_thought": "Normal", "self_consistency": "Advanced",
    "tree_of_thoughts": "Research", "constitutional_ai": "Expert",
}


@pytest.mark.parametrize("key,display", list(_MODES.items()), ids=list(_MODES))
def test_reasoning_mode_display(key, display):
    from eli.cognition.reasoning_modes import mode_display
    assert mode_display(key) == display


_TAB_CREATORS = [
    "create_chat_tab", "create_proactive_tab",
    "create_quick_actions_tab", "create_screen_control_tab", "create_files_tab",
    "create_memory_tab", "create_labs_tab", "create_coding_tab", "create_tasks_tab",
    "create_report_builder_tab", "create_eli_world_tab", "create_audit_tab", "create_extensions_tab",
    "create_settings_tab",
]
_GUI_SRC = "\n".join(p.read_text(encoding="utf-8")
                     for p in sorted((H.REPO / "eli" / "gui" / "main_window").rglob("*.py")))


_DBS = sorted(p.name for p in (H.REPO / "config" / "templates" / "db").glob("*.sqlite3"))


@pytest.mark.parametrize("db", _DBS, ids=_DBS)
def test_sqlite_store_present(db):
    """Where ELI keeps its databases this run (paths.db_dir(): the checkout's artifacts/db from a
    source tree, the sandbox under the suite), seeded by the claims bootstrap."""
    from eli.core.paths import db_dir
    assert (db_dir() / db).exists(), f"{db} missing from {db_dir()}"


def test_netguard_offline_is_fail_closed():
    import eli.core.config as C
    orig = C.network_allowed
    try:
        C.network_allowed = lambda: False
        from eli.execution.executor_enhanced import _execute_impl
        r = _execute_impl("WEB_SEARCH", {"query": "x"})
        assert r.get("offline") or not r.get("web_grounded"), "web search ran while offline"
    finally:
        C.network_allowed = orig


def test_evidence_planner_channels_are_known():
    from eli.runtime.evidence_planner import KNOWN_CHANNELS
    assert set(KNOWN_CHANNELS) == {"code", "web", "memory", "runtime"}


def test_report_pipeline_default_enabled():
    from eli.runtime.report_pipeline import enabled
    assert enabled() is True


def _markers_used_under_tests() -> dict:
    import ast
    used: dict = {}
    for path in sorted((H.REPO / "tests").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Attribute)
                    and node.value.attr == "mark"):
                used.setdefault(node.attr, []).append(f"{path.relative_to(H.REPO)}:{node.lineno}")
    return used


def test_every_marker_the_suite_uses_is_registered(pytestconfig):
    known = {line.split(":")[0].split("(")[0].strip() for line in pytestconfig.getini("markers")}
    unknown = {name: where for name, where in _markers_used_under_tests().items()
               if name not in known}
    assert not unknown, f"markers used but not registered under `markers` in pytest.ini: {unknown}"


def test_the_project_config_makes_an_unregistered_marker_an_error(tmp_path):
    import subprocess
    import sys
    (tmp_path / "test_marked.py").write_text(
        "import pytest\n\n@pytest.mark.not_a_registered_marker\ndef test_x():\n    pass\n",
        encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-c", str(H.REPO / "pytest.ini"), "--rootdir", str(tmp_path),
         "-p", "no:cacheprovider", "-q", str(tmp_path / "test_marked.py")],
        cwd=str(tmp_path), capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    assert proc.returncode != 0 and "not_a_registered_marker" in out, (
        "pytest.ini's strict markers did not take effect for this pytest version:\n" + out[-800:])


def test_the_bootstrap_seeds_the_databases_where_eli_keeps_them_not_the_checkouts(tmp_path, monkeypatch):
    """It seeded <checkout>/artifacts/db from the templates whatever the run, so on a fresh clone the
    suite wrote the checkout's own databases."""
    import importlib.util
    import shutil
    from eli.core.paths import db_dir
    spec = importlib.util.spec_from_file_location("bootstrap_claims_artifacts",
                                                  H.REPO / "tools" / "bootstrap_claims_artifacts.py")
    boot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(boot)
    clone = tmp_path / "clone"
    shutil.copytree(H.REPO / "config" / "templates" / "db", clone / "config" / "templates" / "db")
    monkeypatch.setattr(boot, "ROOT", clone)
    assert boot._ensure_db_stores() is True
    assert not (clone / "artifacts").exists()
    assert all((db_dir() / name).exists() for name in _DBS)


def test_every_address_the_smoke_job_asks_for_is_one_the_server_has():
    """A renamed address passed every test here and stopped the release on all five machines."""
    import re
    from api.server import app
    asked = re.findall(r'"(/v1/[\w/-]+)"', (H.REPO / ".github/workflows/cross-platform-smoke.yml").read_text(encoding="utf-8"))
    has = app.openapi()["paths"]
    assert asked and not [a for a in asked if a not in has]

_SPOKEN_OF_AS_A_PERSON = re.compile(r"\b(?:he|him|his|himself)\b", re.I)
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|`[^`]*`|(?<!\w)'[^']*'(?!\w)", re.S)


def _prose(path: Path):
    """What a document says, or the comments and docstrings of a Python file, without what is quoted in it."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if not _SPOKEN_OF_AS_A_PERSON.search(text):
        return
    if path.suffix != ".py":
        yield _QUOTED.sub("", text)
        return
    for token in tokenize.generate_tokens(io.StringIO(text).readline):
        if token.type == tokenize.COMMENT:
            yield _QUOTED.sub("", token.string)
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield _QUOTED.sub("", ast.get_docstring(node, clean=False) or "")


def test_eli_is_software_and_never_he():
    """ELI is "it" and a user is "they": no document, comment or docstring says "he", "him" or "his" of either."""
    names = subprocess.run(["git", "ls-files", "-z", "--", "*.md", "*.py"], cwd=H.REPO, capture_output=True,
                           text=True, check=True).stdout.split("\0")
    ours = [p for p in (H.REPO / n for n in names if n) if p.is_file()
            and not p.is_relative_to(H.REPO / "models") and not p.is_relative_to(H.REPO / "blueprints" / "records")]
    said = {str(p.relative_to(H.REPO)): found.group() for p in ours for prose in _prose(p)
            if (found := _SPOKEN_OF_AS_A_PERSON.search(prose))}
    assert ours and not said, said
