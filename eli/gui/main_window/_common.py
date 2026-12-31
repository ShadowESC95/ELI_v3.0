"""
ELI v3 — desktop GUI.

Runs whatever local GGUF model is configured (model-agnostic). Dockable
multi-panel interface: chat, memory, proactive suggestions, IDE, document
viewer, file browser, habits, coding, and the EliWorld view.
"""


from __future__ import annotations


import os


import sys


from pathlib import Path


from typing import Dict, Any, List, Optional, Tuple
import gc
import json
import re
import shutil
import subprocess
import threading
import time
import traceback
import urllib.request
from collections import deque
from queue import Empty


from datetime import datetime


from eli.utils.log import get_logger


log = get_logger(__name__)


from eli.core.paths import project_root as _eli_canonical_root


try:
    from PySide6.QtWidgets import *
    from PySide6.QtCore import *
    from PySide6.QtGui import *
except ImportError as _qt_load_error:
    from eli.utils.platform_compat import window_cannot_start
    _why = "ELI's window cannot start. " + window_cannot_start(_qt_load_error)
    try:
        print("❌ " + _why)
    except UnicodeEncodeError:
        print(_why.encode("ascii", "replace").decode("ascii"))
    sys.exit(1)


from eli.core import config
from eli.core.paths import get_paths
from eli.memory import get_memory, Memory
from eli.cognition import gguf_inference
from eli.planning.proactive_daemon import start_daemon


def _eli_gui_visible_text(result):
    from eli.runtime.user_visible_response_surface import coerce_user_visible
    return coerce_user_visible(result).strip()


from eli.gui.branding import APP_NAME  # noqa: E402,F401  (one product name)


from eli.runtime.version_record import current_version as _current_version  # noqa: E402
APP_VERSION = _current_version()


PROJECT_ROOT = Path(_eli_canonical_root())


def gui_config_dir() -> Path:
    from eli.core.paths import config_dir as _config_dir
    return Path(_config_dir())


def gui_conversations_dir() -> Path:
    return Path(get_paths().conversations_dir)


def gui_data_dir() -> Path:
    return Path(get_paths().artifacts_dir)


ELI_SYSTEM_PROMPT = config.get_eli_persona()


def ensure_dirs():
    for d in [gui_config_dir(), gui_conversations_dir(), gui_data_dir()]:
        d.mkdir(parents=True, exist_ok=True)


def now_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def now_hms() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _eli_prompt_floor_tokens() -> int:
    """Tokens ELI's own prompt takes before any memory (startup_hardware_optimizer.prompt_floor_tokens)."""
    from eli.core.startup_hardware_optimizer import prompt_floor_tokens
    return prompt_floor_tokens()


def resolve_model_path(model_path: str) -> Path:
    p = Path(model_path).expanduser()
    if p.is_absolute():
        return p
    try:
        base = PROJECT_ROOT
    except NameError:
        base = Path(__file__).resolve().parents[3]
    return (base / p).resolve()


def _sanitize_identity_drift(text: str) -> str:
    return text


def _policy_identity_memory_response(user_text: str, model_text: str) -> str:
    return model_text


from eli.gui.panels.agent_wizard import AgentCreateDialog, AgentEditDialog  # noqa: E402
from eli.gui.panels.settings import AdvancedSettingsDialog  # noqa: E402


from eli.gui.off_thread import run_pumping as _run_pumping  # noqa: E402,F401


__all__ = [_n for _n in dir() if not _n.startswith('__')]
