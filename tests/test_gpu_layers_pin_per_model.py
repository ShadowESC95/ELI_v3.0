"""A pinned GPU-layer count belongs to the model it was chosen for.

n_gpu_layers is an ABSOLUTE layer count stored under one global key, so it meant
something different on every model. Live: 7 layers -- correct for a 15.66GB 27B
on 8GB of VRAM -- carried over to a 4GB model whose 32 layers all fit in VRAM,
stranding 25 of them on the CPU. The tuner measured 32, reported "all layers on
GPU (free VRAM sufficient)", and stood down because the user's value wins. What
was missing was any record of WHICH model the pin was for.
"""
from pathlib import Path

import pytest

import eli.core.runtime_settings as rs


def test_the_provenance_key_exists_and_defaults_to_unknown():
    assert "n_gpu_layers_model" in rs.DEFAULTS
    assert rs.DEFAULTS["n_gpu_layers_model"] == ""


def test_the_key_survives_a_settings_load():
    """A key the schema drops would make the whole fix a no-op."""
    loaded = rs.load_settings() or {}
    assert "n_gpu_layers_model" in loaded


def test_all_layers_is_a_policy_and_survives_a_model_swap():
    """-1 means "offload everything" -- correct on EVERY model.

    Treating it as stale would quietly downgrade "try them all, then fall back
    to the measured fit" into "just use the fallback", which is a different and
    worse behaviour on capable hardware. The loader already reduces to fit.
    """
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf", {"n_gpu_layers": -1, "n_gpu_layers_model": "some-other-27b.gguf"})
    assert got == -1, "'all layers' was discarded on a model swap"


def test_the_99_earlier_releases_wrote_for_every_layer_is_read_as_every_layer(tmp_path, monkeypatch):
    """99 stood for every layer and fell short on a model of more than 99 layers; a settings file
    carrying it is read as llama.cpp's -1."""
    import json
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"n_gpu_layers": 99, "vision_n_gpu_layers": 99, "vision_fast_n_gpu_layers": 99}))
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(f))
    for var in ("ELI_GGUF_N_GPU_LAYERS", "ELI_N_GPU_LAYERS", "ELI_GPU_LAYERS"):
        monkeypatch.delenv(var, raising=False)
    s = rs._load_settings_unsanitized()
    assert (s["n_gpu_layers"], s["vision_n_gpu_layers"], s["vision_fast_n_gpu_layers"]) == (-1, -1, -1)


def test_a_specific_count_from_another_model_is_dropped():
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "qwen-27b.gguf"})
    assert got is None


def test_a_specific_count_for_this_model_is_honoured():
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "phi3.gguf"})
    assert got == 7


def test_saving_settings_does_not_turn_the_setting_into_a_global_override(tmp_path, monkeypatch):
    """apply_env, run after every save, copied n_gpu_layers into ELI_GGUF_N_GPU_LAYERS, which the
    loader reads first: an unpinned 0 became "processor only" and one model's pin applied to all."""
    from eli.cognition.gguf_inference import load_request
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    for var in ("ELI_GGUF_N_GPU_LAYERS", "ELI_N_GPU_LAYERS", "ELI_GPU_LAYERS"):
        monkeypatch.delenv(var, raising=False)
    rs.save_settings({"model_path": "/m/a.gguf"})
    assert load_request("/m/a.gguf").n_gpu_layers is None
    rs.save_settings({"n_gpu_layers": 7, "n_gpu_layers_model": "a.gguf", "n_gpu_layers_source": "user"})
    assert load_request("/m/a.gguf").n_gpu_layers == 7
    assert load_request("/m/b.gguf").n_gpu_layers is None


def test_model_identity_is_case_insensitive():
    """NTFS and default macOS filesystems are case-insensitive.

    "Phi3.gguf" and "phi3.gguf" are the same file to those users; comparing
    exactly discarded a pin they had just set, on every load.
    """
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "Phi3.GGUF"})
    assert got == 7


def test_windows_paths_resolve_on_any_host():
    """A backslash path must resolve even when a POSIX host reads it."""
    got = rs.pinned_gpu_layers_for_model(
        r"C:\models\phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "phi3.gguf"})
    assert got == 7
    assert rs.model_identity_key(r"C:\models\Phi3.gguf") == "phi3.gguf"
    assert rs.model_identity_key("/home/u/models/Phi3.gguf") == "phi3.gguf"


def test_a_different_model_is_still_rejected_after_normalisation():
    """Normalising must not make everything match."""
    assert rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "qwen-27b.gguf"}) is None


# ── ctx-awareness (port of v2.4.56) ─────────────────────────────────────────
# A pinned layer count is only as valid as the ctx it was measured at: KV
# cache for every layer lives on GPU regardless of offload, so it scales with
# ctx directly. Live report (v2): gpu_layers=7 was measured (and correctly
# pinned) for THIS model at ctx=2048; the operator then typed ctx=12200 and
# loaded -- the model-identity check alone still said the pin applied (same
# model!), so 7 was enforced as a hard ceiling at a ctx it was never
# validated for, and the loader crushed batch and ctx far harder than
# necessary trying to squeeze under it. Same failure shape as the cross-model
# case above, one dimension over.
def test_a_pin_from_a_much_smaller_ctx_is_dropped():
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "phi3.gguf", "n_gpu_layers_ctx": 2048},
        current_ctx=12200)
    assert got is None, "a pin measured at ctx=2048 must not cap a load at ctx=12200"


def test_a_pin_at_the_same_ctx_is_still_honoured():
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "phi3.gguf", "n_gpu_layers_ctx": 2048},
        current_ctx=2048)
    assert got == 7


def test_ctx_is_ignored_when_the_caller_does_not_check_it():
    """Backward compatible: a caller that never passes current_ctx keeps the
    old (model-only) behaviour, e.g. a settings inspector with no load ctx."""
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "phi3.gguf", "n_gpu_layers_ctx": 2048})
    assert got == 7


def test_a_pin_saved_before_ctx_was_ever_stamped_is_not_spuriously_invalidated():
    """settings.json written before this fix has no n_gpu_layers_ctx key at
    all -- absence must not be treated as "definitely a different ctx"."""
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": 7, "n_gpu_layers_model": "phi3.gguf"},
        current_ctx=12200)
    assert got == 7


def test_all_layers_pin_survives_a_ctx_change_too():
    """-1 is a policy, correct at every ctx as well as every model."""
    got = rs.pinned_gpu_layers_for_model(
        "/models/phi3.gguf",
        {"n_gpu_layers": -1, "n_gpu_layers_model": "phi3.gguf", "n_gpu_layers_ctx": 2048},
        current_ctx=12200)
    assert got == -1


# ── the Settings box: only a typed count is the user's ──────────────────────
# The box shows the saved count and the tuner's last figure too. Read as the user's, the tuner's
# figure (planned while the previous model still held the cards) capped every later load: 21 of
# 42 layers with 14 GB free, at every launch.

def _settings_window(model):
    import pytest
    pytest.importorskip("PySide6", reason="the window's toolkit is not installed here (CI's no-GUI step)")
    from PySide6.QtWidgets import QApplication, QSpinBox
    QApplication.instance() or QApplication([])
    from eli.gui.main_window._mixins.settings_model import SettingsModelMixin as M

    class _Window:
        _set_gpu_layers_box = M._set_gpu_layers_box
        _note_gpu_layers_typed = M._note_gpu_layers_typed
        _typed_gpu_layers = M._typed_gpu_layers
        _users_gpu_layers = M._users_gpu_layers

        def resolve_selected_model_path(self):
            return model[0]
    w = _Window()
    w.n_gpu_layers_input = QSpinBox()
    w.n_gpu_layers_input.setRange(0, 9999)
    w.n_gpu_layers_input.valueChanged.connect(w._note_gpu_layers_typed)
    return w


def test_a_count_the_window_put_in_the_box_is_no_ceiling(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    rs.save_settings({"n_gpu_layers": 21, "n_gpu_layers_model": "a.gguf", "n_gpu_layers_source": "tuner"})
    w = _settings_window(["/m/a.gguf"])
    w._set_gpu_layers_box(21)                     # the saved figure, the tuner's
    assert w._typed_gpu_layers("/m/a.gguf") is None and w._users_gpu_layers("/m/a.gguf") is None


def test_a_count_the_user_typed_is_theirs_for_that_model(tmp_path, monkeypatch):
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    model = ["/m/a.gguf"]
    w = _settings_window(model)
    w._set_gpu_layers_box(31)
    w.n_gpu_layers_input.setValue(12)             # the user
    assert w._typed_gpu_layers("/m/a.gguf") == 12 == w._users_gpu_layers("/m/a.gguf")
    assert w._typed_gpu_layers("/m/b.gguf") is None, "typed for another model"


def test_the_load_and_the_save_read_the_box_only_as_typed():
    text = (Path(__file__).resolve().parents[1] / "eli/gui/main_window/_mixins/settings_model.py").read_text(encoding="utf-8")
    i = text.index("    def load_model(self):")
    load = text[i:text.index("\n    def ", i + 10)]
    assert "n_gpu_layers = self.n_gpu_layers_input.value()" not in load
    assert "self._typed_gpu_layers(" in load
    i = text.index("    def _apply_hardware_recommendation_for_model")
    tune = text[i:text.index("\n    def ", i + 10)]
    assert "_user_pinned_layers = int(self.n_gpu_layers_input.value())" not in tune
    assert text.count("self.n_gpu_layers_input.setValue(") == 1, \
        "a count set without _set_gpu_layers_box reads as typed"


# ── the batch: likewise only a typed one is the user's ──────────────────────
# The tuner kept whatever batch the box held as "the user's choice", and nothing told a typed batch
# from the window's: the planner could not choose a larger one for a model whose experts stay in RAM,
# which llama.cpp copies to the cards once per batch of a prompt.

def test_a_batch_is_the_users_only_when_typed():
    pytest.importorskip("PySide6", reason="the window's toolkit is not installed here (CI's no-GUI step)")
    from PySide6.QtWidgets import QApplication, QSpinBox
    QApplication.instance() or QApplication([])
    from eli.gui.main_window._mixins.settings_model import SettingsModelMixin as M

    class _Window:
        _set_batch_box = M._set_batch_box
        _note_batch_typed = M._note_batch_typed
    w = _Window()
    w.batch_size_input = QSpinBox()
    w.batch_size_input.setRange(1, 1 << 20)
    w.batch_size_input.valueChanged.connect(w._note_batch_typed)
    w._set_batch_box(256)                          # the saved batch, or the tuner's
    assert not getattr(w, "_batch_typed", False)
    w.batch_size_input.setValue(1024)              # the user
    assert w._batch_typed


def test_the_load_keeps_a_batch_only_as_set_when_it_was_typed(monkeypatch):
    from eli.cognition.gguf_inference import load_request
    monkeypatch.delenv("ELI_GGUF_N_BATCH", raising=False)
    assert load_request("/m/a.gguf", {"batch_size": 256}).batch_typed is False
    assert load_request("/m/a.gguf", {"batch_size": 256, "batch_size_source": "tuner"}).batch_typed is False
    assert load_request("/m/a.gguf", {"batch_size": 256, "batch_size_source": "user"}).batch_typed is True
    monkeypatch.setenv("ELI_GGUF_N_BATCH", "128")
    assert load_request("/m/a.gguf", {"batch_size": 256}).batch_typed is True, "the operator's variable"
