"""VERSION_CHANGES: which ELI this is and what is known of its changes (eli/runtime/version_record.py).
A grounded answer to "notice any updates to your code?", "check the diff pre and post install",
"what version are you", in place of an invented status report."""
from __future__ import annotations

from eli.execution.effectors.registry import register as _register


def _h_version_changes(a, args):
    from eli.runtime import version_record
    from eli.body.source import what_changed
    from eli.kernel.request_context import turn_facts_var
    msg = version_record.told() + "\n\n" + what_changed(str((turn_facts_var.get() or {}).get("user_input") or ""))
    return {"ok": True, "action": a, "version": version_record.current_version(), "content": msg, "response": msg,
            "evidence_source": "versions_seen"}


_register("VERSION_CHANGES", _h_version_changes)
