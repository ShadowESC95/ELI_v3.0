"""ImageMixin: the image defaults in Settings, and what a picture asked for in the chat leaves behind.

The Image Studio tab is gone: pictures are made in ELI Creation Station (its Images took the
studio's kinds, colours and quality). A picture asked for in the chat is still made here, with the
defaults Settings keeps."""
from __future__ import annotations
from eli.gui.main_window._common import *  # noqa: F401,F403


class ImageMixin:
    def _resolve_image_seed(self) -> int:
        """Seed for the next generation. Random each time unless the user locked
        the seed — otherwise identical prompts produce the identical image."""
        import random as _rnd
        lock = getattr(self, "image_seed_lock", None)
        if lock is not None and lock.isChecked() and hasattr(self, "image_seed_input"):
            return int(self.image_seed_input.value())
        return _rnd.randint(1, 999999)

    def browse_image_project_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "Select Image Reference Folder",
            self.image_project_input.text().strip() if hasattr(self, "image_project_input") else str(PROJECT_ROOT),
        )
        if folder:
            if hasattr(self, "image_project_input"):
                self.image_project_input.setText(folder)
            if hasattr(self, "image_default_project_input"):
                self.image_default_project_input.setText(folder)

    def browse_image_model_path(self):
        start = ""
        if hasattr(self, "image_model_combo"):
            start = self.image_model_combo.currentText().strip()
        if not start and hasattr(self, "image_model_path_input"):
            start = self.image_model_path_input.text().strip()

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Diffusion Model File",
            start or str(PROJECT_ROOT / "models" / "image"),
            "Model Files (*.safetensors *.ckpt);;All Files (*)",
        )
        selected = file_path
        if not selected:
            selected = QFileDialog.getExistingDirectory(
                self,
                "Select Diffusion Model Folder",
                start or str(PROJECT_ROOT / "models" / "image"),
            )
        if not selected:
            return

        if hasattr(self, "image_model_combo"):
            self.image_model_combo.setEditText(selected)
        if hasattr(self, "image_model_path_input"):
            self.image_model_path_input.setText(selected)
        try:
            from eli.core.model_folders import remember_folder_of
            remember_folder_of(selected)
        except (ImportError, OSError, ValueError) as e:
            log.debug(f"[IMAGE] folder not remembered: {e}", exc_info=True)
        self.refresh_image_model_sources()

    def refresh_image_model_sources(self):
        paths = []
        try:
            from eli.tools.image_engine import discover_local_image_models
            paths = [str(p) for p in discover_local_image_models()]
        except Exception as e:
            log.debug(f"[IMAGE] model scan failed: {e}")

        if hasattr(self, "image_model_combo"):
            current = self.image_model_combo.currentText().strip()
            self.image_model_combo.blockSignals(True)
            self.image_model_combo.clear()
            for path in paths:
                label = Path(path).name if Path(path).name else path
                self.image_model_combo.addItem(label, path)
            if current:
                idx = self.image_model_combo.findData(current)
                if idx >= 0:
                    self.image_model_combo.setCurrentIndex(idx)
                else:
                    self.image_model_combo.setEditText(current)
            self.image_model_combo.blockSignals(False)

        if hasattr(self, "image_model_select"):
            chosen = (self.image_model_path_input.text().strip() if hasattr(self, "image_model_path_input")
                      else str(self.image_model_select.currentData() or ""))
            self.image_model_select.blockSignals(True)
            self.image_model_select.clear()
            self.image_model_select.addItem("— none (procedural rendering) —", "")
            for path in paths:
                self.image_model_select.addItem(Path(path).name or path, path)
            if chosen and self.image_model_select.findData(chosen) < 0:
                self.image_model_select.addItem(Path(chosen).name or chosen, chosen)
            idx = self.image_model_select.findData(chosen) if chosen else 0
            self.image_model_select.setCurrentIndex(idx if idx >= 0 else 0)
            self.image_model_select.blockSignals(False)

        if hasattr(self, "image_backend_note"):
            if paths:
                self.image_backend_note.setText(
                    f"Detected {len(paths)} local diffusion model candidate(s). "
                    "Choose one to enable high-fidelity 3D-style rendering."
                )
            else:
                self.image_backend_note.setText(
                    "No local diffusion checkpoint detected yet. Drop one into models/image/ or paste a full local path to unlock photoreal rendering."
                )

    def _selected_image_model_path(self) -> str:
        if hasattr(self, "image_model_combo"):
            data = self.image_model_combo.currentData()
            if data:
                return str(data).strip()
            text = self.image_model_combo.currentText().strip()
            if text:
                return text
        if hasattr(self, "image_model_path_input"):
            return self.image_model_path_input.text().strip()
        return ""

    def _apply_image_default_quality_preset(self, preset: str):
        mapping = {
            "draft": (20, 5.5),
            "balanced": (32, 6.8),
            "ultra": (44, 7.8),
            "extreme": (60, 8.8),
        }
        steps, guidance = mapping.get(str(preset).strip().lower(), (36, 7.2))
        if hasattr(self, "image_steps_default_input"):
            self.image_steps_default_input.setValue(int(steps))
        if hasattr(self, "image_guidance_default_input"):
            self.image_guidance_default_input.setValue(float(guidance))

    def _image_settings_snapshot(self) -> Dict[str, Any]:
        data = {}
        try:
            from eli.core.runtime_settings import load_settings as _rs_load
            data = _rs_load() or {}
        except Exception:
            data = {}
        if hasattr(self, "user_name_input"):
            data["user_name"] = self.user_name_input.text().strip()
        if hasattr(self, "image_style_profile_combo"):
            data["image_style_profile"] = self.image_style_profile_combo.currentText().strip()
        if hasattr(self, "image_palette_profile_combo"):
            data["image_palette_profile"] = self.image_palette_profile_combo.currentText().strip()
        if hasattr(self, "image_backend_default_combo"):
            data["image_backend"] = self.image_backend_default_combo.currentText().strip()
        elif hasattr(self, "image_backend_combo"):
            data["image_backend"] = self.image_backend_combo.currentText().strip()
        if hasattr(self, "image_model_path_input"):
            data["image_model_path"] = self.image_model_path_input.text().strip() or self._selected_image_model_path()
        elif hasattr(self, "image_model_combo"):
            data["image_model_path"] = self._selected_image_model_path()
        if hasattr(self, "image_device_default_combo"):
            data["image_device"] = self.image_device_default_combo.currentText().strip()
        elif hasattr(self, "image_device_combo"):
            data["image_device"] = self.image_device_combo.currentText().strip()
        if hasattr(self, "image_quality_default_combo"):
            data["image_quality_preset"] = self.image_quality_default_combo.currentText().strip()
        elif hasattr(self, "image_quality_preset_combo"):
            data["image_quality_preset"] = self.image_quality_preset_combo.currentText().strip()
        if hasattr(self, "image_steps_default_input"):
            data["image_steps"] = int(self.image_steps_default_input.value())
        elif hasattr(self, "image_steps_input"):
            data["image_steps"] = int(self.image_steps_input.value())
        if hasattr(self, "image_guidance_default_input"):
            data["image_guidance"] = float(self.image_guidance_default_input.value())
        elif hasattr(self, "image_guidance_input"):
            data["image_guidance"] = float(self.image_guidance_input.value())
        if hasattr(self, "image_negative_default_input"):
            data["image_negative_prompt"] = self.image_negative_default_input.toPlainText().strip()
        elif hasattr(self, "image_negative_input"):
            data["image_negative_prompt"] = self.image_negative_input.toPlainText().strip()
        if hasattr(self, "image_profile_notes_input"):
            data["image_profile_notes"] = self.image_profile_notes_input.toPlainText().strip()
        if hasattr(self, "image_auto_personalize_checkbox"):
            data["image_auto_personalize"] = bool(self.image_auto_personalize_checkbox.isChecked())
        if hasattr(self, "image_auto_open_checkbox"):
            data["image_auto_open"] = bool(self.image_auto_open_checkbox.isChecked())
        if hasattr(self, "image_use_chat_context_checkbox"):
            data["image_use_chat_context"] = bool(self.image_use_chat_context_checkbox.isChecked())
        if hasattr(self, "image_use_proactive_context_checkbox"):
            data["image_use_proactive_context"] = bool(self.image_use_proactive_context_checkbox.isChecked())
        if hasattr(self, "image_default_project_input"):
            data["image_default_project_path"] = self.image_default_project_input.text().strip()
        return data

    def _image_generation_done(self, result, settings: Dict[str, Any]):
        """A picture made from the chat: kept in memory, and a line in the proactive suggestions."""
        self.status_signal.emit(f"🖼️ Generated {len(result.saved_paths)} image(s)")
        try:
            if self.memory_system:
                self.memory_system.store(
                    f"Generated {len(result.saved_paths)} images from prompt: {result.applied_prompt[:240]}",
                    tags=["image_generation", str(settings.get("image_style_profile") or "auto")],
                    kind="creative",
                    source="image_chat",
                )
        except Exception as e:
            log.debug(f"[IMAGE] memory log failed: {e}")
        try:
            self.suggestions_display.append(
                f"<b>🖼 Picture</b><br>Generated {len(result.saved_paths)} image(s). "
                f"Style bias: {settings.get('image_style_profile', 'auto')} · "
                f"Palette bias: {settings.get('image_palette_profile', 'auto')}."
            )
        except Exception:
            log.debug("suppressed exception", exc_info=True)

    def _image_generation_failed(self, error_text: str):
        self.status_signal.emit("❌ Image generation failed")

