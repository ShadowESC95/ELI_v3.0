"""Linux browser open URL tests."""
import os
import sys
import time

import pytest

from eli.utils import platform_compat as pc


def _fake_paths(name):
    return {
        "google-chrome": ["/usr/bin/google-chrome"],
        "chromium": ["/usr/bin/chromium"],
        "firefox": ["/usr/bin/firefox"],
    }.get(name, [])


def test_linux_open_url_uses_the_default_browser_first(as_host, monkeypatch):
    """Chrome came before the user's default browser (xdg-open) whenever it was installed."""
    as_host("linux")
    monkeypatch.delenv("ELI_BROWSER", raising=False)
    calls = []
    monkeypatch.setattr(pc, "_executable_paths", _fake_paths)
    monkeypatch.setattr(pc, "find_program", lambda name: f"/usr/bin/{name}" if name in ("xdg-open", "gio") else None)
    monkeypatch.setattr(pc, "_linux_try_browser", lambda argv: calls.append(argv) or True)
    assert pc._linux_open_url("https://www.youtube.com/watch?v=test") is True
    assert calls == [["xdg-open", "https://www.youtube.com/watch?v=test"]]


def test_linux_open_url_skips_hung_firefox_when_there_is_no_default_handler(as_host, monkeypatch):
    as_host("linux")
    monkeypatch.delenv("ELI_BROWSER", raising=False)
    calls = []

    def _fake_try(argv):
        calls.append(argv)
        base = os.path.basename(argv[0])
        if base == "firefox":
            return False
        return base in {"chromium", "google-chrome"}

    monkeypatch.setattr(pc, "_executable_paths", _fake_paths)
    monkeypatch.setattr(pc, "find_program", lambda name: None)
    monkeypatch.setattr(pc, "_linux_try_browser", _fake_try)
    assert pc._linux_open_url("https://www.youtube.com/watch?v=test") is True
    assert os.path.basename(calls[0][0]) == "google-chrome"
    assert all(os.path.basename(c[0]) != "firefox" for c in calls)


@pytest.mark.launches_apps
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="only a freedesktop machine can be without a screen")
def test_nothing_is_opened_or_called_opened_where_there_is_no_screen(tmp_path, monkeypatch):
    """A server, or a login from elsewhere: an editor handed a file there crashed, and ELI said it had opened it."""
    opener, got = tmp_path / "xdg-open", tmp_path / "opened.txt"
    opener.write_text(f'#!/bin/sh\nprintf "%s" "$1" > "{got}"\n', encoding="utf-8")
    opener.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    from eli.execution.executor_enhanced import execute
    for app in ("calculator", "inkscape", "an-app-nobody-has"):   # here or not, the screen is what is missing
        told = execute("OPEN_APP", {"name": app})
        assert not told["ok"] and "without a screen" in told.get("content", ""), told
    assert not (pc.open_file("notes.md") or pc.open_url("https://example.org") or pc.open_app_uri("mailto:a@example.org"))
    assert not got.exists()
    monkeypatch.setenv("DISPLAY", ":99")
    assert pc.open_file("notes.md")
    until = time.time() + 10
    while time.time() < until and not (got.exists() and got.read_text()):
        time.sleep(0.05)
    assert got.read_text() == "notes.md"
