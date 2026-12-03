"""CLAIM: headline marketing copy in README / persona matches mechanisms in code.

Numbers are covered by ``test_readme_counts.py`` and ``test_capability_manifest.py``.
This file checks *mechanism* claims — the sort of drift where a feature is real but
the docs describe the wrong implementation (or a retired one).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from . import _helpers as H

REPO = H.REPO
README = (REPO / "README.md").read_text(encoding="utf-8")
PERSONA = (REPO / "eli" / "cognition" / "persona.txt").read_text(encoding="utf-8")


def _builtin_agent_count() -> int:
    """_ALL_AGENTS is a process-wide mutable global that several OTHER tests
    legitimately append custom/spec agents to (test_custom_agent_integration.
    py, test_agent_dispatch_persist.py) — tagged _custom=True, same as a real
    user-installed custom agent would be. The "15 specialist agents" claim is
    about the BUILT-IN roster this ships with, not whatever a given process
    has loaded — live bug (2026-10-02): this file failed under the full suite
    (16, not 15) purely from test run order/global-state leakage elsewhere,
    not a real marketing-claim drift. Filtering to non-custom agents tests
    the actual claim regardless of what else has run in this process."""
    from eli.cognition.agent_bus import _ALL_AGENTS
    return sum(1 for a in _ALL_AGENTS if not getattr(a, "_custom", False))


def test_fifteen_bus_agents_registered():
    n = _builtin_agent_count()
    assert n == 15, f"marketing says 15 agents; built-in _ALL_AGENTS has {n}"


def test_persona_agent_count_matches_bus():
    m = re.search(r"(\d+)\s+specialist agents", PERSONA)
    assert m, "persona.txt should state specialist agent count"
    assert int(m.group(1)) == _builtin_agent_count()


def test_twelve_stage_pipeline_stages_exist():
    from eli.kernel import pipeline_trace as pt
    stages = set(getattr(pt, "STAGE_NAMES", {}).values())
    assert len(stages) == 12
    assert "PERCEIVE_INGEST" in stages
    assert "LEARNING_STATE_UPDATE" in stages


def test_five_reasoning_modes_public_layer():
    from eli.cognition.reasoning_modes import mode_display
    for key, label in (
        ("quick", "Quick"),
        ("chain_of_thought", "Normal"),
        ("self_consistency", "Advanced"),
        ("tree_of_thoughts", "Research"),
        ("constitutional_ai", "Expert"),
    ):
        assert mode_display(key) == label


def test_shell_gate_is_denylist_not_allowlist():
    src = (REPO / "eli" / "execution" / "shell_gate.py").read_text(encoding="utf-8")
    assert "_DENIED_EXECUTABLES" in src
    assert "_BLOCKED_PATTERNS" in src
    assert "allowlist" not in src.lower() or "denylist" in src.lower()


def test_server_default_port_is_8081_not_8502():
    src = (REPO / "api" / "server.py").read_text(encoding="utf-8")
    assert "8081" in src
    assert "8502" not in src


def test_no_pynvml_dependency():
    for req in ("requirements-full.txt", "requirements.lock.txt", "pyproject.toml"):
        p = REPO / req
        if p.exists():
            assert "pynvml" not in p.read_text(encoding="utf-8").lower()


def test_the_voice_count_claim_has_a_code_anchor():
    """README and the guides say 36 voices, American and British English and Mandarin: the engine's own list."""
    from eli.perception.tts_kokoro import VOICES
    assert len(VOICES) == 36 and {m["accent"] for m in VOICES.values()} == {"a", "b", "z"}


def test_wake_word_training_hook_exists():
    src = (REPO / "eli" / "perception" / "audio_stt.py").read_text(encoding="utf-8")
    assert "wake" in src.lower()
    assert "retrain" in src.lower() or "enroll" in src.lower()


def test_gender_matched_tts_fallback_exists():
    """v3 documents gender-matched fallbacks in voice_fx; v2 in tts_router."""
    hits = []
    for rel in ("eli/perception/tts_router.py", "eli/perception/voice_fx.py"):
        src = (REPO / rel).read_text(encoding="utf-8").lower()
        if "gender" in src and "fallback" in src:
            hits.append(rel)
    assert hits, "gender-matched TTS fallback not found in tts_router or voice_fx"


def test_custom_agent_loader_exists():
    src = (REPO / "eli" / "cognition" / "agent_bus.py").read_text(encoding="utf-8")
    assert "SpecAgent" in src
    assert "_load_custom_agents" in src or "custom agents" in src.lower()


def test_lora_train_action_in_manifest():
    actions = {c["action"] for c in H.capabilities()}
    assert "LORA_TRAIN" in actions


def test_readme_does_not_claim_quick_skips_orchestrator():
    """Since v2.3.37 Quick still runs the gradient orchestrator — lighter, not absent."""
    features = README.split("## Features", 1)[-1].split("## Optional", 1)[0].lower()
    bad = (
        "quick-only bypass",
        "quick skips",
        "quick = bus only",
        "quick mode skips",
        "14-agent",
    )
    for phrase in bad:
        assert phrase not in features, f"README Features still claims '{phrase}'"


def test_readme_does_not_call_retrieval_twelve_stage_pipeline():
    """The 12-stage label belongs to cognition (S01–S12), not the retrieval substeps."""
    assert "12-stage retrieval pipeline" not in README.lower()


@pytest.mark.parametrize("fmt", ["pdf", "docx", "odt", "epub"])
def test_readme_document_formats_are_dispatched(fmt):
    """A format the README or the reader's own description names is one the reader dispatches
    (.odt and .epub were advertised while falling through to the binary text branch)."""
    from eli.plugins.document_reader.plugin import DocumentReaderPlugin
    if fmt not in README.lower() and fmt not in DocumentReaderPlugin.description.lower():
        pytest.skip(f"{fmt} is not advertised")
    src = (REPO / "eli" / "plugins" / "document_reader" / "plugin.py").read_text(encoding="utf-8")
    assert f'".{fmt}"' in src, f"{fmt} is advertised but document_reader does not dispatch it"


_CURRENT_RELEASE = re.compile(
    r"Current release:?\**:? v?(3\.0\.\d+)|\*\*Version:?\*\*:? (3\.0\.\d+)|releases/(?:tag|download)/v(3\.0\.\d+)"
    r"|Release \**v(3\.0\.\d+)|ELI-Setup-(3\.0\.\d+)|ELI_v3(?:\.0)?-(3\.0\.\d+)|eli_v3-(3\.0\.\d+)"
    r"|Current semver\W.*?(3\.0\.\d+)|\btag\W+v(3\.0\.\d+)")


def _tracked_docs():
    import subprocess
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "*.md"], capture_output=True, text=True)
    return [REPO / f for f in out.stdout.split("\0") if f] or sorted(REPO.rglob("*.md"))


def test_no_guide_names_an_older_release_as_the_current_one():
    """With 3.0.183 out, the README's changelog stopped at 3.0.137 and the installation guide offered
    3.0.127's files: a version bump changed only the files the last bump had. Every place a guide names
    the current release (a link, a download, a heading) must name the version in pyproject.toml, so a
    bump that misses one fails here; "Updated for 3.0.x" stamps, which a bump renumbered without anyone
    reading the page, and a per-release changelog in the README are gone."""
    current = re.search(r'^version = "([^"]+)"', (REPO / "pyproject.toml").read_text(encoding="utf-8"), re.M).group(1)
    stale, stamps = [], []
    for doc in _tracked_docs():
        if not doc.is_file():
            continue
        rel = doc.relative_to(REPO).as_posix()
        for n, line in enumerate(doc.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if re.search(r"\*\*Updated for v?3\.0\.\d+", line):
                stamps.append(f"{rel}:{n}")
            for m in _CURRENT_RELEASE.finditer(line):
                named = next(g for g in m.groups() if g)
                if named != current:
                    stale.append(f"{rel}:{n}: {named}")
    assert not stale, f"guides that offer a release other than {current}:\n" + "\n".join(stale)
    assert not stamps, "version stamps no one keeps true:\n" + "\n".join(stamps)
    assert not re.search(r"^> \*\*v3\.0\.\d+ —", README, re.M), "the README keeps no per-release changelog"
