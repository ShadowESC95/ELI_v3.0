"""A list of rows as every page shows one: what it is and one line about it on the left, what to do with it on the right."""
from __future__ import annotations

from typing import Any, Iterable, List, Tuple

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractScrollArea, QAbstractSpinBox, QApplication, QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from eli.gui import design


def button(text: str, does, kind: str = "plain", tip: str = "") -> QPushButton:
    """A row's button, in the chat row's look."""
    made = QPushButton(text)
    made.setStyleSheet(design.button(kind))
    made.setToolTip(tip)
    made.clicked.connect(lambda _=False: does())
    return made


def switch(on: bool, does, tip: str = "") -> QPushButton:
    """A row's switch: `does(True | False)` when it is set."""
    made = QPushButton("On" if on else "Off")
    made.setCheckable(True)
    made.setChecked(on)
    made.setStyleSheet(design.switch())
    made.setToolTip(tip)
    made.toggled.connect(lambda now: (made.setText("On" if now else "Off"), does(now)))
    return made


class Chooser(QComboBox):
    """A row's list, `letters` wide; opened, it is as wide as what it holds."""

    def __init__(self, letters: int = 30):
        super().__init__()
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(letters)
        self.setStyleSheet(design.combo())

    def showPopup(self) -> None:
        self.view().setMinimumWidth(max(self.width(), self.view().sizeHintForColumn(0) + 2 * self.fontMetrics().height()))
        super().showPopup()


def field(text: str = "", letters: int = 30, hint: str = "") -> QLineEdit:
    """A row's line to type in, `letters` wide."""
    made = QLineEdit(text)
    made.setPlaceholderText(hint)
    made.setMinimumWidth(made.fontMetrics().averageCharWidth() * letters)
    return made


class Choice(QWidget):
    """Two to four answers side by side, one of them lit. It is read and set by the names a QComboBox has."""

    currentIndexChanged = Signal(int)

    def __init__(self, options: Iterable[Tuple[str, Any]], current: Any = None):
        super().__init__()
        self._data: List[Any] = []
        self._group = QButtonGroup(self)
        across = QHBoxLayout(self)
        across.setContentsMargins(0, 0, 0, 0)
        across.setSpacing(0)
        options = list(options)
        for i, (words, data) in enumerate(options):
            made = QPushButton(words)
            made.setCheckable(True)
            made.setStyleSheet(design.segment(i == 0, i == len(options) - 1))
            self._group.addButton(made, i)
            self._data.append(data)
            across.addWidget(made)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCurrentIndex(max(0, self.findData(current)))
        self._group.idToggled.connect(lambda i, on: self.currentIndexChanged.emit(i) if on else None)

    def count(self) -> int:
        return len(self._data)

    def findData(self, data: Any) -> int:
        return self._data.index(data) if data in self._data else -1

    def currentIndex(self) -> int:
        return self._group.checkedId()

    def currentData(self) -> Any:
        return self._data[self.currentIndex()] if self.currentIndex() >= 0 else None

    def setCurrentIndex(self, i: int) -> None:
        self._group.button(i).setChecked(True)

    def choose(self, data: Any) -> None:
        """The answer that stands for `data`, when there is one."""
        if self.findData(data) >= 0:
            self.setCurrentIndex(self.findData(data))


def numbers_take_typing(app: QApplication) -> None:
    """A number box that is clicked takes the number typed next, in every window of `app`. Qt puts the cursor inside what
    the box shows: a key typed into "As much as fits" is refused, and 1024 typed into 128 makes 1281024."""
    def entered(_left, now) -> None:
        if not isinstance(now, QAbstractSpinBox):
            return
        QTimer.singleShot(0, now, now.selectAll)   # after the click that came here has put the cursor
        line = now.lineEdit()
        if line.property("eliTakesTyping"):
            return
        line.setProperty("eliTakesTyping", True)

        def words_whole() -> None:
            words = now.specialValueText()
            if words and line.text() == words != line.selectedText():
                line.selectAll()
        line.cursorPositionChanged.connect(lambda *_: words_whole())
        line.selectionChanged.connect(words_whole)
    if not app.property("eliTakesTyping"):
        app.setProperty("eliTakesTyping", True)
        app.focusChanged.connect(entered)


class QuietWheel(QObject):
    """The wheel over a list or a number box scrolls the page it is on, unless the box was clicked first."""

    def __init__(self, page: QAbstractScrollArea):
        super().__init__(page)
        self._page = page

    def watch(self, inside: QWidget) -> None:
        for box in inside.findChildren(QComboBox) + inside.findChildren(QAbstractSpinBox):
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and not watched.hasFocus():
            QApplication.sendEvent(self._page.verticalScrollBar(), event)
            return True
        return False


class Fold(QWidget):
    """More of a page under one line. What it holds is made by `build()` the first time it is opened."""

    def __init__(self, title: str, build):
        super().__init__()
        self._build = build
        self.inside = None
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        self.button = QToolButton()
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setArrowType(Qt.ArrowType.RightArrow)
        self.button.setStyleSheet(f"QToolButton {{ border: none; background: transparent; color: {design.SUBTLE}; font-weight: 600; }}"
                                  f"QToolButton:hover {{ color: {design.BRAND_A}; }}")
        self.button.toggled.connect(self._shown)
        column.addWidget(self.button)

    def _shown(self, on: bool) -> None:
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        if on and self.inside is None:
            self.inside = self._build()
            self.layout().addWidget(self.inside)
        if self.inside is not None:
            self.inside.setVisible(on)

    def make_again(self) -> None:
        """What it holds changed."""
        if self.inside is not None:
            self.inside.deleteLater()
            self.inside = None
            self._shown(self.button.isChecked())


def heading(text: str, about: str = "") -> QWidget:
    """A group of rows' title, and one line about them."""
    made = QWidget()
    column = QVBoxLayout(made)
    column.setContentsMargins(2, 8, 2, 0)
    column.setSpacing(2)
    title = QLabel(text)
    title.setStyleSheet(f"font-weight: 700; color: {design.TEXT};")
    column.addWidget(title)
    if about:
        said = QLabel(about)
        said.setWordWrap(True)
        said.setStyleSheet(f"color: {design.MUTED};")
        column.addWidget(said)
    return made


def row(title: str, detail: str = "", *controls: QWidget, badge: str = "", colour: str = design.BRAND_A) -> QFrame:
    """One row. `badge`: a word or two beside the title, in `colour`. Its line of detail is its `about`."""
    made = QFrame()
    made.setObjectName("eliRow")
    across = QHBoxLayout(made)
    across.setContentsMargins(14, 10, 12, 10)
    words = QVBoxLayout()
    words.setSpacing(3)
    top = QHBoxLayout()
    name = QLabel(title)
    name.setTextFormat(Qt.TextFormat.PlainText)
    name.setWordWrap(True)
    name.setStyleSheet("font-weight: 600;")
    name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    top.addWidget(name, 1)
    if badge:
        mark = QLabel(badge)
        mark.setStyleSheet(f"color: {colour}; background: {design.alpha(colour, 0.14)}; border-radius: 8px; padding: 2px 8px;")
        top.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
    words.addLayout(top)
    made.about = QLabel(detail)
    made.about.setTextFormat(Qt.TextFormat.PlainText)
    made.about.setWordWrap(True)
    made.about.setStyleSheet(f"color: {design.MUTED};")
    made.about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    made.about.setVisible(bool(detail))
    words.addWidget(made.about)
    across.addLayout(words, 1)
    for control in controls:
        across.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return made


class Rows(QScrollArea):
    """Rows one under the other, scrolled when there are more than fit; `empty` is said when there are none."""

    def __init__(self, empty: str = ""):
        super().__init__()
        self.empty = empty
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def show_rows(self, made: Iterable[QWidget]) -> None:
        kept = self.verticalScrollBar().value()
        inside = QWidget()
        column = QVBoxLayout(inside)
        column.setContentsMargins(2, 2, 8, 2)
        column.setSpacing(8)
        made = list(made)
        if not made and self.empty:
            nothing = QLabel(self.empty)
            nothing.setWordWrap(True)
            nothing.setStyleSheet(f"color: {design.MUTED}; padding: 24px;")
            nothing.setAlignment(Qt.AlignmentFlag.AlignCenter)
            made = [nothing]
        for widget in made:
            column.addWidget(widget)
        column.addStretch(1)
        self.setWidget(inside)
        self.verticalScrollBar().setValue(kept)
