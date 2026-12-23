"""Every name and window method the GUI code uses exists when it runs, and the window builds.

The window's modules and the Labs tabs take their imports from a shared _common.py with
`import *`. A clean-up removed the imports _common.py did not use itself, which were the ones
every other module used: the window raised NameError on `deque` before it drew anything, and
the Screen tab connected to two methods the split window never had. Nothing built the window,
so every test passed. pyflakes cannot follow `import *`; tests/_gui_runtime_checks.py looks
each name it cannot resolve up on the module as imported, and builds the window offscreen.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
WINDOW_MODULE = "eli.gui.main_window"
# The start-up window and the parts it shares with the window: modules of their own, which the window's name check
# did not read. One used three Qt classes it never imported, and the start-up window failed only when it opened.
PANEL_MODULES = sorted(f"eli.gui.panels.{p.stem}" for p in (ROOT / "eli" / "gui" / "panels").glob("*.py")
                       if not p.stem.startswith("_"))


def _run(what: str, tmp_path, timeout: int = 300, module: str = WINDOW_MODULE) -> dict:
    env = dict(os.environ)
    for key in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        env[key] = str(tmp_path / "home")
    env.update(ELI_DATA_DIR=str(tmp_path / "data"), ELI_CONFIG_DIR=str(tmp_path / "config"),
               ELI_PERSONA_AUTO_PATH=str(tmp_path / "persona.auto.txt"),
               ELI_WORLD_DIR=str(tmp_path / "world"), ELI_NOTEBOOK_DIR=str(tmp_path / "notebook"),
               ELI_OFFLINE="1", ELI_FORCE_CPU="1", QT_QPA_PLATFORM="offscreen",
               # the run's own settings file would take what the window saves (ELI_SETTINGS_FILE wins
               # over ELI_CONFIG_DIR), and every later test would read it
               ELI_SETTINGS_FILE=str(tmp_path / "config" / "settings.json"),
               # a build that stalls prints where every thread is when the time is up, and ends: one on Windows
               # ran out of time and left nothing to say where it had stopped
               ELI_GUI_CHECK_SECONDS=str(timeout))
    try:
        proc = subprocess.run([sys.executable, "-m", "tests._gui_runtime_checks", what, module],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout * 2)
    except subprocess.TimeoutExpired as exc:   # it could not even say where it was
        pytest.fail(f"no answer in {timeout * 2}s\n{exc.stdout or ''}\n{exc.stderr or ''}")
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")]
    stalled = proc.stderr.find("Timeout (")
    assert lines, f"exit {proc.returncode}\n{proc.stdout[-3000:]}\n" + (
        proc.stderr[stalled:] if stalled >= 0 else proc.stderr[-3000:])
    result = json.loads(lines[-1][len("RESULT "):])
    if "skip" in result:
        pytest.skip(result["skip"])
    return result


@pytest.mark.parametrize("module", [WINDOW_MODULE, *PANEL_MODULES])
def test_every_name_resolves_when_the_module_runs(tmp_path, module):
    missing = _run("names", tmp_path, module=module)["missing"]
    assert not missing, "names that do not exist at runtime:\n" + "\n".join(missing)


def test_every_method_the_window_calls_on_itself_exists(tmp_path):
    missing = _run("methods", tmp_path)["missing"]
    assert not missing, "the window calls what it does not have:\n" + "\n".join(missing)


def test_the_window_builds_with_every_tab(tmp_path):
    built = _run("window", tmp_path)
    assert not built["failed"], "tabs that fell back to 'unavailable':\n" + "\n".join(built["failed"])
    assert any("Chat" in t for t in built["tabs"]) and any("Settings" in t for t in built["tabs"])
    # the settings page made the listener to show its state: every start opened the microphone with the Mic off,
    # and on Windows the build waited on it past five minutes about one time in forty
    assert not built["microphone"], "building the window opened or probed a microphone"
    assert built["listener_owned"], "a server in the window's process (or one it starts) would open a second listener"


def test_the_self_improve_tab_shows_what_was_learned_and_the_failure_record(tmp_path):
    """The tab read failures from the memory database, where none are kept, cut every line at a fixed length, asked
    the model for an unchecked "action plan", and showed no lesson at all."""
    said = _run("learned", tmp_path)["said"]
    assert said["learned"].startswith("What ELI has learned:\n")
    assert ("get time: Check the clock before GET_TIME (not shown yet; before it 75% of 8; in force)"
            in said["learned"].splitlines())
    assert said["failures"].startswith("2x anomaly (claim): the reply says a file is at {path}, and nothing is there, last ")
