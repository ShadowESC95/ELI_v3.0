"""What a message asks of a file, a folder or a document (routing/files.py), and the actions finding it by the name it was given."""
import os

import pytest

from eli.execution.effectors.registry import get as handler
from eli.execution.router_enhanced import route


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home folder with a few things in it, and nothing of the kind where ELI was started."""
    for name, held in {"notes/plan.txt": "sow the beans in may", "Documents/orbit notes.txt": "the moon is moving away",
                       "Documents/sums.csv": "item,count\nbeans,4\n", "kite/gate.py": "print(1)\n"}.items():
        made = tmp_path / name
        made.parent.mkdir(parents=True, exist_ok=True)
        made.write_text(held, encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_DOCUMENTS_DIR", str(tmp_path / "Documents"))
    monkeypatch.setenv("XDG_DOWNLOAD_DIR", str(tmp_path / "Downloads"))
    monkeypatch.chdir(tmp_path / "kite")
    return tmp_path


def _asked(said):
    out = route(said)
    return out["action"], {k: v for k, v in (out.get("args") or {}).items() if k not in ("instruction", "raw", "_raw_user_text", "said", "message")}


@pytest.mark.parametrize("said,action,path", [
    ("read ~/notes/plan.txt", "READ_FILE", "notes/plan.txt"),
    ("what's in ~/notes/plan.txt?", "READ_FILE", "notes/plan.txt"),
    ("show me the contents of ~/notes/plan.txt", "READ_FILE", "notes/plan.txt"),
    ("read ~/notes/plan.txt and tell me what it says", "READ_FILE", "notes/plan.txt"),
    ("read ~/notes/plan.txt and tell me what's missing", "SUMMARIZE_FILE", "notes/plan.txt"),
    ("i made ~/notes/plan.txt. can you read it", "READ_FILE", "notes/plan.txt"),
    ("have a look at ~/notes/plan.txt", "SUMMARIZE_FILE", "notes/plan.txt"),
    ("what does ~/notes/plan.txt say about beans", "SUMMARIZE_FILE", "notes/plan.txt"),
    ("what is in ~/notes?", "LIST_DIR", "notes"),
    ("ls ~/notes", "LIST_DIR", "notes"),
    ("list the files in my documents", "LIST_DIR", "Documents"),
    ("look at ~/Documents/sums.csv", "ANALYZE_CSV", "Documents/sums.csv"),
    ("fix the bugs in ~/kite/gate.py", "FIX_FILE", "kite/gate.py"),
])
def test_a_place_that_is_said_is_the_one_read(home, said, action, path):
    assert _asked(said) == (action, {"path": str(home / path)})


@pytest.mark.parametrize("said,action,args", [
    ("read a.txt, b.txt and c.txt", "MULTI_COMMAND", {"commands": ["read a.txt", "read b.txt", "read c.txt"]}),
    ("read a.txt and b.txt and open spotify", "MULTI_COMMAND", {"commands": ["read a.txt", "read b.txt", "open spotify"]}),
    ("read a.txt and b.txt and compare them", "EXECUTE_GOAL", {"goal": "read a.txt and b.txt and compare them"}),
    ("read a.txt and b.txt and tell me which is longer", "EXECUTE_GOAL", {"goal": "read a.txt and b.txt and tell me which is longer"}),
    ("show me sales.csv", "READ_FILE", {"path": "sales.csv"}),
    ("read photo.png", "ANALYZE_IMAGE", {"path": "photo.png"}),
    ("convert report.md to pdf", "CONVERT_DOCUMENT", {"source": "report.md", "format": "pdf"}),
    ("write 'buy milk' to shopping.txt", "CREATE_FILE", {"content": "buy milk", "path": "shopping.txt"}),
    ("write an article for my blog about bread", "GENERATE_DOCUMENT", {"topic": "bread", "format": "md", "doc_type": "article"}),
    ("list files in the current directory", "LIST_DIR", {"path": "."}),
    ("new folder", "CREATE_FOLDER", {"name": ""}),
])
def test_each_thing_named_and_everything_asked_of_it_is_kept(said, action, args):
    """Only the first of several files was read, and a whole sentence was taken for a path."""
    assert _asked(said) == (action, args)


@pytest.mark.parametrize("said,action,key,at", [
    ("create a folder called blue boat", "CREATE_FOLDER", "name", "~/blue boat"),
    ("make a folder called made in japan", "CREATE_FOLDER", "name", "~/made in japan"),
    ("create a folder in documents called blue boat", "CREATE_FOLDER", "name", "~/Documents/blue boat"),
    ("create a folder called blue boat in documents", "CREATE_FOLDER", "name", "~/Documents/blue boat"),
    ("create a file called tide tables.txt containing high at noon", "CREATE_FILE", "path", "tide tables.txt"),
    ("write a file called plan.md in documents", "CREATE_FILE", "path", "~/Documents/plan.md"),
    ("read the file tide tables.txt", "READ_FILE", "path", "tide tables.txt"),
    ("open the file tide tables.txt", "OPEN_FILE_SYSTEM", "path", "tide tables.txt"),
    ("open tide tables.pdf", "OPEN_FILE_SYSTEM", "path", "tide tables.pdf"),
    ("make a folder called blue boat and a file called tides.txt", "EXECUTE_GOAL", "goal", "make a folder called blue boat and a file called tides.txt"),
    ("create a folder called salt and pepper", "CREATE_FOLDER", "name", "~/salt and pepper"),
    ("open your summary.md", "OPEN_FILE_SYSTEM", "path", "summary.md"),
    ("open ~/kite/tide tables.txt and read it", "MULTI_COMMAND", "commands", ["open ~/kite/tide tables.txt", "read it"]),
])
def test_a_name_with_spaces_is_the_whole_name(home, said, action, key, at):
    """Any path with a space was taken for a line of the shell, so "make a folder called blue boat" made none and was
    answered as talk, and "tide tables.txt" was written to "tables.txt"."""
    out = route(said)
    assert (out["action"], out["args"][key]) == (action, str(home / at[2:]) if str(at).startswith("~/") else at), out


def test_a_line_of_the_shell_is_still_no_name(home):
    from eli.execution.route_contracts import cannot_take
    for line in ("ls ~/kite | wc -l", "~/kite; rm -rf ~/notes", "/kite --force", f"{os.path.realpath(os.sys.executable)} gate.py"):
        assert cannot_take("make a folder", {"action": "CREATE_FOLDER", "args": {"name": line}}), line


@pytest.mark.parametrize("said", [
    "have you read the hobbit", "can you read pdfs", "i read a good book about files", "the documents are templates",
    "ls /tmp should not be blocked", "summarise the idea of gravity in one sentence",
    "how big is the moon", "my disk is full", "fix it", "write a report for me"])
def test_words_about_files_open_none(said):
    assert route(said)["action"] in ("CHAT", "GENERATE_SCRIPT")


@pytest.mark.skipif(os.name == "nt", reason="the shell line is another there")
@pytest.mark.parametrize("said,line", [
    ("how big is my downloads folder", "du -sh {home}/Downloads"), ("how much space is left on my disk", "df -h"),
    ("find kites.txt", "find {home} -not -path '*/.*' -iname kites.txt"),
    ("find kites.txt in my documents", "find {home}/Documents -not -path '*/.*' -iname kites.txt")])
def test_size_and_whereabouts_are_looked_up_on_this_machine(home, said, line):
    """"Find report.pdf" opened a browser, and a folder's size was guessed at."""
    assert _asked(said) == ("SHELL_EXEC", {"cmd": line.format(home=home)})


def test_a_bare_name_is_found_where_the_user_keeps_it(home):
    """Only a PDF was looked for by name; any other file had to be where ELI was started."""
    for said in ("read orbit notes.txt", "show me the orbit notes.txt file"):
        asked = route(said)
        done = handler(asked["action"])(asked["action"], asked["args"])
        assert done["ok"] and "the moon is moving away" in done["content"], (said, done)
    assert "beans" in str(handler("ANALYZE_CSV")("ANALYZE_CSV", route("analyse sums.csv")["args"]))
    missing = handler("READ_FILE")("READ_FILE", route("read nowhere_at_all.txt")["args"])
    assert missing["ok"] is False and "nowhere_at_all.txt" in missing["content"]


@pytest.mark.parametrize("action,answer,then", [
    ("CREATE_FOLDER", "harvest", "CREATE_FOLDER"), ("CREATE_FILE", "harvest.txt", "CREATE_FILE"), ("CONVERT_DOCUMENT", "plan.md", "CONVERT_DOCUMENT"),
    ("SUMMARIZE_FILE", "plan.md", "SUMMARIZE_FILE"), ("ANALYZE_IMAGE", "gate.png", "ANALYZE_IMAGE"), ("GENERATE_DOCUMENT", "tides", "GENERATE_DOCUMENT")])
def test_what_is_missing_is_asked_for_and_the_answer_completes_it(action, answer, then):
    from eli.runtime.pending_proposal import detail_of, is_the_detail
    asked = handler(action)(action, {})
    waits = asked["awaiting"]
    assert asked["asks_user"] and asked["content"].endswith("?") and is_the_detail(answer, waits["needs"])
    completed = route(waits["command"].format(answer=detail_of(answer, waits["needs"])))
    assert completed["action"] == then and any(str(v).endswith(answer) for v in completed["args"].values())


def test_a_fix_is_told_what_was_asked_of_it():
    assert route("fix gate.py so that it prints two")["args"] == {"path": "gate.py", "instruction": "fix gate.py so that it prints two"}
    assert route("fix the bugs in gate.py")["args"] == {"path": "gate.py"}
