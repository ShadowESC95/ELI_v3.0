from __future__ import annotations
import threading
from typing import Any, Dict, Optional

from eli.world.agency.autonomy_engine import EliWorldAutonomyEngine
from eli.world.agency.reflection_bridge import load_persona_text
from eli.world.core.schemas import WorldEvent

# Singleton: the engine is stateful and caches what it parsed.
_engine_instance: Optional[EliWorldAutonomyEngine] = None
_engine_lock = threading.Lock()


def _get_engine() -> EliWorldAutonomyEngine:
    global _engine_instance
    if _engine_instance is None:
        with _engine_lock:
            if _engine_instance is None:
                _engine_instance = EliWorldAutonomyEngine()
    return _engine_instance


def get_world_state() -> Dict[str, Any]:
    return _get_engine().load().to_dict()


def append_event(event_type: str, source: str, summary: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Put an event through the world and return the world after it. When the world on disk could not
    be read, the change is applied to a stand-in only and not saved: the result then carries
    "not_saved", why the world was not read, so a change is never reported done that was not kept."""
    engine = _get_engine()
    event = WorldEvent(event_type=event_type, source=source, summary=summary, payload=payload or {})
    state = engine.ingest_event(event, persona_text=load_persona_text())
    out = state.to_dict()
    not_saved = getattr(state, "_not_saved", "")
    if not_saved:
        out["not_saved"] = not_saved
    return out


if __name__ == "__main__":
    state = append_event("reflection", "manual_test", "Eli's World frontier local autonomy engine initialized.", {"depth": 0.75, "offline": True})
    print(state["avatar"])
