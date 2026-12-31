"""The shell commands in ELI's replies: read out of the reply, run or kept waiting by their class, and the owner's
word on them. And the timestamp diagnostic that is routed beside them."""
from __future__ import annotations

import subprocess

import pytest

from eli.execution.router_enhanced import route
from eli.execution.shell_gate import CONFIRM, READS, REFUSED, UNDOABLE, classify
from eli.kernel import request_context as rc
from eli.runtime import pending_proposal as pp
from eli.runtime import shell_followup as sf


@pytest.fixture
def turn(monkeypatch, tmp_path):
    """A turn of the desktop owner's, in a project folder they named, with nothing left open before it."""
    project = tmp_path / "kite"
    project.mkdir()
    for line in (["init", "-q"], ["config", "user.email", "a@example.com"], ["config", "user.name", "A"]):
        subprocess.run(["git", *line], cwd=project, check=True)
    (project / "notes.txt").write_text("one\ntwo\n")
    tokens = []

    def start(said):
        tokens.append(rc.turn_facts_var.set({"user_input": said, "request_id": "req-test"}))
        return project
    monkeypatch.setattr(sf, "_turns", lambda: [{"role": "user", "content": f"look at {project}"}])
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)
    start("")
    pp.clear_pending_proposal()
    yield start
    pp.clear_pending_proposal()
    for token in reversed(tokens):
        rc.turn_facts_var.reset(token)


def _commands(reply, **k):
    return [c["command"] for c in sf.proposed(reply, **k)]


def _agreed(text):
    """What the engine carries out of the message as routed: "I confirm: run the commands" was read as agreement by the
    router and answered as talk by the engine, six times in one conversation."""
    from eli.kernel.engine import agreement
    return agreement(route(text)) or {}


@pytest.mark.parametrize("line,kind", [
    ("git status", READS), ("git log --oneline | grep -i fix", READS), ("df -h", READS),
    ('cd "$HOME/kite" && git rev-parse HEAD 2>&1 | head -1; git remote -v', READS), ("pgrep -af kite", READS),
    ("sed -n '10,40p' notes.txt", READS), ("sed -n '/^def/,$p' a.py | sed 's/a|b/c/g; 3q'", READS),
    ("sed -i 's/a/b/' notes.txt", CONFIRM), ("sed 's/a/b/w out.txt' notes.txt", CONFIRM), ("sed '1e rm notes.txt' a", CONFIRM),
    ("sed -e p -e 'w out.txt' a", CONFIRM), ("nvidia-smi --query-gpu=name --format=csv", READS), ("nvidia-smi -pl 90", CONFIRM),
    ("ruff check eli", UNDOABLE), ("mkdir notes", UNDOABLE), ("git add notes.txt", UNDOABLE), ("git commit -m one", UNDOABLE),
    ("rm notes.txt", UNDOABLE), ("mv a b", UNDOABLE), ("cd kite && rm -r drafts", UNDOABLE),
    ("rm $FOUND", CONFIRM), ('rm "$FOUND"', CONFIRM), ('mv "$A" b', CONFIRM), ("rm $(ls)", CONFIRM),
    ("shred notes.txt", CONFIRM), ("git rm notes.txt", CONFIRM),
    ("ruff check --fix eli", CONFIRM), ("git push", CONFIRM), ("pkill editor", CONFIRM),
    ("rm -rf /srv/x", REFUSED), ("python -c 'print(1)'", REFUSED), ("echo hi > notes.txt", REFUSED),
])
def test_a_command_is_classed_by_what_it_can_do(line, kind, monkeypatch):
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)
    assert classify(line)[0] == kind
    assert (kind == READS) or classify(line)[1], "one that is not just run says why"


@pytest.mark.parametrize("line,kind", [
    ('for db in {dbs}; do sqlite3 "$db" ".tables"; done', READS),
    ('for db in {dbs}; do printf "%s %s" "$db" "$(sqlite3 "$db" .dump | grep -ic kite)"; done', READS),
    ('for db in {dbs}; do sqlite3 -header "$db" "SELECT id FROM notes LIMIT 3;"; done', READS),
    ('sqlite3 {there} ".tables"', READS),
    ('sqlite3 {missing} ".tables"', CONFIRM), ('sqlite3 {none} ".tables"', CONFIRM),
    ('sqlite3 notes.sqlite3 ".tables"', CONFIRM), ('sqlite3 {there}', CONFIRM),
    ('sqlite3 {there} "DELETE FROM notes"', CONFIRM), ('sqlite3 {there} "SELECT 1; DROP TABLE notes"', CONFIRM),
    ('sqlite3 {there} ".shell rm x"', CONFIRM), ('sqlite3 {there} ".output x"', CONFIRM),
    ("sqlite3 {there} \"SELECT writefile('x', 'y')\"", CONFIRM), ('sqlite3 -cmd ".output x" {there} "SELECT 1"', CONFIRM),
])
def test_a_database_is_read_by_what_it_is_told_and_only_where_it_is_there(tmp_path, monkeypatch, line, kind):
    """Its own commands that show it and its queries only read, where the database is there: it was asked to be
    confirmed six times in one conversation. sqlite3 makes an empty database for a name that is not there."""
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)
    (tmp_path / "notes.sqlite3").write_bytes(b"")
    line = line.format(dbs=tmp_path / "*.sqlite3", there=tmp_path / "notes.sqlite3", missing=tmp_path / "gone.sqlite3",
                       none=tmp_path / "*.db")
    assert classify(line)[0] == kind


def test_the_lines_of_a_here_document_are_text_not_commands(monkeypatch):
    """A script handed to python on its standard input was read as shell: `if n >5:` was a write over `5:`, and the
    command was put to the owner as one that "writes over 5:". Its lines are the program's input; with the closing
    word unquoted the shell still runs their $( ) and backticks, and those are read."""
    from eli.execution.shell_gate import read_line
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)
    script = "python3 - <<'PY'\nfor n in range(9):\n    if n >5:\n        print(n, 1e12)\nPY"
    assert read_line(script) == ([["python3", "-"]], [])
    kind, why = classify(script)
    assert kind == CONFIRM and "writes" not in why
    assert read_line("cat <<-END | grep a\n\tline > kept\n\tEND\necho done") == (
        [["cat"], ["grep", "a"], ["echo", "done"]], [])
    assert read_line("cat <<'A'\n`rm -r drafts`\nA") == ([["cat"]], [])
    assert read_line("cat > notes.txt <<A\n$(whoami) and `rm -r drafts`\nA") == (
        [["cat"], ["whoami"], ["rm", "-r", "drafts"]], ["notes.txt"])
    assert read_line("cat <<A\nno closing word > anywhere") == ([["cat"]], [])


def test_an_offered_command_keeps_the_message_it_was_offered_for(turn):
    """What it is read against once it runs (read_back); after a restart the reply is all there is."""
    turn("what is filling my disk?")
    offered = sf.as_offers(sf.proposed("Try this:\n```bash\ndu -sh *\n```"))
    assert offered[0]["asked"] == "what is filling my disk?"
    assert sf.read_back(offered) == 'Tell me what the output of those commands shows, for what I asked: "what is filling my disk?"'
    assert sf.read_back(sf.as_offers(sf.proposed("```bash\ndu -sh *\n```"), "")) == "Tell me what the output of those commands shows."


def test_every_command_of_a_block_is_read_in_order():
    assert _commands("Look first.\n\n```bash\n$ git status\n# then\ngit commit -m 'first \\\n  one'\n```") == [
        "git status", "git commit -m 'first one'"]


def test_a_line_with_a_hole_in_it_is_an_example():
    assert _commands("```bash\ncat <your-file>\ncd /path/to/project\nuptime\n```") == ["uptime"]


def test_the_output_of_an_action_gives_no_commands():
    assert _commands("```text\ndf -h\n```") == []
    assert _commands("```\ndf -h\n```", labelled=True) == []


def test_a_loop_is_one_command_and_is_not_taken_apart():
    assert len(_commands("```bash\nfor f in *.txt; do\n  cat $f\ndone\n```")) == 1


def test_a_command_named_in_a_sentence_waits_and_is_never_run_by_itself(turn):
    turn("what would show the branch?")
    assert _commands("That would be `git branch --show-current`.") == ["git branch --show-current"]
    assert sf.after_reply("That would be `git branch --show-current`.", "what is the branch?") == ""


REPLY = "```bash\ngit status --short\ngit add notes.txt\nrm notes.txt\n```"


def test_the_ones_that_read_are_run_and_the_rest_wait(turn):
    project = turn("what is the state of it?")
    came = sf.after_reply(REPLY, "what is the state of it?")
    assert "?? notes.txt" in came and str(project) in came, "run, in the folder named in the conversation"
    assert "Not run yet" in came and "- `rm notes.txt` (it changes something that can be put back)" in came, \
        "why it waits is set apart from the command"
    assert [c["command"] for c in sf.waiting()] == ["git add notes.txt", "rm notes.txt"]
    assert (project / "notes.txt").exists()


@pytest.mark.parametrize("said", [
    "what?", "Why did you open all that? I only asked you to note one thing!",
    "WHAT IS HAPPENING?!", "you were slower last year haha",
])
def test_talk_and_questions_about_eli_run_nothing_of_the_reply_by_themselves(turn, said):
    """Each was answered with a grep of ELI's own source or a search of the home folder that nobody asked for."""
    turn(said)
    came = sf.after_reply(REPLY, said)
    assert "?? notes.txt" not in came and "Not run yet" in came
    assert [c["command"] for c in sf.waiting()] == ["git status --short", "git add notes.txt", "rm notes.txt"]


def test_asked_how_to_do_something_the_command_is_the_answer(turn):
    turn("how do i see the state of it?")
    assert sf.after_reply(REPLY, "how do i see the state of it?") == ""


@pytest.mark.parametrize("block", [
    "cat $(rm -r x)", "cat ~/.ssh/id_rsa", "cat $HOME/.ssh/id_rsa", "echo $KITE_KEY", "TMPDIR=.ssh; cat $TMPDIR/id_rsa", "git ls-remote", "uptime; rm -r x", "find . -delete",
])
def test_what_is_not_plainly_a_read_here_is_not_run_by_itself(turn, monkeypatch, block):
    turn("check it")
    monkeypatch.setenv("KITE_KEY", "abc")
    monkeypatch.setattr("eli.execution.executor_enhanced.execute", lambda *a, **k: pytest.fail("ran"))
    sf.after_reply(f"```bash\n{block}\n```", "check it")


def test_a_folder_kept_in_a_variable_is_known_before_the_command_runs(turn, monkeypatch, tmp_path):
    turn("check it")
    monkeypatch.setenv("KITE_HOME", str(tmp_path))
    assert "kite" in sf.after_reply('```bash\nls "$KITE_HOME"\n```', "check it")


def test_a_reply_about_commands_that_ran_does_not_offer_them_again(turn):
    """Live: three commands were given, "run" ran the first, the reply on what it printed quoted all three, and all three
    were put to the owner once more; asked twice, the question held itself twice."""
    turn("what is the state of it?")
    sf.after_reply("```bash\ngit add notes.txt\ngit rm -f notes.txt\n```", "what is the state of it?")
    offered, ran = sf.waiting(), []
    sf.run(offered, "run it", ran=ran)
    assert ran == ["git add notes.txt"]
    token = rc.agreed_task_var.set({"message": sf.read_back(offered), "ran_lines": ran, "asked": offered[0]["asked"]})
    try:
        turn(sf.read_back(offered))
        came = sf.after_reply("Added:\n```bash\ngit add notes.txt\ngit rm -f notes.txt\nmkdir drafts\n```", sf.read_back(offered))
        assert "- `mkdir drafts`" in came and "git rm" not in came and "git add" not in came
        assert [(c["command"], c["asked"]) for c in sf.waiting()] == [
            ("git rm -f notes.txt", "what is the state of it?"), ("mkdir drafts", "what is the state of it?")]
    finally:
        rc.agreed_task_var.reset(token)


@pytest.mark.parametrize("said", ["run the commands yourself", "run the damn commands yourself!", "run that command",
                                  "Eli, run the command please", "run them", "go ahead and run them"])
def test_telling_eli_to_run_its_commands_is_not_an_app_or_talk(turn, said):
    turn("")
    sf._offer(sf.as_offers(sf.proposed("```bash\ngit add notes.txt\n```")))
    assert [c["command"] for c in _agreed(said).get("shell", [])] == ["git add notes.txt"]


def test_with_none_waiting_it_says_so(turn, monkeypatch):
    turn("")
    monkeypatch.setattr(sf, "_turns", lambda: [])
    assert _agreed("run the command please") .get("shell") == []
    assert "nothing ran" in sf.run([], "run the command please")


def test_run_it_runs_what_can_be_put_back_and_the_rest_wait_for_the_word(turn):
    project = turn("run it")
    items = sf.as_offers(sf.proposed("```bash\ngit add notes.txt\ngit rm -f notes.txt\n```"))
    came = sf.run(items, "run it")
    assert "`git add notes.txt` ran" in came and "Not run yet" in came and (project / "notes.txt").exists()
    assert sf.run(sf.waiting(), "Confirmed, run the commands") and not (project / "notes.txt").exists()
    assert sf.waiting() == []


@pytest.mark.parametrize("said,word", [("confirm", True), ("Confirmed, run the commands", True), ("run it", False),
                                       ("yes", False), ("no, i don't confirm", False)])
def test_only_the_word_itself_confirms(said, word):
    assert sf.confirms(said) is word


def test_after_a_change_that_failed_the_rest_wait(turn):
    turn("run it")
    items = sf.as_offers(sf.proposed("```bash\ngit add missing.txt\ngit commit -m one\n```"))
    came = sf.run(items, "run it")
    assert "exit status 128" in came and [c["command"] for c in sf.waiting()] == ["git commit -m one"]


def test_one_can_be_picked_by_number_or_by_name():
    items = sf.as_offers(sf.proposed("```bash\nmkdir notes\ngit add notes.txt\n```"))
    assert [c["command"] for c in sf.picked(items, "the second one")] == ["git add notes.txt"]
    assert [c["command"] for c in sf.picked(items, "the mkdir one")] == ["mkdir notes"]
    assert sf.picked(items, "both") == items


def test_only_the_owner_or_an_administrator_can_say_yes(turn, monkeypatch):
    from eli.runtime import authority_gate as gate
    turn("run it")
    assert sf.may_approve()
    for kind, who, role, may in ((gate.API, "u1", "member", False), (gate.API, "u1", "admin", True),
                                 (gate.API, "operator", "", True), (gate.MCP, "x", "", False), (gate.GOAL, "", "", False)):
        monkeypatch.setattr(gate, "caller", lambda k=kind, w=who: (k, w, False))
        monkeypatch.setattr("eli.runtime.api_users.list_users", lambda r=role: [{"user_id": "u1", "role": r}] if r else [])
        assert sf.may_approve() is may, (kind, who, role)
    rc.note_turn_fact("autonomous", True)
    assert not sf.may_approve()


def test_one_they_typed_runs_at_once_when_it_can_be_put_back_and_is_put_to_them_when_not(turn):
    from eli.execution.executor_enhanced import execute
    project = turn("run rm notes.txt")
    ran = execute("SHELL_EXEC", {"cmd": "rm notes.txt"})
    assert ran["ok"] and "undo that" in ran["response"] and not (project / "notes.txt").exists()
    assert execute("UNDO", {})["ok"] and (project / "notes.txt").read_text() == "one\ntwo\n"
    subprocess.run(["git", "add", "notes.txt"], cwd=project, check=True)
    asked = execute("SHELL_EXEC", {"cmd": "git rm -f notes.txt"})
    assert asked["needs_input"] and not asked["ok"] and "confirm" in asked["response"] and (project / "notes.txt").exists()
    sf.run(_agreed("confirm, run it")["shell"], "confirm, run it")
    assert not (project / "notes.txt").exists()


def test_a_command_s_own_exit_status_is_its_answer_and_not_a_failure_of_the_shell(turn):
    from eli.execution.executor_enhanced import execute
    from eli.runtime.evidence_ledger import execution_outcome
    turn("run grep")
    none = execute("SHELL_EXEC", {"cmd": "grep three notes.txt"})
    assert none["code"] == 1 and not none["ok"] and "exit status 1" in none["response"] and "printed nothing" in none["response"]
    assert execution_outcome(none) == "ok"
    quiet = execute("SHELL_EXEC", {"cmd": "git diff"})
    assert quiet["ok"] and "ran" in quiet["response"] and "printed nothing" in quiet["response"]


def test_output_is_shown_as_it_was_printed_and_a_long_one_by_its_ends(monkeypatch):
    from eli.execution.effectors import shell
    assert "````" in shell.shown_output("cat x.md", 0, "```\n# not a heading\n```")
    assert "\x1b" not in shell.shown_output("ls", 0, "\x1b[31mred\x1b[0m")
    monkeypatch.setattr("eli.cognition.gguf_inference.context_window", lambda: 4096)
    long = shell.shown_output("cat log", 0, "\n".join(f"line {i}" for i in range(20_000)))
    assert "line 0\n" in long and "line 19999" in long and "characters left out" in long and len(long) < 10_000


def test_the_bar_shows_what_a_reply_left_waiting(monkeypatch):
    """The reply keeps it under the engine's session; the window looked under none, and Run and Dismiss never came up."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from eli.gui.widgets.command_bar import CommandBar
    from eli.kernel import engine as engine_mod
    engine = engine_mod.CognitiveEngine(auto_init_gguf=False)
    monkeypatch.setattr(engine_mod, "_engine", engine)
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)
    token = rc.turn_facts_var.set({"user_input": "tidy it", "session_id": engine.session_id})
    try:
        sf.after_reply("```bash\nmkdir drafts\n```", "tidy it")
    finally:
        rc.turn_facts_var.reset(token)
    bar = CommandBar()
    try:
        bar.refresh()
        assert app and engine.session_id and not bar.isHidden() and "mkdir drafts" in bar.text.text()
        bar._dismiss()
        assert bar.isHidden()
    finally:
        sf.on_the_desktop(pp.clear_pending_proposal)
        bar.deleteLater()


def test_the_bar_lists_what_waits_and_runs_only_what_it_shows(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    assert app is not None
    from eli.gui.widgets.command_bar import CommandBar
    monkeypatch.setattr("eli.execution.shell_gate._full_control", lambda: False)

    def offer(*lines):
        block = "\n".join(lines)
        sf.on_the_desktop(lambda: sf._offer(sf.as_offers(sf.proposed(f"```bash\n{block}\n```"))))
    bar, said = CommandBar(), []
    bar.run.connect(said.append)
    try:
        offer("mkdir drafts")
        bar.refresh()
        assert not bar.isHidden() and "mkdir drafts" in bar.text.text()
        offer("git rm -r drafts")
        bar._run()
        assert said == [] and "git rm -r drafts" in bar.text.text(), "changed since it was drawn: shown, not run"
        monkeypatch.setattr(bar, "_confirmed", lambda commands: False)
        bar._run()
        assert said == []
        monkeypatch.setattr(bar, "_confirmed", lambda commands: True)
        bar._run()
        assert len(said) == 1 and sf.confirms(said[0])
        assert [c["command"] for c in sf.on_the_desktop(lambda: _agreed(said[0]))["shell"]] == ["git rm -r drafts"]
        bar.refresh()
        bar._dismiss()
        assert bar.isHidden() and sf.on_the_desktop(sf.waiting) == []
    finally:
        sf.on_the_desktop(pp.clear_pending_proposal)
        bar.deleteLater()


def test_dig_into_timestamps_routes_to_diag():
    assert (route("yes please dig into the timestamps") or {}).get("action") == "TIMESTAMP_DIAG"


def test_that_command_is_not_opened_as_an_app():
    assert (route("run that command") or {}).get("action") != "OPEN_APP"


def test_that_command_is_from_this_conversation_not_another(monkeypatch):
    other = {"role": "assistant", "content": "```bash\nuptime\n```", "session_id": "elsewhere"}

    class _Memory:
        def get_recent_conversation(self, limit=20, session_id=None, user_id=None, **_k):
            return [r for r in [other] if session_id is None or r["session_id"] == session_id]

    monkeypatch.setattr("eli.memory.memory.get_memory", lambda *a, **k: _Memory())
    for session, found in (("this-one", []), ("elsewhere", ["uptime"])):
        token = rc.session_id_var.set(session)
        try:
            assert [c["command"] for c in sf.given()] == found
        finally:
            rc.session_id_var.reset(token)
