"""ELI keeps working when the computer's Python changes underneath it.

A virtual environment is tied to the interpreter it was made with. An operating-system
upgrade that replaces that interpreter (Ubuntu 24.04 -> 26.04 swaps Python 3.12 for 3.14)
left ELI's environment starting as the new version and unable to see one package, so every
launch died with "No module named ...". The same happens on Windows and macOS when the
Python an environment was built from is removed.

scripts/eli_env.py is the one place that knows which interpreter a new install should use,
whether an existing environment still works, and how to mend it. It is standard library
only, because it runs exactly when the environment cannot. The installers and every
launcher call it; these tests run on Linux, macOS and Windows.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "scripts" / "eli_env.py"
_spec = importlib.util.spec_from_file_location("eli_env_under_test", HELPER)
eli_env = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eli_env)

HERE = (sys.version_info[0], sys.version_info[1])
POSIX = os.name != "nt"
BASE_PYTHON = os.path.realpath(getattr(sys, "_base_executable", "") or sys.executable)


@pytest.fixture()
def install(tmp_path):
    """A stand-in for an ELI folder with a real environment in it."""
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(tmp_path / ".venv")], check=True)
    return tmp_path


def _packages_dir(root: Path) -> Path:
    return root / ".venv" / "lib" / ("python%d.%d" % HERE)


# ── which Python a new install uses ──────────────────────────────────────────

@pytest.mark.parametrize("on_offer,gaps,chosen", [
    ([(3, 12), (3, 14)], None, (3, 14)),                                 # nothing measured: the newest
    ([(3, 15)], None, (3, 15)),                                          # a version this file has never heard of
    ([(3, 12), (3, 14)], {(3, 12): [], (3, 14): ["numpy"]}, (3, 12)),    # fewer packages to build wins
    ([(3, 12), (3, 13), (3, 14)], {(3, 12): [], (3, 13): [], (3, 14): []}, (3, 14)),   # a tie: the newest
    ([(3, 14)], {(3, 14): ["numpy", "scipy"]}, (3, 14)),                 # the only one there is: use it
    ([(3, 9), (2, 7)], None, None),                                      # too old to run ELI
    ([], None, None),
])
def test_a_new_install_takes_the_python_most_packages_come_ready_made_for_and_never_refuses_a_new_one(
        on_offer, gaps, chosen):
    """With no ceiling declared (requires-python names no "<"): the next test has one."""
    assert eli_env.prefer(on_offer, gaps, ceiling=None) == chosen


@pytest.mark.parametrize("on_offer,gaps,chosen", [
    ([(3, 12), (3, 14)], None, (3, 12)),
    ([(3, 11), (3, 12), (3, 13), (3, 14)], {(3, 11): ["x"], (3, 12): ["x"], (3, 13): ["x"], (3, 14): ["x"]}, (3, 12)),
    ([(3, 12), (3, 14)], {(3, 12): ["numpy"], (3, 14): []}, (3, 12)),    # fewer to build, but ELI does not run on it
    ([(3, 13), (3, 14)], None, None),                                    # only newer ones: none (the installer gets one)
])
def test_a_new_install_never_takes_a_python_newer_than_eli_runs_on(on_offer, gaps, chosen):
    """pyproject.toml says below 3.13 (misaki is published for nothing newer): the installer took
    Python 3.14 on a Mac that also had 3.11 and 3.12, as the newest of a tie, and pip then refused to
    install ELI on it."""
    assert eli_env.prefer(on_offer, gaps, ceiling=(3, 13)) == chosen


def test_the_ceiling_is_the_one_pyproject_declares():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    declared = next(line for line in text.splitlines() if line.startswith("requires-python"))
    assert eli_env.declared_ceiling(str(ROOT)) == eli_env.CEILING
    assert ("<3.13" in declared) == (eli_env.CEILING == (3, 13))
    assert eli_env.supported(eli_env.MINIMUM) and not eli_env.supported((eli_env.MINIMUM[0], eli_env.MINIMUM[1] - 1))
    if eli_env.CEILING:
        assert not eli_env.supported(eli_env.CEILING)
        newest = tuple(int(x) for x in eli_env.newest_supported().split("."))
        assert eli_env.supported(newest) and newest in eli_env.declared_versions(str(ROOT))


def test_a_python_newer_than_eli_runs_on_is_refused_with_the_way_out(tmp_path, monkeypatch):
    monkeypatch.setattr(eli_env, "CEILING", (3, 13))
    monkeypatch.setattr(eli_env, "_version_of", lambda python: (3, 14))
    got = eli_env.create(str(tmp_path), sys.executable)
    assert got["ok"] is False and "newer than ELI runs on" in got["say"]
    assert eli_env.newest_supported() in got["fix"] and "python.org" in got["fix"]
    assert not (tmp_path / ".venv").exists()


def test_the_installers_get_or_ask_for_a_python_eli_runs_on():
    """A Mac with only a newer Python gets the newest ELI runs on from Homebrew; Windows is told."""
    sh = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert 'eli_env.py" newest' in sh and 'brew install "python@$_want"' in sh
    ps1 = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "$EnvHelper newest" in ps1 and "winget install Python.Python.$Top" in ps1


def test_an_unfinished_python_is_taken_only_when_there_is_no_finished_one():
    """With PyPI unreachable nothing is measured and the newest wins: an alpha of the next
    Python, installed beside a finished one, was the newest."""
    preview = {(3, 15)}
    assert eli_env.prefer([(3, 14), (3, 15)], None, preview, ceiling=None) == (3, 14)
    assert eli_env.prefer([(3, 14), (3, 15)], {(3, 14): ["numpy"], (3, 15): []}, preview, ceiling=None) == (3, 14)
    assert eli_env.prefer([(3, 15)], None, preview, ceiling=None) == (3, 15)             # the only one there is
    assert eli_env._is_final(sys.executable) == (sys.version_info.releaselevel == "final")
    assert eli_env._is_final("/no/such/python") is False


def test_the_floor_is_the_one_pyproject_declares():
    assert eli_env.declared_minimum(str(ROOT)) == eli_env.MINIMUM


def test_the_python_picked_on_this_machine_exists_and_is_new_enough(monkeypatch):
    monkeypatch.setattr(eli_env, "wheel_gaps", lambda versions, root=None: None)     # PyPI is not asked from a test
    python = eli_env.pick_python()
    assert python and os.path.isfile(python)
    assert eli_env.supported(eli_env._version_of(python))


def test_an_interpreter_that_does_not_run_has_no_version(tmp_path):
    assert eli_env._version_of(str(tmp_path / "not-a-python")) is None


def _fake_index(monkeypatch, tmp_path, pages):
    """PyPI (and PyTorch's list) as {url piece: answer}; anything else does not answer."""
    asked = []

    def urlopen(url, timeout=None):
        asked.append(url)
        for piece, answer in pages.items():
            if piece in url:
                return io.BytesIO(answer.encode() if isinstance(answer, str) else
                                  json.dumps({"urls": [{"filename": f} for f in answer]}).encode())
        raise OSError("no answer")
    monkeypatch.setattr(eli_env.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "cache"))
    return asked


FOREIGN = "manylinux_2_17_x86_64" if sys.platform.startswith("win") else "win_amd64"
HERE_TAG = next((tag for tag in ("manylinux_2_28_x86_64", "manylinux_2_28_aarch64", "win_amd64", "win_arm64",
                                 "macosx_11_0_universal2") if eli_env._platform_fits(tag)), "any")


@pytest.mark.parametrize("python_tag,abi,version,fits", [
    ("cp312", "cp312", (3, 12), True),
    ("cp312", "cp312", (3, 13), False),
    ("cp39", "abi3", (3, 14), True),             # the stable ABI: built once, runs on every later Python
    ("cp313", "abi3", (3, 12), False),
    ("py3", "none", (3, 15), True),
    ("py2.py3", "none", (3, 12), True),
    ("py2", "none", (3, 12), False),
    ("cp313", "cp313t", (3, 13), False),         # free-threaded builds need a free-threaded Python
])
def test_a_wheel_is_read_for_the_python_it_installs_on(python_tag, abi, version, fits):
    assert eli_env._python_fits(python_tag, abi, version) is fits


def test_a_wheel_built_for_another_system_does_not_count():
    assert eli_env._platform_fits("any") and eli_env._platform_fits(HERE_TAG)
    assert not eli_env._platform_fits(FOREIGN)


def test_which_python_the_locked_packages_come_ready_made_for_is_asked_of_pypi(tmp_path, monkeypatch):
    (tmp_path / "requirements.lock.txt").write_text(
        'only312==1.0\nstable==2.0\npure==3.0\nnowhere==4.0\n'
        'elsewhere==5.0 ; sys_platform == "nosuchsystem"\nlater==6.0 ; python_version >= "3.99"\n'
        'backport==7.0 ; python_version >= "3.13"\n')
    asked = _fake_index(monkeypatch, tmp_path, {
        "/only312/": ["only312-1.0-cp312-cp312-%s.whl" % HERE_TAG],
        "/backport/": ["backport-7.0-cp313-abi3-%s.whl" % HERE_TAG],      # not installed on 3.12 at all
        "/stable/": ["stable-2.0-cp39-abi3-%s.whl" % HERE_TAG],
        "/pure/": ["pure-3.0-py3-none-any.whl"],
        "/nowhere/": ["nowhere-4.0-cp312-cp312-%s.whl" % FOREIGN],     # built here on every Python alike
    })
    gaps = eli_env.wheel_gaps([(3, 12), (3, 14)], str(tmp_path))
    assert gaps == {(3, 12): [], (3, 14): ["only312"]}
    assert not any("elsewhere" in url or "later" in url for url in asked)   # not installed on this machine
    asked.clear()
    assert eli_env.wheel_gaps([(3, 12), (3, 14)], str(tmp_path)) == gaps and not asked   # kept, not asked again


@pytest.mark.parametrize("pip_here", [True, False])
@pytest.mark.parametrize("marker,version,holds", [
    ("", (3, 12), True),
    ('python_version >= "3.13"', (3, 12), False),
    ('python_version >= "3.13"', (3, 14), True),
    ('sys_platform == "%s"' % sys.platform, (3, 12), True),
    ('sys_platform != "%s"' % sys.platform, (3, 12), False),
])
def test_a_locked_package_is_judged_for_the_python_it_would_install_on(monkeypatch, pip_here, marker, version, holds):
    """Judged by the running Python, audioop-lts (3.13 and later) counted against 3.12 and 3.11."""
    if not pip_here:
        monkeypatch.setitem(sys.modules, "pip._vendor.packaging.markers", None)    # a Python without pip
    assert eli_env._marker_holds(marker, version) is holds


def test_without_pypi_the_wheels_a_release_ships_decide_and_with_neither_nothing_is_made_up(tmp_path, monkeypatch):
    (tmp_path / "requirements.lock.txt").write_text("only312==1.0\npure==3.0\n")
    _fake_index(monkeypatch, tmp_path, {})
    assert eli_env.wheel_gaps([(3, 12), (3, 14)], str(tmp_path)) is None
    (tmp_path / "wheelhouse").mkdir()
    (tmp_path / "wheelhouse" / ("only312-1.0-cp312-cp312-%s.whl" % HERE_TAG)).write_bytes(b"")
    assert eli_env.wheel_gaps([(3, 12), (3, 14)], str(tmp_path)) == {(3, 12): [], (3, 14): ["only312"]}


def test_the_pytorch_build_is_chosen_from_what_pytorch_publishes_for_this_python_and_driver(tmp_path, monkeypatch):
    """cu121 and rocm6.2 were fixed in both installers. Neither has a build past Python 3.12, so a
    3.13 or 3.14 install with a GPU got CPU PyTorch, and on Linux the engine was built for CPU too."""
    here = "cp%d%d" % HERE
    page = "".join('<a href="/whl/%s/torch-2.9.0%%2B%s-%s-%s-%s.whl">x</a>\n' % (v, v, py, py, tag) for v, py, tag in [
        ("cu130", here, HERE_TAG), ("cu128", here, HERE_TAG), ("cu126", here, HERE_TAG),
        ("cu124", "cp39", HERE_TAG),                   # no build for this Python
        ("cu118", here, FOREIGN),                      # not for this machine
        ("rocm6.4", here, HERE_TAG), ("rocm7.1", here, HERE_TAG), ("cpu", here, HERE_TAG)])
    _fake_index(monkeypatch, tmp_path, {"/whl/torch/": page})
    index = "https://download.pytorch.org/whl/%s"
    monkeypatch.setattr(eli_env, "_driver_cuda", lambda: (12, 8))
    assert eli_env.torch_indexes("cuda") == [index % "cu128", index % "cu126"]     # cu130 needs a newer driver
    assert eli_env.torch_indexes("rocm") == [index % "rocm7.1", index % "rocm6.4"]
    assert eli_env.torch_indexes("cpu") == [index % "cpu"]
    monkeypatch.setattr(eli_env, "_driver_cuda", lambda: None)
    assert eli_env.torch_indexes("cuda") == []          # a driver that cannot say what it runs gets no CUDA build
    assert eli_env.main(["eli_env.py", "torch-index", "cuda"]) == 7


def test_the_driver_is_read_by_the_frozen_apps_own_reader():
    assert "_driver_cuda_version()" in HELPER.read_text(encoding="utf-8")


# ── whether an environment still works ───────────────────────────────────────

def test_a_fresh_environment_is_fine(install):
    got = eli_env.status(str(install))
    assert got["ok"] is True and got["running"] == HERE


def test_a_folder_with_no_environment_says_so(tmp_path):
    got = eli_env.status(str(tmp_path))
    assert got["ok"] is False and got["why"] == "missing"


@pytest.mark.skipif(not POSIX, reason="the versioned lib/pythonX.Y directory is the POSIX layout")
def test_an_environment_built_for_another_python_is_recognised_and_explained(install, monkeypatch):
    """What an operating-system upgrade leaves behind: the interpreter starts, as a version
    the packages were not installed for."""
    _packages_dir(install).rename(install / ".venv" / "lib" / "python3.99")
    got = eli_env.status(str(install))
    assert got["ok"] is False and got["why"] == "version_changed" and got["built_for"] == (3, 99)
    assert "changed from 3.99 to %d.%d" % HERE in got["say"]
    monkeypatch.setattr(eli_env, "find_python", lambda minor: None)        # no 3.99 anywhere
    mended = eli_env.repair(str(install))
    assert mended["ok"] is False and mended["repaired"] is False
    assert "install.sh" in mended["fix"] and "not touched" in mended["fix"]


@pytest.mark.skipif(not POSIX, reason="on Windows the environment's python.exe is a launcher, not a link")
def test_an_environment_whose_python_has_gone_is_pointed_at_one_of_the_same_version(install, monkeypatch):
    bin_dir = install / ".venv" / "bin"
    for link in bin_dir.iterdir():
        if link.name.startswith("python"):
            link.unlink()
            link.symlink_to(install / "gone" / "python")                   # where the interpreter used to be
    broken = eli_env.status(str(install))
    assert broken["ok"] is False and broken["why"] == "dead_interpreter"
    monkeypatch.setattr(eli_env, "find_python", lambda minor: BASE_PYTHON if minor == HERE else None)
    mended = eli_env.repair(str(install))
    assert mended["ok"] is True and mended["repaired"] is True and "Nothing was reinstalled" in mended["say"]
    assert eli_env.status(str(install))["ok"] is True
    ran = subprocess.run([str(bin_dir / "python"), "-c", "import sys; print(sys.prefix)"], capture_output=True, text=True)
    assert os.path.realpath(ran.stdout.strip()) == os.path.realpath(str(install / ".venv"))


def test_repairing_a_working_environment_changes_nothing(install):
    before = (install / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    got = eli_env.repair(str(install))
    assert got["ok"] is True and got["repaired"] is False
    assert (install / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8") == before


@pytest.mark.skipif(not POSIX, reason="looks an interpreter up by its python3.X name on PATH")
def test_a_python_of_one_version_is_found_by_name(tmp_path, monkeypatch):
    (tmp_path / ("python%d.%d" % HERE)).symlink_to(BASE_PYTHON)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path / "nobody"))
    assert eli_env.find_python(HERE) == str(tmp_path / ("python%d.%d" % HERE))
    assert eli_env.find_python((3, 99)) is None


# ── the command the launchers and installers run ─────────────────────────────

def test_the_command_reports_by_exit_status(install, tmp_path_factory):
    fine = subprocess.run([sys.executable, str(HELPER), "status", str(install)], capture_output=True, text=True)
    assert fine.returncode == 0 and "fine" in fine.stdout
    empty = tmp_path_factory.mktemp("no_install")
    missing = subprocess.run([sys.executable, str(HELPER), "status", str(empty)], capture_output=True, text=True)
    assert missing.returncode == 3
    away = str(tmp_path_factory.mktemp("away"))      # only the running Python in reach: nothing to measure, no cache written
    alone = dict(os.environ, PATH=os.path.dirname(sys.executable), HOME=away, USERPROFILE=away,
                 LOCALAPPDATA=away, XDG_CACHE_HOME=away)
    picked = subprocess.run([sys.executable, str(HELPER), "pick"], capture_output=True, text=True, env=alone)
    assert picked.returncode == 0 and os.path.isfile(picked.stdout.strip())


def test_the_helper_needs_nothing_but_the_standard_library():
    """It is run by whatever Python can be found, with ELI's own packages out of reach. pip may be
    used where the Python has it, inside a try that does without."""
    import ast
    tree = ast.parse(HELPER.read_text(encoding="utf-8"))
    guarded = {id(n) for t in ast.walk(tree) if isinstance(t, ast.Try) for part in t.body for n in ast.walk(part)}
    imported = {(a.name if isinstance(n, ast.Import) else n.module or "").split(".")[0]
                for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) and id(n) not in guarded
                for a in (n.names if isinstance(n, ast.Import) else n.names[:1])}
    assert imported <= set(sys.stdlib_module_names)


@pytest.mark.skipif(not POSIX, reason="the shell launchers")
def test_a_launcher_starts_a_working_environment_and_explains_a_broken_one(install):
    check = 'source "%s/scripts/eli_isolate_env.sh"; eli_env_ready "$1"' % ROOT
    fine = subprocess.run(["bash", "-c", check, "_", str(install)], capture_output=True, text=True)
    assert fine.returncode == 0 and fine.stdout.strip() == ""               # nothing to say when all is well
    _packages_dir(install).rename(install / ".venv" / "lib" / "python3.99")
    broken = subprocess.run(["bash", "-c", check, "_", str(install)], capture_output=True, text=True,
                            env=dict(os.environ, ELI_ENV_HELPER=str(HELPER)))
    said = broken.stdout + broken.stderr
    assert broken.returncode != 0 and "built for 3.99" in said and "install.sh" in said
    assert "Traceback" not in said and "ModuleNotFoundError" not in said


@pytest.mark.skipif(not POSIX, reason="the shell launchers")
def test_eli_sh_starts_eli_with_this_checkouts_environment(tmp_path):
    """./eli.sh, and the eli-v3 command that runs it, stopped at "eli_env_ready: command not
    found" before ELI started: it called the check without loading the script that defines it."""
    import shutil

    (tmp_path / "scripts").mkdir()
    shutil.copy(ROOT / "eli.sh", tmp_path / "eli.sh")
    shutil.copy(ROOT / "scripts" / "eli_isolate_env.sh", tmp_path / "scripts" / "eli_isolate_env.sh")
    venv_bin = tmp_path / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    _fake_tool(venv_bin / "python", 'if [ "$1" = "-c" ]; then exit 0; fi\n'
                                    'echo "ran $*"\n'
                                    'echo "root=$ELI_PROJECT_ROOT path=$PYTHONPATH data=$ELI_DATA_DIR"')
    other = "/another/eli/checkout"
    out = subprocess.run(["bash", str(tmp_path / "eli.sh"), "--help"], capture_output=True, text=True,
                         env=dict(os.environ, PYTHONPATH=other, ELI_PROJECT_ROOT=other,
                                  ELI_DATA_DIR=other + "/artifacts"), timeout=60)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "ran -m eli --help" in out.stdout
    assert "root=%s path=%s data=%s/artifacts" % (tmp_path, tmp_path, tmp_path) in out.stdout, \
        "another checkout's folders or packages reached this one"


@pytest.mark.parametrize("script", ["eli.sh", "scripts/eli_launch.sh", "scripts/eli_serve.sh",
                                    "scripts/eli_startup.sh", "scripts/run_eli_repo_venv.sh"])
def test_every_shell_launcher_checks_the_environment_before_starting(script):
    text = (ROOT / script).read_text(encoding="utf-8")
    assert "eli_env_ready" in text, "%s starts ELI without checking its environment" % script


def test_the_windows_launchers_check_the_environment_before_starting():
    assert "eli_env.py" in (ROOT / "eli.bat").read_text(encoding="utf-8")
    assert "eli_env.py" in (ROOT / "scripts" / "eli_serve.ps1").read_text(encoding="utf-8")


def test_the_installers_choose_their_python_and_rebuild_an_environment_that_no_longer_matches():
    sh = (ROOT / "install.sh").read_text(encoding="utf-8")
    ps = (ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "eli_env.py" in sh and " pick" in sh
    assert "eli_env.py" in ps and "pick" in ps
    assert "eli_env.py\" status" in sh or "eli_env.py status" in sh
    assert "status" in ps


# ── the voice engine is ELI's own, and it has to run ─────────────────────────

def _fake_tool(path: Path, body: str) -> Path:
    path.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
    path.chmod(0o755)
    return path


# ── making the environment ───────────────────────────────────────────────────
# Debian and Ubuntu ship Python without venv; the installer stopped at its first step.

def test_an_environment_is_made_with_pip_in_it(tmp_path):
    got = eli_env.create(str(tmp_path))
    assert got["ok"], got
    assert eli_env.status(str(tmp_path))["ok"]
    assert subprocess.run([eli_env.venv_python(str(tmp_path)), "-m", "pip", "--version"],
                          capture_output=True).returncode == 0


def test_without_venv_support_the_user_is_told_the_command_and_nothing_is_left_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(eli_env, "_can_make_environments", lambda python: False)
    monkeypatch.setattr(eli_env, "_as_root", lambda command, quiet=False: False)        # needs a password
    monkeypatch.setattr(eli_env.shutil, "which", lambda name: "/usr/bin/" + name if name == "apt-get" else None)
    got = eli_env.create(str(tmp_path))
    assert not got["ok"]
    assert "sudo apt-get install -y python%d.%d-venv" % HERE in got["fix"]
    assert "installer again" in got["fix"]
    assert not (tmp_path / ".venv").exists()


def test_venv_support_is_added_when_that_takes_no_password(tmp_path, monkeypatch):
    ran, made = [], []
    monkeypatch.setattr(eli_env, "_can_make_environments", lambda python: bool(ran))
    monkeypatch.setattr(eli_env, "_as_root", lambda command, quiet=False: ran.append(command) or True)
    monkeypatch.setattr(eli_env, "_make", lambda python, target: made.append(target) or True)
    monkeypatch.setattr(eli_env.shutil, "which", lambda name: "/usr/bin/" + name if name == "apt-get" else None)
    assert eli_env.create(str(tmp_path))["ok"]
    assert ran == [["apt-get", "install", "-y", "python%d.%d-venv" % HERE]]
    assert made == [eli_env.venv_dir(str(tmp_path))]


def test_a_system_with_no_package_lists_yet_refreshes_them_once(tmp_path, monkeypatch):
    ran = []

    def as_root(command, quiet=False):
        ran.append(command[1])
        return ran != ["install"]            # the first install fails: nothing is known about the package

    monkeypatch.setattr(eli_env, "_can_make_environments", lambda python: ran[-2:] == ["update", "install"])
    monkeypatch.setattr(eli_env, "_as_root", as_root)
    monkeypatch.setattr(eli_env, "_make", lambda python, target: True)
    monkeypatch.setattr(eli_env.shutil, "which", lambda name: "/usr/bin/" + name if name == "apt-get" else None)
    assert eli_env.create(str(tmp_path))["ok"]
    assert ran == ["install", "update", "install"]


def test_a_system_whose_package_manager_is_unknown_is_still_told_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(eli_env, "_can_make_environments", lambda python: False)
    monkeypatch.setattr(eli_env.shutil, "which", lambda name: None)
    got = eli_env.create(str(tmp_path))
    assert not got["ok"] and "venv" in got["fix"] and "installer again" in got["fix"]


def test_an_environment_that_could_not_be_made_is_not_left_half_made(tmp_path, monkeypatch):
    def half(python, target):
        os.makedirs(os.path.join(target, "bin"))
        return False

    monkeypatch.setattr(eli_env, "_can_make_environments", lambda python: True)
    monkeypatch.setattr(eli_env, "_make", half)
    assert not eli_env.create(str(tmp_path))["ok"]
    assert not (tmp_path / ".venv").exists()


def test_a_python_older_than_eli_runs_on_is_refused_with_the_way_out(tmp_path, monkeypatch):
    monkeypatch.setattr(eli_env, "_version_of", lambda python: (eli_env.MINIMUM[0], eli_env.MINIMUM[1] - 1))
    got = eli_env.create(str(tmp_path), sys.executable)
    assert got["ok"] is False and "older than ELI runs on" in got["say"] and "python.org" in got["fix"]
    assert not (tmp_path / ".venv").exists()


def test_create_reports_by_exit_status(tmp_path):
    made = subprocess.run([sys.executable, str(HELPER), "create", str(tmp_path)], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    assert "Python environment created" in made.stdout


@pytest.mark.parametrize("script", ["install.sh", "scripts/eli_setup.sh", "scripts/safe_install_linux.sh"])
def test_the_installers_make_their_environment_through_the_helper(script):
    text = (ROOT / script).read_text(encoding="utf-8")
    assert 'scripts/eli_env.py" create ' in text
    assert not [line for line in text.splitlines()
                if "-m venv" in line and not line.lstrip().startswith("#")], f"{script} calls venv directly"


# ── filling it, and saying what is in it ─────────────────────────────────────
# pip installs a requirement file all or nothing: one package that would not compile and
# none went in, while the installer's check passed by importing ELI from the source folder.

def test_requirements_are_read_one_to_a_line_without_comments_or_pip_options(tmp_path):
    listing = tmp_path / "requirements.txt"
    listing.write_text(
        "# a heading\n"
        "\n"
        "requests>=2.33\n"
        "llama-cpp-python>=0.3.30  # older ones cannot read some models\n"
        "                          # (a note that runs on)\n"
        "-r another.txt\n"
        "--extra-index-url https://example.invalid/simple\n"
        'audioop-lts>=0.2.1; python_version >= "3.13"\n', encoding="utf-8")
    assert eli_env.requirement_lines(str(listing)) == [
        "requests>=2.33", "llama-cpp-python>=0.3.30", 'audioop-lts>=0.2.1; python_version >= "3.13"']


def test_one_requirement_that_cannot_be_installed_costs_only_itself(tmp_path, monkeypatch):
    listing = tmp_path / "requirements.txt"
    listing.write_text("requests>=2.33\nPyAudio>=0.2\nPySide6>=6.11\n", encoding="utf-8")
    calls = []

    class Done:
        def __init__(self, code):
            self.returncode = code

    def pip(command, **_):
        calls.append(command)
        return Done(1 if command[-1].startswith("PyAudio") else 0)

    monkeypatch.setattr(eli_env.subprocess, "run", pip)
    monkeypatch.setattr(eli_env, "_installed_version", lambda python, requirement: None)
    got = eli_env.install_each(str(tmp_path), str(listing), ["--find-links", "wheels"])
    assert got == {"installed": ["requests>=2.33", "PySide6>=6.11"], "failed": ["PyAudio>=0.2"], "older": {}}
    assert all(c[0] == eli_env.venv_python(str(tmp_path)) and c[1:4] == ["-m", "pip", "install"] for c in calls)
    assert all("--find-links" in c for c in calls)


def test_a_requirement_with_no_build_for_this_python_is_not_called_missing_when_an_older_one_is_there(tmp_path, monkeypatch):
    """On Python 3.10 nothing satisfies onnxruntime>=1.25, but 1.23.2 is installed."""
    listing = tmp_path / "requirements.txt"
    listing.write_text("onnxruntime>=1.25\nPyAudio>=0.2\n", encoding="utf-8")

    class Failed:
        returncode = 1

    monkeypatch.setattr(eli_env.subprocess, "run", lambda command, **_: Failed())
    monkeypatch.setattr(eli_env, "_installed_version",
                        lambda python, requirement: "1.23.2" if requirement.startswith("onnxruntime") else None)
    got = eli_env.install_each(str(tmp_path), str(listing))
    assert got["older"] == {"onnxruntime>=1.25": "1.23.2"}
    assert got["failed"] == ["PyAudio>=0.2"]


def test_the_version_in_the_environment_is_read_by_package_name(install):
    python = eli_env.venv_python(str(install))
    _dist(install, "some-package", [])
    for written in ("some-package>=9", "some-package[extra]>=9", 'some-package >= 9; python_version >= "3.11"', "some-package"):
        assert eli_env._installed_version(python, written) == "1.0", written
    assert eli_env._installed_version(python, "never-installed>=1") is None


# ── the inference engine: ELI's own build, from the pinned source, or nothing ────────────────
# The source installers installed "llama-cpp-python>=0.3.30" from PyPI: upstream's newest release,
# whose bindings the pin corrects and for whose version no GPU pack exists.

PIN = re.findall(r"^llama-cpp-python==(\S+)\s*$",
                 (ROOT / "packaging" / "llama_cpp_constraints.txt").read_text(encoding="utf-8"), re.M)[0]


@pytest.fixture()
def engine_root(install):
    """An ELI folder holding the real packaging/llama_source.py and its pin."""
    (install / "packaging").mkdir()
    for name in ("llama_source.py", "llama_cpp_constraints.txt"):
        (install / "packaging" / name).write_bytes((ROOT / "packaging" / name).read_bytes())
    return install


def _engine_runs(monkeypatch, tmp_path, *, built=0, have=None, after=None):
    """subprocess.run as the helper sees it: llama_source.py really runs for --pin; the prepare step
    makes the folder it would print; pip only answers `built`. Returns the commands, and the work
    folder the helper was given."""
    real = subprocess.run
    calls, work = [], tmp_path / "work"
    monkeypatch.setattr(eli_env.tempfile, "mkdtemp", lambda prefix="": (work.mkdir(), str(work))[1])
    state = {"have": have}

    def run(command, **kwargs):
        calls.append((list(command), kwargs))
        if command[1:3] == ["-m", "pip"]:
            state["have"] = PIN if built == 0 else state["have"]
            return subprocess.CompletedProcess(command, built)
        if len(command) == 3 and command[1].endswith("llama_source.py") and command[2] != "--pin":
            prepared = Path(command[2]) / "llama-cpp-python"
            prepared.mkdir()
            return subprocess.CompletedProcess(command, 0, stdout=str(prepared) + "\n", stderr="")
        return real(command, **kwargs)

    monkeypatch.setattr(eli_env.subprocess, "run", run)
    monkeypatch.setattr(eli_env, "_installed_version", lambda python, requirement: state["have"])
    return calls, work


def test_the_engine_is_the_pinned_source_built_with_the_callers_settings(engine_root, tmp_path, monkeypatch):
    monkeypatch.setenv("CMAKE_ARGS", "-DGGML_VULKAN=on")
    calls, work = _engine_runs(monkeypatch, tmp_path)
    got = eli_env.install_llama(str(engine_root), ["--no-cache-dir", "--quiet"])
    assert got["ok"] and got["pin"] == PIN, got
    pip = [c for c, _ in calls if c[1:3] == ["-m", "pip"]]
    assert pip == [[eli_env.venv_python(str(engine_root)), "-m", "pip", "install", "--disable-pip-version-check",
                    "--no-cache-dir", "--quiet", str(work / "llama-cpp-python")]]
    assert not any("llama-cpp-python" in part and part != str(work / "llama-cpp-python") for part in pip[0]), \
        "a requirement by name lets pip take PyPI's release"
    assert all("env" not in kw for _, kw in calls), "CMAKE_ARGS reaches the build from the environment"
    assert "-DGGML_VULKAN=on" in got["say"]
    assert not work.exists(), "the prepared source is removed once it is built"


def test_the_engine_at_the_pin_is_not_built_again_unless_asked(engine_root, tmp_path, monkeypatch):
    calls, _work = _engine_runs(monkeypatch, tmp_path, have=PIN)
    assert eli_env.install_llama(str(engine_root))["ok"]
    assert not [c for c, _ in calls if c[1:3] == ["-m", "pip"]]
    (tmp_path / "again").mkdir()
    calls, _work = _engine_runs(monkeypatch, tmp_path / "again", have=PIN)
    assert eli_env.install_llama(str(engine_root), ["--force-reinstall"])["ok"]
    assert [c for c, _ in calls if c[1:3] == ["-m", "pip"]], "a rebuild asked for is a rebuild"
    # another version left in the environment is replaced, not taken as the engine
    (tmp_path / "older").mkdir()
    calls, _work = _engine_runs(monkeypatch, tmp_path / "older", have="0.3.38")
    assert eli_env.install_llama(str(engine_root))["ok"]
    assert [c for c, _ in calls if c[1:3] == ["-m", "pip"]]


def test_without_a_connection_nothing_is_installed_and_the_answer_says_what_to_run(engine_root, tmp_path, monkeypatch):
    """The real packaging/llama_source.py, with github.com out of reach (a proxy on a closed port)."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = "http://127.0.0.1:%d" % s.getsockname()[1]
    for name in ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY"):
        monkeypatch.setenv(name, closed)
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(name, "")
    real, ran = subprocess.run, []
    monkeypatch.setattr(eli_env.subprocess, "run", lambda command, **kw: (ran.append(list(command)), real(command, **kw))[1])
    work = tmp_path / "work"
    monkeypatch.setattr(eli_env.tempfile, "mkdtemp", lambda prefix="": (work.mkdir(), str(work))[1])
    got = eli_env.install_llama(str(engine_root))
    assert not got["ok"] and got["code"] == eli_env.LLAMA_UNPREPARED == 9
    assert "could not be prepared" in got["say"] and "URLError" in got["say"], got["say"]
    assert "no other llama-cpp-python is installed" in got["fix"] and 'eli_env.py" llama "' in got["fix"]
    assert not [c for c in ran if c[1:3] == ["-m", "pip"]], "pip was never asked for anything"
    assert not work.exists()


def test_a_source_that_does_not_check_out_installs_nothing(install, tmp_path, monkeypatch):
    (install / "packaging").mkdir()
    (install / "packaging" / "llama_source.py").write_text(
        "import sys\n"
        "if sys.argv[1:] == ['--pin']:\n    print('%s')\n"
        "else:\n    raise SystemExit('https://example.invalid/a.tar.gz: sha256 is 00, expected ff')\n" % PIN,
        encoding="utf-8")
    real, ran = subprocess.run, []
    monkeypatch.setattr(eli_env.subprocess, "run", lambda command, **kw: (ran.append(list(command)), real(command, **kw))[1])
    got = eli_env.install_llama(str(install))
    assert got["code"] == 9 and "sha256 is 00, expected ff" in got["say"]
    assert not [c for c in ran if c[1:3] == ["-m", "pip"]]


def test_an_engine_that_does_not_build_is_said_with_its_own_exit_status(engine_root, tmp_path, monkeypatch, capsys):
    _engine_runs(monkeypatch, tmp_path, built=1, have="0.3.36.1")
    assert eli_env.main(["eli_env.py", "llama", str(engine_root), "--quiet"]) == eli_env.LLAMA_NOT_BUILT == 10
    said = capsys.readouterr().out
    assert "did not build here" in said and "0.3.36.1 is still installed" in said and "C++ compiler" in said


def test_a_folder_without_the_source_or_an_environment_installs_nothing(install, tmp_path):
    got = eli_env.install_llama(str(install))
    assert got["code"] == 9 and "llama_source.py is missing" in got["say"]
    bare = tmp_path / "bare"
    (bare / "packaging").mkdir(parents=True)
    (bare / "packaging" / "llama_source.py").write_text("raise SystemExit('never run')\n", encoding="utf-8")
    got = eli_env.install_llama(str(bare))
    assert got["code"] == 10 and "has no Python" in got["say"] and " create " in got["fix"]


def test_the_extras_of_full_are_read_from_pyproject():
    import tomllib
    full = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]["full"]
    extras = full[0].split("[", 1)[1].rstrip("]").split(",")
    assert "llm" in extras and eli_env.full_extras(str(ROOT)) == extras
    assert eli_env.full_extras(str(ROOT), ["llm"]) == [e for e in extras if e != "llm"]


@pytest.mark.parametrize("name", ["requirements-full.txt", "requirements-macos.txt", "requirements-windows.txt"])
def test_the_ranged_requirements_name_no_python_older_than_eli_runs_on(name):
    """onnxruntime>=1.25 and networkx>=3.6 had no Python 3.10 build, so each had a second line for
    3.10; ELI runs on 3.11 and newer now (Pillow 13), and a line only an older Python reads is dead."""
    import re
    for line in eli_env.requirement_lines(str(ROOT / name)):
        for major, minor in re.findall(r"""python_version\s*<\s*['"](\d+)\.(\d+)['"]""", line):
            assert (int(major), int(minor)) > eli_env.MINIMUM, f"{name}: {line!r} applies only below {eli_env.MINIMUM}"


@pytest.mark.parametrize("system,declared", [("linux", "requirements-full.txt"), ("win32", "requirements-windows.txt")])
def test_the_lock_installs_what_the_declared_requirements_do_on_every_python(system, declared):
    """The lock is frozen from one environment, so what only another Python or system needs was not in
    it: audioop-lts (3.13 and later), comtypes and pycaw (Windows), and four packages the environment
    it was frozen from never had. Whenever ELI's own package set did not install as a whole, they were
    missing. macOS installs from requirements-macos.txt, never the lock."""
    Requirement = pytest.importorskip("packaging.requirements").Requirement

    def table(name):
        out = {}
        for line in eli_env.requirement_lines(str(ROOT / name)):
            req = Requirement(line)
            out.setdefault(eli_env._normal(req.name), []).append(req.marker)
        return out
    lock, wanted = table("requirements.lock.txt"), table(declared)
    own_step = {"torch", "llama-cpp-python"}                  # the installers fetch these by their own steps
    wrong = []
    for minor in range(eli_env.MINIMUM[1], HERE[1] + 4):
        env = {"sys_platform": system, "platform_system": {"linux": "Linux", "win32": "Windows"}[system],
               "os_name": "nt" if system == "win32" else "posix",
               "python_version": "3.%d" % minor, "python_full_version": "3.%d.0" % minor}

        def on(markers):
            return any(m is None or m.evaluate(env) for m in markers)
        wrong += ["3.%d %s: %s" % (minor, name, "declared, not locked" if on(marks) else "locked, not declared")
                  for name, marks in wanted.items() if name not in own_step and on(marks) != on(lock.get(name, []))]
    assert not wrong, "requirements.lock.txt and %s disagree on %s:\n  %s" % (declared, system, "\n  ".join(wrong))


def _dist(root: Path, name: str, requires: list) -> None:
    """Put a package's installed-metadata folder into the environment, as pip would."""
    found = subprocess.run([eli_env.venv_python(str(root)), "-c",
                            "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                           capture_output=True, text=True, check=True).stdout.strip()
    info = Path(found) / f"{name.replace('-', '_').replace('.', '_')}-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: %s\nVersion: 1.0\n%s" % (name, "".join("Requires-Dist: %s\n" % r for r in requires)),
        encoding="utf-8")


@pytest.fixture()
def project(install):
    (install / "pyproject.toml").write_text('[build-system]\nname = "not-this"\n\n[project]\nname = "eli-test.0"\n',
                                            encoding="utf-8")
    return install


def test_the_project_name_is_read_from_its_own_table(project):
    assert eli_env.project_name(str(project)) == "eli-test.0"


def test_a_folder_holding_the_source_is_not_an_installation(project):
    (project / "eli").mkdir()
    (project / "eli" / "__init__.py").write_text("", encoding="utf-8")     # importable from here, installed nowhere
    got = eli_env.verify(str(project))
    assert not got["ok"] and "is not installed" in got["say"]


def test_a_package_eli_cannot_run_without_is_named_when_it_is_missing(project):
    _dist(project, "eli-test.0", ["surely-not-installed-anywhere>=1", 'only-for-a-feature>=1; extra == "full"'])
    got = eli_env.verify(str(project))
    assert not got["ok"]
    assert got["missing"] == ["surely-not-installed-anywhere"]          # the optional one is not an error


def test_an_environment_with_eli_and_what_it_needs_passes(project):
    _dist(project, "eli-test.0", ["the-one-it-needs>=1", 'only-for-a-feature>=1; extra == "full"'])
    _dist(project, "the-one-it-needs", [])
    assert eli_env.verify(str(project))["ok"]


def test_packages_built_for_one_another_at_other_versions_are_named(project):
    """Every fresh install had this: the newest Qt was installed with its add-on packages, then
    the locked Qt replaced it and the add-ons stayed, built for a Qt no longer there."""
    _dist(project, "eli-test.0", [])
    _dist(project, "toolkit", [])                                        # 1.0 is installed
    _dist(project, "toolkit-addon", ["toolkit==2.0"])                    # left behind by a 2.0
    _dist(project, "toolkit-other", ["toolkit (==1.0.0)", 'toolkit==9; sys_platform == "no-such-system"'])
    got = eli_env.verify(str(project))
    assert got["ok"], "ELI runs; this is said, not fatal"
    assert got["mismatched"] == ["toolkit-addon 1.0 is built for toolkit 2.0; 1.0 is installed"]
    assert "toolkit-addon" in got["say"] and ".venv" in got["say"]
    assert eli_env.main(["eli_env.py", "verify", str(project)]) == 0
    assert eli_env.main(["eli_env.py", "verify", str(project), "--strict"]) == 8


def test_verify_reports_by_exit_status(project):
    assert subprocess.run([sys.executable, str(HELPER), "verify", str(project)], capture_output=True).returncode == 7
    _dist(project, "eli-test.0", [])
    assert subprocess.run([sys.executable, str(HELPER), "verify", str(project)], capture_output=True).returncode == 0


def test_the_installer_installs_what_it_builds_with_first_and_ends_on_what_it_found():
    text = (ROOT / "install.sh").read_text(encoding="utf-8")
    body = text[text.index("\nattempt_build_prereqs\n"):]                  # from the call on
    assert body.index("attempt_build_prereqs") < body.index('eli_env.py" create ')
    assert body.index('eli_env.py" create ') < body.index('_ELI_TARGET=".[full]"') < body.index('install -e "$_ELI_TARGET"')
    assert 'install -e . --no-deps' in body                               # ELI itself, whatever else fails
    assert 'eli_env.py" install-each "$SCRIPT_DIR" "$RANGES"' in body      # then one at a time, by range
    assert 'eli_env.py" verify "$SCRIPT_DIR"' in body
    assert '"$PYTHON_VENV" -c "import eli"' not in text                    # the check the folder could satisfy
    assert text.rstrip().endswith('[ "$VERIFY_OK" -eq 1 ] || exit 1')
    # the summary does not report an inference engine that failed to build, or one that is not the pin
    summary = text[text.index('section "Summary"'):]
    assert summary.index('_llama_installed_version') < summary.index('= "$_LLAMA_PIN" ]') < summary.index('ok "Build ') \
        < summary.index("not ELI's own build") < summary.index('llama-cpp NOT installed')


@pytest.mark.skipif(not POSIX or not __import__("shutil").which("bash"), reason="runs the installer's own shell function")
@pytest.mark.parametrize("root,can_add", [(False, False), (True, True)])
def test_a_system_without_what_the_install_builds_with(tmp_path, root, can_add):
    """An ordinary user gets the one command and the install stops; root gets them added."""
    text = (ROOT / "install.sh").read_text(encoding="utf-8")
    start = text.index("attempt_build_prereqs() {")
    function = text[start:text.index("\n}\n", start) + 3]
    tools = tmp_path / "tools"
    tools.mkdir()

    def tool(name, body):
        path = tools / name
        path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
        path.chmod(0o755)

    added = tmp_path / "added"
    # no venv and no headers until the system packages are there
    tool("python-here", f'case "$2" in *version_info*) echo 3.10 ;; *) [ -e "{added}" ] ;; esac\n')
    tool("apt-get", f'echo "apt-get $*" >> "{tmp_path}/ran"; [ "$1" = install ] && touch "{added}"; exit 0\n')
    tool("sudo", "exit 1\n")                                  # would ask for a password
    tool("id", "echo %d\n" % (0 if root else 1000))
    script = (f'set -euo pipefail\nOS=Linux\nPYTHON="{tools}/python-here"\n'
              'info(){ echo "[..] $*"; }; ok(){ echo "[OK] $*"; }; warn(){ echo "[WARN] $*"; }\n'
              + function + '\nattempt_build_prereqs\necho CARRIED-ON\n')
    got = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                         env=dict(os.environ, PATH=f"{tools}{os.pathsep}{os.environ['PATH']}"))
    if can_add:
        assert got.returncode == 0 and "CARRIED-ON" in got.stdout, got.stdout + got.stderr
        ran = (tmp_path / "ran").read_text()
        assert "python3.10-venv" in ran and "python3.10-dev" in ran and "libgl1" in ran and "libegl1" in ran
    else:
        assert got.returncode == 1 and "CARRIED-ON" not in got.stdout
        assert "sudo apt-get install -y" in got.stdout and "python3.10-venv" in got.stdout and "python3.10-dev" in got.stdout
        assert "libgl1" in got.stdout
        assert not (tmp_path / "ran").exists()


# ── system libraries ELI cannot carry ────────────────────────────────────────
# On a system without libGL the window failed with "Please install PySide6". The graphics
# libraries belong to the GPU driver, so they are named and installed, not bundled.

def _only(monkeypatch, pc, *tools):
    """A system that has just these package tools."""
    monkeypatch.setattr(pc.shutil, "which", lambda name: "/usr/bin/" + name if name in tools else None)


@pytest.mark.parametrize("tool,asks_for", [
    ("apt-get", "sudo apt-get install -y libgl1"),                 # Debian names the package after the library
    ("dnf", "sudo dnf install -y 'libGL.so.1()(64bit)'"),          # rpm installs by library name
    ("zypper", "sudo zypper install 'libGL.so.1()(64bit)'"),
    ("apk", "sudo apk add so:libGL.so.1"),                         # so does Alpine
    ("pacman", "sudo pacman -S --needed libglvnd"),                # Arch does not: listed
])
def test_a_missing_system_library_is_named_with_the_command_that_installs_it(monkeypatch, tool, asks_for):
    from eli.utils import platform_compat as pc
    _only(monkeypatch, pc, tool)
    said = pc.missing_library_hint(ImportError("libGL.so.1: cannot open shared object file: No such file or directory"))
    assert "libGL.so.1" in said and said.endswith(asks_for)


@pytest.mark.parametrize("library,package", [
    ("libGL.so.1", "libgl1"), ("libEGL.so.1", "libegl1"), ("libfontconfig.so.1", "libfontconfig1"),
    ("libdbus-1.so.3", "libdbus-1-3"), ("libxkbcommon-x11.so.0", "libxkbcommon-x11-0"),
    ("libxcb-render-util.so.0", "libxcb-render-util0"), ("libX11-xcb.so.1", "libx11-xcb1"),
    ("libgssapi_krb5.so.2", "libgssapi-krb5-2"), ("libportaudio.so.2", "libportaudio2"),
    ("libglib-2.0.so.0", "libglib2.0-0"), ("libgthread-2.0.so.0", "libglib2.0-0"), ("libharfbuzz.so.0", "libharfbuzz0b"),
])
def test_debian_names_a_package_after_its_library(monkeypatch, library, package):
    from eli.utils import platform_compat as pc
    _only(monkeypatch, pc, "apt-get")
    assert pc._debian_package(library) == package


def test_a_package_apt_has_never_heard_of_is_not_suggested(monkeypatch):
    from eli.utils import platform_compat as pc
    _only(monkeypatch, pc, "apt-get", "apt-cache")

    class Known:
        def __init__(self, yes):
            self.returncode = 0 if yes else 100

    monkeypatch.setattr(pc.subprocess, "run", lambda command, **_: Known(command[-1] == "libgl1"))
    command, unknown = pc.install_command(["libGL.so.1", "libsomething-odd.so.12"])
    assert command == "sudo apt-get install -y libgl1" and unknown == ["libsomething-odd.so.12"]
    said = pc.explain_missing_libraries(["libGL.so.1", "libsomething-odd.so.12"])
    assert "For libsomething-odd.so.12, install the package that provides it" in said


def test_several_missing_libraries_come_as_one_command(monkeypatch):
    from eli.utils import platform_compat as pc
    _only(monkeypatch, pc, "apt-get")
    said = pc.explain_missing_libraries(["libGL.so.1", "libfontconfig.so.1", "libgthread-2.0.so.0", "libglib-2.0.so.0"])
    assert said.endswith("sudo apt-get install -y libgl1 libfontconfig1 libglib2.0-0")       # one package, once
    assert "system libraries" in said and "Install them" in said


def test_a_system_with_no_known_package_tool_is_still_told_which_library(monkeypatch):
    from eli.utils import platform_compat as pc
    _only(monkeypatch, pc)
    said = pc.missing_library_hint(OSError("libGL.so.1: cannot open shared object file"))
    assert "libGL.so.1" in said and "package that provides it" in said and "sudo" not in said


@pytest.mark.parametrize("error", ["No module named 'PySide6'", "DLL load failed while importing QtCore", ""])
def test_an_error_that_is_not_a_missing_library_gets_no_hint(error):
    from eli.utils.platform_compat import missing_library_hint
    assert missing_library_hint(ImportError(error)) is None


def test_every_library_qt_lacks_is_found_at_once(monkeypatch, tmp_path):
    """An import stops at the first missing library: libGL, then libfontconfig, then the next."""
    from eli.utils import platform_compat as pc
    qt = tmp_path / "PySide6" / "Qt" / "lib"
    qt.mkdir(parents=True)
    for name in ("libQt6Core.so.6", "libQt6Gui.so.6"):
        (qt / name).write_text("")
    monkeypatch.setattr(pc, "LINUX", True)
    monkeypatch.setattr(pc.shutil, "which", lambda name: "/usr/bin/" + name)

    class Spec:
        submodule_search_locations = [str(tmp_path / "PySide6")]

    import importlib.util
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: Spec())
    listing = {"libQt6Core.so.6": "\tlibglib-2.0.so.0 => not found\n\tlibc.so.6 => /lib/libc.so.6 (0x1)\n",
               "libQt6Gui.so.6": "\tlibGL.so.1 => not found\n\tlibfontconfig.so.1 => not found\n"
                                 "\tlibglib-2.0.so.0 => not found\n\tlibQt6Core.so.6 => not found\n"}

    class Out:
        def __init__(self, text):
            self.stdout = text

    monkeypatch.setattr(pc.subprocess, "run", lambda command, **_: Out(listing[Path(command[-1]).name]))
    assert pc.missing_qt_libraries() == ["libglib-2.0.so.0", "libGL.so.1", "libfontconfig.so.1"]


_BROKEN_QT = """
import importlib.abc, sys
class Broken(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        top = name.split(".")[0]
        if top == "PySide6":
            raise %s
        if top in ("PyQt6", "PyQt5"):
            raise ModuleNotFoundError("No module named " + repr(top), name=top)
sys.meta_path.insert(0, Broken())
import %s
"""
# the window the launcher opens
_GUI_MODULES = ("eli.gui.main_window",)


@pytest.mark.parametrize("module", _GUI_MODULES)
@pytest.mark.parametrize("failure,says,never", [
    ('ImportError("libGL.so.1: cannot open shared object file: No such file or directory")', "libGL.so.1", "not installed"),
    ('ModuleNotFoundError("No module named \'PySide6\'", name="PySide6")', "is not installed", "libGL"),
    ('ImportError("something else went wrong inside Qt")', "installed but did not load: something else went wrong", "not installed."),
])
def test_the_window_says_why_its_toolkit_did_not_load(failure, says, never, module):
    got = subprocess.run([sys.executable, "-c", _BROKEN_QT % (failure, module)], capture_output=True, text=True, cwd=str(ROOT),
                         env=dict(os.environ, ELI_OFFLINE="1", QT_QPA_PLATFORM="offscreen"))
    assert got.returncode == 1
    last = [line for line in got.stdout.splitlines() if line.strip()][-1]
    assert "window cannot start" in last and says in last and never not in last
    assert "Please install PySide6" not in got.stdout


@pytest.mark.parametrize("module", _GUI_MODULES)
def test_the_reason_reaches_a_console_that_cannot_print_the_symbol(module):
    """On Windows (cp1252) the cross symbol raised UnicodeEncodeError and the reason was lost."""
    failure = 'ModuleNotFoundError("No module named \'PySide6\'", name="PySide6")'
    got = subprocess.run([sys.executable, "-c", _BROKEN_QT % (failure, module)], capture_output=True, cwd=str(ROOT),
                         env=dict(os.environ, ELI_OFFLINE="1", QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="cp1252"))
    assert got.returncode == 1
    assert b"window cannot start" in got.stdout and b"is not installed" in got.stdout
    assert b"UnicodeEncodeError" not in got.stderr


def test_the_debian_package_depends_on_what_the_install_builds_with_and_the_window_loads():
    text = (ROOT / "packaging" / "debian" / "build-deb.sh").read_text(encoding="utf-8")
    depends = [line for line in text.splitlines() if line.startswith("Depends:")][0]
    for package in ("python3-venv", "python3-dev", "build-essential", "portaudio19-dev", "libgl1", "libegl1", "libxcb-cursor0"):
        assert package in depends, package


# ── a Python fetched when the system has none ELI runs on ────────────────────

def _python_archive(tmp_path, members, links=()):
    """A python-build-standalone-shaped archive (everything under python/) and its SHA-256.
    `links`: (name, target, "sym" | "hard"), recorded as tar records them."""
    import hashlib
    import io
    import tarfile
    archive = tmp_path / "cpython.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for name, text, mode in members:
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            tar.addfile(info, io.BytesIO(data))
        for name, target, kind in links:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = (tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE), target
            tar.addfile(info)
    return archive.as_uri(), hashlib.sha256(archive.read_bytes()).hexdigest()


# a stand-in interpreter: answers the version question as a Python 3.12 would
_FAKE_PYTHON = ("python/bin/python3", "#!/bin/sh\necho 3 12\n", 0o755)


@pytest.mark.skipif(os.name == "nt", reason="the stand-in interpreter is a shell script")
def test_a_python_is_fetched_checked_kept_per_user_and_found_again(tmp_path, monkeypatch):
    """Ubuntu 22.04 has only 3.10 and Ubuntu 26.04 only 3.14: the .deb's setup ran the system
    Python and pip refused to install ELI. The installer now fetches one, kept per user."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    # the real archives hold both kinds of link: python3 -> python3.12, and hard links in terminfo
    # (Ubuntu 22.04's Python refused those with tarfile's own filter)
    url, digest = _python_archive(
        tmp_path, [_FAKE_PYTHON, ("python/lib/os.py", "", 0o644), ("python/share/terminfo/a/adm1178", "x", 0o644)],
        links=[("python/bin/python3.12", "python3", "sym"),
               ("python/share/terminfo/1/1178", "python/share/terminfo/a/adm1178", "hard")])
    got = eli_env.fetch_python(url=url, sha256=digest)
    assert got["ok"], got
    kept = Path(eli_env.standalone_home())
    assert Path(str(got["python"])).is_relative_to(kept) and eli_env._version_of(str(got["python"])) == (3, 12)
    assert [p.name for p in kept.iterdir()] == ["cpython-%s" % eli_env.STANDALONE_VERSION]    # no download left
    assert str(got["python"]) in eli_env._candidates((3, 12))                # pick and repair find it
    again = eli_env.fetch_python(url="file:///nowhere/at/all.tar.gz", sha256="0" * 64)
    assert again["ok"] and "already here" in str(again["say"])               # never fetched twice


def test_a_download_that_is_not_the_pinned_file_is_refused_and_nothing_is_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    url, _digest = _python_archive(tmp_path, [_FAKE_PYTHON])
    got = eli_env.fetch_python(url=url, sha256="0" * 64)
    assert not got["ok"] and "SHA-256 differs" in str(got["say"])
    assert not any(Path(eli_env.standalone_home()).iterdir())


def test_an_archive_reaching_outside_its_folder_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    url, digest = _python_archive(tmp_path, [_FAKE_PYTHON, ("python/../../escaped", "x", 0o644)])
    got = eli_env.fetch_python(url=url, sha256=digest)
    assert not got["ok"] and "outside its own folder" in str(got["say"])
    assert not (tmp_path / "escaped").exists() and not any(Path(eli_env.standalone_home()).iterdir())


@pytest.mark.parametrize("link", [("python/bin/evil", "../../../outside", "sym"),
                                  ("python/bin/evil", "/etc/passwd", "sym"),
                                  ("python/share/evil", "../outside", "hard"),
                                  ("python/share/evil", "/etc/passwd", "hard")])
def test_a_link_reaching_outside_the_archive_is_refused(tmp_path, monkeypatch, link):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    url, digest = _python_archive(tmp_path, [_FAKE_PYTHON], links=[link])
    got = eli_env.fetch_python(url=url, sha256=digest)
    assert not got["ok"] and "outside its own folder" in str(got["say"])
    assert not any(Path(eli_env.standalone_home()).iterdir())


def test_the_pinned_pythons_cover_every_desktop_eli_ships_for():
    import re
    assert set(eli_env._STANDALONE_SHA256) == {
        f"{arch}-{system}" for arch in ("x86_64", "aarch64")
        for system in ("unknown-linux-gnu", "apple-darwin", "pc-windows-msvc")}
    assert all(re.fullmatch(r"[0-9a-f]{64}", digest) for digest in eli_env._STANDALONE_SHA256.values())
    version = tuple(int(x) for x in eli_env.STANDALONE_VERSION.split(".")[:2])
    assert eli_env.supported(version) and eli_env.STANDALONE_VERSION.startswith(eli_env.newest_supported())
    if platform.machine().lower() in ("x86_64", "amd64", "aarch64", "arm64") and sys.platform in ("linux", "darwin", "win32"):
        assert eli_env.standalone_triple() in eli_env._STANDALONE_SHA256


def test_both_installers_fetch_a_python_when_none_installed_will_do():
    sh = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert sh.index('eli_env.py" pick') < sh.index('eli_env.py" fetch') < sh.index('PYTHON="${PYTHON:-python3}"')
    assert "$EnvHelper fetch" in (ROOT / "install.ps1").read_text(encoding="utf-8")
    # the pip package carries what the installers run
    assert "recursive-include scripts *.py *.sh *.ps1" in (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
