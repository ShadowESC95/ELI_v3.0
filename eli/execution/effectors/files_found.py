"""FIND_FILES: the files on this computer that fit what is known of them (system/file_search)."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict

from eli.execution.effectors._base import asked_for
from eli.execution.effectors.registry import register as _register
from eli.system import file_search

_SHOWN = 20


def _one_line(n: int, hit: file_search.Hit) -> str:
    from eli.memory.document_index import _size
    size = "" if os.path.isdir(hit.path) else f"{_size(hit.size)}, "
    line = f"{n}. {hit.path} ({size}changed {datetime.fromtimestamp(hit.changed):%d %b %Y %H:%M})"
    return line + (f"\n   “{hit.line[:200]}”" if hit.line else "")


def _h_find_files(a: str, args: Dict[str, Any]) -> Dict[str, Any]:
    from eli.cognition.query_planner import parse_window
    from eli.system.named_files import file_meant
    from eli.utils.platform_compat import known_user_dir
    told = {k: " ".join(str(args.get(k) or "").split()) for k in ("name", "kind", "where", "contains", "when", "order")}
    kind = file_search.kind_meant(told["kind"])
    if kind is None and told["kind"]:
        told["name"], kind = f"{told['name']} {told['kind']}".strip(), ""
    if not any((told["name"], kind, told["contains"], told["when"], told["order"])):
        return asked_for(a, "Which file should I look for?", "find the file {answer}", "name")
    where = told["where"]
    if where:
        known = known_user_dir(where)
        where = os.path.expanduser(known) if known else file_meant(where, folders=True)
        if not os.path.isdir(where):
            msg = f"I found no folder called {told['where']} to look in."
            return {"ok": False, "action": a, "error": msg, "content": msg, "response": msg, "found": False}
    window = parse_window(told["when"]) if told["when"] else None
    order = next((o for o, said in file_search.ORDERS.items() if told["order"].lower() in said), "")
    got = file_search.find(told["name"], kind=kind or "", where=where, contains=told["contains"], window=window, order=order)
    left = "" if got.in_time and not got.unread else (
        f" I stopped there: {f'{got.unread} files were left unread' if got.unread else 'not every folder was looked through'}. Name a folder and I look in all of it.")
    what = "folder" if kind == "folder" else "file"
    if not got.hits:
        looked = got.places[-1:] if got.places[-1] == str(Path.home()) else got.places
        msg = f"I found no {what} like that in {', '.join(looked)}.{left}"
        return {"ok": True, "action": a, "content": msg, "response": msg, "found": False, "count": 0}
    many, shown = len(got.hits), got.hits[:1 if order and not args.get("all") else _SHOWN]
    how = ", by what is written in " + ("it" if many == 1 else "them") if got.by == "words" else ""
    lead = f"The {told['order'].lower()} of {many}:" if order and many > 1 else f"I found {many} {what}{'' if many == 1 else 's'}{how}:"
    msg = "\n".join([lead, *(_one_line(n, h) for n, h in enumerate(shown, 1))])
    if many > len(shown) and not order:
        msg += f"\nand {many - len(shown)} more."
    if len(shown) == 1:
        from eli.kernel.request_context import keep_for_conversation
        keep_for_conversation("last_used_path", shown[0].path)
    return {"ok": True, "action": a, "content": msg + left, "response": msg + left, "path": shown[0].path if len(shown) == 1 else "",
            "count": many, "listed": [{"title": Path(h.path).name, "ref": h.path} for h in shown],
            "follow_up": {"action": "OPEN_FILE_SYSTEM", "arg": "path", "field": "ref"}}


_register("FIND_FILES", _h_find_files)
