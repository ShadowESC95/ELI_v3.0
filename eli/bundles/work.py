"""The work an add-on does when ELI asks it, one way for every add-on.

An add-on's description lists what it can be asked to do ("work"), and the command that does it
("work_command"; an add-on installed in ELI's own Python needs none):

    "work": [{"id": "music", "about": "Compose a piece of music in ELI Creation Station, as a sound file",
              "say": ["compose a calm tune in Creation Station"],
              "takes": {"seconds": "how long", "title": "what to call it"}, "needs": []}],
    "work_command": ["/opt/eli-creation/app/eli-creation", "work"]

Work that only reads says so ("reads": true), and may then be asked for by a question ("what did the duct study give?").
Each becomes an action of ELI's like any other (`offer`: CREATION_MUSIC), so a request, a plan and what ELI learns of its
actions reach it, and with no such add-on here there is none. The action starts the add-on's own program as a
background job: it can be followed ("how is it going?"), stopped, and is told when it ends. The program is given one file:

    {"do": "music", "args": {"seconds": 40}, "report": "<file it writes to>"}

and writes one JSON object a line to the report: {"progress": 0.4, "stage": "Mixing"}, and last
{"said": "what was made", "files": [...]} or {"error": "why not"}. Files, since a program without a console has no
output to read on Windows. ELI Legal is never worked from here: its matters are its own (shared_memory.POLICY).
"""
from __future__ import annotations

import atexit
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Dict, List

from eli.utils.log import get_logger

log = get_logger(__name__)

POLL_SECONDS = 0.25
_offered: Dict[str, tuple] = {}
_running: set = set()
_lock = threading.Lock()


def _may_be_worked(bundle_id: str) -> bool:
    """One ELI keeps the work of, or another publisher's; never an ELI product that shares no work."""
    from eli.bundles.shared_memory import allowed
    from eli.licensing.products import OFFICIAL_BUNDLES
    return bundle_id not in OFFICIAL_BUNDLES or "work" in allowed(bundle_id)


def offer() -> List[str]:
    """Make an action of every piece of work the add-ons here do, and take back those of one that is gone."""
    from eli.bundles import discover
    from eli.execution.effectors import registry
    found: Dict[str, tuple] = {}
    for bundle in discover().values():
        if not _may_be_worked(bundle.id) or not (bundle.kind == "in-process" or bundle.extra.get("work_command")):
            continue
        for work in bundle.extra.get("work") or ():
            try:
                action = re.sub(r"\W+", "_", f"{bundle.id}_{work['id']}").upper()
                takes = {str(k): str(v) for k, v in (work.get("takes") or {}).items()}
                said = {"about": ("Add-ons", str(work["about"]), [f"“{s}”" for s in work.get("say") or ()]), "takes": takes,
                        "needs": tuple(k for k in work.get("needs") or () if k in takes),
                        "many": tuple(k for k in work.get("many") or () if k in takes), "shown": "quick", "direct": True, "details": True,
                        "effect": "observe-only" if work.get("reads") else "local-file-write"}
            except (KeyError, TypeError, AttributeError):
                log.warning("%s describes work that cannot be read: %r", bundle.title, work)
                continue
            if action not in _offered and registry.get(action) is not None:
                log.warning("%s names its work %s, which is ELI's own action", bundle.title, action)
                continue
            found[action] = (bundle.id, str(work["id"]), said)
    with _lock:
        for action in set(_offered) - {a for a, held in found.items() if held == _offered.get(a)}:
            registry.withdraw(action)
            _offered.pop(action)
        for action in set(found) - set(_offered):
            registry.register(action, _start, **found[action][2])
            _offered[action] = found[action]
    return sorted(_offered)


def in_words() -> List[str]:
    """What the add-ons here can be asked for, as lines for "what can you do?"; [] when none offers work."""
    lines = [f"- {said['about'][1]}" + (f": {said['about'][2][0]}" if said["about"][2] else "") for _b, _w, said in _offered.values()]
    return ["Work your add-ons do when you ask me:", *sorted(lines), "", "Everything else I can do:"] if lines else []


def _start(action: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Start the work as a background job, or say why it cannot be."""
    from eli.bundles import discover, entitled
    from eli.runtime.background_tasks import get_background_tasks
    bundle_id, work_id, said = _offered[action]
    bundle = discover().get(bundle_id)
    given = {k: v for k, v in args.items() if k in said["takes"] and v not in (None, "", [])}
    missing = [said["takes"][k] for k in said["needs"] if k not in given]
    allowed, why = entitled(bundle) if bundle else (False, "it is not installed on this computer any more")
    if missing or not allowed:
        msg = f"I need to know {' and '.join(missing)} first." if allowed else f"{bundle.title if bundle else bundle_id}: {why}"
        return {"ok": False, "action": action, "error": msg, "content": msg, "response": msg}
    job = get_background_tasks().submit(f"{bundle.title}: {said['about'][1]}", run, bundle, work_id, given,
                                        meta={"action": action, "bundle": bundle.id, "stoppable": True})
    msg = (f"I've started this in {bundle.title} as job #{job}. I'll tell you when it ends; ask how it's going any time, "
           f"or say “cancel job {job}”.")
    return {"ok": True, "action": action, "background": True, "job_id": job, "content": msg, "response": msg}


def _command(bundle: Any) -> List[str]:
    if bundle.extra.get("work_command"):
        return [str(part) for part in bundle.extra["work_command"]]
    return [sys.executable, *([] if getattr(sys, "frozen", False) else ["-m", "eli"]), "--bundle", bundle.id, "work"]


def run(bundle: Any, work_id: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """Do one piece of work in the add-on's own program and give what it says came of it."""
    from eli.bundles import _runnable, core_server, needs_server
    from eli.core.host_env import host_env
    from eli.core.paths import data_dir
    from eli.plugins.subprocess_sandbox import terminate_tree, windows_job
    from eli.runtime.background_tasks import report, stop_asked
    command = _command(bundle)
    if why_not := _runnable(command[0]):
        return {"ok": False, "error": f"{bundle.title} cannot start: {why_not}"}
    own = Path(data_dir()) / "runtime"
    own.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="addon-work-", dir=own, ignore_cleanup_errors=True) as folder, \
            (core_server.serving() if needs_server(bundle) else nullcontext()) as port:
        ask, told, errors = Path(folder) / "ask.json", Path(folder) / "report.jsonl", Path(folder) / "errors.txt"
        ask.write_text(json.dumps({"do": work_id, "args": args, "report": str(told)}, ensure_ascii=False), encoding="utf-8")
        told.touch()
        with errors.open("wb") as sink:
            program = subprocess.Popen(
                [*command, str(ask)], stdin=subprocess.DEVNULL, stdout=sink, stderr=sink, cwd=folder,
                env={**host_env(), **({"ELI_API_PORT": str(port)} if port else {})},
                **({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {"start_new_session": True}))
        if os.name == "nt":
            program.job = windows_job(program)  # type: ignore[attr-defined]
        _running.add(program)
        last: Dict[str, Any] = {}
        try:
            with told.open(encoding="utf-8", errors="replace") as lines:
                part = ""
                while True:
                    ended = program.poll() is not None
                    part += lines.read()
                    *whole, part = part.split("\n")
                    for line in whole:
                        last = _heard(line, report) or last
                    if ended:
                        break
                    if stop_asked():
                        return {"ok": False, "skipped": True, "said": "stopped, as you asked"}
                    time.sleep(POLL_SECONDS)
        finally:
            terminate_tree(program)
            _running.discard(program)
        if "said" not in last:
            said = str(last.get("error") or "").strip() or errors.read_text(encoding="utf-8", errors="replace").strip()[-600:]
            return {"ok": False, "error": said or f"{bundle.title} ended without saying what came of it (exit {program.returncode})"}
    files = [str(f) for f in last.get("files") or () if Path(str(f)).is_file()]
    msg = "\n".join([str(last["said"]).strip(), *files])
    return {"ok": True, "content": msg, "response": msg, "files": files, **({"document_path": files[0]} if files else {})}


def _heard(line: str, report: Any) -> Dict[str, Any] | None:
    """One line of the add-on's report: progress is passed on; how it ended is given back."""
    try:
        told = json.loads(line)
        if "progress" in told:
            report(round(100 * max(0.0, min(1.0, float(told["progress"])))), 100, str(told.get("stage") or "working")[:80])
        return told if "said" in told or "error" in told else None
    except (ValueError, TypeError):
        return None


@atexit.register
def _stop_all() -> None:
    """Nothing ELI started goes on working after ELI has closed."""
    from eli.plugins.subprocess_sandbox import terminate_tree
    for program in list(_running):
        terminate_tree(program)


__all__ = ["in_words", "offer", "run"]
