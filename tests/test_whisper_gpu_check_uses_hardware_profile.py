"""Whisper's GPU is read from the one per-card telemetry, never its own nvidia-smi call.

It used to shell out to nvidia-smi directly with no fallback: a broken driver (NVML version
mismatch, a transient hiccup) read as "no GPU", forcing faster-whisper onto the CPU on a machine with
a perfectly good NVIDIA card; then it read detect_hardware()'s total, which on a multi-GPU machine is
every card's memory summed. It now takes CUDA device 0 from get_live_gpu_telemetry, which has the
fallbacks and lists each card.

NVIDIA only on purpose: ctranslate2 has no ROCm, Vulkan or Metal backend, so AMD, Intel, Apple and
Qualcomm machines keep whisper on the CPU whatever their memory.
"""
import eli.perception.local_whisper_stt as stt


def _cards(monkeypatch, *cards):
    monkeypatch.setattr("eli.core.hardware_profile.get_live_gpu_telemetry",
                        lambda: {"ok": bool(cards), "devices": [dict(c) for c in cards]})


def test_the_first_nvidia_card_is_whisper_s(monkeypatch):
    _cards(monkeypatch, {"index": 0, "name": "AMD Radeon RX 7900 XTX", "vendor": "amd", "total_mb": 24576},
           {"index": 1, "name": "RTX A", "vendor": "nvidia", "total_mb": 8192},
           {"index": 2, "name": "RTX B", "vendor": "nvidia", "total_mb": 16384})
    assert stt._whisper_card()["name"] == "RTX A"


def test_other_makers_cards_are_not_offered_to_ctranslate2(monkeypatch):
    _cards(monkeypatch, {"index": 0, "name": "AMD Radeon RX 7900 XTX", "vendor": "amd", "total_mb": 24576})
    assert stt._whisper_card() is None


def test_no_gpu_means_no_card(monkeypatch):
    _cards(monkeypatch)
    assert stt._whisper_card() is None


def test_a_cuda_card_found_only_by_llama_cpp_is_named_nvidia():
    """llama.cpp's device list used to give every card an empty maker."""
    from eli.core.hardware_profile import _vendor_of
    assert _vendor_of("Some Card", "CUDA0") == "nvidia"
    assert _vendor_of("AMD Radeon RX 7900 XTX", "Vulkan0") == "amd"
    assert _vendor_of("Apple M3 Max", "MTL0") == "apple"
    assert _vendor_of("Unknown", "Vulkan0") == ""


# ── what faster-whisper is given ─────────────────────────────────────────────

def test_a_recording_reaches_faster_whisper_as_16_khz_samples_not_a_file(tmp_path, monkeypatch):
    """faster-whisper opens a file with PyAV, and PyAV 18 refused the argument faster-whisper
    1.2.1 passes: every transcription in the 2.5.11 packaged app failed. Handed samples, it
    opens nothing."""
    import wave
    import numpy as np
    path = tmp_path / "said.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(44100)
        f.writeframes(np.full(2 * 44100, 1000, dtype="<i2").tobytes())
    seen = {}

    class _Model:
        def transcribe(self, audio, **kw):
            seen["audio"] = audio
            return iter([type("S", (), {"text": " Open Spotify."})()]), None

    monkeypatch.setattr(stt, "_HINTS_STARTED", True)      # no search of this machine's apps from a test
    assert stt._do_transcribe(_Model(), str(path), "en") == "open spotify."
    audio = seen["audio"]
    assert isinstance(audio, np.ndarray) and audio.dtype == np.float32 and abs(len(audio) - 16000) <= 2
    assert abs(float(audio.mean()) - 1000 / 32768) < 1e-3, "the two channels are averaged, not run end to end"


def test_a_file_libsndfile_cannot_read_goes_to_the_system_s_ffmpeg_never_to_pyav(tmp_path, monkeypatch):
    """A file soundfile could not read was handed to faster-whisper, which opened it with PyAV; no
    release carries PyAV (its FFmpeg holds x264, under the GPL). The system's ffmpeg program decodes it
    when there is one, and without one the error names the file and what would read it."""
    import subprocess
    import numpy as np
    from eli.perception import audio_samples
    odd = tmp_path / "talk.m4a"
    odd.write_bytes(b"not a wav")
    ran = []

    def ffmpeg(cmd, capture_output, check):
        ran.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, np.full(800, 0.25, dtype="<f4").tobytes(), b"")

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None)
    monkeypatch.setattr(subprocess, "run", ffmpeg)
    samples = stt._audio_for_whisper(odd)
    assert ran and ran[0][ran[0].index("-ar") + 1] == str(audio_samples.SPEECH_RATE) and str(odd) in ran[0]
    assert samples.dtype == np.float32 and len(samples) == 800 and float(samples[0]) == 0.25
    monkeypatch.setattr("shutil.which", lambda name: None)
    try:
        stt._audio_for_whisper(odd)
    except ValueError as e:
        assert "talk.m4a" in str(e) and "ffmpeg" in str(e)
    else:
        raise AssertionError("an unreadable file was not refused")


def test_hints_reach_the_decoder_and_an_unsure_decode_is_marked(tmp_path, monkeypatch):
    """"open spotify" in a noisy room came out as "old thing spot employee" and was answered as chat."""
    import wave
    import numpy as np
    path = tmp_path / "said.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(16000)
        f.writeframes(np.zeros(16000, dtype="<i2").tobytes())
    seen = {}

    def model(logprob):
        class _Model:
            def transcribe(self, audio, *, language=None, beam_size=5, vad_filter=False, hotwords=None,
                           condition_on_previous_text=True, without_timestamps=False,
                           log_prob_threshold=-1.0, no_speech_threshold=0.6):
                seen["hotwords"] = hotwords
                return iter([type("S", (), {"text": " old thing spot employee", "avg_logprob": logprob,
                                            "no_speech_prob": 0.1})()]), None
        return _Model()

    monkeypatch.setattr(stt, "_HINTS_STARTED", True)
    monkeypatch.setattr(stt, "_HINTS", ["computer", "Spotify"])
    assert stt._do_transcribe(model(-1.6), str(path), "en") == "old thing spot employee"
    assert seen["hotwords"] == "computer Spotify"
    assert not stt.heard_clearly("old thing spot employee")
    stt._do_transcribe(model(-0.2), str(path), "en")
    assert stt.heard_clearly("old thing spot employee")


def test_the_hints_are_the_apps_the_person_has_named(monkeypatch):
    """Every name offered is one Whisper can hear in noise: only the ones the person uses."""
    import types
    import eli.memory.memory as memory
    import eli.perception.audio_stt as audio_stt
    import eli.system.portable_app_control as apps
    monkeypatch.setattr(audio_stt, "WAKE_WORDS", ["computer"])
    monkeypatch.setattr(apps, "iter_installed_apps", lambda: [apps.AppCandidate("Spotify"), apps.AppCandidate("Calculator")])
    said = {"Spotify": [{"content": "open spotify please"}],
            "Calculator": [{"content": "the scientific calculators were cheap"}],
            "Ocean World Explorer": [{"content": "the world is big"}]}
    monkeypatch.setattr(apps, "iter_installed_apps", lambda: [apps.AppCandidate(n) for n in said])
    monkeypatch.setattr(memory, "get_memory", lambda *a, **k: types.SimpleNamespace(
        search_conversations=lambda name, limit=10, match_all=False: said.get(name, [])))
    monkeypatch.setattr(stt, "_HINTS", [])
    stt._gather_hints()
    assert stt._HINTS == ["computer", "Spotify"], "only an app named whole, not a word of it or inside a word"


def test_the_hints_are_gathered_when_the_start_menu_cannot_be_listed_in_time(monkeypatch, tmp_path):
    """A cold PowerShell past its limit raised TimeoutExpired, which the hints thread did not catch:
    it died, and the wake words were never offered either."""
    import subprocess
    import types
    import eli.memory.memory as memory
    import eli.perception.audio_stt as audio_stt
    import eli.system.portable_app_control as apps

    def run(args, timeout=None, **kwargs):
        raise subprocess.TimeoutExpired(args, timeout)

    monkeypatch.setattr(audio_stt, "WAKE_WORDS", ["computer"])
    monkeypatch.setattr(apps, "_timings_file", lambda: tmp_path / "app_timings.json")
    monkeypatch.setattr(apps, "_system", lambda: "windows")
    monkeypatch.setattr(apps.shutil, "which", lambda c, *a, **k: "powershell.exe" if c == "powershell" else None)
    monkeypatch.setattr(apps, "subprocess", types.SimpleNamespace(
        run=run, PIPE=subprocess.PIPE, TimeoutExpired=subprocess.TimeoutExpired,
        CompletedProcess=subprocess.CompletedProcess))
    monkeypatch.setattr(memory, "get_memory", lambda *a, **k: types.SimpleNamespace(
        search_conversations=lambda name, limit=10, match_all=False: []))
    monkeypatch.setattr(stt, "_HINTS", [])
    stt._gather_hints()
    assert stt._HINTS == ["computer"]


# ── a load that cannot happen is reported, not left "loading" ────────────────

def _reset_model_state(monkeypatch):
    monkeypatch.setattr(stt, "_MODEL", None)
    monkeypatch.setattr(stt, "_MODEL_KEY", None)
    monkeypatch.setattr(stt, "_MODEL_LOADING", False)
    monkeypatch.setattr(stt, "_LOAD_ERROR", "", raising=False)


def test_an_offline_install_without_the_model_fails_each_time_at_once(tmp_path, monkeypatch):
    """The import and the offline-cache check sat before the try that resets the flags: after one
    failure whisper read as "loading" for good and every later utterance waited five minutes. The
    speech library is a stand-in here (its model is never made): a CI runner does not install it."""
    import sys
    import types
    import pytest
    library = types.ModuleType("faster_whisper")
    library.WhisperModel = lambda *a, **k: pytest.fail("no model is made without its weights")
    monkeypatch.setitem(sys.modules, "faster_whisper", library)
    _reset_model_state(monkeypatch)
    monkeypatch.setattr(stt, "_model_settings", lambda: ("small.en", str(tmp_path), "cpu", "int8", True))
    monkeypatch.setattr(stt, "whisper_cache_ready", lambda *_a, **_k: False)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            stt.get_model()
        assert stt._MODEL_LOADING is False, "whisper is left 'loading' after a load that failed"
    assert "small.en is not on this computer" in stt._LOAD_ERROR and "Download models" in stt._LOAD_ERROR


def test_a_live_recording_is_handed_over_from_memory(monkeypatch):
    """Each utterance was written to a temporary WAV and reopened by name while open, which Windows
    refuses: voice input there returned "" for every utterance. The samples are in memory already."""
    import numpy as np
    import tempfile
    _reset_model_state(monkeypatch)
    seen = {}

    class _Model:
        def transcribe(self, audio, **kw):
            seen["audio"] = audio
            return iter([type("S", (), {"text": " Pause."})()]), None

    class _AudioData:                        # what speech_recognition hands over
        def get_raw_data(self, convert_rate=None, convert_width=None):
            assert convert_rate == 16000 and convert_width == 2
            return np.full(1600, 2000, dtype="<i2").tobytes()

        def get_wav_data(self, convert_rate=None, convert_width=None):
            return b"RIFF" + self.get_raw_data(convert_rate, convert_width)

    def _no_temp_files(*_a, **_k):
        raise PermissionError("a temporary file cannot be reopened by name while open (Windows)")

    monkeypatch.setattr(tempfile, "NamedTemporaryFile", _no_temp_files)
    monkeypatch.setattr(stt, "get_model", lambda: _Model())
    monkeypatch.setattr(stt, "_HINTS_STARTED", True)
    assert stt.transcribe_speech_recognition_audio(_AudioData()) == "pause."
    audio = seen["audio"]
    assert isinstance(audio, np.ndarray) and audio.dtype == np.float32 and len(audio) == 1600
    assert abs(float(audio.mean()) - 2000 / 32768) < 1e-6


def test_speech_that_cannot_be_turned_into_words_is_said_once_for_each_reason(tmp_path, monkeypatch, caplog):
    """A failed transcription was logged at debug and came back empty: on Windows the level meter moved and nothing
    said was acted on, and nothing said why. Here it fails for real: an offline install without its model."""
    import logging
    import numpy as np
    import speech_recognition as sr
    from eli.perception.audio_stt import ELIAudioSTT
    _reset_model_state(monkeypatch)
    monkeypatch.setenv("ELI_WHISPER_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("ELI_WHISPER_LOCAL_ONLY", "1")
    listener, told = ELIAudioSTT(), []
    listener.on_unheard = told.append
    said = sr.AudioData(np.full(16000, 2000, dtype="<i2").tobytes(), 16000, 2)
    with caplog.at_level(logging.WARNING, logger="eli.perception.audio_stt"):
        assert listener._recognize(said) == "" and listener._recognize(said) == ""
    assert len(told) == 1 and told[0], "the window is told once, with the reason"
    assert [r.getMessage() for r in caplog.records if "could not be turned into words" in r.getMessage()] == [
        f"[STT] what was said could not be turned into words: {told[0]}"]


def test_whisper_needs_its_gpu_libraries_to_load_before_it_is_put_on_the_card():
    """ELI's builds carry no cuDNN: whisper loaded on an NVIDIA card there and failed at its first transcription.
    What cannot be loaded is named; real libraries, found as the system's loader finds them."""
    import sys
    import pytest
    if sys.platform != "linux":
        pytest.skip("the names of the C library and a missing one are Linux names")
    stt._LIBRARIES_MISSING.clear()
    assert stt._libraries_missing(("libc.so.6",)) == ""
    assert stt._libraries_missing(("libc.so.6", "libnot-a-library.so.1")) == "libnot-a-library.so.1"
    assert set(stt._CUDA_LIBRARIES) >= {"win32", "linux"}


def test_a_speech_model_here_is_licensed_and_chosen_and_a_wrong_name_is_refused(tmp_path, monkeypatch):
    """The model lists download a speech model with download_speech_model (a packaged install never had one, and the
    microphone was heard and never understood): one already here is not fetched again, gets its licence beside it and
    becomes the model ELI hears with; a name faster-whisper does not know is refused before anything goes online."""
    from tests._state_env import state_env
    from eli.core.runtime_settings import load_settings
    from eli.runtime.model_licences import licence_file
    for name, value in state_env(tmp_path / "state").items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ELI_SETTINGS_FILE", str(tmp_path / "settings.json"))
    monkeypatch.delenv("ELI_WHISPER_MODEL", raising=False)
    whisper = tmp_path / "whisper"
    snapshot = whisper / stt._whisper_hub_dir("tiny") / "snapshots" / "a"
    snapshot.mkdir(parents=True)
    (snapshot / "model.bin").write_bytes(b"weights")
    monkeypatch.setenv("ELI_WHISPER_MODEL_DIR", str(whisper))
    assert stt.download_speech_model("tiny") == {"ok": True, "name": "tiny", "already_present": True}
    assert (whisper / licence_file("faster-whisper")).is_file()
    assert load_settings()["stt_model"] == "tiny"
    refused = stt.download_speech_model("no-such-model")
    assert not refused["ok"] and "no-such-model" in refused["error"]
    assert load_settings()["stt_model"] == "tiny"
