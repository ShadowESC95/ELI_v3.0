"""A list of rows as every page shows one: what it is and one line about it on the left, what to do with it on the right."""
from __future__ import annotations

from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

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


def row(title: str, detail: str = "", *controls: QWidget, badge: str = "", colour: str = design.BRAND_A) -> QFrame:
    """One row. `badge`: a word or two beside the title, in `colour`."""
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
    if detail:
        about = QLabel(detail)
        about.setTextFormat(Qt.TextFormat.PlainText)
        about.setWordWrap(True)
        about.setStyleSheet(f"color: {design.MUTED};")
        about.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        words.addWidget(about)
    across.addLayout(words, 1)
    for control in controls:
        across.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
    return made


class Rows(QScrollArea):
    """Rows one under the other, scrolled when there are more than fit; `empty` is said when there are none."""

    def __init__(self, empty: str = ""):
        super().__init__()
        self._empty = empty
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
        if not made and self._empty:
            nothing = QLabel(self._empty)
            nothing.setWordWrap(True)
            nothing.setStyleSheet(f"color: {design.MUTED}; padding: 24px;")
            nothing.setAlignment(Qt.AlignmentFlag.AlignCenter)
            made = [nothing]
        for widget in made:
            column.addWidget(widget)
        column.addStretch(1)
        self.setWidget(inside)
        self.verticalScrollBar().setValue(kept)
