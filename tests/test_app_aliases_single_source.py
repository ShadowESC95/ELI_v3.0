"""Locks on app-name resolution: one table, and correct on every OS.

Two defects, found together.

**Duplication.** Three alias tables existed — ``APP_ALIASES`` in router_enhanced
(30 entries), an inline ``app_aliases`` in the same file (10), and
``_APP_ALIASES`` in executor_enhanced (11). The router's and the executor's had
NO overlap, so an alias resolved or not depending on which layer saw the word
first: "open thunderbird" worked in one, "open vs code" in the other. They also
disagreed — "chrome" mapped to ``chromium`` in the inline table, so on a machine
with both installed "open chrome" launched the wrong browser.

**Platform.** All three were GNOME-only (``nautilus``, ``gedit``, ``eog``,
``baobab``). Every one of those names is wrong on KDE, XFCE, macOS and Windows,
and ELI ships to all of them.

The second is fixed by deferring to ``platform_compat``, which already resolves
an app *role* against what is installed on the host. This module keeps only the
speech-recognition damage ("tundra bird", "calander"), which is OS-independent
and belongs nowhere near a platform table.

What a name opens on an OS is read here as the opener reads it: the role it stands
for (app_aliases.role_of), then that OS's app table, tried in order
(platform_compat.open_role).
"""
from pathlib import Path

import pytest

from eli.execution.app_aliases import APP_ALIASES, repaired_name, role_of
from eli.utils import platform_compat as pc

REPO_ROOT = Path(__file__).resolve().parents[1]


def _first(spoken, plat):
    """The app `spoken` opens first on `plat` where it is installed."""
    return pc.APP_CANDIDATES_BY_PLATFORM[plat][role_of(spoken)][0]


def test_router_and_executor_share_the_one_table():
    """Identity, not equality — a copy would drift again."""
    from eli.execution.router_enhanced import APP_ALIASES as router_tbl

    assert router_tbl is APP_ALIASES


def test_no_second_literal_table_remains():
    for rel in ("eli/execution/router_enhanced.py", "eli/execution/executor_enhanced.py"):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        for marker in ("APP_ALIASES = {", "app_aliases = {", "_APP_ALIASES = {"):
            assert marker not in src, f"{rel} reintroduced a literal alias table ({marker})"


def test_no_gnome_executables_hardcoded_in_the_alias_layer():
    """The whole point of the platform handoff. A `nautilus` here is a bug on
    every non-GNOME desktop."""
    gnome_only = ("nautilus", "gedit", "eog", "baobab", "gnome-calculator",
                  "gnome-control-center", "rhythmbox", "x-terminal-emulator")
    for spoken, target in APP_ALIASES.items():
        assert target not in gnome_only, f"{spoken!r} hardcodes the GNOME name {target!r}"


@pytest.mark.parametrize("spoken", [
    "tundra bird", "thunder birds", "tundrabird", "thunderbirds",
])
def test_mishearings_of_thunderbird_reach_mail(spoken):
    assert _first(spoken, "linux") in {"thunderbird", "evolution", "kmail", "geary"}


@pytest.mark.parametrize("spoken", ["calander", "calender", "calandar"])
def test_mishearings_of_calendar_reach_calendar(spoken):
    assert "calendar" in _first(spoken, "linux").lower()


def test_virtual_studio_code_is_vscode():
    """STT reliably hears "virtual" for "visual"."""
    assert _first("virtual studio code", "linux") in {"code", "code-oss", "codium"}


@pytest.mark.parametrize("spoken,plat,expected", [
    ("files", "macos", "Finder"),
    ("files", "windows", "explorer.exe"),
    ("calculator", "macos", "Calculator"),
    ("calculator", "windows", "calc.exe"),
    ("settings", "macos", "System Settings"),
    ("settings", "windows", "ms-settings:"),
    ("text editor", "macos", "TextEdit"),
    ("text editor", "windows", "notepad.exe"),
    ("terminal", "macos", "Terminal"),
    ("terminal", "windows", "wt.exe"),
    ("tundra bird", "macos", "Mail"),
    ("tundra bird", "windows", "outlook.exe"),
])
def test_resolves_per_platform(spoken, plat, expected):
    assert _first(spoken, plat) == expected


@pytest.mark.parametrize("spoken", [
    "system monitor", "screenshot", "disks", "disk usage",
])
@pytest.mark.parametrize("plat", ["linux", "macos", "windows"])
def test_roles_added_for_the_gnome_only_entries(spoken, plat):
    """These four had no cross-OS role, so folding the GNOME table in would have
    dropped them on macOS and Windows."""
    assert pc.APP_CANDIDATES_BY_PLATFORM[plat].get(role_of(spoken)), f"{spoken!r} unresolved on {plat}"


def test_chrome_is_not_chromium_on_any_os():
    """"chrome" mapped to chromium, so on a machine with both "open chrome" launched the wrong browser."""
    assert _first("chrome", "macos") == "Google Chrome" and _first("chrome", "windows") == "chrome.exe"
    for plat, table in pc.APP_CANDIDATES_BY_PLATFORM.items():
        assert not any("chromium" in c for c in table.get("chrome", ())), plat


def test_chrome_opens_what_is_installed_on_this_host(as_host, monkeypatch):
    """A fixed mapping cannot be right for everyone: `google-chrome` fails where only
    the -stable binary exists."""
    import shutil
    as_host("linux")
    monkeypatch.setattr(shutil, "which", lambda n: "/usr/bin/" + n if n == "google-chrome-stable" else None)
    assert pc.installed_for_role(role_of("chrome")) == ["google-chrome-stable"]


def test_unknown_names_pass_through():
    assert role_of("some-private-tool") == repaired_name("some-private-tool") == "some-private-tool"


def test_empty_input_is_safe():
    assert role_of("") == repaired_name(None) == ""


def test_lookup_is_case_and_whitespace_insensitive():
    assert _first("  TUNDRA   Bird ", "macos") == "Mail"


def test_a_name_every_os_shares_is_kept_as_said_until_its_role_is_needed():
    """Notepad is an installed app's own name on Windows: made the "notes" role before the installed apps were
    looked over, it matched Sticky Notes."""
    assert repaired_name("Notepad") == "Notepad" and role_of("notepad") == "notes"
    assert repaired_name("tundra bird") == "mail" and role_of("the task manager") == "system monitor"


def test_keys_are_normalised():
    for k in APP_ALIASES:
        assert k == " ".join(k.lower().split()), f"unreachable alias key: {k!r}"
