"""ELI's design, as every ELI application draws it (ELI Creation Station, ELI Legal): a near-black
ground with a faint cyan grid, glass panels edged with cyan hairlines, ELI's cyan-to-magenta for
the one thing that matters most on a screen, and each page its own colour in the rail.

    stylesheet()          the dark theme (apply_theme); the light theme keeps the system's look
    button(kind)          a stylesheet for one of the chat's buttons: "send", "stop", "plain",
                          or a switch that lights in its colour when on (switch(colour))
    combo()               the chat's small choosers
    page_look(title)      a page's icon and colour in the rail, from its tab's title
"""

from __future__ import annotations

import re

INK = "#05070d"
SURFACE = "#0a1019"
RAISED = "#0d1421"
HOVER = "#111b2b"
PRESSED = "#16233a"
LINE = "#11232f"
LINE_STRONG = "#173444"
TEXT = "#dbeafe"
SUBTLE = "#a9bfdc"
MUTED = "#8aa4c8"
FAINT = "#5b6b86"
BRAND_A = "#22d3ee"
BRAND_B = "#f637ec"
ON_BRAND = "#04121a"
GOOD = "#34f5c5"
WARN = "#ffd166"
BAD = "#ff5d73"
VIOLET = "#a78bfa"
GLASS = "rgba(13,20,33,0.62)"
HAIRLINE = "rgba(64,224,255,0.15)"

LIGHT = {"ground": "#f4f6fb", "rail": "#eceff6", "text": "#1f2937", "muted": "#5b6474",
         "hover": "#e2e7f1", "line": "#d5dbe7"}


def colour(name: str):
    """One of these colours as Qt wants it."""
    from PySide6.QtGui import QColor
    return QColor(name)


def alpha(colour: str, a: float) -> str:
    c = colour.lstrip("#")
    r, g, b = (int(c[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{max(0.0, min(1.0, a)):.3f})"


_PAGES = (
    ("chat", "message", BRAND_A), ("proactive", "sparkles", BRAND_B), ("quick", "bolt", "#facc15"),
    ("screen", "maximize", "#38bdf8"), ("files", "folder", "#ffd166"), ("memory", "layers", "#34d399"), ("labs", "cube", VIOLET),
    ("coding", "code", "#60a5fa"), ("ide", "code", "#60a5fa"), ("tasks", "calendar", GOOD),
    ("report", "file", "#fb923c"), ("world", "star", "#2dd4bf"),
    ("audit", "shield", "#ffd166"), ("extensions", "grid", "#a3e635"), ("settings", "settings", MUTED),
    ("habits", "clock", GOOD), ("self-improve", "refresh", VIOLET),
)


def page_name(title: str) -> str:
    """A tab's title without its emoji: "💬 Chat" → "Chat"."""
    return re.sub(r"^[^\w(]+", "", str(title or "")).strip() or str(title or "")


def page_look(title: str) -> tuple[str, str]:
    """(icon, colour) for a page, from its tab's title."""
    low = page_name(title).lower()
    for key, icon, colour in _PAGES:
        if key in low:
            return icon, colour
    return "dot", BRAND_A


_BASE = (
    "QPushButton {{ color: {text}; font-weight: 600; border-radius: 12px; padding: 3px 11px;"
    " min-height: 24px; max-height: 28px; border: 1px solid {line}; background: {bg}; }}"
    "QPushButton:hover {{ background: {hover}; border-color: {hover_line}; }}"
    "QPushButton:disabled {{ color: {faint}; background: {surface}; border-color: {line}; }}"
)


def button(kind: str = "plain") -> str:
    """The chat row's buttons: "send" in ELI's colours, "stop" in red, "plain" quiet."""
    if kind == "send":
        return (
            "QPushButton { color: %s; font-weight: 700; border-radius: 12px; padding: 3px 16px;"
            " min-height: 24px; max-height: 28px; border: none;"
            " background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 %s, stop:1 %s); }"
            "QPushButton:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #43dcf1,"
            " stop:1 #f856ef); }"
            "QPushButton:disabled { color: %s; background: %s; }"
        ) % (ON_BRAND, BRAND_A, BRAND_B, FAINT, HOVER)
    if kind == "stop":
        return _BASE.format(text=BAD, line=alpha(BAD, 0.5), bg=alpha(BAD, 0.14), hover=alpha(BAD, 0.26),
                            hover_line=BAD, faint=FAINT, surface=SURFACE)
    return _BASE.format(text=SUBTLE, line=LINE_STRONG, bg=SURFACE, hover=HOVER, hover_line="#3b4560",
                        faint=FAINT, surface=SURFACE)


def switch(on: str = GOOD, off_warn: str = "") -> str:
    """A switch in the chat row: quiet when off (or tinted ``off_warn`` when off matters), lit in
    ``on`` when on."""
    base = button("plain")
    lit = (
        f"QPushButton:checked {{ color: {on}; background: {alpha(on, 0.15)}; border: 1px solid {alpha(on, 0.6)}; }}"
        f"QPushButton:checked:hover {{ background: {alpha(on, 0.25)}; }}"
    )
    if off_warn:
        lit += (f"QPushButton:!checked {{ color: {off_warn}; background: {alpha(off_warn, 0.10)};"
                f" border: 1px solid {alpha(off_warn, 0.45)}; }}")
    return base + lit


def segment(first: bool, last: bool) -> str:
    """One answer of a Choice (widgets/rows.py): the answers touch, and the one chosen is lit."""
    left, right = ("10px" if first else "0"), ("10px" if last else "0")
    return (
        f"QPushButton {{ color: {MUTED}; background: {SURFACE}; border: 1px solid {LINE_STRONG}; font-weight: 600;"
        f" padding: 4px 14px; min-height: 22px; border-top-left-radius: {left}; border-bottom-left-radius: {left};"
        f" border-top-right-radius: {right}; border-bottom-right-radius: {right}; }}"
        f"QPushButton:hover {{ color: {TEXT}; background: {HOVER}; }}"
        f"QPushButton:checked {{ color: {ON_BRAND}; background: {BRAND_A}; border-color: {BRAND_A}; }}"
        f"QPushButton:disabled {{ color: {FAINT}; }}")


def combo() -> str:
    return (
        f"QComboBox {{ background: {SURFACE}; color: {SUBTLE}; border: 1px solid {LINE_STRONG};"
        " border-radius: 12px; padding: 2px 10px; min-height: 24px; max-height: 28px; }"
        f"QComboBox:hover {{ border-color: {alpha(BRAND_A, 0.6)}; color: {TEXT}; }}"
        "QComboBox::drop-down { border: none; width: 18px; }"
        f"QComboBox QAbstractItemView {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE_STRONG};"
        f" selection-background-color: {HOVER}; outline: none; }}"
    )


def stylesheet() -> str:
    """The whole application's look in the dark theme. No size is in pixels of type: zooming changes
    the application's font, and the theme is applied again after it (eli/gui/main_window)."""
    return f"""
QWidget {{ color: {TEXT}; background: transparent; }}
QMainWindow, QDialog {{ background: {INK}; }}
QLabel {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QMenuBar {{ background: {INK}; color: {SUBTLE}; border-bottom: 1px solid {LINE}; }}
QMenuBar::item {{ background: transparent; padding: 6px 10px; }}
QMenuBar::item:selected {{ background: {HOVER}; border-radius: 6px; color: {TEXT}; }}
QMenu {{ background: {RAISED}; color: {SUBTLE}; border: 1px solid {LINE_STRONG}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {HOVER}; color: {TEXT}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 5px 8px; }}
QToolBar {{ background: rgba(5,7,13,0.66); border: none; border-bottom: 1px solid {HAIRLINE}; spacing: 6px; padding: 6px 10px; }}
QToolBar::separator {{ background: {LINE}; width: 1px; margin: 4px 6px; }}
QPushButton, QToolButton {{
    background: {HOVER}; color: {TEXT}; border: 1px solid {LINE_STRONG}; border-radius: 10px;
    padding: 5px 13px; font-weight: 500;
}}
QPushButton:hover, QToolButton:hover {{ background: {PRESSED}; border-color: #3b4560; }}
QPushButton:pressed {{ background: {SURFACE}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {FAINT}; border-color: {LINE}; background: {SURFACE}; }}
QPushButton:checked, QToolButton:checked {{ background: {PRESSED}; border-color: {alpha(BRAND_A, 0.6)}; }}
QTextEdit, QPlainTextEdit, QTextBrowser, QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit,
QTimeEdit, QDateTimeEdit, QListWidget, QListView {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {LINE_STRONG}; border-radius: 10px;
    padding: 5px 8px; selection-background-color: {alpha(BRAND_A, 0.45)};
}}
QTextEdit:focus, QPlainTextEdit:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QComboBox:focus {{ border: 1px solid {alpha(BRAND_A, 0.9)}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {LINE_STRONG}; selection-background-color: {HOVER};
    outline: none; }}
QCheckBox, QRadioButton {{ spacing: 8px; color: {SUBTLE}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; border: 1px solid {LINE_STRONG};
    background: {SURFACE}; }}
QCheckBox::indicator {{ border-radius: 5px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{ background: {BRAND_A}; border-color: {BRAND_A}; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE_STRONG}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {BRAND_A}, stop:1 {BRAND_B});
    border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QProgressBar {{ background: {SURFACE}; border: none; border-radius: 4px; text-align: center; color: {SUBTLE}; }}
QProgressBar::chunk {{ border-radius: 4px; background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {BRAND_A},
    stop:1 {BRAND_B}); }}
QGroupBox {{ background: {GLASS}; border: 1px solid {HAIRLINE}; border-radius: 14px; margin-top: 16px;
    padding: 14px 12px 10px 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 14px; padding: 0 5px; color: {SUBTLE}; font-weight: 600;
    letter-spacing: 1px; }}
QTabWidget::pane {{ border: none; background: transparent; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; border: none; padding: 7px 14px; margin-right: 4px;
    border-radius: 8px; }}
QTabBar::tab:selected {{ background: {HOVER}; color: {TEXT}; }}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}
QTableWidget, QTreeWidget, QTableView, QTreeView {{ background: {SURFACE}; alternate-background-color: {RAISED};
    color: {TEXT}; gridline-color: {LINE}; border: 1px solid {LINE}; border-radius: 10px;
    selection-background-color: {alpha(BRAND_A, 0.18)}; selection-color: #ffffff; }}
QHeaderView::section {{ background: {RAISED}; color: {MUTED}; padding: 6px 8px; border: none;
    border-bottom: 1px solid {LINE}; font-weight: 600; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {alpha(BRAND_A, 0.25)}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 3px; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.12); border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(255,255,255,0.22); }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 3px; }}
QScrollBar::handle:horizontal {{ background: rgba(255,255,255,0.12); border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ width: 0; height: 0;
    background: none; }}
QDockWidget {{ color: {SUBTLE}; }}
QDockWidget::title {{ background: {RAISED}; padding: 6px 10px; border-bottom: 1px solid {HAIRLINE}; }}
QStatusBar {{ background: {INK}; color: {MUTED}; border-top: 1px solid {LINE}; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 6px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE_STRONG}; border-radius: 6px; padding: 6px 8px; }}
QFrame#eliRow {{ background: {GLASS}; border: 1px solid {HAIRLINE}; border-radius: 12px; }}
QFrame#eliRow:hover {{ border-color: {alpha(BRAND_A, 0.35)}; }}
QFrame#eliRail {{ background: rgba(8,12,20,0.82); border: none; border-right: 1px solid {HAIRLINE}; }}
"""
