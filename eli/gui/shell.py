"""The window's frame in ELI's design (eli/gui/design.py): the ground behind every page and the rail
down the left that chooses the page, as ELI Creation Station and ELI Legal have them.

The pages stay the tabs they were (``window.tabs``): the rail shows them, one entry each with its
icon and colour, and the tab bar is hidden. Narrow or widen the rail with its button or Ctrl+B.
"""

from __future__ import annotations

from typing import Any

try:  # the binding eli/gui/qt_compat.py chose: PySide6 first
    from PySide6.QtCore import QLineF, QPointF, QRectF, QSize, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
    from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QSizePolicy, QTabWidget,
                                   QVBoxLayout, QWidget)
except ImportError:  # pragma: no cover - a source run on another binding
    try:
        from PyQt6.QtCore import QLineF, QPointF, QRectF, QSize, Qt  # type: ignore[no-redef]
        from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient  # type: ignore[no-redef]
        from PyQt6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel,  # type: ignore[no-redef]
                                     QSizePolicy, QTabWidget, QVBoxLayout, QWidget)
    except ImportError:
        from PyQt5.QtCore import QLineF, QPointF, QRectF, QSize, Qt  # type: ignore[no-redef]
        from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient  # type: ignore[no-redef]
        from PyQt5.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel,  # type: ignore[no-redef]
                                     QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

from eli.gui import design, icons


def _colour(name: str, alpha: int = 255) -> QColor:
    c = QColor(name)
    c.setAlpha(alpha)
    return c


class Backdrop(QWidget):
    """ELI's ground: near-black, a faint cyan grid, a cyan glow above and a magenta glow below.
    In the light theme, the light ground alone."""

    GRID = 34
    light = False

    def paintEvent(self, event: Any) -> None:  # noqa: N802 - Qt's name
        p = QPainter(self)
        r = QRectF(self.rect())
        if self.light:
            p.fillRect(r, QColor(design.LIGHT["ground"]))
            p.end()
            return
        p.fillRect(r, QColor(design.INK))
        for colour, cx, cy, rx, strength in ((design.BRAND_A, 0.82, -0.12, 0.75, 20),
                                             (design.BRAND_B, -0.12, 1.12, 0.65, 14)):
            g = QRadialGradient(QPointF(r.width() * cx, r.height() * cy), max(r.width(), r.height()) * rx)
            g.setColorAt(0.0, _colour(colour, strength))
            g.setColorAt(1.0, _colour(colour, 0))
            p.fillRect(r, g)
        p.setPen(QPen(QColor(34, 211, 238, 11), 1))
        lines = [QLineF(x, 0.0, x, r.height()) for x in range(0, int(r.width()) + 1, self.GRID)]
        lines += [QLineF(0.0, y, r.width(), y) for y in range(0, int(r.height()) + 1, self.GRID)]
        p.drawLines(lines)  # the whole grid in one call
        p.end()


class NavButton(QAbstractButton):
    """One page in the rail: its icon in its colour, its name when the rail is wide, and a bar of
    its colour beside it while it is the page showing."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.set_title(title)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.wide = True
        self.light = False
        self._hover = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_title(self, title: str) -> None:
        self.name = design.page_name(title)
        self.icon_name, self.accent = design.page_look(title)
        self.setText(self.name)
        self.setToolTip(self.name)
        self.setAccessibleName(self.name)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        height = max(40, self.fontMetrics().height() + 22)
        return QSize(196 if self.wide else 56, height)

    def enterEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = True
        self.update()

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        self._hover = False
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(8, 2, -8, -2)
        on = self.isChecked()
        text = QColor(design.LIGHT["text"] if self.light else design.TEXT)
        muted = QColor(design.LIGHT["muted"] if self.light else design.SUBTLE)
        if on or self._hover or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            hover = QColor(design.LIGHT["hover"] if self.light else design.HOVER)
            p.setBrush(_colour(self.accent, 36) if on else hover)
            p.drawRoundedRect(r, 11, 11)
        if on:
            bar = QLinearGradient(QPointF(0, r.top()), QPointF(0, r.bottom()))
            bar.setColorAt(0.0, QColor(self.accent))
            bar.setColorAt(1.0, QColor(design.BRAND_B))
            p.setBrush(bar)
            p.drawRoundedRect(QRectF(r.left() - 7, r.top() + 9, 3.5, r.height() - 18), 2, 2)
        x = r.left() + 12 if self.wide else r.center().x() - 10
        tone = self.accent if on else (text.name() if self._hover else muted.name())
        p.drawPixmap(int(x), int(r.center().y() - 10), icons.pixmap(self.icon_name, tone, 20))
        if self.wide:
            font = QFont(self.font())
            font.setWeight(QFont.Weight.DemiBold if on else QFont.Weight.Medium)
            p.setFont(font)
            p.setPen(text if on else muted)
            p.drawText(QRectF(x + 32, r.top(), r.width() - 48, r.height()), int(Qt.AlignmentFlag.AlignVCenter),
                       self.name)
        p.end()


class Rail(QFrame):
    """The pages of ``tabs``, down the left. The tab bar itself is hidden; choosing here chooses the
    tab, and a tab chosen any other way (a shortcut, a link in the chat) is marked here too."""

    def __init__(self, tabs: QTabWidget, *, version: str = "") -> None:
        super().__init__()
        self.setObjectName("eliRail")
        self.tabs = tabs
        self.buttons: list[NavButton] = []
        self.light = False
        self.mark = QLabel()
        self.mark.setPixmap(icons.brand_mark(32))
        self.title = QLabel("ELI")
        title_font = QFont(self.title.font())
        title_font.setPointSizeF(title_font.pointSizeF() * 1.25)
        title_font.setWeight(QFont.Weight.Bold)
        self.title.setFont(title_font)
        self.sub = QLabel(f"v{version}" if version else "")
        self.sub.setStyleSheet(f"color: {design.MUTED};")
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(self.title)
        words.addWidget(self.sub)
        brand = QHBoxLayout()
        brand.setContentsMargins(18, 16, 12, 14)
        brand.setSpacing(10)
        brand.addWidget(self.mark)
        brand.addLayout(words, 1)
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 10)
        self.column.setSpacing(2)
        self.column.addLayout(brand)
        self.pages = QVBoxLayout()
        self.pages.setSpacing(2)
        self.column.addLayout(self.pages)
        self.column.addStretch(1)
        self.foot = QVBoxLayout()
        self.foot.setSpacing(2)
        self.column.addLayout(self.foot)
        self.toggle = NavButton("Narrow the rail")
        self.toggle.icon_name, self.toggle.accent = "sidebar", design.MUTED
        self.toggle.setCheckable(False)
        self.toggle.setToolTip("Narrow or widen the rail (Ctrl+B)")
        self.toggle.clicked.connect(self.flip)
        self.column.addWidget(self.toggle)
        self.wide = True
        self.setFixedWidth(212)
        tabs.currentChanged.connect(self.sync)
        tabs.tabBar().hide()
        self.rebuild()

    def rebuild(self) -> None:
        """One entry for each page, in the tabs' order; Settings at the foot, as in the other ELI
        applications. Called again whenever pages are added after the window is built."""
        for button in self.buttons:
            button.setParent(None)
            button.deleteLater()
        self.buttons = []
        for index in range(self.tabs.count()):
            button = NavButton(self.tabs.tabText(index))
            button.wide, button.light = self.wide, self.light
            button.clicked.connect(lambda _c=False, i=index: self.tabs.setCurrentIndex(i))
            (self.foot if "settings" in button.name.lower() else self.pages).addWidget(button)
            self.buttons.append(button)
        self.sync(self.tabs.currentIndex())

    def sync(self, index: int) -> None:
        if len(self.buttons) != self.tabs.count():
            self.rebuild()
            return
        for i, button in enumerate(self.buttons):
            button.setChecked(i == index)

    def flip(self) -> None:
        self.wide = not self.wide
        self.title.setVisible(self.wide)
        self.sub.setVisible(self.wide)
        for button in [*self.buttons, self.toggle]:
            button.wide = self.wide
            button.updateGeometry()
            button.update()
        self.setFixedWidth(212 if self.wide else 72)

    def set_light(self, light: bool) -> None:
        """The light theme's rail (the dark one's colours are in eli/gui/design.py)."""
        self.light = light
        for button in [*self.buttons, self.toggle]:
            button.light = light
            button.update()
        self.setStyleSheet(
            f"QFrame#eliRail {{ background: {design.LIGHT['rail']}; border-right: 1px solid {design.LIGHT['line']}; }}"
            f" QLabel {{ color: {design.LIGHT['text']}; }}" if light else "")
