"""SettingsModelMixin — 46 EliMainWindow methods (v3 GUI mixin split)."""
from __future__ import annotations
from eli.gui import design
from eli.gui.main_window._common import *  # noqa: F401,F403
from eli.gui.widgets.rows import Fold, button, field, row


def _eli_shutting_down() -> bool:
    """ELI was closed while this ran (gguf_inference.signal_shutdown, from the window's close)."""
    try:
        from eli.cognition.gguf_inference import is_shutting_down
        return bool(is_shutting_down())
    except Exception:
        log.debug("shutdown state unreadable", exc_info=True)
        return False

class SettingsModelMixin:
    def change_reasoning_mode(self, label: str = 'quick'):
        self._reasoning_mode = self._REASONING_MODE_LABELS.get(label, "quick")
        try:
            self.chat_display.append(
                f'<span style="color:#22d3ee;font-size:11px;">⚙️ Mode: {label}</span><br>'
            )
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    def _auto_detect_reasoning_mode(self, text: str) -> Optional[str]:
        """Return the canonical reasoning-mode id implied by `text`, or None."""
        if not text:
            return None
        low = text.lower()
        for mode, patterns in self._AUTO_MODE_PATTERNS:
            for pat in patterns:
                if re.search(pat, low):
                    return mode
        return None

    def _maybe_auto_select_reasoning_mode(self, user_text: str) -> None:
        """If auto-mode is on, pick a reasoning mode from `user_text` keywords."""
        if not getattr(self, "_auto_reasoning_mode", False):
            return
        detected = self._auto_detect_reasoning_mode(user_text)
        if not detected:
            return
        if detected == getattr(self, "_reasoning_mode", "quick"):
            return
        for i in range(self.reasoning_mode_combo.count()):
            label = self.reasoning_mode_combo.itemText(i)
            if self._REASONING_MODE_LABELS.get(label) == detected:
                self.reasoning_mode_combo.blockSignals(True)
                self.reasoning_mode_combo.setCurrentIndex(i)
                self.reasoning_mode_combo.blockSignals(False)
                self._reasoning_mode = detected
                try:
                    self.chat_display.append(
                        f'<span style="color:#22d3ee;font-size:11px;">'
                        f'🤖 Auto-mode → {label}</span><br>'
                    )
                except Exception:
                    log.debug("suppressed exception", exc_info=True)
                break

    def open_settings_tab(self):
        try:
            idx = self.tabs.indexOf(self._settings_root)
            if idx >= 0:
                self.tabs.setCurrentIndex(idx)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    def open_agent_wizard(self):
        """Open the AgentSpec wizard — same format as Settings ▸ Agents ▸ Create."""
        dlg = AgentCreateDialog(parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._wizard_display_message(
                "Agent specification saved. If it is still disabled, enable it in "
                "**Settings → Agents**, then try a message that matches its triggers."
            )

    def _open_prefilled_agent_spec(self, prefill: dict):
        dlg = AgentCreateDialog(parent=self, prefill=prefill)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._wizard_display_message(
                "Agent specification saved. Enable it in **Settings → Agents** if needed."
            )

    def _wizard_display_message(self, text: str):
        """Append a wizard ELI message to the chat display (must run on main thread)."""
        ts = now_hms()
        html = re.sub(r"\*\*(.*?)\*\*", r"<b>\1</b>", text)
        html = html.replace("\n", "<br>")
        self.chat_display.append(
            f'<br><b><span style="color:#22d3ee;">🤖 ELI Wizard [{ts}]:</span></b>'
            f'<br><span style="color:#dbeafe;">{html}</span><br>'
        )
        self.chat_display.ensureCursorVisible()

    def _handle_wizard_input(self, user_text: str):
        """Process one wizard answer; advance to next question or generate the agent."""
        if user_text.strip().lower() in ("cancel", "exit", "stop", "quit"):
            self._agent_wizard_state = None
            self._wizard_display_message("Wizard cancelled. Back to normal chat mode.")
            return

        state = self._agent_wizard_state
        state["answers"].append(user_text)
        state["step"] += 1

        if state["step"] < len(self._WIZARD_QUESTIONS):
            self.wizard_say_signal.emit(self._WIZARD_QUESTIONS[state["step"]])
        else:
            self._agent_wizard_state = None
            answers = state["answers"]
            self._wizard_display_message(
                "Got all 3 answers — opening the agent specification editor for review."
            )
            prefill = AgentCreateDialog.prefill_from_legacy_wizard(*answers)
            QTimer.singleShot(
                0,
                lambda: self._open_prefilled_agent_spec(prefill),
            )

    def open_advanced_settings(self, tab="agents"):
        """The settings dialog at a page named by its key (AdvancedSettingsDialog.open_page)."""
        dlg = AdvancedSettingsDialog(parent=self, start_tab=tab)
        dlg.exec()

    def open_extensions_page(self, page: str = "installed") -> None:
        """The Extensions tab at one of its pages: where plugins are installed and managed."""
        ext = getattr(self, "_extensions_widget", None)
        if ext is None:
            return
        self._focus_tab_widget(ext)
        if hasattr(ext, "open_page"):
            ext.open_page(page)

    def _settings_page(self, title: str, subtitle: str = "") -> tuple:
        """Return (page_widget, vbox) with a compact styled header."""
        page = QWidget()
        page.setStyleSheet("QWidget { background: transparent; }")
        vbox = QVBoxLayout(page)
        vbox.setContentsMargins(20, 14, 20, 12)
        vbox.setSpacing(10)

        h = QLabel(title)
        h.setStyleSheet("font-size:14px;font-weight:700;color:#e8eaf0;")
        vbox.addWidget(h)
        if subtitle:
            s = QLabel(subtitle)
            s.setStyleSheet("font-size:11px;color:#8aa4c8;")
            s.setWordWrap(True)
            vbox.addWidget(s)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("QFrame{color:#282c38;max-height:1px;}")
        vbox.addWidget(sep)

        return page, vbox

    @staticmethod
    def _shown_cache_type(stored) -> str:
        """The settings entry for a stored KV cache type (gguf_sizes.cache_setting)."""
        from eli.core.gguf_sizes import cache_setting
        return cache_setting(stored)

    def _field_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet(f"color:{design.SUBTLE};")
        return lbl

    def _section_card(self, parent_layout, title: str = "", folded: bool = False) -> QFormLayout:
        """A card of settings under its title; returns its form. `folded`: only the title shows until it is opened."""
        card = QWidget()
        card.setStyleSheet(f"QWidget{{background:#0d1421;border-radius:8px;}}QLabel{{color:{design.TEXT};}}")
        inside = QVBoxLayout(card)
        inside.setContentsMargins(14, 10, 14, 12)
        inside.setSpacing(8)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)
        if folded:
            fold = Fold(title, lambda: card)
            card.setParent(fold)
            card.hide()
            parent_layout.addWidget(fold)
        else:
            if title:
                named = QLabel(title)
                named.setStyleSheet(f"color:{design.TEXT};font-weight:700;")
                inside.addWidget(named)
            parent_layout.addWidget(card)
        inside.addLayout(form)
        return form

    def _button_row(self, *buttons) -> QHBoxLayout:
        across = QHBoxLayout()
        across.setSpacing(8)
        for each in buttons:
            across.addWidget(each)
        across.addStretch(1)
        return across

    def _build_settings_model_page(self) -> QWidget:
        from eli.core.runtime_settings import load_settings as saved
        from eli.gui.panels.model_choice import ModelChoice
        page, vbox = self._settings_page("Models", "Which models ELI thinks, sees, draws, hears and remembers with. "
                                                   "Save keeps them; the one it talks with is loaded from the Model menu or at the next start.")
        self.models_page = ModelChoice(saved() or {})
        self.models_page.image_model_chosen.connect(self._image_model_selected)
        vbox.addWidget(self.models_page, 1)
        return page

    def _image_model_selected(self, path: str):
        """The image model chosen on the Models page is the Image Studio's too."""
        if hasattr(self, "image_model_path_input"):
            self.image_model_path_input.setText(path)
        if hasattr(self, "image_model_combo"):
            idx = self.image_model_combo.findData(path)
            if idx >= 0:
                self.image_model_combo.setCurrentIndex(idx)
            else:
                self.image_model_combo.setEditText(path)

    def _natural_voice_status(self) -> tuple:
        """(what the natural voices need here, in a sentence, or "" when they can speak; whether ELI
        can make them now: the GPU has room and only their runtime is missing). The voice lists offer
        only voices that can speak now; this says what the others need."""
        from eli.perception.tts_router import get_active_voice, voice_availability, voice_display_name
        active = get_active_voice()
        avail = voice_availability(active if active.startswith(("natural:", "clone:")) else "natural:")
        if avail["ok"]:
            return "", False
        if active.startswith(("natural:", "clone:")):
            text = (f"Your chosen voice, {voice_display_name(active)}, cannot speak here yet: {avail['why']}. "
                    "Kokoro's voice speaks until it can.")
        else:
            text = f"Natural voices (Qwen3-TTS) are not offered here: {avail['why']}."
        return text, bool(avail["can_make"])

    def _build_natural_voice_row(self, form) -> None:
        """What the natural voices need on this machine, and a button to make them where they can be."""
        try:
            text, can_make = self._natural_voice_status()
        except Exception:
            log.debug("[TTS] natural voice status unknown", exc_info=True)
            return
        self._natural_voice_note = QLabel(text)
        self._natural_voice_note.setWordWrap(True)
        self._natural_voice_note.setStyleSheet("color:#d6b25e; font-size:11px;")
        self._natural_voice_note.setVisible(bool(text))
        form.addRow(self._natural_voice_note)
        self._natural_voice_make_btn = QPushButton("Make the natural voices")
        self._natural_voice_make_btn.setToolTip(
            "Fetch Qwen3-TTS's runtime once (uv, a Python of its own, PyTorch for this GPU and qwen-tts); "
            "its weights follow the first time it speaks. Kokoro speaks meanwhile.")
        self._natural_voice_make_btn.setVisible(can_make)
        self._natural_voice_make_btn.clicked.connect(self._make_natural_voices)
        form.addRow(self._natural_voice_make_btn)

    def _make_natural_voices(self) -> None:
        """Make Qwen3-TTS's runtime in the background (qwen3_runtime.make_if_room); the voice lists
        are filled again when it is ready."""
        try:
            from eli.perception import qwen3_runtime
            res = qwen3_runtime.make_if_room(background=True)
        except Exception as ex:
            log.warning("[TTS] the natural voices' runtime was not started", exc_info=True)
            res = {"ok": False, "skipped": str(ex)}
        note = getattr(self, "_natural_voice_note", None)
        btn = getattr(self, "_natural_voice_make_btn", None)
        if btn is not None:
            btn.setEnabled(not res.get("ok"))
        if note is not None:
            note.setText("Making the natural voices' runtime in the background; they appear in the voice "
                         "list once it is ready." if res.get("ok") else
                         f"Not made: {res.get('skipped') or res.get('error') or 'unknown reason'}.")
            note.setVisible(True)

    _VOICE_TEST_PHRASES = {"en": "ELI voice test. Systems operational.", "zh": "ELI 语音测试，系统运行正常。"}

    def test_voice(self, voice_id: str):
        try:
            from eli.perception.tts_router import speak, voice_language
            vid = str(voice_id or "")
            phrase = self._VOICE_TEST_PHRASES.get(voice_language(vid), self._VOICE_TEST_PHRASES["en"])
            speak(phrase, voice_name=vid)
        except (ImportError, OSError, RuntimeError, ValueError) as e:
            log.debug(f"[TTS] Test error: {e}")

    def open_voice_library(self):
        """The upstream voice library; every voice list is filled again when it closes."""
        try:
            from eli.gui.widgets.voice_downloader import VoiceDownloadDialog
            dlg = VoiceDownloadDialog(self)
            dlg.voices_changed.connect(self._reload_voice_selectors)
            dlg.exec()
        except Exception as e:
            log.debug(f"[TTS] voice library dialog failed: {e}", exc_info=True)
            QMessageBox.warning(self, "Voice library", f"Could not open the voice library:\n{e}")

    def _reload_voice_selectors(self):
        """Repopulate every voice dropdown after the library installs a new voice,
        preserving the current selection so the user never loses their choice."""
        try:
            from eli.perception.tts_router import (
                list_voices, get_active_voice, voice_display_name,
            )
            voices = list(list_voices() or [])
            active = get_active_voice()
        except Exception as ex:
            log.debug(f"[GUI] voice reload failed: {ex}", exc_info=True)
            return
        for combo in (getattr(self, "voice_combo", None), getattr(self, "_voice_selector", None)):
            if combo is None:
                continue
            try:
                keep_id = combo.currentData()
                if not keep_id:
                    keep_id = combo.currentText()
                combo.blockSignals(True)
                combo.clear()
                active_idx = 0
                for i, v in enumerate(voices):
                    combo.addItem(voice_display_name(v), v)
                    if v == (keep_id if keep_id in voices else active):
                        active_idx = i
                if combo.count():
                    combo.setCurrentIndex(active_idx)
                combo.setEnabled(bool(voices))
                combo.blockSignals(False)
            except Exception as ex:
                log.debug(f"[GUI] voice combo repopulate failed: {ex}", exc_info=True)
        note = getattr(self, "_natural_voice_note", None)
        if note is not None:
            try:
                text, can_make = self._natural_voice_status()
                note.setText(text)
                note.setVisible(bool(text))
                self._natural_voice_make_btn.setVisible(can_make)
            except Exception:
                log.debug("[TTS] natural voice status not refreshed", exc_info=True)

    @staticmethod
    def _cpu_threads_box() -> QSpinBox:
        """CPU threads for llama.cpp: 0 is auto (this machine's physical cores,
        eli/core/hardware_profile.recommend_cpu_threads), up to every thread it has."""
        box = QSpinBox()
        box.setRange(0, max(1, os.cpu_count() or 1))
        box.setSpecialValueText("auto")
        box.setValue(0)
        try:
            from eli.core.hardware_profile import recommend_cpu_threads
            auto = f"auto is {int(recommend_cpu_threads())} on this machine (its physical cores)"
        except Exception:
            auto = "auto is this machine's physical cores"
        box.setToolTip(f"Threads llama.cpp runs on the CPU; {auto}. A number is kept as yours.")
        return box

    def _build_settings_runtime_page(self) -> QWidget:
        page, vbox = self._settings_page(
            "Runtime",
            "How the model is started and how much of this computer it may use. Left on auto, ELI works the numbers out itself."
        )
        form = self._section_card(vbox, "The model")

        self.n_ctx_input = QSpinBox()
        self.n_ctx_input.setRange(0, 2_147_483_647)
        self.n_ctx_input.setSpecialValueText("auto")
        self.n_ctx_input.setValue(0)
        self.n_ctx_input.setSingleStep(2048)
        self.n_ctx_input.setToolTip(
            "Token context window. auto sizes it for the model and this machine's free memory; "
            "a number is kept for the model it was set for.")
        form.addRow(self._field_label("How much it keeps in view (context)"), self.n_ctx_input)

        expert = self._section_card(vbox, "For experts: threads, layers, batch, cache", folded=True)
        self.n_threads_input = self._cpu_threads_box()
        expert.addRow(self._field_label("Processor threads"), self.n_threads_input)

        self.n_gpu_layers_input = QSpinBox()
        self.n_gpu_layers_input.setRange(0, 9999)
        self._set_gpu_layers_box(99)
        self.n_gpu_layers_input.setToolTip(
            "The most layers the model may put on the GPU. A number you type here caps the load plan for "
            "this model; otherwise the plan puts on the GPUs as many layers as their free memory holds, "
            "and this box shows the last figure.")
        self.n_gpu_layers_input.valueChanged.connect(self._note_gpu_layers_typed)
        expert.addRow(self._field_label("Layers on the graphics card, at most"), self.n_gpu_layers_input)

        self.batch_size_input = QSpinBox()
        self.batch_size_input.setRange(1, 2_147_483_647)
        from eli.core.runtime_settings import DEFAULTS as _setting_defaults
        self.batch_size_input.setValue(int(_setting_defaults["batch_size"]))
        self.batch_size_input.setSingleStep(64)
        self.batch_size_input.setToolTip("Prompt processing batch size — larger is faster but uses more VRAM. "
                                         "One you type is never raised, only cut when the GPUs cannot hold it; "
                                         "otherwise the planner chooses it")
        self.batch_size_input.valueChanged.connect(self._note_batch_typed)
        expert.addRow(self._field_label("Batch size"), self.batch_size_input)

        self.cache_type_k_combo = QComboBox()
        for words, kind in (("whole numbers (f16)", ""), ("packed (q8_0)", "q8_0")):
            self.cache_type_k_combo.addItem(words, kind)
        self.cache_type_k_combo.setToolTip(
            "KV cache quantization for keys. q8_0 = nearly twice the context for the same "
            "VRAM, with the same answers. Empty = fp16 (no quantization)."
        )
        expert.addRow(self._field_label("KV cache, keys"), self.cache_type_k_combo)

        self.cache_type_v_combo = QComboBox()
        for words, kind in (("whole numbers (f16)", ""), ("packed (q8_0)", "q8_0")):
            self.cache_type_v_combo.addItem(words, kind)
        self.cache_type_v_combo.setToolTip(
            "KV cache quantization for values. Match this to the K setting."
        )
        expert.addRow(self._field_label("KV cache, values"), self.cache_type_v_combo)

        self.auto_load_checkbox = QCheckBox("Load the model when ELI starts")
        self.auto_load_checkbox.setStyleSheet("color:#dbeafe;")
        form.addRow(self.auto_load_checkbox)

        self.startup_model_picker_checkbox = QCheckBox("Ask which model to use when ELI starts")
        self.startup_model_picker_checkbox.setStyleSheet("color:#dbeafe;")
        self.startup_model_picker_checkbox.setChecked(True)
        form.addRow(self.startup_model_picker_checkbox)

        self._build_live_runtime_monitor_section(vbox)

        vbox.addStretch()
        return page

    def _build_settings_reasoning_page(self) -> QWidget:
        page, vbox = self._settings_page(
            "Reasoning",
            "How long and how freely ELI answers, and what each reasoning mode works with. "
            "ELI's own numbers follow the model; a number you change is yours and stays."
        )
        form = self._section_card(vbox, "Every reply")
        self.max_tokens_input = QSpinBox()
        self.max_tokens_input.setRange(0, 2_147_483_647)
        self.max_tokens_input.setSpecialValueText("auto")
        self.max_tokens_input.setValue(0)
        self.max_tokens_input.setToolTip("The most one reply may be long. Auto is half of the context the model loaded with.")
        self.max_tokens_input.setSingleStep(128)
        form.addRow(self._field_label("Longest reply (tokens)"), self.max_tokens_input)

        self.temperature_input = QDoubleSpinBox()
        self.temperature_input.setRange(0.0, 2.0)
        self.temperature_input.setValue(0.7)
        self.temperature_input.setSingleStep(0.05)
        self.temperature_input.setToolTip("0 = deterministic · 1 = creative · 2 = chaotic")
        form.addRow(self._field_label("Temperature: 0 strict, 1 creative"), self.temperature_input)

        self.temp_slider = QSlider(Qt.Orientation.Horizontal)
        self.temp_slider.setRange(0, 200)
        self.temp_slider.setValue(70)
        self.temp_slider.valueChanged.connect(
            lambda v: self.temperature_input.setValue(v / 100)
        )
        self.temperature_input.valueChanged.connect(
            lambda v: self.temp_slider.setValue(int(v * 100))
        )
        form.addRow("", self.temp_slider)
        self._reasoning_preset_fields = {}
        from eli.core import mode_budgets
        presets = mode_budgets.in_effect()

        for mode, title in self._REASONING_PAGE_MODES:
            preset = presets.get(mode) or {}
            if not preset:
                continue
            form = self._section_card(vbox, title, folded=True)
            keys = [k for k in self._REASONING_KEY_ORDER if k in preset]
            keys += sorted(k for k in preset if k not in keys and k != "voice")
            if "voice" in preset:
                keys.append("voice")
            for key in keys:
                val = preset[key]
                w = None
                if isinstance(val, bool):
                    w = QCheckBox()
                    w.setChecked(val)
                elif isinstance(val, int):
                    w = QSpinBox()
                    w.setRange(-1, 32768)
                    w.setValue(int(val))
                    if "token" in key:
                        w.setSingleStep(64)
                elif isinstance(val, float):
                    w = QDoubleSpinBox()
                    w.setRange(0.0, 8.0)
                    w.setDecimals(2)
                    w.setSingleStep(0.05)
                    w.setValue(float(val))
                elif isinstance(val, str):
                    if len(val) > 60 or key == "voice":
                        w = QTextEdit()
                        w.setPlainText(val)
                        w.setMaximumHeight(64)
                    else:
                        w = QLineEdit(val)
                if w is None:
                    continue
                tip = self._REASONING_KEY_HELP.get(key)
                if tip:
                    w.setToolTip(tip)
                form.addRow(self._field_label(key.replace("_", " ")), w)
                self._reasoning_preset_fields[(mode, key)] = w

        btn_row = QHBoxLayout()
        save_btn = QPushButton("Save the modes' numbers")
        save_btn.clicked.connect(self._save_reasoning_presets)
        btn_row.addWidget(save_btn)
        rederive_btn = QPushButton("↺ Back to ELI's own")
        rederive_btn.setToolTip(
            "Show ELI's own numbers for this model and context again "
            "(does not save until you press Save)")
        rederive_btn.clicked.connect(self._rederive_reasoning_presets)
        btn_row.addWidget(rederive_btn)
        btn_row.addStretch()
        self._reasoning_presets_status = QLabel("")
        btn_row.addWidget(self._reasoning_presets_status)
        vbox.addLayout(btn_row)

        vbox.addStretch()
        return page

    def _read_reasoning_field(self, w):
        if isinstance(w, QCheckBox):
            return bool(w.isChecked())
        if isinstance(w, QSpinBox):
            return int(w.value())
        if isinstance(w, QDoubleSpinBox):
            return float(w.value())
        if isinstance(w, QTextEdit):
            return w.toPlainText()
        if isinstance(w, QLineEdit):
            return w.text()
        return None

    def _save_reasoning_presets(self):
        try:
            from eli.core import mode_budgets
            chosen = {}
            for (mode, key), w in self._reasoning_preset_fields.items():
                val = self._read_reasoning_field(w)
                if val is not None:
                    chosen.setdefault(mode, {})[key] = val
            mode_budgets.keep(chosen)
            self._reasoning_presets_status.setText("✓ saved — live from the next request")
            log.debug("[SETTINGS] reasoning mode presets saved")
        except Exception as e:
            self._reasoning_presets_status.setText(f"✗ save failed: {e}")
            log.debug(f"[SETTINGS] reasoning preset save failed: {e}")

    def _rederive_reasoning_presets(self):
        try:
            from eli.core import mode_budgets
            derived = mode_budgets.for_now()
            for (mode, key), w in self._reasoning_preset_fields.items():
                val = (derived.get(mode) or {}).get(key)
                if val is None:
                    continue
                if isinstance(w, QCheckBox):
                    w.setChecked(bool(val))
                elif isinstance(w, QSpinBox):
                    w.setValue(int(val))
                elif isinstance(w, QDoubleSpinBox):
                    w.setValue(float(val))
                elif isinstance(w, QTextEdit):
                    w.setPlainText(str(val))
                elif isinstance(w, QLineEdit):
                    w.setText(str(val))
            self._reasoning_presets_status.setText("↺ ELI's own numbers — press Save to apply")
        except Exception as e:
            self._reasoning_presets_status.setText(f"✗ could not read them: {e}")

    def _build_settings_identity_page(self) -> QWidget:
        page, vbox = self._settings_page(
            "Identity",
            "What ELI calls you, how it speaks to you, and how the pictures it makes look."
        )

        form = self._section_card(vbox, "You")
        self.user_name_input = QLineEdit()
        self.user_name_input.setPlaceholderText("Your preferred name")
        form.addRow(self._field_label("Name"), self.user_name_input)

        self.communication_style_combo = QComboBox()
        self.communication_style_combo.setEditable(True)
        self.communication_style_combo.addItems([
            "",
            "blunt, concise, no preamble",
            "warm and encouraging",
            "dry humour, a bit sarcastic",
            "formal and precise",
            "playful and casual",
            "thorough — walk me through the reasoning",
        ])
        self.communication_style_combo.setToolTip(
            "How you want ELI to talk to you (tone / humour). Blank = ELI's default emergent "
            "voice. This takes priority over the tone ELI infers. You can also just tell ELI "
            "in chat, e.g. 'speak to me more bluntly'."
        )
        if self.communication_style_combo.lineEdit() is not None:
            self.communication_style_combo.lineEdit().setPlaceholderText(
                "Default — ELI's own emergent voice (or type e.g. blunt, warm, formal...)")
        form.addRow(self._field_label("Tone / how ELI speaks"), self.communication_style_combo)

        form2 = self._section_card(vbox, "Pictures: your taste", folded=True)
        self.image_profile_notes_input = QTextEdit()
        self.image_profile_notes_input.setPlaceholderText(
            "Visual identity cues, preferred subjects, moods, brand notes, favourite colours..."
        )
        self.image_profile_notes_input.setMinimumHeight(110)
        form2.addRow(self._field_label("Visual notes"), self.image_profile_notes_input)

        self.image_style_profile_combo = QComboBox()
        self.image_style_profile_combo.addItems(["auto", "balanced", "cinematic", "minimal", "luxury", "neon", "fantasy"])
        form2.addRow(self._field_label("Style bias"), self.image_style_profile_combo)

        self.image_palette_profile_combo = QComboBox()
        self.image_palette_profile_combo.addItems(["auto", "blue_dawn", "crimson_sunset", "emerald_aurora", "golden_storm", "monochrome_luxury", "neon_noir", "rose_steel", "solar_glass", "violet_dusk"])
        form2.addRow(self._field_label("Palette bias"), self.image_palette_profile_combo)

        self.image_auto_personalize_checkbox = QCheckBox("Blend image prompts with user/profile context")
        self.image_auto_personalize_checkbox.setStyleSheet("color:#dbeafe;")
        form2.addRow("", self.image_auto_personalize_checkbox)

        self.image_use_chat_context_checkbox = QCheckBox("Use recent chat context in image prompting")
        self.image_use_chat_context_checkbox.setStyleSheet("color:#dbeafe;")
        form2.addRow("", self.image_use_chat_context_checkbox)

        self.image_use_proactive_context_checkbox = QCheckBox("Use proactive patterns and habits in image prompting")
        self.image_use_proactive_context_checkbox.setStyleSheet("color:#dbeafe;")
        form2.addRow("", self.image_use_proactive_context_checkbox)

        form3 = self._section_card(vbox, "Pictures: size and number", folded=True)
        self.image_default_project_input = QLineEdit()
        self.image_default_project_input.setPlaceholderText("Optional reference folder for project-aware image generation")
        form3.addRow(self._field_label("Reference folder"), self.image_default_project_input)

        browse_row = QHBoxLayout()
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self.browse_image_project_folder)
        browse_row.addWidget(browse_btn)
        browse_row.addStretch()
        form3.addRow("", browse_row)

        self.image_default_count_input = QSpinBox()
        self.image_default_count_input.setRange(1, 24)
        self.image_default_count_input.setValue(1)
        form3.addRow(self._field_label("Default batch"), self.image_default_count_input)

        size_row = QHBoxLayout()
        self.image_default_width_input = QSpinBox()
        self.image_default_width_input.setRange(256, 4096)
        self.image_default_width_input.setSingleStep(64)
        self.image_default_width_input.setValue(1400)
        self.image_default_height_input = QSpinBox()
        self.image_default_height_input.setRange(256, 4096)
        self.image_default_height_input.setSingleStep(64)
        self.image_default_height_input.setValue(900)
        size_row.addWidget(self.image_default_width_input)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.image_default_height_input)
        form3.addRow(self._field_label("Default size"), size_row)

        self.image_auto_open_checkbox = QCheckBox("Auto-preview the first generated image")
        self.image_auto_open_checkbox.setStyleSheet("color:#dbeafe;")
        form3.addRow("", self.image_auto_open_checkbox)

        form4 = self._section_card(vbox, "Pictures: the image model and how it draws", folded=True)
        self.image_backend_default_combo = QComboBox()
        self.image_backend_default_combo.addItems(["auto", "diffusion", "procedural"])
        form4.addRow(self._field_label("Backend"), self.image_backend_default_combo)

        self.image_model_path_input = QLineEdit()
        self.image_model_path_input.setPlaceholderText("Path to a local SDXL / Flux / diffusion model directory or .safetensors checkpoint, ideally under models/image/")
        form4.addRow(self._field_label("Model path"), self.image_model_path_input)

        model_btn_row = QHBoxLayout()
        image_model_browse_btn = QPushButton("Browse…")
        image_model_browse_btn.clicked.connect(self.browse_image_model_path)
        model_btn_row.addWidget(image_model_browse_btn)
        model_refresh_btn = QPushButton("Detect Local Models")
        model_refresh_btn.clicked.connect(self.refresh_image_model_sources)
        model_btn_row.addWidget(model_refresh_btn)
        model_btn_row.addStretch()
        form4.addRow("", model_btn_row)

        self.image_device_default_combo = QComboBox()
        self.image_device_default_combo.addItems(["auto", "cuda", "cpu"])
        form4.addRow(self._field_label("Device"), self.image_device_default_combo)

        self.image_quality_default_combo = QComboBox()
        self.image_quality_default_combo.addItems(["draft", "balanced", "ultra", "extreme"])
        self.image_quality_default_combo.currentTextChanged.connect(self._apply_image_default_quality_preset)
        form4.addRow(self._field_label("Quality"), self.image_quality_default_combo)

        default_render_row = QHBoxLayout()
        self.image_steps_default_input = QSpinBox()
        self.image_steps_default_input.setRange(8, 120)
        self.image_steps_default_input.setValue(36)
        self.image_guidance_default_input = QDoubleSpinBox()
        self.image_guidance_default_input.setRange(1.0, 20.0)
        self.image_guidance_default_input.setSingleStep(0.1)
        self.image_guidance_default_input.setValue(7.2)
        default_render_row.addWidget(QLabel("Steps"))
        default_render_row.addWidget(self.image_steps_default_input)
        default_render_row.addSpacing(8)
        default_render_row.addWidget(QLabel("CFG"))
        default_render_row.addWidget(self.image_guidance_default_input)
        form4.addRow(self._field_label("Render"), default_render_row)

        self.image_negative_default_input = QTextEdit()
        self.image_negative_default_input.setPlaceholderText("Default negative prompt for diffusion renders")
        self.image_negative_default_input.setMaximumHeight(90)
        form4.addRow(self._field_label("Negative"), self.image_negative_default_input)

        vbox.addStretch()
        return page

    def _build_voice_card(self, vbox) -> None:
        """The voice ELI speaks with: choose, hear, fetch, make and remove one."""
        tts_form = self._section_card(vbox, "ELI's voice")
        try:
            from eli.perception.tts_router import (
                list_voices as _list_voices,
                get_active_voice as _get_active_voice,
                set_active_voice as _set_active_voice,
                voice_display_name as _voice_display_name,
                resolve_voice_id as _resolve_voice_id,
            )
            self._voice_selector = QComboBox()
            _voices = _list_voices()
            _active = _get_active_voice()
            _active_idx = 0
            for i, _v in enumerate(_voices):
                self._voice_selector.addItem(_voice_display_name(_v), _v)
                if _v == _active:
                    _active_idx = i
            if _voices:
                self._voice_selector.setCurrentIndex(_active_idx)

            def _on_voice_changed(_name: str):
                try:
                    _vid = _resolve_voice_id(_name)
                    if getattr(self, "_voice_selector", None) is not None:
                        _data = self._voice_selector.currentData()
                        if _data:
                            _vid = str(_data)
                    _set_active_voice(_vid)
                except Exception:
                    log.debug("suppressed exception", exc_info=True)

            self._voice_selector.currentTextChanged.connect(_on_voice_changed)

            _test_btn = QPushButton("▶ Test")
            def _test_voice():
                self.test_voice(self._voice_selector.currentData() or self._voice_selector.currentText())
            _test_btn.clicked.connect(_test_voice)
            _remove_btn = QPushButton("✕ Remove this voice")
            _remove_btn.setToolTip("Delete a voice made from a recording, with the recording ELI kept of it.")

            def _sync_remove_btn(*_args):
                _remove_btn.setEnabled(str(self._voice_selector.currentData() or "").startswith("clone:"))

            def _remove_voice():
                vid = str(self._voice_selector.currentData() or "")
                if not vid.startswith("clone:"):
                    return
                shown = self._voice_selector.currentText()
                if QMessageBox.question(self, "Remove voice",
                                        f"Delete the voice '{shown}' and the recording it was made from?",
                                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
                                        ) != QMessageBox.StandardButton.Yes:
                    return
                from eli.perception import tts_xtts
                res = tts_xtts.delete_clone(vid)
                if not res.get("ok"):
                    QMessageBox.warning(self, "Couldn't remove voice", str(res.get("error") or "unknown error"))
                self._reload_voice_selectors()
                _sync_remove_btn()

            _remove_btn.clicked.connect(_remove_voice)
            self._voice_selector.currentIndexChanged.connect(_sync_remove_btn)
            _sync_remove_btn()
            _get_btn = QPushButton("Voice library…")
            _get_btn.setToolTip(
                "Browse ELI's voices — American and British English, female and male — "
                "and fetch any that are not on this machine yet.")

            _get_btn.clicked.connect(self.open_voice_library)
            _voice_row = self._button_row(self._voice_selector, _test_btn, _get_btn, _remove_btn)
            tts_form.addRow(self._field_label("Speaks as"), _voice_row)
            self._build_natural_voice_row(tts_form)
            own_form = self._section_card(vbox, "Make a voice from a recording", folded=True)

            _VOICE_CLIP_EXTS = (".wav", ".mp3", ".mp4", ".m4a", ".ogg", ".flac", ".aac", ".webm")

            def _create_voice_from_path(path: str):
                try:
                    import os as _os
                    if _os.path.splitext(path)[1].lower() not in _VOICE_CLIP_EXTS:
                        QMessageBox.warning(self, "Create voice",
                                             f"Not a recognised audio/video clip: {path}")
                        return
                    from PySide6.QtWidgets import QInputDialog
                    default_name = _os.path.splitext(_os.path.basename(path))[0]
                    name, ok = QInputDialog.getText(self, "Name this voice",
                                                    "Voice name:", text=default_name)
                    if not ok or not name.strip():
                        return
                    from eli.perception import tts_xtts
                    res = tts_xtts.add_clone(name.strip(), path)
                    if res.get("ok"):
                        try:
                            from eli.perception.tts_router import set_active_voice
                            set_active_voice(res.get("id") or ("clone:" + name.strip()))
                        except Exception:
                            log.debug("[TTS] set created voice active failed", exc_info=True)
                        self._reload_voice_selectors()
                        extra = ""
                        if not res.get("synth_ready"):
                            extra = (
                                "\n\nThis machine cannot run the voice-cloning engine yet: Qwen3-TTS needs an "
                                "NVIDIA GPU with room for it beside the model, where ELI sets it up by itself "
                                f"(a download of a few GB, once). '{name.strip()}' is saved; until then ELI keeps "
                                "speaking in its own voice."
                            )
                        QMessageBox.information(self, "Voice created",
                                               f"Created and selected the voice '{name.strip()}'.{extra}")
                    else:
                        QMessageBox.warning(self, "Couldn't create voice",
                                            str(res.get("error") or "unknown error"))
                except Exception as e:
                    log.debug(f"[TTS] create-voice failed: {e}", exc_info=True)
                    QMessageBox.warning(self, "Create voice", f"Could not create the voice:\n{e}")

            def _browse_voice_file():
                path, _ = QFileDialog.getOpenFileName(
                    self, "Choose a voice recording", "",
                    "Audio/Video (*.wav *.mp3 *.mp4 *.m4a *.ogg *.flac *.aac *.webm);;All files (*)")
                if path:
                    _create_voice_from_path(path)

            class VoiceDropZone(QFrame):
                """Dashed drop target for a voice recording — drag a clip in, or
                click to browse. Single point of entry into add_clone()."""
                _IDLE = ("QFrame { background:#241a33; border:2px dashed #4a2a6a;"
                          " border-radius:6px; }"
                          "QLabel { background:transparent; color:#b78ad0; }")
                _HOVER = ("QFrame { background:#2e2140; border:2px dashed #b78ad0;"
                          " border-radius:6px; }"
                          "QLabel { background:transparent; color:#d8b8f0; }")

                def __init__(self, on_path, on_browse, parent=None):
                    super().__init__(parent)
                    self._on_path = on_path
                    self._on_browse = on_browse
                    self.setAcceptDrops(True)
                    self.setFixedHeight(56)
                    self.setStyleSheet(self._IDLE)
                    self.setCursor(Qt.CursorShape.PointingHandCursor)
                    lay = QVBoxLayout(self)
                    lay.setContentsMargins(10, 4, 10, 4)
                    lbl = QLabel("🎙  Drop an audio/video clip here, or click to browse…")
                    lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    lay.addWidget(lbl)
                    self.setToolTip(
                        "Build a custom ELI voice from a short, clean recording (~6–20s) of "
                        "the voice you want — .wav, .mp3, .mp4, .m4a, .ogg, .flac, .aac, .webm. "
                        "Qwen3-TTS reproduces it, on a GPU with room for it beside the "
                        "language model; elsewhere the default voice speaks.")

                def _first_local_clip(self, event) -> str:
                    if not event.mimeData().hasUrls():
                        return ""
                    for url in event.mimeData().urls():
                        p = url.toLocalFile()
                        if p and p.lower().endswith(_VOICE_CLIP_EXTS):
                            return p
                    return ""

                def dragEnterEvent(self, event):
                    if self._first_local_clip(event):
                        self.setStyleSheet(self._HOVER)
                        event.acceptProposedAction()
                    else:
                        event.ignore()

                def dragLeaveEvent(self, event):
                    self.setStyleSheet(self._IDLE)

                def dropEvent(self, event):
                    self.setStyleSheet(self._IDLE)
                    path = self._first_local_clip(event)
                    if path:
                        event.acceptProposedAction()
                        self._on_path(path)

                def mousePressEvent(self, event):
                    self._on_browse()

            _drop_zone = VoiceDropZone(_create_voice_from_path, _browse_voice_file)
            own_form.addRow(_drop_zone)

            def _record_voice_now():
                secs = 12
                try:
                    import sounddevice as _sd, soundfile as _sf
                except Exception:
                    QMessageBox.warning(self, "Recording unavailable",
                                        "Microphone capture needs the audio extras "
                                        "(sounddevice + soundfile).")
                    return
                import tempfile as _tf
                prog = QProgressDialog(
                    f"Recording {secs}s — speak naturally now (read a couple of sentences)…",
                    "Cancel", 0, secs, self)
                prog.setWindowTitle("Recording your voice")
                prog.setWindowModality(Qt.WindowModality.WindowModal)
                prog.setMinimumDuration(0)
                holder = {"data": None, "err": None}

                def _cap():
                    try:
                        holder["data"] = _sd.rec(int(secs * 22050), samplerate=22050,
                                                 channels=1, dtype="float32")
                        _sd.wait()
                    except Exception as e:
                        holder["err"] = str(e)

                th = threading.Thread(target=_cap, daemon=True); th.start()
                import time as _time
                t0 = _time.time()
                while th.is_alive():
                    el = int(_time.time() - t0)
                    prog.setValue(min(secs, el))
                    QApplication.processEvents()
                    if prog.wasCanceled():
                        try:
                            import sounddevice as _sd2; _sd2.stop()
                        except Exception:
                            log.debug("[TTS] record stop failed", exc_info=True)
                        break
                    _time.sleep(0.1)
                th.join(timeout=1.0)
                prog.setValue(secs)
                if prog.wasCanceled():
                    return
                if holder["err"] or holder["data"] is None:
                    QMessageBox.warning(self, "Recording failed",
                                        str(holder["err"] or "no audio captured"))
                    return
                try:
                    fd, wav_path = _tf.mkstemp(suffix=".wav"); os.close(fd)
                    _sf.write(wav_path, holder["data"], 22050)
                    _create_voice_from_path(wav_path)
                finally:
                    try:
                        os.unlink(wav_path)
                    except Exception:
                        log.debug("[TTS] temp record cleanup failed", exc_info=True)

            _rec_btn = QPushButton("🔴  Record a voice now (12s from your mic)")
            _rec_btn.setToolTip("Speak for ~12 seconds and ELI builds a voice from your recording.")
            _rec_btn.clicked.connect(_record_voice_now)
            own_form.addRow(self._button_row(_rec_btn))

        except Exception as _tts_err:
            tts_form.addRow(QLabel(f"The voices could not be read: {_tts_err}"))

    def _build_settings_audio_page(self) -> QWidget:
        page, vbox = self._settings_page(
            "Audio",
            "The voice ELI speaks with, the microphone it hears you through, and the words that wake it."
        )
        self._build_voice_card(vbox)

        mic_card = self._section_card(vbox, "Microphone")

        self.mic_device_combo = QComboBox()
        self.mic_device_combo.setToolTip(
            "Select the microphone ELI listens on.\n"
            "Bluetooth headsets appear as PulseAudio sources.\n"
            "Changes take effect the next time the mic is toggled."
        )
        self._populate_mic_device_combo()
        self.mic_device_combo.currentIndexChanged.connect(lambda _: self._on_mic_device_changed(_save=True))
        refresh_mic_btn = QPushButton("Look again")
        refresh_mic_btn.setToolTip("Re-scan for new microphones or Bluetooth devices.")
        refresh_mic_btn.clicked.connect(lambda: self._populate_mic_device_combo(restore=True))
        mic_card.addRow(self._field_label("Listens on"), self._button_row(self.mic_device_combo, refresh_mic_btn))

        self.dynamic_energy_checkbox = QCheckBox("Automatic sensitivity (follows the room's noise)")
        self.dynamic_energy_checkbox.setChecked(True)
        self.dynamic_energy_checkbox.setToolTip(
            "ON: the level speech must reach is measured from the room all the time — just above a\n"
            "fan, above the loudest stretch of a television or music — and comes back down when the\n"
            "room goes quiet.\nOFF (advanced): the number below, whatever the room does."
        )
        self.dynamic_energy_checkbox.stateChanged.connect(self._apply_stt_sensitivity)
        mic_card.addRow(self.dynamic_energy_checkbox)

        _thresh_row = QHBoxLayout()
        self.energy_threshold_input = QSpinBox()
        self.energy_threshold_input.setRange(1, 32767)
        self.energy_threshold_input.setValue(1200)
        self.energy_threshold_input.setSingleStep(50)
        self.energy_threshold_input.setEnabled(False)
        self.energy_threshold_input.setToolTip(
            "Advanced: the level (RMS of the 16-bit samples) speech must reach, used only with\n"
            "Automatic sensitivity off. Lower hears quieter speech and more of the room."
        )
        self.energy_threshold_input.valueChanged.connect(self._apply_stt_sensitivity)
        _thresh_row.addWidget(self.energy_threshold_input)
        _thresh_row.addStretch()
        mic_card.addRow(self._field_label("Speech level (manual)"), _thresh_row)

        self.mic_level_bar = QProgressBar()
        self.mic_level_bar.setRange(0, 1000)
        self.mic_level_bar.setTextVisible(False)
        self.mic_level_bar.setMaximumHeight(10)
        self.mic_level_label = QLabel("Microphone off")
        self.mic_level_label.setStyleSheet("color:#8aa4c8; font-size:11px;")
        mic_card.addRow(self._field_label("Level"), self.mic_level_bar)
        mic_card.addRow("", self.mic_level_label)
        try:
            self._mic_meter_timer = QTimer(self)
            self._mic_meter_timer.setInterval(250)
            self._mic_meter_timer.timeout.connect(self._refresh_mic_meter)
            self._mic_meter_timer.start()
        except Exception:
            log.debug("mic meter timer not started", exc_info=True)

        wake_card = self._section_card(vbox, "Waking ELI")

        self.allow_direct_chat_checkbox = QCheckBox(
            "Listen to everything, without a wake word"
        )
        self.allow_direct_chat_checkbox.setToolTip(
            "When enabled, ELI transcribes every phrase as a chat message without\n"
            "requiring 'computer' first. Useful for hands-free or quiet environments.\n"
            "Env: ELI_STT_ALLOW_DIRECT_CHAT"
        )
        self.allow_direct_chat_checkbox.stateChanged.connect(
            lambda _: self._apply_direct_chat_env()
        )
        wake_card.addRow(self.allow_direct_chat_checkbox)

        _wake_row = QHBoxLayout()
        self.wake_phrase_input = QLineEdit()
        self.wake_phrase_input.setToolTip(
            "What wakes ELI. Several phrases may be given, separated by commas.\n"
            "Applying one trains the wake detector on it in the background.")
        try:
            from eli.perception.wakeword import get_wake_phrases as _gwp
            self.wake_phrase_input.setText(", ".join(_gwp()))
        except Exception:
            log.debug("wake phrases unavailable", exc_info=True)
        _wake_row.addWidget(self.wake_phrase_input, 1)
        _wake_apply = QPushButton("Apply")
        _wake_apply.clicked.connect(self._apply_wake_phrase)
        _wake_row.addWidget(_wake_apply)
        wake_card.addRow(self._field_label("Wake phrase"), _wake_row)
        self.wake_status_label = QLabel("")
        self.wake_status_label.setWordWrap(True)
        self.wake_status_label.setStyleSheet("color:#8aa4c8; font-size:11px;")
        wake_card.addRow("", self.wake_status_label)
        self.echo_cancel_checkbox = QCheckBox("Take ELI's own sound and music out of the microphone (echo cancellation)")
        self.echo_cancel_checkbox.setToolTip(
            "PipeWire's echo canceller, run by ELI for itself: what the speakers play is taken out of\n"
            "what the microphone hears, so ELI hears you over its voice and its music. Nothing of the\n"
            "desktop's sound settings is changed. Applies the next time the microphone is turned on.\n"
            "Not available with PulseAudio alone (the status below says why).")
        self.echo_cancel_checkbox.stateChanged.connect(lambda _: self._apply_echo_cancel())
        try:
            from eli.perception.audio_stt import echo_cancel_state
            _aec_here = echo_cancel_state()
            if not _aec_here.get("possible"):
                self.echo_cancel_checkbox.setEnabled(False)
                self.echo_cancel_checkbox.setToolTip(f"Echo cancellation: {_aec_here.get('reason')}.")
        except Exception:
            log.debug("[AUDIO_AEC] state unavailable", exc_info=True)
        wake_card.addRow(self.echo_cancel_checkbox)
        self._refresh_wake_status()

        stt_card = self._section_card(vbox, "What the microphone measured", folded=True)

        self._stt_diag_label = QLabel("Loading…")
        self._stt_diag_label.setStyleSheet(
            "color:#dbeafe; padding:6px 10px; "
            "background:#14171f; border:1px solid #111b2b; border-radius:4px; "
            "font-family:'Courier New',monospace; font-size:11px;"
        )
        self._stt_diag_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._stt_diag_label.setWordWrap(True)
        stt_card.addRow(self._stt_diag_label)

        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("Read again")
        refresh_btn.clicked.connect(self._refresh_stt_diagnostics)
        btn_row.addWidget(refresh_btn)
        reset_btn = QPushButton("Forget my voice profile")
        reset_btn.setToolTip("Clear voice_profile.json so STT recalibrates from scratch.")
        reset_btn.clicked.connect(self._reset_voice_profile)
        btn_row.addWidget(reset_btn)
        btn_row.addStretch(1)
        stt_card.addRow(btn_row)

        tts_card = self._section_card(vbox, "What ELI speaks with, in detail", folded=True)

        self._tts_diag_label = QLabel("Loading…")
        self._tts_diag_label.setStyleSheet(
            "color:#dbeafe; padding:6px 10px; "
            "background:#14171f; border:1px solid #111b2b; border-radius:4px; "
            "font-family:'Courier New',monospace; font-size:11px;"
        )
        self._tts_diag_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._tts_diag_label.setWordWrap(True)
        tts_card.addRow(self._tts_diag_label)

        tts_btn_row = QHBoxLayout()
        tts_refresh = QPushButton("Read again")
        tts_refresh.clicked.connect(self._refresh_tts_diagnostics)
        tts_btn_row.addWidget(tts_refresh)
        tts_test = QPushButton("Speak a test sentence")
        tts_test.clicked.connect(self._test_tts_voice)
        tts_btn_row.addWidget(tts_test)
        tts_btn_row.addStretch(1)
        tts_card.addRow(tts_btn_row)

        vbox.addStretch(1)

        self._refresh_stt_diagnostics()
        self._refresh_tts_diagnostics()
        try:
            self._stt_diag_timer = QTimer(self)
            self._stt_diag_timer.setInterval(5000)
            self._stt_diag_timer.timeout.connect(self._refresh_stt_diagnostics)
            self._stt_diag_timer.start()
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        return page

    def _build_settings_server_page(self) -> QWidget:
        page, vbox = self._settings_page(
            "Web Server",
            "Open ELI in a browser on this computer, or on your phone/tablet over your "
            "own Wi-Fi. Inference stays on this machine — the browser is just a screen.",
        )
        self._srv_status = QLabel("● Stopped")
        self._srv_status.setStyleSheet("font-size:12px;font-weight:700;color:#ff5d73;")
        vbox.addWidget(self._srv_status)

        row = QHBoxLayout()
        self._srv_btn_local = QPushButton("▶  Start (this computer)")
        self._srv_btn_lan = QPushButton("📱  Start (phone / Wi-Fi)")
        self._srv_btn_stop = QPushButton("■  Stop")
        self._srv_btn_rotate = QPushButton("🔄  Rotate token")
        self._srv_btn_rotate.setToolTip(
            "Mint a fresh access token. Kicks off every currently-paired device — "
            "re-open the link on each phone to pair again.")
        for b, col in ((self._srv_btn_local, "#60a5fa"), (self._srv_btn_lan, "#60a5fa"),
                       (self._srv_btn_stop, "#173444"), (self._srv_btn_rotate, "#173444")):
            b.setFixedHeight(30)
            b.setStyleSheet(
                f"QPushButton{{background:{col};color:#fff;font-weight:600;border:none;"
                "border-radius:5px;padding:0 14px;font-size:11px;}"
                "QPushButton:hover{background:#60a5fa;}"
                "QPushButton:disabled{background:#111b2b;color:#5b6275;}")
            row.addWidget(b)
        row.addStretch()
        vbox.addLayout(row)
        self._srv_btn_local.clicked.connect(lambda: self._eli_server_start(False))
        self._srv_btn_lan.clicked.connect(lambda: self._eli_server_start(True))
        self._srv_btn_stop.clicked.connect(self._eli_server_stop)
        self._srv_btn_rotate.clicked.connect(self._eli_server_rotate_token)

        port_row = QHBoxLayout()
        _port_lbl = QLabel("Server port:")
        _port_lbl.setStyleSheet("color:#dbeafe;font-size:11px;")
        port_row.addWidget(_port_lbl)
        self._srv_port_spin = QSpinBox()
        self._srv_port_spin.setRange(1024, 65535)
        try:
            from eli.runtime.server_util import effective_api_port
            self._srv_port_spin.setValue(int(effective_api_port()))
        except Exception:
            self._srv_port_spin.setValue(8081)
        self._srv_port_spin.setToolTip(
            "Change if 8081 clashes with another app on your network. Saved; used on the next Start.")
        port_row.addWidget(self._srv_port_spin)
        _port_apply = QPushButton("Apply")
        _port_apply.setFixedHeight(28)
        _port_apply.clicked.connect(self._eli_server_apply_port)
        port_row.addWidget(_port_apply)
        port_row.addStretch()
        vbox.addLayout(port_row)

        self._srv_url = QLineEdit()
        self._srv_url.setReadOnly(True)
        self._srv_url.setPlaceholderText("The address to open will appear here when running…")
        self._srv_url.setStyleSheet(
            "QLineEdit{background:#05070d;color:#34f5c5;border:1px solid #111b2b;"
            "border-radius:5px;padding:7px;font-size:12px;}")
        vbox.addWidget(self._srv_url)

        qr_title = QLabel("On your phone: start for phone / Wi-Fi, then scan the code that appears here")
        qr_title.setStyleSheet("color:#22d3ee;font-size:12px;font-weight:700;margin-top:10px;")
        vbox.addWidget(qr_title)
        qr_row = QHBoxLayout()
        self._srv_qr_http = QLabel("")
        self._srv_qr_http.setAlignment(Qt.AlignCenter)
        self._srv_qr_http.setMinimumSize(200, 200)
        self._srv_qr_https = QLabel("")
        self._srv_qr_https.setAlignment(Qt.AlignCenter)
        self._srv_qr_https.setMinimumSize(200, 200)
        for lab in (self._srv_qr_http, self._srv_qr_https):
            lab.setStyleSheet(
                "QLabel{background:#eafcff;border:1px solid #111b2b;border-radius:8px;"
                "padding:8px;color:#5b6b86;font-size:11px;}")
            lab.hide()
            qr_row.addWidget(lab)
        qr_row.addStretch()
        vbox.addLayout(qr_row)

        self._srv_https_url = QLineEdit()
        self._srv_https_url.setReadOnly(True)
        self._srv_https_url.setPlaceholderText("HTTPS link for phone microphone (port 8443)…")
        self._srv_https_url.setStyleSheet(
            "QLineEdit{background:#05070d;color:#22d3ee;border:1px solid #111b2b;"
            "border-radius:5px;padding:7px;font-size:12px;}")
        vbox.addWidget(self._srv_https_url)

        https_note = QLabel(
            "Phone chat uses HTTP (port 8081). Phone microphone needs HTTPS (port 8443) — "
            "accept the one-time “connection not private” warning on the phone. "
            "Do not use https:// on port 8081 (that causes “Invalid HTTP request” errors).")
        https_note.setWordWrap(True)
        https_note.setStyleSheet("color:#8aa4c8;font-size:11px;")
        vbox.addWidget(https_note)

        hint = QLabel(
            "“Phone / Wi-Fi” mode is protected by a one-time access token baked into the "
            "link — open it once on the phone and it’s remembered. Keep this on your own "
            "network; don’t expose it to the public internet.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#8aa4c8;font-size:11px;")
        vbox.addWidget(hint)

        firewall = self._section_card(vbox, "The phone cannot connect?", folded=True)
        self._srv_fw_note = QLabel(
            "If your phone is on the same Wi-Fi but cannot open ELI, your computer's "
            "firewall is usually blocking port 8081. Ask a tech-savvy person to run "
            "the command below once — or copy it and paste into Terminal."
        )
        self._srv_fw_note.setWordWrap(True)
        self._srv_fw_note.setStyleSheet("color:#7b8394;font-size:11px;line-height:1.45;")
        firewall.addRow(self._srv_fw_note)
        self._srv_fw_cmd = QLineEdit()
        self._srv_fw_cmd.setReadOnly(True)
        self._srv_fw_cmd.setPlaceholderText("Firewall command appears here when phone/Wi-Fi mode is used…")
        self._srv_fw_cmd.setStyleSheet(
            "QLineEdit{background:#05070d;color:#ffd166;border:1px solid #111b2b;"
            "border-radius:5px;padding:7px;font-size:11px;font-family:monospace;}")
        firewall.addRow(self._srv_fw_cmd)
        fw_row = QHBoxLayout()
        self._srv_fw_copy = QPushButton("Copy command")
        self._srv_fw_term = QPushButton("Open in Terminal")
        for b in (self._srv_fw_copy, self._srv_fw_term):
            b.setFixedHeight(28)
            b.setStyleSheet(
                "QPushButton{background:#173444;color:#dbeafe;border:none;border-radius:5px;"
                "padding:0 12px;font-size:11px;font-weight:600;}"
                "QPushButton:hover{background:#173444;}")
            fw_row.addWidget(b)
        fw_row.addStretch()
        firewall.addRow(fw_row)
        self._srv_fw_copy.clicked.connect(self._eli_server_copy_firewall_cmd)
        self._srv_fw_term.clicked.connect(self._eli_server_open_firewall_terminal)
        self._eli_server_refresh_firewall_hint()

        vbox.addStretch()

        self._srv_timer = QTimer(self)
        self._srv_timer.setInterval(1500)
        self._srv_timer.timeout.connect(self._eli_server_poll)
        self._srv_timer.start()
        self._eli_server_update_ui("stopped")
        return page

    def _build_settings_app_page(self) -> QWidget:
        page, vbox = self._settings_page(
            "Application",
            "What ELI keeps, what it filters, and how it looks."
        )
        form = self._section_card(vbox, "Keeping")

        self.auto_save_checkbox = QCheckBox("Auto-save conversations")
        self.auto_save_checkbox.setChecked(True)
        self._autosave_enabled = True
        self.auto_save_checkbox.toggled.connect(lambda on: setattr(self, "_autosave_enabled", bool(on)))
        self.auto_save_checkbox.setStyleSheet("color:#dbeafe;")
        form.addRow(self.auto_save_checkbox)

        self.log_to_file_checkbox = QCheckBox("Write session log to file")
        from eli.core.runtime_settings import DEFAULTS as _settings_defaults
        self.log_to_file_checkbox.setChecked(bool(_settings_defaults.get("log_to_file")))
        self.log_to_file_checkbox.setStyleSheet("color:#dbeafe;")
        form.addRow(self.log_to_file_checkbox)

        form_web = self._section_card(vbox, "Web search")

        self.web_safe_search_checkbox = QCheckBox("Filter adult content from web results")
        self.web_safe_search_checkbox.setChecked(True)
        self.web_safe_search_checkbox.setStyleSheet("color:#dbeafe;")
        self.web_safe_search_checkbox.setToolTip(
            "Asks every search provider for strict filtering (DuckDuckGo kp=1,\n"
            "SearXNG safesearch=2, Bing adlt=strict) and screens the results\n"
            "again by host before ELI sees them, in case a provider ignores it.\n"
            "Screening is by site, not by keyword, so medical, anatomical and\n"
            "biological results are never suppressed.\n"
            "Applies to searches ELI reads out AND to search pages it opens\n"
            "in your browser. Setting: web_safe_search"
        )
        self.web_safe_search_checkbox.stateChanged.connect(
            lambda _: self._apply_web_safe_search()
        )
        form_web.addRow(self.web_safe_search_checkbox)

        form2 = self._section_card(vbox, "Look")
        theme_btn = QPushButton("Dark or light")
        theme_btn.clicked.connect(self.toggle_theme)
        form2.addRow(self._button_row(theme_btn))

        vbox.addStretch()
        return page

    def _apply_web_safe_search(self):
        """Persist the toggle the moment it changes: search reads it per call, so it applies to the
        next search."""
        try:
            from eli.core import config as _cfg
            _cfg.set("web_safe_search", bool(self.web_safe_search_checkbox.isChecked()))
        except Exception:
            log.debug("[GUI] web_safe_search write failed", exc_info=True)

    def _build_settings_agents_page(self) -> QWidget:
        page, vbox = self._settings_page("Agents", "The specialists ELI hands parts of its work to.")
        vbox.addWidget(row("Your agents and ELI's own", "Switch each on or off, and change its time limit, its character and what it is for.",
                           button("Manage agents", lambda: self.open_advanced_settings("agents"), "send")))
        vbox.addWidget(row("Make a new one", "Say what it is for, when it should step in and how to tell it did well. It works at once and "
                                             "after every start.", button("Make an agent", self.open_agent_wizard)))
        vbox.addStretch()
        return page

    def _build_settings_gaze_page(self) -> QWidget:
        page, vbox = self._settings_page("Gaze", "ELI can follow where on the screen you look, through the webcam. "
                                                 "The pictures stay on this computer.")
        form = self._section_card(vbox, "Following your eyes")
        self._gaze_status_label = QLabel("● stopped")
        form.addRow(self._field_label("Now"), self._button_row(
            self._gaze_status_label, button("Start", self._gaze_start_clicked, "send"), button("Stop", self._gaze_stop_clicked),
            button("Look again", self._refresh_gaze_status)))
        self.gaze_camera_input = field("auto", 8)
        self.gaze_camera_input.setMaximumWidth(self.gaze_camera_input.minimumWidth() * 2)
        self.gaze_camera_input.setToolTip("The camera's number (0, 1, 2 …), or auto for the first one that works.")
        form.addRow(self._field_label("Camera"), self.gaze_camera_input)
        self.gaze_enabled_checkbox = QCheckBox("Start with ELI")
        self.gaze_enabled_checkbox.toggled.connect(self._on_gaze_toggle)
        form.addRow(self.gaze_enabled_checkbox)
        form = self._section_card(vbox, "Calibration")
        self._gaze_cal_label = QLabel("Calibration: unknown")
        self._gaze_cal_label.setWordWrap(True)
        form.addRow(self._gaze_cal_label)
        form.addRow(self._button_row(button("How to calibrate", self._gaze_calibrate_info)))
        vbox.addStretch()
        QTimer.singleShot(200, self._refresh_gaze_status)
        return page

    def _build_settings_advanced_page(self) -> QWidget:
        page, vbox = self._settings_page("Advanced", "What ELI may gather, what it can add to itself, and starting afresh.")
        for made in (
                row("How much ELI looks up", "How many memories, facts and passages it weighs for one answer.",
                    button("Tune", lambda: self.open_advanced_settings("cognition"))),
                row("Plugins", "Install, switch on or off, or remove them. Each is verified, scanned and asked about first.",
                    button("Open Extensions", lambda: self.open_extensions_page("installed"))),
                row("ELI improving itself", "Run an improvement round, and build its search index, abilities list and character again.",
                    button("Open", lambda: self.open_advanced_settings("upgrade"))),
                row("Forget everything", "Clears all memory, conversations and your profile, after a backup. ELI starts blank and asks your name.",
                    button("Clear memory", self.clear_memory_dialog, "stop"))):
            vbox.addWidget(made)
        vbox.addStretch()
        return page

    def resolve_selected_model_path(self) -> str:
        return self.models_page.model_path()

    def detect_optimal_settings(self):
        """The boxes set to what this computer runs the chosen model best with."""
        if not self.resolve_selected_model_path():
            self.status_signal.emit("Choose a model first: Settings, Models")
        elif self._apply_hardware_recommendation_for_model(self.resolve_selected_model_path()).get("ok"):
            self.save_settings(silent=True)

    def _set_batch_box(self, value: int) -> None:
        """Show a batch in the box that is not one the user typed (the tuner's, a recommendation's)."""
        self._batch_by_code = True
        try:
            self.batch_size_input.setValue(int(value))
        finally:
            self._batch_by_code = False

    def _note_batch_typed(self, _value: int = 0) -> None:
        if not getattr(self, "_batch_by_code", False):
            self._batch_typed = True

    def _set_gpu_layers_box(self, value: int) -> None:
        """Show a count in the GPU-layer box that is not one the user typed."""
        self._gpu_layers_by_code = True
        try:
            self.n_gpu_layers_input.setValue(int(value))
        finally:
            self._gpu_layers_by_code = False

    def _note_gpu_layers_typed(self, _value: int = 0) -> None:
        if getattr(self, "_gpu_layers_by_code", False):
            return
        try:
            from eli.core.runtime_settings import model_identity_key
            self._gpu_layers_typed_for = model_identity_key(self.resolve_selected_model_path())
        except Exception:
            log.debug("[SETTINGS] the model a typed GPU-layer count is for is unknown", exc_info=True)
            self._gpu_layers_typed_for = ""

    def _typed_gpu_layers(self, model_path: str) -> Optional[int]:
        """The count the user typed in the box this session for this model, else None."""
        typed_for = getattr(self, "_gpu_layers_typed_for", None)
        if typed_for is None:
            return None
        from eli.core.runtime_settings import model_identity_key
        if typed_for and typed_for != model_identity_key(model_path):
            return None
        return int(self.n_gpu_layers_input.value())

    def _users_gpu_layers(self, model_path: str, ctx: Optional[int] = None) -> Optional[int]:
        """The GPU-layer ceiling the user set for this model: typed this session, else saved as typed
        for it at this context (runtime_settings.pinned_gpu_layers_for_model). None: no ceiling, the
        load plan puts on the GPUs what they hold."""
        typed = self._typed_gpu_layers(model_path)
        if typed is not None:
            return typed
        try:
            from eli.core.runtime_settings import load_settings, pinned_gpu_layers_for_model
            pin = pinned_gpu_layers_for_model(model_path, load_settings() or {}, current_ctx=ctx)
        except Exception:
            log.debug("[SETTINGS] saved GPU-layer pin unreadable", exc_info=True)
            return None
        return None if pin is None or int(pin) < 0 else int(pin)

    def _apply_hardware_recommendation_for_model(self, model_path: str) -> Dict[str, Any]:
        result: Dict[str, Any] = {"ok": False, "model_path": model_path}
        dock = self._ensure_hardware_tuning_dock()
        if dock is not None:
            dock.show()
            dock.raise_()
            dock.set_status("Running hardware tuning…")
            dock.set_summary(f"Model: {Path(model_path).name}")
            dock.log_view.clear()
            self._toggle_hardware_tuning_dock(True)
        self._hardware_tuning_log(f"Starting tuning for {model_path}")
        try:
            from eli.core.hardware_profile import detect_hardware as _hp_detect
            from eli.core.hardware_profile import recommend as _hp_recommend
            _gpu_support = None
            try:
                from llama_cpp import llama_cpp as _llama_native
                _supports_fn = getattr(_llama_native, "llama_supports_gpu_offload", None)
                _gpu_support = bool(_supports_fn()) if callable(_supports_fn) else None
                self._hardware_tuning_log(f"llama.cpp GPU offload support: {_gpu_support}")
                try:
                    import llama_cpp as _llama_pkg

                    _rt_path = str(getattr(_llama_pkg, "__file__", "") or "").replace("\\", "/")
                    _rt_src = "GPU pack" if "runtime/gpu" in _rt_path else "bundled runtime"
                    _rt_ver = getattr(_llama_pkg, "__version__", "unknown")
                    self._hardware_tuning_log(
                        f"llama.cpp runtime: {_rt_ver} ({_rt_src})"
                    )
                    if _gpu_support is False:
                        self._hardware_tuning_log(
                            "No GPU backend is active - this runtime will use CPU only."
                        )
                except Exception:
                    log.debug("runtime provenance probe failed", exc_info=True)
            except Exception as _gpu_probe_err:
                self._hardware_tuning_log(f"llama.cpp GPU offload probe failed: {_gpu_probe_err}")

            model_file = resolve_model_path(model_path)
            if not model_file.exists():
                raise FileNotFoundError(f"Model not found: {model_file}")
            size_bytes = int(model_file.stat().st_size)
            hw = _run_pumping(_hp_detect, QApplication.instance())
            import os as _os_ctx
            _forced_ctx = (_os_ctx.environ.get("ELI_FORCE_CTX") or "").strip()
            try:
                _spin_ctx = int(self.n_ctx_input.value())
            except Exception:
                _spin_ctx = 0
            try:
                from eli.core.runtime_settings import load_settings as _rs_saved_ctx
                _saved = _rs_saved_ctx() or {}
            except Exception:
                _saved = {}
            _ctx_is_theirs = (
                _spin_ctx != int(_saved.get("n_ctx") or 0)
                or Path(str(_saved.get("n_ctx_model") or "")).name == Path(str(model_path)).name)
            if _forced_ctx.isdigit() and int(_forced_ctx) > 0:
                _user_pinned_ctx = int(_forced_ctx)
            elif _spin_ctx > 0 and _ctx_is_theirs:
                _user_pinned_ctx = _spin_ctx
            else:
                _user_pinned_ctx = None
            _user_pinned_layers = int(self._users_gpu_layers(model_path) or 0)
            try:
                _user_pinned_batch = int(self.batch_size_input.value())
            except Exception:
                _user_pinned_batch = 0
            from eli.core.mem_units import bytes_to_gib
            rec = _run_pumping(_hp_recommend, QApplication.instance(), hw, [{
                "name": model_file.name,
                "path": str(model_file),
                "size_bytes": size_bytes,
                "size_gb": bytes_to_gib(size_bytes),
            }], user_ctx=_user_pinned_ctx)

            if _gpu_support is False:
                _fit_layers = int(rec.n_gpu_layers or 0)
                rec.batch_size = min(int(getattr(rec, "batch_size", 128) or 128), 128)
                if _fit_layers > 0 and getattr(hw, "gpu_integrated", False):
                    self._hardware_tuning_log(
                        f"GPU backend inactive — {_fit_layers} layers fit integrated "
                        f"graphics ({hw.gpu_name}); load uses CPU until a GPU backend "
                        f"is active."
                    )
                elif _fit_layers > 0:
                    self._hardware_tuning_log(
                        f"GPU backend inactive — {_fit_layers} layers fit VRAM; "
                        f"load uses CPU until a GPU backend is active."
                    )
                else:
                    self._hardware_tuning_log(
                        "GPU offload unavailable at runtime -> CPU-safe tuning "
                        "(gpu_layers=0, batch<=128)."
                    )

            _ck = self._shown_cache_type(getattr(rec, "cache_type_k", ""))
            _cv = self._shown_cache_type(getattr(rec, "cache_type_v", ""))
            self.cache_type_k_combo.setCurrentIndex(max(0, self.cache_type_k_combo.findData(_ck)))
            self.cache_type_v_combo.setCurrentIndex(max(0, self.cache_type_v_combo.findData(_cv)))

            for line in list(getattr(rec, "reasoning", []) or []):
                self._hardware_tuning_log(str(line))

            from eli.core.hardware_profile import describe_gpu_layers as _describe_gpu_rec
            summary = (
                f"HW Profile (recommended): ctx={int(rec.n_ctx)} "
                f"gpu_layers={_describe_gpu_rec(rec.n_gpu_layers)} "
                f"threads={int(rec.n_threads)} batch={int(rec.batch_size)} "
                f"kv={_ck or 'fp16'}"
            )
            try:
                from eli.cognition import gguf_inference as _ggi_live
                _live = _ggi_live.get_runtime_snapshot() or {}
                _eff = (_live.get("effective") or _live) if isinstance(_live, dict) else {}
                _lc, _lg = _eff.get("n_ctx"), _eff.get("n_gpu_layers")
                _loaded_plan = str(((_live.get("load_plan") or {}) if isinstance(_live, dict) else {}).get("text") or "")
                if not _live.get("loaded"):
                    pass
                elif _loaded_plan:
                    summary += f"  |  loaded: {_loaded_plan}"
                elif _lc and _lg is not None:
                    summary += (f"  |  loaded: ctx={int(_lc)} gpu_layers={_describe_gpu_rec(_lg)}"
                                f" batch={int(_eff.get('n_batch') or 0)}")
            except Exception:
                log.debug("[GUI] live runtime snapshot unavailable for the tuning panel",
                          exc_info=True)
            if dock is not None:
                dock.set_status("Tuning complete")
                dock.set_summary(summary)
            self.status_signal.emit(summary)

            _canonical_ctx = int(_user_pinned_ctx) if _user_pinned_ctx else int(rec.n_ctx)
            try:
                from eli.core.runtime_settings import model_identity_key as _mk
                _this_model = _mk(model_path)
            except Exception:
                _this_model = _os_ctx.path.basename(str(model_path)) if model_path else ""
            if (_user_pinned_layers and self._typed_gpu_layers(model_path) is None
                    and self._users_gpu_layers(model_path, _canonical_ctx) is None):
                self._hardware_tuning_log(
                    f"gpu_layers={_user_pinned_layers} was set at another context, not ctx={_canonical_ctx}: "
                    f"the load plan puts on the GPUs as many layers as fit. Type it again to keep it.")
                _user_pinned_layers = 0
            _canonical_layers = int(_user_pinned_layers) if _user_pinned_layers else int(rec.n_gpu_layers)
            _min_batch = int(_os_ctx.environ.get("ELI_MIN_BATCH", "128") or "128")
            _apply_batch = max(int(rec.batch_size), _min_batch)
            _canonical_batch = (max(int(_user_pinned_batch), _min_batch)
                                if _user_pinned_batch else _apply_batch)
            try:
                self.n_ctx_input.setValue(int(_user_pinned_ctx or 0))
                self._set_gpu_layers_box(_canonical_layers)
                self._set_batch_box(_canonical_batch)
            except Exception as _spin_err:
                self._hardware_tuning_log(f"Warning: spinbox apply failed: {_spin_err}")

            try:
                from eli.core.runtime_settings import load_settings as _rs_load, save_settings as _rs_save
                _s = dict(_rs_load() or {})
                _s["n_ctx"] = int(_user_pinned_ctx or 0)
                _s["n_gpu_layers"] = _canonical_layers
                _s["n_gpu_layers_source"] = "user" if _user_pinned_layers else "tuner"
                _s["n_gpu_layers_model"] = _this_model
                _s["n_gpu_layers_ctx"] = _canonical_ctx
                _s["batch_size"] = _canonical_batch
                _s["hw_profile_n_ctx"] = int(rec.n_ctx)
                _s["hw_profile_n_gpu_layers"] = int(rec.n_gpu_layers)
                _s["hw_profile_batch_size"] = int(rec.batch_size)
                _s["cache_type_k"] = _ck
                _s["cache_type_v"] = _cv
                _rs_save(_s)
                _applied_desc = (f"threads={int(_s.get('n_threads') or 0) or 'auto'}"
                                 + (f" ({int(rec.n_threads)})" if not int(_s.get('n_threads') or 0)
                                    and int(rec.n_threads) > 0 else ""))
                _not_applied = []
                if int(rec.n_ctx) != int(_canonical_ctx):
                    _not_applied.append(f"n_ctx (yours: {_canonical_ctx}, tuner: {int(rec.n_ctx)})")
                if int(rec.n_gpu_layers) != int(_canonical_layers):
                    _not_applied.append(
                        f"n_gpu_layers (yours: {_describe_gpu_rec(_canonical_layers)}, "
                        f"tuner: {_describe_gpu_rec(rec.n_gpu_layers)})")
                if int(_apply_batch) != int(_canonical_batch):
                    _not_applied.append(
                        f"batch_size (yours: {_canonical_batch}, tuner: {int(_apply_batch)})")
                if _not_applied:
                    self._hardware_tuning_log(
                        f"Applied as canonical: {_applied_desc}. NOT applied: "
                        + "; ".join(_not_applied)
                        + ". Your values are kept; the tuner's are stored as hw_profile_* "
                          "fallbacks, used only if your settings fail to load."
                    )
                else:
                    self._hardware_tuning_log(
                        f"Applied as canonical: n_ctx={_canonical_ctx} "
                        f"gpu_layers={_canonical_layers} batch={_canonical_batch} "
                        f"{_applied_desc} (calculated for this model)."
                    )
            except Exception as _save_err:
                self._hardware_tuning_log(f"Warning: hw_profile save failed: {_save_err}")

            try:
                from eli.core.hardware_profile import apply_recommendation as _hp_apply
                _hp_apply(rec)
            except Exception:
                log.debug("[SETTINGS] runtime_hardware_profile.json sync failed", exc_info=True)

            result.update({"ok": True, "recommendation": rec.to_dict() if hasattr(rec, "to_dict") else {}})
            return result
        except Exception as e:
            msg = f"Hardware tuning failed: {e}"
            self._hardware_tuning_log(msg)
            if dock is not None:
                dock.set_status("Tuning failed")
                dock.set_summary(msg)
            log.debug(f"[SETTINGS] {msg}")
            result["error"] = str(e)
            return result

    def _run_startup_model_picker(self) -> bool:
        """The start-up window: which model, and how it fits this computer. True when one was chosen."""
        from eli.core.model_folders import chat_models
        from eli.core.runtime_settings import load_settings as saved
        from eli.gui.panels.startup import StartupWindow
        window = StartupWindow({**(saved() or {}), **self.models_page.state()},
                               _run_pumping(chat_models, QApplication.instance()), parent=self)
        if window.exec() != QDialog.DialogCode.Accepted:
            return False
        self.models_page.show_state({**(saved() or {}), **window.choice.state()})
        path = window.choice.model_path()
        if not window.choice.uses_ollama():
            if window.fit.batch.value() != window.fit.initial_batch:
                self.batch_size_input.setValue(window.fit.batch.value())
            else:
                self._set_batch_box(window.fit.batch.value())
            if not self._apply_hardware_recommendation_for_model(path).get("ok"):
                if not _eli_shutting_down():
                    QMessageBox.warning(self, "This model could not be fitted",
                                        "No settings could be worked out for this model on this computer, so it was not loaded. "
                                        "The Hardware Tuning panel says why.")
                return False

        self._first_run_complete = True
        self.save_settings(silent=True)
        if window.load_now.isChecked():
            self.load_model()
        return True

    def prompt_load_model(self):
        self._run_startup_model_picker()

    def load_model(self):
        provider = self.current_provider()
        if provider == "ollama":
            self.save_settings(silent=True)
        else:
            selected_path = self.resolve_selected_model_path()
            if selected_path:
                tune_result = self._apply_hardware_recommendation_for_model(selected_path)
                if _eli_shutting_down():
                    return
                if not bool(tune_result.get("ok")):
                    self.status_signal.emit("🔴 Hardware tuning failed; model load cancelled")
                    return

        n_ctx = self.n_ctx_input.value()
        n_threads = self.n_threads_input.value()
        n_gpu_layers = self._typed_gpu_layers(self.resolve_selected_model_path()) if provider != "ollama" else None
        batch_size = self.batch_size_input.value()
        cache_type_k = self.cache_type_k_combo.currentData()
        cache_type_v = self.cache_type_v_combo.currentData()
        use_mmap = True
        use_mlock = False
        try:
            from eli.core.runtime_settings import load_settings as _rs_load
            _s = _rs_load() or {}
            use_mmap = bool(_s.get("use_mmap", True))
            use_mlock = bool(_s.get("use_mlock", False))
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        self.status_signal.emit("🔄 Loading model...")
        self._model_loading = True

        def load_worker():
            self._model_loading = True
            try:
                if provider == 'ollama':
                    success = self.model_manager.load_from_ollama()
                    model_name_display = str(self.model_manager.model_path)
                else:
                    model_path = self.resolve_selected_model_path()
                    success = self.model_manager.load_model(
                        model_path=model_path,
                        n_ctx=n_ctx,
                        n_threads=n_threads,
                        n_gpu_layers=n_gpu_layers,
                        n_batch=batch_size,
                        cache_type_k=cache_type_k,
                        cache_type_v=cache_type_v,
                        use_mmap=use_mmap,
                        use_mlock=use_mlock,
                    )
                    model_name_display = Path(getattr(self.model_manager, 'model_path', model_path or 'model')).name

                if success:
                    self.active_backend = self.model_manager
                    self.memory_system.log_event('model_load', f"Loaded {model_name_display} via {provider}")
                    self.status_signal.emit(self.model_manager.status_line())
                    _ce = getattr(self, "_cognitive_engine", None)
                    if _ce is not None:
                        try:
                            _ce._gguf_available = True
                            _ce._gguf_load_error = None
                            _ce._model_path = str(self.model_manager.model_path)
                            _ce._ctx = int(getattr(self.model_manager, "n_ctx", 0) or 0)
                            _ce._gpu_layers = int(getattr(self.model_manager, "n_gpu_layers", 0) or 0)
                        except Exception:
                            log.debug("suppressed exception", exc_info=True)
                    try:
                        if provider != "ollama":
                            _requested_gpu = int(getattr(self.model_manager, "requested_n_gpu_layers", 0) or 0)
                            _effective_gpu = int(getattr(self.model_manager, "n_gpu_layers", 0) or 0)
                            _gpu_supported = getattr(self.model_manager, "gpu_offload_supported", None)
                            if _requested_gpu > 0 and (_gpu_supported is False or _effective_gpu <= 0):
                                from eli.core.card_check import why_on_the_processor
                                self.status_signal.emit(why_on_the_processor())
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)
                    self.status_signal.emit("Send enabled")
                else:
                    err = self.model_manager.load_error or 'Unknown error'
                    self.status_signal.emit(f"🔴 Model load failed: {err}")
                    self.status_signal.emit("🔴 Model: Not loaded")
                    self.status_signal.emit("Send enabled")
                    print(f"Model Load Error: {err}")
            finally:
                self._model_loading = False
                self.status_signal.emit("Ready")
                self.status_signal.emit("Take next message")

        threading.Thread(target=load_worker, daemon=True).start()

    def unload_model(self):
        self.get_active_backend().unload()
        self.status_signal.emit("🔴 Model: Not loaded")
        self.status_signal.emit("Send enabled")

    def load_settings(self):
        """Load settings via runtime_settings (single canonical source)."""
        self._first_run_complete = False
        try:
            from eli.core.runtime_settings import load_settings as _rs_load, settings_kept_aside
            s = _rs_load() or {}
            if settings_kept_aside():
                told = f"Your settings file could not be read, so ELI started with its own settings. Yours is kept at {settings_kept_aside()}."
                self.models_page.say(told)
                self.status_signal.emit(told)
        except Exception as e:
            print(f"⚠️ Failed to load runtime settings: {e}")
            s = {}

        try:
            self.n_ctx_input.setValue(int(s.get("n_ctx") or 0))
            self.n_threads_input.setValue(int(s.get("n_threads") or 0))
            self._set_gpu_layers_box(max(0, int(s.get("n_gpu_layers") or 0)))
            from eli.core.mode_budgets import users_reply_ceiling
            self.max_tokens_input.setValue(users_reply_ceiling(s))
            self.temperature_input.setValue(float(s.get("temperature", 0.7)))
            _batch = s.get("batch_size") or s.get("n_batch")
            if _batch:
                self._set_batch_box(int(_batch))
            self._batch_typed = str(s.get("batch_size_source") or "").strip().lower() == "user"
            try:
                _k = self._shown_cache_type(s.get("cache_type_k", ""))
                _v = self._shown_cache_type(s.get("cache_type_v", ""))
                _kidx = self.cache_type_k_combo.findData(_k)
                if _kidx >= 0:
                    self.cache_type_k_combo.setCurrentIndex(_kidx)
                _vidx = self.cache_type_v_combo.findData(_v)
                if _vidx >= 0:
                    self.cache_type_v_combo.setCurrentIndex(_vidx)
            except Exception:
                log.debug("suppressed exception", exc_info=True)
        except Exception as e:
            print(f"⚠️ Failed to apply numeric settings to widgets: {e}")

        self.models_page.show_state(s)

        try:
            _mic = s.get("mic_device")
            if _mic:
                self._saved_mic_device = tuple(_mic) if isinstance(_mic, list) else _mic
                self._on_mic_device_changed(_save=False)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            _auto = bool(s.get("stt_sensitivity_auto", True))
            _threshold = int(s.get("stt_energy_threshold", 1200))
            self.dynamic_energy_checkbox.blockSignals(True)
            self.dynamic_energy_checkbox.setChecked(_auto)
            self.dynamic_energy_checkbox.blockSignals(False)
            self.energy_threshold_input.blockSignals(True)
            self.energy_threshold_input.setValue(_threshold)
            self.energy_threshold_input.setEnabled(not _auto)
            self.energy_threshold_input.blockSignals(False)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            self.echo_cancel_checkbox.blockSignals(True)
            self.echo_cancel_checkbox.setChecked(bool(s.get("stt_echo_cancel", False)))
            self.echo_cancel_checkbox.blockSignals(False)
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            _direct = bool(s.get("allow_direct_chat_without_wake", False))
            self.allow_direct_chat_checkbox.blockSignals(True)
            self.allow_direct_chat_checkbox.setChecked(_direct)
            self.allow_direct_chat_checkbox.blockSignals(False)
            import os as _os_s
            _os_s.environ["ELI_STT_ALLOW_DIRECT_CHAT"] = "1" if _direct else "0"
            if hasattr(self, "wake_word_btn"):
                self.wake_word_btn.blockSignals(True)
                self.wake_word_btn.setChecked(not _direct)
                self.wake_word_btn.setText("Wake: ON" if not _direct else "Wake: OFF")
                self.wake_word_btn.blockSignals(False)
            if bool(s.get("mic_enabled")) and not self.stt_btn.isChecked():
                QTimer.singleShot(0, lambda: self.stt_btn.setChecked(True))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            _gaze_on = bool(s.get("gaze_engine_enabled", False))
            _gaze_cam = str(s.get("gaze_camera", "auto") or "auto")
            if hasattr(self, "gaze_enabled_checkbox"):
                self.gaze_enabled_checkbox.blockSignals(True)
                self.gaze_enabled_checkbox.setChecked(_gaze_on)
                self.gaze_enabled_checkbox.blockSignals(False)
            if hasattr(self, "gaze_camera_input"):
                self.gaze_camera_input.blockSignals(True)
                self.gaze_camera_input.setText(_gaze_cam)
                self.gaze_camera_input.blockSignals(False)
            if _gaze_on:
                try:
                    from eli.perception.gaze_engine import start_gaze_engine
                    start_gaze_engine(camera=_gaze_cam if _gaze_cam == "auto" else int(_gaze_cam) if _gaze_cam.isdigit() else "auto")
                except Exception as _ge:
                    log.debug(f"[GUI] Gaze engine auto-start failed: {_ge}")
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        try:
            self.auto_save_checkbox.setChecked(bool(s.get("auto_save", True)))
            from eli.core.runtime_settings import DEFAULTS as _settings_defaults
            self.log_to_file_checkbox.setChecked(bool(s.get("log_to_file", _settings_defaults.get("log_to_file"))))
            if hasattr(self, "web_safe_search_checkbox"):
                self.web_safe_search_checkbox.setChecked(bool(s.get("web_safe_search", True)))
            self.auto_load_checkbox.setChecked(bool(s.get("auto_load", True)))
            self._show_startup_model_picker = bool(s.get("show_startup_model_picker", True))
            if hasattr(self, "startup_model_picker_checkbox"):
                self.startup_model_picker_checkbox.setChecked(self._show_startup_model_picker)
            self._first_run_complete = bool(s.get("first_run_complete", False))
            self.current_theme = s.get("theme", self.current_theme)
            self._user_text_color = s.get(
                "user_text_color", getattr(self, "_user_text_color", "#34f5c5"))
        except Exception as e:
            print(f"⚠️ Failed to apply GUI flags: {e}")

        try:
            from eli.kernel.state import get_user_name as _gun
            self.user_name_input.setText(_gun() or "")
            if hasattr(self, "communication_style_combo"):
                _cs = str(s.get("communication_style", "") or "")
                try:
                    from eli.kernel.state import get_communication_style as _gcs
                    _cs = _gcs() or _cs
                except Exception:
                    log.debug("suppressed exception", exc_info=True)
                self.communication_style_combo.setCurrentText(_cs)
            self.image_profile_notes_input.setPlainText(str(s.get("image_profile_notes", "") or ""))
            self.image_style_profile_combo.setCurrentText(str(s.get("image_style_profile", "auto") or "auto"))
            self.image_palette_profile_combo.setCurrentText(str(s.get("image_palette_profile", "auto") or "auto"))
            self.image_backend_default_combo.setCurrentText(str(s.get("image_backend", "auto") or "auto"))
            self.image_model_path_input.setText(str(s.get("image_model_path", "") or ""))
            self.image_device_default_combo.setCurrentText(str(s.get("image_device", "auto") or "auto"))
            self.image_quality_default_combo.setCurrentText(str(s.get("image_quality_preset", "ultra") or "ultra"))
            self.image_steps_default_input.setValue(int(s.get("image_steps", 36) or 36))
            self.image_guidance_default_input.setValue(float(s.get("image_guidance", 7.2) or 7.2))
            self.image_negative_default_input.setPlainText(str(s.get("image_negative_prompt", "") or ""))
            self.image_auto_personalize_checkbox.setChecked(bool(s.get("image_auto_personalize", True)))
            self.image_auto_open_checkbox.setChecked(bool(s.get("image_auto_open", True)))
            self.image_use_chat_context_checkbox.setChecked(bool(s.get("image_use_chat_context", True)))
            self.image_use_proactive_context_checkbox.setChecked(bool(s.get("image_use_proactive_context", True)))
            self.image_default_project_input.setText(str(s.get("image_default_project_path", "") or ""))
            self.image_default_count_input.setValue(int(s.get("image_default_count", 1) or 1))
            self.image_default_width_input.setValue(int(s.get("image_default_width", 1400) or 1400))
            self.image_default_height_input.setValue(int(s.get("image_default_height", 900) or 900))
        except Exception as e:
            print(f"⚠️ Failed to apply identity/image settings: {e}")

        self.apply_theme()
        if hasattr(self, "_sc_load_settings"):
            try:
                self._sc_load_settings()
            except Exception:
                log.debug("screen settings load failed", exc_info=True)

    def save_settings(self, silent: bool = False):
        """Save settings via runtime_settings — single canonical merge-write."""
        from eli.core.mode_budgets import reply_setting
        models = self.models_page.state()
        provider, model_path, ollama_model = models["provider"], models["model_path"], models["ollama_model"]
        existing = {}
        try:
            from eli.core.runtime_settings import load_settings as _rs_load
            existing = _rs_load() or {}
        except Exception:
            existing = {}

        updates = {
            **models,
            "n_ctx": int(self.n_ctx_input.value()),
            "n_ctx_model": ("" if int(self.n_ctx_input.value()) <= 0
                            else str(existing.get("n_ctx_model") or "")   # a file's context, not typed for this model
                            if provider == "ollama" and int(self.n_ctx_input.value()) == int(existing.get("n_ctx") or 0)
                            else ollama_model if provider == "ollama" else Path(model_path).name),
            "n_threads": int(self.n_threads_input.value()),
            "n_gpu_layers": int(self.n_gpu_layers_input.value()),
            "n_gpu_layers_source": (
                "user" if self._typed_gpu_layers(model_path) is not None
                else "tuner" if int(self.n_gpu_layers_input.value()) != int(existing.get("n_gpu_layers") or 0)
                else str(existing.get("n_gpu_layers_source") or "")),
            "batch_size": int(self.batch_size_input.value()),
            "batch_size_source": (
                "user" if getattr(self, "_batch_typed", False)
                else "tuner" if int(self.batch_size_input.value()) != int(existing.get("batch_size") or 0)
                else str(existing.get("batch_size_source") or "")),
            **reply_setting(self.max_tokens_input.value(), existing),
            "temperature": float(self.temperature_input.value()),
            "cache_type_k": self.cache_type_k_combo.currentData(),
            "cache_type_v": self.cache_type_v_combo.currentData(),
            "auto_save": bool(self.auto_save_checkbox.isChecked()),
            "log_to_file": bool(self.log_to_file_checkbox.isChecked()),
            "web_safe_search": bool(self.web_safe_search_checkbox.isChecked()) if hasattr(self, "web_safe_search_checkbox") else True,
            "auto_load": bool(self.auto_load_checkbox.isChecked()),
            "show_startup_model_picker": bool(getattr(self, "startup_model_picker_checkbox", None).isChecked()) if hasattr(self, "startup_model_picker_checkbox") else bool(getattr(self, "_show_startup_model_picker", True)),
            "first_run_complete": bool(getattr(self, "_first_run_complete", False)),
            "theme": self.current_theme,
            "user_text_color": getattr(self, "_user_text_color", "#34f5c5"),
            "communication_style": self.communication_style_combo.currentText().strip() if hasattr(self, "communication_style_combo") else "",
            "image_style_profile": self.image_style_profile_combo.currentText().strip(),
            "image_palette_profile": self.image_palette_profile_combo.currentText().strip(),
            "image_profile_notes": self.image_profile_notes_input.toPlainText().strip(),
            "image_backend": self.image_backend_default_combo.currentText().strip(),
            "image_model_path": self.image_model_path_input.text().strip() or self._selected_image_model_path(),
            "image_device": self.image_device_default_combo.currentText().strip(),
            "image_quality_preset": self.image_quality_default_combo.currentText().strip(),
            "image_steps": int(self.image_steps_default_input.value()),
            "image_guidance": float(self.image_guidance_default_input.value()),
            "image_negative_prompt": self.image_negative_default_input.toPlainText().strip(),
            "image_default_project_path": self.image_default_project_input.text().strip(),
            "image_default_count": int(self.image_default_count_input.value()),
            "image_default_width": int(self.image_default_width_input.value()),
            "image_default_height": int(self.image_default_height_input.value()),
            "image_auto_personalize": bool(self.image_auto_personalize_checkbox.isChecked()),
            "image_auto_open": bool(self.image_auto_open_checkbox.isChecked()),
            "image_use_chat_context": bool(self.image_use_chat_context_checkbox.isChecked()),
            "image_use_proactive_context": bool(self.image_use_proactive_context_checkbox.isChecked()),
            "allow_direct_chat_without_wake": bool(self.allow_direct_chat_checkbox.isChecked()),
            "mic_enabled": bool(self.stt_btn.isChecked()),
            "mic_device": list(self.mic_device_combo.currentData()) if self.mic_device_combo.currentData() else None,
            "stt_sensitivity_auto": bool(self.dynamic_energy_checkbox.isChecked()),
            "stt_echo_cancel": bool(self.echo_cancel_checkbox.isChecked()),
            "stt_energy_threshold": int(self.energy_threshold_input.value()),
            "gaze_engine_enabled": bool(getattr(self, "gaze_enabled_checkbox", None) and self.gaze_enabled_checkbox.isChecked()),
            "gaze_camera": str(self.gaze_camera_input.text().strip() if hasattr(self, "gaze_camera_input") else "auto"),
        }
        if hasattr(self, "_sc_depth_combo"):
            updates.update({
                "screen_analysis_depth": self._sc_depth_combo.currentData() or "standard",
                "screen_analysis_use_memory": bool(self._sc_use_memory_cb.isChecked()),
                "screen_analysis_use_research": bool(self._sc_use_research_cb.isChecked()),
                "ui_ground_backend": self._sc_ground_combo.currentData() or "none",
                "ambient_vision_enabled": bool(self._sc_ambient_cb.isChecked()),
                "ambient_vision_interval": int(self._sc_interval_spin.value()),
            })
        if updates["n_gpu_layers_source"] == "user":
            from eli.core.runtime_settings import model_identity_key as _model_key
            updates["n_gpu_layers_model"] = _model_key(model_path)
            updates["n_gpu_layers_ctx"] = int(self.n_ctx_input.value())

        try:
            from eli.core.runtime_settings import save_settings as _rs_save
            _rs_save(updates)
        except Exception as e:
            if not silent:
                QMessageBox.critical(self, "Error", f"Failed to save settings: {e}")
            else:
                log.debug(f"[SETTINGS] Save failed: {e}")
            return
        if existing.get("tts_engine") != updates["tts_engine"]:
            self.models_page.use_voice()
        try:
            from eli.kernel.state import set_communication_style as _scs
            _scs(str(updates.get("communication_style", "")))
        except Exception:
            log.debug("[SETTINGS] communication_style propagate failed", exc_info=True)

        try:
            from eli.kernel.state import set_user_name as _set_user_name, update_user_profile as _update_profile
            _set_user_name(self.user_name_input.text().strip())
            _update_profile(
                image_style=updates.get("image_style_profile", "auto"),
                image_palette=updates.get("image_palette_profile", "auto"),
                image_visual_notes=updates.get("image_profile_notes", ""),
            )
        except Exception as e:
            log.debug(f"[SETTINGS] User profile sync skipped: {e}")

        reload_keys = {
            "provider", "model_path", "custom_model_path", "bundled_model_path",
            "ollama_host", "ollama_model", "n_ctx", "n_threads",
            "n_gpu_layers", "batch_size",
            "cache_type_k", "cache_type_v",
            "use_mmap", "use_mlock",
        }
        requires_reload = any(existing.get(k) != updates.get(k) for k in reload_keys)

        try:
            if requires_reload and not silent and gguf_inference:
                changed_keys = sorted(
                    k for k in reload_keys
                    if existing.get(k) != updates.get(k)
                )
                log.debug(f"[SETTINGS] Reload-required keys changed: {changed_keys}")
                import threading as _settings_reload_thr

                def _do_reload():
                    try:
                        result = gguf_inference.reload_model(await_completion=True)
                        if result.get("ok"):
                            params = result.get("params") or {}
                            model_name = (
                                Path(str(params.get("model_path") or "")).name
                                or str(params.get("model_name") or "")
                                or "model"
                            )
                            ctx = params.get("n_ctx")
                            gpu = params.get("n_gpu_layers")
                            batch = params.get("n_batch")
                            log.debug(
                                "[SETTINGS] Model reloaded — "
                                f"model={model_name} "
                                f"ctx={ctx} "
                                f"gpu_layers={gpu} "
                                f"threads={params.get('n_threads')} "
                                f"batch={batch}"
                            )
                            try:
                                self.status_signal.emit(
                                    f"🟢 Model ready: {model_name} "
                                    f"(ctx={ctx} gpu={gpu} batch={batch})"
                                )
                            except Exception:
                                log.debug("[SETTINGS] model label emit failed", exc_info=True)
                        else:
                            log.debug(f"[SETTINGS] Reload failed: {result.get('error')}")
                    except Exception as exc:
                        log.debug(f"[SETTINGS] Reload thread error: {exc}")

                _settings_reload_thr.Thread(
                    target=_do_reload, name="settings-reload", daemon=True,
                ).start()
        except Exception as e:
            log.debug(f"[SETTINGS] Active reload skipped: {e}")

        if not silent:
            if requires_reload:
                msg = (
                    "Settings saved.\n\n"
                    "Runtime/model changes take effect on the next message\n"
                    "(the model reloads automatically with the new parameters)."
                )
            else:
                msg = "Settings saved.\n\nVisual, identity, and image-studio preferences updated."
            QMessageBox.information(
                self, "Settings Saved",
                msg
            )
            self.status_signal.emit("Settings saved")

    def toggle_theme(self):
        self.current_theme = "light" if self.current_theme == "dark" else "dark"
        self.apply_theme()

    def apply_theme(self):
        """The dark theme is ELI's own design (eli/gui/design.py), as every ELI application draws it;
        the light theme is the system's look. The rail and the ground behind the pages follow."""
        dark = self.current_theme == "dark"
        from eli.gui import design, icons
        sheet = design.stylesheet() + icons.marks() if dark else ""
        self.setStyleSheet(sheet)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(sheet)
        rail = getattr(self, "rail", None)
        if rail is not None:
            rail.set_light(not dark)
        ground = getattr(self, "_backdrop", None)
        if ground is not None:
            ground.light = not dark
            ground.update()
