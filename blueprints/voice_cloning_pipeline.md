# A voice from a recording

ELI can speak with a voice made from a short recording of it. This page says what happens from the
recording to the spoken reply, what the computer needs, and what ELI does when it cannot.

## Two ways to a different voice

| | Style voices (`voice_fx.py`) | A voice from a recording |
|---|---|---|
| What there is | calm, robotic, energetic, synthetic, refined, and your own | any voice you have a clean recording of |
| How it works | a Kokoro voice with an ffmpeg effect chain over it | Qwen3-TTS (Apache-2.0) speaks in the voice of the recording |
| How close | an impression | the voice itself |
| Needs | ffmpeg | an NVIDIA card with room for Qwen3-TTS beside the language model |

Only use a voice you have the right to use.

## Making one

- **In Settings:** Audio ▸ **Make a voice from a recording**: drop the file in, or browse for it.
- **In chat:** "make a voice called storyteller from ~/recordings/storyteller.wav". This is the action
  `CREATE_VOICE`, read without the model by `eli/execution/routing/voices.py`.

About 6 to 20 seconds of clear speech by one person works best. ffmpeg turns the file, sound or
video, into a mono reference clip. The clip goes to `models/voice_profiles/<name>.wav`, and its name,
language and, when given, its transcript to `config/voices/clones.json`. Nothing is trained and nothing leaves
the computer. The new voice is set as the one in use, and the reply says whether this computer can
speak it yet.

## Speaking with it

`tts_router.synthesize_wav()` reads what is before the colon in the voice's name: `clone:` and
`natural:` go to Qwen3-TTS, `char:` to the style voices, `sys:` to the voice the system has, a speech
server of your own to that server, and every other voice to Kokoro.

Qwen3-TTS has a Python environment of its own (`qwen3_runtime.py`), which ELI makes when a card has
room for it. The model's files are fetched once, on first use. `tts_qwen3.needs()` says what is
missing on this computer.

When Qwen3-TTS cannot speak, the default Kokoro voice does, so ELI is never silent. The log says why
once for each change, and Settings ▸ Audio shows which voice is really speaking
(`tts_router.neural_fallback_state()`).

## Files

| File | What it does |
|---|---|
| `eli/execution/routing/voices.py` | reads the request |
| `eli/execution/executor_enhanced.py` | the `CREATE_VOICE` action |
| `eli/perception/tts_xtts.py` | the list of voices made from recordings. Its name is left from an earlier engine; no code of that engine is in v3 |
| `eli/perception/tts_qwen3.py` | Qwen3-TTS: natural voices and voices from recordings |
| `eli/perception/qwen3_runtime.py` | makes and checks the environment Qwen3-TTS runs in |
| `eli/perception/tts_router.py` | chooses the engine for each voice, and the fallback |
| `eli/perception/voice_fx.py` | the style voices |

## What it does not do

- It does not judge the recording: one second of speech, or a noisy clip, is accepted and gives a poor voice.
- AMD, Intel and Apple graphics do not run Qwen3-TTS here. The default voice speaks on them.

Earlier versions used Coqui XTTS-v2. Its model is for non-commercial use only, so v3 has neither the
model nor its code.
