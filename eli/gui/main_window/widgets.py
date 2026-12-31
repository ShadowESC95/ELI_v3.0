"""Widgets the main window uses."""
from __future__ import annotations
from PySide6.QtWidgets import QAbstractSpinBox

from eli.gui.main_window._common import *  # noqa: F401,F403
from eli.gui.widgets.rows import QuietWheel


class _FlowLayout(QLayout):
    """A layout that fills left to right and wraps."""

    def __init__(self, parent=None, h_spacing: int = 8, v_spacing: int = 8):
        super().__init__(parent)
        self._items: list = []
        self._h = h_spacing
        self._v = v_spacing

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width: int) -> int:
        return self._layout(QRect(0, 0, width, 0), dry=True)

    def setGeometry(self, rect: QRect):
        super().setGeometry(rect)
        self._layout(rect, dry=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        sz = QSize()
        for it in self._items:
            sz = sz.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return sz + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect: QRect, dry: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, row_h = eff.x(), eff.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            nx = x + hint.width() + self._h
            if nx - self._h > eff.right() and row_h > 0:
                x, y = eff.x(), y + row_h + self._v
                nx = x + hint.width() + self._h
                row_h = 0
            if not dry:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x, row_h = nx, max(row_h, hint.height())
        return y + row_h - rect.y() + m.bottom()


class _CapabilityList(QListWidget):
    """Draggable list that emits the capability name via MIME text/plain."""

    def startDrag(self, supported_actions):
        item = self.currentItem()
        if not item:
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setText(item.data(Qt.ItemDataRole.UserRole) or item.text().split()[0])
        drag.setMimeData(mime)
        drag.exec(Qt.DropAction.CopyAction)


class _QABoard(QWidget):
    """Drop target for quick-action cards: each has the action's label, a Run button and a remove button."""
    changed = Signal()

    def __init__(self, execute_fn, parent=None):
        super().__init__(parent)
        self._execute_fn = execute_fn
        self._cards: dict[str, QWidget] = {}
        self._flow = _FlowLayout(self, h_spacing=10, v_spacing=10)
        self.setLayout(self._flow)
        self.setAcceptDrops(True)
        self.setMinimumHeight(120)

    def dragEnterEvent(self, event):
        if event.mimeData().hasText():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasText():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if event.mimeData().hasText():
            action = event.mimeData().text().strip()
            if action:
                self.add_card(action)
                event.acceptProposedAction()

    def add_card(self, action_name: str) -> bool:
        """Add a card for action_name. Returns False if already present."""
        if action_name in self._cards:
            return False

        card = QFrame()
        card.setFixedSize(148, 88)
        card.setStyleSheet(
            "QFrame{background:#0d1421;border:1px solid #173444;"
            "border-radius:8px;}"
            "QLabel{background:transparent;color:#dbeafe;}"
            "QPushButton{border-radius:4px;padding:3px 6px;font-size:10px;}"
        )
        vl = QVBoxLayout(card)
        vl.setContentsMargins(8, 6, 8, 6)
        vl.setSpacing(4)

        top = QHBoxLayout()
        lbl = QLabel(action_name)
        lbl.setStyleSheet("font-size:10px;font-weight:bold;color:#22d3ee;")
        lbl.setWordWrap(True)
        top.addWidget(lbl, 1)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(18, 18)
        close_btn.setStyleSheet(
            "QPushButton{background:#3b1f1f;color:#ff5d73;border:none;font-size:9px;}"
            "QPushButton:hover{background:#ff5d73;color:#fff;}"
        )
        close_btn.clicked.connect(lambda: self.remove_card(action_name))
        top.addWidget(close_btn)
        vl.addLayout(top)

        run_btn = QPushButton("▶  Run")
        run_btn.setStyleSheet(
            "QPushButton{background:#2d4a3e;color:#34f5c5;border:1px solid #3d6b56;}"
            "QPushButton:hover{background:#3d6b56;}"
            "QPushButton:pressed{background:#2a5c48;}"
        )
        run_btn.clicked.connect(lambda: self._fire(action_name))
        vl.addWidget(run_btn)

        self._flow.addWidget(card)
        self._cards[action_name] = card
        self.update()
        self.changed.emit()
        return True

    def remove_card(self, action_name: str):
        card = self._cards.pop(action_name, None)
        if card:
            self._flow.removeWidget(card)
            card.deleteLater()
            self.update()
            self.changed.emit()

    def clear_all(self):
        for name in list(self._cards.keys()):
            self.remove_card(name)

    def action_names(self) -> list:
        return list(self._cards.keys())

    def _fire(self, action_name: str):
        self._execute_fn(action_name, {})


class _ZoomableSettingsView(QGraphicsView):
    """A stack of pages in a view that zooms with Ctrl+scroll. A page fits the view's width at the current zoom, is as
    tall as it needs, and opens at its top."""
    def __init__(self, widget: QStackedWidget, parent=None):
        super().__init__(parent)
        self._inner = widget
        self._zoom = 1.0
        QuietWheel(self).watch(widget)
        for box in widget.findChildren(QAbstractSpinBox):   # a number needs no more than the room for a long one
            box.setMaximumWidth(box.fontMetrics().averageCharWidth() * 24)

        scene = QGraphicsScene(self)
        self._proxy = QGraphicsProxyWidget()
        self._proxy.setWidget(widget)
        scene.addItem(self._proxy)
        self.setScene(scene)

        self.setRenderHints(
            QPainter.RenderHint.Antialiasing |
            QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setBackgroundBrush(QBrush(QColor("#0a1019")))
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        widget.installEventFilter(self)
        widget.currentChanged.connect(self._turned)
        self._fit_inner()

    def _turned(self, _page: int) -> None:
        self._fit_inner()
        self.verticalScrollBar().setValue(0)

    def eventFilter(self, watched, event):
        if watched is self._inner and event.type() == QEvent.Type.LayoutRequest:   # a part of the page opened or closed
            self._fit_inner()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_inner()

    def _fit_inner(self):
        width, height = (max(100, int(side / self._zoom)) for side in (self.viewport().width(), self.viewport().height()))
        page = self._inner.currentWidget()
        needs = page.heightForWidth(width) if page.hasHeightForWidth() else page.sizeHint().height()
        self._inner.setFixedSize(width, max(height, needs))
        self.setSceneRect(0, 0, width, max(height, needs))

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            factor = 1.08 if delta > 0 else (1.0 / 1.08)
            new_zoom = max(0.55, min(2.0, self._zoom * factor))
            if abs(new_zoom - self._zoom) > 0.001:
                change = new_zoom / self._zoom
                self._zoom = new_zoom
                self.scale(change, change)
                self._fit_inner()
            event.accept()
        else:
            super().wheelEvent(event)

    def zoom_reset(self):
        self.resetTransform()
        self._zoom = 1.0
        self._fit_inner()

    def zoom_in(self):
        new_zoom = min(2.0, self._zoom * 1.08)
        if abs(new_zoom - self._zoom) > 0.001:
            change = new_zoom / self._zoom
            self._zoom = new_zoom
            self.scale(change, change)
            self._fit_inner()

    def zoom_out(self):
        new_zoom = max(0.55, self._zoom / 1.08)
        if abs(new_zoom - self._zoom) > 0.001:
            change = new_zoom / self._zoom
            self._zoom = new_zoom
            self.scale(change, change)
            self._fit_inner()


class _MiniTelemetryGraph(QWidget):
    """Small sparkline-style history graph for live runtime telemetry."""

    def __init__(self, accent: str = "#22d3ee", parent=None):
        super().__init__(parent)
        self._values: list[float] = []
        self._accent = QColor(accent)
        self.setMinimumHeight(72)

    def set_values(self, values: List[float]):
        self._values = [max(0.0, min(100.0, float(v))) for v in values]
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect().adjusted(1, 1, -1, -1)
        if rect.width() <= 0 or rect.height() <= 0:
            return

        p.setPen(QPen(QColor("#283142"), 1))
        p.setBrush(QColor("#11151d"))
        p.drawRoundedRect(rect, 6, 6)

        if len(self._values) < 2:
            p.setPen(QColor("#5f6f86"))
            p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "Waiting for samples...")
            return

        path = QPainterPath()
        area = QPainterPath()
        x_step = rect.width() / max(1, len(self._values) - 1)
        bottom = rect.bottom()

        points: list[QPointF] = []
        for idx, value in enumerate(self._values):
            x = rect.left() + (idx * x_step)
            y = rect.bottom() - ((value / 100.0) * rect.height())
            points.append(QPointF(x, y))

        path.moveTo(points[0])
        for pt in points[1:]:
            path.lineTo(pt)

        area.moveTo(rect.left(), bottom)
        for pt in points:
            area.lineTo(pt)
        area.lineTo(rect.right(), bottom)
        area.closeSubpath()

        fill = QColor(self._accent)
        fill.setAlpha(58)
        p.setPen(QPen(self._accent, 2))
        p.setBrush(fill)
        p.drawPath(area)
        p.drawPath(path)


class _GlobalScrollZoom(QObject):
    """Intercepts Ctrl+Wheel app-wide and zooms the application font, which cascades to every widget
    that has not locked its own point size."""

    _MIN_POINT = 7
    _MAX_POINT = 28

    def eventFilter(self, obj, event):
        try:
            if event.type() != QEvent.Type.Wheel:
                return False
            mods = event.modifiers()
            if not (mods & Qt.KeyboardModifier.ControlModifier):
                return False

            angle = event.angleDelta().y() if hasattr(event, "angleDelta") else 0
            if angle == 0 and hasattr(event, "pixelDelta"):
                angle = event.pixelDelta().y()
            if angle == 0:
                return False
            step = 1 if angle > 0 else -1

            app = QApplication.instance()
            if app is not None:
                f = app.font()
                cur = f.pointSize() if f.pointSize() > 0 else 9
                new_size = max(self._MIN_POINT, min(self._MAX_POINT, cur + step))
                if new_size != cur:
                    f.setPointSize(new_size)
                    app.setFont(f)
                    for w in app.topLevelWidgets():
                        try:
                            w.setFont(f)
                            for child in w.findChildren(QWidget):
                                if child.font().pointSize() == cur or child.font().pointSize() <= 0:
                                    cf = child.font()
                                    cf.setPointSize(new_size)
                                    child.setFont(cf)
                        except Exception:
                            log.debug("suppressed exception", exc_info=True)
                        try:
                            if hasattr(w, "apply_theme"):
                                w.apply_theme()
                        except Exception:
                            log.debug("suppressed exception", exc_info=True)
            event.accept()
            return True
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        return False
