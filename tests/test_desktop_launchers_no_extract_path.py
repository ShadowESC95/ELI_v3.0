"""Desktop launchers must never bake versioned extract paths into .desktop files."""
from __future__ import annotations

from pathlib import Path

import eli.runtime.desktop_launchers as dl


def test_linux_desktop_has_no_path_or_extract_folder(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setattr(dl, "product_line", lambda: "v2")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))

    root = tmp_path / "ELI_v2-2.4.29-linux-portable"
    (root / "eli" / "cognition").mkdir(parents=True)
    (root / "eli" / "gui").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "eli-v2.0"\nversion = "2.4.34"\n', encoding="utf-8"
    )
    for name in ("eli_launch.sh", "eli_serve.sh", "eli_setup.sh", "eli_term.sh", "eli_uninstall.sh"):
        p = root / "scripts" / name
        p.write_text("#!/bin/bash\n", encoding="utf-8")
        p.chmod(0o755)

    monkeypatch.setattr(dl, "sys", type("S", (), {"platform": "linux", "frozen": False})())
    # Force linux branch even if host is linux (it is)
    written = dl.install_desktop_launchers(root, force=True)
    assert written

    apps = home / ".local" / "share" / "applications"
    desk = (apps / "eli-v2.desktop").read_text(encoding="utf-8")
    assert "Path=" not in desk
    assert "linux-portable" not in desk
    assert "2.4.29" not in desk
    assert "eli-v2-run" in desk
    assert 'Exec="' in desk and " gui" in desk

    pointer = (home / ".local" / "share" / "ELI_v2" / "runtime" / "install_root").read_text(
        encoding="utf-8"
    ).strip()
    assert pointer == str(root.resolve())

    guard = home / ".local" / "bin" / "eli-v2-run"
    assert guard.is_file()
    gtxt = guard.read_text(encoding="utf-8")
    assert "install_root" in gtxt
    assert "linux-portable" not in gtxt

    # Desktop mirror must exist and also be Path=-free
    desk_copy = home / "Desktop" / "eli-v2.desktop"
    # Desktop may not exist in this fixture — create and reinstall
    (home / "Desktop").mkdir(exist_ok=True)
    dl.install_desktop_launchers(root, force=True)
    assert desk_copy.is_file()
    assert "Path=" not in desk_copy.read_text(encoding="utf-8")


def test_stale_path_line_detected():
    stale = (
        "[Desktop Entry]\nName=ELI v2.0\n"
        'Exec=/home/jess/.local/bin/eli-run "/home/jess/Downloads/ELI_v2-2.4.29-linux-portable" gui\n'
        "Path=/home/jess/Downloads/ELI_v2-2.4.29-linux-portable\n"
    )
    assert dl._desktop_is_stale(stale, Path("/home/jess/.local/bin/eli-run"), "2.4.34")


def test_scrub_removes_gnome_dead_path_stub(tmp_path, monkeypatch):
    """GNOME never runs Exec when Path= points at a missing folder — scrub must delete it."""
    home = tmp_path / "home"
    apps = home / ".local" / "share" / "applications"
    desk = home / "Desktop"
    apps.mkdir(parents=True)
    desk.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(dl, "product_line", lambda: "v2")

    dead = desk / "ELI v2.0.desktop"
    dead.write_text(
        "[Desktop Entry]\nName=ELI v2.0\n"
        "Path=/home/jess/Downloads/ELI_v2-2.4.29-linux-portable\n"
        'Exec=/home/jess/.local/bin/eli-run "/home/jess/Downloads/ELI_v2-2.4.29-linux-portable" gui\n',
        encoding="utf-8",
    )
    removed = dl.scrub_stale_eli_desktops()
    assert dead in removed or not dead.exists()
    assert not dead.exists()


def test_install_replaces_dead_desktop_stub(tmp_path, monkeypatch):
    home = tmp_path / "home"
    desk = home / "Desktop"
    desk.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(dl, "product_line", lambda: "v2")

    root = tmp_path / "ELI_v2-2.4.37-linux-portable"
    (root / "eli" / "cognition").mkdir(parents=True)
    (root / "eli" / "gui").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "pyproject.toml").write_text(
        '[project]\nname = "eli-v2.0"\nversion = "2.4.37"\n', encoding="utf-8"
    )
    (desk / "eli-v2.desktop").write_text(
        "[Desktop Entry]\nName=ELI v2.0\n"
        "Path=/home/jess/Downloads/ELI_v2-2.4.29-linux-portable\n"
        'Exec=/old/eli-run "/home/jess/Downloads/ELI_v2-2.4.29-linux-portable" gui\n',
        encoding="utf-8",
    )
    dl.install_desktop_launchers(root, force=True)
    refreshed = (desk / "eli-v2.desktop").read_text(encoding="utf-8")
    assert "Path=" not in refreshed
    assert "2.4.29" not in refreshed
    assert "eli-v2-run" in refreshed


def test_v2_never_touches_another_eli_versions_launchers(tmp_path, monkeypatch):
    """v3, the first version (eli-ai), ELI Legal, ELI VR and AI_Eli are separate products: v2's setup
    and clean-up must leave their launchers exactly as they are, stale-looking or not."""
    home = tmp_path / "home"
    apps = home / ".local" / "share" / "applications"
    desk = home / "Desktop"
    apps.mkdir(parents=True)
    desk.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(dl, "product_line", lambda: "v2")
    others = {
        "eli-v3.desktop": "Name=ELI v3.0\nExec=/home/x/.local/bin/eli-v3-run gui\nX-ELI-Version=3.0.137\n",
        "eli-setup.desktop": "Name=ELI Setup 3.0.137\nExec=/home/x/.local/bin/eli-run setup\nX-ELI-Version=3.0.137\n",
        "eli-ai.desktop": "Name=ELI\nExec=/home/x/ELI-0.1.1-x86_64.AppImage\n",
        "eli-legal.desktop": "Name=ELI Legal\nExec=/opt/eli-legal/eli-legal\nPath=/missing/folder\n",
        "eli-vr.desktop": "Name=ELI VR\nExec=/home/x/ELI_VR-0.9.2-x86_64.AppImage\n",
    }
    for d in (apps, desk):
        for name, body in others.items():
            (d / name).write_text("[Desktop Entry]\n" + body, encoding="utf-8")

    root = tmp_path / "ELI_v2-2.5.15-linux-portable"
    (root / "eli" / "cognition").mkdir(parents=True)
    (root / "eli" / "gui").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "eli-v2.0"\nversion = "2.5.15"\n', encoding="utf-8")
    dl.scrub_stale_eli_desktops()
    dl.install_desktop_launchers(root, force=True)

    for d in (apps, desk):
        for name, body in others.items():
            assert (d / name).read_text(encoding="utf-8") == "[Desktop Entry]\n" + body, (d, name)
    assert (apps / "eli-v2-setup.desktop").is_file()
    assert not (home / ".local" / "bin" / "eli-run").exists()
    assert (home / ".local" / "bin" / "eli-v2-run").is_file()


def _run_appimage_integration(entry: Path, home: Path, appimage: Path, root: Path) -> None:
    import os
    import subprocess
    import sys
    code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('eli_entry', sys.argv[1]); "
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); sys.exit(m._integrate(quiet=True))")
    env = {**os.environ, "HOME": str(home), "XDG_DATA_HOME": str(home / ".local" / "share"),
           "APPIMAGE": str(appimage), "ELI_PROJECT_ROOT": str(root)}
    env.pop("ARGV0", None)
    subprocess.run([sys.executable, "-c", code, str(entry)], env=env, check=True, timeout=120,
                   cwd=entry.parents[2])


def test_appimage_integration_touches_only_its_own_entries_and_command(tmp_path):
    """The AppImage's menu set-up (eli_entry._integrate, run on first launch) deleted every
    eli*.desktop in the menu (v3's, ELI Legal's, ELI VR's) and pointed the generic ~/.local/bin/eli
    at itself; v3's wrote its entries under v2's names. Each line now writes eli-v2… / eli-v3… and
    its own eli-v2 / eli-v3 command, and removes only what is its own."""
    import re
    import sys
    import pytest
    if not sys.platform.startswith("linux"):
        pytest.skip("menu entries are a Linux AppImage thing")
    entry = Path(__file__).resolve().parents[1] / "packaging" / "pyinstaller" / "eli_entry.py"
    line = re.search(r'^_LINE = "(v\d)"', entry.read_text(encoding="utf-8"), re.M).group(1)
    other = "v3" if line == "v2" else "v2"
    home = tmp_path / "home"
    apps, bindir, desk = home / ".local" / "share" / "applications", home / ".local" / "bin", home / "Desktop"
    for d in (apps, bindir, desk):
        d.mkdir(parents=True)
    others = {
        f"eli-{other}.desktop": f"Name=ELI {other}.0\nExec=/x/ELI_{other}-9.9.9-x86_64.AppImage\nX-ELI-Version={other[1]}.9.9\n",
        "eli-legal.desktop": "Name=ELI Legal\nExec=/opt/eli-legal/eli-legal\n",
        "eli-vr-v3.desktop": "Name=ELI VR\nExec=/x/ELI_VR-0.9.2-x86_64.AppImage\n",
        "eli-ai.desktop": "Name=ELI\nExec=/x/ELI-0.1.1-x86_64.AppImage\n",
    }
    for name, body in others.items():
        (apps / name).write_text("[Desktop Entry]\n" + body, encoding="utf-8")
    generic = bindir / "eli"
    other_shim = f'#!/usr/bin/env bash\nexec "/x/ELI_{other}-9.9.9-x86_64.AppImage" "$@"\n'
    generic.write_text(other_shim, encoding="utf-8")
    appimage = tmp_path / f"ELI_{line}-1.2.3-x86_64.AppImage"
    appimage.write_text("", encoding="utf-8")

    _run_appimage_integration(entry, home, appimage, tmp_path / "root")
    for name, body in others.items():
        assert (apps / name).read_text(encoding="utf-8") == "[Desktop Entry]\n" + body, name
    assert generic.read_text(encoding="utf-8") == other_shim  # another product's command
    assert str(appimage) in (bindir / f"eli-{line}").read_text(encoding="utf-8")
    assert str(appimage) in (apps / f"eli-{line}.desktop").read_text(encoding="utf-8")
    assert not list(desk.iterdir())  # nothing is put on the desktop that was not there

    # the generic command is removed when it is a shim this line wrote for itself
    generic.write_text(f'#!/usr/bin/env bash\nexec "/x/ELI_{line}-1.0.0-x86_64.AppImage" "$@"\n', encoding="utf-8")
    _run_appimage_integration(entry, home, appimage, tmp_path / "root")
    assert not generic.exists()
    for name, body in others.items():
        assert (apps / name).read_text(encoding="utf-8") == "[Desktop Entry]\n" + body, name


def test_the_windows_uninstaller_removes_v3s_shortcuts_by_what_they_run(monkeypatch):
    """scripts/uninstall.ps1 deleted v2's own "ELI v2.0" shortcut and the labels every ELI version
    shares, by name, and never removed v3's own "ELI v3.0" shortcut. A shortcut is v3's when it
    runs v3's launcher; its label decides nothing."""
    import re
    import sys

    text = (Path(dl.__file__).resolve().parents[2] / "scripts" / "uninstall.ps1").read_text(encoding="utf-8-sig")
    monkeypatch.setattr(dl, "product_line", lambda: "v2")
    assert f"{dl._display_name()}.lnk" not in text, "another ELI version's own shortcut is named"
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\someone\AppData\Local")
    launcher = dl._eli_run_path()
    assert launcher.name in text and dl._share_dirname() in text
    assert re.search(r"CreateShortcut\([^)]*\)\.TargetPath", text), "the shortcut's target is not read"
    assert not re.search(r"Remove-Item[^\r\n]*\.lnk", text), "a shortcut is removed by its name"


def test_mac_shortcuts_carry_the_products_name_and_only_its_own_old_ones_go(tmp_path, monkeypatch):
    """'ELI Server (Web App)', 'ELI Setup' and 'ELI Uninstall' were the same names in v2 and v3: the
    product started last owned them, and 'ELI Uninstall' could run the other one's uninstaller."""
    home = tmp_path / "home"
    apps = home / "Applications"
    apps.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    monkeypatch.setattr(dl, "sys", type("S", (), {"platform": "darwin", "frozen": False})())
    runner = home / ".local" / "bin" / "eli-v3-run"
    monkeypatch.setattr(dl, "_eli_run_path", lambda: runner)
    monkeypatch.setattr(dl, "write_install_root", lambda root: None)
    (apps / "ELI Uninstall.command").write_text(f'#!/bin/bash\nexec "{runner}" uninstall\n')
    others = f'#!/bin/bash\nexec "{home}/.local/bin/eli-v2-run" setup\n'
    (apps / "ELI Setup.command").write_text(others)
    root = tmp_path / "ELI_v3"
    (root / "eli").mkdir(parents=True)
    written = {p.name for p in dl._write_macos_commands(root)}
    assert written == {"ELI v3.0.command", "ELI v3.0 Server (Web App).command", "ELI v3.0 Setup.command",
                       "Uninstall ELI v3.0.command"}
    assert not (apps / "ELI Uninstall.command").exists(), "this product's old shared shortcut is gone"
    assert (apps / "ELI Setup.command").read_text() == others, "another product's is left as it is"
    assert f'"{runner}" uninstall' in (apps / "Uninstall ELI v3.0.command").read_text()


def test_an_installed_v3_names_its_folder_and_launchers_for_v3(tmp_path, monkeypatch):
    """The version was read from the pyproject.toml of the root in use and was v2 wherever there was
    none: an installed ELI v3 (a wheel carries no pyproject.toml) put its install pointer in ELI v2's
    folder and wrote ELI v2's launchers. The setup check looked for ELI v2's menu entry, not v3's."""
    from eli.setup.status import has_desktop_launcher
    home = tmp_path / "home"
    site = tmp_path / "site-packages"
    (site / "eli").mkdir(parents=True)                       # an installed package: no pyproject.toml
    monkeypatch.delenv("ELI_PRODUCT_LINE", raising=False)
    monkeypatch.setattr(dl, "_discover_root", lambda explicit=None: site)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    assert dl.product_line() == "v3"
    assert dl.stable_user_root().name == "ELI_v3" and dl._desktop_stem() == "eli-v3"
    apps = home / ".local" / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "eli-v2.desktop").write_text("[Desktop Entry]\nName=ELI v2.0\n", encoding="utf-8")
    assert not has_desktop_launcher()                        # another version's entry is not v3's
    (apps / "eli-v3.desktop").write_text("[Desktop Entry]\nName=ELI v3.0\n", encoding="utf-8")
    assert has_desktop_launcher()


def _fake_os(monkeypatch, platform: str, *, frozen: bool) -> None:
    monkeypatch.setattr(dl, "sys", type("S", (), {"platform": platform, "frozen": frozen})())


def test_the_mac_runner_reads_the_install_pointer_where_it_is_written(tmp_path, monkeypatch):
    """The runner read the pointer from ~/.local/share/ELI_v3, typed in, and it is written under
    ~/Library/Application Support/ELI_v3 on macOS: every macOS shortcut said ELI was not installed.
    The runner is run here as macOS runs it (bash, no XDG_DATA_HOME)."""
    import os
    import shutil
    import subprocess
    import pytest
    if not shutil.which("bash"):
        pytest.skip("the runner is a bash script")
    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    _fake_os(monkeypatch, "darwin", frozen=False)
    root = tmp_path / "ELI_v3-src"
    (root / "eli").mkdir(parents=True)
    (root / "scripts").mkdir()
    launched = tmp_path / "launched"
    (root / "scripts" / "eli_launch.sh").write_text(f'#!/bin/bash\necho "$1" > "{launched}"\n', encoding="utf-8")
    dl.install_desktop_launchers(root)
    pointer = dl.install_root_pointer_path()
    assert pointer == (home / "Library" / "Application Support" / "ELI_v3" / "runtime" / "install_root").resolve()
    assert pointer.read_text(encoding="utf-8").strip() == str(root.resolve())
    runner = home / ".local" / "bin" / "eli-v3-run"
    env = {k: v for k, v in os.environ.items() if k != "XDG_DATA_HOME"}
    env["HOME"] = str(home)
    done = subprocess.run(["bash", str(runner), "gui"], env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    assert launched.read_text(encoding="utf-8").strip() == "gui"


def test_the_windows_runner_reads_the_install_pointer_where_it_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    _fake_os(monkeypatch, "win32", frozen=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    body = dl._write_eli_run().read_text(encoding="utf-8")
    assert f'set "MARKER={dl.install_root_pointer_path()}"' in body


def test_a_packaged_mac_app_writes_no_launchers_and_removes_its_old_broken_ones(tmp_path, monkeypatch):
    """The packaged app wrote ~/Applications/*.command at every start, each starting a runner that
    needs a source tree's scripts, which the app does not have. It writes none now, and removes the
    ones it left (its own: they start its runner), never another product's."""
    home = tmp_path / "home"
    apps = home / "Applications"
    apps.mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))
    monkeypatch.delenv("XDG_DESKTOP_DIR", raising=False)
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("ELI_SKIP_DESKTOP_REFRESH", raising=False)
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    _fake_os(monkeypatch, "darwin", frozen=True)
    runner = dl._eli_run_path()
    runner.parent.mkdir(parents=True)
    runner.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    seeded = tmp_path / "ELI_v3"                          # what a packaged app runs from: no scripts/
    (seeded / "eli").mkdir(parents=True)
    dl.write_install_root(seeded)
    own = apps / "ELI v3.0.command"
    own.write_text(f'#!/bin/bash\nexec "{runner}" gui\n', encoding="utf-8")
    others = f'#!/bin/bash\nexec "{home}/.local/bin/eli-v2-run" setup\n'
    (apps / "ELI Setup.command").write_text(others, encoding="utf-8")

    assert dl.ensure_desktop_launchers() is False
    assert not own.exists() and not runner.exists()
    assert (apps / "ELI Setup.command").read_text(encoding="utf-8") == others
    assert sorted(p.name for p in apps.iterdir()) == ["ELI Setup.command"], "the packaged app wrote launchers"


def test_a_packaged_windows_app_writes_no_start_menu_entries_and_removes_its_old_broken_ones(tmp_path, monkeypatch):
    local, roaming = tmp_path / "Local", tmp_path / "Roaming"
    programs = roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    programs.mkdir(parents=True)
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("APPDATA", str(roaming))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.delenv("APPIMAGE", raising=False)
    monkeypatch.delenv("ELI_SKIP_DESKTOP_REFRESH", raising=False)
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    _fake_os(monkeypatch, "win32", frozen=True)
    # a shortcut here is a file naming its target: reading a real .lnk needs Windows
    monkeypatch.setattr(dl, "_lnk_target", lambda path: Path(path).read_text(encoding="utf-8"))
    runner = dl._eli_run_path()
    runner.parent.mkdir(parents=True)
    runner.write_text("@echo off\r\n", encoding="utf-8")
    dl.write_install_root(local / "ELI_v3")                # the packaged app's own folder: no eli.bat
    (programs / "ELI v3.0.lnk").write_text(str(runner), encoding="utf-8")
    (programs / "Uninstall ELI v3.0.lnk").write_text(str(runner), encoding="utf-8")
    (programs / "ELI Setup.lnk").write_text(str(local / "ELI_v2" / "eli-run.cmd"), encoding="utf-8")
    installer_group = programs / "ELI v3.0"                # the installer's own entries
    installer_group.mkdir()
    (installer_group / "ELI v3.0.lnk").write_text(r"C:\Program Files\ELI\ELI.exe", encoding="utf-8")

    assert dl.ensure_desktop_launchers() is False
    assert sorted(p.name for p in programs.iterdir()) == ["ELI Setup.lnk", "ELI v3.0"]
    assert (installer_group / "ELI v3.0.lnk").is_file() and not runner.exists()


def test_working_shortcuts_are_left_alone(tmp_path, monkeypatch):
    """A runner whose install still has its scripts (a source install beside the packaged app) works:
    its shortcuts stay."""
    home = tmp_path / "home"
    (home / "Applications").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(dl, "product_line", lambda: "v3")
    _fake_os(monkeypatch, "darwin", frozen=True)
    source = tmp_path / "ELI_v3-src"
    (source / "scripts").mkdir(parents=True)
    (source / "scripts" / "eli_launch.sh").write_text("#!/bin/bash\n", encoding="utf-8")
    dl.write_install_root(source)
    runner = dl._eli_run_path()
    runner.parent.mkdir(parents=True)
    runner.write_text("#!/usr/bin/env bash\n", encoding="utf-8")
    own = home / "Applications" / "ELI v3.0.command"
    own.write_text(f'#!/bin/bash\nexec "{runner}" gui\n', encoding="utf-8")
    assert dl.remove_broken_shortcuts() == []
    assert own.is_file() and runner.is_file()
