from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_setting_has_a_default():
    from eli.core.runtime_settings import DEFAULTS
    assert DEFAULTS["moe_expert_offload"] == "auto"


def test_the_choices_say_what_they_do_and_what_all_in_ram_costs():
    """"On — experts in RAM, all layers on the GPU" with "usually much faster" kept every layer's
    experts in RAM whatever the GPU had free: 148 s replies where Auto took 52 s."""
    src = (ROOT / "eli" / "gui" / "panels" / "startup.py").read_text(encoding="utf-8")
    assert '"on")' not in src and "usually much faster" not in src
    assert '"All experts in RAM — frees GPU memory for context; replies are slower", "all")' in src
