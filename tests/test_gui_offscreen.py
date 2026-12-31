"""Offscreen GUI widget lane — construct REAL Qt widgets, headless.

The tab widgets construct standalone under the offscreen Qt platform
(`QT_QPA_PLATFORM=offscreen`). This lane builds each one for real and asserts it wired
its UI. (The whole window is built offscreen by tests/_gui_runtime_checks.py.)

Discipline: assertions are STRUCTURAL — the widget constructs, is a QWidget, and
built child widgets. We don't drive user interactions that would fire real actions.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ELI_OFFLINE"] = "1"

import pytest

pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QListWidget, QWidget, QPushButton  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def test_coding_tab_constructs(qapp):
    from eli.gui.coding_tab import CodingTab
    w = CodingTab(parent_window=None)
    assert isinstance(w, QWidget)
    assert len(w.findChildren(QPushButton)) >= 1


def test_labs_container_builds_full_tree(qapp):
    from eli.gui.labs import LabsTab
    w = LabsTab(parent_window=None)
    assert isinstance(w, QWidget)
    assert len(w.findChildren(QWidget)) > 50


def test_calculator_tab_has_inputs(qapp):
    import eli.gui.labs as lt
    w = lt._CalculatorTab()
    from PySide6.QtWidgets import QLineEdit, QTextEdit, QPlainTextEdit
    fields = (w.findChildren(QLineEdit) + w.findChildren(QTextEdit)
              + w.findChildren(QPlainTextEdit))
    assert isinstance(w, QWidget)
    assert fields, "the calculator has nowhere to type"

    def shows(typed):
        w._display.setText(typed)
        w._evaluate()
        return w._result.text()
    w._display.clear()
    for button in ("2", "+", "3", "="):
        w._btn_pressed(button)
    assert w._result.text() == "= 5"
    w._display.clear()
    w._btn_pressed("ħ")
    assert shows(w._display.text() + " * 2") == "= 2.109143634e-34", "the ħ button wrote a name the calculator did not know"
    assert shows("sqrt(144)") == "= 12" and shows("2^10") == "= 1024" and shows("15% of 80") == "= 12"
    assert shows("9^9^9").startswith("Error"), "it held the window up for as long as the sum took"
    pytest.importorskip("numpy")
    assert shows("linspace(0, 1, 3) * 2") == "= [0. 1. 2.]"


def test_settings_dialog_builds_deep_tree(qapp):
    from eli.gui.panels.settings import AdvancedSettingsDialog
    w = AdvancedSettingsDialog()
    assert isinstance(w, QWidget)
    assert len(w.findChildren(QWidget)) > 50


def test_the_cognition_page_keeps_what_the_user_changed_and_nothing_else(qapp, monkeypatch, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMessageBox
    from tests._state_env import state_env
    from eli.core import cognition_tunables as T, model_tier
    from eli.core.runtime_settings import load_settings
    from eli.gui.panels.settings import AdvancedSettingsDialog
    for name, value in state_env(tmp_path).items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("ELI_MODEL_TIER", raising=False)

    def press(text: str) -> None:
        """The page's own button, and OK on the box it opens."""
        def ok():
            box = QApplication.activeModalWidget()
            box.button(QMessageBox.StandardButton.Ok).click() if isinstance(box, QMessageBox) else QTimer.singleShot(10, ok)
        QTimer.singleShot(0, ok)
        next(b for b in w._size_combo.parentWidget().findChildren(QPushButton) if text in b.text()).click()

    w = AdvancedSettingsDialog(start_tab="cognition")
    facts, thinking = w._cog_spins["cog.mem_semantic_shown"], w._cog_spins["cog.thinking_share"]
    w._size_combo.setCurrentIndex(w._size_combo.findData("large"))
    assert facts.value() == 75, "the preset of the size chosen is shown at once"
    thinking.setValue(30)
    press("Apply Changes")
    saved = {k: v for k, v in load_settings().items() if k.startswith("cog.")}
    assert saved == {"cog.thinking_share": 30} and model_tier.detect_tier() == "large"
    assert T.snapshot()["cog.mem_semantic_shown"] == 75 and T.get_tunable("cog.thinking_share") == 30
    press("Reset to defaults")
    assert (w._size_combo.currentIndex(), facts.value(), thinking.value()) == (0, 30, 50)
    assert not [k for k in load_settings() if k.startswith("cog.")] and not load_settings().get("model_size")


def test_settings_dialog_has_no_second_plugin_install_path(qapp):
    """Its Plugins tab installed through PluginManager.install: a registry entry's code was
    downloaded and run at once, with no hash, scan or consent, and switched on. Plugins are
    installed in the Extensions tab; the cards open pages by name."""
    import pathlib
    from eli.gui.panels.settings import AdvancedSettingsDialog
    w = AdvancedSettingsDialog(start_tab="upgrade")
    labels = [w.inner_tabs.tabText(i) for i in range(w.inner_tabs.count())]
    assert not any(label.endswith(" Plugins") for label in labels), labels
    assert "Self-Upgrade" in w.inner_tabs.tabText(w.inner_tabs.currentIndex())
    w.open_page("cognition")
    assert "Cognition" in w.inner_tabs.tabText(w.inner_tabs.currentIndex())
    gui = pathlib.Path(__file__).resolve().parents[1] / "eli" / "gui"
    for path in gui.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "mgr.install(" not in text and "manager.install(" not in text, path


def test_extensions_tab_has_every_page(qapp):
    """The page list and PAGES must not drift — open_page() indexes into PAGES."""
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    assert w._tabs.count() == len(w.PAGES)
    labels = [w._tabs.tabText(i) for i in range(w._tabs.count())]
    for word in ("Overview", "Browse", "Installed", "Permissions", "MCP",
                 "Sources", "Settings"):
        assert any(word in t for t in labels), f"{word} page missing from {labels}"


@pytest.mark.parametrize("page", ["overview", "browse", "installed", "permissions",
                                  "mcp", "sources", "settings"])
def test_extensions_tab_open_page(qapp, page):
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    w.open_page(page)
    assert w._tabs.currentIndex() == w.PAGES.index(page)


def test_extensions_listing_shows_trust_price_and_fit_with_registry_text_escaped(qapp):
    """A registry's own words are shown as text, never run as markup, and the listing says how far
    it is trusted, what it costs and whether it fits this ELI. The Settings copy of this tab had
    those and this one did not; there is one copy now."""
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    listing = {
        "id": "sample", "name": "Sample <b>plugin</b>", "kind": "bundle",
        "description": "<img src=x> does a thing", "author": "A <i>publisher</i>",
        "license": "MIT", "registry": "example", "version": "1.2.0",
        "trust": "checksum", "trust_label": "Checksum only: the file matches the listing",
        "purchase": {"price_display": "4 EUR", "model": "perpetual", "needs_key": True},
        "support_url": "https://example.org/help", "privacy_url": "http://example.org/plain",
        "compatible": {"ok": False, "reason": "needs a newer ELI"},
        "permissions": [],
    }
    w._fill_browse({"listings": [listing]}, "")
    cells = [w._browse_table.item(0, c).text() for c in range(w._browse_table.columnCount())]
    assert cells[1] == "bundle" and cells[4] == "4 EUR" and cells[6] == "checksum only", cells
    assert w._browse_table.item(0, 6).toolTip() == listing["trust_label"]
    assert w._browse_table.horizontalHeaderItem(6).text() == "Trust"
    w._browse_table.selectRow(0)
    w._show_listing()
    shown = w._browse_detail.toPlainText()
    assert "Sample <b>plugin</b>" in shown and "<img src=x> does a thing" in shown
    assert "A <i>publisher</i>" in shown
    assert listing["trust_label"] in shown
    assert "4 EUR" in shown and "one-time purchase" in shown and "licence key" in shown
    assert "https://example.org/help" in shown and "http://example.org/plain" not in shown
    assert "Not for this ELI" in shown and "needs a newer ELI" in shown


def test_settings_marketplace_page_is_the_extensions_tab_itself(qapp):
    """Settings ▸ Marketplace was a second copy of the Extensions tab that had drifted from it."""
    from eli.gui.panels.settings import AdvancedSettingsDialog
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = AdvancedSettingsDialog(start_tab="marketplace")
    page = w.inner_tabs.currentWidget()
    assert "Marketplace" in w.inner_tabs.tabText(w.inner_tabs.currentIndex())
    assert type(page) is ExtensionsTab
    assert page._tabs.currentIndex() == page.PAGES.index("browse")
    assert any("MCP" in page._tabs.tabText(i) for i in range(page._tabs.count()))


def test_the_tasks_tab_shows_a_task_and_takes_the_owners_answer(qapp, tmp_path, monkeypatch):
    from eli.gui.tabs.tasks_tab import TasksTab
    from eli.planning import goal_store, goal_tick, work_loop
    from eli.runtime import authority_gate as gate
    monkeypatch.setenv("ELI_PROPOSAL_QUEUE_PATH", str(tmp_path / "queue.jsonl"))
    monkeypatch.setenv("ELI_PROPOSAL_ARCHIVE_PATH", str(tmp_path / "archive.jsonl"))
    monkeypatch.setattr(goal_store, "goal_store_path", lambda: tmp_path / "goals.json")
    monkeypatch.setattr("eli.cognition.inference_broker.when_idle", lambda fn: None)
    monkeypatch.setattr(work_loop, "_queued", False)
    plan = {"ok": True, "action": "SHELL_EXEC", "args": {"cmd": "git push"}}
    goal = goal_store.upsert_goal({
        "goal_id": "g1", "title": "Publish the notes", "success_criteria": ["the notes are written", "they are pushed"],
        "metadata": {"work": {"met": {"the notes are written": 1}, "judged": 1, "steps": [
            {"action": "CREATE_FILE", "args": {}, "outcome": "done", "detail": "wrote notes.md"},
            {"action": "SHELL_EXEC", "args": plan["args"], "outcome": "needs_approval", "detail": "it cannot be put back", "plan": plan}]}}})
    goal_tick.ask(goal)
    w = TasksTab()
    try:
        w._timer.stop()
        assert [w.goals.item(0, c).text() for c in range(4)] == [
            "Publish the notes", "waits for your answer", "1 of 2", "run git push"]
        w.goals.selectRow(0)
        shown = w.result.toPlainText()
        assert "git push" in shown and "wrote notes.md" in shown and "they are pushed: not done yet" in shown
        w.goal_buttons["Always"].click()
        assert gate.own_work() == ["SHELL_EXEC git push"] and w.goals.item(0, 1).text() == "working on it"
        allowed = w._allowed_dialog()
        listed = allowed.findChild(QListWidget)
        assert [listed.item(i).text() for i in range(listed.count())] == ["SHELL_EXEC git push (none settled yet)"]
        assert not w.goal_buttons["Yes"].isEnabled() and goal_store.load_goals()[0].metadata["work"]["agreed"]
        w.goal_buttons["Pause"].click()
        assert w.goals.item(0, 1).text() == "paused" and goal_store.list_active_goals() == []
        w.goal_buttons["Pause"].click()
        assert w.goals.item(0, 1).text() == "working on it"
        listed.setCurrentRow(0)
        next(b for b in allowed.findChildren(QPushButton) if b.text().startswith("Ask me again")).click()
        assert gate.own_work() == [] and listed.count() == 0
        allowed.deleteLater()
    finally:
        gate.allow_own_work("SHELL_EXEC git push", False)
        w.deleteLater()


def test_tasks_tab_keeps_the_stored_record_of_a_task_it_could_not_cancel(qapp, monkeypatch):
    """The tab dropped a task's stored record before asking for the cancel, so a running task that
    could not be cancelled lost its record while the tab said it could not cancel. The cancel
    itself drops the record of a task it does cancel (BackgroundTasks.cancel)."""
    import eli.runtime.scheduled_tasks as scheduled
    from eli.gui.tabs.tasks_tab import TasksTab

    forgotten = []
    monkeypatch.setattr(scheduled, "forget", lambda pid: forgotten.append(pid))

    class _Tasks:
        def __init__(self):
            self.cancelled = []
        def list(self, **_):
            return [{"id": 7, "kind": "research", "status": "running", "meta": {"pid": "p-7"}}]
        def get(self, jid, **_):
            return {"id": jid, "status": "running", "meta": {"pid": "p-7"}}
        def cancel(self, jid):
            self.cancelled.append(jid)
            return False

    tasks = _Tasks()
    w = TasksTab()
    monkeypatch.setattr(w, "_bt", lambda: tasks)
    monkeypatch.setattr(w, "_selected_jid", lambda: 7)
    monkeypatch.setattr(w, "_refresh", lambda: None)
    w._cancel_selected()
    assert tasks.cancelled == [7]
    assert forgotten == []
    assert "could not cancel" in w.result.toPlainText()


def test_extensions_overview_reports_real_counts(qapp):
    """The overview must read the subsystems, not print a placeholder."""
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    w._refresh_overview()
    text = w._ov_status.text()
    for word in ("Plugins", "Permissions", "MCP servers", "Sources", "scanners"):
        assert word in text, f"overview does not report {word}: {text}"
    assert "unavailable" not in text, text
    assert w._ov_sandbox.text().strip()


def test_extensions_settings_load_and_save(qapp, tmp_path, monkeypatch):
    """The settings page must round-trip through runtime_settings, not a local dict."""
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    w._set_timeout.setValue(77)
    category = next(iter(w._grant_boxes))
    w._grant_boxes[category].setChecked(True)
    w._grant_names.setText("open_app, set_timer")
    w._save_settings()

    from eli.core.runtime_settings import load_settings
    saved = load_settings()
    assert saved["mcp_start_timeout"] == 77
    assert saved["mcp_grants"] == {"categories": [category], "actions": ["OPEN_APP", "SET_TIMER"]}

    from eli.plugins.mcp import start_timeout
    from eli.runtime.authority_gate import mcp_grants
    assert start_timeout() == 77.0
    assert start_timeout(5) == 5.0
    assert mcp_grants() == saved["mcp_grants"]
    w2 = ExtensionsTab(parent_window=None)
    assert w2._grant_boxes[category].isChecked() and "OPEN_APP" in w2._grant_names.text()


def test_a_publisher_is_trusted_and_let_go_on_the_sources_page(qapp, tmp_path, monkeypatch):
    import base64
    from eli.gui.tabs import extensions_tab
    from eli.plugins import integrity
    monkeypatch.setattr(integrity, "_publishers_path", lambda: tmp_path / "publishers.json")
    monkeypatch.setattr(extensions_tab.QMessageBox, "question", lambda *a, **k: extensions_tab.QMessageBox.StandardButton.Yes)
    said = []
    monkeypatch.setattr(extensions_tab.QMessageBox, "warning", lambda *a, **k: said.append(a[-1]))
    w = extensions_tab.ExtensionsTab(parent_window=None)
    w._pub_id.setText("harbour-tools")
    w._pub_key.setText("not a key")
    w._trust_publisher()
    assert said and "harbour-tools" not in integrity.trusted_publishers()
    w._pub_key.setText(base64.b64encode(bytes(range(32))).decode())
    w._trust_publisher()
    shown = [w._pub_table.item(r, 0).text() for r in range(w._pub_table.rowCount())]
    assert "harbour-tools" in shown and "harbour-tools" in integrity.trusted_publishers()
    w._pub_table.setCurrentCell(shown.index("harbour-tools"), 0)
    w._untrust_publisher()
    assert "harbour-tools" not in integrity.trusted_publishers()


def test_extensions_env_override_disables_the_grants(qapp, monkeypatch):
    """A machine that sets ELI_MCP_ALLOW_CONTROL=0 must not be shown grants that look in charge of it."""
    monkeypatch.setenv("ELI_MCP_ALLOW_CONTROL", "0")
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    assert w._grant_boxes and not any(b.isEnabled() for b in w._grant_boxes.values())
    assert "ELI_MCP_ALLOW_CONTROL=0" in w._grant_env.text()


def test_extensions_grants_are_per_category_and_leave_out_owner_only_actions(qapp, monkeypatch):
    """One switch handed a client every action; each category now says what it grants, and an action only
    the owner's own words may ask for is in none of them."""
    monkeypatch.delenv("ELI_MCP_ALLOW_CONTROL", raising=False)
    from eli.execution.effectors.registry import facets_of
    from eli.gui.tabs.extensions_tab import ExtensionsTab
    w = ExtensionsTab(parent_window=None)
    granted = {a for box in w._grant_boxes.values() for a in box.toolTip().split(", ")}
    assert "OPEN_APP" in granted and "MEMORY_FORGET" not in granted
    assert not any(facets_of(a).get("explicit") or facets_of(a).get("open") for a in granted)


@pytest.mark.parametrize("payload,expected", [
    ({"mcpServers": {"files": {"command": "npx", "args": ["-y", "x"]}}}, ["files"]),
    ({"files": {"command": "npx"}, "other": {"command": "uvx"}}, ["files", "other"]),
    ({"command": "npx", "args": []}, ["server"]),
    ({"mcpServers": {"_comment": {"a": 1}, "files": {"command": "npx"}}}, ["files"]),
    ({"nothing": 1}, []),
])
def test_servers_from_config_accepts_what_people_paste(payload, expected):
    from eli.gui.tabs.extensions_tab import _servers_from_config
    assert sorted(_servers_from_config(payload)) == sorted(expected)


def test_add_mcp_dialog_paste_reports_and_builds_entry(qapp):
    import json
    from eli.gui.tabs.extensions_tab import AddMcpServerDialog
    d = AddMcpServerDialog()
    d._paste.setPlainText(json.dumps(
        {"mcpServers": {"files": {"command": "npx", "args": ["-y", "pkg"]}}}))
    assert "files" in d._paste_status.text()
    entry = d._entry_from_paste()
    assert entry["id"] == "files"
    assert entry["command"] == "npx"
    assert entry["args"] == ["-y", "pkg"]

    d._paste.setPlainText("{not json")
    assert "JSON" in d._paste_status.text()


def test_add_mcp_dialog_form_parses_args_env_and_network(qapp):
    from eli.gui.tabs.extensions_tab import AddMcpServerDialog
    d = AddMcpServerDialog()
    d._tabs.setCurrentIndex(1)
    d._f_id.setText("files")
    d._f_cmd.setText("npx")
    d._f_args.setText('-y pkg "/a path"')
    d._f_env.setText("API_KEY=abc MODE=fast")
    d._f_net.setChecked(True)
    entry = d._entry_from_form()
    assert entry["args"] == ["-y", "pkg", "/a path"]
    assert entry["env"] == {"API_KEY": "abc", "MODE": "fast"}
    assert entry["permissions"] == ["network"]


def _wait_for(qapp, done, seconds=10.0):
    import time
    deadline = time.monotonic() + seconds
    while not done() and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()


def _watch(widget, method):
    """Note the thread every call of a widget's method comes from."""
    import threading
    calls, real = [], getattr(widget, method)

    def spy(*a, **k):
        calls.append(threading.current_thread() is threading.main_thread())
        return real(*a, **k)

    setattr(widget, method, spy)
    return calls


def test_file_chat_writes_the_answer_on_the_window_thread(qapp):
    """File Chat appended the answer to its QTextEdit from the plain thread that asked the model:
    a Qt widget touched off its thread can corrupt the document or abort the process."""
    import threading
    from eli.gui.labs.file_chat_tab import _FileChatTab
    asked_on_window_thread = []

    def eli(prompt):
        asked_on_window_thread.append(threading.current_thread() is threading.main_thread())
        return "it is a list of three steps"

    tab = _FileChatTab(eli_callback=eli)
    tab._loaded_text = "step one\nstep two\nstep three"
    tab._question.setText("what is this?")
    writes = _watch(tab._chat_history, "append")
    tab._ask()
    _wait_for(qapp, lambda: len(writes) >= 2)
    assert asked_on_window_thread == [False]
    assert writes == [True, True]
    assert "it is a list of three steps" in tab._chat_history.toPlainText()


def test_file_chat_shows_a_failed_answer_as_an_error(qapp):
    from eli.gui.labs.file_chat_tab import _FileChatTab

    def eli(prompt):
        raise RuntimeError("no model is loaded")

    tab = _FileChatTab(eli_callback=eli)
    tab._loaded_text = "text"
    tab._question.setText("why?")
    tab._ask()
    _wait_for(qapp, lambda: "no model is loaded" in tab._chat_history.toPlainText())
    assert "[Error: no model is loaded]" in tab._chat_history.toPlainText()


def test_sim_ide_writes_the_answer_on_the_window_thread(qapp):
    from eli.gui.labs.sim_ide_tab import _SimIDETab
    tab = _SimIDETab(eli_callback=lambda prompt: "it prints a greeting")
    tab._set_code('print("hi")\n')
    writes = _watch(tab._eli_panel, "setPlainText")
    tab._ask_eli_explain()
    _wait_for(qapp, lambda: bool(writes))
    assert writes == [True]
    assert tab._eli_panel.toPlainText() == "it prints a greeting"


def test_a_run_with_no_results_is_shown_as_no_tests_ran(qapp):
    """With pytest missing (or the runner absent in a bundle) the bar went green: "0 passed …
    of 0 ✅ all green"."""
    from eli.gui.labs.test_review_tab import _TestReviewTab
    tab = _TestReviewTab()
    tab._on_run_done({"ok": True, "totals": {"total": 0, "passed": 0, "failed": 0, "errored": 0},
                      "failures": [], "options": [{"id": "rerun", "label": "Re-run", "command": "x"}],
                      "stdout": "collecting ...\n/usr/bin/python: No module named pytest\n"})
    text = tab._summary.text()
    assert text.startswith("No tests ran") and "No module named pytest" in text
    assert "all green" not in text and "#34f5c5" not in tab._summary.styleSheet()
    assert "No module named pytest" in tab._detail.toPlainText()
    tab._on_run_done({"ok": True, "totals": {"total": 3, "passed": 3, "failed": 0, "errored": 0},
                      "failures": [], "options": [], "stdout": ""})
    assert "all green" in tab._summary.text()


def test_operator_console_offers_the_policy_modes_the_policy_itself_takes(qapp, monkeypatch):
    """The console wrote the four modes out again; a mode the policy gained was not offered."""
    import eli.gui.docks.operator_console_dock as dock
    monkeypatch.setattr(dock, "VALID_POLICY_MODES", {"observe_only", "an_added_mode"})
    w = dock.OperatorConsoleDock()
    assert [w.policy_mode.itemText(i) for i in range(w.policy_mode.count())] == ["an_added_mode", "observe_only"]


def test_operator_console_leaves_cadence_and_tick_limits_to_their_owners(qapp, monkeypatch):
    """A new goal's cadence and what a scheduler tick does are the planner's own."""
    import eli.gui.docks.operator_console_dock as dock
    calls = []
    monkeypatch.setattr(dock, "create_goal", lambda **kw: calls.append(("goal", kw)) or {"ok": True})
    monkeypatch.setattr(dock, "scheduler_tick", lambda *a, **kw: calls.append(("tick", a, kw)) or {"ok": True})
    w = dock.OperatorConsoleDock()
    monkeypatch.setattr(w, "refresh_all", lambda: None)
    w.goal_title.setText("Tidy the notes")
    w.create_goal_from_ui()
    w.run_scheduler_tick()
    assert calls == [("goal", {"title": "Tidy the notes", "objective": "Tidy the notes"}), ("tick", (), {})]


def test_an_image_studio_run_is_noted_once_in_the_proactive_pane():
    """It appended its note to the pane and also put one on the proactive daemon's queue, whose
    reader painted it into the same pane: every run was listed twice."""
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from eli.gui.main_window._mixins.image import ImageMixin
    window = MagicMock()
    result = SimpleNamespace(saved_paths=["/sample/one.png"], personalization_notes=[], out_dir="/sample",
                             applied_prompt="a lighthouse at dusk", contact_sheet="")
    ImageMixin._image_generation_done(window, result, {})
    assert window.suggestions_display.append.call_count == 1
    assert not window._proactive_daemon.suggestion_queue.put.called


def test_natural_speech_starts_with_the_voice_engines_own_voice_and_keeps_one_the_user_chose(qapp, tmp_path, monkeypatch):
    """The default natural voice's name was written out in three places; it is the voice engine's own (tts_xtts)."""
    from tests._state_env import state_env
    from eli.gui.panels.model_choice import ModelChoice
    from eli.perception.tts_router import get_active_voice, set_active_voice
    from eli.perception.tts_xtts import NATURAL_PREFIX, _DEFAULT_NATURAL
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setenv("ELI_TTS_VOICE", "af_heart")
    page = ModelChoice({"provider": "ollama"}, {})
    page.voice.choose("kokoro")
    page.save()
    assert get_active_voice() == "af_heart"
    page.voice.choose("natural")
    page.save()
    assert get_active_voice() == NATURAL_PREFIX + _DEFAULT_NATURAL
    set_active_voice(NATURAL_PREFIX + "ryan")
    page.save()
    assert get_active_voice() == NATURAL_PREFIX + "ryan"


def test_notebook_and_workspaces_read_their_store_with_the_shared_reader(tmp_path):
    """Each read its JSON file with a reader of its own, which took a file holding a list as the
    store itself; the shared reader (eli/utils/jsonio) gives the object in the file or an empty one."""
    import json
    from types import SimpleNamespace
    from eli.gui.labs.notebook_tab import _NotebookTab
    from eli.gui.labs.workspaces_tab import _WorkspacesTab
    for tab, field in ((_NotebookTab, "_projects"), (_WorkspacesTab, "_workspaces")):
        store = tmp_path / f"{field}.json"
        holder = SimpleNamespace(_DATA_FILE=store, **{field: {}})
        tab._load(holder)
        assert getattr(holder, field) == {}
        store.write_text(json.dumps({"Sample": {"note": "kept"}}), encoding="utf-8")
        tab._load(holder)
        assert getattr(holder, field) == {"Sample": {"note": "kept"}}
        store.write_text(json.dumps(["not", "a", "store"]), encoding="utf-8")
        tab._load(holder)
        assert getattr(holder, field) == {}


def test_the_experimental_tab_is_shown_only_where_there_is_an_experimental_folder(qapp, monkeypatch, tmp_path):
    """A released build has no experimental/ folder, and its Experimental tab only ever said
    "experimental/ not found"."""
    from unittest.mock import MagicMock
    import eli.gui.tabs.experimental_tab as tab_module
    import eli.runtime.experimental_inventory as inventory
    from eli.gui.main_window._mixins.tabs import TabsMixin

    class _Window(TabsMixin, QWidget):
        def __init__(self):
            super().__init__()
            self.tabs = MagicMock()

    absent = inventory.build_experimental_inventory(tmp_path / "experimental")
    monkeypatch.setattr(tab_module, "build_experimental_inventory", lambda: absent)
    window = _Window()
    window.create_experimental_tab()
    assert not window.tabs.addTab.called and not hasattr(window, "_experimental_widget")

    (tmp_path / "experimental" / "sample_kit").mkdir(parents=True)
    present = inventory.build_experimental_inventory(tmp_path / "experimental")
    assert present["exists"]
    monkeypatch.setattr(tab_module, "build_experimental_inventory", lambda: present)
    window = _Window()
    window.create_experimental_tab()
    assert window.tabs.addTab.call_count == 1
    assert window.tabs.addTab.call_args[0][0] is window._experimental_widget


def test_the_model_catalogue_offers_every_job_and_fetches_one_after_the_other(qapp, tmp_path, monkeypatch):
    """Settings ▸ Models and the start-up window offer every job's models from ELI's catalogue, one recommended for each; what
    is on this computer is used, not fetched again, and one too big for it is shown, not offered."""
    import time

    from PySide6.QtWidgets import QLabel, QProgressBar
    from tests._state_env import state_env
    from eli.core import model_download as md
    from eli.gui.panels import model_catalogue as mc
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.setenv("ELI_WHISPER_MODEL_DIR", str(tmp_path / "whisper"))
    monkeypatch.setenv("ELI_WHISPER_MODEL", "base.en")
    G = 2 ** 30
    monkeypatch.setattr(md, "machine", lambda: {"gpu": 7.6 * G, "ram": 20 * G, "shared": False})
    offered = mc.offers()
    assert list(offered) == list(mc.KINDS)
    best = {kind: [o["entry"]["key"] for o in listed if o["recommended"]] for kind, listed in offered.items()}
    assert best["chat"] == ["qwen3.6-35b-a3b"] and best["embedder"] == [md.EMBEDDER_DEFAULT]
    assert best["speech"] == ["base.en"] and len(best["vision"]) == 1

    def settle(until):
        end = time.monotonic() + 20
        while not until() and time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.02)
        return until()

    def names(page):
        return [x.text() for x in page.rows.widget().findChildren(QLabel)]
    fetched, order = [], []

    def fetch(_kind, key, progress=None):
        order.append(key)
        progress(1, 2)
        return {"ok": key != "small.en", "name": key, "path": "", "error": "the line dropped"}
    monkeypatch.setattr(mc, "download", fetch)
    page = mc.ModelCatalogue()
    page.downloaded.connect(fetched.append)
    page.show()
    assert settle(lambda: "Recommended" in names(page))
    too_big = [b for b in page.rows.widget().findChildren(QPushButton) if not b.isEnabled()]
    assert len(too_big) == names(page).count("Too big for this computer")
    page.search.setText("no model is called this")
    assert names(page) == ["No model by that name."]
    page.search.clear()
    page.kind.choose("speech")
    page.start("speech", "small.en")
    page.start("speech", "tiny.en")
    page.start("speech", "tiny.en")
    assert len(page.rows.widget().findChildren(QProgressBar)) == 1 and "Waiting…" in names(page)
    assert settle(lambda: not page._waiting)
    assert order == ["small.en", "tiny.en"] and [r["name"] for r in fetched] == ["tiny.en"]
    assert [b.text() for b in page.rows.widget().findChildren(QPushButton)].count("Use") == 1
    page.close()
