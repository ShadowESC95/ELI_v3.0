"""The Proactive pages: the habits, and everything that waits for the user's answer. Real stores and widgets."""
from __future__ import annotations

import sqlite3
import time

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from eli.planning import habits as H


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def mem(own_stores):
    from eli.memory import get_memory
    return get_memory()


def _until(app, ready, seconds=20.0):
    end = time.monotonic() + seconds
    while not ready() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    assert ready()


def _words(panel):
    return [w.text() for w in panel.rows.findChildren(QLabel)]


def _press(panel, name):
    next(b for b in panel.rows.findChildren(QPushButton) if b.text() == name).click()


def test_a_suggested_habit_is_switched_on_from_the_habits_page(app, mem):
    """The table's tick compared a number with Qt.Checked, never equal in PySide6: no habit was ever switched on by it."""
    from eli.gui.main_window.adapters import CentralMemoryAdapter
    from eli.gui.tabs.habits_panel import HabitsPanel
    rid = H.suggest_habit(mem, "Play the news", "play the news", trigger="start", why="you asked for it 8 of the last 9 times you started")
    said = []
    panel = HabitsPanel(CentralMemoryAdapter(mem), said.append)
    assert "play the news" in _words(panel) and "Suggested by ELI" in _words(panel)
    assert "Whenever ELI starts. You asked for it 8 of the last 9 times you started." in _words(panel)
    _press(panel, "Off")
    assert [r["id"] for r in mem.get_habit_rules()] == [rid] and "whenever ELI starts" in said[0]
    _press(panel, "On")
    assert mem.get_habit_rules() == [] and "off" in said[1]


def test_a_habit_is_added_and_changed_with_the_days_and_the_time_it_runs(app, mem):
    from eli.gui.main_window.adapters import CentralMemoryAdapter
    from eli.gui.tabs.habits_panel import HabitDialog, HabitsPanel
    panel = HabitsPanel(CentralMemoryAdapter(mem))
    dialog = HabitDialog(panel, {})
    from PySide6.QtWidgets import QDialogButtonBox
    ok = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert not ok.isEnabled(), "nothing to do yet"
    dialog.command.setText("what's the weather in  Lisbon")
    dialog.time.setTime(dialog.time.time().fromString("07:30", "HH:mm"))
    for day in dialog.days[5:]:
        day.setChecked(False)
    assert ok.isEnabled()
    kept = dialog.kept()
    assert kept["name"] == "What's the weather in Lisbon, on weekdays at 07:30" and kept["days"] == [0, 1, 2, 3, 4]
    mem.add_habit_rule(**kept)
    rule, = mem.get_habit_rules()
    dialog = HabitDialog(panel, rule)
    dialog.when.setCurrentIndex(dialog.when.findData("start"))
    mem.update_habit_rule(rule["id"], **{**dialog.kept(), "days": []})
    rule, = mem.get_habit_rules()
    assert rule["trigger"] == "start" and rule["days"] is None and rule["name"].endswith("whenever ELI starts")


def test_what_waits_for_an_answer_is_listed_and_answered_in_one_place(app, mem, monkeypatch, tmp_path):
    """A habit, a step of a task and a fix for ELI's code each waited in a place of its own, and a suggested habit only
    in the chat, once."""
    from eli.gui.tabs.waiting_panel import WaitingPanel
    from eli.planning import goal_tick
    from eli.planning.goal_models import GoalSpec
    from eli.planning.goal_store import load_goals, upsert_goal
    from eli.runtime.self_improvement import get_self_improvement
    H.suggest_habit(mem, "Quiz me on Spanish verbs", "quiz me on Spanish verbs", minute=17 * 60, why="I know this about you: “wants to learn Spanish”")
    upsert_goal(GoalSpec(goal_id="tides", title="Collect tide tables", objective="Collect tide tables", tags=["task"],
                         autonomy_mode="proposal_only"))
    assert goal_tick.ask(load_goals()[0])["ok"]
    own = get_self_improvement()
    own.waiting_candidates()
    c = sqlite3.connect(own.memory.db_path)
    c.execute("INSERT INTO code_patches (file_path, description, old_code, new_code, status, timestamp) VALUES "
              "('eli/a.py', 'f returns the count', 'x = 1', 'x = 2', 'proposed', 1)")
    c.commit()
    c.close()
    panel, counts = WaitingPanel(), []
    panel.counted.connect(counts.append)
    panel.refresh()
    _until(app, lambda: counts)
    words = _words(panel)
    assert counts == [3] and "quiz me on Spanish verbs" in words and "Collect tide tables" in words
    assert "Every day at 17:00. I know this about you: “wants to learn Spanish”." in words
    assert "Change eli/a.py: f returns the count" in words and any("+x = 2" in w for w in words)
    _press(panel, "Yes")
    _until(app, lambda: "quiz me on Spanish verbs" in panel.said.text())
    assert [r["command"] for r in mem.get_habit_rules()] == ["quiz me on Spanish verbs"]
    _until(app, lambda: counts[-1] == 2)
    _press(panel, "No")
    _until(app, lambda: counts[-1] == 1 and not goal_tick.pending_goal_proposals())
    _press(panel, "No")
    _until(app, lambda: counts[-1] == 0 and not own.waiting_candidates())
    _until(app, lambda: any("Nothing is waiting" in w for w in _words(panel)))


def test_a_declined_habit_waits_no_longer_and_the_chat_lists_the_ones_that_do(mem):
    from eli.execution.executor_enhanced import execute
    from eli.planning import waiting
    for n, does in enumerate(("quiz me on Spanish verbs", "play the news")):
        H.suggest_habit(mem, does.capitalize(), does, minute=600 + n * 120)
    assert "“play the news”" in execute("GET_PROPOSALS", {})["content"]
    first, second = waiting.habits()
    assert waiting.answer("habit", first["id"], "no")
    assert [w["title"] for w in waiting.habits()] == [second["title"]]
