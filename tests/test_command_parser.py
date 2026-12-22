"""The command language (eli/execution/routing/command_parser.py): a sentence read by its form.

The parser runs twice in the router: a strict pass ahead of the rules, for commands whose object is
an atom, and a lenient pass after them, for what no rule took. The tests hold it to three things:
it must not change what the rules already route (the catalogue's own phrases and the eval corpus
are the yardstick), it must take the paraphrases the rules miss, and its vocabulary must be the
catalogue's."""
from __future__ import annotations

import os
import time
from functools import lru_cache

import pytest

os.environ.setdefault("ELI_HEADLESS", "1")

from eli.execution.routing import command_parser as cp
from eli.execution.router_enhanced import route


# ── the atoms ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said, digits", [
    ("five minutes", "5 minutes"),
    ("twenty five minutes", "25 minutes"),
    ("twenty-five minutes", "25 minutes"),
    ("a hundred seconds", "100 seconds"),
    ("half an hour", "30 minutes"),
    ("an hour and a half", "90 minutes"),
    ("quarter of an hour", "15 minutes"),
    ("an hour", "1 hour"),
    ("a couple of minutes", "2 minutes"),
])
def test_numbers_said_in_words_are_read_as_digits(said, digits):
    assert cp.in_digits(said) == digits


@pytest.mark.parametrize("said, seconds", [
    ("10 minutes", 600),
    ("1 hour 30 minutes", 5400),          # the rules took the first part only
    ("two and a half hours", 9000),
    ("45 seconds", 45),
    ("1h", 3600),
    ("a timer", None),
])
def test_a_duration_is_the_sum_of_its_parts(said, seconds):
    assert cp.duration_seconds(said) == seconds


@pytest.mark.parametrize("said, when", [
    ("7am", "07:00"),
    ("7:30pm", "19:30"),                   # the rules dropped the pm
    ("half past six", "06:30"),
    ("quarter to seven", "06:45"),
    ("at 6 o'clock", "06:00"),
    ("noon", "12:00"),
    ("midnight", "00:00"),
    ("soon", None),
])
def test_a_time_of_day_is_read_as_the_agenda_reads_it(said, when):
    assert cp.clock_time(said) == when


# ── the form of a command ────────────────────────────────────────────────────────────────────────
def test_what_stands_in_front_of_a_command_is_passed_over():
    cmd = cp.read("ok, could you please fire up spotify for me")
    assert cmd is not None
    assert (cmd.verb, cmd.said, cmd.object) == ("open", "fire up", "spotify")


def test_a_said_form_may_be_several_verbs_and_the_frames_decide():
    cmd = cp.read("start a timer for twenty minutes")
    assert cmd is not None and set(cmd.verbs) == {"open", "set"}


def test_a_question_or_a_statement_is_not_a_command():
    assert cp.read("did you open spotify?") is None
    assert cp.read("it stopped playing") is None
    assert cp.read("what's the weather like in paris") is None


def test_the_particle_of_a_phrasal_verb_may_follow_its_object():
    cmd = cp.read("turn it down a bit")
    assert cmd is not None and cmd.verb == "turn down" and cmd.object == "it a bit"


# ── the vocabulary is the catalogue's ────────────────────────────────────────────────────────────
def test_every_frame_names_a_real_action_and_its_verb_is_the_catalogue_s():
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    from eli.execution.route_contracts import _same_word
    from eli.tools.registry.capabilities_doc import _C
    for frame in cp.FRAMES:
        assert frame.action in SUPPORTED_ACTIONS, frame
        first_words = {p.strip("“”\"' ").lower().split()[0] for p in _C[frame.action][2]
                       if p.strip("“”\"' ") and not p.strip("“”\"' ").startswith("(")}
        catalogue_verb = cp.SAID_FOR[frame.verb][0].split()[0]
        assert any(_same_word(catalogue_verb, w) for w in first_words) or frame.verb in ("wake", "turn up", "turn down"), \
            (frame.name, catalogue_verb, first_words)


def test_a_literal_names_its_action_in_the_action_s_own_words():
    lits = cp.literals()
    assert lits["stop the pomodoro"] == "POMODORO_STOP"
    assert lits["show my habits"] == "HABIT_STATUS"
    assert lits["give me my briefing"] == "MORNING_REPORT"
    # an example inside a phrase is not the action
    assert "more on the transformer story" not in lits
    assert "go deeper into hubble" not in lits
    # explicit-only and internal actions are never literals by their phrases, only by a saying their entry declares
    assert "clear chat history" not in lits and "patch yourself" not in lits
    assert lits["learn how i speak"] == "TRAIN_VOICE" and lits["catch me up"] == "NEWS_FETCH"
    assert all(a != "CHAT" for a in lits.values())


# ── what the rules already route is left as it was ───────────────────────────────────────────────
def _without_parser(monkeypatch):
    import eli.execution.router_enhanced as rh
    monkeypatch.setattr(rh, "_ELI_ROUTE_PRIORITY_STAGES",
                        tuple(s for s in rh._ELI_ROUTE_PRIORITY_STAGES if s[0] != "parser"))
    monkeypatch.setattr(rh, "INTENT_STAGES_TAIL", tuple(s for s in rh.INTENT_STAGES_TAIL if s[0] != "command_parser_tail"))


@lru_cache(maxsize=None)
def _routed(phrase: str) -> dict:
    """The route with the parser in place, once per phrase for the whole module."""
    return route(phrase)


def _catalogue_phrases():
    from eli.tools.registry.capabilities_doc import _C
    for action, (_cat, _desc, phrases) in _C.items():
        for p in phrases:
            p = p.strip("“”\"' ")
            if p and not p.startswith("(") and "“" not in p and "”" not in p:
                yield action, p


# The three the parser reads otherwise, each for the better: the catalogue's phrase for OPEN_IDE
# is OPEN_IDE, not an IDE opened on an empty path; "status" is the catalogue's phrase for
# GET_STATUS, not a fragment to drop; "start a timer for twenty minutes" is a timer, not an app.
_READ_BETTER = {
    "open the IDE": "OPEN_IDE",
    "status": "GET_STATUS",
    # the catalogue's phrases for the active window; a rule made them MINIMIZE_APP of an app named "this"
    "minimise the window": "MINIMISE_WINDOW",
    "minimise this": "MINIMISE_WINDOW",
    "minimize this window": "MINIMIZE_WINDOW",
    "open the file manager": "OPEN_FILE_SYSTEM",       # the same action; the parser says its folder (~)
    "start a new chat": "CLEAR_CHAT_HISTORY",          # one of ELI's tasks, not an app called "a new chat"
    "read the text in image.jpg": "OCR_IMAGE",         # the text in it read, not the picture described
}


def test_the_rules_route_the_catalogue_s_phrases_as_before(monkeypatch):
    with_parser = {p: _routed(p) for _a, p in _catalogue_phrases()}
    _without_parser(monkeypatch)
    for _a, p in _catalogue_phrases():
        before = route(p)
        after = with_parser[p]
        if before.get("action") in ("CHAT", None):
            continue                      # the parser may only add where the rules had nothing
        if p in _READ_BETTER:
            assert after["action"] == _READ_BETTER[p]
            continue
        assert (after["action"], after.get("args")) == (before["action"], before.get("args")), p


def test_the_parser_only_adds_where_the_rules_had_nothing():
    gained = [p for a, p in _catalogue_phrases()
              if str((_routed(p).get("meta") or {}).get("matched_by") or "").startswith("parser.")
              and (_routed(p).get("meta") or {}).get("matched_by") != "parser.talk"]
    # the catalogue phrases the rules did not route and the parser now does
    for p in ("stop the pomodoro", "show my habits", "give me my briefing", "go back a song", "audit your identity",
              "refresh my user info", "explain your cognition runtime"):
        assert p in gained, p
    # the same command: the catalogue's action or another name of it (MINIMISE_APP, MINIMIZE_APP and HIDE_APP
    # are one handler)
    from eli.execution.effectors.registry import get as handler
    assert all(handler(_routed(p)["action"]) is handler(a) for a, p in _catalogue_phrases() if p in gained), \
        [(a, p, _routed(p)["action"]) for a, p in _catalogue_phrases()
         if p in gained and handler(_routed(p)["action"]) is not handler(a)]


# ── what the parser takes that the rules missed ──────────────────────────────────────────────────
@pytest.mark.parametrize("said, action, args", [
    ("can you fire up spotify", "OPEN_APP", {"name": "spotify"}),
    ("pull up github.com", "OPEN_URL", {"url": "https://github.com"}),
    ("i want you to open the file manager", "OPEN_FILE_SYSTEM", {"path": "~"}),
    ("go ahead and launch the terminal", "OPEN_APP", {"name": "terminal"}),
    ("shut firefox", "CLOSE_APP", {"name": "firefox"}),
    ("put on some jazz on spotify", "PLAY_MEDIA", {"query": "jazz", "target": "spotify"}),
    ("skip this track", "NEXT_MEDIA", {}),
    ("go back a track", "PREVIOUS_MEDIA", {}),
    ("jot down that the meeting moved to friday", "WRITE_NOTE", {"text": "the meeting moved to friday"}),
    ("set a timer for five minutes", "SET_TIMER", {"duration": 300}),
    ("start a timer for twenty minutes", "SET_TIMER", {"duration": 1200}),
    ("set a timer for 1 hour 30 minutes", "SET_TIMER", {"duration": 5400}),
    ("wake me at 7am", "SET_ALARM", {"time": "07:00"}),
    ("set an alarm for half past six", "SET_ALARM", {"time": "06:30"}),
    ("could you turn it down a bit", "VOLUME", {"direction": "down"}),
    ("grab a screenshot of the screen", "SCREENSHOT", {"region": "full"}),
])
def test_a_command_said_another_way_is_the_same_command(said, action, args):
    got = route(said)
    assert got["action"] == action, got
    for key, value in args.items():
        assert got["args"].get(key) == value, got
    assert str((got.get("meta") or {}).get("matched_by") or "").startswith("parser.")


@pytest.mark.parametrize("said", [
    "take a screenshot of the left half",      # a region the rules read
    "open github.com in firefox",              # a browser the rules read
    "go to sleep",                             # "go to" opens an address, not a thing
    "shut up",
    "shut the fuck up eli..",                  # "shut … up" is "be quiet" wherever its particle stands
    "shut your mouth up",
    "hold on a sec",
    "back up my files",
    "raise the roof",
    "start with the outline",
])
def test_what_is_not_a_command_of_the_language_is_left_to_the_rules(said):
    assert not str((route(said).get("meta") or {}).get("matched_by") or "").startswith("parser.")


# ── an app is opened only when the sentence names one ───────────────────────────────────────────
@pytest.mark.parametrize("said", [
    "open with a short story about a lighthouse",
    "launch into the history of the printing press",
    "run me through how a bill becomes law",
    "open each of those findings",
    "start with the basics of how rivers form",
])
def test_a_sentence_that_names_nothing_opens_and_runs_nothing(said):
    """The rules that open an app by any name, and the one that runs "run <anything>" as a shell
    command, each had their own test of a name, and none was the language's: these sentences opened
    an app called "with a short story about a lighthouse" and ran `me through how a bill becomes
    law`."""
    assert cp.app_to_open(said) is None
    assert route(said).get("action") not in {"OPEN_APP", "SHELL_EXEC"}, said


@pytest.mark.parametrize("said, name", [
    ("open spotify", "spotify"),
    ("open up spotify", "spotify"),
    ("open the gimp app", "gimp"),
    ("open firefox in a new window", "firefox"),
    ("launch steam", "steam"),
])
def test_the_app_a_sentence_names_is_the_one_opened(said, name):
    assert cp.app_to_open(said) == name
    r = route(said)
    assert r.get("action") == "OPEN_APP" and str(r["args"].get("name")).lower() in {name, "steam"}, r


def test_a_command_is_run_when_one_is_named(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: "/usr/bin/" + name if name == "a-tool" else None)
    assert route("run the command echo hi")["args"]["cmd"] == "echo hi"
    assert route("run a-tool on the notes")["args"]["cmd"] == "a-tool on the notes"
    assert route("run me through it")["action"] != "SHELL_EXEC"
    assert route("run nothing-here on the notes")["action"] != "SHELL_EXEC"


@pytest.mark.parametrize("said, line", [
    ("run the command: ls -la", "ls -la"),
    ("run the df command", "df"),
    ("run git log and tell me what changed", "git log"),
    ("run ls; find . -name x", "ls; find . -name x"),
    ("run echo 'open this, close that'", "echo 'open this, close that'"),
    ("run `git log, then show`", "git log, then show"),
    ("run the rm command on it", ""),
    ("run rm on it", ""),
    ("run the last command", ""),
    ("run steam", ""),
])
def test_the_line_a_sentence_tells_eli_to_run(said, line):
    """The words after the line were run as part of it, and "the command: ls -la" ran `the : ls -la`."""
    assert cp.shell_line(said) == line


def test_a_program_no_app_starts_is_a_command(monkeypatch):
    from eli.system import portable_app_control as pac
    monkeypatch.setattr(pac, "iter_installed_apps", lambda: [pac.AppCandidate("Paint", command=["/usr/bin/a-paint"])])
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: "/usr/bin/" + name)
    assert cp.shell_line("run a-tool") == "a-tool" and not cp.shell_line("run a-paint")
    monkeypatch.setattr(pac, "iter_installed_apps", lambda: [])
    assert not cp.shell_line("run a-tool"), "which apps are installed is not known"


# ── a task said in one message ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said", [
    "read north.txt, south.txt and yard.txt in ~/stock and write the total number of crates to total.txt",
    "find the code of the birch gate in the files in ~/notes and write only that code to ~/notes/code.txt",
    "run ~/kite/cost.py, repair it so that it writes the price times the count to cost.txt, and run it again",
    "list the files in ~/kite and delete the empty ones",
    "find my notes about the garden and open them",
    "delete every .tmp file in ~/kite, in its subfolders too",
    "could you sort the photos in ~/pictures/trip into folders by month",
])
def test_what_goes_by_what_is_found_first_is_one_task(said):
    """Only its first part was done: one file was read and nothing written, the folder was listed and nothing deleted."""
    r = route(said)
    assert (r["action"], r["args"]["goal"]) == ("EXECUTE_GOAL", said)


@pytest.mark.parametrize("said", [
    "using the files in ~/kite, work out how many crates are left and write that number to ~/kite/left.txt",
    "from the logs in ~/kite, figure out which van came last and write its name to ~/kite/last.txt",
    "the prices in ~/kite/list.txt are in pence. Calculate the total in pounds and write it to ~/kite/total.txt",
    "with ~/kite/menu.txt, draft a short note for the kitchen in ~/kite/note.txt",
])
def test_an_instruction_after_what_sets_it_up_is_a_task(said):
    """A phrase saying what to use, or a sentence setting the work up, stood in front of the instruction: the message
    was answered in the chat and nothing was written."""
    r = route(said)
    assert (r["action"], r["args"]["goal"]) == ("EXECUTE_GOAL", said)


@pytest.mark.parametrize("said", [
    "the prices in ~/kite/list.txt are in pence",
    "in my view, ~/kite is a mess",
    "using ~/kite for the photos was a mistake",
])
def test_what_only_names_a_folder_is_no_task(said):
    assert route(said)["action"] == "CHAT"


@pytest.mark.parametrize("said, action", [
    ("open firefox and play some jazz", "MULTI_COMMAND"),
    ("check the time and set an alarm for 7am", "MULTI_COMMAND"),
    ("read ~/notes/a.txt and tell me what it says", "READ_FILE"),
    ("write a story about a dog and a cat and make it long", "CHAT"),
    ("explain recursion and write an example", "CHAT"),
    ("summarise our talks of last week. dates too. then tell me what you found most interesting", "CHAT"),
    ("i want you to read the files and tell me what this is! stop guessing and read them", "CHAT"),
    ("do not delete anything in ~/kite", "CHAT"),
    ("what is in ~/kite?", "CHAT"),
])
def test_what_needs_nothing_found_first_stays_what_it_was(said, action):
    assert route(said)["action"] == action


# ── a pronoun stands for what the last command was about ────────────────────────────────────────
def test_a_pronoun_is_what_the_last_command_was_about():
    from eli.kernel.request_context import turn_facts_var
    token = turn_facts_var.set({"request_id": "t", "last_command": {
        "action": "OPEN_APP", "args": {"name": "firefox", "target": "firefox"}, "ts": time.time()}})
    try:
        closed = route("close it")
        assert (closed["action"], closed["args"].get("name")) == ("CLOSE_APP", "firefox")
        again = route("open it again")
        assert (again["action"], again["args"].get("name")) == ("OPEN_APP", "firefox")
    finally:
        turn_facts_var.reset(token)


def test_without_a_last_command_a_pronoun_is_left_to_the_rules():
    from eli.kernel.request_context import turn_facts_var
    token = turn_facts_var.set({"request_id": "t"})
    try:
        assert not str((route("close it").get("meta") or {}).get("matched_by") or "").startswith("parser.")
    finally:
        turn_facts_var.reset(token)


def test_a_last_command_too_old_to_mean_it_is_not_used():
    from eli.kernel.request_context import turn_facts_var
    token = turn_facts_var.set({"request_id": "t", "last_command": {
        "action": "OPEN_APP", "args": {"name": "firefox"}, "ts": time.time() - 7 * 86400}})
    try:
        assert cp.last_object() == ""
    finally:
        turn_facts_var.reset(token)


# ── what "it" and "that folder" point back at ───────────────────────────────────────────────────
def test_it_and_that_folder_are_the_place_the_last_command_opened(tmp_path):
    """"list it" after a folder was opened listed <working directory>/it, and "summarise what that folder
    contains" dumped old messages from memory."""
    from eli.kernel.request_context import turn_facts_var
    token = turn_facts_var.set({"request_id": "t", "last_command": {
        "action": "OPEN_FILE_SYSTEM", "args": {"path": str(tmp_path)}, "ts": time.time()}})
    try:
        listed = route("list it")
        assert (listed["action"], listed["args"].get("path")) == ("LIST_DIR", str(tmp_path))
        summed = route("can you summarise what that folder contains")
        assert (summed["action"], summed["args"].get("path")) == ("SUMMARIZE_FILE", str(tmp_path))
    finally:
        turn_facts_var.reset(token)


def test_with_nothing_opened_it_is_not_a_path():
    from eli.kernel.request_context import turn_facts_var
    token = turn_facts_var.set({"request_id": "t"})
    try:
        assert (route("list it").get("args") or {}).get("path") != "it"
        assert route("can you summarise what that folder contains")["action"] != "MEMORY_RECALL"
    finally:
        turn_facts_var.reset(token)


# ── the volume, said by its noun ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said,args", [
    ("vol down 10%", {"direction": "down", "delta": 10}),     # the number was dropped: a fixed 15
    ("vol 60%", {"level": 60, "mode": "absolute"}),           # every absolute rule needed "volume"
    ("vol up 8%", {"direction": "up", "delta": 8}),
    ("volume 60%", {"level": 60, "mode": "absolute"}),
    ("set the volume to 40 percent", {"level": 40, "mode": "absolute"}),
    ("volume to fifty", {"level": 50, "mode": "absolute"}),
    ("volume max", {"level": 100, "mode": "absolute"}),
    ("turn up the volume by 20", {"direction": "up", "delta": 20}),
    ("louder", {"direction": "up"}),
])
def test_the_volume_is_read_by_one_grammar(said, args):
    got = route(said)
    assert got["action"] == "VOLUME", got
    assert {k: got["args"].get(k) for k in args} == args, got


def test_a_step_not_said_is_the_effectors_own():
    """The router set 15 and the effector 10: with no number said the route names none."""
    assert "delta" not in route("volume down")["args"] and "delta" not in route("vol up")["args"]
    assert route("lower the price of milk")["action"] != "VOLUME"


@pytest.mark.parametrize("asked", ["current volume?", "what's the vol at", "how loud is it", "what is the volume",
                                   "volume level"])
def test_asking_what_the_volume_is_reads_it(asked):
    """"current volume?" went to chat, which guessed; the effector reads the level back."""
    got = route(asked)
    assert (got["action"], got["args"].get("direction")) == ("VOLUME", "get"), got


def test_this_folder_and_these_files_are_read_from_what_was_just_listed(tmp_path):
    from eli.kernel.request_context import turn_facts_var
    (tmp_path / "notes.txt").write_text("x")
    papers = tmp_path / "papers"
    papers.mkdir()
    (papers / "a.pdf").write_bytes(b"%PDF")
    for folder, action, key in ((tmp_path, "SUMMARIZE_FILE", "path"), (papers, "ANALYZE_PDF_FOLDER", "folder")):
        token = turn_facts_var.set({"request_id": "t", "last_command": {
            "action": "LIST_DIR", "args": {"path": str(folder)}, "ts": time.time()}})
        try:
            for said in ("read this folder", "analyse these files"):
                got = route(said)
                assert (got["action"], got["args"].get(key)) == (action, str(folder)), (said, got)
        finally:
            turn_facts_var.reset(token)


def test_it_is_the_place_the_executor_found_and_a_recall_does_not_replace_it(tmp_path, monkeypatch):
    """The last command kept the words it was asked with ("my project folder"), not the folder the
    executor found, so "list it" next had nothing to list; a memory recall in between replaced it."""
    import eli.kernel.request_context as rc
    from eli.execution.executor_enhanced import execute
    from eli.execution.routing.command_parser import place_referred_to
    from eli.kernel.engine import CognitiveEngine
    eng = CognitiveEngine()
    found = tmp_path / "projects" / "garden-planner"
    found.mkdir(parents=True)
    said = []

    def _first_turn(user_input, **k):
        eng._last_command_action = {"action": "LIST_DIR", "args": {"path": "my project folder"}, "ts": time.time(),
                                    "request_id": rc.turn_facts_var.get()["request_id"]}
        return execute("LIST_DIR", {"path": str(found)})     # what the executor resolved it to

    def _next_turn(user_input, **k):
        said.append(place_referred_to("it"))
        return {"ok": True, "content": "ok"}

    monkeypatch.setattr(eng, "_process_impl", _first_turn)
    eng.process("list my project folder")
    assert eng._last_command_action["acted_on"] == {"path": str(found)}
    monkeypatch.setattr(eng, "_process_impl", _next_turn)
    eng.process("list it")
    assert said == [str(found)]
    assert not CognitiveEngine._kept_as_last_command("MEMORY_RECALL")
    assert not CognitiveEngine._kept_as_last_command("CHAT")
    assert CognitiveEngine._kept_as_last_command("OPEN_FILE_SYSTEM")


def test_a_correction_with_an_adverb_in_its_lead_is_still_a_correction():
    """"i clearly meant ~/notes" was not read as a correction: the lead allowed nothing between "i"
    and "meant", so the whole sentence was taken as what was named."""
    from eli.runtime.command_splitter import correction, without_correction_lead
    assert correction("i clearly meant ~/notes") == "~/notes"
    assert correction("no, i obviously said the other one") == "the other one"
    assert without_correction_lead("i meant the second file") == "the second file"
    assert correction("i really like this song") == ""


@pytest.mark.parametrize("said", ["yes, not no", "not now", "no not that", "the not one"])
def test_a_word_of_grammar_is_never_read_as_a_misspelt_command(said):
    """"yes, not no" was read as a misspelt "note" and wrote a note; "not now" stored a memory."""
    from eli.execution.router_enhanced import route
    from eli.runtime.command_splitter import misspelt_commands
    assert all(fixed not in ("note", "now", "no") for _r, fixed in misspelt_commands(said))
    assert route(said)["action"] not in ("WRITE_NOTE", "MEMORY_STORE")


def test_a_command_word_with_a_letter_wrong_is_still_read():
    from eli.runtime.command_splitter import misspelt_commands
    assert ("vol down", "down") in misspelt_commands("vol don")


# ── talk ─────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said, why", [
    ("it rained all afternoon here", "a statement"),
    ("i think the second chapter was the best one", "a statement"),
    ("you did not actually play the whole album, you just played one song from it", "a statement"),
    ("half right, you did not actually play the album, you only played one song from it", "a complaint"),
    ("good morning", "a greeting"),
    ("here's the reply from the other assistant --> it says the plan is fine\nand nothing else\nthanks",
     "a reaction to what was supplied"),
])
def test_a_message_that_asks_nothing_and_tells_nothing_is_talk(said, why):
    assert cp.talk(said) == why


@pytest.mark.parametrize("said", [
    "play some jazz",                            # an instruction
    "could you open the notes app",              # a request by its frame
    "you add it to the calendar!",               # ELI told what to do, its subject said
    "you need to analyse the failures and start fixing them",
    "what time is it",                           # a question, said without a question mark
    "is the lamp on?",
    "the meeting is at 8",                       # a time named: the agenda reads it
    "no you are wrong, check again",             # a re-check asked for
    "vol up",                                    # command words only
])
def test_an_instruction_a_question_a_time_or_a_recheck_is_not_talk(said):
    assert cp.talk(said) == ""


def test_talk_never_takes_a_catalogue_phrase_the_rules_carry_out(monkeypatch):
    """Talk is read on what the rules left to chat: a catalogue phrase it takes goes to chat without it."""
    talked = [p for _a, p in _catalogue_phrases() if (_routed(p).get("meta") or {}).get("matched_by") == "parser.talk"]
    monkeypatch.setattr(cp, "talk", lambda text: "")
    for p in talked:
        assert route(p)["action"] == "CHAT", p


def test_talk_is_read_on_what_the_rules_leave_to_chat_and_before_a_misspelling_is_guessed():
    """Talk yields to every rule ("what's new?" is the news, "thanks" has its own route) and takes what
    they leave to chat, before the guess that a word was misspelt: "cheers mate" was muted as "cheers mute"."""
    for said in ("half right, you did not actually play the album, you only played one song from it", "cheers mate"):
        r = route(said)
        assert (r["action"], r["meta"]["matched_by"]) == ("CHAT", "parser.talk"), (said, r)


def test_a_reply_to_something_eli_left_open_is_not_talk(monkeypatch):
    """With an offer open, "that sounds fine" may be its answer: the pending readers read it."""
    import eli.runtime.pending_proposal as pp
    monkeypatch.setattr(pp, "get_follow_up", lambda: {"command": "open the notes app", "offer": True})
    assert cp.talk("that sounds fine to me") == ""
    monkeypatch.setattr(pp, "get_follow_up", lambda: None)
    assert cp.talk("that sounds fine to me") == "a statement"


def test_a_view_is_asked_of_supplied_text_and_a_mention_of_a_response_is_not_one():
    assert cp.reacts_to_supplied("what do you think of this reply from the other assistant")
    assert cp.reacts_to_supplied("here is its answer --> the plan is fine\nsee above\nok")
    assert not cp.reacts_to_supplied("empty response from the model")


def test_a_catalogue_phrase_said_as_a_question_names_its_action():
    """Only a control contract after routing reached this phrase; the catalogue literal reads it now."""
    assert route("what is the latest image status")["action"] == "IMAGE_STATUS"


def test_a_short_nudge_to_go_on_is_read_and_a_fresh_question_is_not():
    for said in ("go deeper", "tell me more", "elaborate", "be more in depth"):
        assert cp.is_identity_depth_followup(said), said
    assert not cp.is_identity_depth_followup("give me an in depth answer about the history of the river trade")
    assert not cp.is_identity_depth_followup("explain all your reasoning modes in depth")


def test_the_command_language_reads_every_message_before_any_rule():
    """The parser's sure pass ran inside the core router, after forty earlier stages had read the words. It now
    reads first, behind only the stages that need the conversation's state (an open confirmation, a linked
    page); its verb frames still read after the rules."""
    import eli.execution.router_enhanced as rh
    names = [n for n, _ in rh._ELI_ROUTE_PRIORITY_STAGES]
    assert "parser" in names and names.index("parser") < names.index("mcp_explicit")
    assert names.index("parser") > names.index("pending_proposal_confirm")
    assert route("open https://example.com")["meta"]["priority_pipeline_stage"] == "parser"


def test_a_catalogue_phrase_said_whole_names_its_own_action_and_keeps_the_rules_arguments():
    """A rule took "minimise the window" to MINIMIZE_APP of an app called "the window" and "tell me the time"
    to TIME; the phrase's own action stands. Where the rule names the same action it keeps what it read."""
    r = route("tell me the time")
    assert r["action"] == "GET_TIME" and r["meta"]["priority_pipeline_stage"] == "catalogue_phrase"
    assert route("minimise the window")["action"] == "MINIMISE_WINDOW"
    mouse = route("move the mouse up")
    assert mouse["action"] == "MOUSE_CONTROL" and mouse["args"].get("direction") == "up"


def test_a_question_for_a_report_names_the_thing_it_wants_and_a_yes_no_question_is_a_view():
    """The engine's shortcuts answered these from their own word lists; the report actions now declare the
    things they report (the registry's `reports`), and the parser reads a question asking for one."""
    from eli.execution.router_enhanced import route
    nick = route("what's my nickname") or {}
    assert nick.get("action") == "USER_IDENTITY_SUMMARY"
    for text in ("what do your memories contain", "what's in the memories", "tell me everything from your memory"):
        held = route(text) or {}
        assert held.get("action") == "MEMORY_STATUS" and held["args"]["memory_scope"] == "contents", text
    assert (route("do your memories ever fade?") or {}).get("action") != "MEMORY_STATUS"
    for text in ("how many conversation turns are stored", "what is the total number of memories"):
        counted = route(text) or {}
        assert counted.get("action") == "MEMORY_STATUS" and counted["args"]["memory_scope"] == "count_only", text
    assert (route("how many memories can a human brain hold") or {}).get("action") != "MEMORY_STATUS"
    # the thing asked, not where it is ("in your memory DB"), nor someone else's ("of owls")
    assert route("Analyze the habits table in your memory DB — how many events, what apps?")["action"] == "HABIT_STATUS"
    assert route("tell me about the habits of owls")["action"] != "HABIT_STATUS"
    # where a thing is kept, how it works and what ELI knows are other questions than the report
    assert route("where is my name stored")["action"] != "USER_IDENTITY_SUMMARY"
    assert route("tell me how your memory system works internally")["action"] != "MEMORY_STATUS"
    assert route("what do you know about my habits and personality")["action"] != "HABIT_STATUS"
    # a token rate asked of ELI is its runtime's to explain
    assert route("what is your generation v eval tk/s?")["action"] == "EXPLAIN_COGNITION_RUNTIME"


@pytest.mark.parametrize("said, action", [
    ("run diagnostics", "RUNTIME_AUDIT"),
    ("can you run a health check", "RUNTIME_AUDIT"),
    ("run a self test", "SELF_TEST"),
    ("run the tests", "RUN_TESTS"),
    ("start the pomodoro", "POMODORO_START"),
    ("start training", "LORA_TRAIN"),
    ("run voice diagnostics please", "STT_DIAGNOSTICS"),
    ("run a memory check", "MEMORY_STATUS"),
])
def test_one_of_elis_own_tasks_after_run_or_start_is_that_task_not_an_app(said, action):
    """"run diagnostics" opened an app called diagnostics and offered to install it. "run", "start" and
    "launch" open an app, or carry out one of ELI's own tasks: those the catalogue's `runs` names."""
    got = route(said)
    assert got["action"] == action, got
    assert got["meta"]["matched_by"] == "parser.run_task"


@pytest.mark.parametrize("said", ["run spotify", "run firefox", "launch steam"])
def test_an_app_after_run_is_still_opened(said):
    assert route(said)["action"] == "OPEN_APP"


@pytest.mark.parametrize("said, action", [("next.", "NEXT_MEDIA"), ("skip!", "NEXT_MEDIA"), ("previous.", "PREVIOUS_MEDIA"),
                                          ("pause.", "PAUSE_MEDIA")])
def test_a_transport_verb_said_alone_is_the_players_whatever_ends_it(said, action):
    """"next." went to chat: only the bare word without its full stop was read as the player's."""
    assert route(said)["action"] == action


def test_go_back_alone_is_not_the_previous_track():
    assert route("go back.")["action"] != "PREVIOUS_MEDIA"


@pytest.mark.parametrize("said, action, query", [
    ("search plugins for weather", "PLUGIN_SEARCH", "weather"),
    ("search the marketplace for a timer", "PLUGIN_SEARCH", "a timer"),
    ("search my notes for budget", "SEARCH_NOTES", "budget"),
    ("search through your records for when i mentioned my brother", "MEMORY_RECALL", "when i mentioned my brother"),
])
def test_a_search_of_one_of_elis_own_stores_is_that_store_not_the_web(said, action, query):
    """"search plugins for weather" was a web search, and "search through your records for ..." too: what the
    catalogue's `searches` names is searched where ELI keeps it."""
    got = route(said)
    assert (got["action"], got["args"].get("query")) == (action, query), got


def test_a_declared_saying_said_whole_is_its_action_before_any_rule():
    assert route("minimise everything")["action"] == "MINIMISE_ALL"      # not an app called "everything"
    assert route("catch me up")["action"] == "NEWS_FETCH"


@pytest.mark.parametrize("said, action", [("describe cat.jpg", "ANALYZE_IMAGE"), ("read the text in image.jpg", "OCR_IMAGE"),
                                          ("ocr photo.png", "OCR_IMAGE")])
def test_a_picture_named_by_its_file_is_described_or_read(said, action):
    """"describe cat.jpg" went to chat, and "read the text in image.jpg" was described rather than read."""
    got = route(said)
    assert got["action"] == action and got["args"]["path"].endswith(said.split()[-1]), got


def test_describe_without_a_picture_is_not_an_image():
    assert route("describe yourself")["action"] != "ANALYZE_IMAGE"


@pytest.mark.parametrize("said, cmd", [("execute: df -h", "df -h"), ("shell: ls -la", "ls -la")])
def test_the_explicit_shell_form_is_the_shell_with_its_command(said, cmd):
    """"execute: df -h", the catalogue's own phrase, went to chat. The shell gate still decides what runs."""
    got = route(said)
    assert (got["action"], got["args"]["cmd"]) == ("SHELL_EXEC", cmd)


@pytest.mark.parametrize("said, action", [("check chronal alignment", "CHECK_CHRONAL_ALIGNMENT"), ("play/pause", "MEDIA_CONTROL"),
                                          ("run the tests and tell me what to fix", "TEST_REVIEW")])
def test_a_declared_saying_is_one_command_and_its_own_action(said, action):
    """The chronal check was answered as the plain time though it has a handler of its own, and "run the tests and
    tell me what to fix" was split into the tests and talk."""
    assert route(said)["action"] == action


# ── what a command acts on, for the voice gate ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("said, acts", [
    ("could you delete my downloads", True), ("get rid of that file", True), ("please uninstall vlc", True),
    ("shut down the pc", True), ("restart my laptop", True), ("power off", True), ("make a folder called projects", True),
    ("copy notes.txt to the desktop", True), ("close it", True), ("please open spotify", True),
    ("start a timer for 5 minutes", False), ("take a screenshot", False), ("tell me about rome", False),
    ("play some jazz", False), ("move on", False), ("restart the song", False), ("turn off the music", False),
])
def test_what_acts_on_the_machine_is_read_from_the_words_whatever_stands_in_front(said, acts):
    """The voice gate kept its own list of verbs it held behind the wake word, as prefixes: "shut down the pc" and
    "make a folder" passed it in a conversation (only "shutdown" and "create folder" were listed), and a request in
    front ("could you") hid the rest. The parser reads the verb and what it is said of, without routing."""
    assert cp.acts_on_the_machine(said) is acts


@pytest.mark.parametrize("said, waits", [("open", True), ("delete", True), ("browse", True), ("search", True),
                                         ("pause", False), ("play", False), ("shut down", False), ("next", False)])
def test_a_verb_said_alone_waits_for_what_it_acts_on_only_when_it_needs_one(said, waits):
    assert cp.waits_for_an_object(said) is waits


def test_shut_down_closes_an_app_and_is_the_machines_power_only_when_the_machine_is_said():
    assert route("shut down firefox")["action"] == "CLOSE_APP"
    assert cp.read("shut down the computer").verbs == ("power",)
    assert cp.read("shut down firefox").verbs == ("close",)


@pytest.mark.parametrize("said, action", [("browse reddit", "OPEN_URL"), ("browse the web", "OPEN_BROWSER"),
                                          ("browse my documents", "OPEN_FILE_SYSTEM")])
def test_browse_opens_what_it_names(said, action):
    """"browse reddit" and "browse my documents" went to chat."""
    assert route(said)["action"] == action


@pytest.mark.parametrize("said", ["save that as a document", "put your answer in a file",
                                  "save what you just wrote to a text file"])
def test_elis_reply_pointed_at_is_saved_as_a_document(said):
    """"save that as a document" was stored as a memory reading "as a document"."""
    got = route(said)
    assert (got["action"], got["args"].get("referent")) == ("DOC_GENERATE", "last_reply"), got


@pytest.mark.parametrize("said", ["save a note: buy milk", "put on some jazz", "remember that my sister likes tea"])
def test_saving_reads_only_a_reply_pointed_at_into_a_document(said):
    assert route(said)["action"] != "DOC_GENERATE"


@pytest.mark.parametrize("said, title, fmt", [("save that as report.md", "report", "md"),
                                              ("save your reply as summary.txt", "summary", "txt")])
def test_a_reply_saved_under_a_file_name_keeps_the_name(said, title, fmt):
    got = route(said)
    assert (got["action"], got["args"]) == ("DOC_GENERATE", {"referent": "last_reply", "title": title, "format": fmt})


def test_writing_something_down_is_a_note_whatever_it_names():
    """"write down that the boiler code is 4471" generated a script: "write" and "code" were heard anywhere."""
    from eli.execution.router_enhanced import route
    assert cp.says_a_note("write down that the boiler code is 4471") and not cp.says_a_note("write a script that counts lines")
    assert route("write down that the boiler code is 4471")["args"] == {"text": "the boiler code is 4471"}
    assert route("write code to parse csv")["action"] == "GENERATE_SCRIPT"


@pytest.mark.parametrize("said", ["save that to my notes", "save that as a note", "save your answer in my notes"])
def test_a_reply_saved_to_the_notes_is_a_note(said):
    """"save that to my notes" was stored as a memory reading "to my notes"."""
    got = route(said)
    assert (got["action"], got["args"]) == ("WRITE_NOTE", {"referent": "last_reply"}), got


@pytest.mark.parametrize("said", ["save the page", "save my progress", "save the game", "save this conversation",
                                  "save the file as report.md", "save the document as draft.md"])
def test_a_thing_named_to_be_saved_is_no_memory_and_no_empty_file(said):
    """They were stored as memories reading "the page"; with that gone, "save the file as report.md" made an empty file."""
    assert route(said)["action"] not in ("MEMORY_STORE", "CREATE_FILE")


@pytest.mark.parametrize("said, kept", [("save that my car is blue", "my car is blue"),
                                        ("save my locker code as 4521", "my locker code as 4521"),
                                        ("save this: the spare key is under the mat", "this: the spare key is under the mat")])
def test_a_statement_said_after_save_is_still_kept(said, kept):
    got = route(said)
    assert (got["action"], got["args"]["text"]) == ("MEMORY_STORE", kept)


def test_a_file_saved_with_its_contents_is_made():
    """It was stored as a memory: the memory rule read every "save" before the file rule."""
    got = route("save a file called notes.txt containing hello")
    assert (got["action"], got["args"]["path"], got["args"]["content"]) == ("CREATE_FILE", "notes.txt", "hello")


@pytest.mark.parametrize("said, words", [("say good morning", "good morning"),
                                         ("say system check complete", "system check complete"),
                                         ("could you say thank you to everyone please", "thank you to everyone"),
                                         ('speak "dinner is ready"', "dinner is ready")])
def test_words_given_to_say_are_said(said, words):
    got = route(said)
    assert (got["action"], got["args"]["text"]) == ("SPEAK", words), got


@pytest.mark.parametrize("said", ["speak in full", "speak english", "speak properly", "speak to me", "speak up",
                                  "say that again", "say it in french", "say something", "say what you mean"])
def test_how_to_speak_is_not_words_to_say(said):
    """After a one-word answer "speak in full" spoke the words "in full": anything after "say" or "speak" was read as
    the words."""
    assert route(said)["action"] != "SPEAK"
