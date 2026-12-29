"""The user's own speech server: any voice or speech recognition model it runs is one of ELI's choices, and ELI's own stand in when
it does not answer. The server is a real one on this machine (tests/_a_speech_server.py)."""
import json

import numpy as np
import pytest

from eli.core.runtime_settings import update_settings
from eli.integrations import speech_server
from eli.perception import local_whisper_stt, tts_router
from eli.perception.audio_samples import SPEECH_RATE, pcm_wav_mono
from tests._a_speech_server import HEARS, RATE, SPEAKS, VOICE, ASpeechServer, tone


@pytest.fixture
def served(monkeypatch):
    """ASpeechServer set up as the user's own; every server made is closed and the settings are put back."""
    made = []

    def serve(lists="by model", **settings):
        server = ASpeechServer(lists)
        made.append(server)
        update_settings(speech_server=server.address, **settings)
        return server
    for name in ("ELI_WHISPER_MODEL", "ELI_TTS_VOICE", "ELI_PIPER_VOICE"):
        monkeypatch.delenv(name, raising=False)
    yield serve
    update_settings(speech_server="", stt_model="", tts_voice="")
    speech_server.look()
    for server in made:
        server.close()


@pytest.mark.parametrize("lists,voice", [("by model", f"own:{VOICE}@{SPEAKS}"), ("voices", f"own:{VOICE}@{SPEAKS}"),
                                         ("names only", f"own:{VOICE}"), ("models only", f"own:alloy@{SPEAKS}")])
def test_its_voices_join_elis_whatever_way_it_lists_them(served, lists, voice):
    served(lists)
    assert speech_server.look()["voices"] == [voice]
    assert voice in tts_router.list_voices()
    assert tts_router.voice_availability(voice)["ok"]
    assert tts_router.resolve_voice_id(tts_router.voice_display_name(voice)) == voice
    assert speech_server.hearing_models() == ([f"own:{HEARS}"] if lists == "by model" else [f"own:{SPEAKS}"] if lists == "models only" else [])


def test_a_reply_is_spoken_by_the_voice_chosen(served):
    server = served(tts_voice=f"own:{VOICE}@{SPEAKS}")
    samples, rate = tts_router.render_samples("Good morning.")
    assert rate == RATE and abs(samples.size - tone().size) <= 1
    asked = json.loads(server.bodies("/v1/audio/speech")[-1])
    assert (asked["voice"], asked["model"], asked["input"]) == (VOICE, SPEAKS, "Good morning.")
    assert not tts_router.neural_fallback_state()["active"]
    assert tts_router.available_backends()["engine"] == "server"


def test_a_sound_sent_as_it_is_made_is_heard_whole(served):
    """Kokoro-FastAPI and others send the WAV while they speak, with no length in it."""
    server = served()
    whole = speech_server.speak("Good morning.", f"own:{VOICE}@{SPEAKS}")
    server.sound = whole[:4] + b"\xff\xff\xff\xff" + whole[8:40] + b"\xff\xff\xff\xff" + whole[44:]
    samples, rate = pcm_wav_mono(speech_server.speak("Good morning.", f"own:{VOICE}@{SPEAKS}"))
    assert rate == RATE and abs(samples.size - tone().size) <= 1


def test_what_is_said_is_heard_by_the_model_chosen(served):
    server = served(stt_model=f"own:{HEARS}")
    said = np.interp(np.linspace(0, tone().size, SPEECH_RATE // 2, endpoint=False), np.arange(tone().size), tone()).astype("float32")
    assert local_whisper_stt._transcribe_with_fallback(said, "en") == "open the harbour plans."
    assert local_whisper_stt.heard_clearly("open the harbour plans.")
    form = server.bodies("/v1/audio/transcriptions")[-1]
    assert f'name="model"\r\n\r\n{HEARS}\r\n'.encode() in form and b'name="language"\r\n\r\nen\r\n' in form
    samples, rate = pcm_wav_mono(form[form.index(b"RIFF"):form.rindex(b"\r\n--")])
    assert rate == SPEECH_RATE and np.allclose(samples, said, atol=1e-3)
    assert local_whisper_stt._MODEL is None and local_whisper_stt.whisper_status()["own_server"] == f"own:{HEARS}"


def test_elis_own_stand_in_when_it_does_not_answer(served, caplog):
    server = served(tts_voice=f"own:{VOICE}@{SPEAKS}", stt_model=f"own:{HEARS}")
    speech_server.look()
    server.close()
    tts_router.render_samples("Good morning.")
    state = tts_router.neural_fallback_state()
    assert state["active"] and server.address in state["reason"]
    assert local_whisper_stt._model_settings()[0].endswith("small.en")
    assert speech_server.hear(tone(), RATE, f"own:{HEARS}") is None and server.address in speech_server.last_error()
    speech_server.look()
    assert not tts_router.voice_availability(f"own:{VOICE}@{SPEAKS}")["ok"]


def test_nothing_is_asked_until_an_address_is_saved(served):
    server = served()
    update_settings(speech_server="")
    server.asked.clear()
    assert speech_server.voices() == [] and speech_server.hearing_models() == []
    tts_router.list_voices()
    assert server.asked == [] and local_whisper_stt._by_own_server() == ""


def test_an_address_outside_is_refused_while_net_is_off(served, monkeypatch):
    from eli.core import netguard
    netguard.install_socket_guard()
    monkeypatch.setenv("ELI_OFFLINE", "1")
    assert netguard.should_block_network()
    update_settings(speech_server="http://93.184.216.34:8880")
    assert speech_server.look() == {"voices": [], "hears": []}
    assert "offline" in speech_server.last_error()


def test_the_models_page_finds_it_and_offers_its_recognition_models(served):
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import QEventLoop, QTimer
    from eli.gui.panels.model_jobs import ModelJobs
    app = widgets.QApplication.instance() or widgets.QApplication([])
    server = served()

    def card(layout, _title):
        form = widgets.QFormLayout()
        layout.addLayout(form)
        return form
    panel = ModelJobs(card, widgets.QLabel)
    panel.load({})
    panel.server_address.setText(server.address)
    panel._find_speech_server()
    waiting = QEventLoop()
    panel._looking.finished.connect(waiting.quit)
    QTimer.singleShot(10_000, waiting.quit)
    waiting.exec()
    app.processEvents()
    assert panel.server_note.text().startswith("1 voice(s)")
    panel.stt_combo.setCurrentIndex(panel.stt_combo.findData(f"own:{HEARS}"))
    chosen = panel.chosen()
    assert (chosen["stt_model"], chosen["speech_server"]) == (f"own:{HEARS}", server.address)
    panel.deleteLater()
