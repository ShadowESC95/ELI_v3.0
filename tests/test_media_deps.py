"""Where ELI finds an outside program: PATH, beside its own Python, and (on Windows) a program's folder
under Program Files, with real files on a real PATH."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from eli.utils import programs


def _program(folder, name):
    """An executable named `name` in `folder`, as this OS runs one."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name + ".cmd" if os.name == "nt" else name)
    path.write_text("@echo off\n" if os.name == "nt" else "#!/bin/sh\necho ok\n")
    path.chmod(0o755)
    return str(path)


@pytest.fixture()
def nothing_found(tmp_path, monkeypatch):
    """A PATH with nothing on it and no ELI install to look in."""
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    for key in ("ELI_INSTALL_ROOT", "ELI_PROJECT_ROOT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "nowhere" / "python"))
    return tmp_path


def test_a_program_beside_elis_python_is_found(nothing_found, monkeypatch):
    found = _program(nothing_found / "bin", "a-player")
    monkeypatch.setattr(sys, "executable", str(nothing_found / "bin" / "python"))
    assert programs.find_program("a-player") == found


def test_a_program_nowhere_is_none(nothing_found):
    assert programs.find_program("a-player") is None


def test_yt_dlp_runs_as_a_module_when_there_is_no_program(nothing_found):
    from eli.integrations.media import media_deps as md
    assert md.yt_dlp_module_available()
    assert md.yt_dlp_argv() == [sys.executable, "-m", "yt_dlp"]


def test_mpv_runs_as_the_program_found(nothing_found, monkeypatch):
    mpv = _program(nothing_found / "tools", "mpv")
    monkeypatch.setenv("PATH", str(nothing_found / "tools"))
    from eli.integrations.media.youtube_playback import build_mpv_youtube_argv
    argv, _ = build_mpv_youtube_argv("test track", ipc_path=str(nothing_found / "s.sock"), headless=True)
    assert argv[0] == mpv


@pytest.mark.skipif(os.name != "nt", reason="Program Files is Windows'")
def test_a_program_off_path_under_program_files_is_found_and_so_is_one_installed_later(nothing_found, monkeypatch):
    root = nothing_found / "Program Files"
    monkeypatch.setenv("ProgramFiles", str(root))
    for key in ("ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(key, raising=False)
    first = _program(root / "Reader", "a-reader")
    assert programs.find_program("a-reader") == first
    later = _program(root / "Player" / "bin", "a-player")
    assert programs.find_program("a-player") == later


def test_missing_youtube_tools_lists_both(nothing_found, monkeypatch):
    monkeypatch.setitem(sys.modules, "yt_dlp", None)
    from eli.integrations.media.media_deps import missing_youtube_tools
    assert set(missing_youtube_tools()) == {"mpv", "yt-dlp"}


@pytest.mark.skipif(os.name != "nt", reason="App Paths is Windows'")
def test_a_program_windows_records_by_name_is_found_off_path(nothing_found):
    found = programs.find_program("powershell")
    assert found and Path(found).name.lower() == "powershell.exe" and Path(found).is_file()


@pytest.mark.skipif(sys.platform != "darwin", reason="app bundles are macOS'")
def test_a_program_inside_an_app_is_found_off_path(nothing_found):
    apps = [a for a in sorted(Path("/Applications").glob("*.app")) if (a / "Contents" / "MacOS" / a.stem).is_file()]
    if not apps:
        pytest.skip("no app here names its program after itself")
    assert programs.find_program(apps[0].stem) == str(apps[0] / "Contents" / "MacOS" / apps[0].stem)
