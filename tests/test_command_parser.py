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
    ("1 hour 30 minutes", 5400),
    ("two and a half hours", 9000),
    ("45 seconds", 45),
    ("1h", 3600),
    ("a timer", None),
])
def test_a_duration_is_the_sum_of_its_parts(said, seconds):
    assert cp.duration_seconds(said) == seconds


@pytest.mark.parametrize("said, when", [
    ("7am", "07:00"),
    ("7:30pm", "19:30"),
    ("half past six", "06:30"),
    ("quarter to seven", "06:45"),
    ("at 6 o'clock", "06:00"),
    ("noon", "12:00"),
    ("midnight", "00:00"),
    ("soon", None),
])
def test_a_time_of_day_is_read_as_the_agenda_reads_it(said, when):
    assert cp.clock_time(said) == when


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


def test_every_frame_names_a_real_action_and_its_verb_is_the_catalogue_s():
    from eli.execution.executor_enhanced import SUPPORTED_ACTIONS
    from eli.execution.route_contracts import _same_word
    from eli.tools.registry.capabilities_doc import _C
    for frame in cp.FRAMES:
        assert frame.action in SUPPORTED_ACTIONS, frame
        first_words = {p.strip("“”\"' ").lower().split()[0] for p in _C[frame.action][2]
                       if p.strip("“”\"' ") and not p.strip("“”\"' ").startswith("(")}
        catalogue_verb = {**cp.SAID_FOR, **cp.EXPLICIT_ONLY}[frame.verb][0].split()[0]
        assert any(_same_word(catalogue_verb, w) for w in first_words) or frame.verb in ("wake", "turn up", "turn down"), \
            (frame.name, catalogue_verb, first_words)


def test_a_literal_names_its_action_in_the_action_s_own_words():
    lits = cp.literals()
    assert lits["stop the pomodoro"] == "POMODORO_STOP"
    assert lits["show my habits"] == "HABIT_STATUS"
    assert lits["give me my briefing"] == "MORNING_REPORT"
    assert "more on the transformer story" not in lits
    assert "go deeper into hubble" not in lits
    assert "clear chat history" not in lits and lits["patch yourself"] == "SELF_PATCH", "only a declared saying names it"
    assert lits["learn how i speak"] == "TRAIN_VOICE" and lits["catch me up"] == "NEWS_FETCH"
    assert all(a != "CHAT" for a in lits.values())


def _without_parser(monkeypatch):
    import eli.execution.routing.reading_order as rh
    monkeypatch.setattr(rh, "READERS", tuple(s for s in rh.READERS if s[0] != "parser"))
    monkeypatch.setattr(rh, "INTENT_STAGES", tuple(s for s in rh.INTENT_STAGES if s[0] != "command_parser_tail"))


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


_READ_BETTER = {
    "open the IDE": "OPEN_IDE",
    "status": "GET_STATUS",
    "minimise the window": "MINIMISE_WINDOW",
    "minimise this": "MINIMISE_WINDOW",
    "minimize this window": "MINIMIZE_WINDOW",
    "open the file manager": "OPEN_FILE_SYSTEM",
    "start a new chat": "CLEAR_CHAT_HISTORY",
    "read the text in image.jpg": "OCR_IMAGE",
    "audit your files": "FILE_AUDIT",
    "4x2": "TILE_WINDOWS",
    "2x2 grid": "TILE_WINDOWS",
    "skip": "NEXT_MEDIA",
    "open files": "OPEN_FILE_SYSTEM",
}


def test_the_rules_route_the_catalogue_s_phrases_as_before(monkeypatch):
    with_parser = {p: _routed(p) for _a, p in _catalogue_phrases()}
    _without_parser(monkeypatch)
    for _a, p in _catalogue_phrases():
        before = route(p)
        after = with_parser[p]
        if before.get("action") in ("CHAT", None):
            continue
        if p in _READ_BETTER:
            assert after["action"] == _READ_BETTER[p]
            continue
        read, ruled = [{k: v for k, v in (r.get("args") or {}).items() if v != p} for r in (after, before)]
        assert after["action"] == before["action"] and ruled.items() <= read.items(), f"{p}: beyond the phrase itself, which either may pass along"


def test_the_parser_only_adds_where_the_rules_had_nothing():
    gained = [p for a, p in _catalogue_phrases()
              if str((_routed(p).get("meta") or {}).get("matched_by") or "").startswith("parser.")
              and (_routed(p).get("meta") or {}).get("matched_by") != "parser.talk"]
    for p in ("stop the pomodoro", "show my habits", "give me my briefing", "go back a song", "audit your identity",
              "refresh my user info", "explain your cognition runtime"):
        assert p in gained, p
    from eli.execution.effectors.registry import get as handler
    from eli.tools.registry.capabilities_doc import _C
    declares = {(a, p) for a, p in _catalogue_phrases()}
    other = [(a, p, got) for a, p in _catalogue_phrases() if p in gained and (_routed(p)["action"], p) not in declares
             and handler(got := _routed(p)["action"]) is not handler(a) and f"Alias of {got}" not in _C[a][1]
             and (a, got) != ("MOUSE_CONTROL", "GAZE_CLICK")]   # one click for both: where the eyes are, or the pointer
    assert not other, other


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
    ("set an alarm for 7pm tomorrow", "SET_ALARM", {"time": "19:00", "day": "tomorrow"}),
    ("set an alarm for 7am on friday", "SET_ALARM", {"time": "07:00", "day": "on friday"}),
    ("wake me at 6 in the evening", "SET_ALARM", {"time": "18:00"}),
    ("wake me up in half an hour", "SET_TIMER", {"duration": 1800}),
    ("turn the volume down to 20", "VOLUME", {"level": 20, "direction": "set"}),
    ("turn the volume up to 50 percent", "VOLUME", {"level": 50, "direction": "set"}),
    ("lower the volume to 30%", "VOLUME", {"level": 30, "direction": "set"}),
    ("turn the volume down by 20", "VOLUME", {"direction": "down", "delta": 20}),
    ("turn the volume down 20", "VOLUME", {"direction": "down", "delta": 20}),
    ("could you turn it down a bit", "VOLUME", {"direction": "down"}),
    ("grab a screenshot of the screen", "SCREENSHOT", {"region": "full"}),
    ("audit my files", "FILE_AUDIT", {"path": os.path.expanduser("~")}),
    ("do a file audit of ~/Music", "FILE_AUDIT", {"path": os.path.expanduser("~/Music")}),
    ("could you list the contents of ~/Music", "LIST_DIR", {"path": os.path.expanduser("~/Music")}),
])
def test_a_command_said_another_way_is_the_same_command(said, action, args):
    got = route(said)
    assert got["action"] == action, got
    for key, value in args.items():
        assert got["args"].get(key) == value, got
    assert str((got.get("meta") or {}).get("matched_by") or "").startswith("parser.")


@pytest.mark.parametrize("said", [
    "go to sleep",
    "shut up",
    "shut the fuck up eli..",
    "shut your mouth up",
    "hold on a sec",
    "back up my files",
    "raise the roof",
    "start with the outline",
])
def test_what_is_not_a_command_of_the_language_is_left_to_the_rules(said):
    assert not str((route(said).get("meta") or {}).get("matched_by") or "").startswith("parser.")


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


@pytest.mark.parametrize("said, app", [
    ("run the backup", None), ("start my build", None), ("run the nightly report", None),
    ("start the calculator", "calculator"), ("run the terminal", "terminal"), ("run firefox", "firefox"),
])
def test_run_or_start_the_thing_is_an_app_only_when_one_is_known_by_that_name(said, app):
    """"run the backup" opened an app called "backup": any short name after run or start was one."""
    assert cp.app_to_open(said) == app
    assert (route(said).get("action") == "OPEN_APP") == (app is not None), said


@pytest.mark.parametrize("said", [
    "shut down", "shut down now", "reboot now", "restart", "restart my pc", "could you shut down the pc",
    "turn off the computer", "power off the laptop", "log out",
])
def test_the_machine_s_power_is_read_by_the_parser(said):
    r = route(said)
    assert r.get("action") == "OPEN_POWER_SETTINGS" and r["meta"]["matched_by"] == "parser.power", (said, r)


@pytest.mark.parametrize("said", [
    "restart the server", "restart the song", "restart it", "turn off the lights",
    "how do i restart my computer?", "should i reboot?",
])
def test_power_words_about_anything_but_the_machine_leave_it_alone(said):
    """"restart the server" opened the power settings: the rule's list of machines had "server" in it."""
    assert route(said).get("action") != "OPEN_POWER_SETTINGS", said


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
    ("what is in ~/kite?", "LIST_DIR"),
])
def test_what_needs_nothing_found_first_stays_what_it_was(said, action):
    assert route(said)["action"] == action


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


def test_a_folder_is_what_a_list_or_a_file_audit_is_about():
    """"audit my files" went to the code examiner, "do a file audit of my documents" counted ELI's code, and
    "list groceries" listed a folder called groceries."""
    from eli.core.paths import source_root
    from eli.utils.platform_compat import known_user_dir
    assert route("list my downloads")["args"] == {"path": known_user_dir("downloads")}
    assert route("count the files in my documents")["args"] == {"path": known_user_dir("documents")}
    assert route("do a file audit of my documents")["args"] == {"path": known_user_dir("documents")}
    assert route("audit your code")["args"] == route("list your files")["args"] == {"path": str(source_root() / "eli")}
    assert route("list every file in ~/Music recursively")["args"] == {"path": os.path.expanduser("~/Music")}
    for said in ("list groceries", "list pros/cons of solar", "audit my spending", "list three ideas for dinner",
                 "audit yourself"):
        assert route(said)["action"] not in ("LIST_DIR", "FILE_AUDIT"), said


def test_with_nothing_opened_it_is_not_a_path():
    from eli.kernel.request_context import turn_facts_var
    token = turn_facts_var.set({"request_id": "t"})
    try:
        assert (route("list it").get("args") or {}).get("path") != "it"
        assert route("can you summarise what that folder contains")["action"] != "MEMORY_RECALL"
    finally:
        turn_facts_var.reset(token)


@pytest.mark.parametrize("said,args", [
    ("vol down 10%", {"direction": "down", "delta": 10}),
    ("vol 60%", {"level": 60, "mode": "absolute"}),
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
        return execute("LIST_DIR", {"path": str(found)})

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


@pytest.mark.parametrize("said, meant", [
    ("opem spotify amd plllay lanterns by vessel", "open spotify and play lanterns by vessel"),
    ("pause orbit, opem steam adn set a timer for 5 minutes", "pause orbit, open steam and set a timer for 5 minutes"),
    ("paly lanterns by vessel", "play lanterns by vessel")])
def test_a_slip_in_the_verb_or_the_and_of_any_instruction_is_put_right(said, meant):
    """A message with several commands lost what came after the slip: "opem" and "amd" made one pause of three commands."""
    from eli.execution.router_enhanced import route
    from eli.runtime.command_splitter import command_words_spelt
    assert command_words_spelt(said) == meant
    read, right = route(said), route(meant)
    assert (read["action"], read["args"]) == (right["action"], right["args"]) and read["action"] != "CHAT"


@pytest.mark.parametrize("said", ["saved as report.pdf", "runs before the lock is written", "stan and mara are coming over", "moved it to monday",
                                  "open spotify and play lanternz by vessell"])
def test_a_word_form_a_name_or_a_title_is_left_as_it_was_said(said):
    from eli.runtime.command_splitter import command_words_spelt
    assert command_words_spelt(said) == said


@pytest.fixture
def folders_of_a_user(tmp_path, monkeypatch):
    from eli.utils import platform_compat
    places = {name: tmp_path / name.title() for name in platform_compat.USER_DIR_NAMES}
    for inside in ("Desktop/ORBIT", "Documents/Tide Tables"):
        (tmp_path / inside).mkdir(parents=True)
    monkeypatch.setattr(platform_compat, "user_dirs", lambda: {name: str(at) for name, at in places.items()})
    return tmp_path


@pytest.mark.parametrize("said, action, path", [
    ("analyse the orbit folder on the Desktop", "SUMMARIZE_FILE", "Desktop/ORBIT"),
    ("what's in the tide tables folder in my documents", "LIST_DIR", "Documents/Tide Tables"),
    ("summarise the folder tide tables in my documents", "SUMMARIZE_FILE", "Documents/Tide Tables"),
    ("open the tide tables folder in my documents", "OPEN_FILE_SYSTEM", "Documents/Tide Tables"),
    ("open the ORBIT folder on my desktop", "OPEN_FILE_SYSTEM", "Desktop/ORBIT"),
    ("analyse the harbour folder on my desktop", "SUMMARIZE_FILE", "Desktop/harbour"),
    ("what files are on my desktop", "LIST_DIR", "Desktop")])
def test_a_folder_said_with_its_place_is_that_folder(folders_of_a_user, said, action, path):
    """"Analyse the ORBIT folder on the Desktop" took a picture of the screen, and "open" of one opened nothing. One that is not there
    has the path it would have, so the answer says that."""
    import os
    from eli.execution.router_enhanced import route
    read = route(said)
    assert (read["action"], os.path.normpath(read["args"]["path"])) == (action, str(folders_of_a_user / path))


@pytest.mark.parametrize("said, action", [("what's on my desktop", "SCREEN_READ_ANALYZE"), ("explain the error on my desktop", "SCREEN_READ_ANALYZE"),
                                          ("the folder is on my desktop", "CHAT")])
def test_the_desktop_is_still_the_screen_when_no_file_is_spoken_of(folders_of_a_user, said, action):
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == action


def test_a_look_asked_for_first_is_not_lost_to_the_folder_named_after_it(folders_of_a_user):
    from eli.execution.router_enhanced import route
    read = route("also check my schedule for any upcoming events. please analyse the ORBIT folder on the Desktop")
    assert read["args"].get("commands") == ["check my schedule for any upcoming events", "analyse the ORBIT folder on the Desktop"]


def test_an_opened_app_does_not_make_a_task_of_commands_said_after_it():
    from eli.execution.router_enhanced import route
    read = route("open spotify and play lanterns by vessel, and write a poem about dana. also set an alarm for 30 minutes")
    assert read["args"]["agreed"]["commands"] == ["open spotify", "play lanterns by vessel", "set an alarm for 30 minutes"]
    all_told = route("open spotify and play lanterns by vessel, and compose an email to dana. also set an alarm for 30 minutes")
    assert all_told["args"]["commands"] == ["open spotify", "play lanterns by vessel", "compose an email to dana", "set an alarm for 30 minutes"]
    assert route("pots and pans are in the kitchen")["action"] == "CHAT"


def test_every_command_of_a_list_is_its_own_step_and_what_is_not_one_is_answered():
    """"Open spotify, play lanterns and mute discord" gave "open spotify, play lanterns" to the chat as one step, and nothing played."""
    from eli.execution.router_enhanced import route
    assert route("open spotify, play lanterns by vessel and set a timer for 5 minutes")["args"]["commands"] == \
        ["open spotify", "play lanterns by vessel", "set a timer for 5 minutes"]
    held = route("open spotify, play lanterns by vessel and write a poem about rain")["args"]["agreed"]
    assert (held["commands"], held["tasks"]) == (["open spotify", "play lanterns by vessel"], ["write a poem about rain"])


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
    "play some jazz",
    "could you open the notes app",
    "you add it to the calendar!",
    "you need to analyse the failures and start fixing them",
    "what time is it",
    "is the lamp on?",
    "the meeting is at 8",
    "no you are wrong, check again",
    "vol up",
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
    from eli.execution.routing.reading_order import READERS
    names = [n for n, _ in READERS]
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
    for text in ("how many conversation turns are stored", "what is the total number of memories", "count your memories", "memory rows",
                 "give me a count of your memories", "how many of your memories are about me"):
        counted = route(text) or {}
        assert counted.get("action") == "MEMORY_STATUS" and counted["args"]["memory_scope"] == "count_only", text
    assert (route("how many memories can a human brain hold") or {}).get("action") != "MEMORY_STATUS"
    assert route("Analyze the habits table in your memory DB — how many events, what apps?")["action"] == "HABIT_STATUS"
    assert route("tell me about the habits of owls")["action"] != "HABIT_STATUS"
    assert route("where is my name stored")["action"] != "USER_IDENTITY_SUMMARY"
    assert route("tell me how your memory system works internally")["action"] != "MEMORY_STATUS"
    assert route("what do you know about my habits and personality")["action"] != "HABIT_STATUS"
    assert route("what is your generation v eval tk/s?")["action"] == "EXPLAIN_COGNITION_RUNTIME"


@pytest.mark.parametrize("said, action", [
    ("what have you learned from your mistakes lately?", "SELF_IMPROVEMENT_LOG"), ("are you getting better at anything?", "SELF_IMPROVEMENT_LOG"),
    ("what have you improved?", "SELF_IMPROVEMENT_LOG"), ("what mistakes have you made", "SELF_IMPROVEMENT_LOG"),
    ("show me your lessons", "SELF_IMPROVEMENT_LOG"), ("what have you learned about me", "PERSONAL_MEMORY_SUMMARY"),
    ("what memories have you been processing lately", "MEMORY_STATUS"), ("show me recent memories", "MEMORY_STATUS"),
    ("what have you learned about quantum physics", "CHAT"), ("are you getting better at chess", "CHAT")])
def test_what_eli_has_learned_is_answered_from_its_record(said, action):
    """Asked this, ELI had lessons on record and apologised for a mistake it had not made."""
    from eli.execution.router_enhanced import route
    got = route(said)
    assert got["action"] == action, got
    assert (got["args"].get("about") == "learned") == (action == "SELF_IMPROVEMENT_LOG")


@pytest.mark.parametrize("said, action", [
    ("explain exactly how your memory works internally", "EXPLAIN_MEMORY_RUNTIME"), ("how do you use faiss", "EXPLAIN_MEMORY_RUNTIME"),
    ("where are your memories stored?", "EXPLAIN_MEMORY_RUNTIME"), ("is the vector index healthy", "EXPLAIN_MEMORY_RUNTIME"),
    ("can you walk me through your retrieval pipeline?", "EXPLAIN_MEMORY_RUNTIME"), ("explain your reasoning pipeline", "EXPLAIN_COGNITION_RUNTIME"),
    ("explain your personalised memory", "PERSONAL_MEMORY_DEEP_EXPLAIN"), ("which file is my name in", "NAME_SOURCE_AUDIT")])
def test_how_a_part_of_eli_works_is_read_from_the_parts_the_catalogue_names(said, action):
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == action


@pytest.mark.parametrize("said", [
    "how does human memory work", "explain dynamic memory allocation in c", "explain what a vector store is", "your memory is working great",
    "The vector index conflates the two artists.", "My memory has 3 layers: episodic, semantic and procedural.", "describe the memories in this photo",
    "which files changed in memory.py", "how do I use faiss in python"])
def test_a_word_for_a_part_of_eli_in_a_remark_or_of_someone_elses_is_not_a_report(said):
    """Any sentence with "vector index" or "memory" and "how" in it got the database report."""
    from eli.execution.router_enhanced import route
    assert route(said)["action"] not in ("EXPLAIN_MEMORY_RUNTIME", "EXPLAIN_COGNITION_RUNTIME")


@pytest.mark.parametrize("said, action", [
    ("what do you know about me?", "PERSONAL_MEMORY_SUMMARY"), ("what do you have on me", "PERSONAL_MEMORY_SUMMARY"),
    ("list my stored preferences", "PERSONAL_MEMORY_SUMMARY"), ("Recall my preferences", "PERSONAL_MEMORY_SUMMARY"),
    ("explain everything you know about me and where it's stored", "PERSONAL_MEMORY_DEEP_EXPLAIN"),
    ("you don't know anything about me", "CHAT"), ("stop giving me data dumps", "CHAT"), ("tell me about my day", "CHAT"),
    ("why did you open the browser", "ROUTING_FAULT_EXPLAIN"), ("why did the search fail", "ROUTING_FAULT_EXPLAIN"),
    ("what just happened", "ROUTING_FAULT_EXPLAIN"), ("it took you 20 minutes to generate that answer?", "ROUTING_FAULT_EXPLAIN"),
    ("what just happened in the match?", "CHAT"), ("it took one hour to get to work", "CHAT"), ("why did the roman empire fail", "CHAT"), ("what did you do yesterday", "CHAT")])
def test_what_eli_holds_of_the_user_and_why_the_last_turn_went_so_are_read_as_asked(said, action):
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == action


@pytest.mark.parametrize("said, action", [
    ("who are you", "CHAT"), ("do you know who you are?", "CHAT"), ("what are you up to", "CHAT"), ("who am i", "USER_IDENTITY_SUMMARY"),
    ("What are your system stats?", "RUNTIME_STATUS"), ("Who are you based on persona, memory, runtime state?", "SELF_REPORT"),
    ("what exactly is ELI and what should ELI be classified as", "ELI_IDENTITY_AUDIT"), ("what is elixir", "CHAT"),
    ("I am ELI. My persona is built from what I remember of our talks.", "CHAT"), ("set up a catch game in your room", "PLAY_GAME"),
    ("what version are you", "VERSION_CHANGES"), ("notice any updates to your code?", "VERSION_CHANGES"), ("what's new in this version", "VERSION_CHANGES"),
    ("what updates were made recently to your code?", "SELF_REPORT"), ("what have you been working on in the repo since the last commit?", "SELF_REPORT"),
    ("what changes happened recently in tax law", "CHAT"), ("any updates on the weather recently?", "CHAT"),
    ("check your calendar for any recent updates", "LIST_EVENTS"), ("how's the project going", "CHAT"), ("how is your codebase doing", "RUNTIME_AUDIT"),
    ("why did you think I am a developer", "MEMORY_AUDIT"), ("why did you say i live in Cork?", "MEMORY_AUDIT"),
    ("why did you say it was new year's eve then?", "CHAT"), ("find anything?", "CHAT"), ("which tools have been proven to help with weeds", "CHAT"),
    ("what actions have been performed successfully", "EXPLAIN_FAILURE_LOG"), ("which of those 80 capabilities have been proven to work, i asked before", "EXPLAIN_FAILURE_LOG"), ("explain the memory leak in my code", "CHAT"), ("why do you think the sky is blue", "CHAT"),
    ("suggest improvements to your code", "SELF_ANALYZE"), ("suggest improvements to my essay", "CHAT"), ("how do i fix eli", "SELF_REPAIR_PLAYBOOK"),
    ("how should i fix my bike", "CHAT"), ("generate a patch", "SELF_IMPROVE"), ("patch yourself", "SELF_PATCH"), ("update eli", "SELF_UPGRADE"),
    ("update yourself", "SELF_UPDATE"), ("what imports are missing right now", "IMPORT_AUDIT"), ("show the executor wrapper chain", "DIAGNOSE_WRAPPERS"),
    ("how do the agents work", "EXPLAIN_COGNITION_RUNTIME"), ("how do estate agents work", "CHAT"), ("any suggestions for dinner?", "CHAT"),
    ("what are you proposing", "GET_PROPOSALS"), ("turn off the proactive daemon", "PROACTIVE_STOP"), ("is lora ready", "LORA_STATUS"),
    ("show me your dependency graph", "CODEBASE_GRAPH"), ("run the tests and tell me what to fix", "TEST_REVIEW")])
def test_what_is_asked_of_eli_itself_is_not_what_is_asked_of_the_world(said, action):
    from eli.execution.router_enhanced import route
    assert route(said)["action"] == action


def test_a_nudge_to_go_on_is_passed_on_as_said():
    """"tell me more" reached the model as an instruction written in advance, in place of the words."""
    from eli.execution.router_enhanced import route
    for said in ("go on", "tell me more", "elaborate", "go deeper", "ok go ahead"):
        out = route(said)
        assert (out["action"], out["args"]["message"]) == ("CHAT", said) and out["meta"]["matched_by"] == "eli.followup.go_on"


@pytest.mark.parametrize("said, action", [
    ("run diagnostics", "RUNTIME_AUDIT"),
    ("can you run a health check", "RUNTIME_AUDIT"),
    ("run a self test", "SELF_TEST"),
    ("run the tests", "RUN_TESTS"),
    ("start the pomodoro", "POMODORO_START"),
    ("start training", "LORA_TRAIN"),
    ("run voice diagnostics please", "STT_DIAGNOSTICS"),
    ("run a memory check", "MEMORY_STATUS"),
    ("do a mic check", "STT_DIAGNOSTICS"),
    ("do the tests", "RUN_TESTS"),
    ("can you do a full system audit of your memory and voice", "FRONTIER_STATUS"),
])
def test_one_of_elis_own_tasks_after_run_or_start_is_that_task_not_an_app(said, action):
    """"run diagnostics" opened an app called diagnostics and offered to install it. "run", "start" and
    "launch" open an app, or carry out one of ELI's own tasks: those the catalogue's `runs` names."""
    got = route(said)
    assert got["action"] == action, got
    assert got["meta"]["matched_by"] in ("parser.run_task", "parser.own_thing")


@pytest.mark.parametrize("said", ["do you do a health check every day?", "do tests help students learn?", "do a full audit of my taxes"])
def test_a_task_of_someone_elses_is_not_elis(said):
    assert (route(said).get("meta") or {}).get("matched_by") != "parser.run_task"


def test_a_file_audit_keeps_the_folder_it_is_given():
    assert route("do a file audit of ~/Music")["args"]["path"].endswith("/Music")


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
    assert route("minimise everything")["action"] == "MINIMISE_ALL"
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
                                        ("save this: the spare key is under the mat", "the spare key is under the mat")])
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


@pytest.mark.parametrize("said,action", [
    ("what failed?", "EXPLAIN_FAILURE_LOG"), ("which of your tools have failed lately", "EXPLAIN_FAILURE_LOG"),
    ("explain the last failure", "EXPLAIN_LAST_FAILURE"), ("why won't the model load", "EXPLAIN_GGUF_DIAGNOSTICS"),
    ("what are the current inference issues?", "EXPLAIN_COGNITION_RUNTIME"), ("what is your max_tokens", "EXPLAIN_COGNITION_RUNTIME"),
    ("prove to me that you actually scanned the file", "GUI_RUNTIME_AUDIT"), ("how is your router doing", "RUNTIME_AUDIT"),
    ("check router_enhanced", "RUNTIME_AUDIT"), ("whats actually broken?", "RUNTIME_AUDIT"), ("run diagnostics on all modules", "RUNTIME_AUDIT"),
    ("run a full audit of your files", "EXAMINE_CODE"), ("the code has problems", "EXAMINE_CODE"), ("review the router for bugs", "EXAMINE_CODE"),
    ("how does the router reach the executor", "CODEBASE_GRAPH"), ("draw the module map", "CODEBASE_GRAPH"),
    ("what reasoning modes do you have", "EXPLAIN_ALL_REASONING_MODES"), ("compare your reasoning modes", "EXPLAIN_ALL_REASONING_MODES"),
    ("reasoning mode", "REASONING_MODE_STATUS"), ("run the goal: tidy the Notes folder", "EXECUTE_GOAL"), ("four by two", "TILE_WINDOWS"),
])
def test_a_question_about_eli_s_faults_code_and_modes_gets_its_report(said, action):
    got = route(said)
    assert got["action"] == action and got["meta"]["matched_by"].startswith("parser."), got


@pytest.mark.parametrize("said", [
    "what failed in the 1929 crash", "why won't my car start", "why won't the command run", "prove that root two is irrational",
    "do a system audit of my website", "do a health check of the server", "run diagnostics on my car", "what are the modes of the major scale",
    "Current reasoning mode: quick.", "what's the status of the kernel repo", "how does memory relate to world knowledge",
    "which files did you change", "review my essay for mistakes", "review the class notes", "how do i run main.py",
    "Let me scan the critical source files.", "there are more happy paths than error paths in this function",
])
def test_the_same_words_about_the_world_ask_for_none_of_them(said):
    assert route(said)["action"] == "CHAT"


def test_a_sum_is_not_a_grid_of_windows():
    assert route("3 x 4 =")["action"] == "CALCULATE"
    assert route("2x tree")["args"]["grid"] == [2, 3]


@pytest.mark.parametrize("said, action, args", [
    ("timer for 10 minutes", "SET_TIMER", {"duration": 600}),
    ("10 minute timer", "SET_TIMER", {"duration": 600}),
    ("i need a timer for 3 minutes", "SET_TIMER", {"duration": 180}),
    ("set the oven timer for 10 minutes", "SET_TIMER", {"duration": 600, "label": "oven"}),
    ("alarm 7am", "SET_ALARM", {"time": "07:00"}),
    ("set alarm 6.45", "SET_ALARM", {"time": "06:45"}),
    ("set an alarm in 20 minutes", "SET_TIMER", {"duration": 1200}),
    ("make a 2 by 3 grid", "TILE_WINDOWS", {"cols": 2, "rows": 3, "grid": [2, 3]}),
    ("arrange the windows in a 2x2 grid", "TILE_WINDOWS", {"cols": 2, "rows": 2, "grid": [2, 2]}),
])
def test_a_timer_an_alarm_and_a_grid_are_read_however_short(said, action, args):
    """"make a 2 by 3 grid" set an alarm for three o'clock."""
    got = route(said)
    assert (got["action"], got["args"]) == (action, args)


@pytest.mark.parametrize("said", [
    "my neighbour set a timer for 10 minutes and still burnt the pie", "the timer for 10 minutes was too short",
    "Sure, I've set a timer for ten minutes.", "the alarm at 7:30 woke the dog", "Alarm (23:59)", "one by one", "set a timer"])
def test_what_is_said_about_a_timer_sets_none(said):
    assert route(said)["action"] == "CHAT"


@pytest.mark.parametrize("said", ["plan the garden party", "clone the repo", "None are queued.", "Stone mat", "love your persona mate"])
def test_a_word_as_written_is_not_a_misspelt_command(said):
    """Each ran the command one letter away: play, close, note, store, mute."""
    assert route(said)["action"] == "CHAT"


@pytest.mark.parametrize("said,action", [("paly some jazz", "PLAY_MEDIA"), ("oepn firefox", "OPEN_APP"), ("closs firefox", "CLOSE_APP")])
def test_a_slip_in_a_command_is_still_read(said, action):
    assert route(said)["action"] == action
