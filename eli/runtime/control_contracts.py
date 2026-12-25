from __future__ import annotations

import re
from typing import Any

CONTROL_ACTIONS = {
    "SELF_REPORT",
    "RUNTIME_STATUS",
    "GPU_STATUS",
    "REASONING_MODE_STATUS",
    "USER_IDENTITY_SUMMARY",
    "EXPLAIN_LAST_RESPONSE",
    "EXPLAIN_MEMORY_RUNTIME",
    "EXPLAIN_COGNITION_RUNTIME",
    "EXPLAIN_ALL_REASONING_MODES",
    "RUNTIME_AUDIT",
    "IMPORT_AUDIT",
    "GUI_RUNTIME_AUDIT",
    "DIAGNOSE_WRAPPERS",
    "RESOLVE_RUNTIME_PATHS",
    "MEMORY_STATUS",
    "COGNITION_STATUS",
    "MEMORY_RECALL",
    "MEMORY_AUDIT",
    "PERSONAL_MEMORY_SUMMARY",
    "PERSONAL_MEMORY_DEEP_EXPLAIN",
    "ROUTING_FAULT_EXPLAIN",
    "NAME_SOURCE_AUDIT",
    "SELF_ANALYZE",
    "SELF_IMPROVE",
    "SELF_IMPROVEMENT_LOG",
    "SELF_UPDATE",
    "SELF_PATCH",
    "SELF_REPAIR_PLAYBOOK",
    "SELF_UPGRADE",
    "SELF_TEST",
    "EXAMINE_CODE",
    "IMAGE_STATUS",
    "FRONTIER_STATUS",
    "ELI_IDENTITY_AUDIT",
    "GAZE_ENABLE",
    "GAZE_DISABLE",
    "GAZE_STATUS",
    "GAZE_CALIBRATE",
}


_ASKS_FOR_RAW = re.compile(
    r"\b(?:show|give|paste|print|dump|send)\b[^.?!]{0,40}\b(?:trace|raw|json|packet|log|logs|plumbing|evidence|debug)\b"
    r"|\b(?:raw|full)\s+(?:trace|output|packet|json|logs?|data|numbers|figures|report|diagnostics?)\b"
    r"|\b(?:data|diagnostic|log)\s+dump\b|\bdebug\s+(?:trace|output|mode)\b", re.I)


def asks_for_raw(text: Any) -> bool:
    """The person asked to see the trace, the packet or the raw output itself."""
    return bool(_ASKS_FOR_RAW.search(str(text or "")))
