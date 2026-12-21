"""Shell effector — RUN_CMD, SHELL_EXEC (security-gated via shell_gate)."""
from __future__ import annotations

import os
import re
import subprocess
import shutil
from typing import Any, Dict, List, Optional

from eli.utils.log import get_logger

log = get_logger(__name__)

# Commands of cmd.exe itself, not programs: RUN_CMD runs them inside cmd on Windows
_WINDOWS_CMD_BUILTINS = frozenset({
    "dir", "echo", "type", "copy", "move", "ren", "rename", "md", "mkdir", "rd", "rmdir", "del", "erase",
    "cls", "set", "ver", "vol", "date", "time", "path", "pushd", "popd", "start", "assoc", "ftype",
    "mklink", "title", "color", "cd", "chdir",
})


# The shell's own commands, not programs on PATH
_POSIX_BUILTINS = frozenset({
    "cd", "echo", "export", "source", ".", "alias", "unalias", "type", "set", "unset", "exit", "pwd", "read",
    "test", "[", "true", "false", "eval", "exec", "ulimit", "umask", "wait", "jobs", "fg", "bg", "history",
    "printf", "command", "hash", "times", "trap", "shift", "getopts", "kill",
})


_SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh", "ash"))


def runnable(cmd: str) -> bool:
    """Whether `cmd` starts with something a shell can run: a program on PATH, a built-in of the shell (or
    of cmd.exe), or a path. "execute these fixes now" names no command: "these" is not one, and running it
    printed "/bin/sh: 1: the: not found"."""
    import shlex
    try:
        words = shlex.split(str(cmd or ""), posix=True)
    except ValueError:
        words = str(cmd or "").split()
    words = [w for w in words if w != "sudo" and not ("=" in w and w.split("=", 1)[0].isidentifier())]
    if not words:
        return False
    head = words[0]
    if head.startswith(("/", "./", "../", "~", "$")) or "\\" in head or ":\\" in head:
        return True
    low = head.lower()
    return bool(shutil.which(head)) or low in _POSIX_BUILTINS or low in _WINDOWS_CMD_BUILTINS


def plain_line(cmd: str) -> str:
    """The line itself when all that stands around it is a second shell ("bash -c 'ls'" is "ls"): SHELL_EXEC starts
    one already, and the gate and the owner read what is really run."""
    import shlex
    try:
        words = shlex.split(str(cmd or ""))
    except ValueError:
        return str(cmd or "")
    if len(words) == 3 and words[1] == "-c" and os.path.basename(words[0]) in _SHELLS:
        return words[2].strip()
    return str(cmd or "")


def _execute_impl(*a, **k):
    from eli.execution.executor_enhanced import _execute_impl as _f
    return _f(*a, **k)


# What a terminal would colour or move the cursor with
_TERMINAL_CODES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\\\))")


def shown_output(cmd: str, status: Optional[int], out: str, folder: str = "", stopped: str = "") -> str:
    """What a command did, as the chat shows it: the command, where it ran when that is not the home folder, how
    it ended when that was not well, and its output as it was printed, in a block so nothing in it is read as
    formatting. A command that printed nothing says so."""
    from eli.cognition.context_budget import head_and_tail
    text = head_and_tail(_TERMINAL_CODES.sub("", str(out or "")).strip("\n"))
    at = f" in {folder}" if folder else ""
    how = stopped or (f"ended with exit status {status}" if status else "")
    if not text.strip():
        return f"`{cmd}` {how or 'ran'}{at} and printed nothing."
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`{3,}", text)), default=0))
    return f"`{cmd}`{at}{' ' + how if how else ''}:\n\n{fence}text\n{text}\n{fence}"


def _run_to_the_end(argv: List[str], cwd: Optional[str]) -> Dict[str, Any]:
    """A command the owner said yes to, run until it ends or the owner presses Stop: how long a test run or a
    build takes is not ELI's to guess."""
    from eli.cognition.gguf_inference import is_cancel_requested
    from eli.plugins.subprocess_sandbox import terminate_tree
    proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", start_new_session=(os.name == "posix"))
    while True:
        try:
            out, _ = proc.communicate(timeout=0.2)
            return {"out": out or "", "status": proc.returncode, "stopped": ""}
        except subprocess.TimeoutExpired:
            if is_cancel_requested():
                terminate_tree(proc)
                out, _ = proc.communicate()
                return {"out": out or "", "status": proc.returncode, "stopped": "was stopped"}


# What a shell ends with when it could not start the command: no program (126), none by that name (127; cmd.exe, 9009).
_NOT_STARTED = (126, 127, 9009)
# "Permission denied" for a program's text said nothing about what to do instead.
_NO_PROGRAM = ("That file is not one the system starts by itself: the program that runs files of its kind has to stand in front "
               "of it, as an interpreter's name does before a script.")
# A folder where the program goes was told the same, and bash was put in front of it.
_A_FOLDER = ("That is a folder, and a folder is not run: the program that is to work on it has to stand in front of it, with the "
             "folder as what it is given.")


# A program of a kind the shell does not read, with no first line saying what runs it: the shell read the Python as its own
# commands, ended with status 2, and the model, told nothing of why, gave the task up.
_READ_AS_SHELL = ("That file has no first line (#!) naming the program that runs it, so the shell read it as shell commands: "
                  "the program that runs files of its kind has to stand in front of it.")


def _named_first(path: str) -> List[str]:
    """The program a file's first line names (``#!/usr/bin/env python3`` -> ["python3"]), or []."""
    try:
        with open(path, "rb") as fh:
            first = fh.readline(4096).decode("utf-8", "replace").strip()
    except OSError:
        return []
    words = first[2:].split() if first.startswith("#!") else []
    if words and os.path.basename(words[0]) == "env":
        words = [w for w in words[1:] if not w.startswith("-")][:1]
    return [os.path.basename(words[0]), *words[1:]] if words else []


def _for_it(line: str, cwd: str, *, unnamed_only: bool = False) -> str:
    """" For cost.py that is: python3 cost.py": the line that runs the first program of `line` that is a file here, with
    the program its first line names or the one for its kind. With `unnamed_only`, only a file whose first line names
    none and whose kind is not read by a shell. "" when nothing says."""
    import shlex
    from eli.coding.sandbox import runner_for
    from eli.execution.shell_gate import runs_files
    for word in runs_files(line, scripts=False):
        path = os.path.join(cwd, os.path.expanduser(word))
        if not os.path.isfile(path):
            continue
        named = _named_first(path)
        language, runner = runner_for(path)
        if unnamed_only and (named or language in ("", "bash")):
            return ""
        if named or runner:
            return f" For {word} that is: {shlex.join([*(named or runner), word])}"
        return ""
    return ""


def _not_started(line: Any, cwd: str) -> str:
    """What to do instead when the system could not start a line's program (126, or no right to run it): a folder named
    where a program, or an interpreter's script, goes is told to be given to a program; anything else is _NO_PROGRAM,
    with the line that runs it where the file says what runs it or is of a kind ELI runs. `line` is the line, or the
    words it was split into."""
    import shlex
    from eli.execution.shell_gate import runs_files
    line = shlex.join(line) if isinstance(line, (list, tuple)) else str(line)
    if any(os.path.isdir(os.path.join(cwd, os.path.expanduser(word))) for word in runs_files(line)):
        return _A_FOLDER
    return _NO_PROGRAM + _for_it(line, cwd)


def _read_as_shell(line: str, cwd: str) -> str:
    """After a line ended badly: _READ_AS_SHELL with the line that runs its program, when that program is a file of a kind
    a shell does not read and its first line names nothing to run it with; else ""."""
    said = _for_it(line, cwd, unnamed_only=True)
    return _READ_AS_SHELL + said if said else ""


def _h_run_cmd(a, args):
    argv, cwd = [], None
    try:
        cmd = args.get("cmd") or args.get("command") or ""

        # A list cmd is joined for pattern matching, so ["bash", "-c", "..."] cannot slip past as a repr.
        if isinstance(cmd, (list, tuple)):
            _cmd_str = " ".join(str(x) for x in cmd)
        else:
            _cmd_str = str(cmd)

        # Security gate: eli/execution/shell_gate.py (protected) checks every command in the line.
        from eli.execution.shell_gate import UNDOABLE, changes, check_command as _shell_gate_check, classify, consented
        from eli.runtime.shell_followup import ask_first, may_approve
        # What the owner asks for and can have back runs at once; anything else that is no read waits for their yes.
        agreed = bool(_cmd_str) and (consented() == _cmd_str or (classify(_cmd_str)[0] == UNDOABLE and may_approve()))
        _gate = _shell_gate_check(cmd, approved=_cmd_str if agreed else None)
        if _gate is not None:
            asked = "" if agreed else ask_first(_cmd_str)
            if asked:
                _gate.update(content=asked, response=asked, needs_input=True)
            _gate["action"] = a
            return _gate

        from eli.runtime.shell_followup import folder_in_talk
        cwd = os.path.expanduser(str(args.get("cwd") or folder_in_talk() or "")) or None
        timeout = int(args.get("timeout", 30))
        shell = bool(args.get("shell", False))

        # Accept both ["ls", "/path"] and "ls /path"
        if isinstance(cmd, (list, tuple)):
            cmd_list = [str(x) for x in cmd if str(x).strip() != ""]
            if not cmd_list:
                return {"ok": False, "action": a, "error": "empty_cmd", "content": "", "response": ""}
            argv = cmd_list
        else:
            cmd_str = str(cmd).strip()
            if not cmd_str:
                return {"ok": False, "action": a, "error": "empty_cmd", "content": "", "response": ""}
            import shlex
            from eli.utils import platform_compat as _pc_rc
            if shell:
                # SHELL_EXEC: the OS's own shell, after the gate above has read the whole line
                argv = (["cmd.exe", "/d", "/s", "/c", cmd_str] if _pc_rc.WINDOWS
                        else ["/bin/sh", "-c", cmd_str])
            else:
                # Windows paths keep their backslashes, and cmd's built-ins run inside cmd.
                argv = [t.strip('"') for t in shlex.split(cmd_str, posix=not _pc_rc.WINDOWS)]
                if (_pc_rc.WINDOWS and argv and not shutil.which(argv[0])
                        and argv[0].lower() in _WINDOWS_CMD_BUILTINS):
                    argv = ["cmd.exe", "/d", "/s", "/c", subprocess.list2cmdline(argv)]
            if not argv:
                return {"ok": False, "action": a, "error": "empty_cmd", "content": "", "response": ""}
        stopped = ""
        kept = changes(cmd, cwd or os.getcwd())
        if agreed:
            ended = _run_to_the_end(argv, cwd)
            out, status, stopped = ended["out"], ended["status"], ended["stopped"]
        else:
            try:
                p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, shell=False)
                out, status = (p.stdout or "") + (p.stderr or ""), p.returncode
            except subprocess.TimeoutExpired as late:
                so_far = [x.decode(errors="replace") if isinstance(x, bytes) else str(x or "") for x in (late.stdout, late.stderr)]
                out, status, stopped = "".join(so_far), None, f"was stopped after {timeout} s, still running"
        # `ran`: the command was carried out, and its exit status is its own answer (grep's 1 is "no match")
        if status == 126:
            out = f"{out.rstrip()}\n{_not_started(_cmd_str, cwd or os.getcwd())}"
        elif status not in (0, None) and (hint := _read_as_shell(_cmd_str, cwd or os.getcwd())):
            out = f"{out.rstrip()}\n{hint}"
        return {"ok": status == 0 and not stopped, "action": a, "code": status, "ran": status not in _NOT_STARTED,
                "cwd": cwd or "", "content": out, "response": shown_output(_cmd_str.strip(), status, out, cwd or "", stopped)
                + ("\n\nSay \"undo that\" to have it as it was." if kept and status == 0 else "")}
    except Exception as e:
        why = (_not_started(argv, cwd or os.getcwd()) if isinstance(e, OSError) and argv
               and os.path.exists(os.path.join(cwd or "", argv[0])) else str(e))
        return {"ok": False, "action": a, "error": why, "content": why, "response": why}


def _h_shell_exec(a, args):
    cmd = args.get("cmd") or args.get("command") or ""
    return _execute_impl("RUN_CMD", {"cmd": cmd, "shell": True,
                                     **{k: args[k] for k in ("cwd", "timeout") if args.get(k)}})


from eli.execution.effectors.registry import register as _register

for _action, _fn in {
    "RUN_CMD": _h_run_cmd,
    "SHELL_EXEC": _h_shell_exec,
}.items():
    _register(_action, _fn)
