"""
eli/runtime/generated_script_guard.py
─────────────────────────────────────
What the executor checks of a script once it has been generated: one that carries a known bad marker
(a prompt echoed back, a TODO, a shell file holding Python) is quarantined and the run reported as
failed. Nothing here writes a script: every one is written by the one generator
(eli/execution/effectors/coding.py); documents are saved and held to their draft by
eli/execution/effectors/document_creation.py.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any




def _invalid_generated_script(path: Any) -> tuple[bool, str]:
    try:
        p = Path(str(path))
        if not p.exists() or not p.is_file():
            return False, "no readable artifact"
        txt = p.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return True, f"could not read generated artifact: {e}"

    from eli.execution.executor_enhanced import _stub_marker
    stub = _stub_marker(txt)
    if stub:
        return True, f"bad generated-script marker: {stub}"
    bad_patterns = [
        r"code fences are unavoidable",
        r"with open\([\"']~/eli/artifacts/user\.sqlite3[\"']",
    ]

    for pat in bad_patterns:
        if re.search(pat, txt, re.I):
            return True, f"bad generated-script marker: {pat}"

    if p.suffix in {".sh", ".bash"} and re.search(r"^\s*def\s+\w+\(", txt, re.M):
        return True, "shell artifact contains Python function definition"

    return False, ""


def _quarantine(path: Any, reason: str) -> None:
    try:
        p = Path(str(path))
        if not p.exists():
            return
        qdir = p.parent / "invalid"
        qdir.mkdir(parents=True, exist_ok=True)
        q = qdir / f"{p.name}.invalid_{int(time.time())}"
        p.rename(q)
        q.with_suffix(q.suffix + ".reason.txt").write_text(reason, encoding="utf-8")
    except Exception:
        pass


_SCRIPT_ACTIONS = frozenset({"GENERATE_SCRIPT", "CREATE_SCRIPT", "WRITE_SCRIPT", "GENERATE_CODE", "WRITE_CODE"})
_SCRIPT_PATH_KEYS = ("script_path", "path", "file", "filepath", "saved_path", "output_path")


def checked(action: str, args: dict[str, Any], result: Any) -> Any:
    """What `action` returned, with a script it generated checked once written (one that fails validation is
    quarantined and the run fails)."""
    act = str(action or "").upper()
    if act in _SCRIPT_ACTIONS and isinstance(result, dict):
        for key in _SCRIPT_PATH_KEYS:
            if not result.get(key):
                continue
            bad, reason = _invalid_generated_script(result.get(key))
            if bad:
                _quarantine(result.get(key), reason)
                msg = f"Generated script failed validation: {reason}. Artifact quarantined."
                return {"ok": False, "action": act, "error": msg, "content": msg, "response": msg}
    return result
