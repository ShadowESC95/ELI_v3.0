"""How ELI got something done, kept to do the like again (eli/runtime/ways.py)."""
from __future__ import annotations

import time

import pytest

from eli.runtime import lessons, ways
from tests._state_env import state_env

NOW = time.time()


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    (tmp_path / "db").mkdir()


def _step(open_=(), **args):
    return {"args": args, "open": list(open_), "part": True}


def _reply(request, who, text, now=NOW):
    """The three steps that answered one message in a mail window, kept."""
    return ways.keep("mail", request, [_step(["name"], act="press", name=who), _step(act="press", name="Reply"),
                                       _step(["text"], act="type", text=text)],
                     [f"press {who}", "press Reply", f"type {text}"], now=now)


def test_the_like_is_done_the_same_way_with_its_own_words():
    kept = _reply("reply to Dana saying I'll be there", "Dana: Lunch", "I'll be there")
    found = ways.known("mail", "Reply to Robin Vale saying the boat is mended.", now=NOW)
    assert found["id"] == kept
    assert found["steps"] == [{"act": "press", "name": "Robin Vale"}, {"act": "press", "name": "Reply"},
                              {"act": "type", "text": "the boat is mended"}]


def test_it_is_known_only_where_it_was_learned_and_only_for_that_shape():
    _reply("reply to Dana saying I'll be there", "Dana: Lunch", "I'll be there")
    assert ways.known("chat", "reply to Robin saying hello", now=NOW) == {}
    assert ways.known("mail", "forward this to Robin", now=NOW) == {}


def test_what_the_request_did_not_say_is_worked_out_each_time():
    ways.keep("mail", "open the newest message", [_step(["name"], act="press", name="Dana: Lunch")], ["press Dana: Lunch"], now=NOW)
    assert ways.known("mail", "open the newest message", now=NOW)["steps"] == [{"act": "press", "name": None}]


def test_a_request_with_no_words_of_its_own_left_is_not_kept():
    assert ways.keep("songs", "the harbour song", [_step(["query"], query="harbour song")], ["play it"], now=NOW) is None
    assert ways.keep("songs", "", [_step(act="press")], ["press"], now=NOW) is None


def test_the_way_that_says_most_of_the_request_is_taken():
    ways.keep("songs", "play the harbour song", [_step(["query"], query="the harbour song")], ["play"], now=NOW)
    louder = ways.keep("songs", "play the river song at full volume", [_step(["query"], query="the river song"), _step(level="100")],
                       ["play", "volume 100"], now=NOW)
    assert ways.known("songs", "play the hill song at full volume", now=NOW)["id"] == louder
    assert ways.known("songs", "play the hill song", now=NOW)["steps"] == [{"query": "the hill song"}]


def test_one_that_stopped_working_is_not_used_until_it_works_again():
    said = ("reply to Dana saying I'll be there", "Dana: Lunch", "I'll be there")
    kept = _reply(*said)
    shape = ways.shape_of(said[0], [_step(["name"], name=said[1]), _step(["text"], text=said[2])])
    assert ways.says_it(shape, "reply to Robin saying hello") and not ways.retired("mail", shape)
    ways.stopped_working(kept, "there is no Reply button", now=NOW)
    assert ways.retired("mail", shape) and ways.known("mail", "reply to Robin saying hello", now=NOW) == {}
    assert _reply(*said) == kept and not ways.retired("mail", shape)
    assert ways.known("mail", "reply to Robin saying hello", now=NOW)["id"] == kept


def test_one_not_used_for_as_long_as_a_lesson_lives_is_gone():
    _reply("reply to Dana saying I'll be there", "Dana: Lunch", "I'll be there")
    later = NOW + (lessons.DEFAULT_TTL_DAYS + 1) * 86400.0
    assert ways.known("mail", "reply to Robin saying hello", now=later) == {} == ways.known("mail", "reply to Dana saying hello", now=later)
    assert ways.alike("mail", "reply to Robin", now=later) == ""


def test_it_is_each_users_own():
    from eli.kernel.request_context import user_id_var
    from eli.runtime import api_users
    api_users.add_user("robin")
    _reply("reply to Sam saying I'll be there", "Sam: Lunch", "I'll be there")
    token = user_id_var.set("robin")
    try:
        assert ways.known("mail", "reply to Dana saying hello", now=NOW) == {} and ways.alike("mail", "reply to Dana", now=NOW) == ""
        theirs = _reply("reply to Sam saying I'll be there", "Sam: Lunch", "I'll be there")
        assert ways.known("mail", "reply to Dana saying hello", now=NOW)["id"] == theirs
    finally:
        user_id_var.reset(token)
    assert ways.known("mail", "reply to Dana saying hello", now=NOW)["id"] not in ("", theirs)


def test_the_like_is_shown_to_the_model_that_chooses_the_steps():
    _reply("reply to Dana saying I'll be there", "Dana: Lunch", "I'll be there")
    ways.keep("mail", "archive the message from Sam", [_step(["name"], act="press", name="Sam: Boat"), _step(act="press", name="Archive")],
              ["press Sam: Boat", "press Archive"], now=NOW)
    shown = ways.alike("mail", "write a reply to Robin", now=NOW)
    assert "press Reply" in shown and "press Archive" not in shown
    assert ways.alike("mail", "zoom", now=NOW) == ""
