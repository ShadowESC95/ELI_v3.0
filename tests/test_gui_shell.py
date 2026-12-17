"""ELI v3's window in ELI's design (eli/gui/design.py, eli/gui/shell.py): the rail chooses the page,
the ground is ELI's, the theme reaches every window, and the Image Studio tab is gone (pictures
are ELI Creation Station's; one asked for in the chat is still made, and reported in the chat)."""

from __future__ import annotations

import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def window():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    import eli.perception.audio_stt as _stt
    _stt._get_recognizer = lambda *a, **k: None
    from eli.gui.main_window import window as w
    keep = (w.EliMainWindow.maybe_run_first_time_setup, w.EliMainWindow.prompt_load_model)
    w.EliMainWindow.maybe_run_first_time_setup = lambda self: None
    w.EliMainWindow.prompt_load_model = lambda self: None
    try:
        win = w.EliMainWindow()
        for _ in range(5):
            app.processEvents()
        yield win, app
    finally:
        w.EliMainWindow.maybe_run_first_time_setup, w.EliMainWindow.prompt_load_model = keep


def test_the_rail_shows_every_page_and_chooses_it(window):
    win, app = window
    assert win.tabs.tabBar().isHidden(), "the rail chooses the page"
    names = [b.name for b in win.rail.buttons]
    # a tab also counts what waits in it: "Proactive (2)"
    assert names == [re.sub(r" \(\d+\)$", "", win.tabs.tabText(i).split(" ", 1)[-1].strip()) for i in range(win.tabs.count())]
    assert "Chat" in names and "Settings" in names and not any("Image" in n for n in names)
    settings = next(b for b in win.rail.buttons if b.name == "Settings")
    settings.click()
    app.processEvents()
    assert "Settings" in win.tabs.tabText(win.tabs.currentIndex()) and settings.isChecked()
    win.tabs.setCurrentIndex(0)
    app.processEvents()
    assert win.rail.buttons[0].isChecked() and not settings.isChecked(), "a page chosen elsewhere is marked"
    assert all(b.icon_name != "dot" for b in win.rail.buttons), "every page has its icon"


def test_the_rail_narrows_and_widens(window):
    win, _app = window
    wide = win.rail.width()
    win.rail.flip()
    assert win.rail.width() < wide and not win.rail.title.isVisible()
    win.rail.flip()
    assert win.rail.width() == wide


def test_the_dark_theme_is_elis_and_reaches_every_window(window):
    """The Settings pages sit in a zoomable scene as windows of their own; the window's stylesheet
    did not reach them, and their choosers drew in the system's dark text on ELI's dark cards."""
    from PySide6.QtWidgets import QApplication

    from eli.gui import design
    win, _app = window
    win.current_theme = "dark"
    win.apply_theme()
    assert QApplication.instance().styleSheet() == design.stylesheet() == win.styleSheet()
    assert not win._backdrop.light and not win.rail.light
    win.current_theme = "light"
    win.apply_theme()
    assert QApplication.instance().styleSheet() == "" and win._backdrop.light and win.rail.light
    win.current_theme = "dark"
    win.apply_theme()


def test_a_picture_asked_for_in_the_chat_is_made_without_the_image_studio(window, monkeypatch):
    import eli.tools.image_engine as engine
    win, app = window
    assert not hasattr(win, "image_tab_widget") and not hasattr(win, "open_image_studio_tab")
    said = []
    win.chat_response_signal.connect(said.append)
    made = type("Made", (), {"saved_paths": ["/tmp/kite.png"], "applied_prompt": "a red kite", "out_dir": "/tmp",
                             "personalization_notes": [], "contact_sheet": ""})()
    monkeypatch.setattr(engine, "generate_images", lambda req, settings, **k: made)
    win._start_chat_image_request("a red kite over hills")
    for _ in range(200):
        app.processEvents()
        if any("Generated 1 image" in s for s in said):
            break
        import time
        time.sleep(0.02)
    assert any("Generated 1 image" in s and "/tmp/kite.png" in s for s in said), said
    assert not win._chat_image_busy, "the next picture can be asked for"


def test_the_machine_is_read_off_the_window_thread(window, monkeypatch):
    """Live, 2026-12-01: while a model read a long prompt, nvidia-smi took seconds, and the reading
    every 2 s ran it on the window's thread: the desktop said ELI was not responding and offered to
    force-quit it. The reading is now taken on a thread of its own and shown in the window."""
    import threading
    import time
    import eli.core.hardware_profile as hp
    win, app = window
    on_window_thread = []

    def _cards():
        on_window_thread.append(threading.current_thread() is threading.main_thread())
        return {"ok": True, "name": "Test Card", "total_mb": 8192, "free_mb": 2048, "used_mb": 6144,
                "util_pct": 50}

    win._runtime_stats_timer.stop()                 # the window's own 2-second reading, and one under way, land first
    for _ in range(300):
        app.processEvents()
        if not getattr(win, "_runtime_stats_reading", False):
            break
        time.sleep(0.01)
    monkeypatch.setattr(hp, "get_live_gpu_telemetry", _cards)
    win.refresh_runtime_telemetry()
    for _ in range(300):
        app.processEvents()
        if on_window_thread and not win._runtime_stats_reading:
            break
        time.sleep(0.01)
    assert on_window_thread and not any(on_window_thread), "the cards were read on the window's thread"
    assert "Test Card" in win.runtime_monitor_summary_label.text()
    win._runtime_stats_timer.start()
