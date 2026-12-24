"""ELI's one reader of PCM samples, on WAV files written here with the standard library."""
from __future__ import annotations

import io
import math
import wave

import numpy as np

from eli.perception.audio_samples import int16_to_float, pcm_wav_mono, read_mono


def _wav(width: int, channels: int, frames: list[list[float]], rate: int = 22050) -> bytes:
    """A WAV of `frames` (one list of channel values in [-1, 1) per frame) at `width` bytes a sample."""
    full = 1 << (8 * width - 1)
    out = bytearray()
    for frame in frames:
        for value in frame:
            n = int(round(value * full))
            n = max(-full, min(full - 1, n))
            out += (n + 128 if width == 1 else n).to_bytes(width, "little", signed=width != 1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(bytes(out))
    return buf.getvalue()


def _tone(n: int) -> list[float]:
    return [0.5 * math.sin(2 * math.pi * 440 * i / 22050) for i in range(n)]


def test_every_sample_width_reads_as_the_same_signal_from_bytes_or_a_file(tmp_path):
    tone = _tone(400)
    for width in (1, 2, 3, 4):
        step = max(1 / (1 << (8 * width - 1)), float(np.finfo(np.float32).eps))
        data = _wav(width, 2, [[v, -v] for v in tone])
        path = tmp_path / f"w{width}.wav"
        path.write_bytes(data)
        from_bytes, rate = pcm_wav_mono(data)
        from_file, _ = read_mono(path)
        assert rate == 22050 and from_bytes.dtype == np.float32
        assert np.array_equal(from_bytes, from_file)
        assert np.max(np.abs(from_bytes)) <= step, f"{width * 8}-bit channels did not average to silence"
        left, _ = pcm_wav_mono(_wav(width, 1, [[v] for v in tone]))
        assert np.max(np.abs(left - np.asarray(tone, dtype=np.float32))) <= step, f"{width * 8}-bit read wrong"


def test_sixteen_bit_samples_scale_the_same_from_an_array_or_bytes():
    samples = np.array([0, 16384, -16384, 32767, -32768], dtype="<i2")
    assert int16_to_float(samples).tolist() == [0.0, 0.5, -0.5, 32767 / 32768, -1.0]
    assert np.array_equal(int16_to_float(samples.tobytes()), int16_to_float(samples))
    assert np.array_equal(int16_to_float(samples.tobytes() + b"\x01"), int16_to_float(samples)), \
        "a half sample at the end of a read is left for the next one"
