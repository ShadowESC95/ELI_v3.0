"""The Coding page and what it is made of: the answer read while it is written, the code changed and put back, the solver
followed and stopped."""
import os
import time

import pytest

from eli.coding import talk
from eli.coding.watch import PIECE, STAGE, WRITING, Watch, watching


def _read(answer: str, size: int):
    reader, kinds = talk.Reader(), {talk.WORDS: "", talk.CODE: ""}
    for i in range(0, len(answer), size):
        for kind, text in reader.feed(answer[i:i + size]):
            kinds[kind] += text
    for kind, text in reader.end():
        kinds[kind] += text
    return kinds, reader


@pytest.mark.parametrize("size", [1, 2, 3, 7, 1000])
def test_words_and_code_are_told_apart_however_the_answer_is_cut(size):
    answer = "I use `sum`.\n\n```python\ndef f():\n    return '``'\n\n```\nDone."
    kinds, reader = _read(answer, size)
    assert kinds[talk.CODE] == "def f():\n    return '``'\n\n"
    assert kinds[talk.WORDS] == "I use `sum`.\n\nDone."
    assert reader.blocks == 1 and not reader.open


def test_a_longer_fence_holds_a_shorter_one_and_an_answer_cut_short_is_known():
    kinds, reader = _read("````md\n```\nx\n```\n````\n", 4)
    assert kinds[talk.CODE] == "```\nx\n```\n" and not reader.open
    assert _read("```python\nprint(1", 5)[1].open


def test_the_solver_tells_its_stages_and_its_code_and_a_stop_ends_it(tmp_path):
    from eli.coding.agent import CodeAgent
    from eli.coding.bug_memory import BugMemory
    from eli.coding.watch import watched
    told = []

    def generate(prompt, **_):
        text = "def twice(n):\n    return 2 * n\n\nprint(twice(2))\n"
        for i in range(0, len(text), 9):
            if watched().piece(text[i:i + 9]):
                break
        return text

    def solve(watch):
        with watching(watch):
            return CodeAgent(generate=generate, bug_memory=BugMemory(db_path=tmp_path / "b.sqlite3")).solve(
                "double a number", use_dag=False, use_tests=False, beam=1, max_iterations=1)

    done = solve(Watch(lambda kind, text: told.append((kind, text))))
    assert done.code.startswith("def twice")
    stages = [text for kind, text in told if kind == STAGE]
    assert stages[:3] == ["Making a plan", "Writing the code", "Writing the code"] and "Running it" in stages
    first = told.index((WRITING, ""))
    assert "".join(t for k, t in told[first + 1:told.index((WRITING, ""), first + 1)] if k == PIECE).startswith("def twice")
    stopped = Watch(lambda *_: None)
    stopped.stop()
    assert "stopped by the user" in solve(stopped).message


# the page

@pytest.fixture
def page(own_stores):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from eli.gui.coding_tab import CodeAndTalk
    answers, asked = [], []

    def write(prompt, told):
        asked.append(prompt)
        answer = answers.pop(0)
        for i in range(0, len(answer), 5):
            if told(answer[i:i + 5]):
                break
        return answer

    made = CodeAndTalk(write)
    made.answers, made.asked = answers, asked

    def until(true):
        end = time.time() + 30
        while not true() and time.time() < end:
            app.processEvents()
            time.sleep(0.005)
        assert true()
    made.until = until

    def say(words, does, answer=None):
        if answer is not None:
            answers.append(answer)
        made.prompt.setPlainText(words)
        does.click()
        until(lambda: made._watch is None)
    made.say = say
    return made


def test_a_question_leaves_the_code_alone(page):
    page._put("x = 1\n")
    page.say("what is it?", page.ask, "A number:\n```python\nx = 2\n```\n")
    assert page.editor.toPlainText() == "x = 1\n" and not page.back.isVisibleTo(page)
    assert "A number:" in page.talk.toPlainText() and "x = 1" in page.asked[0]
    page.say("sure?", page.ask, "Yes.")
    assert "ELI: A number:" in page.asked[1] and "The user: what is it?" in page.asked[1]


def test_a_change_goes_into_the_editor_and_the_users_own_code_comes_back(page):
    page._put("x = 1\n")
    page.say("make it 2", page.change, "Two it is.\n```python\nx = 2\n```\n")
    assert page.editor.toPlainText() == "x = 2\n" and "Lines written: 1, taken out: 1." in page.talk.toPlainText()
    page.back.click()
    assert page.editor.toPlainText() == "x = 1\n"


def test_only_the_marked_part_changes_and_keeps_its_indent_beside_an_emoji(page):
    page._put("s = '😀'\ndef f():\n    a = 1\n    return a\n")
    cursor = page.editor.document().find("    a = 1")
    page.editor.setTextCursor(cursor)
    page.say("make it 5", page.change, "```python\na = 5\n```\n")
    assert page.editor.toPlainText() == "s = '😀'\ndef f():\n    a = 5\n    return a\n"
    assert "marked" in page.asked[0]


@pytest.mark.parametrize("answer", ["```python\nx = 2\ny =", "I would rather not."])
def test_an_answer_without_whole_code_changes_nothing(page, answer):
    page._put("x = 1\n")
    page.say("make it 2", page.change, answer)
    assert page.editor.toPlainText() == "x = 1\n" and "Your code is as it was." in page.talk.toPlainText()


def test_a_run_shows_what_was_printed_and_a_fault_can_be_handed_over(page):
    page._put("print('hello')\n")
    page.run.click()
    page.until(lambda: "It ran to the end." in page.output.toPlainText())
    assert "hello" in page.output.toPlainText() and not page.fix.isVisibleTo(page)
    page._put("print(1 / 0)\n")
    page.run.click()
    page.until(lambda: "ZeroDivisionError" in page.output.toPlainText())
    assert page.fix.isVisibleTo(page)
    page.answers.append("```python\nprint(1)\n```\n")
    page.fix.click()
    page.until(lambda: page._watch is None)
    assert "ZeroDivisionError" in page.asked[-1] and page.editor.toPlainText() == "print(1)\n"


def test_write_and_test_without_a_model_says_so_and_keeps_the_code(page):
    page._put("x = 1\n")
    page.say("a sorter", page.solve_btn)
    assert "no model is loaded" in page.talk.toPlainText() and page.editor.toPlainText() == "x = 1\n"


def test_a_file_is_opened_in_its_language_and_saved_where_it_came_from(page, tmp_path):
    path = tmp_path / "a.sh"
    path.write_text("echo hi\n", encoding="utf-8")
    page.file.load(path)
    assert page.lang.currentText() == "bash" and page.file.name.text() == "a.sh"
    page._put("echo ho\n")
    assert page.file.name.text() == "a.sh •"
    assert page.file.save() and path.read_text(encoding="utf-8") == "echo ho\n" and page.file.name.text() == "a.sh"
