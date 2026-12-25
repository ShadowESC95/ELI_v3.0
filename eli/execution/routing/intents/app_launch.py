"""`open`/`run`/`launch`/`start <thing>`: apps, sites and folders, resolved against website aliases, known directories, then the desktop app list."""
from __future__ import annotations

import re

from eli.execution.app_aliases import WEBSITE_ALIASES
from eli.execution.routing._helpers import _mk
from eli.utils.platform_compat import known_user_dir


def route_app_launch(text: str, raw: str, low: str, text_l: str):
    _open_m = re.match(r"^\s*(open|run|launch|start)\s+(.+?)\s*$", raw, re.I)
    from eli.execution.routing.command_parser import _NOT_A_NAME_FIRST, app_to_open
    if _open_m and _open_m.group(1).lower() in ("start", "run") and \
            _open_m.group(2).split()[0].lower().strip(",.") in _NOT_A_NAME_FIRST:
        _open_m = None
    if _open_m:
        target = re.sub(r"\s+app$", "", _open_m.group(2).strip(), flags=re.I)
        target = re.sub(r"^(?:a|an|the)\s+", "", target, flags=re.I).strip() or target
        target_low = target.lower()

        generic_ide = {
            "ide", "the ide", "editor", "the editor",
            "built in ide", "built-in ide", "gui ide", "eli ide",
            "internal ide", "ide tab", "the ide tab",
        }

        from eli.execution.app_aliases import APP_ALIASES as app_aliases

        def _fs_target(tok: str) -> str:
            """Path for one open-target when it denotes a location, else ""."""
            tok = tok.strip()
            if not tok:
                return ""
            if tok.startswith(("/", "~")):
                return tok
            if tok.lower() in {"trash", "/trash"}:
                return "trash"
            return known_user_dir(tok)

        _parts = [p for p in re.split(r"\s+and\s+(?:then\s+)?", target, flags=re.I) if p.strip()]
        if len(_parts) > 1:
            _resolved = [_fs_target(p) for p in _parts]
            if all(_resolved):
                return _mk(
                    "SEQUENCE",
                    {"steps": [{"action": "OPEN_FILE_SYSTEM", "args": {"path": p}}
                               for p in _resolved]},
                    0.98,
                    matched_by="open.filesystem.multi_target",
                )

        _single = _fs_target(target)
        if (
            _single
            or re.search(r"\b(folder|directory|path)\b", target, re.I)
            or target_low in {"trash", "home", "home directory"}
        ):
            return _mk("OPEN_FILE_SYSTEM", {"path": _single or target}, 0.99,
                       matched_by="open.filesystem.literal_preempt")

        if target_low in generic_ide:
            return _mk("OPEN_IDE", {"name": "ide"}, 0.99, matched_by="open.ide.literal_preempt")

        if target_low in WEBSITE_ALIASES:
            return _mk(
                "OPEN_URL",
                {"url": WEBSITE_ALIASES[target_low]},
                0.99,
                matched_by="open.website.literal_preempt",
            )

        from eli.execution.portable_intent_contract import _browser_open_target
        _bq = _browser_open_target(target)
        if _bq is not None:
            return _mk("OPEN_BROWSER", ({"query": _bq} if _bq else {}), 0.98,
                       matched_by="open.browser.literal_preempt")

        from eli.execution.portable_intent_contract import web_open_target
        _web = web_open_target(target)
        if _web is not None:
            return _mk(_web[0], _web[1], 0.98, matched_by="open.web.literal_preempt")

        named = app_to_open(raw)
        if not named:
            return None
        canonical = app_aliases.get(named.lower(), named)
        return _mk("OPEN_APP", {"name": canonical, "target": canonical}, 0.99,
                   matched_by="open.app.literal_preempt")
    return None
