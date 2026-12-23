def test_the_setting_has_a_default():
    from eli.core.runtime_settings import DEFAULTS
    assert DEFAULTS["moe_expert_offload"] == "auto"


def test_the_choices_say_what_they_do_and_what_all_in_ram_costs():
    """"On: experts in RAM, usually much faster" kept every layer's experts in RAM whatever the GPU had free,
    and replies were slower. The choices offered are Auto, All in RAM (said to be slower) and Off."""
    import pytest
    pytest.importorskip("PySide6", reason="the window's toolkit is not installed here")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from eli.gui.panels.startup import StartupModelSelectionDialog
    dialog = StartupModelSelectionDialog(models=[], current_provider="custom_gguf", current_model_path="")
    try:
        combo = dialog.moe_offload_combo
        choices = {combo.itemData(i): combo.itemText(i) for i in range(combo.count())}
        assert set(choices) == {"auto", "all", "off"}
        assert "slower" in choices["all"] and "faster" not in " ".join(choices.values()).lower()
    finally:
        dialog.deleteLater()
