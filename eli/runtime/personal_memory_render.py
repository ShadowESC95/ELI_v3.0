"""Whose rows a personal-memory report may show: the request's user's, and the owner's to the owner."""
from __future__ import annotations

from typing import Iterable, Optional, Tuple


def request_user() -> Tuple[str, bool]:
    """(the user this request is for, whether that user is the install's owner). Outside a request
    from someone else it is the active local user, who is the owner."""
    try:
        from eli.kernel.request_context import user_id_var
        uid = str(user_id_var.get() or "")
    except ImportError:
        uid = ""
    try:
        from eli.memory.policy import is_active_user
        owner = is_active_user(uid)
    except ImportError:
        owner = not uid
    if not uid:
        try:
            from eli.kernel.state import get_active_user_id
            uid = str(get_active_user_id() or "")
        except ImportError:
            uid = ""
    return uid, owner


def rows_for_this_user(columns: Iterable[str]) -> Optional[Tuple[str, tuple]]:
    """A WHERE condition and its parameters that keep a table's rows to the ones this request's user
    may see, given the table's columns; None when none of them may be shown."""
    uid, owner = request_user()
    if "user_id" in {str(c) for c in columns}:
        if owner:
            return "COALESCE(user_id, '') IN ('', ?)", (uid,)
        return "user_id = ?", (uid,)
    return ("1=1", ()) if owner else None
