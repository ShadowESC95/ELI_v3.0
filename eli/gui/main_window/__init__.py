"""The main window, split into mixins."""
from __future__ import annotations
from eli.gui.main_window.adapters import CentralMemoryAdapter
from eli.gui.main_window.models import LocalModelManager
from eli.gui.main_window.widgets import (_FlowLayout, _CapabilityList, _QABoard, _ZoomableSettingsView, _MiniTelemetryGraph, _GlobalScrollZoom)
from eli.gui.main_window.window import EliMainWindow, main
from eli.gui.main_window._common import (APP_VERSION, _eli_gui_visible_text, ensure_dirs, now_timestamp, now_hms, resolve_model_path, _sanitize_identity_drift, _policy_identity_memory_response)
__all__ = ['APP_VERSION', 'CentralMemoryAdapter', 'EliMainWindow', 'LocalModelManager', '_CapabilityList', '_FlowLayout', '_GlobalScrollZoom', '_MiniTelemetryGraph', '_QABoard', '_ZoomableSettingsView', '_eli_gui_visible_text', '_policy_identity_memory_response', '_sanitize_identity_drift', 'ensure_dirs', 'main', 'now_hms', 'now_timestamp', 'resolve_model_path']
