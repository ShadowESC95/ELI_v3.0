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
PANEL_MODULES = sorted(f"eli.gui.panels.{p.stem}" for p in (ROOT / "eli" / "gui" / "panels").glob("*.py")
                       if not p.stem.startswith("_"))


def _run(what: str, tmp_path, timeout: int = 300, module: str = WINDOW_MODULE) -> dict:
    from tests._state_env import state_env
    env = dict(os.environ)
    for key in ("HOME", "USERPROFILE", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        env[key] = str(tmp_path / "home")
    env.update(state_env(tmp_path / "state"))
    pathlib.Path(env["ELI_DB_DIR"]).mkdir(parents=True, exist_ok=True)
    env.update(ELI_OFFLINE="1", ELI_FORCE_CPU="1", QT_QPA_PLATFORM="offscreen",
               ELI_GUI_CHECK_SECONDS=str(timeout))
    try:
        proc = subprocess.run([sys.executable, "-m", "tests._gui_runtime_checks", what, module],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout * 2)
    except subprocess.TimeoutExpired as exc:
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
    assert not built["microphone"], "building the window opened or probed a microphone"
    from eli.gui.main_window._common import APP_VERSION
    looks = built["looks"]
    assert looks["title"] == f"ELI {APP_VERSION}" and looks["mark"], "the product's name once, and its own picture"
    assert looks["status"] == ["CHAT", "grounding 0.00  |  CHAT", "right 71% (14 settled)  |  grounding 0.42  |  CHAT"], \
        "a figure with nothing behind it is not shown"
    long = built["long"]
    assert 2 <= len(long["shown"]) <= long["fits"] and (long["shown"][0], long["shown"][-1]) == ("row 0  <done> & *kept*", "row 599  <done> & *kept*")
    assert long["line"] == [f"… show the other {600 - len(long['shown'])} lines …"], "one line stands for what does not fit"
    assert long["after"] and long["rest"] and not long["line_left"] and not long["marks"], "a click brings the rest, as it was printed"
    assert built["listener_owned"], "a server in the window's process (or one it starts) would open a second listener"


def test_a_users_own_reply_length_and_mode_numbers_outlive_a_load(tmp_path):
    seen = _run("own_numbers", tmp_path)["seen"]
    assert seen == {"elis": [0, 10000, 0.3], "users": [900, 900, 0.85], "elis_again": [0, 20000, 0.3]}


def test_the_self_improve_tab_shows_what_was_learned_and_the_failure_record(tmp_path):
    """The tab read failures from the memory database, where none are kept, cut every line at a fixed length, asked
    the model for an unchecked "action plan", and showed no lesson at all."""
    said = _run("learned", tmp_path)["said"]
    assert said["learned"].startswith("Learned so far:\n")
    assert ("get time: Check the clock before GET_TIME (not shown yet; before it 75% of 8; in force)"
            in said["learned"].splitlines())
    assert said["failures"].startswith("2x anomaly (claim): the reply says a file is at {path}, and nothing is there, last ")
