"""A code block longer than the chat has room for shows its start and its end, with a line between them that brings the rest."""
from __future__ import annotations

from typing import List

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFontMetrics, QTextBlock, QTextCharFormat, QTextCursor

_LINK = "eli-rest:"


class LongOutput(QObject):
    """Folds the long code blocks of `view`, a QTextEdit, and unfolds the one whose line is clicked."""

    def __init__(self, view):
        super().__init__(view)
        self._view, self._rest = view, []
        view.viewport().installEventFilter(self)

    def _room(self) -> int:
        """Lines the chat shows at once."""
        return max(2, self._view.viewport().height() // max(1, QFontMetrics(self._view.font()).lineSpacing()))

    def fold(self, start: int) -> None:
        """Fold what is too long from position `start` on."""
        runs: List[List[QTextBlock]] = [[]]
        block = self._view.document().findBlock(start)
        while block.isValid():
            if block.blockFormat().nonBreakableLines():
                runs[-1].append(block)
            elif runs[-1]:
                runs.append([])
            block = block.next()
        room = self._room()
        for run in reversed([r for r in runs if len(r) > room]):
            first, last = run[room // 2], run[-(room // 2)]
            cursor = QTextCursor(first)
            cursor.setPosition(last.position() - 1, QTextCursor.MoveMode.KeepAnchor)
            hidden = cursor.selectedText().replace("\u2029", "\n")
            link = QTextCharFormat(first.charFormat())
            link.setAnchor(True)
            link.setAnchorHref(f"{_LINK}{len(self._rest)}")
            link.setFontUnderline(True)
            self._rest.append((hidden, first.charFormat()))
            cursor.insertText(f"… show the other {hidden.count(chr(10)) + 1:,} lines …", link)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            at = event.position().toPoint()
            link = self._view.anchorAt(at)
            if link.startswith(_LINK):
                self._show(int(link[len(_LINK):]), self._view.cursorForPosition(at))
                return True
        return super().eventFilter(watched, event)

    def _show(self, n: int, cursor: QTextCursor) -> None:
        hidden, as_it_was = self._rest[n]
        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(hidden, as_it_was)
