"""Canonical 12-stage pipeline trace — single numbering for blueprint, orchestrator, and engine.

Every runtime path logs via ``log_pipeline_stage()`` so "S12" always means
LEARNING + STATE UPDATE from ``pipeline.py`` STEPS, not an ad-hoc sub-label.
"""
from __future__ import annotations

import os
from typing import Any, Dict

from eli.utils.log import get_logger

log = get_logger(__name__)

STAGE_NAMES: Dict[int, str] = {
    1: "PERCEIVE_INGEST",
    2: "INPUT_GUARDS",
    3: "ROUTER",
    4: "GROUNDING_GATE",
    5: "PLANNER",
    6: "AGENT_BUS",
    7: "CONTEXT_ASSEMBLY",
    8: "INFERENCE_BROKER",
    9: "REASONING_SYNTHESIS",
    10: "OUTPUT_GOVERNOR",
    11: "RESPONSE_DELIVERY",
    12: "LEARNING_STATE_UPDATE",
}


def traced() -> bool:
    """Whether the user asked for each step of a turn in the log (ELI_PIPELINE_TRACE)."""
    return os.environ.get("ELI_PIPELINE_TRACE", "").strip().lower() in ("1", "true", "yes", "on")


def log_step(part: str, name: str, /, *, req: str = "", **fields: Any) -> None:
    """One step of a turn as one part of ELI took it, when traced: ``[PIPELINE][ORCH] stage=S03_route req=… action=…``."""
    if traced():
        log.debug("[PIPELINE][%s] %s", part, " ".join(f"{k}={v}" for k, v in {"stage": name, "req": req or "n/a", **fields}.items()))


def stage_label(stage: int) -> str:
    return STAGE_NAMES.get(int(stage), f"STAGE_{stage}")


def log_pipeline_stage(
    stage: int,
    *,
    component: str,
    detail: str = "",
    req_id: str = "",
    **fields: Any,
) -> None:
    """Unified pipeline log line: ``[PIPELINE] S06 AGENT_BUS orchestrator …``."""
    try:
        num = int(stage)
    except Exception:
        num = 0
    name = stage_label(num)
    parts = [f"S{num:02d}", name, str(component or "unknown")]
    if detail:
        parts.append(str(detail))
    if req_id:
        parts.append(f"req={req_id}")
    for k, v in fields.items():
        parts.append(f"{k}={v}")
    log.debug("[PIPELINE] " + " ".join(parts))
