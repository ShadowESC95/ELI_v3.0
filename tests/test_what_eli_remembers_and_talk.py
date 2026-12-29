"""Something to keep, to call back or to forget, and when it was said (eli/execution/routing/remembering.py); talk that is known to be talk
(eli/execution/routing/talk.py)."""
from __future__ import annotations

import pytest

from eli.execution.router_enhanced import route


def _routed(said):
    got = route(said)
    return got["action"], dict(got.get("args") or {})


@pytest.mark.parametrize("said, kept", [
    ("remember that my locker is 212", "my locker is 212"),
    ("save this: the spare key is under the mat", "the spare key is under the mat"),
    ("add this to your memory: the alarm needs a battery", "the alarm needs a battery"),
    ("put my shoe size, 44, in your memory", "my shoe size, 44,"),
    ("keep in mind that i work nights", "i work nights"),
    ("don't forget that my flight is on tuesday", "my flight is on tuesday"),
    ("make a mental note that the bins go out on thursday", "the bins go out on thursday"),
    ("i want you to remember that the gate sticks", "the gate sticks"),
    ("remember that in june we fly to the coast", "in june we fly to the coast"),
    ("save my locker is 212 please", "my locker is 212"),
    ("my locker is 212, keep that in mind", "my locker is 212"),
    ("my locker is 212, remember that", "my locker is 212"),
    ("my locker is 212. Don't forget it!", "my locker is 212"),
])
def test_something_to_keep_is_kept_in_its_own_words(said, kept):
    action, args = _routed(said)
    assert action == "MEMORY_STORE" and args["text"] == kept


@pytest.mark.parametrize("said", [
    "store cupboard staples are cheap", "she saved my life", "i will remember you", "you never remember anything", "don't forget your coat",
    "i keep forgetting her name", "the locker is on the left, i will keep that in mind", "she's right, we keep that in mind", "that reminds me of my granny", "a photographic memory", "the memory of that day stays with me",
])
def test_a_remark_keeps_nothing(said):
    assert _routed(said)[0] == "CHAT"


@pytest.mark.parametrize("said, sought", [
    ("remember the plumber?", "the plumber"),
    ("remember when we went to the coast", "when we went to the coast"),
    ("check your memory for anything about kites", "anything about kites"),
    ("look through your memories for the boiler", "the boiler"),
    ("do you know anything about my sister", "my sister"),
    ("what's my favourite colour", "favourite colour"),
    ("query neural archive", "recent memories"),
])
def test_what_is_called_back(said, sought):
    action, args = _routed(said)
    assert action == "MEMORY_RECALL" and args["query"] == sought


@pytest.mark.parametrize("said, action, args", [
    ("save this as a document: the list of kites", "DOC_GENERATE", {"text": "the list of kites"}),
    ("save your last answer as a pdf", "DOC_GENERATE", {"referent": "last_reply", "format": "pdf"}),
    ("save that as a pdf called spring kites", "DOC_GENERATE", {"referent": "last_reply", "title": "spring kites", "format": "pdf"}),
    ("save it as a word document", "DOC_GENERATE", {"referent": "last_reply", "format": "docx"}),
    ("save that as a note: buy glue", "WRITE_NOTE", {"text": "buy glue"}),
])
def test_a_thing_saved_somewhere_is_no_memory(said, action, args):
    assert _routed(said) == (action, args)
    assert _routed("save that under work")[0] == "CHAT"


def test_what_was_said_lately():
    assert _routed("show me our last 5 conversations") == ("MEMORY_RECALL", {"query": "recent", "limit": 5})
    assert _routed("what's our conversation history")[1]["query"] == "recent"
    assert _routed("what time did we start talking today") == ("MESSAGE_TIME_QUERY", {"which": "first", "scope": "today"})
    assert _routed("do you remember him?") == ("MEMORY_RECALL", {"query": "", "referent": "last_reply"})


@pytest.mark.parametrize("said, args", [
    ("forget that my locker is 212", {"query": "my locker is 212"}),
    ("remove all memories of the shed project", {"query": "the shed project"}),
    ("erase what you know about my old job", {"query": "my old job"}),
    ("confirm forget memories 3, 4", {"ids": [3, 4], "confirm": True}),
    ("confirm forget documents 7", {"document_ids": [7], "confirm": True}),
])
def test_what_is_forgotten(said, args):
    assert _routed(said) == ("MEMORY_FORGET", args)


@pytest.mark.parametrize("said", ["forget it", "forget it, never mind", "forget about it", "never forget where you came from", "i forgot my keys", "forgive and forget"])
def test_letting_it_drop_deletes_nothing(said):
    assert _routed(said)[0] == "CHAT"


@pytest.mark.parametrize("said, action", [
    ("how is your memory doing", "MEMORY_STATUS"), ("how many memories do you have", "MEMORY_STATUS"), ("my memory is terrible lately", "CHAT"),
    ("how do i improve my memory", "CHAT"), ("what is a memory leak", "CHAT"),
])
def test_eli_s_memory_and_the_user_s_own(said, action):
    assert _routed(said)[0] == action


@pytest.mark.parametrize("said, by", [
    ("good night mate", "chat.greeting"), ("are you ok", "chat.relational_concern"), ("do you like music", "chat.opinion_of_eli"),
    ("why are your dates all wrong", "chat.why_it_does"), ("what is with that long reply?", "chat.why_it_does"),
    ("do you ever get tired of me asking you the same kinds of questions over and over again?", "chat.long_question_guard"),
    ("explain the difference between a kite that flies on one line and a kite that flies on two?", "chat.long_question_guard"),
])
def test_talk_is_not_put_to_the_model_as_a_command(said, by):
    got = route(said)
    assert got["action"] == "CHAT" and got["confidence"] >= 0.85 and got["meta"]["matched_by"] == by


@pytest.mark.parametrize("said, args", [
    ("mute the sound please", {"direction": "mute"}), ("unmute", {"direction": "unmute"}), ("can you mute it", {"direction": "mute"}),
    ("turn it to max volume", {"level": 100, "percent": 100, "mode": "absolute", "direction": "set"}),
])
def test_the_sound_is_muted_and_turned_all_the_way(said, args):
    assert _routed(said) == ("VOLUME", args)


@pytest.mark.parametrize("said", ["mute swans are huge", "the film was on mute the whole time", "the full volume of the encyclopedia is out of print"])
def test_mute_as_a_word_mutes_nothing(said):
    assert _routed(said)[0] == "CHAT"


def test_one_command_said_two_ways_is_one_command():
    assert _routed("purge the stale context and update the active profile") == _routed("refresh your persona")
    assert _routed("mute it and pause the film")[1]["commands"] == ["mute it", "pause the film"]


def test_a_look_in_memory_is_for_what_it_goes_on_to_ask():
    got = route("search your memories and tell me the newest series that i am watching")
    assert got["action"] == "MEMORY_RECALL" and got["args"]["query"] == "the newest series that i am watching"
