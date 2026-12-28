"""Shell and UNIX command routing, disk usage, habits and plugins: real command shapes and bare UNIX verbs run as commands."""
from __future__ import annotations

import re

from eli.execution.routing._helpers import (
    _mk,
)


def route_shell_ops(text: str, raw: str, low: str, text_l: str):
    shell_prefixes = (
        "bash ",
        "shell cmd ",
        "$ ",
        "terminal: ")
    for pfx in shell_prefixes:
        if low.startswith(pfx):
            cmd = raw[len(pfx):].strip().strip("`")
            if cmd:
                return _mk("SHELL_EXEC", {
                           "cmd": cmd}, 0.95, matched_by="shell.prefix", entities={"cmd": cmd})

    m = re.match(r'^`([^`]+)`$', raw)
    if m:
        return _mk("SHELL_EXEC", {"cmd": m.group(
            1)}, 0.93, matched_by="shell.backticks", entities={"cmd": m.group(1)})

    if re.match(r"^(?:show\s+)?habits?(?:\s+status)?$",
                low) or re.match(r"^(?:my\s+)?habits?$", low):
        return _mk("HABIT_STATUS", {}, 0.95, matched_by="habits.status")
    if re.search(r"\bhabits?\b", low) and re.search(
        r"\b(detect(?:ed)?|notic(?:e|ed)|spot(?:ted)?|observed|"
        r"have you (?:found|seen|got|detected|noticed)|do you have|"
        r"picked up|learned|recogni[sz]ed)\b",
        low,
    ):
        return _mk("HABIT_STATUS", {}, 0.95, matched_by="habits.detected_query")

    if low.strip() in ("system settings", "settings", "preferences"):
        return _mk("OPEN_SYSTEM_SETTINGS", {}, 0.98,
                   matched_by="system.settings")

    if re.search(r"\bself[\s_-]*test\b",
                 low) or low.strip() in ("run self test", "self test"):
        return _mk("SELF_TEST", {}, 0.95, matched_by="self.self_test")

    if low.strip() in ("self analyze", "self analyse", "self-analyze", "self-analyse"):
        return _mk("SELF_ANALYZE", {}, 0.95, matched_by="self.analyze")

    if re.search(r"\binstalled\s+plugins\b",
                 low) or low.strip() == "plugin status":
        return _mk("PLUGIN_LIST", {"scope": "installed"},
                   0.95, matched_by="plugin.list_installed")

    return None
