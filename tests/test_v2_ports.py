"""Surfaces ported from v2 that v3 was missing.

Each of these had its machinery already present in v3 and only the reachable
surface absent — the same half-port shape that left "be comedic" doing nothing.
They are pinned here because absence is silent: nothing errors, the feature is
just unreachable.
"""
from __future__ import annotations



# ── Licence terms ────────────────────────────────────────────────────────────
def test_license_terms_are_printable_and_distinct_from_activation():
    from eli.runtime.license_info import eula_path, license_path, license_text
    assert license_path() is not None
    assert eula_path() is not None, "the EULA must ship beside LICENSE"
    text = license_text()
    assert "PROPRIETARY COMMERCIAL SOFTWARE" in text
    assert "ELI End User Licence Agreement" in text and "## 3. Licence grant" in text, \
        "--license must print the EULA as well as the notice"


def test_license_flag_does_not_collide_with_license_status():
    """--license (terms) and --license-status (activation) must stay separate."""
    from eli.licensing.flags import LICENSE_FLAGS
    assert "--license" not in LICENSE_FLAGS, \
        "--license must fall through to the terms printer, not the activation handler"
    assert "--license-status" in LICENSE_FLAGS
