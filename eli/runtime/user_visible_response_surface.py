from __future__ import annotations

import inspect
import json
from typing import Any

from eli.utils.log import get_logger

log = get_logger(__name__)


def format_name_source_audit(text: Any = "") -> str:
    return json.dumps(
        {
            "surface": "name_source_evidence",
            "allowed_sources": [
                "SQLite memory rows",
                "conversation rows",
                "settings fields",
                "profile artifacts",
                "imported or quarantined memory",
            ],
            "question": str(text or ""),
        },
        ensure_ascii=False,
        indent=2,
    )




def _consume_generator(gen: Any) -> str:
    try:
        from eli.kernel.engine import MAIN_REPLY_DONE_SENTINEL as _done
    except Exception:
        _done = "__MAIN_REPLY_DONE__"
    parts: list[str] = []
    try:
        for chunk in gen:
            if chunk is None or chunk == _done:
                continue
            if isinstance(chunk, str):
                parts.append(chunk.replace(_done, ""))
            elif isinstance(chunk, dict):
                val = (
                    chunk.get("response")
                    or chunk.get("content")
                    or chunk.get("text")
                    or chunk.get("delta")
                    or chunk.get("message")
                )
                if val:
                    parts.append(str(val))
            else:
                parts.append(str(chunk))
    except Exception as e:
        parts.append(f"[stream failed: {type(e).__name__}: {e}]")
    return "".join(parts).strip()


def coerce_user_visible(result: Any, user_input: Any = "", mode: Any = "") -> str:
    if inspect.isgenerator(result) or inspect.isasyncgen(result):
        return _consume_generator(result)

    if isinstance(result, str):
        _s = result.strip()
        if (
            (_s.startswith("{") or _s.startswith("["))
            and (
                '"surface":' in _s[:800]
                or "memory_truth_evidence" in _s[:800]
                or "missing_user_visible_text" in _s[:800]
            )
        ):
            try:
                _blob = json.loads(_s)
                _surface = _blob.get("surface", "")
                if _surface == "identity_evidence":
                    return "Identity: ELI — runtime snapshot present, persona files loaded."
                if _surface in ("runtime_evidence", "identity_runtime_evidence"):
                    _resp = _blob.get("response") or _blob.get("content") or ""
                    if _resp:
                        return str(_resp).strip()
                for _k in ("response", "content", "text", "message"):
                    _v = _blob.get(_k)
                    if isinstance(_v, str) and _v.strip():
                        return _v.strip()
            except Exception:
                pass
            return "A diagnostic evidence packet was produced, but it is not a user-facing answer."
        return result

    if isinstance(result, dict):
        action = str(result.get("action") or "").upper()

        for key in ("response", "content", "message", "text"):
            val = result.get(key)
            if val is not None and hasattr(val, "__next__"):
                return _consume_generator(val)
            if isinstance(val, str) and val.strip():
                return val.strip()

        return f"No user-visible response was produced for action {action or 'UNKNOWN'}."

    if result is None:
        return ""

    return str(result)


