"""What a short message says of the commands before it (eli/execution/routing/referring.py), and timers on the agenda (effectors/timers.py)."""
from __future__ import annotations

import contextvars
import os
import time
import uuid

import pytest

from eli.execution.router_enhanced import route

LAST = {
    "timer": {"action": "SET_TIMER", "args": {"duration": 600}, "input": "set a timer for 10 minutes"},
    "alarm": {"action": "SET_ALARM", "args": {"time": "19:00"}, "input": "set an alarm for 7pm"},
    "note": {"action": "WRITE_NOTE", "args": {"text": "the engineer comes on Friday"}, "input": "write a note saying the engineer comes on Friday"},
    "folder": {"action": "LIST_DIR", "args": {"path": "~/Documents"}, "input": "list the files in ~/Documents"},
    "weather": {"action": "GET_WEATHER", "args": {"location": "Paris"}, "input": "weather in Paris"},
    "search": {"action": "WEB_SEARCH", "args": {"query": "kites"}, "input": "search for kites"},
    "app": {"action": "OPEN_APP", "args": {"name": "firefox", "target": "firefox"}, "input": "open firefox"},
    "song": {"action": "PLAY_MEDIA", "args": {"query": "slow river", "target": "spotify"}, "input": "play slow river on spotify"},
    "volume": {"action": "VOLUME", "args": {"level": 30, "percent": 30, "mode": "absolute", "direction": "set"}, "input": "set the volume to 30"},
}


def _after(which, said, **since):
    """Where `said` goes when the last command was `which`, `since` saying what the turns between were."""
    from eli.kernel.request_context import turn_facts_var

    def run():
        turn_facts_var.set({"last_command": {**LAST[which], "ts": time.time(), "turns_since": 0, **since}})
        got = route(said)
        return got["action"], dict(got.get("args") or {})
    return contextvars.copy_context().run(run)


@pytest.mark.parametrize("which, said, action, args", [
    ("timer", "no, 20 minutes", "SET_TIMER", {"duration": 1200, "instead": True}),
    ("timer", "actually half an hour", "SET_TIMER", {"duration": 1800, "instead": True}),
    ("timer", "sorry, 15", "SET_TIMER", {"duration": 900, "instead": True}),
    ("timer", "and another one for 5 minutes", "SET_TIMER", {"duration": 300}),
    ("timer", "another", "SET_TIMER", {"duration": 600}),
    ("alarm", "sorry, I meant 8am", "SET_ALARM", {"time": "08:00", "instead": True}),
    ("alarm", "no, 8", "SET_ALARM", {"time": "20:00", "instead": True}),
    ("note", "and one saying bring the ladder in", "WRITE_NOTE", {"text": "bring the ladder in"}),
    ("weather", "and in Lisbon?", "GET_WEATHER", {"location": "Lisbon"}),
    ("weather", "what about tomorrow?", "GET_WEATHER", {"location": "Paris", "_raw_user_text": "the weather tomorrow"}),
    ("search", "what about box kites", "WEB_SEARCH", {"query": "box kites"}),
    ("app", "no, chrome", "OPEN_APP", {"name": "chrome", "target": "chrome"}),
    ("song", "no, the live version", "PLAY_MEDIA", {"query": "slow river live version", "target": "spotify"}),
    ("volume", "no, 40", "VOLUME", {"level": 40, "percent": 40, "mode": "absolute", "direction": "set"}),
])
def test_the_last_command_with_something_changed(which, said, action, args):
    assert _after(which, said) == (action, args)


def test_a_folder_asked_for_the_same_way():
    assert _after("folder", "and ~/Music?") == ("LIST_DIR", {"path": os.path.expanduser("~/Music")})


@pytest.mark.parametrize("which, said", [
    ("timer", "thanks, that's perfect"), ("timer", "i have 20 minutes left"), ("timer", "and you?"), ("timer", "what about you?"), ("timer", "no, that's fine"),
    ("alarm", "never mind the alarm, do you like porridge?"), ("folder", "and then what happened?"), ("search", "what about your mother?"),
    ("search", "and she never called back"), ("note", "one more thing about the boiler"),
])
def test_talk_after_a_command_carries_nothing_out(which, said):
    assert _after(which, said)[0] == "CHAT"


def test_a_command_of_its_own_is_that_command():
    assert _after("search", "and remind me to call the plumber at 5")[0] == "SET_ALARM"
    assert _after("search", "and open spotify")[0] == "OPEN_APP"


def test_the_same_again_means_the_last_thing_asked_for():
    """After a joke was asked for, "another" is another joke; a length of time still says which command it is of."""
    assert _after("timer", "same again please", turns_since=2) == ("SET_TIMER", {"duration": 600})
    assert _after("timer", "same again please", turns_since=2, asked_since=True)[0] == "CHAT"
    assert _after("timer", "and another one for 5 minutes", turns_since=2, asked_since=True) == ("SET_TIMER", {"duration": 300})
    assert _after("timer", "no, 20 minutes", turns_since=2)[0] == "CHAT"


def test_a_command_not_carried_out_is_done_in_its_place():
    assert _after("timer", "you didn't set it") == ("SET_TIMER", {"duration": 600, "instead": True})


def test_an_earlier_thing_is_found_among_the_commands_of_the_conversation(tmp_path):
    from eli.execution.executor_enhanced import execute
    from eli.kernel.request_context import session_id_var, turn_facts_var
    folders = [tmp_path / "letters", tmp_path / "plans"]

    def conversation():
        session = f"folders-{uuid.uuid4().hex}"
        session_id_var.set(session)
        turn_facts_var.set({"session_id": session})
        for folder in folders:
            folder.mkdir()
            assert execute("LIST_DIR", {"path": str(folder)})["ok"]
        return [route(said) for said in ("show me that first folder again", "open the last folder", "show me that first song again")]
    first, last, song = contextvars.copy_context().run(conversation)
    assert (first["args"]["path"], last["args"]["path"]) == tuple(map(str, folders)) and song["action"] == "CHAT"


def test_a_timer_is_corrected_listed_and_cancelled(monkeypatch):
    from eli.execution.executor_enhanced import execute
    monkeypatch.setenv("ELI_AGENDA_NOTIFY", "0")
    said = lambda action, **args: execute(action, args)["content"]   # noqa: E731
    said("REMOVE_EVENT", text="cancel all my timers")
    assert said("TIMER_STATUS") == "No timer is running."
    assert said("SET_TIMER", duration=600) == "Timer set for 10 minutes."
    assert said("SET_TIMER", duration=5400, instead=True) == "Timer set for 1 hour 30 minutes, instead of the timer (10 minutes)."
    assert said("SET_TIMER", duration=300, label="egg") == "Timer set for 5 minutes."
    left = said("TIMER_STATUS").splitlines()
    assert len(left) == 2 and left[0].startswith("Egg timer (5 minutes): ") and left[1].startswith("Timer (1 hour 30 minutes): ")
    assert "Egg timer" in said("REMOVE_EVENT", text="cancel the egg timer") and len(said("TIMER_STATUS").splitlines()) == 1
    said("REMOVE_EVENT", text="cancel all my timers")
    assert said("TIMER_STATUS") == "No timer is running."


@pytest.mark.parametrize("said, action", [
    ("how long is left on the timer", "TIMER_STATUS"), ("what timers are running", "TIMER_STATUS"), ("cancel the timer", "REMOVE_EVENT"),
    ("stop the egg timer", "REMOVE_EVENT"), ("stop the pomodoro", "POMODORO_STOP"), ("my timer broke yesterday", "CHAT"),
])
def test_timers_are_asked_about_and_stopped(said, action):
    assert route(said)["action"] == action


def test_the_rest_is_what_was_left_of_the_message_before():
    """"Where is the rest?!", after only the weather of a message with two commands was given, was searched for on the web."""
    from eli.kernel.request_context import turn_facts_var
    before = "it starts when you do, no? what is the weather in Oslo? open firefox, and set a timer for 5 minutes"

    def after(said, **last):
        turn_facts_var.set({"last_message": {"said": before, **last}})
        return route(said)
    ask = lambda said, **last: contextvars.copy_context().run(after, said, **last)   # noqa: E731
    left = ask("What?! Where is the rest ?!", ran=["GET_WEATHER"], answered=True)
    assert (left["action"], left["args"]["commands"]) == ("MULTI_COMMAND", ["open firefox", "set a timer for 5 minutes"])
    assert ask("and the rest?", ran=["GET_WEATHER", "OPEN_APP"], answered=True)["action"] == "SET_TIMER"
    unanswered = ask("you missed the other half", ran=["GET_WEATHER"], answered=False)["args"]["agreed"]
    assert unanswered["commands"] == ["open firefox", "set a timer for 5 minutes"] and "it starts when you do" in unanswered["tasks"][0]
    done = ask("where is the rest?", ran=["GET_WEATHER", "OPEN_APP", "SET_TIMER"], answered=True)
    assert done["action"] == "CHAT" and "agreed" not in done["args"]
    assert "agreed" not in ask("where is the rest of the film set?", ran=[], answered=True)["args"]
