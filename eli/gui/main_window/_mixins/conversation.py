"""ConversationMixin — 25 EliMainWindow methods (v3 GUI mixin split)."""
from __future__ import annotations
from eli.gui.main_window._common import *  # noqa: F401,F403


class ConversationMixin:
    @staticmethod
    def _log_turn_failure(error: BaseException) -> None:
        """A chat turn the window's worker could not finish, kept where every failure is (the agent
        memory's log_failure: one row per fault, counted as it recurs, its traceback for self-repair to
        find the code by). It had its own failures table in the memory database, which nothing read,
        and it kept the person's message as the fault's name."""
        import traceback as _tb
        try:
            from eli.memory import get_agent_memory
            get_agent_memory().log_failure(
                "GUI chat turn", error="".join(_tb.format_exception(type(error), error, error.__traceback__)),
                context={"component": "gui", "exception": type(error).__name__}, source="gui")
        except Exception:
            log.debug("the window's failed turn was not logged", exc_info=True)

    def _speak_response(self, text: str):
        import re as _re, threading, unicodedata
        if not text or not isinstance(text, str): return
        printable = sum(1 for c in text if unicodedata.category(c)[0] != 'C')
        if printable / max(len(text), 1) < 0.8: return
        try:
            from eli.cognition.reasoning_modes import apply_final_reasoning_contract as _rm_final
            text = _rm_final(text)
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        text = self._spoken_part(text)
        clean = _re.sub(r'[*_`#>|\[\]~]', '', text)
        clean = _re.sub(r'\s+', ' ', clean).strip()
        try:
            max_chars = int(os.environ.get("ELI_TTS_MAX_RESPONSE_CHARS", "12000") or "12000")
        except Exception:
            max_chars = 12000
        if max_chars > 0 and len(clean) > max_chars:
            clean = clean[:max_chars].rsplit(" ", 1)[0].rstrip() or clean[:max_chars].rstrip()
        if not clean: return
        if self._voice_worker is not None:
            self._voice_worker.speak(clean)
            return
        def _run():
            try:
                from eli.perception.tts_router import speak as _tts_speak, get_active_voice
                _tts_speak(clean, voice_name=get_active_voice())
            except Exception as e:
                log.debug(f'[TTS] {e}')
        threading.Thread(target=_run, daemon=True).start()

    @staticmethod
    def _spoken_part(text: str) -> str:
        """What of a reply is read aloud: a list of headlines ("• [Source] Title") as "Source: Title"
        lines, and nothing from the first block of code or command listing on (a repair's script read
        out word by word). The voice path did this for its own replies only; a typed command's reply
        was read whole."""
        import re as _re
        if "• [" in text:
            heads = _re.findall(r"•\s+\[([^\]]+)\](?:\s+\([^)]+\))?\s+(.+)", text)
            if heads:
                count = _re.search(r"\((\d+\s+fetched[^)]*)\)", text, _re.I)
                text = ". ".join(([count.group(1)] if count else [])
                                 + [f"{src}: {title.strip().rstrip('…')}" for src, title in heads])
        from eli.perception.speech_stream import SPOKEN_CUT_MARKERS
        cuts = [i for i in (text.find(m) for m in SPOKEN_CUT_MARKERS) if i > 0]
        return text[:min(cuts)].strip() if cuts else text

    def _interrupt_speech(self):
        """Interrupt any in-progress TTS via streaming VoiceWorker."""
        if self._voice_worker is not None:
            self._voice_worker.interrupt()

    def _speak_last_response(self):
        self._speak_response(getattr(self, '_last_eli_response', ''))

    def _on_auto_speak_toggled(self, checked: bool):
        self._tts_auto = checked
        try: self.auto_speak_btn.setText('🔊 Auto-Speak: ON' if checked else '🔇 Auto-Speak: OFF')
        except Exception: pass

    def _on_voice_changed(self, name: str):
        if not name or name == "(no voices)":
            return
        try:
            from eli.perception.tts_router import set_active_voice, resolve_voice_id
            vid = resolve_voice_id(name)
            if getattr(self, "voice_combo", None) is not None:
                data = self.voice_combo.currentData()
                if data:
                    vid = str(data)
            set_active_voice(vid)
            # Mirror to the Settings tab selector if present
            sel = getattr(self, "_voice_selector", None)
            if sel is not None:
                for i in range(sel.count()):
                    if sel.itemData(i) == vid:
                        sel.blockSignals(True)
                        sel.setCurrentIndex(i)
                        sel.blockSignals(False)
                        break
        except Exception as ex:
            log.debug(f"[GUI] voice change failed: {ex}")

    def _on_stt_transcript(self, text: str):
        """What was said goes the way a typed message goes (_take_message): through the engine, a
        command that needs no model at once, anything else when its turn comes; it is never dropped
        and never stops a reply. It does not go through the chat box, so what is being typed there is
        left alone. The voice path had its own: a table of exact phrases, a hand-kept list of the
        engine's direct actions, the executor run on the window's thread with its own chat lines
        (which split a reply being written) and its own records of the turn."""
        text = text.strip()
        if not text:
            return
        log.debug(f"[STT→GUI] {text}")
        self._take_message(text, spoken=True)

    # ── Conversation mode (eli/perception/conversation.py) ─────────────────────────
    _CONVERSATION_LABELS = {"off": "", "listening": "👂 Listening", "thinking": "💭 Thinking",
                            "speaking": "🗣 Speaking", "paused": "⏸ Paused"}

    def _conversation(self):
        conv = getattr(self, "_conversation_obj", None)
        if conv is None:
            from eli.perception.conversation import Conversation
            conv = Conversation(on_state=lambda st: self.conversation_state_signal.emit(st))
            self._conversation_obj = conv
        return conv

    def _on_conversation_toggled(self, checked: bool) -> None:
        self._set_conversation_mode(bool(checked))

    def _set_conversation_mode(self, on: bool, *, why: str = "") -> None:
        """Conversation mode on: the microphone listens with no wake word for each turn and may cut
        ELI off; replies are spoken as they are written, in the fast mode. Off: as it was."""
        conv = self._conversation()
        btn = getattr(self, "converse_btn", None)
        if btn is not None and btn.isChecked() != on:
            btn.blockSignals(True)
            btn.setChecked(on)
            btn.blockSignals(False)
        if on:
            conv.start()
            mic = getattr(self, "stt_btn", None)
            if mic is not None and not mic.isChecked():
                self._mic_on_for_conversation = True
                mic.setChecked(True)            # _stt_toggle starts the listener
            self._wire_conversing(True)
            self.status_signal.emit("💬 Conversation mode on: just talk. Say “stop the conversation” to end it.")
        else:
            self._wire_conversing(False)
            conv.stop()
            if getattr(self, "_mic_on_for_conversation", False):
                self._mic_on_for_conversation = False
                mic = getattr(self, "stt_btn", None)
                if mic is not None and mic.isChecked():
                    mic.setChecked(False)
            self.status_signal.emit("💬 Conversation mode off" + (f" ({why})" if why else ""))
        self._show_delivery()

    def _wire_conversing(self, on: bool) -> None:
        """The listener's side: every turn for ELI, and the user may speak over it."""
        try:
            from eli.perception import audio_stt as _ast
            stt = _ast._AUDIO_STT
            if stt is None:
                return
            conv = self._conversation()
            stt.set_conversing(on, on_barge_in=conv.barge_in, on_barge_in_empty=conv.barge_in_was_nothing)
        except Exception:
            log.debug("[CONVERSE] the listener was not told", exc_info=True)

    def _on_conversation_state(self, state: str) -> None:
        label = getattr(self, "conversation_state_label", None)
        if label is not None:
            text = self._CONVERSATION_LABELS.get(state, state)
            try:
                from eli.perception import audio_stt as _ast
                stt = _ast._AUDIO_STT
                if state != "off" and not (stt is not None and getattr(stt, "is_listening", False)):
                    text += " · no microphone: type to talk"
            except Exception:
                log.debug("[CONVERSE] microphone state unknown", exc_info=True)
            label.setText(text)
            label.setVisible(state != "off")
        btn = getattr(self, "converse_btn", None)
        if btn is not None and btn.isChecked() != (state != "off"):
            btn.blockSignals(True)
            btn.setChecked(state != "off")
            btn.blockSignals(False)
        if state == "off":
            self._wire_conversing(False)

    def _show_delivery(self) -> None:
        label = getattr(self, "conversation_voice_label", None)
        if label is None:
            return
        try:
            from eli.perception.conversation import delivery_summary
            label.setText(f"🎙 {delivery_summary()}")
        except Exception:
            log.debug("[CONVERSE] voice summary unavailable", exc_info=True)

    def _conversation_tick(self) -> None:
        """Ends a conversation left quiet longer than the user takes to answer; keeps the state shown."""
        conv = getattr(self, "_conversation_obj", None)
        if conv is None or not conv.active:
            return
        if conv.idle_due():
            self._set_conversation_mode(False, why="quiet for a while")
            return
        self._on_conversation_state(conv.state)

    def _on_chat_typing(self) -> None:
        conv = getattr(self, "_conversation_obj", None)
        if conv is not None:
            conv.note_activity()

    def _conversation_control_done(self, out) -> None:
        """A control the conversation carried out: shown where it can be seen (ELI says nothing)."""
        kind = out.control.kind if out.control else ""
        if kind == "start":
            self._set_conversation_mode(True)
            return
        if kind == "stop":
            self._set_conversation_mode(False)
            return
        if kind in ("pace", "level", "tone", "normal", "voice"):
            self._show_delivery()
            self._sync_voice_combo()
            self.status_signal.emit(f"🎙 Voice: {out.result.get('what') or ''}")
        elif kind == "hush" and out.cut_off is not None:
            self._pending_cut_off = out.cut_off
            self._request_generation_cancel()
        else:
            self.status_signal.emit(f"💬 {out.control.said}")

    def _sync_voice_combo(self) -> None:
        combo = getattr(self, "voice_combo", None)
        if combo is None:
            return
        try:
            from eli.perception.tts_router import get_active_voice, voice_display_name
            vid = get_active_voice()
            idx = combo.findData(vid)
            combo.blockSignals(True)
            if idx < 0:
                combo.addItem(voice_display_name(vid), vid)
                idx = combo.findData(vid)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)
        except Exception:
            log.debug("[CONVERSE] voice picker not updated", exc_info=True)

    def _voice_reference(self, samples, rate: int, t: float) -> None:
        """What the conversation's voice plays, for the listener where no recorder reads the sink."""
        try:
            from eli.perception import audio_stt as _ast
            stt = _ast._AUDIO_STT
            if stt is not None:
                stt.reference_output(samples, rate, t)
        except Exception:
            log.debug("[CONVERSE] output reference not handed over", exc_info=True)

    def _conversation_speech(self):
        """A stream for this reply's voice, or None outside conversation mode."""
        conv = getattr(self, "_conversation_obj", None)
        if conv is None or not conv.active:
            return None
        from eli.perception.speech_stream import SpeechStream
        return conv.begin_reply(lambda: SpeechStream(on_audio=self._voice_reference))

    def _speak_through(self, stream, text: str) -> None:
        """A whole reply (not streamed) into the conversation's voice."""
        if stream is None:
            return
        text = self._spoken_part(str(text or ""))
        if text.strip():
            stream.feed(text)
        self._finish_speech(stream)

    def _finish_speech(self, stream) -> None:
        """No more text for this stream; the state goes back to listening once it has been heard."""
        if stream is None:
            return
        stream.finish()
        conv = self._conversation()

        def _watch():
            while not stream.wait(timeout=0.1):
                if stream.started and not stream.paused:
                    conv.speaking()
            conv.spoke(stream)

        threading.Thread(target=_watch, daemon=True, name="eli-converse-speech").start()

    def _heard_out(self, stream, cancelled) -> bool:
        """At the end of a conversation's visible reply, the turn waits until the reply has been
        heard: the user may still cut it off, and a turn cut off is closed unstored and kept as far
        as it was heard (_write_cut_off). True when it was cut off or stopped; False with no stream
        (outside conversation mode)."""
        if stream is None:
            return False
        self._finish_speech(stream)
        while not stream.wait(timeout=0.1):
            if cancelled() or stream.stopped:
                break
        return bool(cancelled() or stream.stopped)

    def _write_cut_off(self) -> None:
        """A reply the user spoke over is kept as far as they heard it, so the next turn knows where
        ELI stopped. Only when its stream was closed early: an ended stream was stored whole by the
        engine."""
        heard, self._pending_cut_off = getattr(self, "_pending_cut_off", None), None
        if not heard or not getattr(self, "_last_turn_cancelled", False):
            return
        ce = getattr(self, "_cognitive_engine", None)
        memory = getattr(ce, "memory", None) if ce is not None else None
        if memory is None:
            return
        try:
            from eli.perception.conversation import cut_off_record
            memory.add_conversation_turn("assistant", cut_off_record(heard), getattr(ce, "session_id", None),
                                         getattr(ce, "user_id", None))
        except Exception:
            log.debug("[CONVERSE] the cut-off reply was not recorded", exc_info=True)

    def _populate_mic_device_combo(self, restore: bool = False):
        """Populate mic selector with ALSA devices + PulseAudio/PipeWire BT sources."""
        prev = self.mic_device_combo.currentData() if restore else None
        self.mic_device_combo.blockSignals(True)
        self.mic_device_combo.clear()

        # Default / system choice
        self.mic_device_combo.addItem("System default", ("alsa", None))

        # ALSA devices via SpeechRecognition
        #
        # list_microphone_names() builds a PyAudio instance, and PortAudio probes
        # every ALSA plugin and the JACK server on the way — ~28 lines of
        # "unable to open slave" / "jack server is not running" / JackShmReadWritePtr
        # straight from C. This populates a Settings dropdown during GUI
        # construction, so that wall of red was the first thing a user saw on a
        # completely healthy launch. audio_stt and mic_resolver already wrap their
        # own PyAudio calls for exactly this; this one was missed, and it is the
        # only remaining unguarded caller.
        try:
            import speech_recognition as _sr
            from eli.utils.native_io import quiet_native_stderr
            with quiet_native_stderr():
                _mic_names = list(_sr.Microphone.list_microphone_names())
            for idx, name in enumerate(_mic_names):
                if any(skip in name.lower() for skip in ("monitor", "iec958", "spdif", "a52",
                                                          "speex", "upmix", "vdownmix", "samplerate",
                                                          "lavrate", "hdmi", "nvidia")):
                    continue
                self.mic_device_combo.addItem(f"{name}", ("alsa", idx))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        # PulseAudio / PipeWire sources (catches BT headsets)
        try:
            import subprocess as _sp
            if shutil.which("pactl"):
                _out = _sp.check_output(["pactl", "list", "sources", "short"],
                                        text=True, timeout=3)
                for line in _out.strip().splitlines():
                    parts = line.split("\t")
                    if len(parts) < 2:
                        continue
                    src_name = parts[1].strip()
                    # Skip monitors and virtual sinks
                    if ".monitor" in src_name:
                        continue
                    label = src_name
                    # Make BT sources human-readable
                    if src_name.startswith("bluez_input"):
                        label = f"Bluetooth: {src_name.split('.')[1].replace('_', ':')}"
                    elif "alsa_input" in src_name:
                        continue  # already covered by ALSA list above
                    self.mic_device_combo.addItem(label, ("pulse", src_name))
        except Exception:
            log.debug("suppressed exception", exc_info=True)

        self.mic_device_combo.blockSignals(False)

        # Restore previous selection or load from settings
        saved = prev or getattr(self, "_saved_mic_device", None)
        if saved:
            for i in range(self.mic_device_combo.count()):
                if self.mic_device_combo.itemData(i) == saved:
                    self.mic_device_combo.setCurrentIndex(i)
                    break

    def _apply_stt_sensitivity(self):
        """Automatic sensitivity (the room's gate) or the number set by hand, saved and applied to
        the listener at once when it is running (never started for it)."""
        auto = self.dynamic_energy_checkbox.isChecked()
        threshold = self.energy_threshold_input.value()
        self.energy_threshold_input.setEnabled(not auto)
        try:
            from eli.perception import audio_stt as _ast
            stt = _ast._AUDIO_STT
            if stt is not None:
                stt.set_sensitivity(auto, float(threshold))
        except Exception:
            log.debug("[STT] sensitivity not applied to the listener", exc_info=True)
        if getattr(self, "_first_run_complete", False):
            self.save_settings(silent=True)

    def _apply_wake_phrase(self):
        """The wake phrase(s) typed in Settings ▸ Audio: kept, heard at once by the transcription
        matcher, and the acoustic detector trained on them in the background."""
        raw = self.wake_phrase_input.text()
        phrases = [p.strip() for p in raw.split(",") if p.strip()]
        try:
            from eli.perception import wakeword as _ww
            phrases = _ww.set_wake_phrases(phrases)
            self.wake_phrase_input.setText(", ".join(phrases))
            from eli.perception import audio_stt as _ast
            _ast._merge_custom_wake_words()
            _ww.retrain_in_background(train=lambda: _ww.train_model(phrases=phrases))
            self.status_signal.emit(f"🎤 Wake phrase: {', '.join(phrases)} (training the detector on it)")
        except Exception as exc:
            log.warning("[WAKE] wake phrase not applied", exc_info=True)
            self.status_signal.emit(f"🎤 Wake phrase not applied: {exc}")
        self._refresh_wake_status()

    def _apply_echo_cancel(self):
        if getattr(self, "_first_run_complete", False):
            self.save_settings(silent=True)
        self._refresh_wake_status()

    def _refresh_wake_status(self):
        """What the wake detector has learnt from use, and whether echo cancellation runs."""
        label = getattr(self, "wake_status_label", None)
        if label is None:
            return
        lines = []
        try:
            from eli.perception.wakeword import training_status
            st = training_status()
            when = (datetime.fromtimestamp(float(st["last_trained"])).strftime("%Y-%m-%d %H:%M")
                    if st.get("last_trained") else "")
            lines.append(
                ("Wake detector: training now… " if st.get("training") else
                 f"Wake detector: trained {when}. " if st.get("trained") and when else
                 "Wake detector: trained. " if st.get("trained") else
                 "Wake detector: not trained yet (the wake word is read from what is transcribed). ")
                + f"{st['clips']} clip(s) of your own wake word kept from use"
                + (f", {st['new_since_training']} since the last training." if st.get("trained") else "."))
        except Exception:
            log.debug("[WAKE] status unavailable", exc_info=True)
        try:
            from eli.perception.audio_stt import echo_cancel_state
            aec = echo_cancel_state()
            if aec.get("active"):
                lines.append("Echo cancellation: on.")
            elif aec.get("reason"):
                lines.append(f"Echo cancellation: off ({aec['reason']}).")
        except Exception:
            log.debug("[AUDIO_AEC] status unavailable", exc_info=True)
        label.setText("\n".join(lines))

    def _refresh_mic_meter(self):
        """The live level meter: the mic's level now against the gate, and the room's level."""
        bar = getattr(self, "mic_level_bar", None)
        if bar is None or not bar.isVisible():
            return
        try:
            from eli.perception import audio_stt as _ast
            stt = _ast._AUDIO_STT
            meter = stt.level_meter() if stt is not None and getattr(stt, "is_listening", False) else None
        except Exception:
            log.debug("[STT] level meter unreadable", exc_info=True)
            meter = None
        if not meter or not meter.get("level"):
            bar.setValue(0)
            self.mic_level_label.setText("Microphone off")
            return
        import math as _m
        level, gate = float(meter.get("level") or 1.0), float(meter.get("gate") or 1.0)
        # on a log scale, the gate at the middle of the bar
        bar.setValue(int(max(0.0, min(1.0, 0.5 + _m.log10(max(level, 1.0) / max(gate, 1.0)) / 2.0)) * 1000))
        floor = meter.get("floor")
        how = f"set by hand at {meter['manual']:.0f}" if meter.get("manual") else "automatic"
        self.mic_level_label.setText(
            f"now {level:.0f} · room {floor:.0f} · speech above {gate:.0f} ({how})" if floor
            else f"now {level:.0f} · measuring the room… ({how})")

    def _on_mic_device_changed(self, _save: bool = True):
        """Apply mic device selection to env vars immediately."""
        import os as _os
        data = self.mic_device_combo.currentData()
        if not data:
            return
        kind, value = data
        if kind == "alsa":
            # A PortAudio device (or the system default): no PulseAudio/PipeWire source pinned, so
            # the resolver does not take a source chosen earlier over this device.
            for name in ("ELI_MIC_PULSE_SOURCE", "PULSE_SOURCE"):
                _os.environ.pop(name, None)
            if value is None:
                _os.environ.pop("ELI_MIC_DEVICE_INDEX", None)
            else:
                _os.environ["ELI_MIC_DEVICE_INDEX"] = str(value)
        elif kind == "pulse":
            # A PulseAudio/PipeWire source (a Bluetooth headset): the resolver opens it through this
            # machine's own 'pulse' device (eli/perception/mic_resolver.py). The index was pinned
            # to 14, one machine's number, which elsewhere is another device or none at all.
            _os.environ.pop("ELI_MIC_DEVICE_INDEX", None)
            _os.environ["ELI_MIC_PULSE_SOURCE"] = value
            _os.environ["PULSE_SOURCE"] = value
        self._saved_mic_device = data
        if _save:
            self._reresolve_mic()
        # Don't save during load_settings — caller sets _save=False to avoid
        # triggering a model reload cycle on startup.
        if _save and getattr(self, "_first_run_complete", False):
            self.save_settings(silent=True)

    @staticmethod
    def _reresolve_mic() -> None:
        """The capture device chosen earlier is cached; resolve the new choice now, off the
        window's thread (the resolver checks the device delivers audio)."""
        def _run():
            try:
                from eli.perception.mic_resolver import resolve_capture
                log.debug("[AUDIO] microphone choice resolved: %s", resolve_capture(force=True).reason)
            except Exception:
                log.debug("[AUDIO] microphone choice not resolved", exc_info=True)
        threading.Thread(target=_run, daemon=True, name="eli-mic-resolve").start()

    def _apply_direct_chat_env(self):
        """Sync ELI_STT_ALLOW_DIRECT_CHAT env var from the checkbox — takes effect immediately."""
        import os as _os
        val = "1" if self.allow_direct_chat_checkbox.isChecked() else "0"
        _os.environ["ELI_STT_ALLOW_DIRECT_CHAT"] = val
        # Keep wake word button in sync with the settings-page checkbox
        if hasattr(self, "wake_word_btn"):
            self.wake_word_btn.blockSignals(True)
            self.wake_word_btn.setChecked(not self.allow_direct_chat_checkbox.isChecked())
            self.wake_word_btn.setText("Wake: ON" if self.wake_word_btn.isChecked() else "Wake: OFF")
            self.wake_word_btn.blockSignals(False)
        self.save_settings(silent=True)

    def _stt_toggle(self, checked: bool):
        if checked:
            self.stt_btn.setText("🔴 Mic: ON")
            try:
                from eli.perception.audio_stt import ensure_echo_cancel
                ensure_echo_cancel()            # when chosen: before the microphone is opened
            except Exception:
                log.debug("[AUDIO_AEC] not started", exc_info=True)
            def _cb(text):
                text = (text or "").strip()
                if text:
                    log.debug(f"[STT] emitting: {text}")
                    self.stt_transcript.emit(text)
            try:
                from eli.perception.audio_stt import get_audio_stt, start_audio_listening, stop_audio_listening
                start_audio_listening(callback=_cb)
                # a command it was not sure of: said where it can be seen, not left as silence
                get_audio_stt().on_unclear = lambda heard: self.status_signal.emit(
                    f"🎤 Not sure I heard that right (“{heard}”). Say it again.")
                self._stt_stop_ref = stop_audio_listening
                log.debug("[STT] listening started — say: computer, <command>")
            except Exception as e:
                log.debug(f"[STT] start failed: {e}")
                self.stt_btn.setChecked(False)
                self.stt_btn.setText("🎤 Mic: OFF")
        else:
            self.stt_btn.setText("🎤 Mic: OFF")
            try:
                fn = getattr(self, "_stt_stop_ref", None)
                if fn:
                    fn()
                log.debug("[STT] listening stopped")
            except Exception as e:
                log.debug(f"[STT] stop failed: {e}")

    def _extract_image_prompt_from_chat(self, text: str) -> str:
        raw = str(text or "").strip()
        if not raw:
            return ""
        patterns = [
            r"^(?:please\s+)?(?:create|generate|make|draw|paint|render|design)\s+(?:me\s+)?(?:an?\s+)?image(?:\s+of|\s+showing|\s+with|\s+for)?\s+(.+)$",
            r"^(?:please\s+)?(?:create|generate|make|draw|paint|render|design)\s+(?:an?\s+)?(?:portrait|logo|poster|wallpaper|icon|illustration|artwork|cover)\s+(?:of|for)?\s+(.+)$",
            r"^(?:an?\s+)?image\s+of\s+(.+)$",
        ]
        for pattern in patterns:
            match = re.match(pattern, raw, re.I)
            if match:
                prompt = match.group(1).strip(" .")
                prompt = re.sub(r"^(?:an?\s+image\s+of\s+)", "", prompt, flags=re.I)
                if prompt:
                    return prompt
        return ""

    def _start_chat_image_request(self, prompt: str, *, source_text: str = ""):
        if not prompt:
            return
        backend_choice = self.image_backend_combo.currentText().strip() if hasattr(self, "image_backend_combo") else "auto"
        if backend_choice == "diffusion" and not self._selected_image_model_path():
            self.chat_response_signal.emit(
                "❌ Diffusion backend selected, but no image model path is configured. Set one in Settings → Identity."
            )
            return
        if getattr(self, "_chat_image_busy", False):
            self.chat_response_signal.emit("🖼️ Image generation is already running. Wait for it to finish, then send the next prompt.")
            return
        self._chat_image_busy = True

        self._chat_image_prompt = prompt
        self._chat_image_source_text = source_text or prompt

        self.chat_response_signal.emit(f"🖼️ Generating an image for: {prompt}")
        self.status_signal.emit("🖼️ Generating image from chat request…")

        def worker():
            try:
                from eli.tools.image_engine import ImageGenerationRequest, generate_images

                settings = self._image_settings_snapshot()
                proactive_ground = {}
                if hasattr(self, "image_proactive_context_checkbox") and self.image_proactive_context_checkbox.isChecked():
                    proactive_ground = self._build_proactive_ground_truth(query=prompt)

                # the size kept in Settings → Identity (the Image Studio's own fields are gone)
                width = int(settings.get("image_default_width", 1408) or 1408)
                height = int(settings.get("image_default_height", 896) or 896)
                req = ImageGenerationRequest(
                    prompt=prompt,
                    project=self.image_project_input.text().strip() if hasattr(self, "image_project_input") else "",
                    preset=self.image_preset_combo.currentText().strip() if hasattr(self, "image_preset_combo") else "",
                    scene_type="auto",
                    style=self.image_style_combo.currentText().strip() if hasattr(self, "image_style_combo") else "auto",
                    palette=self.image_palette_combo.currentText().strip() if hasattr(self, "image_palette_combo") else "auto",
                    backend=self.image_backend_combo.currentText().strip() if hasattr(self, "image_backend_combo") else "auto",
                    model=self._selected_image_model_path() if hasattr(self, "image_model_combo") else "",
                    device=self.image_device_combo.currentText().strip() if hasattr(self, "image_device_combo") else "auto",
                    steps=int(self.image_steps_input.value()) if hasattr(self, "image_steps_input") else 36,
                    guidance=float(self.image_guidance_input.value()) if hasattr(self, "image_guidance_input") else 7.2,
                    negative=self.image_negative_input.toPlainText().strip() if hasattr(self, "image_negative_input") else "",
                    count=1,
                    width=width,
                    height=height,
                    seed=self._resolve_image_seed(),
                    prefix="eli_chat",
                    sheet=False,
                    manifest=False,
                    save_specs=True,
                    use_chat_context=False,
                    use_proactive_context=bool(getattr(self, "image_proactive_context_checkbox", None).isChecked()) if hasattr(self, "image_proactive_context_checkbox") else False,
                    auto_personalize=bool(getattr(self, "image_personalize_checkbox", None).isChecked()) if hasattr(self, "image_personalize_checkbox") else True,
                )
                result = generate_images(
                    req,
                    settings,
                    proactive_ground=proactive_ground,
                    conversation_history=[],
                )
                self.chat_image_generation_done_signal.emit(result, settings, prompt)
            except Exception as e:
                self.chat_image_generation_failed_signal.emit(str(e))

        threading.Thread(target=worker, daemon=True, name="image-chat-generate").start()

    def _chat_image_generation_done(self, result, settings: Dict[str, Any], prompt: str):
        self._chat_image_busy = False
        self._image_generation_done(result, settings)
        message = f"🖼️ Generated {len(result.saved_paths)} image(s) for: {prompt}"
        if result.saved_paths:
            message += f"\nSaved: {result.saved_paths[0]}"
        self.conversation_history.append({"role": "assistant", "content": message})
        self.chat_response_signal.emit(message)
        self._chat_image_prompt = ""
        self._chat_image_source_text = ""

    def _chat_image_generation_failed(self, error_text: str):
        self._chat_image_busy = False
        self._image_generation_failed(error_text)
        message = f"❌ Image generation failed: {error_text}"
        self.conversation_history.append({"role": "assistant", "content": message})
        self.chat_response_signal.emit(message)
        self._chat_image_prompt = ""
        self._chat_image_source_text = ""

    def send_to_chat(self, text: str) -> None:
        """Submit `text` to the main chat programmatically so a panel's reply streams
        into the conversation (not the panel). Switches to the Chat tab and runs the
        normal send flow. Used by the Test & Review option buttons."""
        try:
            text = str(text or "").strip()
            if not text:
                return
            self.tabs.setCurrentIndex(0)            # Chat is the first/main tab
            # While a reply is coming it waits its turn; it was dropped without a word.
            self._take_message(text)
        except Exception as e:
            log.debug(f"[GUI] send_to_chat failed: {e}")

    def _refresh_stt_diagnostics(self):
        """Read voice_profile.json + current recognizer state and render."""
        try:
            from pathlib import Path as _P
            import json as _json
            try:
                from eli.core.paths import get_paths
                vp_path = _P(get_paths().artifacts_dir) / "runtime" / "voice_profile.json"
                try:
                    from eli.kernel.state import get_active_user_id, _user_runtime_dir
                    uid = str(get_active_user_id("") or "").strip()
                    if uid and uid not in ("", "default-user"):
                        vp_path = _user_runtime_dir(uid) / "voice_profile.json"
                except Exception:
                    pass
            except Exception:
                vp_path = _P.home() / ".eli_voice_profile.json"

            profile = {}
            if vp_path.exists():
                try:
                    profile = _json.loads(vp_path.read_text(encoding="utf-8"))
                except Exception:
                    profile = {}

            count = int(profile.get("count", 0) or 0)
            mean = float(profile.get("energy_mean", 0.0) or 0.0)
            mn = float(profile.get("energy_min", 0.0) or 0.0)
            mx = float(profile.get("energy_max", 0.0) or 0.0)
            dmean = float(profile.get("duration_mean_s", 0.0) or 0.0)
            last_e = profile.get("last_energy", "?")
            last_d = profile.get("last_duration_s", "?")

            # Live recognizer state if present.
            live_threshold = "?"
            live_pause = "?"
            live_dynamic = "?"
            try:
                from eli.perception.audio_stt import get_audio_stt as _g
                stt_obj = _g()
                if stt_obj is not None:
                    rec = getattr(stt_obj, "recognizer", None)
                    if rec is not None:
                        live_threshold = f"{getattr(rec, 'energy_threshold', '?'):.0f}"
                        live_pause = f"{getattr(rec, 'pause_threshold', '?')}"
                        live_dynamic = str(getattr(rec, 'dynamic_energy_threshold', '?'))
            except Exception:
                log.debug("suppressed exception", exc_info=True)

            self._refresh_wake_status()
            text = (
                f"Voice profile file: {vp_path}\n"
                f"Samples recorded:   {count}\n"
                f"Mean speech energy: {mean:.1f}    "
                f"min={mn:.1f}    max={mx:.1f}\n"
                f"Last sample:        energy={last_e}    duration={last_d}\n"
                f"Mean utterance dur: {dmean:.2f} s\n\n"
                f"--- Live recognizer ---\n"
                f"energy_threshold:   {live_threshold}\n"
                f"pause_threshold:    {live_pause}\n"
                f"dynamic_energy:     {live_dynamic}\n\n"
                f"The speech gate follows the room (Automatic sensitivity);\n"
                f"the level meter above shows it live."
            )
            try:
                from eli.perception.speaker_id import capabilities, list_speakers, get_active_speaker
                caps = capabilities()
                active = get_active_speaker()
                speakers = list_speakers()
                text += (
                    f"\n\n--- Speaker ID ---\n"
                    f"enabled:            {caps.get('enabled')}\n"
                    f"enrolled speakers:  {caps.get('enrolled_count')}\n"
                    f"active speaker:     {active.get('name') or '(none)'} "
                    f"(conf={active.get('confidence', 0):.2f})\n"
                )
                if speakers:
                    text += "profiles:           " + ", ".join(
                        s.get("name", "?") for s in speakers[:6]
                    ) + "\n"
                text += 'Enroll: say "enroll speaker <name>" with mic on.\n'
            except Exception:
                pass
            self._stt_diag_label.setText(text)
        except Exception as e:
            self._stt_diag_label.setText(f"Failed to read STT diagnostics: {e}")

    def _reset_voice_profile(self):
        try:
            from pathlib import Path as _P
            from eli.core.paths import get_paths
            vp_path = _P(get_paths().artifacts_dir) / "runtime" / "voice_profile.json"
            if vp_path.exists():
                vp_path.unlink()
            QMessageBox.information(
                self, "Voice Profile Reset",
                f"Removed {vp_path}. STT will recalibrate from ambient on next utterance."
            )
            self._refresh_stt_diagnostics()
        except Exception as ex:
            QMessageBox.warning(self, "Reset failed", str(ex))

    def _refresh_tts_diagnostics(self):
        try:
            from eli.perception.tts_router import (
                available_backends, get_active_voice, neural_fallback_state,
            )
            backends = available_backends()
            active = get_active_voice()
            voices = [v for v in backends.get("voices", []) if not str(v).startswith(("char:", "clone:", "natural:", "sys:"))]
            # A `natural:`/`clone:` voice that cannot synthesise falls back to the default voice.
            # This panel used to report only the SELECTED voice, so it read
            # "Active voice: natural:sophia" while every word was spoken by
            # the default voice. Say plainly what is actually coming out of the speakers.
            _fb = neural_fallback_state() or {}
            txt_lines = [
                f"Active voice:       {active}",
            ]
            if _fb.get("active"):
                txt_lines += [
                    f"  ⚠ NOT IN USE:     '{_fb.get('requested')}' cannot synthesise —",
                    f"                    {_fb.get('reason')}.",
                    f"  ▶ Actually speaking: {backends.get('default_voice') or '(the default voice)'}",
                ]
            _engine_line = {"kokoro": "Kokoro-82M (CPU)", "qwen3": "Qwen3-TTS (GPU)",
                            "system": "the operating system's voice", "neural": "a neural engine (not usable here)"}
            txt_lines += [
                f"Speaking engine:    {_engine_line.get(backends.get('engine'), backends.get('engine'))}",
                f"Kokoro files:       {'on this machine' if backends.get('kokoro_ready') else 'not fetched yet (fetched the first time ELI speaks)'}",
            ]
            if backends.get("kokoro_error"):
                txt_lines.append(f"  ⚠ Kokoro did not load: {backends.get('kokoro_error')}")
            txt_lines += [
                f"Active model file:  {backends.get('active_model') or '(missing)'}",
                f"Installed voices:   {len(voices)} ({', '.join(voices[:6])}{'…' if len(voices) > 6 else ''})",
                f"GPU voice (Qwen3):  natural {'yes' if backends.get('neural_available') else 'no'}, cloning {'yes' if backends.get('qwen3') else 'no'}",
                f"pyttsx3 fallback:   {backends.get('pyttsx3')}",
            ]
            self._tts_diag_label.setText("\n".join(txt_lines))
        except Exception as e:
            self._tts_diag_label.setText(f"Failed to read TTS diagnostics: {e}")

    def _test_tts_voice(self):
        """Say the test phrase on a thread of its own and show where it played once it has: it waits
        its turn behind any reply being spoken (ELI has one voice), and on the window's thread that
        wait froze the window. The result comes back to the window's thread through a signal."""
        done = getattr(self, "_voice_test_done", None)
        if done is None:
            class _Done(QObject):
                result = pyqtSignal(object)
            done = self._voice_test_done = _Done()
            done.result.connect(self._show_voice_test)

        def _run():
            try:
                from eli.perception.tts_router import speak_text
                done.result.emit(speak_text("Voice test complete. STT and TTS are wired.") or {})
            except Exception as ex:
                log.warning("[TTS] the voice test failed", exc_info=True)
                done.result.emit({"ok": False, "error": str(ex)})

        threading.Thread(target=_run, daemon=True, name="eli-voice-test").start()

    def _show_voice_test(self, r) -> None:
        r = r if isinstance(r, dict) else {}
        note = (f"played through {r.get('played_through') or 'an unnamed route'}" if r.get("ok")
                else f"NOT played: {r.get('error') or 'playback failed'}")
        self._tts_diag_label.setText(self._tts_diag_label.text() + f"\n\n[Test] 'Voice test complete' {note}.")


    def stop_generation(self):
        """Stop the reply in progress: the Stop button and Esc, and nothing else (a message typed
        meanwhile waits its turn, _take_message)."""
        if not (getattr(self, "is_generating", False) or getattr(self, "_turn_running", False)):
            return
        self._request_generation_cancel()
        self.status_signal.emit("Stopping generation…")

    def _request_generation_cancel(self):
        self._cancel_stream_requested = True
        try:
            from eli.cognition import gguf_inference as _ggi
            _ggi.request_cancel_generation()
        except Exception:
            log.debug("[GUI] request_cancel_generation failed", exc_info=True)
        try:
            _ce = getattr(self, "_cognitive_engine", None)
            if _ce is not None and hasattr(_ce, "cancel_generation"):
                _ce.cancel_generation()
        except Exception:
            log.debug("[GUI] cognitive engine cancel failed", exc_info=True)

    def send_message(self):
        user_message = self.chat_input.toPlainText().strip()
        if not user_message:
            return

        # Resolve any drag-and-drop attachments into inline context
        dropped_paths = list(getattr(self.chat_input, "_dropped_paths", []))
        if dropped_paths or any(t in user_message for t in ("[Image:", "[File:", "[PDF:")):
            user_message = self._resolve_dropped_attachments(user_message, dropped_paths)
            if hasattr(self.chat_input, "_dropped_paths"):
                self.chat_input._dropped_paths.clear()

        self.chat_input.clear()
        spoken = bool(getattr(self, "_spoken_send", False))
        self._spoken_send = False
        self._take_message(user_message, spoken=spoken)

    # ── A message while ELI is answering or the model is loading ────────────────
    # It is never refused, dropped or allowed to stop the reply in progress (Stop does that). A
    # command that needs no model runs at once; anything else waits its turn and is sent when the
    # reply has ended or the model has loaded. Enter did nothing while ELI answered, the only
    # button was Send turned into Stop (so sending a correction stopped the reply and sent
    # nothing), and while the model loaded a typed "play ..." was answered with a note and dropped.

    def _busy_for_messages(self) -> bool:
        return bool(getattr(self, "_turn_running", False) or getattr(self, "_model_loading", False)
                    or getattr(self, "_running_now", 0))

    @staticmethod
    def _needs_no_model(text: str) -> bool:
        """The router reads `text` as an action whose executor result is the answer: the engine
        runs those with no model (eli/kernel/stages/fast_actions.py, _PHASE45_DIRECT_FAST_ACTIONS)."""
        try:
            from eli.execution.router_enhanced import route
            from eli.kernel.stages.fast_actions import _PHASE45_DIRECT_FAST_ACTIONS
            action = str((route(text) or {}).get("action") or "").strip().upper()
        except Exception:
            log.debug("[GUI] message not read for a command that needs no model", exc_info=True)
            return False
        return action in _PHASE45_DIRECT_FAST_ACTIONS

    def _waiting(self) -> list:
        if getattr(self, "_waiting_messages", None) is None:
            self._waiting_messages = []
        return self._waiting_messages

    def _take_message(self, text: str, *, spoken: bool = False) -> None:
        text = str(text or "").strip()
        if not text:
            return
        conv = self._conversation()
        out = conv.heard(text, spoken=spoken)
        if out.kind == "control":
            self._conversation_control_done(out)
            return
        if conv.active and spoken and self._busy_for_messages():
            # the user spoke over the reply, or before it came: it is dropped and this is the turn
            self._pending_cut_off = out.cut_off
            self._request_generation_cancel()
        if not self._busy_for_messages():
            self._start_turn(text, spoken=spoken)
            return
        if self._needs_no_model(text) and self._run_now(text, spoken=spoken):
            return
        self._waiting().append({"text": text, "spoken": spoken})
        log.debug("[GUI] message waits its turn: %r", text)
        self._note_waiting(say=True)

    def _note_waiting(self, *, say: bool = False) -> None:
        """How many messages wait, on the Send button, and once in the status bar."""
        waiting = self._waiting()
        button = getattr(self, "send_btn", None)
        if button is not None:
            button.setText(f"Send · {len(waiting)} waiting" if waiting else "Send")
            button.setToolTip(
                ("Waiting to be sent, in order:\n" + "\n".join(f"• {w['text']}" for w in waiting))
                if waiting else
                "Send (Enter). While ELI is answering, a command that needs no model runs at once "
                "and anything else is sent when the answer has ended.")
        if say and waiting:
            until = ("the model has loaded" if getattr(self, "_model_loading", False)
                     else "ELI has finished answering")
            self.status_signal.emit(f"⏳ {len(waiting)} waiting: sent when {until}")

    def _drain_waiting(self) -> None:
        """The window can take the next message: what waited to be shown is shown, then the first
        message that waited its turn is sent."""
        if not (getattr(self, "_turn_running", False) or getattr(self, "_streaming", False)):
            held, self._held_chat = list(getattr(self, "_held_chat", None) or []), []
            for kind, text in held:
                self._draw_chat(kind, text)
        waiting = self._waiting()
        while waiting and not self._busy_for_messages():
            item = waiting.pop(0)
            self._start_turn(item["text"], spoken=item["spoken"])
        self._note_waiting()

    def _on_turn_ended(self) -> None:
        """A turn's worker has finished (its last word, status 'Turn ended')."""
        self._turn_running = False
        if getattr(self, "_streaming", False):     # a turn that ended with its reply still open
            self._append_chat_response("__STREAM_END__")
        self._write_cut_off()                       # before the turn that cut it off is sent
        self._drain_waiting()

    def _run_now(self, text: str, *, spoken: bool, shown: bool = False) -> bool:
        """A command that needs no model, while a reply is coming, the model loads or none is
        loaded: through the engine like any message, on its own thread, at once. What it did shows
        in the status bar now and in the transcript after the reply in progress. `shown` when the
        message is already in the transcript."""
        _ce = getattr(self, "_cognitive_engine", None)
        if _ce is None:
            return False
        self._running_now = int(getattr(self, "_running_now", 0) or 0) + 1
        if not shown:
            self._chat_put("user", text)
        mode = getattr(self, "_reasoning_mode", "quick")

        def worker():
            if not spoken:
                try:
                    from eli.kernel.request_context import input_channel_var
                    input_channel_var.set("typed")
                except Exception:
                    log.debug("suppressed exception", exc_info=True)
            try:
                result = _ce.process(text, stream=False, reasoning_mode=mode)
                if isinstance(result, dict):
                    try:
                        self._generated_artifact_open_sig.emit(dict(result))
                    except Exception:
                        log.debug("[GUI] generated artifact open signal failed", exc_info=True)
                reply = _eli_gui_visible_text(result)
            except Exception as e:
                log.debug("[GUI] command run at once failed", exc_info=True)
                reply = f"❌ Error: {e}"
            self._ran_now_sig.emit(str(reply or ""))

        self.status_signal.emit(f"⚡ Running now: {text}")
        threading.Thread(target=worker, daemon=True, name="eli-command-now").start()
        return True

    def _on_ran_now(self, reply: str) -> None:
        self._running_now = max(0, int(getattr(self, "_running_now", 0) or 0) - 1)
        reply = str(reply or "").strip().strip("\u200b")
        first = next((ln.strip() for ln in reply.splitlines() if ln.strip()), "")
        if first:
            self.status_signal.emit(f"⚡ {first}")
        if reply:
            self._chat_put("eli", reply)
        try:
            self._mem_refresh_sig.emit()
        except Exception:
            log.debug("suppressed exception", exc_info=True)
        self._drain_waiting()

    def _chat_put(self, kind: str, text: str) -> None:
        """A line for the transcript: drawn now, or, while a reply is being written, as soon as it
        has ended, so the transcript keeps the order things were said in and a reply in progress
        is never split by another line."""
        if getattr(self, "_turn_running", False) or getattr(self, "_streaming", False):
            if getattr(self, "_held_chat", None) is None:
                self._held_chat = []
            self._held_chat.append((kind, text))
            return
        self._draw_chat(kind, text)

    def _on_chat_message(self, text: str) -> None:
        """A complete message for the transcript (an error, a reply that was not streamed, an offer, a
        turn said elsewhere). While a reply is being written it waits for that reply to end: the reply
        and these shared one signal, so a message that came meanwhile went into the middle of the
        reply as one of its tokens. The reply itself comes on chat_stream_signal."""
        if getattr(self, "_streaming", False):
            if getattr(self, "_held_chat", None) is None:
                self._held_chat = []
            self._held_chat.append(("note", text))
            return
        self._append_chat_response(text)

    def _draw_chat(self, kind: str, text: str) -> None:
        if kind == "note":                  # shown, but not a turn of the conversation
            self._append_chat_response(text)
            return
        if kind == "user":
            _uc = getattr(self, '_user_text_color', '#34f5c5')
            self.chat_display.append(
                f'\n<b><span style="color:{_uc};">🧑 You [{now_hms()}]:</span></b>'
                f'<br>{text}<br>'
            )
            self.conversation_history.append({'role': 'user', 'content': text})
            return
        self.conversation_history.append({'role': 'assistant', 'content': text})
        self._last_eli_response = text
        self._append_chat_response(text)
        if getattr(self, '_tts_auto', False):
            self._speak_response(text)

    def _start_turn(self, user_message: str, *, spoken: bool = False) -> None:
        # Auto reasoning-mode selection (toggle on the bottom row controls it)
        try:
            self._maybe_auto_select_reasoning_mode(user_message)
        except Exception as _amx:
            log.debug(f"[GUI] auto reasoning-mode selection failed: {_amx}")

        self._chat_put("user", user_message)

        # ── Agent wizard intercept ──────────────────────────────────────────
        if self._agent_wizard_state is not None:
            self._handle_wizard_input(user_message)
            return
        # ───────────────────────────────────────────────────────────────────

        image_prompt = self._extract_image_prompt_from_chat(user_message)
        if image_prompt:
            self._start_chat_image_request(image_prompt, source_text=user_message)
            return

        # Normal chat input always goes through CognitiveEngine.process().
        # Direct executor dispatch is reserved for explicit Quick Action buttons,
        # otherwise routed commands can bypass agent evidence and final synthesis.

        backend = self._text_backend_ready(notify=False)
        if backend is None:
            # "pause", "volume 40%": the engine runs these with no model, as it does while one loads.
            # With none loaded they were answered "No model is loaded yet" and nothing ran.
            if self._needs_no_model(user_message) and self._run_now(user_message, spoken=spoken, shown=True):
                return
            self._text_backend_ready(notify=True)
            return

        # A prior worker's followthrough tail may still be running — stop it first.
        _prior_thread = getattr(self, "_generate_thread", None)
        if _prior_thread is not None and _prior_thread.is_alive():
            self._request_generation_cancel()
            _prior_thread.join(timeout=2.0)

        self._turn_running = True
        self.is_generating = True
        self._cancel_stream_requested = False
        try:
            from eli.cognition import gguf_inference as _ggi
            _ggi.clear_cancel_generation()
        except Exception:
            log.debug("[GUI] clear_cancel_generation failed", exc_info=True)
        try:
            from eli.cognition import expression_state as _es_think
            _es_think.set_thinking(True)  # face shows a focused "working" look
        except Exception:
            log.debug("[GUI] thinking-state set failed", exc_info=True)
        self.status_signal.emit('Generating')
        self.status_signal.emit('🔄 Generating response...')

        _typed = not spoken
        _conv = self._conversation()
        _conversing = _conv.active
        if _conversing:
            _conv.thinking()

        def generate_worker():
            if _typed:
                try:
                    from eli.kernel.request_context import input_channel_var
                    input_channel_var.set("typed")
                except Exception:
                    log.debug("suppressed exception", exc_info=True)
            _speech = None
            try:
                max_tokens  = self.max_tokens_input.value()
                temperature = self.temperature_input.value()
                reasoning_mode = getattr(self, '_reasoning_mode', 'quick')
                if _conversing:
                    # a conversation's turn takes the fast mode, whatever the picker says
                    from eli.cognition.reasoning_modes import canonical_mode as _cm
                    reasoning_mode = _cm("fast")

                # ── CognitiveEngine-first runtime path ──
                _ce = getattr(self, '_cognitive_engine', None)
                _ce_ok = False
                _orchestrator_ok = False

                if _ce is not None:
                    log.debug("[GUI] PATH1 -> CognitiveEngine.process (orchestrator owned inside CE)")
                    try:
                        result = _ce.process(
                            user_message,
                            stream=True,
                            reasoning_mode=reasoning_mode,
                        )
                        _ce_ok = True
                    except Exception as _ce_err:
                        log.debug(f"[GUI] CognitiveEngine.process failed: {_ce_err}")
                        result = None

                if not _ce_ok:
                    log.debug("[GUI] PATH2 removed -> falling back to direct backend only if CognitiveEngine fails")
                    result = None

                full_tokens = []
                _response_streamed = False
                _storage_handled = False  # CognitiveEngine stores turns internally
                _was_cancelled = False
                try:
                    from eli.kernel.engine import MAIN_REPLY_DONE_SENTINEL as _MAIN_REPLY_DONE
                except Exception:
                    _MAIN_REPLY_DONE = "__MAIN_REPLY_DONE__"

                def _generation_cancelled() -> bool:
                    if getattr(self, "_cancel_stream_requested", False):
                        return True
                    try:
                        from eli.cognition import gguf_inference as _ggi
                        return _ggi.is_cancel_requested()
                    except Exception:
                        return False

                def _ended_why(cancelled: bool) -> str:
                    try:
                        from eli.cognition import gguf_inference as _ggi
                        if _ggi.is_shutting_down():
                            return "ELI is shutting down"
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)
                    if cancelled:
                        return "stopped (Stop or Esc)"
                    return "the engine gave no text (a silent action, or nothing came back)"

                import types as _types

                if (_ce_ok or _orchestrator_ok) and result is not None:
                    if isinstance(result, (_types.GeneratorType,)) or hasattr(result, '__next__'):
                        # ── Streaming CHAT response ──
                        first_token = True
                        for token in result:
                            if _generation_cancelled():
                                _was_cancelled = True
                                break
                            token = str(token or "")
                            if not token:
                                continue
                            if token == _MAIN_REPLY_DONE:
                                # Visible reply done — don't make the user wait on followthrough.
                                self.is_generating = False
                                self.status_signal.emit('Send enabled')
                                self.status_signal.emit('🟢 Ready')
                                _was_cancelled, _speech = self._heard_out(_speech, _generation_cancelled), None
                                if _was_cancelled:
                                    break
                                continue
                            full_tokens.append(token)
                            if _conversing and (_speech is None or _speech.stopped) and _conv.active \
                                    and not _generation_cancelled():
                                _speech = _speech if _speech is not None and not _speech.stopped \
                                    else self._conversation_speech()
                            if _speech is not None and not _speech.stopped:
                                _speech.feed(token)
                            if first_token:
                                self.chat_stream_signal.emit('__STREAM_START__')
                                first_token = False
                            self.chat_stream_signal.emit(token)
                        if _was_cancelled and hasattr(result, "close"):
                            # Closed now, the turn's record says it was stopped and the model is
                            # let go at once, not when this thread's frame is collected.
                            try:
                                result.close()
                            except Exception:
                                log.debug("[GUI] stopped stream did not close cleanly", exc_info=True)
                        if first_token:
                            # Nothing was shown. Do NOT re-call process(): an action would run
                            # twice. A turn stopped before its first word shows it was stopped,
                            # as its history says ("[Generation stopped.]"); it showed nothing.
                            log.debug("[GUI] reply ended before its first word: %s", _ended_why(_was_cancelled))
                            if _was_cancelled:
                                self.chat_stream_signal.emit('__STREAM_CANCELLED__')
                            response = ""
                            _response_streamed = True
                            _storage_handled = True
                        else:
                            if _was_cancelled:
                                self.chat_stream_signal.emit('__STREAM_CANCELLED__')
                            else:
                                self.chat_stream_signal.emit('__STREAM_END__')
                            _response_streamed = True
                            response = ''.join(full_tokens)
                        if _ce_ok:
                            # CognitiveEngine stores turns in its finalization paths.
                            _storage_handled = True
                    elif isinstance(result, dict):
                        # ── Action result or non-streaming CHAT ──
                        try:
                            self._generated_artifact_open_sig.emit(dict(result))
                        except Exception as _artifact_emit_err:
                            log.debug(f"[GUI] generated artifact open signal failed: {_artifact_emit_err}")
                        response = _eli_gui_visible_text(result)
                        if _ce_ok:
                            _storage_handled = True
                    else:
                        response = _eli_gui_visible_text(result)
                else:
                    # ── PATH 3: Direct backend fallback (all pipelines failed) ──
                    memory_context = self._retrieve_relevant_memories(user_message, limit=10)
                    system_prompt  = ELI_SYSTEM_PROMPT + self._get_mode_prefix()
                    if memory_context:
                        system_prompt += "\n\n" + memory_context
                    messages = [{'role': 'system', 'content': system_prompt}]
                    messages.extend(self.conversation_history[-10:])
                    if hasattr(backend, 'chat_stream'):
                        first_token = True
                        for token in backend.chat_stream(
                                messages, max_tokens=max_tokens, temperature=temperature):
                            if _generation_cancelled():
                                _was_cancelled = True
                                break
                            full_tokens.append(token)
                            if first_token:
                                self.chat_stream_signal.emit('__STREAM_START__')
                                first_token = False
                            self.chat_stream_signal.emit(token)
                        if _was_cancelled:
                            self.chat_stream_signal.emit('__STREAM_CANCELLED__')
                        else:
                            self.chat_stream_signal.emit('__STREAM_END__')
                        _response_streamed = True
                        response = ''.join(full_tokens)
                    else:
                        response = backend.chat(
                            messages=messages,
                            max_tokens=max_tokens,
                            temperature=temperature,
                        )

                # The reply is kept as ELI wrote it. Any reply that merely contained "trained on"
                # or "as an ai assistant" was replaced here by a made-up "Empty response from
                # backend" in the history, the saved conversation and what was spoken; persona
                # drift is the engine's output stage's (eli/kernel/stages/output_text.py).
                try:
                    from eli.cognition.reasoning_modes import apply_final_reasoning_contract as _rm_final
                    response = _rm_final(response)
                except Exception:
                    log.debug("suppressed exception", exc_info=True)

                _hist = (
                    (response.rstrip() + "\n\n[Generation stopped.]")
                    if (_was_cancelled and response) else
                    ("[Generation stopped.]" if _was_cancelled else response)
                )
                self.conversation_history.append({'role': 'assistant', 'content': _hist})
                self._last_eli_response = _hist
                self.save_conversation(quiet=True)

                # ── Persist to conversation_turns table (skip if CognitiveEngine stored) ──
                if not _storage_handled:
                    try:
                        # Canonical persistence lives in CognitiveEngine.
                        # GUI direct SQLite fallback disabled to prevent duplicate rows.
                        pass
                    except Exception:
                        log.debug("suppressed exception", exc_info=True)

                if not _response_streamed:
                    self.chat_response_signal.emit(response)
                if _conversing:
                    if _speech is not None:
                        if _was_cancelled:
                            _speech.stop()
                        else:
                            self._finish_speech(_speech)
                    elif not _response_streamed and response and not _was_cancelled:
                        self._speak_through(self._conversation_speech(), response)
                    else:
                        _conv.ended_turn()
                self._last_turn_cancelled = _was_cancelled

                # Note: "no fake actions" follow-through now lives in the engine
                # (_stream_with_followthrough), so it covers every consumer and
                # the appended real result already arrives via the token stream.

                if getattr(self, '_tts_auto', False) and not _conversing:
                    self._speak_response(response)
                self._mem_refresh_sig.emit()
                # Refresh confidence/grounding badge in status bar (via queued signal — worker thread safe)
                try:
                    self._conf_meta_update_sig.emit()
                except Exception:
                    log.debug("suppressed exception", exc_info=True)

            except Exception as e:
                self.chat_response_signal.emit(f"❌ Error: {str(e)}")
                self._log_turn_failure(e)
            finally:
                # a turn that raised mid-reply left its voice unfinished, holding ELI's one voice: what
                # was written of it is heard, and the next reply after it
                if _speech is not None and not _speech.closed:
                    self._finish_speech(_speech)
                self.is_generating = False
                self._cancel_stream_requested = False
                try:
                    from eli.cognition import gguf_inference as _ggi
                    _ggi.clear_cancel_generation()
                except Exception:
                    log.debug("[GUI] clear_cancel_generation failed in finally", exc_info=True)
                try:
                    from eli.cognition import expression_state as _es_think2
                    _es_think2.set_thinking(False)
                except Exception:
                    log.debug("[GUI] thinking-state clear failed", exc_info=True)
                self.status_signal.emit('Send enabled')
                self.status_signal.emit('🟢 Ready')
                self.status_signal.emit('Turn ended')        # last: the next message may go

        self._generate_thread = threading.Thread(target=generate_worker, daemon=True)
        self._generate_thread.start()

    def clear_chat(self):
        reply = QMessageBox.question(
            self,
            "Clear Chat",
            "Are you sure you want to clear the conversation?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.chat_display.clear()
            self.conversation_history = []
            self._conversation_file = None
            self.status_signal.emit("Chat cleared")

    def _load_into_labs_file_chat(self, path: Path) -> bool:
        """Load a file into Labs > File Chat and switch to that tab. Returns True on success."""
        try:
            labs = getattr(self, "_labs_widget", None)
            if labs is None:
                return False
            fc = getattr(labs, "_file_chat_tab", None)
            if fc is None:
                return False
            fc._load_path(str(path))
            # Switch to Labs tab, then to File Chat sub-tab
            self._focus_tab_widget(labs)
            inner = getattr(labs, "_inner_tabs", None)
            if inner is not None:
                idx = inner.indexOf(fc)
                if idx >= 0:
                    inner.setCurrentIndex(idx)
            return True
        except Exception:
            return False

    # Where a turn was said is read from its session id by the one map, eli.world.surfaces. This
    # window's own sessions are never shown twice.

    def _own_session_ids(self) -> set:
        own = {"gui-direct", "voice_direct"}
        own.add(str(getattr(getattr(self, "_cognitive_engine", None), "session_id", "") or ""))
        return {s for s in own if s}

    def _show_turns_from_other_surfaces(self) -> None:
        """Turns said to ELI elsewhere since the last look, shown here with where they were said."""
        import time as _time
        if getattr(self, "_other_turns_seen", None) is None:
            self._other_turns_seen = _time.time()
            return
        if getattr(self, "_streaming", False):
            return
        from eli.memory import get_memory
        rows = get_memory().get_recent_conversation(limit=40, since=self._other_turns_seen) or []
        own = self._own_session_ids()
        newest = self._other_turns_seen
        for row in rows:
            when = float(row.get("timestamp") or 0.0)
            session = str(row.get("session_id") or "")
            content = " ".join(str(row.get("content") or "").split())
            if when <= self._other_turns_seen or session in own or not content:
                continue
            newest = max(newest, when)
            from eli.world.surfaces import where as _where_said
            where = _where_said(session) or "elsewhere"
            who = "you" if str(row.get("role") or "") == "user" else "ELI"
            self.chat_response_signal.emit(f"🗨️ {who} ({where}, {_time.strftime('%H:%M', _time.localtime(when))}): {content}")
        self._other_turns_seen = newest

    @staticmethod
    def _new_block(cursor) -> None:
        """A new paragraph at the cursor, outside any list, quote or indent the text before it is in. A
        reply laid out as a bulleted list left its last block in the list, and every block after it
        took that block's format: each later message, the user's too, came out as a bullet."""
        from PySide6.QtGui import QTextBlockFormat
        cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())

    def _append_chat_response(self, text: str):
        """Handle streamed tokens and complete responses (always on GUI thread)."""
        _ELI_HEADER_COLOR = "#22d3ee"   # nordic blue for ELI's name
        _ELI_BODY_COLOR   = "#dbeafe"   # light grey for ELI's response text

        if text == "__STREAM_START__":
            self._stream_buffer = []
            self._streaming = True
            ts = datetime.now().strftime("%H:%M:%S")
            cursor = self.chat_display.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self._new_block(cursor)
            header_fmt = QTextCharFormat()
            header_fmt.setFontWeight(QFont.Weight.Bold)
            header_fmt.setForeground(QColor(_ELI_HEADER_COLOR))
            cursor.setCharFormat(header_fmt)
            cursor.insertText(f"🤖 ELI [{ts}]:")
            self._new_block(cursor)
            body_fmt = QTextCharFormat()
            body_fmt.setFontWeight(QFont.Weight.Normal)
            body_fmt.setForeground(QColor(_ELI_BODY_COLOR))
            cursor.setCharFormat(body_fmt)
            self.chat_display.setTextCursor(cursor)
            self._stream_body_start = cursor.position()
            return

        if text == "__STREAM_END__":
            if not getattr(self, "_streaming", False):
                return                      # nothing was opened (a reply with no words)
            self._streaming = False
            self._stream_buffer = []
            self._render_rich_reply(getattr(self, "_stream_body_start", None), _ELI_BODY_COLOR)
            cursor = self.chat_display.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            self._new_block(cursor)
            self.chat_display.setTextCursor(cursor)
            self.chat_display.ensureCursorVisible()
            return

        if text == "__STREAM_CANCELLED__":
            if not getattr(self, "_streaming", False):
                # Stopped before its first word: ELI's line is drawn so the stop shows under it.
                self._append_chat_response("__STREAM_START__")
            self._streaming = False
            self._stream_buffer = []
            cursor = self.chat_display.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            stop_fmt = QTextCharFormat()
            stop_fmt.setFontWeight(QFont.Weight.Normal)
            stop_fmt.setForeground(QColor("#ff5d73"))
            cursor.setCharFormat(stop_fmt)
            cursor.insertText("\n[Generation stopped.]")
            self._new_block(cursor)
            self.chat_display.setTextCursor(cursor)
            self.chat_display.ensureCursorVisible()
            return

        if getattr(self, "_streaming", False):
            # Append token using the body colour format
            cursor = self.chat_display.textCursor()
            cursor.movePosition(cursor.MoveOperation.End)
            body_fmt = QTextCharFormat()
            body_fmt.setFontWeight(QFont.Weight.Normal)
            body_fmt.setForeground(QColor(_ELI_BODY_COLOR))
            cursor.setCharFormat(body_fmt)
            self.chat_display.setTextCursor(cursor)
            self.chat_display.insertPlainText(text)
            self.chat_display.ensureCursorVisible()
            return

        # ── Non-streamed complete response ───────────────────────────────────
        # Pre-process: extract user-visible text from any stray dict blobs
        # before display so raw Python repr never reaches the chat widget.
        _r = text
        _r_stripped = _r.strip()
        if _r_stripped.startswith("\u26a1 {") or _r_stripped.startswith("{'") or _r_stripped.startswith("{\""):
            try:
                import ast as _ast, re as _re2
                _blob = _re2.sub(r"^\u26a1\s*", "", _r_stripped)
                _data = _ast.literal_eval(_blob)
                if isinstance(_data, dict):
                    if _data.get("ok") and "results" in _data:
                        _rs = _data["results"]
                        _r = "\U0001f4cb " + " | ".join(r["text"] for r in _rs[:3]) if _rs else "\U0001f4cb No memories found."
                    else:
                        # Any other result dict \u2014 extract the user-visible field
                        _r = (
                            _data.get("response") or _data.get("content")
                            or _data.get("text") or _data.get("message")
                            or _data.get("result") or _data.get("answer")
                            or _data.get("output") or _r
                        )
                        if not isinstance(_r, str):
                            _r = str(_r)
            except Exception:
                log.debug("suppressed exception", exc_info=True)

        ts = datetime.now().strftime("%H:%M:%S")
        cursor = self.chat_display.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._new_block(cursor)
        header_fmt = QTextCharFormat()
        header_fmt.setFontWeight(QFont.Weight.Bold)
        header_fmt.setForeground(QColor(_ELI_HEADER_COLOR))
        cursor.setCharFormat(header_fmt)
        cursor.insertText(f"🤖 ELI [{ts}]:")
        self._new_block(cursor)
        body_fmt = QTextCharFormat()
        body_fmt.setFontWeight(QFont.Weight.Normal)
        body_fmt.setForeground(QColor(_ELI_BODY_COLOR))
        cursor.setCharFormat(body_fmt)
        _start = cursor.position()
        cursor.insertText(_r)
        self._render_rich_reply(_start, _ELI_BODY_COLOR)
        cursor = self.chat_display.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self._new_block(cursor)
        self.chat_display.setTextCursor(cursor)
        self.chat_display.ensureCursorVisible()

    def _render_rich_reply(self, start, color: str) -> None:
        """A finished reply from `start` to the end, with its Markdown and formulas laid out
        (the reply streams in as plain text: "**bold**" and "$\\phi$" showed as typed)."""
        if start is None:
            return
        try:
            from eli.runtime.rich_document import has_markup, put_html, to_html
            cursor = self.chat_display.textCursor()
            cursor.setPosition(int(start))
            cursor.movePosition(cursor.MoveOperation.End, cursor.MoveMode.KeepAnchor)
            text = cursor.selectedText().replace("\u2029", "\n")
            if not has_markup(text):
                return
            body, images = to_html(text, color=color, font=self.chat_display.font(),
                                   scale=self.chat_display.devicePixelRatioF())
            cursor.removeSelectedText()
            put_html(self.chat_display.document(), f'<div style="color:{color}">{body}</div>', images, cursor)
        except Exception:
            log.debug("reply left as plain text", exc_info=True)
