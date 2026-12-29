"""Code asked for, solved, patched, shown and opened (routing/making.py), and the voice and tone ELI is given (routing/voices.py)."""
from __future__ import annotations

import pytest

from eli.execution.router_enhanced import route


def _act(said: str):
    routed = route(said)
    return routed["action"], routed.get("args") or {}


@pytest.mark.parametrize("said, action", [
    ("can you write me a python script that renames my photos", "GENERATE_SCRIPT"), ("code a snake game", "GENERATE_SCRIPT"), ("write a quicksort in go", "GENERATE_SCRIPT"),
    ("write a script for downloading youtube videos", "GENERATE_SCRIPT"), ("write a sql query to find duplicate rows", "GENERATE_SCRIPT"),
    ("scaffold a new python project for a parser", "GENERATE_PROJECT"), ("make me a project skeleton for a kite tracker", "GENERATE_PROJECT"),
    ("make fake data for customers", "DATA_FABRICATOR"), ("write a function that sorts a list and test it", "CODE_SOLVE"), ("implement a queue with unit tests", "CODE_SOLVE"),
    ("show me what you changed", "SHOW_DIFF"), ("can i see the diff", "SHOW_DIFF"), ("fix all of those errors please", "SELF_PATCH"), ("improve your own code", "SELF_IMPROVE"),
    ("how did you fix that", "EXAMINE_CODE")])
def test_code_is_made_solved_patched_and_shown(said, action):
    assert _act(said)[0] == action


@pytest.mark.parametrize("said", [
    "write a script for the school play", "write a podcast script about bees", "write me a letter about my new app", "make sense of the code", "you did not write the script",
    "i wrote a python script yesterday", "create a class for beginners yoga", "make dinner with fish", "how do you fix a puncture", "apply the plaster to the wall",
    "improve my essay about code"])
def test_what_only_sounds_like_code_is_talk(said):
    assert _act(said)[0] == "CHAT"


def test_a_script_says_its_language_and_two_files_are_compared():
    assert _act("write a bash script that prints the date")[1]["language"] == "bash"
    assert _act("show me the changes between a.py and b.py") == ("SHOW_DIFF", {"paths": ["a.py", "b.py"]})
    assert _act("reject candidates 2 and 5") == ("APPROVE_CANDIDATE", {"candidate_ids": [2, 5], "decision": "decline"})
    assert _act("open ~/kite/gate.py in vs code") == ("OPEN_APP", {"name": "vs code", "file": "~/kite/gate.py"})
    assert _act("open ~/kite/gate.py in the editor") == ("OPEN_IN_IDE", {"path": "~/kite/gate.py"})


@pytest.mark.parametrize("said, tone", [
    ("be comedic", "comedic"), ("could you be more playful please", "playful"), ("use a deadpan tone", "deadpan"), ("talk to me like a professional", "professional")])
def test_a_tone_is_set(said, tone):
    assert _act(said) == ("SET_TONE", {"tone": tone})


@pytest.mark.parametrize("said", ["be yourself", "back to normal please", "drop the act", "be less formal", "stop being sarcastic"])
def test_a_tone_is_dropped(said):
    assert _act(said)[0] == "CLEAR_TONE"


@pytest.mark.parametrize("said", ["talk to me about calm waters", "are you back to normal yet?", "i am not sad", "be careful", "use the formal entrance", "my voice is gone today", "listen, i need to tell you something"])
def test_what_only_holds_a_tone_or_a_voice_is_talk(said):
    assert _act(said)[0] == "CHAT"


@pytest.mark.parametrize("said, action, args", [
    ("create a voice called Nova from clip.mp4", "CREATE_VOICE", {"name": "Nova", "file": "clip.mp4"}), ("make a voice that sounds like me", "CREATE_VOICE", {}),
    ("make me a voice called Atlas, slow and deep", "DESIGN_VOICE", {"name": "Atlas", "pitch": -2.0, "speed": 0.9}), ("design a deep calm voice", "DESIGN_VOICE", {"pitch": -2.0}),
    ("get a new voice", "DOWNLOAD_VOICE", {}), ("install bf_emma", "DOWNLOAD_VOICE", {}), ("use a female voice", "SET_VOICE", {}), ("listen for 10 seconds", "LISTEN_FOR_COMMAND", {"timeout": 10.0})])
def test_a_voice_is_made_fetched_and_put_on(said, action, args):
    got, given = _act(said)
    assert got == action and {k: given.get(k) for k in args} == args
