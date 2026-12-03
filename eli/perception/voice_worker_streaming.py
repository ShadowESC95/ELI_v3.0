#!/usr/bin/env python3
"""Stream-aware voice worker for ELI."""

from __future__ import annotations

import threading
from typing import Optional

from eli.perception.tts_router import speak_if_enabled

class VoiceWorker:
    def __init__(self):
        self._lock = threading.Lock()
        self._active = False
        self._current_thread: Optional[threading.Thread] = None

    def speak(self, text: str):
        with self._lock:
            self._active = True
            t = threading.Thread(target=self._run, args=(text,), daemon=True)
            self._current_thread = t
        t.start()

    def _run(self, text: str):
        # Read the flag once under the lock: an interrupt() after this lets the running speak finish (non-blocking TTS); the flag is reset at the end.
        with self._lock:
            active = self._active
        if active:
            speak_if_enabled(text, enabled=True)
        with self._lock:
            self._active = False

    def interrupt(self):
        with self._lock:
            self._active = False
