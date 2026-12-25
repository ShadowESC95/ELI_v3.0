from __future__ import annotations

import inspect
from typing import Any

from eli.utils.log import get_logger

log = get_logger(__name__)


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


