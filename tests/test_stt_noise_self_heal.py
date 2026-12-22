"""The microphone's speech gate follows the room, and ELI hears its owner over its own music.

The failure first guarded here: when the room's noise floor sat ABOVE the energy threshold, the
phrase detector could never observe the silence it needs to END a phrase. Every cycle ran to the
phrase cap, captured seconds of noise, transcribed to nothing, and repeated — the microphone was
functionally dead and nothing anywhere said so. Measured on a real machine: speaker bleed from
music lifted the mic from 456 RMS to 7924, putting 85% of frames over the fixed 1200 threshold.

A self-heal raised the gate after three such captures and walked it back after ten quiet ones,
beside a recalibration every 60 silent cycles and a fixed start. The gate is now the room's own
level (eli/perception/noise_floor.py), measured from every chunk the microphone delivers: the
median plus Z robust deviations of the room's log level over its last LEARN_S, without the words
the owner said to ELI or ELI's own voice in it.
"""
import math
import types

import numpy as np
import pytest

from eli.perception import audio_stt
from eli.perception.noise_floor import NoiseFloor
from tests import _audio_fixtures as fx

_CHUNK = 1024                       # the listener's capture chunk at 16 kHz: 64 ms
_CHUNK_S = _CHUNK / fx.SR
_PHRASE_CHUNKS = math.ceil(0.2 / _CHUNK_S)       # SpeechRecognition's phrase_threshold, 0.2 s


def _chunk_rms(x):
    n = len(x) // _CHUNK
    return np.sqrt(np.mean(x[: n * _CHUNK].reshape(n, _CHUNK) ** 2, axis=1))


def _hear(floor, x, t0=0.0, *, own=False):
    """Every chunk of `x` (16-bit units) into the tracker, as the mic reader hands them over; the gate
    the listener would have applied at each chunk."""
    gates = []
    for i, rms in enumerate(_chunk_rms(x)):
        floor.push(rms, _CHUNK_S, t0 + (i + 1) * _CHUNK_S, own_voice=own, samples=_CHUNK)
        gates.append(floor.threshold(0.35) or 1200.0)
    return np.array(gates)


_GAP_CHUNKS = math.ceil(0.5 / _CHUNK_S)          # the silence that ends a phrase, ELI_STT_SHORT_PAUSE


def _phrase_starts(levels, gates):
    """Phrases SpeechRecognition would have kept: begun on a chunk over the gate, ended by a silence
    longer than the end-of-phrase pause, with a phrase's worth of chunks over the gate in them."""
    starts, loud, quiet, counted, open_ = 0, 0, 0, False, False
    for lv, g in zip(levels, gates):
        if lv > g:
            open_, loud, quiet = True, loud + 1, 0
            if loud >= _PHRASE_CHUNKS and not counted:
                starts, counted = starts + 1, True
        elif open_:
            quiet += 1
            if quiet > _GAP_CHUNKS:
                open_, loud, quiet, counted = False, 0, 0, False
    return starts


def test_the_gate_rises_above_the_music_the_mic_hears():
    """The incident's numbers: the mic at 456 RMS in a quiet room, then music's bleed at 7924."""
    floor = NoiseFloor()
    rng = np.random.default_rng(0)
    _hear(floor, rng.standard_normal(fx.SR * 12) * 456)
    quiet_gate = floor.threshold()
    bleed = fx.int16_rms(fx.through_the_room(fx.music(40.0, 1), 1), 7924)
    gates = _hear(floor, bleed, 12.0)
    assert floor.threshold() > 7924 > quiet_gate
    after = int(12 / _CHUNK_S)            # once the music has filled the room's history
    starts = _phrase_starts(_chunk_rms(bleed)[after:], gates[after:])
    assert starts <= 2, f"{starts} phrases started on music alone in {40 - 12:.0f} s"


def test_the_gate_comes_back_down_when_the_room_goes_quiet():
    floor = NoiseFloor()
    rng = np.random.default_rng(1)
    _hear(floor, rng.standard_normal(fx.SR * 12) * 456)
    quiet_gate = floor.threshold()
    _hear(floor, fx.int16_rms(fx.music(20.0, 2), 7924), 12.0)
    _hear(floor, rng.standard_normal(fx.SR * 14) * 456, 32.0)
    assert floor.threshold() == pytest.approx(quiet_gate, rel=0.25)
    assert not floor.louder_than_usual()


def test_a_level_just_above_the_gate_does_not_ratchet_it_up():
    """A steady room a little louder than before moves the gate to it, once, and no further."""
    floor = NoiseFloor()
    rng = np.random.default_rng(2)
    _hear(floor, rng.standard_normal(fx.SR * 12) * 456)
    gates = _hear(floor, rng.standard_normal(fx.SR * 30) * 600, 12.0)
    assert gates[-1] == pytest.approx(gates[-int(5 / _CHUNK_S)], rel=0.05)


def test_the_owners_words_and_elis_voice_are_not_the_room():
    floor = NoiseFloor()
    rng = np.random.default_rng(3)
    _hear(floor, rng.standard_normal(fx.SR * 12) * 300)
    gate = floor.threshold()
    talk = fx.int16_rms(fx.voice(rng, 6.0, 118.0, (0.15, 0.25)), 3000)
    _hear(floor, talk, 12.0)
    floor.mark_speech(12.0, 18.0)                       # the listener took it as the owner's words
    _hear(floor, fx.int16_rms(fx.voice(rng, 6.0, 190.0, (0.12, 0.2)), 3000), 18.0, own=True)   # ELI
    assert floor.threshold() == pytest.approx(gate, rel=0.1)
    assert floor.level() > gate


def test_before_the_room_is_heard_the_configured_start_holds_and_a_hand_set_gate_is_kept(monkeypatch):
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    stt.recognizer = types.SimpleNamespace(energy_threshold=1200.0, non_speaking_duration=0.35)
    stt._floor, stt._gate_manual = NoiseFloor(), None
    assert stt._apply_gate() == 1200.0
    _hear(stt._floor, np.random.default_rng(4).standard_normal(fx.SR * 2) * 200)
    assert stt._apply_gate() < 1200.0
    stt.set_sensitivity(False, 2500)
    assert stt._apply_gate() == 2500.0 and stt.level_meter()["manual"] == 2500.0
    stt.set_sensitivity(True)
    assert stt._apply_gate() < 1200.0
    monkeypatch.setenv("ELI_STT_SENSITIVITY", "manual")
    monkeypatch.setenv("ELI_STT_ENERGY_THRESHOLD", "1800")
    assert audio_stt._manual_gate() == 1800.0
    monkeypatch.setenv("ELI_STT_SENSITIVITY", "auto")
    assert audio_stt._manual_gate() is None


@pytest.mark.parametrize("manual", [None, 2500.0])
def test_the_mic_check_says_how_the_gate_is_set(manual, caplog):
    """It printed "threshold=1200" while the gate was automatic: the configured start, which holds
    only until the room has been heard."""
    import logging

    class _Source:
        CHUNK, SAMPLE_WIDTH, SAMPLE_RATE = 1024, 2, 48000
        stream = types.SimpleNamespace(read=lambda n: (np.full(n, 900, dtype="<i2")).tobytes())

    class _Mic:
        device_index = 3

        def __enter__(self):
            return _Source()

        def __exit__(self, *a):
            return False
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    stt.recognizer = types.SimpleNamespace(energy_threshold=manual or 1200.0)
    stt.microphone, stt._gate_manual = _Mic(), manual
    with caplog.at_level(logging.INFO, logger=audio_stt.log.name):
        stt._verify_mic_delivers_audio()
    line = next(r.getMessage() for r in caplog.records if "Mic verify" in r.getMessage())
    assert "threshold=" not in line
    assert ("gate=2500 (set by hand)" in line) if manual else ("gate=automatic" in line and "1200 until then" in line)


# Each room's level at the mic (16-bit RMS); the owner speaks 6 and 12 dB louder than the room.
_ROOMS = {
    "quiet room": (lambda s: np.random.default_rng(s).standard_normal(fx.SR * 60), 120),
    "fan": (lambda s: fx.fan(60.0, s), 600),
    "television": (lambda s: fx.through_the_room(fx.television(60.0, s), s), 1500),
    "music": (lambda s: fx.through_the_room(fx.music(60.0, s), s), 7924),
}
def _room_measurement(name, owner_db, seed=5):
    make, level = _ROOMS[name]
    room = fx.int16_rms(make(seed), level)
    floor = NoiseFloor()
    gates = _hear(floor, room)
    settled = int(12 / _CHUNK_S)
    false_starts = _phrase_starts(_chunk_rms(room)[settled:], gates[settled:])
    rng = np.random.default_rng(seed + 100)
    heard = said = 0
    for k in range(10):
        start = int((14 + 4.5 * k) * fx.SR)
        u = fx.int16_rms(fx.voice(rng, 1.6, 118.0, (0.15, 0.25)), level * 10 ** (owner_db / 20))
        mix = room[start:start + len(u)] + u
        n = len(u) // _CHUNK
        gate = gates[start // _CHUNK: start // _CHUNK + n]
        heard += _phrase_starts(_chunk_rms(mix), gate) > 0
        said += 1
    minutes = (len(room) / fx.SR - 12) / 60.0
    return false_starts / minutes, heard, said


@pytest.mark.parametrize("name", list(_ROOMS))
def test_the_gate_in_each_room(name):
    """Measured (tests/_audio_fixtures): phrases started on the room alone, per minute, and the
    owner's utterances that started one, said 6 and 12 dB louder than the room's average. A
    television or music has stretches louder than its average: a voice not louder than those is
    not told from them by level (near_speech does it over ELI's own music)."""
    per_min, heard6, said = _room_measurement(name, 6)
    _, heard12, _ = _room_measurement(name, 12)
    print(f"[ROOM] {name}: {per_min:.1f} false phrase starts/min; owner heard {heard6}/{said} at +6 dB, "
          f"{heard12}/{said} at +12 dB")
    assert per_min <= 2.0, name
    assert heard12 >= said - 1, name
    if name in ("quiet room", "fan"):
        assert heard6 >= said - 1, name


def test_the_speaking_lock_holds_for_as_long_as_the_voice_speaks(tmp_path):
    """Taken as stale after 30 seconds, a minute-long reply was heard by the mic and transcribed."""
    import os
    import subprocess
    import sys
    import time
    from eli.perception.audio_stt import speaking_lock_held
    lock = tmp_path / "speaking.lock"
    assert not speaking_lock_held(lock)
    lock.write_text(str(os.getpid()))
    long_ago = time.time() - 3600
    os.utime(lock, (long_ago, long_ago))
    assert speaking_lock_held(lock), "a long reply is still being spoken"
    ended = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                           capture_output=True, text=True, check=True).stdout.strip()
    lock.write_text(ended)
    assert not speaking_lock_held(lock) and not lock.exists(), "left by a process that has ended"


def test_a_voice_command_said_during_a_reply_is_sent_after_it(monkeypatch):
    """"computer, one more" said while a reply was coming was dropped. It now waits its turn like a
    typed message and is sent when the reply has ended; it never goes through the chat box, so
    what is being typed there stays."""
    import types
    from eli.gui.main_window._mixins.conversation import ConversationMixin as _Window
    started = []

    class _W(_Window):
        _turn_running, _model_loading, _running_now, send_btn = True, False, 0, None
        status_signal = types.SimpleNamespace(emit=lambda message: None)
        chat_input = types.SimpleNamespace(toPlainText=lambda: "a draft being typed")

        def _start_turn(self, text, *, spoken=False):
            started.append((text, spoken))

    monkeypatch.setattr(_Window, "_needs_no_model", staticmethod(lambda text: False))
    win = _W()
    win._take_message("one more", spoken=True)
    assert started == [] and [m["text"] for m in win._waiting_messages] == ["one more"]
    win._turn_running = False
    win._drain_waiting()                      # what the reply's 'Turn ended' runs
    assert started == [("one more", True)] and win._waiting_messages == []


@pytest.mark.parametrize("said,expect", [
    ("volume up", {"direction": "up"}),
    ("volume down by 5", {"direction": "down", "delta": 5}),
    ("louder", {"direction": "up"}),
    ("volume 40", {"level": 40, "percent": 40, "mode": "absolute", "direction": "set"}),
])
def test_a_spoken_volume_command_is_read_by_the_one_volume_grammar(said, expect, monkeypatch):
    """The window's voice path kept its own volume table, stepping by a fixed 15 whatever was said,
    and its "volume N" branch never set the action, so a spoken level fell over; voice input kept a
    third pattern of its own. What is said now goes the way a typed message goes (the engine and its
    router), and the router reads volume with command_parser.volume_said."""
    from eli.gui.main_window._mixins.conversation import ConversationMixin as _Window
    from eli.execution.router_enhanced import route
    from eli.perception.audio_stt import _is_volume_percent_command
    import eli.execution.executor_enhanced as ex
    taken = []
    # nothing real may run: the voice path ran the executor itself, and that set the machine's volume
    monkeypatch.setattr(ex, "execute_action", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran")))
    monkeypatch.setattr(ex, "execute", lambda *a, **k: (_ for _ in ()).throw(AssertionError("ran")))

    class _W(_Window):
        def _take_message(self, text, *, spoken=False):
            taken.append((text, spoken))

    _W()._on_stt_transcript(f"  {said} ")
    assert taken == [(said, True)]
    routed = route(said)
    assert routed["action"] == "VOLUME" and routed["args"] == expect
    assert _is_volume_percent_command(said) is (expect.get("mode") == "absolute")


# ── the voice profile learns the owner's speech, not the room's music ─────────
def _scripted_listener(monkeypatch, said, *, threshold=1200.0, base=1200.0, media_playing=False):
    """The real listen loop with the microphone and Whisper stood in: each capture in `said` is
    (transcript, rms); nothing is heard, played or transcribed for real."""
    import threading
    import numpy as np
    from eli.perception import local_whisper_stt
    sr = audio_stt.sr
    monkeypatch.setenv("ELI_VOICE_TONE", "0")
    monkeypatch.setenv("ELI_WAKE_ACOUSTIC", "0")
    monkeypatch.setattr(audio_stt, "_eli_media_probably_audible", lambda: media_playing)
    monkeypatch.setattr(audio_stt, "_eli_duck_output", lambda: None)
    monkeypatch.setattr(audio_stt, "media_player_duck_pause", lambda: None)
    monkeypatch.setattr(local_whisper_stt, "heard_clearly", lambda text: True)
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    script = list(said)
    transcripts = {}

    class _Mic:
        def __enter__(self):
            return types.SimpleNamespace(stream=None, CHUNK=1024, SAMPLE_RATE=16000, SAMPLE_WIDTH=2)

        def __exit__(self, *a):
            return False

    def _capture(*_a, **_k):
        if not script:
            stt._stop_event.set()
            raise sr.WaitTimeoutError("done")
        text, level = script.pop(0)
        pcm = (np.sin(np.arange(16000) / 3.0) * level * np.sqrt(2)).astype("<i2").tobytes()
        audio = sr.AudioData(pcm, 16000, 2)
        transcripts[id(audio)] = text
        return audio

    stt.recognizer = types.SimpleNamespace(energy_threshold=threshold, pause_threshold=1.2, non_speaking_duration=0.35,
                                           listen=_capture)
    stt._listen_adaptive_pause = _capture
    stt._recognize = lambda audio: transcripts.get(id(audio), "")
    stt.microphone = _Mic()
    stt.is_listening, stt._stop_event, stt._state_lock = True, threading.Event(), threading.Lock()
    stt._thread, stt.callback, stt.audio_queue = None, None, __import__("queue").Queue()
    stt._voice_gate = audio_stt.VoiceGate()
    stt._eli_duck_snapshot, stt._eli_ignore_until, stt._eli_ignore_reason = None, 0.0, ""
    stt._floor = NoiseFloor()
    if threshold > base:              # a room louder than the quietest it has been heard
        rng = np.random.default_rng(0)
        _hear(stt._floor, rng.standard_normal(fx.SR * 12) * base / 3)
        _hear(stt._floor, rng.standard_normal(fx.SR * 12) * threshold / 3, 12.0)
    stt._voice_profile = {"learned_from": getattr(audio_stt, "_VOICE_PROFILE_SOURCE", ""), "count": 0, "energy_mean": 0.0}
    stt._save_voice_profile = lambda: None
    return stt


_SONG = [("i think i lost my mind", 9500), ("thanks for watching", 9300), ("this is the life that i chose", 9700),
         ("don't play it off", 9400), ("i love you", 9600), ("welcome to the ground", 9500)]


def test_the_voice_profile_learns_the_owners_speech_not_the_songs(monkeypatch):
    """Every capture went into the profile before the wake-word gate, so the 95 'voice' samples
    were mostly song lyrics the mic transcribed and dropped. Only what the gate takes as the owner's
    (the wake word, a command it sends on) is learnt now."""
    stt = _scripted_listener(monkeypatch, _SONG + [("computer", 2100), ("what time is it", 1900)])
    stt._listen_loop()
    prof = stt._voice_profile
    assert prof["count"] == 2, f"learnt from {prof['count']} captures, the songs among them"
    assert prof["energy_mean"] < 3000


def test_the_voice_profile_does_not_learn_while_the_music_or_the_room_is_louder():
    for kw in ({"media_playing": True}, {"threshold": 11453.0}):
        mp = pytest.MonkeyPatch()
        try:
            stt = _scripted_listener(mp, [("computer", 9800), ("what time is it", 9900)], **kw)
            stt._listen_loop()
            assert stt._voice_profile["count"] == 0, kw
        finally:
            mp.undo()


def test_a_profile_learnt_from_every_capture_starts_over(tmp_path, monkeypatch):
    import json
    p = tmp_path / "voice_profile.json"
    p.write_text(json.dumps({"count": 95, "energy_mean": 9129.1}))
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    stt._voice_profile_path = lambda: p
    assert stt._load_voice_profile()["count"] == 0
    p.write_text(json.dumps({"learned_from": audio_stt._VOICE_PROFILE_SOURCE, "count": 7, "energy_mean": 2000.0}))
    assert stt._load_voice_profile()["count"] == 7


# ── echo cancellation: what the default sink plays, out of the microphone ─────
def _aec_world(monkeypatch, tmp_path, server):
    from eli.utils import platform_compat
    import eli.core.paths as paths
    started, ran = [], []

    class _Proc:
        def __init__(self, argv, **kw):
            started.append(argv)
            self.ended = False

        def poll(self):
            return 0 if self.ended else None

        def terminate(self):
            self.ended = True

        def wait(self, timeout=None):
            return 0

    def _run(argv, **kw):
        ran.append(argv)
        listed = f"7\t{audio_stt.AEC_SOURCE}\tPipeWire\ts16le 1ch 48000Hz\tIDLE\n" if started else ""
        return types.SimpleNamespace(stdout=listed, stderr="", returncode=0)

    monkeypatch.setattr(platform_compat, "LINUX", True)
    monkeypatch.setattr(platform_compat, "sound_server", lambda: server)
    monkeypatch.setattr(audio_stt.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(audio_stt.subprocess, "Popen", _Proc)
    monkeypatch.setattr(audio_stt.subprocess, "run", _run)
    monkeypatch.setattr(paths, "temp_path", lambda name: tmp_path / name)
    monkeypatch.setattr(audio_stt.atexit, "register", lambda fn: None)
    monkeypatch.setitem(audio_stt._AEC, "proc", None)
    monkeypatch.setenv("ELI_STT_ECHO_CANCEL", "1")
    for name in ("ELI_MIC_PULSE_SOURCE", "PULSE_SOURCE"):
        monkeypatch.delenv(name, raising=False)
    return started, ran


def test_echo_cancellation_takes_the_default_sinks_sound_out_without_changing_the_desktop(monkeypatch, tmp_path):
    """PulseAudio's module-echo-cancel, loaded into the server, cancelled only what played into its
    own sink, and nothing plays there: ELI's voice and music were never cancelled. PipeWire's
    canceller runs in ELI's own client process in monitor mode, the default sink's monitor as what
    it takes out; its source is ELI's alone and goes with it."""
    import os
    started, ran = _aec_world(monkeypatch, tmp_path, "pipewire")
    monkeypatch.setenv("ELI_MIC_PULSE_SOURCE", "alsa_input.usb-headset")
    assert audio_stt.ensure_echo_cancel() is True
    assert started == [["pipewire", "-c", str(tmp_path / "echo_cancel.conf")]]
    conf = (tmp_path / "echo_cancel.conf").read_text()
    assert "monitor.mode = true" in conf and "priority.session = 0" in conf
    assert 'target.object = "alsa_input.usb-headset"' in conf, "the microphone the owner chose is what is cleaned"
    assert not any("load-module" in a for argv in ran for a in argv), "nothing is loaded into the server"
    assert os.environ["PULSE_SOURCE"] == audio_stt.AEC_SOURCE and audio_stt.echo_cancel_state()["active"]
    audio_stt._unload_echo_cancel()
    assert not audio_stt.echo_cancel_state()["active"] and "PULSE_SOURCE" not in os.environ


def test_on_pulseaudio_alone_echo_cancellation_is_not_done_and_says_why(monkeypatch, tmp_path):
    started, ran = _aec_world(monkeypatch, tmp_path, "pulseaudio")
    assert audio_stt.ensure_echo_cancel() is False and started == [] and ran == []
    assert "routing" in audio_stt.echo_cancel_state()["reason"]
    monkeypatch.setenv("ELI_STT_ECHO_CANCEL", "0")
    assert audio_stt.ensure_echo_cancel() is False


def test_on_windows_and_macos_no_echo_canceller_is_claimed(monkeypatch, tmp_path):
    """The status said echo cancellation on Windows and macOS was "the system's own", while nothing
    turned any on: ELI reads the microphone through PortAudio, which asks for neither system's voice
    processing. It says none runs, and the setting is not offered there."""
    from eli.utils import platform_compat
    started, ran = _aec_world(monkeypatch, tmp_path, "pipewire")
    monkeypatch.setattr(platform_compat, "LINUX", False)
    monkeypatch.setitem(audio_stt._AEC, "reason", "")
    state = audio_stt.echo_cancel_state()
    assert state["possible"] is False and state["active"] is False and "none runs" in state["reason"]
    assert audio_stt.ensure_echo_cancel() is False and started == [] and ran == []
    state = audio_stt.echo_cancel_state()
    assert "system's own" not in state["reason"] and "not taken out" in state["reason"]


# ── the wake word learnt from the owner's use ─────────────────────────────────
def _learning_listener(monkeypatch, tmp_path, said, **kw):
    from eli.perception import wakeword as ww
    monkeypatch.setattr(ww, "_model_dir", lambda: tmp_path / "wakeword")
    monkeypatch.setattr(ww, "wake_segment", lambda pcm, sr=16000: np.full(ww.CLIP_N, 0.1, dtype=np.float32))
    trained = []
    monkeypatch.setattr(ww, "retrain_in_background", lambda train=None: trained.append(1) or True)
    stt = _scripted_listener(monkeypatch, said, **kw)
    stt.callback = lambda command: None
    return stt, ww, trained


def test_a_wake_word_whose_command_was_acted_on_is_kept_to_train_on(monkeypatch, tmp_path):
    stt, ww, trained = _learning_listener(monkeypatch, tmp_path, [("computer", 2100), ("what time is it", 1900)])
    stt._listen_loop()
    assert ww.enrollment_count() == 1
    stt, ww, _ = _learning_listener(monkeypatch, tmp_path / "2", [("computer", 2100)])
    stt._listen_loop()
    assert ww.enrollment_count() == 0, "no command followed: not confirmed"


def test_a_wake_word_heard_over_elis_music_with_no_speech_of_the_owners_is_not_kept(monkeypatch, tmp_path):
    stt, ww, _ = _learning_listener(monkeypatch, tmp_path, [("computer, what time is it", 2100)],
                                    media_playing=True)
    stt._listen_loop()
    assert ww.enrollment_count() == 0, "music alone may have said it"


# ── hearing the owner over ELI's own music ───────────────────────────────────
_SR = fx.SR
_voice, _music, _through_the_room, _feed = fx.voice, fx.music, fx.through_the_room, fx.feed


def test_speech_over_the_music_is_found_where_loudness_cannot_tell_it():
    """The mic drowned in ELI's own music (9,544 RMS) and the wake word was rarely heard. Speech 3 dB
    below the music raises the mic's level too little to tell it from the beat; measured against
    what the sink plays, it is sound the output does not explain."""
    from eli.perception.near_speech import NearSpeech
    found, said, music_alone_onsets = 0, 0, 0
    for seed in (1, 2):
        ref = _music(45.0, seed)
        mic = _through_the_room(ref, seed)
        alone = [t for t in _feed(NearSpeech(), ref, mic + 1e-3 * np.random.default_rng(seed).standard_normal(len(mic)))
                 if t > 20.0]
        music_alone_onsets += len(alone)
        rng = np.random.default_rng(seed + 10)
        speech = np.zeros(len(mic))
        starts = [24.0, 29.5, 35.0, 40.5]
        for s in starts:
            u = _voice(rng, 1.6, 118.0, (0.15, 0.25))
            speech[int(s * _SR):int(s * _SR) + len(u)] = u
        present = speech != 0
        gain = np.sqrt(np.mean(mic[present] ** 2)) * 10 ** (-3 / 20) / np.sqrt(np.mean(speech[present] ** 2))
        onsets = _feed(NearSpeech(), ref, mic + gain * speech)
        found += sum(any(s <= t <= s + 1.6 for t in onsets) for s in starts)
        said += len(starts)
    assert music_alone_onsets == 0
    assert found >= said * 0.6, f"found {found} of {said} utterances"


def test_the_output_not_heard_at_the_mic_is_nothing_to_judge():
    """Headphones: the music never reaches the mic, so it is not the mic's noise and nothing is done."""
    from eli.perception.near_speech import NearSpeech
    det = NearSpeech()
    rng = np.random.default_rng(3)
    ref = _music(30.0, 3)
    mic = _voice(rng, 30.0, 118.0, (0.15, 0.25)) * 0.1
    assert _feed(det, ref, mic) == [] and not det.active


def test_lowering_and_restoring_the_output_starts_no_onset():
    """ELI lowers its media at an onset and puts it back: neither step in level is speech, read
    before or after the sink's volume."""
    from eli.perception.near_speech import NearSpeech
    for monitor_follows_volume in (False, True):
        ref = _music(60.0, 4)
        mic = _through_the_room(ref, 4) + 1e-3 * np.random.default_rng(4).standard_normal(len(ref))
        gain = np.ones(len(ref))
        changes = []
        for at in (30.0, 45.0):
            gain[int(at * _SR):int((at + 3) * _SR)] = 0.18 ** 3
            changes += [(int(at * _SR), True), (int((at + 3) * _SR), False)]
        det, onsets, chunk = NearSpeech(), [], 1024
        heard = ref * gain if monitor_follows_volume else ref
        for pos in range(0, len(ref) - chunk, chunk):
            while changes and changes[0][0] <= pos:
                det.output_changed(lowered=changes.pop(0)[1])
            t = (pos + chunk) / _SR
            det.reference(heard[pos:pos + chunk], t)
            onsets += det.mic((mic * gain)[pos:pos + chunk], t)
        assert [t for t in onsets if t > 20.0] == [], monitor_follows_volume


def _onset_listener(monkeypatch, media_playing=True):
    import threading
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    stt._voice_gate = audio_stt.VoiceGate()
    stt._eli_duck_snapshot, stt._eli_ignore_until = None, 0.0
    stt.recognizer = types.SimpleNamespace(energy_threshold=1200.0)
    stt.audio_queue, stt.callback = __import__("queue").Queue(), None
    calls = []
    changed = []
    stt._near = types.SimpleNamespace(mic=lambda x, t: [t], output_changed=lambda lowered: changed.append(lowered))
    monkeypatch.setattr(audio_stt, "_eli_media_probably_audible", lambda: media_playing)
    monkeypatch.setattr(audio_stt, "_eli_duck_output", lambda: calls.append("duck") or ("wpctl", "Volume: 0.65"))
    monkeypatch.setattr(audio_stt, "_eli_restore_duck", lambda snap: calls.append(("restore", snap)))
    monkeypatch.setattr(audio_stt, "media_player_duck_pause", lambda: calls.append("pause"))
    return stt, calls, changed, threading


def test_the_media_goes_down_at_the_wake_word_not_at_every_onset_of_speech(monkeypatch):
    """With a television on, the media went down at every onset of speech the output did not explain
    ("ducked output to 18%" then "restored ... gate expired (no speech)", dozens of times): the
    owner wants it lowered only once the wake word is heard."""
    stt, calls, changed, threading = _onset_listener(monkeypatch)
    stt._on_mic_chunk(b"\x00\x01" * 1024, 48000, 1.0)
    for t in threading.enumerate():
        if t.name in ("eli-turn-duck", "eli-live-wake"):
            t.join(timeout=2)
    assert calls == [] and changed == [] and stt._eli_duck_snapshot is None, "an onset lowered the media"
    stt._act_on_transcript("computer")
    assert calls == ["duck", "pause"] and changed == [True]
    from eli.perception import local_whisper_stt
    monkeypatch.setattr(local_whisper_stt, "heard_clearly", lambda text: True)
    stt._act_on_transcript("what time is it")
    assert calls[-1] == ("restore", ("wpctl", "Volume: 0.65")) and changed[-1] is False
    assert stt._eli_duck_snapshot is None


def test_a_wake_word_after_an_onset_duck_still_pauses_the_media(monkeypatch):
    stt, calls, changed, threading = _onset_listener(monkeypatch)
    stt._eli_duck_snapshot = ("wpctl", "Volume: 0.65")
    stt._act_on_transcript("computer")
    assert "pause" in calls and "duck" not in calls and stt._eli_duck_snapshot == ("wpctl", "Volume: 0.65")


def test_a_command_not_heard_clearly_is_said_again_over_lowered_media(monkeypatch):
    """"computer, tell me the time" in one breath was heard over the music at full level; the decoder
    was not sure and the window opened again, with the music still up."""
    from eli.perception import local_whisper_stt
    stt, calls, changed, threading = _onset_listener(monkeypatch)
    monkeypatch.setattr(local_whisper_stt, "heard_clearly", lambda text: False)
    stt._act_on_transcript("computer tell me what 20 minute is")
    assert stt._voice_gate.armed() and calls == ["duck", "pause"]


def test_in_conversation_the_users_turn_lowers_the_media_and_nothing_said_puts_it_back(monkeypatch):
    stt, calls, changed, threading = _onset_listener(monkeypatch)
    stt._voice_gate.set_conversing(True)
    stt._on_mic_chunk(b"\x00\x01" * 1024, 48000, 1.0)
    for t in threading.enumerate():
        if t.name == "eli-turn-duck":
            t.join(timeout=2)
    assert calls == ["duck", "pause"], "a conversation turn (no wake word in one) did not lower the media"
    stt._act_on_transcript("hmm")                 # a sound VoiceGate drops: nothing for ELI
    assert calls[-1] == ("restore", ("wpctl", "Volume: 0.65")) and stt._eli_duck_snapshot is None
    quiet, calls2, _c, _t = _onset_listener(monkeypatch, media_playing=False)
    quiet._voice_gate.set_conversing(True)
    quiet._duck_for_turn()
    assert calls2 == [] and quiet._eli_duck_snapshot is None, "nothing playing, nothing to lower"


# ── the wake word heard over a television and music, measured on fixtures ────
_WAKE = fx.voice(np.random.default_rng(77), 0.7, 118.0, (0.15, 0.25))       # "computer", the owner's voice


class _MatchedWake:
    """A stand-in for the trained wake model (wakeword.WakeDetector): the wake word's own samples
    found in the window by normalised correlation, its threshold set as the trainer sets the real
    one, from what output alone scored (a stretch of television and music the tests do not use)."""

    def __init__(self, threshold=0.0):
        self.threshold = threshold

    def score_audio(self, pcm):
        win, n = np.asarray(pcm, np.float64) / 32768.0, len(_WAKE)
        if len(win) < n:
            return 0.0
        size = len(win) + n
        c = np.fft.irfft(np.fft.rfft(win, size) * np.conj(np.fft.rfft(_WAKE, size)), size)[: len(win) - n + 1]
        cs = np.concatenate([[0.0], np.cumsum(win ** 2)])
        return float(np.max(np.abs(c) / (np.sqrt(np.maximum(cs[n:] - cs[:-n], 0.0)) * np.linalg.norm(_WAKE) + 1e-12)))

    def is_wake(self, pcm, known_voice=None):
        return self.score_audio(pcm) >= self.threshold


_LEVEL = 3000.0                       # the fixtures' unit RMS in the mic's 16-bit units


def _scene(seconds, seed, *, music, wake_at=None, db=-3.0):
    """A television (and music) on the sink through the room to the mic; with `wake_at`, the owner
    saying the wake word `db` under it, then a command after a short pause. (sink, mic, marks)."""
    ref = fx.television(seconds, seed) + (0.5 * fx.music(seconds, seed + 100) if music else 0.0)
    mic = fx.through_the_room(ref, seed) + 1e-3 * np.random.default_rng(seed).standard_normal(len(ref))
    marks = None
    if wake_at is not None:
        a = int(wake_at * fx.SR)
        cmd = fx.voice(np.random.default_rng(88), 1.5, 118.0, (0.15, 0.25))
        c0 = a + len(_WAKE) + int(0.3 * fx.SR)
        said = np.zeros(len(mic))
        said[a:a + len(_WAKE)], said[c0:c0 + len(cmd)] = _WAKE, cmd
        span = slice(a, c0 + len(cmd))
        gain = np.sqrt(np.mean(mic[span] ** 2)) * 10 ** (db / 20) / np.sqrt(np.mean(said[span] ** 2))
        mic = mic + gain * fx.through_the_room(said, seed + 5)
        marks = ((a + len(_WAKE)) / fx.SR, c0 / fx.SR)
    return ref, mic, marks


def _live(monkeypatch, ref, mic, detector, *, back_after):
    """The listener's live path (_on_mic_chunk) over the fixture, the sink's monitor handed to
    near_speech as its tap would: when the media went down, and the onsets near_speech reported (each
    one lowered the media before). It is put back `back_after` seconds after each lowering, as the
    listener does when what followed was not for ELI."""
    import threading
    from eli.perception import near_speech, wakeword
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    stt._voice_gate = audio_stt.VoiceGate()
    stt._eli_duck_snapshot, stt._eli_ignore_until = None, 0.0
    stt.recognizer = types.SimpleNamespace(energy_threshold=1200.0, non_speaking_duration=0.35)
    stt._floor, stt._near, stt._tap = None, near_speech.NearSpeech(), object()
    onsets, now, ducks = [], [0.0], []
    real_mic = stt._near.mic

    def _mic(x, t):
        found = real_mic(x, t)
        onsets.extend(found)
        return found
    stt._near.mic = _mic
    monkeypatch.setattr(audio_stt, "_ACTIVE_STT", stt)
    monkeypatch.setattr(audio_stt, "_eli_duck_output", lambda: ducks.append(now[0]) or ("wpctl", "Volume: 0.50"))
    monkeypatch.setattr(audio_stt, "media_player_duck_pause", lambda: None)
    monkeypatch.setattr(audio_stt, "_eli_restore_duck", lambda snap: None)
    monkeypatch.setattr(wakeword, "get_detector", lambda: detector)
    monkeypatch.setattr(wakeword, "is_trained", lambda: True)
    pcm = np.clip(mic * _LEVEL, -32768, 32767).astype("<i2")
    for pos in range(0, len(mic) - _CHUNK, _CHUNK):
        t = (pos + _CHUNK) / fx.SR
        now[0] = t
        stt._near.reference(ref[pos:pos + _CHUNK] * _LEVEL / 32768.0, t)
        stt._on_mic_chunk(pcm[pos:pos + _CHUNK].tobytes(), fx.SR, t)
        for th in threading.enumerate():
            if th.name in ("eli-live-wake", "eli-turn-duck"):
                th.join()
        if ducks and stt._eli_duck_snapshot is not None and t - ducks[-1] >= back_after:
            stt._restore_duck("what followed was not for ELI")
    return ducks, onsets


def _calibrated_wake():
    det, worst = _MatchedWake(), 0.0
    from eli.perception import wakeword
    for seed in (7, 8, 9):
        for music in (False, True):
            _ref, neg, _ = _scene(60.0, seed, music=music)
            neg16 = (neg * _LEVEL).astype(np.int16)
            worst = max([worst] + [det.score_audio(neg16[i:i + wakeword.CLIP_N])
                                   for i in range(0, len(neg16) - wakeword.CLIP_N, wakeword.SR // 4)])
    return _MatchedWake(worst)


def test_a_television_does_not_lower_the_media_and_the_wake_word_said_over_it_does(monkeypatch):
    """Fixtures of two people talking on a television (and with music under them): near_speech
    reports onsets in the television's own dialogue, each of which lowered the media; now none does.
    The wake word said 3 dB under the television is heard by the wake model on the live mic, and the
    media is down within the model's own step (half its window) of the wake word's end."""
    from eli.perception import wakeword
    det = _calibrated_wake()
    ref, mic, _ = _scene(60.0, 3, music=False)
    ducks, onsets = _live(monkeypatch, ref, mic, det, back_after=audio_stt.MAIN_TIMEOUT)
    assert len([t for t in onsets if t > 20.0]) >= 10, "the fixture no longer has the onsets that lowered the media"
    assert [t for t in ducks if t > 20.0] == [], "the television lowered the media"
    for music in (False, True):
        ref, mic, (wake_end, cmd_start) = _scene(40.0, 2, music=music, wake_at=30.0)
        ducks, _onsets = _live(monkeypatch, ref, mic, det, back_after=3.0)
        heard = [t for t in ducks if 29.0 <= t <= wake_end + 1.0]
        assert heard, f"the wake word over the television{' and music' if music else ''} was not heard"
        assert heard[0] - wake_end <= wakeword.CLIP_S / 2 + _CHUNK_S, "the media went down late"


def test_what_is_said_while_the_loop_is_not_reading_is_kept(monkeypatch):
    """The listen loop reads nothing while Whisper transcribes, and the device's small buffer overran:
    the words said then were lost. The mic is read without a break; flush drops ELI's own voice."""
    import time
    produced = []

    class _Device:
        def read(self, frames):
            time.sleep(0.004)
            n = len(produced)
            produced.append(n)
            return n.to_bytes(4, "little") * (frames // 2)

        def close(self):
            produced.append("closed")

    mic = audio_stt._ContinuousMic(_Device(), 4, 2).bind_rate(16000)
    time.sleep(0.3)                                    # "transcribing": nothing read meanwhile
    got = [int.from_bytes(mic.read(4)[:4], "little") for _ in range(len(produced) - 1)]
    assert got == list(range(len(got))) and len(got) > 20, "a chunk captured while not read was lost"
    time.sleep(0.1)                                    # ELI speaks: what the mic holds now is its voice
    mic.flush()
    flushed_at = len(produced)
    after = int.from_bytes(mic.read(4)[:4], "little")
    assert after >= flushed_at - 1, "audio from before the flush was read"
    mic.close()
    assert produced[-1] == "closed"


# ── Windows and macOS: what plays is the OS's own media session, read off the listening path ──
@pytest.fixture
def os_session(monkeypatch):
    """A Windows or macOS host whose media session answers through `answer` once `release` is set;
    no output tap, and playerctl must not be asked."""
    import threading
    from eli.integrations.media import system_session
    from eli.utils import platform_compat as pc
    answer = {"status": "playing", "player": "a player", "artist": "", "title": "a song"}
    release, entered = threading.Event(), threading.Event()
    reads = []

    def info():
        reads.append(1)
        entered.set()
        release.wait(30)
        return dict(answer) if answer.get("status") else None

    def host(name):
        for flag in ("LINUX", "MACOS", "WINDOWS", "ANDROID"):
            monkeypatch.setattr(pc, flag, flag == name)

    monkeypatch.setattr(system_session, "info", info)
    monkeypatch.setattr(audio_stt, "_ACTIVE_STT", None)
    monkeypatch.setattr(audio_stt, "_OS_MEDIA", audio_stt._OsMediaSession())
    monkeypatch.setattr(audio_stt, "subprocess", types.SimpleNamespace(
        run=lambda *a, **k: pytest.fail("playerctl was asked on Windows/macOS"), PIPE=-1, DEVNULL=-3))
    yield types.SimpleNamespace(host=host, answer=answer, release=release, entered=entered, reads=reads)
    release.set()


@pytest.mark.parametrize("host", ["WINDOWS", "MACOS"])
def test_media_playing_is_the_os_sessions_and_the_listener_never_waits_for_it(os_session, host):
    """Only Linux's output tap or playerctl told ELI that media played: on Windows and macOS a bare
    command in a song's lyrics went through without the wake word, wake samples were learnt over the
    music, the bleed filter never ran and conversation mode never lowered the media. The session is
    read by a program that can take seconds, so the listener takes the last answer at once."""
    os_session.host(host)
    assert audio_stt._eli_media_probably_audible() is False      # nothing read yet, and not waited for
    reader = audio_stt._OS_MEDIA._reader
    assert os_session.entered.wait(30) and reader.is_alive() and os_session.reads == [1]
    assert audio_stt._eli_media_probably_audible() is False      # one read at a time
    os_session.release.set()
    reader.join(30)
    assert audio_stt._eli_media_probably_audible() is True
    assert audio_stt.VoiceGate().classify("pause")[0] == "ignore_unarmed"
    assert os_session.reads == [1], "read again before its interval"
    os_session.answer["status"] = "paused"
    audio_stt._OS_MEDIA._due = 0.0                                # its interval has gone by
    assert audio_stt._eli_media_probably_audible() is True       # the last answer, while the next is read
    audio_stt._OS_MEDIA._reader.join(30)
    assert audio_stt._eli_media_probably_audible() is False
    assert audio_stt.VoiceGate().classify("pause")[0] == "dispatch"


def test_while_eli_listens_the_session_is_read_again_one_listener_interval_apart(os_session, monkeypatch):
    """The reads are spaced by the live wake check's interval, or by ten times a read's own time when
    that is longer (_SESSION_READ_SHARE): never back to back, never more often than they are asked."""
    from eli.perception import wakeword as ww
    os_session.host("WINDOWS")
    os_session.release.set()
    listening = {"on": True}
    slept = []
    monkeypatch.setattr(audio_stt, "_require_running_stt", lambda: object() if listening["on"] else None)
    clock = iter([0.0, 0.0, 0.0, 10.0, 12.0, 12.0])  # an instant read, then one that took 2 s; then stopped

    def sleep(seconds):
        slept.append(seconds)
        listening["on"] = len(slept) < 2

    monkeypatch.setattr(audio_stt.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(audio_stt.time, "sleep", sleep)
    audio_stt._OS_MEDIA._keep_reading()
    assert slept == [ww.LIVE_STEP_N / ww.SR, 2.0 / audio_stt._SESSION_READ_SHARE - 2.0]
    assert len(os_session.reads) == 2, "a read was made after ELI stopped listening"


# ── where a phrase ends (noise_floor.PhraseEnd), for the listener's capture and a browser's microphone ──
class _Levels:
    """A microphone stream whose every chunk is one level (16-bit units)."""

    def __init__(self, levels):
        self._levels = list(levels)

    def read(self, n):
        return np.full(n, self._levels.pop(0), dtype=np.int16).tobytes() if self._levels else b""


_ROOM, _WORD = 100, 3000


def _captured(levels):
    """How many chunks the listener's capture kept of `levels`, and its voice gate."""
    stt = audio_stt.ELIAudioSTT.__new__(audio_stt.ELIAudioSTT)
    stt.recognizer = types.SimpleNamespace(energy_threshold=1200.0, phrase_threshold=0.2, non_speaking_duration=0.35)
    stt._voice_gate = audio_stt.VoiceGate()
    source = types.SimpleNamespace(CHUNK=_CHUNK, SAMPLE_RATE=fx.SR, SAMPLE_WIDTH=2, stream=_Levels(levels))
    audio = stt._listen_adaptive_pause(source, timeout=None, phrase_time_limit=45.0,
                                       short_pause=0.5, long_pause=2.0, long_after=12.0)
    return len(audio.get_raw_data()) // (2 * _CHUNK), stt._voice_gate


def test_the_capture_ends_at_the_pause_and_keeps_what_came_just_before_and_after():
    # 64 ms chunks: 6 make the 0.35 s kept either side, a pause of more than 8 (0.5 s) ends the phrase
    kept, _ = _captured([_ROOM] * 20 + [_WORD] * 10 + [_ROOM] * 20)
    assert kept == 5 + 10 + 6
    kept, _ = _captured([_ROOM] * 20 + [_WORD] * 2 + [_ROOM] * 20 + [_WORD] * 10 + [_ROOM] * 20)
    assert kept == 5 + 10 + 6, "a noise shorter than a phrase was forgotten and the phrase after it kept"
    kept, gate = _captured([_ROOM] * 20 + [_WORD] * 10 + [_ROOM] * 5 + [_WORD] * 10 + [_ROOM] * 20)
    assert kept == 5 + 10 + 5 + 10 + 6 and gate._inner == [pytest.approx(5 * _CHUNK_S)], "the pause gone on from"
    kept, _ = _captured([_ROOM] * 10 + [_WORD] * 200 + [_ROOM] * 16 + [_WORD] * 10 + [_ROOM] * 40)
    assert kept == 5 + 200 + 16 + 10 + 6, "past 12 s a 1 s pause is waited out"


def test_a_browsers_microphone_ends_its_phrase_by_the_listeners_rule(monkeypatch):
    """The web page recorded until its mic was tapped again: nothing on either side knew when a command was said."""
    from eli.perception.noise_floor import HeardStream
    for name in ("ELI_STT_SHORT_PAUSE", "ELI_STT_NON_SPEAKING_DURATION", "ELI_STT_PHRASE_THRESHOLD", "ELI_STT_LONG_PAUSE",
                 "ELI_STT_LONG_AFTER", "ELI_STT_DIRECT_PHRASE_LIMIT", "ELI_STT_ADAPTIVE_PHRASE_LIMIT",
                 "ELI_STT_ENERGY_THRESHOLD"):
        monkeypatch.delenv(name, raising=False)
    rule = audio_stt.direct_capture_rule()
    samples, rate = 1024, 48000
    seconds = samples / rate
    rng = np.random.default_rng(3)
    room = lambda n: list(20 + rng.normal(0, 2, n))          # noqa: E731
    voice = 400.0                                             # a quiet voice: under the configured start
    heard = HeardStream(seconds, rule, samples)
    assert heard.levels(room(math.ceil(rule["room_s"] / seconds) + 1)) == "waiting"
    assert heard.levels([voice] * math.ceil(1.0 / seconds)) == "phrase"
    assert heard.gate < voice < rule["start_gate"], "the gate is the browser's room, not the configured start"
    assert heard.levels(room(math.ceil(rule["short_pause"] / seconds))) == "phrase", "a pause no longer than the end"
    assert heard.levels(room(1)) == "ended"
    talking = HeardStream(seconds, rule, samples)
    talking.levels(room(math.ceil(rule["room_s"] / seconds) + 1))
    assert talking.levels([voice] * math.ceil(rule["limit"] / seconds)) == "phrase"
    assert talking.levels([voice] * 2) == "ended", "past the cap it ends though the voice goes on"


def _browser_recordings(name, owner_db, seeds=5):
    """Recordings from a browser in each room, its mic tapped a second before the person speaks (owner_db over the
    room; None: nobody speaks for 20 s): (recordings that ended, seconds from the voice's end to the recording's)."""
    from eli.perception.noise_floor import HeardStream
    make, level = _ROOMS[name]
    rule = audio_stt.direct_capture_rule()
    ended, late = 0, []
    for seed in range(seeds):
        x = fx.int16_rms(make(seed), level)[: 20 * fx.SR].copy()
        stop = 0
        if owner_db is not None:
            u = fx.int16_rms(fx.voice(np.random.default_rng(seed + 100), 1.6, 118.0, (0.15, 0.25)),
                             level * 10 ** (owner_db / 20))
            x[fx.SR:fx.SR + len(u)] += u
            stop = (fx.SR + len(u)) / fx.SR
        heard = HeardStream(_CHUNK_S, rule, _CHUNK)
        levels = list(_chunk_rms(x))
        for i in range(len(levels)):
            if heard.levels(levels[i:i + 1]) == "ended":
                ended += 1
                late.append((i + 1) * _CHUNK_S - stop)
                break
    return ended, late


@pytest.mark.parametrize("name", list(_ROOMS))
def test_a_browser_recording_ends_with_the_voice_and_not_on_the_room(name):
    """Measured: a quiet room or a fan ends the phrase as the listener would, a pause after the voice; no room but a
    television ends a recording nobody spoke in (a television talking as loud as the person is not told from them
    by level: HeardStream). Music over a browser's first second sets a gate above the voice: the tap ends those."""
    rule = audio_stt.direct_capture_rule()
    alone, _ = _browser_recordings(name, None)
    print(f"[BROWSER] {name}: the room alone ended {alone}/5 recordings")
    if name != "television":
        assert alone == 0, name
    if name in ("quiet room", "fan"):
        ended, late = _browser_recordings(name, 12)
        assert ended == 5, name
        assert all(0 < t <= rule["short_pause"] + rule["room_s"] for t in late), (name, late)   # after the voice, not long after
