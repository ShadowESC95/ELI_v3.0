"""Multi-command splitting: one utterance chaining several imperative commands runs each."""
from __future__ import annotations

import pytest

from eli.runtime.command_splitter import read_message, split_commands
from eli.execution.router_enhanced import route


@pytest.fixture(autouse=True)
def isolated_command_sequence_log(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_COMMAND_SEQUENCE_LOG", str(tmp_path / "seq.json"))


@pytest.mark.parametrize("text,n", [
    ("close steam and set an alarm for 7am", 2),
    ("open spotify then play vincents tale", 2),
    ("open spotify and get the news and close steam", 3),
])
def test_split_chained_commands(text, n):
    segs = split_commands(text)
    assert segs is not None and len(segs) == n
    assert all(s.strip() for s in segs)


@pytest.mark.parametrize("text", [
    "play tom and jerry",
    "open the file and folder manager",
    "set the volume and brightness",
    "who are you and who am i?",
    "close steam",
    "how are you today",
])
def test_does_not_oversplit(text):
    assert split_commands(text) is None


def test_router_routes_chain_to_multi_command():
    r = route("close steam and set an alarm for 7am")
    assert r["action"] == "MULTI_COMMAND"
    assert r["args"]["commands"] == ["close steam", "set an alarm for 7am"]


@pytest.mark.parametrize("text,expected", [
    ("close steam", "CLOSE_APP"),
    ("play tom and jerry", "PLAY_MEDIA"),
    ("who are you and who am i?", None),
])
def test_single_or_nonchain_not_multi(text, expected):
    a = route(text)["action"]
    assert a != "MULTI_COMMAND"
    if expected:
        assert a == expected


def test_executor_runs_each_command():
    from eli.execution.executor_enhanced import execute
    r = execute("MULTI_COMMAND", {"commands": ["what time is it", "what time is it"]})
    assert r["action"] == "MULTI_COMMAND"
    assert r["content"].count("•") == 2


def test_executor_empty_commands():
    from eli.execution.executor_enhanced import execute
    r = execute("MULTI_COMMAND", {"commands": []})
    assert r.get("fault") is False
    assert r.get("needs_input") is True


from eli.runtime import command_splitter as cs

COMPLAINT = ("took too long, you need to sort out a plan properly. And you did not open spotify or play any song "
             "just now, you need to stop lying to me and giving false task updates.")
NARRATIVE = ("Spotify received that stop signal, paused the track, but left the app window open because it "
             "wasn't told to quit, just to halt playback")


@pytest.mark.parametrize("sentence,tells", [
    ("ok, could you open spotify please", "open spotify please"),
    ("I'd like you to pause the music", "pause the music"),
    ("you can stop the music now", "stop the music now"),
    ("open nasa website", "open nasa website"),
    ("you did not open spotify", ""),
    ("And you did not open spotify or play any song just now", ""),
    ("half right, you did not actually play the album on youtube, you just played one song", ""),
    ("not quite, it's still too loud", ""),
    ("open spotify, you know the one", "open spotify, you know the one"),
    ("did you open spotify?", ""),
    ("why is nothing playing?", ""),
    ("it stopped again", ""),
    ("i think you should stop", ""),
    ("have you opened spotify", ""),
    ("look up the opening hours", "look up the opening hours"),
    ("look, open spotify", "open spotify"),
    ("have the summary ready by tomorrow", "have the summary ready by tomorrow"),
    ("does.not.exist", "does.not.exist"),
])
def test_an_instruction_is_told_from_a_statement_by_its_form(sentence, tells):
    assert cs.instruction(sentence) == tells


def test_sentences_are_split_at_their_ends_and_not_inside_a_title():
    assert cs.sentences("see, you can do it! open spotify") == ["see, you can do it!", "open spotify"]
    assert cs.sentences("play mr. brightside by the killers") == ["play mr. brightside by the killers"]
    assert cs.sentences("play order and chaos feat. red tamsin") == ["play order and chaos feat. red tamsin"]
    assert cs.sentences("this is great, play it again") == ["this is great,", "play it again"]
    assert cs.sentences("you did not open it - could you open spotify") == ["you did not open it", "could you open spotify"]
    whole = "Spotify received that stop signal, paused the track, but left the app window open"
    assert cs.sentences(whole) == [whole]
    assert cs.sentences("play salt in salt out, then pause it") == ["play salt in salt out, then pause it"]
    assert cs.sentences("that was great can you play some jazz") == ["that was great", "can you play some jazz"]
    assert cs.sentences("it stopped again please resume it") == ["it stopped again", "please resume it"]
    assert cs.sentences("can you play some jazz") == ["can you play some jazz"]
    assert cs.sentences("it stays quiet (i thought you could hear me?) Also, i know what time it is.") == [
        "it stays quiet (i thought you could hear me?)", "Also, i know what time it is."]
    assert cs.sentences('She said "go." Then she left.') == ['She said "go."', "Then she left."]


@pytest.mark.parametrize("text", ["wait, stop the music", "No, open firefox", "No. Open firefox",
                                  "actually, open firefox", "sorry, play some jazz", "nah, close spotify"])
def test_an_instruction_after_a_correction_or_a_second_thought_tells_eli_to_do_it(text):
    """"no", "wait", "actually", "sorry" in front of an instruction were not among what may stand
    there, and "No." was read as the number sign: the instruction was taken for talk."""
    assert cs.tells_eli_to_do(text)


@pytest.mark.parametrize("text", ["no", "oh no", "sorry I am late", "no, I said it was fine"])
def test_a_no_or_an_apology_on_its_own_tells_nothing(text):
    assert not cs.tells_eli_to_do(text)


def test_the_number_sign_still_holds_a_title_together():
    assert cs.sentences("play no. 5 by the band") == ["play no. 5 by the band"]
    assert cs.sentences("No. Open firefox") == ["No.", "Open firefox"]


def test_a_complaint_that_names_a_command_is_talk():
    got = route(COMPLAINT)
    assert got["action"] == "CHAT"
    from eli.runtime.shell_followup import asks_of_the_machine
    assert not asks_of_the_machine(COMPLAINT), "and no command follows the reply to it"


def test_the_command_at_the_end_of_a_complaint_is_the_one_thing_carried_out():
    got = route(COMPLAINT + " open nasa website")
    assert got["action"] == "CHAT" and got["meta"]["matched_by"] == "message.instructions_and_talk"
    plan = got["args"]["agreed"]
    assert plan["commands"] == ["open nasa website"] and plan["rest_of_message"] is True
    assert "stop lying" in plan["tasks"][0] and "nasa" not in plan["tasks"][0]


def test_a_command_after_a_remark_is_carried_out_and_the_remark_is_answered():
    plan = route("see, you can do it! open spotify")["args"]["agreed"]
    assert plan["commands"] == ["open spotify"] and plan["tasks"] == ["see, you can do it!"]


def test_a_question_one_reading_answers_runs_and_the_talk_beside_it_is_answered():
    """"Hey Eli, how are you? What day is today bud?" got the date line alone, and the greeting no answer."""
    plan = route("Hey Eli, how are you? What day is today bud?")["args"]["agreed"]
    assert plan["commands"] == ["What day is today bud?"] and plan["tasks"] == ["Hey Eli, how are you?"]
    assert route("you ok? what time is it?")["args"]["agreed"]["commands"] == ["what time is it?"]
    assert route("what day is it? thanks")["action"] == "DATE", "a thank-you asks for nothing"
    assert route("what day is it? we can get to the project later")["action"] == "DATE", "nor does a remark"


def test_what_remember_that_points_back_at_is_remembered_and_the_rest_is_answered():
    """"..., your memories/databases were a mess last spring haha. It is only one detail Eli, so yes - keep
    March 3rd as the boiler service day, remember that" got the memory system's counts, and nothing was stored."""
    got = route("No worries at all.. You were patchy, your memories/databases were a mess last spring "
                "haha. It is only one detail Eli, so yes - keep March 3rd as the boiler service day, remember that")
    plan = got["args"]["agreed"]
    assert plan["commands"] == ["remember that keep March 3rd as the boiler service day"]
    assert "last spring" in plan["tasks"][0] and "March" not in plan["tasks"][0]
    stored = route("my sister's name is Anna, remember that")
    assert stored["action"] == "MEMORY_STORE" and stored["args"]["text"] == "my sister's name is Anna"
    assert route("play some jazz, then pause it")["action"] != "MEMORY_STORE", "what it points at must be something said"


def test_a_verb_with_nothing_to_act_on_beside_talk_about_eli_is_said_to_eli():
    """"WHY ARE YOU STILL OPENING THINGS I NEVER ASKED FOR?! STOP!!" stopped the film in the browser."""
    got = route("WHY THE HELL ARE YOU STILL OPENING THINGS I NEVER ASKED FOR?! STOP!!")
    assert got["action"] == "CHAT" and not (got["args"].get("agreed") or {}).get("commands")
    assert route("ugh this song is awful. stop")["args"]["agreed"]["commands"] == ["stop"], "about the song: it stops"
    assert route("STOP!!")["action"] == "STOP_MEDIA"


def test_a_sentence_that_only_says_something_of_elis_memory_asks_for_no_report():
    for said in ("You were patchy, your memories/databases were a mess last spring haha.",
                 "your memories/databases were a mess last spring haha.", "I think your memories are fine",
                 "my notes from last week were stored twice, no big deal",
                 "COME ON, YOU SHOULD HAVE BEEN ABLE TO KEEP THAT BY YOURSELF. Your name day is the 3rd of May!"):
        assert route(said)["action"] not in ("EXPLAIN_MEMORY_RUNTIME", "MEMORY_STATUS")
    for asked in ("how does your memory system work internally?", "your memory database seems broken, show me the tables"):
        assert route(asked)["action"] == "EXPLAIN_MEMORY_RUNTIME"
    assert route("come on, open spotify")["action"] == "OPEN_APP", "it was a script to write, from 'code on, open spotify'"


def test_a_sentence_of_explanation_is_not_a_command_and_is_not_kept_as_an_offered_step():
    assert route(NARRATIVE)["action"] == "CHAT"
    from eli.runtime.pending_proposal import read_reply
    reply = ("Here is what happened:\n1. I sent the play command to Spotify. It started playing.\n"
             f"2. {NARRATIVE}.\nDo you want me to play it again?")
    assert all(item["kind"] != "action" or "Spotify received" not in item["command"]
               for item in read_reply(reply)["items"])


@pytest.mark.parametrize("text,action", [
    ("open spotify", "OPEN_APP"),
    ("can you open spotify", "OPEN_APP"),
    ("good. close youtube", "CLOSE_APP"),
    ("well done. vol up", "VOLUME"),
    ("you can stop the music now", "STOP_MEDIA"),
    ("pause the music for a second while i take this call", "PAUSE_MEDIA"),
    ("turn the volume up a bit please", "VOLUME"),
    ("whats playing?", "NOW_PLAYING"),
    ("stop", "STOP_MEDIA"),
    ("resume", "PLAY_MEDIA"),
    ("close spotify and resume browser", "MULTI_COMMAND"),
    ("play salt in salt out by kfr on spotify", "PLAY_MEDIA"),
])
def test_what_is_said_as_a_command_is_still_a_command(text, action):
    assert route(text)["action"] == action


def test_restart_is_the_machine_s_only_when_it_has_no_other_object():
    assert route("restart")["action"] == "OPEN_POWER_SETTINGS"
    assert route("restart the computer")["action"] == "OPEN_POWER_SETTINGS"
    assert route('restart "North & South"')["action"] != "OPEN_POWER_SETTINGS"


@pytest.mark.parametrize("text", [
    "Write a complete Python module implementing a binary search tree with insert, delete and search, with unit tests.",
    "write a function with add, remove and search",
    "make a class with read and write methods",
    "write a parser that can read and write csv",
])
def test_verbs_listed_inside_what_is_asked_for_are_not_instructions(text):
    assert split_commands(text) is None
    assert len(read_message(text, chains=True)) == 1


@pytest.mark.parametrize("text, parts", [
    ("open spotify and pause", ["open spotify", "pause"]),
    ("remind me to call mum and open spotify", ["remind me to call mum", "open spotify"]),
    ("set an alarm for 7am and open spotify", ["set an alarm for 7am", "open spotify"]),
])
def test_instructions_after_such_a_phrase_still_divide(text, parts):
    assert split_commands(text) == parts


def test_a_question_among_sentences_is_talk_not_an_instruction():
    """A question whose words a rule happened to match was carried out as a command."""
    from eli.runtime.command_splitter import read_message
    said = read_message("lovely weather today. seems the kettle is busy, who is that by the way?")
    assert said[-1]["tells"] == ""
    assert read_message("thanks for that. can you open the calculator?")[-1]["tells"] == "open the calculator?"
    assert read_message("nice one. play some jazz?")[-1]["tells"] == "play some jazz?"


@pytest.mark.parametrize("text, never", [
    ("Context: the red crate is not the blue crate. Note: the blue crate holds bolts and the red one "
     "holds nails. What does the blue crate hold? Reply with one word.", "WRITE_NOTE"),
    ("The shelf has three boxes. Oak = A1. Birch = B2. Note: Oak is not Birch. Which code belongs to Birch?",
     "WRITE_NOTE"),
    ("Use only the facts given. Rules: if switch A is ON and switch B is OFF, the lamp is GREEN; otherwise "
     "RED. Actual A=ON, B=ON. If B were OFF with A unchanged, what color is the lamp?", "SMART_HOME"),
    ("The list is long. The key is PLUM-7. Repeat exactly the key.", "REPEAT_MEDIA"),
    ("The transcript gives no dates for the meeting. Can you tell when it was held? YES or NO.", "TRANSCRIBE"),
])
def test_a_statement_among_other_sentences_is_not_carried_out(text, never):
    from eli.execution.router_enhanced import route
    out = route(text)
    agreed = (out.get("args") or {}).get("agreed") or {}
    assert out["action"] == "CHAT", out
    assert not agreed.get("commands"), agreed


@pytest.mark.parametrize("text, action", [
    ("note: buy oat milk. and bread", "WRITE_NOTE"),
    ("nice one. volume up", "VOLUME"),
    ("repeat", "REPEAT_MEDIA"),
    ("repeat this song", "REPEAT_MEDIA"),
    ("transcribe ~/recordings/standup.wav", "TRANSCRIBE"),
])
def test_the_command_forms_beside_them_still_run(text, action):
    from eli.execution.router_enhanced import route
    assert route(text)["action"] == action


@pytest.mark.parametrize("told", ["remember that the shed code is 4530.", "the shed code is 4530, remember that.", "the shed code is 4530, keep that in mind."])
def test_what_is_to_be_kept_and_then_work_on_files_is_one_task(told):
    """The copying was stored as part of what to remember, or left to the chat, and nothing was copied."""
    said = f"{told} Now copy the number of boxes from ~/kite/boxes.txt to ~/kite/count.txt"
    got = route(said)
    assert (got["action"], got["args"].get("goal")) == ("EXECUTE_GOAL", said)
    kept = route(told)
    assert (kept["action"], kept["args"]["text"]) == ("MEMORY_STORE", "the shed code is 4530")


@pytest.mark.parametrize("text", [
    "open my email and reply to Dana saying I will be there at noon",
    "open an email and respond to it",
    "open discord and tell Sam I will be late",
    "open gmail, write a message to Dana and send it",
    "open notepad and write a shopping list with eggs and milk",
    "open the settings and turn on dark mode",
    "reply to the last email from Dana and say I will be late",
    "write a poem about the sea and email it to Dana",
    "download the latest report and summarise it",
    "find my cv and attach it to an email to Priya",
    "find the invoice in my downloads, read it and tell me the total",
    "take a screenshot, read the text in it and put it in a note",
    "take a screenshot and save it in my documents",
])
def test_steps_that_go_by_one_another_are_one_task(text):
    """Only the app was opened, or nothing was done at all and the message was answered in the chat."""
    got = route(text)
    assert (got["action"], got["args"].get("goal")) == ("EXECUTE_GOAL", text)


@pytest.mark.parametrize("text, commands", [
    ("play some jazz and dim the lights", ["play some jazz", "dim the lights"]),
    ("read the screen and click the send button", ["read the screen", "click the send button"]),
    ("type hello there and press enter", ["type hello there", "press enter"]),
    ("play some jazz and email Dana that I will be late", ["play some jazz", "email Dana that I will be late"]),
    ("open spotify and play harbour lights", ["open spotify", "play harbour lights"]),
    ("remind me at 5 to call Sam and add milk to my shopping list", ["remind me at 5 to call Sam", "add milk to my shopping list"]),
])
def test_steps_that_stand_on_their_own_are_each_carried_out_at_once(text, commands):
    got = route(text)
    assert (got["action"], got["args"].get("commands")) == ("MULTI_COMMAND", commands)


@pytest.mark.parametrize("text, writes, after", [
    ("write a letter to the council and save it as a pdf", "write a letter to the council", ["save it as a pdf"]),
    ("write a letter to the council, save it as a pdf and open it", "write a letter to the council", ["save it as a pdf"]),
    ("tell me a joke and save it in a note", "tell me a joke", ["save it in a note"]),
    ("write a poem about the sea and copy it to the clipboard", "write a poem about the sea", ["copy it to the clipboard"]),
    ("write a haiku and store it", "write a haiku", ["store it"]),
])
def test_what_is_done_with_a_thing_waits_until_it_is_written(text, writes, after):
    """It was done first, to ELI's reply before: the letter that was saved was something else."""
    plan = route(text)["args"]["agreed"]
    assert (plan["commands"], plan["tasks"], plan["after"]) == ([], [writes], after)


@pytest.mark.parametrize("text, action", [
    ("nice one. save it as a pdf", "DOC_GENERATE"),
    ("look at my screen and tell me what is wrong", "SCREEN_READ_ANALYZE"),
    ("take a screenshot and tell me what is on it", "SCREEN_READ_ANALYZE"),
    ("write a poem about the sea and read it to me", "CHAT"),
    ("reply in French", "CHAT"), ("reply with one word", "CHAT"), ("fill me in on the news", "CHAT"),
    ("respond to this message: are you free on friday?", "CHAT"),
    ("forward planning is hard", "CHAT"), ("text me when you know", "CHAT"),
])
def test_what_is_no_task_does_not_become_one(text, action):
    assert route(text)["action"] == action
