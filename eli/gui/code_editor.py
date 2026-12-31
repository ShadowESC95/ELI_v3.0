"""ELI's own code editor for the IDE, on QPlainTextEdit (QScintilla has no PySide6 binding)."""

from pathlib import Path
from typing import Optional

from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QSizePolicy, QTextEdit, QWidget
from PySide6.QtCore import Qt, QRect, QSize, Signal
from PySide6.QtGui import QColor, QPainter, QTextFormat, QFont, QSyntaxHighlighter, QTextCharFormat

import re

from eli.gui.widgets.rows import button


def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Weight.Bold)
    if italic:
        f.setFontItalic(True)
    return f


class PythonHighlighter(QSyntaxHighlighter):
    """Regex-rule Python highlighter with triple-quoted-string block states."""

    _KEYWORDS = (
        "False None True and as assert async await break class continue def del "
        "elif else except finally for from global if import in is lambda nonlocal "
        "not or pass raise return try while with yield match case"
    ).split()
    _BUILTINS = (
        "abs all any bin bool bytes callable chr classmethod compile complex dict "
        "dir divmod enumerate eval exec filter float format frozenset getattr "
        "globals hasattr hash help hex id input int isinstance issubclass iter len "
        "list locals map max min next object oct open ord pow print property range "
        "repr reversed round set setattr slice sorted staticmethod str sum super "
        "tuple type vars zip Exception BaseException ValueError TypeError KeyError "
        "IndexError RuntimeError StopIteration NotImplementedError OSError"
    ).split()

    def __init__(self, document):
        super().__init__(document)
        kw = "|".join(self._KEYWORDS)
        bi = "|".join(self._BUILTINS)
        self._rules = [
            (re.compile(rf"\b(?:{kw})\b"), _fmt("#c678dd", bold=True)),
            (re.compile(rf"\b(?:{bi})\b"), _fmt("#56b6c2")),
            (re.compile(r"\bself\b|\bcls\b"), _fmt("#e06c75", italic=True)),
            (re.compile(r"(?<=\bdef\s)\w+|(?<=\bclass\s)\w+"), _fmt("#61afef", bold=True)),
            (re.compile(r"@\w[\w.]*"), _fmt("#d19a66")),
            (re.compile(r"\b\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?\b|\b0[xXbBoO][\da-fA-F_]+\b"),
             _fmt("#d19a66")),
            (re.compile(r"(?:[rbuf]{0,2})'(?:[^'\\]|\\.)*'|(?:[rbuf]{0,2})\"(?:[^\"\\]|\\.)*\"",
                        re.IGNORECASE), _fmt("#98c379")),
            (re.compile(r"#[^\n]*"), _fmt("#5c6370", italic=True)),
        ]
        self._tri_fmt = _fmt("#98c379")
        self._tri_open = re.compile(r"(?:[rbuf]{0,2})('''|\"\"\")", re.IGNORECASE)

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self._rules:
            for m in pattern.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)

        self.setCurrentBlockState(0)
        pos = 0
        state = self.previousBlockState()
        if state in (1, 2):
            quote = "'''" if state == 1 else '"""'
            end = text.find(quote)
            if end == -1:
                self.setFormat(0, len(text), self._tri_fmt)
                self.setCurrentBlockState(state)
                return
            self.setFormat(0, end + 3, self._tri_fmt)
            pos = end + 3
        while True:
            m = self._tri_open.search(text, pos)
            if not m:
                break
            quote = m.group(1)
            end = text.find(quote, m.end())
            if end == -1:
                self.setFormat(m.start(), len(text) - m.start(), self._tri_fmt)
                self.setCurrentBlockState(1 if quote == "'''" else 2)
                return
            self.setFormat(m.start(), end + 3 - m.start(), self._tri_fmt)
            pos = end + 3


class _LineNumberArea(QWidget):
    def __init__(self, editor: "PyCodeEditor"):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor._line_number_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor._paint_line_numbers(event)


class PyCodeEditor(QPlainTextEdit):
    """The IDE editor: line numbers, current-line highlight, Python highlighting, auto-indent, 4-space tabs."""

    def __init__(self, parent=None, highlight: bool = True):
        super().__init__(parent)
        font = QFont("Courier New", 10)
        font.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(font)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        self._line_area = _LineNumberArea(self)
        self.blockCountChanged.connect(self._update_line_area_width)
        self.updateRequest.connect(self._update_line_area)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_line_area_width()
        self._highlight_current_line()

        if highlight:
            self._highlighter = PythonHighlighter(self.document())

    def read_as_python(self, on: bool) -> None:
        self._highlighter.setDocument(self.document() if on else None)

    def _line_number_width(self) -> int:
        digits = max(3, len(str(max(1, self.blockCount()))))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_line_area_width(self, _new_count: int = 0) -> None:
        self.setViewportMargins(self._line_number_width(), 0, 0, 0)

    def _update_line_area(self, rect: QRect, dy: int) -> None:
        if dy:
            self._line_area.scroll(0, dy)
        else:
            self._line_area.update(0, rect.y(), self._line_area.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_line_area_width()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._line_area.setGeometry(QRect(cr.left(), cr.top(),
                                          self._line_number_width(), cr.height()))

    def _paint_line_numbers(self, event) -> None:
        painter = QPainter(self._line_area)
        painter.fillRect(event.rect(), QColor("#171b24"))
        block = self.firstVisibleBlock()
        block_no = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        painter.setPen(QColor("#5c6370"))
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(0, top, self._line_area.width() - 6,
                                 self.fontMetrics().height(),
                                 Qt.AlignmentFlag.AlignRight, str(block_no + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_no += 1
        painter.end()

    def _highlight_current_line(self) -> None:
        if self.isReadOnly():
            self.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor("#1e2a3a"))
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Tab and not event.modifiers():
            self.insertPlainText("    ")
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            cursor = self.textCursor()
            line = cursor.block().text()[:cursor.positionInBlock()]
            indent = line[:len(line) - len(line.lstrip())]
            if line.rstrip().endswith(":"):
                indent += "    "
            super().keyPressEvent(event)
            self.insertPlainText(indent)
            return
        super().keyPressEvent(event)


class FileRow(QWidget):
    """The file an editor shows: its name, New, Open, Save and Save as. What was written and not saved is asked about first."""
    opened = Signal(str)    # another file is in the editor: its language in small letters, "" for a new one

    def __init__(self, editor: QPlainTextEdit):
        super().__init__()
        self._editor = editor
        self.path: Optional[Path] = None
        across = QHBoxLayout(self)
        across.setContentsMargins(0, 0, 0, 0)
        self.name = QLabel()
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        across.addWidget(self.name, 1)
        for words, does in (("New", self.new), ("Open", self.open), ("Save", self.save), ("Save as", self.save_as)):
            across.addWidget(button(words, does))
        editor.document().modificationChanged.connect(lambda _: self._named())
        self._named()

    def _named(self) -> None:
        self.name.setText((self.path.name if self.path else "Not saved yet") + (" •" if self._editor.document().isModified() else ""))
        self.name.setToolTip(str(self.path or ""))

    def show_path(self, path) -> None:
        """What the editor holds is what is in `path`."""
        self.path = Path(path) if path else None
        self._editor.document().setModified(False)
        self._named()

    def _may_go(self) -> bool:
        if not self._editor.document().isModified() or not self._editor.toPlainText().strip():
            return True
        kinds = QMessageBox.StandardButton
        said = QMessageBox.question(self, "Not saved", "Save what is in the editor first?", kinds.Save | kinds.Discard | kinds.Cancel)
        return said == kinds.Discard or (said == kinds.Save and self.save())

    def new(self) -> None:
        if self._may_go():
            self._editor.setPlainText("")
            self.show_path(None)
            self.opened.emit("")

    def open(self) -> None:
        if self._may_go():
            path, _ = QFileDialog.getOpenFileName(self, "Open a file", str(self.path.parent) if self.path else "")
            if path:
                self.load(Path(path))

    def load(self, path: Path) -> None:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as failure:
            QMessageBox.critical(self, "Could not open it", str(failure))
            return
        self._editor.setPlainText(text)
        self.show_path(path)
        from eli.execution.effectors.coding import _EXTENSION_LANGUAGE
        self.opened.emit(_EXTENSION_LANGUAGE.get(path.suffix.lower(), "").lower())

    def save(self) -> bool:
        if self.path is None:
            return self.save_as()
        try:
            self.path.write_text(self._editor.toPlainText(), encoding="utf-8")
        except OSError as failure:
            QMessageBox.critical(self, "Could not save it", str(failure))
            return False
        self.show_path(self.path)
        return True

    def save_as(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(self, "Save as", str(self.path or ""))
        if not path:
            return False
        self.path = Path(path)
        return self.save()
