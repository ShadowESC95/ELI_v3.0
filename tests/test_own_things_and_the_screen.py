"""What is said of a thing ELI has reaches the action that thing declares, however it is said; and what only sounds like it does not."""
from __future__ import annotations

import pytest

from eli.execution.router_enhanced import route


def _act(said: str):
    routed = route(said)
    return routed["action"], routed.get("args") or {}


@pytest.mark.parametrize("said, action", [
    ("start a pomodoro", "POMODORO_START"), ("start a pomodoro timer", "POMODORO_START"), ("end the pomodoro", "POMODORO_STOP"),
    ("how long is left on the pomodoro", "POMODORO_STATUS"), ("turn proactive mode off", "PROACTIVE_STOP"), ("is proactive mode on", "PROACTIVE_STATUS"),
    ("turn on eye tracking", "GAZE_ENABLE"), ("is gaze tracking on", "GAZE_STATUS"), ("calibrate the eye tracker", "GAZE_CALIBRATE"), ("could you stop gaze please", "GAZE_DISABLE"),
    ("show me my notes", "LIST_NOTES"), ("have i got any notes", "LIST_NOTES"), ("what tasks have you got", "LIST_TASKS"), ("what's scheduled", "LIST_TASKS"),
    ("show the persona lock", "PERSONA_LOCK_STATUS"), ("remove the persona lock", "PERSONA_LOCK_CLEAR"), ("lock your persona", "PERSONA_LOCK_SET"),
    ("clear the chat", "CLEAR_CHAT_HISTORY"), ("what's in my clipboard", "GET_CLIPBOARD"), ("why can't you hear me", "STT_DIAGNOSTICS"),
    ("what habits have you noticed", "HABIT_STATUS"), ("how hot is the cpu", "CPU_USAGE"), ("ram usage", "RAM_USAGE"), ("note that i prefer tea", "MEMORY_STORE"), ("what mcp servers do you have", "MCP_LIST")])
def test_a_thing_eli_has_is_reached_however_it_is_said(said, action):
    assert _act(said)[0] == action


@pytest.mark.parametrize("said, action, args", [
    ("turn on the weather plugin", "PLUGIN_ENABLE", {"plugin": "weather"}), ("remove the weather plugin", "PLUGIN_UNINSTALL", {"plugin": "weather"}),
    ("find a plugin for music", "PLUGIN_SEARCH", {"query": "music"}), ("search my notes for the plumber", "SEARCH_NOTES", {"query": "the plumber"}),
    ("change the wake word to orbit", "WAKE_SET", {"phrase": "orbit"}), ("how is job 7 going", "CHECK_JOB", {"job_id": "7"}),
    ("where are my results from job 7", "CHECK_JOB", {"job_id": "7"}), ("result for job 2?", "CHECK_JOB", {"job_id": "2"}), ("let me know when job 7 is done", "CHECK_JOB", {"job_id": "7", "notify": True}), ("cancel task 12", "CANCEL_TASK", {"job_id": "12"}),
    ("stop watching my screen", "AMBIENT_VISION", {"enabled": False}), ("start dictation", "DICTATE", {"action": "start"})])
def test_the_name_or_number_said_is_carried(said, action, args):
    got, given = _act(said)
    assert got == action
    assert {k: str(given.get(k)).lower() for k in args} == {k: str(v).lower() for k, v in args.items()}


@pytest.mark.parametrize("said", [
    "i finished my notes last night", "pomodoro is a silly name for a kitchen timer, isn't it", "my plugin broke at work today",
    "good night mate", "he said the job was done", "tell me about this note", "no background job", "please accent", "that cpu cost me a fortune"])
def test_talk_about_such_a_thing_stays_talk(said):
    assert _act(said)[0] == "CHAT"


def test_every_declared_way_names_a_handled_action_and_reaches_it():
    """Said in the plainest form of its way, each declared thing reaches the action that declares it."""
    from eli.execution.effectors import registry
    from eli.execution.routing.own_things import own_thing
    plain = {"on": "turn on the {}", "off": "stop the {}", "state": "{} status", "list": "list my {}", "add": "add the {}", "remove": "remove the {}", "check": "check the {}", "holds": "what is on my {}"}
    declared = registry.facet_values("ways")
    assert declared
    for action, ways in declared.items():
        for said, _args in ways.items():
            way, _, thing = said.partition(" ")
            if "{" in thing or way not in plain:
                continue
            routed = own_thing(plain[way].format(thing))
            assert routed, f"{plain[way].format(thing)!r} is not read ({action})"
            assert said in declared[routed["action"]], f"{plain[way].format(thing)!r} went to {routed['action']}, not {action}"


@pytest.mark.parametrize("said, action, args", [
    ("dim the kitchen lights", "SMART_HOME", {}), ("turn the heating off", "SMART_HOME", {}), ("send the sound to my headset", "SMART_HOME", {"device": "headset"}),
    ("connect my headphones", "SMART_HOME", {"command": "connect", "device": "headphones"})])
def test_a_thing_in_the_home_is_told(said, action, args):
    got, given = _act(said)
    assert got == action and {k: given.get(k) for k in args} == args


@pytest.mark.parametrize("said, action, args", [
    ("what does the error on my screen say", "SCREEN_READ_ANALYZE", {}), ("read my screen", "SCREEN_READ_ANALYZE", {}), ("what am i looking at", "SCREEN_READ_ANALYZE", {}),
    ("find the login button on the screen", "SCREEN_LOCATE", {"query": "login button"}), ("take a picture of the screen", "SCREENSHOT", {"region": "full"}),
    ("take a screenshot of the selected area", "SCREENSHOT", {"region": "area"}), ("take a screenshot and tell me what is on it", "SCREEN_READ_ANALYZE", {"text": "take a screenshot and tell me what is on it"}), ("move the mouse to 200 300", "MOUSE_CONTROL", {"action": "move", "x": 200, "y": 300}),
    ("move the mouse left fifty pixels", "MOUSE_CONTROL", {"direction": "left", "amount": 50}), ("page down", "MOUSE_CONTROL", {"action": "scroll", "direction": "down"}),
    ("double click", "GAZE_CLICK", {"double": True}), ("type hello there", "KEYBOARD", {"type": "hello there"}), ("next tab", "KEYBOARD", {"key": "ctrl+tab"}),
    ("reopen the closed tab", "KEYBOARD", {"key": "cmdorctrl+shift+t"}), ("close this tab", "KEYBOARD", {"key": "cmdorctrl+w"})])
def test_the_screen_the_pointer_and_the_keys(said, action, args):
    got, given = _act(said)
    assert got == action and {k: given.get(k) for k in args} == args


@pytest.mark.parametrize("said", ["just checking you can see my screen", "i spend too much time in front of a screen", "the mouse ran under the fridge"])
def test_talk_of_a_screen_or_a_mouse_stays_talk(said):
    assert _act(said)[0] == "CHAT"


@pytest.mark.parametrize("said, note", [("note: the gate is stuck", "the gate is stuck"), ("take notes: the gate is stuck", "the gate is stuck"), ("write a note: buy oats", "buy oats"), ("save a note: buy oats", "buy oats"), ("new note buy oats", "buy oats")])
def test_a_note_keeps_the_words_said(said, note):
    got, given = _act(said)
    assert got == ("NEW_NOTE" if said.startswith("new note") else "WRITE_NOTE") and given["text"] == note


@pytest.mark.parametrize("said, action", [
    ("Each uniform has a hat that costs $25 and a jacket that costs three times as much. How much does each uniform cost?", "CHAT"),
    ("I have an RTX 4090 at the moment. How much is the RTX 5090?", "WEB_SEARCH"),
    ("Calculate 12 + 16. Reply with only the number.", "CALCULATE"),
    ("You have no camera. Can you see the number on the physical monitor labelled Delta-03?", "CHAT"),
    ("what's on the monitor?", "SCREEN_READ_ANALYZE")])
def test_a_question_the_message_answers_is_not_looked_up(monkeypatch, said, action):
    """A word problem was searched for on the web, a sum with the form of its answer became a task, and a monitor somewhere else
    was read off this screen."""
    monkeypatch.setenv("ELI_OFFLINE", "0")
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == action
