"""ImageMixin: the image defaults in Settings, and what a picture asked for in the chat leaves behind.

The Image Studio tab is gone: pictures are made in ELI Creation Station (its Images took the
studio's kinds, colours and quality). A picture asked for in the chat is still made here, with the
defaults Settings keeps."""
from __future__ import annotations
from eli.gui.main_window._common import *  # noqa: F401,F403


class ImageMixin:
    def browse_image_project_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Image Reference Folder",
                                                  self.image_default_project_input.text().strip() or str(PROJECT_ROOT))
        if folder:
            self.image_default_project_input.setText(folder)

    def browse_image_model_path(self):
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

        self.image_model_path_input.setText(selected)
        try:
            from eli.core.model_folders import remember_folder_of
            remember_folder_of(selected)
        except (ImportError, OSError, ValueError) as e:
            log.debug(f"[IMAGE] folder not remembered: {e}", exc_info=True)
        self.refresh_image_model_sources()

    def refresh_image_model_sources(self):
        self.models_page.jobs.refresh_images(self.image_model_path_input.text().strip())

    def _apply_image_default_quality_preset(self, preset: str):
        mapping = {
            "draft": (20, 5.5),
            "balanced": (32, 6.8),
            "ultra": (44, 7.8),
            "extreme": (60, 8.8),
        }
        steps, guidance = mapping.get(str(preset).strip().lower(), (36, 7.2))
        self.image_steps_default_input.setValue(int(steps))
        self.image_guidance_default_input.setValue(float(guidance))

    def _image_generation_done(self, result, settings: Dict[str, Any]):
        """A picture made from the chat: kept in memory, and a line in the proactive suggestions."""
        if not result.saved_paths:
            self._image_generation_failed("")
            return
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

