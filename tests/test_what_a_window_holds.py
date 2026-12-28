"""A window is read, clicked and written into by its own widgets: a real mail program on a display of the test's own."""
import pytest

from eli.perception import ui_tree as u
from eli.perception.screen_locator import locate_on_screen

INBOX = [{"from": "Dana Whitfield", "subject": "Lunch on thursday?", "body": "Does thursday at one work for you?"},
         {"from": "Sam Okoye", "subject": "The boiler", "body": "It is booked for the 4th."}]


def _named(seen, name):
    return next(w for w in seen["widgets"] if w["name"] == name)


def _click(x_display, name, then):
    assert locate_on_screen(name, click=True)["clicked"]
    assert x_display.until(lambda: then in u.in_words(u.outline()), 10), u.in_words(u.outline())


def test_a_window_is_read_from_its_widgets(post):
    post(INBOX)
    seen = u.outline()
    assert seen["window"] == "Inbox - Post"
    assert _named(seen, "Reply")["off"] and "Sam Okoye: The boiler" in u.in_words(seen)


@pytest.mark.parametrize("session", ["x11", "wayland"])
def test_a_message_is_opened_answered_and_sent(post, x_display, monkeypatch, session):
    """Where a program is not told where its window is, a row is reached with the cursor and Enter, not by a click at a place."""
    app = post(INBOX)
    monkeypatch.setattr(u, "places_are_on_the_screen", lambda: session == "x11")
    _click(x_display, "Dana", "Does thursday at one work")
    _click(x_display, "Reply", "WINDOW: Write: Re: Lunch")
    seen = u.outline()
    assert _named(seen, "To")["text"] == "Dana Whitfield" and "Lunch on thursday? - Post" in seen["others"]
    assert u.write("Text", "Thursday works for me — see you at one.")["ok"]
    assert "Thursday works for me — see you at one." in u.in_words(u.outline())
    _click(x_display, "Send", "WINDOW: Lunch on thursday?")
    assert app.sent() == [{"to": "Dana Whitfield", "subject": "Re: Lunch on thursday?", "body": "Thursday works for me — see you at one."}]


def test_a_field_that_is_not_there_is_said_with_those_that_are(post, x_display):
    post(INBOX)
    _click(x_display, "Dana", "Does thursday at one work")
    _click(x_display, "Reply", "WINDOW: Write: Re: Lunch")
    out = u.write("Attachment", "x")
    assert not out["ok"] and all(name in out["error"] for name in ("To", "Subject", "Text"))
