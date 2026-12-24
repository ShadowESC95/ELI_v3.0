"""Qt names for the eli.gui.panels modules, and the clock they show."""
from __future__ import annotations

from PySide6.QtWidgets import *
from PySide6.QtCore import *
from PySide6.QtGui import *

from datetime import datetime


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")
