"""The Coding page: code in an editor, and ELI beside it to talk about it, change it, or write and test something new with the
coding agent (eli/coding) while the user watches."""
from __future__ import annotations

import ast
import difflib
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QSplitter, QTabWidget, QTextEdit, QVBoxLayout, QWidget

from eli.coding import talk
from eli.coding.watch import PIECE, STAGE, WRITING, Watch, watching
from eli.gui import design
from eli.gui.code_editor import FileRow, PyCodeEditor
from eli.gui.widgets.background import start
from eli.gui.widgets.rows import Chooser, button, heading
from eli.utils.log import get_logger

log = get_logger(__name__)

_LANGS = ("python", "bash", "javascript", "typescript", "ruby", "go", "lua")


class _Ask(QPlainTextEdit):
    """Where the user writes. Enter sends, Shift+Enter starts a new line."""
    sent = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.sent.emit()
        else:
            super().keyPressEvent(event)


class CodeAndTalk(QWidget):
    _told = Signal(str, str)    # the coding agent, from its own thread
    _came = Signal(object)

    def __init__(self, write: Optional[Callable] = None):
        """`write(prompt, told)` is the loaded model's answer, each piece given to `told` as it comes."""
        super().__init__()
        self._write = write
        self._said: list = []       # (who, words) of the talk
        self._ran = ""              # what the last run gave
        self._watch: Optional[Watch] = None
        self._job = None
        self._before: Optional[str] = None     # the code before ELI changed it
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self._code_side())
        split.addWidget(self._talk_side())
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setChildrenCollapsible(False)
        QVBoxLayout(self).addWidget(split)
        self._told.connect(self._on_told)
        self._came.connect(self._on_solved)
        self._busy(False)

    def _code_side(self) -> QWidget:
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        self.editor = PyCodeEditor()
        self.file = FileRow(self.editor)
        self.lang = Chooser(9)
        self.lang.addItems(_LANGS)
        self.lang.currentTextChanged.connect(self._language)
        self.file.opened.connect(self._opened)
        self.run = button("▶ Run", self._run, tip="Runs the code shut in: no internet, and it can write only in a folder of its own.")
        for made in (self.lang, self.run):
            self.file.layout().addWidget(made)
        column.addWidget(self.file)
        column.addWidget(self.editor, 1)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFont(self.editor.font())
        self.output.setPlaceholderText("What the code prints comes here.")
        self.output.setMaximumHeight(self.fontMetrics().height() * 9)
        column.addWidget(self.output)
        return side

    def _talk_side(self) -> QWidget:
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(heading("Work on it with ELI", "Mark a part of the code to speak about just that part."))
        self.talk = QTextEdit()
        self.talk.setReadOnly(True)
        column.addWidget(self.talk, 1)
        self.state = QLabel("")
        self.state.setStyleSheet(f"color: {design.BRAND_A};")
        across = QHBoxLayout()
        across.addWidget(self.state, 1)
        self.fix = button("Fix it", lambda: self._send(True, "The last run went wrong. Put it right."))
        self.back = button("Put mine back", self._put_back, tip="The code as it was before ELI changed it.")
        for made in (self.fix, self.back):
            made.hide()
            across.addWidget(made)
        column.addLayout(across)
        self.prompt = _Ask()
        self.prompt.setPlaceholderText("Ask about the code, say what to change, or say what to write…")
        self.prompt.setMaximumHeight(self.fontMetrics().height() * 5)
        self.prompt.sent.connect(lambda: self._send(False))
        column.addWidget(self.prompt)
        buttons = QHBoxLayout()
        self.ask = button("Ask", lambda: self._send(False), "send", "ELI answers here; your code stays as it is. (Enter)")
        self.change = button("Change the code", lambda: self._send(True), tip="ELI writes the change into the editor while you watch.")
        self.solve_btn = button("Write and test", self._solve, tip="The coding agent plans it, writes it, runs it, tests it and "
                                                                  "corrects it until it works. It also shows in Tasks.")
        self.mode = Chooser(8)
        for words, mode in (("Thorough", "thorough"), ("Quick", "quick")):
            self.mode.addItem(words, mode)
        self.mode.setToolTip("How long Write and test tries: Thorough builds it in parts and tries several ways; Quick tries once or twice.")
        self.stop = button("Stop", self._stop, "stop")
        for made in (self.ask, self.change, self.solve_btn, self.mode, self.stop):
            buttons.addWidget(made)
        buttons.addStretch(1)
        column.addLayout(buttons)
        return side

    # the talk

    def _say(self, who: str, words: str = "") -> None:
        cursor = QTextCursor(self.talk.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        look = QTextCharFormat()
        look.setForeground(design.colour(design.BRAND_A if who == "ELI" else design.SUBTLE))
        look.setFontWeight(700)
        if not self.talk.document().isEmpty():
            cursor.insertBlock()
            cursor.insertBlock()
        cursor.insertText(f"{who}: ", look)
        self._add(words)

    def _add(self, words: str, code: bool = False) -> None:
        cursor = QTextCursor(self.talk.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        look = QTextCharFormat()
        look.setForeground(design.colour(design.GOOD if code else design.TEXT))
        if code:
            look.setFontFamilies([self.editor.font().family(), "monospace"])
        cursor.insertText(words, look)
        self.talk.verticalScrollBar().setValue(self.talk.verticalScrollBar().maximum())

    def _busy(self, on: bool, words: str = "") -> None:
        for made in (self.ask, self.change, self.solve_btn, self.mode, self.fix, self.back, self.run, self.lang):
            made.setEnabled(not on)
        self.file.setEnabled(not on)
        self.editor.setReadOnly(on)
        self.stop.setVisible(on)
        self.state.setText(words)

    def _stop(self) -> None:
        if self._watch is not None:
            self._watch.stop()
            self.state.setText("Stopping…")
            if self._job is not None:
                from eli.runtime.background_tasks import get_background_tasks
                if get_background_tasks().cancel(self._job):    # it had not begun
                    self._on_solved({"error": "stopped before it began"})

    def _fitted(self, request: str, change: bool, code: str, part: str) -> str:
        """The question, with as much of the talk as the model can read beside it; "" when not even the code fits."""
        from eli.cognition.context_budget import chars_per_token, output_reserve_tokens
        from eli.cognition.gguf_inference import context_window
        window = context_window()
        reserve = output_reserve_tokens(0, window)
        room = (window - reserve) * chars_per_token() - (len(part or code) if change else 0)
        about = dict(code=code, language=self.lang.currentText(), part=part, ran=self._ran, change=change)
        asked = talk.ask(request, **about)
        if window and len(asked) > room:
            return ""
        said = ""
        for who, words in reversed(self._said):
            more = f"{who}: {words}\n{said}"
            if window and (len(more) > reserve * chars_per_token() or len(talk.ask(request, said=more, **about)) > room):
                break
            said = more
        return talk.ask(request, said=said.strip(), **about)

    def _send(self, change: bool, request: str = "") -> None:
        request = request or self.prompt.toPlainText().strip()
        if not request or self._watch is not None:
            return
        self._say("You", request)
        if self._write is None:
            self._say("ELI", "I am not connected here.")
            return
        code, marked = self.editor.toPlainText(), self.editor.textCursor()
        part = marked.selectedText().replace("\u2029", "\n")
        asked = self._fitted(request, change, code, part) or (part and self._fitted(request, change, part, ""))
        if not asked:
            self._say("ELI", "That is more than the loaded model can read at once. Mark the part you mean and ask again.")
            return
        self.prompt.clear()
        self._said.append(("The user", request))
        self._watch = watch = Watch(lambda *_: None)
        self._reader, self._changing, self._part = talk.Reader(), change, part
        self._spot = marked if part else None
        self._before, before = (code if change else self._before), self._before
        self._older, self._words, self._new = before, "", ""
        self._say("ELI")
        self._busy(True, "Changing the code…" if change else "Reading the code…")
        start(lambda tell: self._write(asked, lambda piece: (tell(piece), watch.stopped)[1]), self._on_answer, self._on_piece)

    def _on_piece(self, piece: str) -> None:
        self._take(self._reader.feed(piece))

    def _take(self, came) -> None:
        for kind, text in came:
            if kind == talk.WORDS:
                self._words += text
                self._add(text)
            elif self._changing and self._reader.blocks <= 1:
                if not self._new:
                    self._empty(self._spot)
                self._new += text
                self._type(text)
            else:
                self._add(text, code=True)

    def _on_answer(self, came) -> None:
        self._take(self._reader.end())
        stopped, self._watch = self._watch.stopped, None
        self._busy(False)
        if isinstance(came, dict) and came.get("__error__"):
            self._add(f"I could not answer: {came['__error__']}.")
            stopped = True
        elif self._words.strip():
            self._said.append(("ELI", self._words.strip()))
        if not self._changing:
            return
        if not self._new or stopped or self._reader.open:
            if self._new:
                self._put(self._before)
            self._add("\nYour code is as it was." + ("" if stopped or not self._new else " The answer broke off before the code was whole."))
            self._before = self._older
            return
        self._settle_part()
        self._changed()

    def _settle_part(self) -> None:
        """A part changed keeps the indent and the ending the marked part had."""
        if not self._part:
            return
        first = next((ln for ln in self._part.splitlines() if ln.strip()), "")
        came = next((ln for ln in self._new.splitlines() if ln.strip()), "")
        indent = first[:len(first) - len(first.lstrip())]
        marked_whole = self._head.rpartition("\n")[2] == ""
        new = self._new.rstrip("\n") + ("\n" if self._part.endswith("\n") else "")
        if indent and marked_whole and came == came.lstrip():
            new = "".join(indent + ln if ln.strip() else ln for ln in new.splitlines(keepends=True))
        elif not marked_whole:
            new = new[len(new) - len(new.lstrip(" \t")):]
        self._put(self._head + new + self._tail)

    def _changed(self) -> None:
        """Say what is different now, and offer the user's own code back."""
        now = self.editor.toPlainText()
        lines = [ln[0] for ln in difflib.ndiff(self._before.splitlines(), now.splitlines())]
        said = f"\nLines written: {lines.count('+')}, taken out: {lines.count('-')}."
        if self.lang.currentText() == "python":
            try:
                ast.parse(now)
            except SyntaxError as wrong:
                said += f" Python cannot read it yet: {wrong.msg}, line {wrong.lineno}."
        self._add(said)
        self._ran = ""
        self.fix.hide()
        self.back.setVisible(bool(self._before.strip()))

    # the code

    def _empty(self, spot: Optional[QTextCursor]) -> None:
        if spot is None:
            spot = QTextCursor(self.editor.document())
            spot.select(QTextCursor.SelectionType.Document)
        around = QTextCursor(self.editor.document())
        around.setPosition(spot.selectionStart(), QTextCursor.MoveMode.KeepAnchor)
        self._head = around.selectedText().replace("\u2029", "\n")
        around.setPosition(spot.selectionEnd())
        around.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
        self._tail = around.selectedText().replace("\u2029", "\n")
        spot.removeSelectedText()
        self._spot = spot

    def _type(self, text: str) -> None:
        self._spot.insertText(text)
        self.editor.setTextCursor(self._spot)
        self.editor.ensureCursorVisible()

    def _put(self, code: str) -> None:
        """Other code in the editor, as one step the editor can undo."""
        cursor = QTextCursor(self.editor.document())
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(code)

    def _put_back(self) -> None:
        self._put(self._before or "")
        self.back.hide()

    def _language(self, name: str) -> None:
        self.editor.read_as_python(name == "python")

    def _opened(self, language: str) -> None:
        if language in _LANGS:
            self.lang.setCurrentText(language)
        self._ran, self._before = "", None
        self.output.clear()
        self.fix.hide()
        self.back.hide()

    def _run(self) -> None:
        code, language = self.editor.toPlainText(), self.lang.currentText()
        if not code.strip():
            return
        from eli.coding.sandbox import run_code
        self.run.setEnabled(False)
        self.output.setPlainText("Running…")
        start(lambda: run_code(code, language), self._on_ran)

    def _on_ran(self, came) -> None:
        self.run.setEnabled(self._watch is None)
        if isinstance(came, dict):
            self.output.setPlainText(came["__error__"])
            return
        printed = "\n".join(t.rstrip() for t in (came.stdout, came.stderr) if t.strip())
        self.output.setPlainText(printed + ("\n\n" if printed else "") + ("It ran to the end." if came.clean else came.note))
        self.output.verticalScrollBar().setValue(self.output.verticalScrollBar().maximum())
        from eli.cognition.context_budget import head_and_tail
        self._ran = head_and_tail(self.output.toPlainText())
        self.fix.setVisible(not came.clean and came.ran and self._write is not None)

    # the coding agent

    def _solve(self) -> None:
        request, code = self.prompt.toPlainText().strip(), self.editor.toPlainText()
        if not request or self._watch is not None:
            return
        language = self.lang.currentText()
        task = request + (f"\n\nStart from this code:\n```{language}\n{code}\n```" if code.strip() else "")
        self._say("You", request)
        self.prompt.clear()
        self._said.append(("The user", request))
        self._say("ELI", "I am writing it and testing it.")
        self._watch, self._before = Watch(self._told.emit), code
        self._busy(True, "Starting…")
        watch, mode = self._watch, self.mode.currentData()

        def work():
            from eli.execution.executor_enhanced import execute
            came = {"error": "it ended without an answer"}
            try:
                with watching(watch):
                    came = execute("CODE_SOLVE", {"description": task, "language": language, "mode": mode, "_no_background": True})
                return came
            except Exception as failure:
                came = {"error": str(failure)}
                raise
            finally:
                try:
                    self._came.emit(came)
                except RuntimeError:
                    log.debug("the Coding page is gone; the job is in Tasks", exc_info=True)

        from eli.runtime.background_tasks import get_background_tasks
        self._job = get_background_tasks().submit(f"CODE_SOLVE: {request.splitlines()[0]}", work)

    def _on_told(self, kind: str, text: str) -> None:
        if self._watch is None:
            return
        if kind == STAGE and not self._watch.stopped:
            self.state.setText(text + "…")
            self._add(f"\n• {text}")
        elif kind == WRITING:
            self._reader = talk.Reader()
            self._empty(None)
        elif kind == PIECE:
            for _, code in self._reader.feed(text):
                self._type(code)

    def _on_solved(self, came) -> None:
        if self._watch is None:
            return
        stopped, self._watch, self._job = self._watch.stopped, None, None
        self._busy(False)
        came = came if isinstance(came, dict) else {}
        code = came.get("code") or ""
        if not code.strip():
            self._put(self._before)
            why = "You stopped me." if stopped else f"I have nothing that works: {came.get('error') or came.get('content') or 'no reason given'}."
            self._add(f"\n{why} Your code is as it was.")
            return
        self._put(code)
        self.file.show_path(came.get("script_path") or "")
        self._changed()
        if came.get("solved"):
            said = "It runs, and passed every check I made of it."
        elif not came.get("runnable", True):
            said = f"This is as far as I got, and it does not run: {came.get('syntax_note')}."
        else:
            said = "This is the best I got; it did not pass every check, so read it before you trust it."
        self._add(f"\n{said} Saved as {came.get('script_path')}.")
        self._said.append(("ELI", said))


class CodingTab(QTabWidget):
    """The code with ELI beside it, and ELI's own tests."""

    def __init__(self, parent_window=None):
        super().__init__()
        from eli.gui.labs.test_review_tab import _TestReviewTab
        write = getattr(parent_window, "_labs_generate", None)
        self.work = CodeAndTalk(write)
        self.review = _TestReviewTab(eli_callback=write, chat_callback=getattr(parent_window, "send_to_chat", None))
        self.addTab(self.work, "Code")
        self.addTab(self.review, "Test and review ELI")
