"""Closing the window does not run the engine's shutdown on the window's thread.

The shutdown writes the session summary with a model call (30 s in a real session), and run from
closeEvent it kept the window on screen and unresponsive until it finished: GNOME showed "ELI is
not responding" on every close. main() runs the registered exit handlers once app.exec() returns.
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
CANDIDATES = ("eli/gui/main_window/window.py", "eli/gui/eli_pro_audio_gui_v2_0.py")


def _window_source():
    for rel in CANDIDATES:
        path = ROOT / rel
        if path.is_file() and "def closeEvent" in path.read_text(encoding="utf-8"):
            return path.read_text(encoding="utf-8")
    raise AssertionError("window source not found")


def _function(src, name):
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(name)


def test_close_event_does_not_call_shutdown():
    calls = [n.func.attr for n in ast.walk(_function(_window_source(), "closeEvent"))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
    assert "shutdown" not in calls
    assert "hide" in calls


def test_main_runs_the_exit_handlers_after_the_event_loop():
    body = ast.unparse(_function(_window_source(), "main"))
    assert body.index("app.exec()") < body.index("_run_exitfuncs()") < body.index("hard_exit(")


def test_the_process_ends_without_waiting_on_what_its_threads_held():
    """On Windows os._exit is ExitProcess: every other thread ends, then each DLL's detach routine runs, and
    one waiting on what a killed thread held never returns. The window's check printed its result and sat
    there for ten minutes, 3 runs in 16 on Windows runners. hard_exit ends the process with its code, after
    what the caller flushed and without the exit handlers."""
    import subprocess
    import sys
    probe = ("import atexit, threading, time\n"
             "atexit.register(lambda: print('handlers ran', flush=True))\n"
             "threading.Thread(target=time.sleep, args=(600,)).start()\n"
             "from eli.utils.platform_compat import hard_exit\n"
             "print('flushed', flush=True)\n"
             "hard_exit(3)\n")
    out = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 3 and out.stdout.split() == ["flushed"], (out.returncode, out.stdout, out.stderr[-2000:])


def test_the_conversation_is_saved_as_it_grows_into_one_file(tmp_path):
    """The conversation file was written only on close; the 2026-10-08 crash lost the whole evening.
    It is now rewritten after each reply, one file per conversation."""
    import json
    import logging
    import types
    from datetime import datetime

    src = next(p.read_text(encoding="utf-8") for p in sorted((ROOT / "eli/gui").rglob("*.py"))
               if "def save_conversation" in p.read_text(encoding="utf-8"))
    ns = {"datetime": datetime, "json": json, "gui_conversations_dir": lambda: tmp_path, "now_timestamp": lambda: "now",
          "QMessageBox": None, "log": logging.getLogger("test")}
    exec(compile(ast.Module([_function(src, "save_conversation")], []), "save", "exec"), ns)
    window = types.SimpleNamespace(conversation_history=[{"role": "user", "content": "hi"}],
                                   status_signal=types.SimpleNamespace(emit=lambda *a: None))
    ns["save_conversation"](window, quiet=True)
    window.conversation_history.append({"role": "assistant", "content": "hello"})
    ns["save_conversation"](window, quiet=True)
    files = list(tmp_path.glob("conversation_*.json"))
    assert len(files) == 1 and len(json.loads(files[0].read_text())["messages"]) == 2
    window._autosave_enabled = False
    window.conversation_history.append({"role": "user", "content": "more"})
    ns["save_conversation"](window, quiet=True)
    assert len(json.loads(files[0].read_text())["messages"]) == 2
