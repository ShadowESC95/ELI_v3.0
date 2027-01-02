"""Step two of the start-up window (eli/gui/panels/load_fit) shows the loader's own plan, in words, and its choices reach
the loader. A preview with a fit calculation of its own said "all layers" beside a load that put ten on the card."""
import logging
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication  # noqa: E402

from eli.core import load_plan  # noqa: E402
from eli.gui.panels import load_fit  # noqa: E402
from tests.test_any_gguf import _gguf  # noqa: E402


@pytest.fixture
def page(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    for name in load_fit._ENV:
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    made = load_fit.LoadFit()
    yield made
    made.put_back()
    app.processEvents()


def _cards(*usable):
    return [{"index": i, "name": f"Card {i}", "free_mb": 6000, "total_mb": 8000, "usable": u} for i, u in enumerate(usable)]


def test_the_preview_is_the_loaders_own_plan(page, tmp_path, monkeypatch):
    from eli.cognition.gguf_inference import load_request
    model = str(_gguf(tmp_path / "m.gguf", {"general.architecture": "llama", "tokenizer.ggml.model": "gpt2"}))
    asked = []
    real = load_plan.plan
    monkeypatch.setattr(load_plan, "plan", lambda req: asked.append(req) or real(req))
    overrides = {"n_ctx": 4096, "n_batch": 256, "batch_typed": True, "cpu_only": True, "as_if_unloaded": True}
    now, said, _shares = load_fit._plan(3, model, overrides, lambda: False)
    if not asked:
        pytest.skip("the engine here cannot say which models it runs")
    assert now == 3 and said.headline and asked == [load_request(model, **overrides)]
    assert (asked[0].n_ctx, asked[0].n_batch, asked[0].cpu_only) == (4096, 256, True)


def test_a_preview_overtaken_by_new_choices_ends_quietly(tmp_path, caplog, monkeypatch):
    """Every key typed started a plan, and each one given up for the next printed a traceback."""
    import eli.cognition.model_load_diagnostics as mld
    monkeypatch.setattr(mld, "cannot_run", lambda p: "")

    def overtaken(_req):
        raise load_plan.PlanningStopped("a newer choice is being planned")
    monkeypatch.setattr(load_plan, "plan", overtaken)
    with caplog.at_level(logging.DEBUG):
        assert load_fit._plan(3, "/models/some.gguf", {}, lambda: True) is None
    assert not any(r.exc_info for r in caplog.records)


@pytest.mark.parametrize("usable, ticked, by_hand, chosen", [
    ((True, True), (0, 1), None, {"gpu_devices": "", "tensor_split": "", "cpu_only": False}),
    ((True, True), (1,), None, {"gpu_devices": "1", "tensor_split": "", "cpu_only": False}),
    ((True, True), (), None, {"gpu_devices": "", "tensor_split": "", "cpu_only": True}),
    ((True, True), (0, 1), (30, 90), {"gpu_devices": "", "tensor_split": "0.250,0.750", "cpu_only": False}),
    ((True, False), (0,), None, {"gpu_devices": "", "tensor_split": "", "cpu_only": False}),
], ids=["every card", "one card", "none is the processor", "shares by hand", "one without an engine is not counted"])
def test_the_cards_ticked_reach_the_loader(page, usable, ticked, by_hand, chosen):
    page._show_cards(_cards(*usable))
    for i, on, _share in page._cards:
        if on.isEnabled():
            on.setChecked(i in ticked)
    if by_hand:
        page.split.choose("manual")
        for (_i, _on, share), value in zip(page._cards, by_hand):
            share.setValue(value)
    assert page.cards() == chosen
    page.put()
    assert (os.environ.get("ELI_GPU_DEVICES", ""), os.environ.get("ELI_GGUF_TENSOR_SPLIT", "")) == (
        chosen["gpu_devices"], chosen["tensor_split"])


@pytest.mark.parametrize("mode, shown", [("auto", [71, 29]), ("manual", [50, 50])])
def test_on_automatic_the_shares_shown_are_the_plans(page, mode, shown):
    """They showed 50 % each whatever the plan chose. Shares set by hand are the user's and stay."""
    page._show_cards(_cards(True, True))
    page.split.choose(mode)
    page._timer.stop()
    page._show_plan((page._generation, load_fit.Said("Fits whole on your 2 graphics cards"), [29 / 41, 12 / 41]))
    assert [share.value() for _i, _on, share in page._cards] == shown
    assert not page._timer.isActive(), "a figure shown starts no new plan"
    assert page.plan.headline.text() == "Fits whole on your 2 graphics cards"


def test_cards_that_are_not_read_yet_are_taken_as_saved(page):
    from eli.core.runtime_settings import update_settings
    update_settings(gpu_devices="1", tensor_split="")
    assert load_fit.LoadFit().cards()["gpu_devices"] == "1"


def test_a_card_whose_engine_is_missing_does_not_switch_the_cards_off(page):
    """The window chose "CPU only" by itself when the engine was missing and saved it: the card stayed off after the
    engine was installed."""
    page._show_cards(_cards(False))
    page.save()
    from eli.core.runtime_settings import load_settings
    assert load_settings()["compute_mode"] == "auto" and "ELI_FORCE_GPU_LAYERS" not in os.environ


def test_the_experts_choices_say_what_they_cost(page):
    """"All" was called much faster; it is slower."""
    from eli.core.runtime_settings import DEFAULTS
    choices = {page.experts.itemData(i): page.experts.itemText(i) for i in range(page.experts.count())}
    assert set(choices) == {"auto", "all", "off"} and DEFAULTS["moe_expert_offload"] == "auto" == page.experts.currentData()
    assert "slower" in choices["all"] and "faster" not in " ".join(choices.values()).lower()


def test_the_batch_shown_is_the_setting(page):
    from eli.core.runtime_settings import DEFAULTS, update_settings
    assert page.batch.value() == DEFAULTS["batch_size"] == page.initial_batch
    update_settings(batch_size=1024)
    assert load_fit.LoadFit().batch.value() == 1024


def test_a_number_box_clicked_takes_the_number_typed(page):
    """A key typed into "As much as fits" was refused, and 1024 typed into 128 made 1281024."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from eli.gui.widgets.rows import numbers_take_typing
    app = QApplication.instance()
    numbers_take_typing(app)
    page.show()
    page.activateWindow()
    page._advanced.setParent(None)
    page._advanced.show()
    for box, clicks in ((page.ctx, 1), (page.ctx, 2), (page.batch, 1), (page.ram, 1), (page.reserve, 2)):
        box.setValue(box.minimum())
        box.window().activateWindow()
        app.setActiveWindow(box.window())
        line = box.lineEdit()
        for _ in range(clicks):
            QTest.mouseClick(line, Qt.MouseButton.LeftButton, pos=line.rect().center())
            QTest.qWait(1)
        QTest.keyClicks(line, "64")
        assert box.value() == 64, box.text()
        box.clearFocus()
    assert page.batch.isVisibleTo(page) and not page._advanced.isAncestorOf(page.batch), "the batch is on the page itself"
