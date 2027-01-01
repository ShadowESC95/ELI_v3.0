"""WRITE_EMAIL: what is read from the words, the link that carries it, and a mail program that is really started (one of the test's own)."""
import os
import shutil
import sys
import time
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from eli.execution.effectors.email_draft import draft_link
from eli.execution.executor_enhanced import execute
from eli.execution.router_enhanced import route


@pytest.mark.parametrize("said, args", [
    ("write an email to anna@example.com saying i will be late", {"to": "anna@example.com", "about": "i will be late"}),
    ("draft an email to my landlord about the broken boiler", {"to": "landlord", "about": "the broken boiler"}),
    ("email bob@example.org: the boat leaves at nine", {"to": "bob@example.org", "body": "the boat leaves at nine"}),
    ("write an email to sam in gmail asking when he is free", {"to": "sam", "about": "ask when he is free", "site": "gmail"}),
    ("write an email to dana. tell her the boat leaves at nine", {"to": "dana", "about": "the boat leaves at nine"}),
    ("email dr. smith about the results. thanks", {"to": "dr. smith", "about": "the results"}),
    ('send an email to bob@example.org with the subject "Tides"', {"to": "bob@example.org", "subject": "Tides"}), ("compose an email", {})])
def test_what_the_email_is(said, args):
    got = route(said)
    assert (got["action"], got["args"]) == ("WRITE_EMAIL", args)


@pytest.mark.parametrize("said", ["email me the report", "open my email", "how do i write a good email", "write a python script that sends an email",
                                  "send an email with the report attached to anna", "send anna a message"])
def test_what_is_another_thing(said):
    assert route(said)["action"] != "WRITE_EMAIL"


def test_the_link_carries_every_word():
    link = urlparse(draft_link("anna@example.com", "Tides & boats", "Línea one?\nTwo = 100%"))
    held = parse_qs(link.query)
    assert (link.scheme, unquote(link.path)) == ("mailto", "anna@example.com")
    assert held == {"subject": ["Tides & boats"], "body": ["Línea one?\r\nTwo = 100%"]}
    assert "+" not in draft_link("", "two words", ""), "mail programs show a plus as a plus"
    web = urlparse(draft_link("a@example.com", "S", "B", "gmail"))
    assert web.netloc == "mail.google.com" and parse_qs(web.query)["su"] == ["S"]


@pytest.mark.launches_apps
@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("sh"), reason="the freedesktop way of opening a mail link")
@pytest.mark.parametrize("program", ["mailer.desktop", ""])
def test_it_opens_filled_in_and_is_never_said_to_be_sent(tmp_path, monkeypatch, program):
    got = tmp_path / "opened.txt"
    for name, does in (("xdg-mime", f"echo {program}"), ("xdg-open", f'printf "%s" "$1" > "{got}"'), ("gio", "exit 1")):
        at = tmp_path / name
        at.write_text(f"#!/bin/sh\n{does}\n", encoding="utf-8")
        at.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DISPLAY", ":99")
    out = execute("WRITE_EMAIL", {"to": "Anna, anna@example.com", "subject": "Tides", "body": "High at nine."})
    assert out["ok"] is bool(program) and out["sent"] is False and "High at nine." in out["response"]
    until = time.time() + 10
    while program and time.time() < until and not (got.exists() and got.read_text()):
        time.sleep(0.05)
    assert got.exists() is bool(program)
    if program:
        assert got.read_text() == "mailto:anna@example.com?subject=Tides&body=High%20at%20nine." and "not sent" in out["response"]
