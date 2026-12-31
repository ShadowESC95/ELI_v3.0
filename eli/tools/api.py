"""eli.api: a small, curated callable surface over ELI's action executor.

Every call proxies to `eli.execution.executor_enhanced.execute()`, for an action the model may choose by
itself (`llm_intent._catalogue`); `api.actions()` lists those. Used by the code-mode restricted executor
(`eli.coding.restricted_exec`), which allows only `api.*` / `execute(...)` calls.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _choosable() -> List[str]:
    from eli.cognition.llm_intent import _catalogue
    return _catalogue()


def _execute(action: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The program is the model's choice of actions: one that needs the user's own words stops it."""
    action = str(action or "").strip().upper()
    if action not in _choosable():
        raise PermissionError(f"{action} needs the user to ask for it in their own words")
    from eli.execution.executor_enhanced import execute as _ex
    return _ex(action, dict(args or {}))


class ELIApi:
    """Curated proxy over the action executor. `.call(action, **args)` is the generic
    escape hatch; named helpers cover a few common, mostly-read actions. Each returns the
    executor's result dict unchanged."""

    def call(self, action: str, **args: Any) -> Dict[str, Any]:
        """Run an action by name: api.call("SUMMARIZE_FILE", path="/x.pdf")."""
        return _execute(action, dict(args))

    def summarize_file(self, path: str, **kw: Any) -> Dict[str, Any]:
        return _execute("SUMMARIZE_FILE", {"path": path, **kw})

    def check_job(self, job_id: Any) -> Dict[str, Any]:
        return _execute("CHECK_JOB", {"job_id": job_id})

    def background_jobs(self) -> Dict[str, Any]:
        return _execute("BACKGROUND_JOBS", {})

    def actions(self) -> List[str]:
        """The names of the actions a program may call."""
        return sorted(_choosable())


api = ELIApi()

__all__ = ["api", "ELIApi"]
