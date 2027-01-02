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

    from eli.gui import design, icons
    win, _app = window
    win.current_theme = "dark"
    win.apply_theme()
    assert QApplication.instance().styleSheet() == design.stylesheet() + icons.marks() == win.styleSheet()
    assert not win._backdrop.light and not win.rail.light
    win.current_theme = "light"
    win.apply_theme()
    assert QApplication.instance().styleSheet() == "" and win._backdrop.light and win.rail.light
    win.current_theme = "dark"
    win.apply_theme()


def _ask_for_a_picture(win, app, prompt):
    import time
    win._start_chat_image_request(prompt)
    until = time.monotonic() + 120
    while win._chat_image_busy and time.monotonic() < until:
        app.processEvents()
        time.sleep(0.02)
    app.processEvents()
    assert not win._chat_image_busy, "the next picture can be asked for"
    return win.chat_display.toPlainText()


def test_a_picture_asked_for_in_the_chat_is_drawn_as_settings_say_and_shown_there(window):
    """It read the controls of the Image Studio tab, which is gone: the number, steps and device of Settings
    were passed over, and "Auto-preview the first generated image" did nothing."""
    from pathlib import Path
    from PIL import Image
    from eli.core import runtime_settings as rs
    win, app = window
    assert not hasattr(win, "image_tab_widget") and not hasattr(win, "open_image_studio_tab")
    before = rs.load_settings() or {}
    rs.save_settings({**before, "image_backend": "procedural", "image_default_count": 2, "image_default_width": 128,
                      "image_default_height": 96, "image_auto_open": True})
    try:
        said = _ask_for_a_picture(win, app, "a red kite over hills")
    finally:
        rs.save_settings(before)
    assert "Generated 2 image(s) for: a red kite over hills" in said
    saved = Path(said.split("Saved: ")[1].split("\n")[0].strip())
    assert Image.open(saved).size == (128, 96)
    html = win.chat_display.toHtml()
    assert str(saved) in html.split("Saved: ")[1].split("<img", 1)[1], "the picture is under its message"


def test_a_picture_model_without_its_files_is_said_with_how_to_fetch_them(window, tmp_path):
    """The chat said "Generated 0 image(s)" and remembered a picture; what to do was left in the result."""
    from eli.core import runtime_settings as rs
    win, app = window
    (tmp_path / "model_index.json").write_text("{}", encoding="utf-8")
    before = rs.load_settings() or {}
    rs.save_settings({**before, "image_backend": "diffusion", "image_model_path": str(tmp_path)})
    try:
        said = _ask_for_a_picture(win, app, "a green barn")
    finally:
        rs.save_settings(before)
    assert "No picture was made for: a green barn" in said and "fetch_model" in said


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

    win._runtime_stats_timer.stop()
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


def test_a_batch_typed_is_used_however_small_it_is(window, tmp_path, monkeypatch):
    """A batch typed below 128 was put back to 128; a small graphics chip may need less."""
    from tests.test_any_gguf import _gguf
    win, _app = window
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    model = str(_gguf(tmp_path / "m.gguf", {"general.architecture": "llama", "tokenizer.ggml.model": "gpt2"}))
    typed = win._batch_typed
    try:
        for by_hand, used in ((True, 64), (False, 128)):
            win._batch_typed = False
            (win.batch_size_input.setValue if by_hand else win._set_batch_box)(65)
            (win.batch_size_input.setValue if by_hand else win._set_batch_box)(64)
            assert win._apply_hardware_recommendation_for_model(model)["ok"] and win.batch_size_input.value() == used
    finally:
        win._batch_typed = typed
