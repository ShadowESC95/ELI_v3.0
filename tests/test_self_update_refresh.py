"""SELF_UPDATE refreshes the live overlays and the manifest and says which it rewrote, not a plan."""
from __future__ import annotations

from tests._state_env import state_env


def test_a_self_update_says_what_it_refreshed(tmp_path, monkeypatch):
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    from eli.execution.executor_enhanced import execute
    done = execute("SELF_UPDATE", {})
    text = done["content"]
    assert text.startswith("Self-update:")
    for part in ("persona overlay", "user profile overlay", "user-info snapshot", "capability manifest",
                 "world model runtime"):
        assert f"- {part}: " in text, part
    assert done["report"]["world_model_runtime"] is (": merged from the live runtime" in text)
    from eli.execution.effectors.self_improve import _refresh_said
    assert _refresh_said("x", {"ok": True, "skipped": True, "reason": "debounce"}) == "- x: already current (debounce)"
    assert _refresh_said("x", {"ok": False, "error": "disk full"}) == "- x: failed (disk full)"
    assert _refresh_said("x", {"total": 225, "changed": True}) == "- x: rewritten (225 capabilities)"
    assert _refresh_said("x", None) == "- x: not refreshed"


def test_refresh_all_overlays_updates_manifest(monkeypatch):
    from eli.runtime import self_model_refresh as smr

    monkeypatch.setattr(
        "eli.cognition.persona_updater.update_persona_overlay",
        lambda: {"ok": True},
    )
    monkeypatch.setattr(
        "eli.cognition.persona_updater.update_user_profile_overlay",
        lambda: {"ok": True},
    )
    monkeypatch.setattr(
        "eli.cognition.user_info_builder.maybe_refresh_user_info",
        lambda reason="manual": {"ok": True},
    )
    monkeypatch.setattr(
        "eli.tools.registry.capability_updater.update_capability_manifest",
        lambda: {"total": 225},
    )

    out = smr.refresh_all_overlays_nonfatal(reason="test")
    assert out.get("capability_manifest") == {"total": 225}
    assert out.get("ok") is True


def test_what_eli_holds_about_its_owner_is_written_whole_and_for_the_owner_only(tmp_path, monkeypatch):
    """The user-info files were written by a private copy of an atomic write, with default
    permissions: readable by every account on the machine."""
    import os
    import stat
    import pytest
    from eli.cognition import user_info_builder as builder
    meta = tmp_path / "user_info.meta.json"
    monkeypatch.setattr(builder, "_paths", lambda: {"meta": meta})
    builder._save_meta({"dirty": True, "dirty_reasons": ["a new fact"]})
    assert builder._load_meta()["dirty_reasons"] == ["a new fact"]
    assert [p.name for p in tmp_path.iterdir()] == [meta.name], "no scratch file is left beside it"
    if os.name != "posix":
        pytest.skip("permission bits are POSIX")
    assert stat.S_IMODE(meta.stat().st_mode) == 0o600
