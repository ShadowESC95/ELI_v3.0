"""What a session asks of the processor, run inside the built app before a release.

The release's --selftest imports ELI's modules (and on Linux starts Qt on a virtual display): nothing in
it loads a model, speaks or listens, so a bundled engine that crashes, or runs far below this machine's
speed, passed it. release.yml runs the BUILT app (dist/ELI/ELI, ELI.exe, ELI.app/Contents/MacOS/ELI) on
this script, through its python pass-through (eli_entry.py), and in that one process, through ELI's own
code and in the order a session mixes them:

  1. the embedder the app carries (models/embeddings) loads into the memory index on the processor
     (n_gpu_layers=0 on every system: a Mac has Metal) and embeds a sentence; the CPU code llama.cpp
     chose is printed, and what each graphics card did in ELI's own test of it;
  2. ELI's voice (Kokoro, from the app's own files) says a sentence into samples: no audio device;
  3. speech input (faster-whisper) transcribes them, with the model the job fetched;
  4. the wake word's feature models (eli/perception/wake_features) run on a second of them;
  5. the memory index takes a few passages and finds the one a question is about;
  6. PyTorch is imported after all of that and runs one operation (an Intel Mac's app has none: PyTorch
     makes no build for one);
  7. the picture engine draws one step of a picture with a model made here, a few numbers wide (no build without
     PyTorch does);
  8. the embedder and speech input run once more.

An exception, a step that hears or finds nothing it should, or a native crash ends the process with a
status other than 0. Each line is also written to REPORT as it happens: a windowed ELI.exe has no
console, and a crash still shows how far it got.

usage: <the built app> -I packaging/pyinstaller/use_check.py WHISPER_MODEL_DIR REPORT
"""
import os
import re
import sys
import threading
import time
from pathlib import Path

SENTENCE = "The bus to the harbour leaves at noon from the station on the hill."
PASSAGES = (
    "The kettle is kept in the cupboard above the sink.",
    SENTENCE,
    "Tomatoes grow best in a sunny spot with plenty of water.",
)
QUESTION = "When does the bus to the harbour leave?"
MATRIX_SIDE = 4
BACKGROUND_THREADS = ("eli-vs-rebuild", "stt-hints")

_report = None


def say(line: str) -> None:
    print(line, flush=True)
    with open(_report, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def timed(name: str, fn, *args):
    start = time.perf_counter()
    result = fn(*args)
    say(f"{name}: {time.perf_counter() - start:.2f} s")
    return result


def _inside_the_app(path) -> None:
    """A file the check reads from the app must be the app's own copy, not one from the data folder."""
    if not getattr(sys, "frozen", False):
        return
    app = Path(os.path.commonpath([Path(sys.executable).resolve().parent, Path(sys._MEIPASS).resolve()]))
    if app not in Path(path).resolve().parents:
        raise RuntimeError(f"{path} is not inside the app ({app})")


OPENMP = r"^(?:lib)?(?:g|i|vc)?omp(?:\d|[-._]|$)"


def loaded_libraries(pattern: str) -> list:
    """The native libraries loaded in this process whose file name (in lower case) matches `pattern`."""
    paths = set()
    if sys.platform.startswith("linux"):
        with open("/proc/self/maps", encoding="utf-8", errors="replace") as f:
            paths = {parts[5].strip() for parts in (line.split(None, 5) for line in f) if len(parts) == 6}
    elif sys.platform == "darwin":
        import ctypes
        dyld = ctypes.CDLL(None)
        dyld._dyld_image_count.restype = ctypes.c_uint32
        dyld._dyld_get_image_name.restype = ctypes.c_char_p
        dyld._dyld_get_image_name.argtypes = [ctypes.c_uint32]
        paths = {dyld._dyld_get_image_name(i).decode("utf-8", "replace") for i in range(dyld._dyld_image_count())}
    elif sys.platform == "win32":
        import ctypes
        import ctypes.wintypes as w
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = w.HANDLE
        k32.K32EnumProcessModules.argtypes = [w.HANDLE, ctypes.POINTER(w.HMODULE), w.DWORD, ctypes.POINTER(w.DWORD)]
        k32.K32GetModuleFileNameExW.argtypes = [w.HANDLE, w.HMODULE, w.LPWSTR, w.DWORD]
        proc, need = k32.GetCurrentProcess(), w.DWORD()
        k32.K32EnumProcessModules(proc, None, 0, ctypes.byref(need))
        mods = (w.HMODULE * (need.value // ctypes.sizeof(w.HMODULE)))()
        k32.K32EnumProcessModules(proc, mods, ctypes.sizeof(mods), ctypes.byref(need))
        buf = ctypes.create_unicode_buffer(32768)
        for mod in mods:
            if mod and k32.K32GetModuleFileNameExW(proc, mod, buf, len(buf)):
                paths.add(buf.value)
    return sorted({os.path.basename(p) for p in paths if re.search(pattern, os.path.basename(p).lower())})


def load_embedder():
    from eli.memory import vector_store
    if not vector_store.FAISS_AVAILABLE:
        raise RuntimeError("faiss is not in the app")
    path = vector_store.resolve_embedder_path()
    _inside_the_app(path)
    vector_store.embedder_placement = vector_store.embedder_in_ram
    store = vector_store.VectorStore()
    if store._embedder is None:
        raise RuntimeError(f"the embedder did not load: {store._embedder_error}")
    layers = store._embedder.get_llm().model_params.n_gpu_layers
    say(f"embedder: {os.path.basename(path)}, n_gpu_layers={layers}")
    if layers:
        raise RuntimeError("the embedder was placed on a GPU")
    return store


def embed(store):
    import numpy as np
    vec = store.embed_text(SENTENCE)
    if vec is None or len(vec) != store._dim or not np.isfinite(vec).all() or not np.any(vec):
        raise RuntimeError(f"the embedder gave no usable vector: {None if vec is None else len(vec)}")


WANTED_CPU_FEATURE = {"x86_64": "AVX2", "amd64": "AVX2", "arm64": "DOTPROD"}


def processor_has(feature: str):
    """Whether this processor (and its system) runs `feature`; None when this cannot be read here."""
    import ctypes
    if sys.platform.startswith("linux") and feature == "AVX2":
        from eli.core.llama_cpu_compat import _linux_cpu_flags
        return "avx2" in _linux_cpu_flags()
    if sys.platform == "win32":
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent({"AVX2": 40, "DOTPROD": 43}[feature]))
    if sys.platform == "darwin":
        name = {"AVX2": b"hw.optional.avx2_0", "DOTPROD": b"hw.optional.arm.FEAT_DotProd"}[feature]
        value, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
        if ctypes.CDLL(None).sysctlbyname(name, ctypes.byref(value), ctypes.byref(size), None, ctypes.c_size_t(0)):
            return False
        return bool(value.value)
    return None


def cpu_code() -> None:
    import platform
    from llama_cpp import llama_cpp as lc
    info = lc.llama_print_system_info().decode("utf-8", "replace").strip()
    say("llama.cpp: " + info)
    say("llama.cpp's CPU backend: " + (", ".join(loaded_libraries(r"ggml-cpu")) or "none loaded"))
    feature = WANTED_CPU_FEATURE.get(platform.machine().lower())
    if feature and processor_has(feature) and f"{feature} = 1" not in info:
        raise RuntimeError(f"this processor has {feature} and llama.cpp's CPU code does not use it")


def graphics_card() -> None:
    """Every card is tried and the outcome told; one that answers wrongly is left out, which is no fault of the app."""
    from eli.core import card_check
    for line in card_check.summary().splitlines():
        say(line)


def speak():
    from eli.perception import tts_kokoro
    from eli.runtime import voice_assets
    if tts_kokoro._engine(fetch=False) is None:
        raise RuntimeError(f"the voice did not load from the app's files: {tts_kokoro.load_error()}")
    _inside_the_app(voice_assets.kokoro_files()["model"])
    samples = tts_kokoro.synthesize(SENTENCE)
    if samples is None or not len(samples):
        raise RuntimeError("the voice said nothing")
    from eli.perception.audio_samples import SPEECH_RATE, resample
    say(f"voice: {len(samples) / tts_kokoro.SAMPLE_RATE:.2f} s of speech")
    return resample(samples, tts_kokoro.SAMPLE_RATE, SPEECH_RATE)


def _words(text: str) -> set:
    return set(re.findall(r"[a-z]+", str(text or "").lower()))


def listen(speech) -> None:
    from eli.perception import local_whisper_stt
    heard = local_whisper_stt._transcribe_with_fallback(speech, "en")
    say(f"heard: {heard!r}")
    own = _words(SENTENCE).difference(*(_words(p) for p in PASSAGES if p != SENTENCE))
    if not _words(heard) & own:
        raise RuntimeError("speech input heard none of the sentence's words")


def wake_features(speech) -> None:
    import numpy as np
    from eli.perception import wakeword
    from eli.perception.audio_samples import SPEECH_RATE
    clip = wakeword._to_int16(wakeword._fix_len(speech[:SPEECH_RATE]))
    features = wakeword._embed(clip[None, :])
    if features.ndim != 3 or features.shape[0] != 1 or not np.isfinite(features).all():
        raise RuntimeError(f"the wake word's features came out as {features.shape}")
    say(f"wake-word features: {tuple(features.shape)}")


def search(store) -> None:
    for i, text in enumerate(PASSAGES):
        if not store.add(text, {"memory_id": i}):
            raise RuntimeError(f"the memory index did not take {text!r}")
    hits = store.search(QUESTION, top_k=len(PASSAGES))
    if not hits or hits[0].get("text") != SENTENCE:
        raise RuntimeError(f"the memory index answered {QUESTION!r} with {[h.get('text') for h in hits]}")


def torch_op() -> None:
    import platform
    from importlib.util import find_spec
    if sys.platform == "darwin" and platform.machine() == "x86_64" and find_spec("torch") is None:
        say("no PyTorch in this app: it has no build for Intel Macs")
        return
    import numpy as np
    import torch
    side = MATRIX_SIDE
    x = torch.arange(side * side, dtype=torch.float32).reshape(side, side)
    want = np.arange(side * side, dtype=np.float32).reshape(side, side)
    if float((x @ x).sum()) != float((want @ want).sum()):
        raise RuntimeError("PyTorch multiplied two matrices wrong")
    say(f"PyTorch {torch.__version__}, {torch.get_num_threads()} threads")


def picture() -> None:
    """Every part ELI's picture engine asks of its packages, on a model with no meaning: no weights are downloaded."""
    from importlib.util import find_spec
    if find_spec("torch") is None:
        return
    import torch
    from diffusers import AutoencoderKL, DDIMScheduler, StableDiffusionPipeline, UNet2DConditionModel
    from transformers import CLIPTextConfig, CLIPTextModel
    wide, side = 32, 8
    words = CLIPTextModel(CLIPTextConfig(hidden_size=wide, intermediate_size=wide, num_attention_heads=2, num_hidden_layers=1,
                                         vocab_size=side, max_position_embeddings=side)).eval()
    unet = UNet2DConditionModel(sample_size=side, block_out_channels=(wide, wide), layers_per_block=1, norm_num_groups=side,
                                cross_attention_dim=wide, attention_head_dim=2, down_block_types=("DownBlock2D", "CrossAttnDownBlock2D"),
                                up_block_types=("CrossAttnUpBlock2D", "UpBlock2D"))
    pipe = StableDiffusionPipeline(vae=AutoencoderKL(block_out_channels=(wide,), norm_num_groups=side), text_encoder=words, tokenizer=None,
                                   unet=unet, scheduler=DDIMScheduler(clip_sample=False), safety_checker=None, feature_extractor=None,
                                   requires_safety_checker=False)
    with torch.no_grad():
        said = words(torch.arange(side)[None]).last_hidden_state
    drawn = pipe(prompt_embeds=said, guidance_scale=1.0, num_inference_steps=1).images
    if len(drawn) != 1 or drawn[0].size != (side, side):
        raise RuntimeError(f"the picture engine gave {drawn}")


def main(whisper_model: str, report: str) -> None:
    global _report
    _report = report
    Path(report).write_text("", encoding="utf-8")
    os.environ.update(ELI_WHISPER_MODEL=str(Path(whisper_model).resolve()), ELI_WHISPER_DEVICE="cpu",
                      ELI_WHISPER_LOCAL_ONLY="1")
    say(f"{sys.platform}, {sys.executable}")
    start = time.perf_counter()
    store = timed("embedder load", load_embedder)
    timed("embed", embed, store)
    cpu_code()
    timed("graphics card", graphics_card)
    speech = timed("voice", speak)
    timed("speech input", listen, speech)
    timed("wake-word features", wake_features, speech)
    timed("memory index", search, store)
    timed("PyTorch", torch_op)
    timed("picture", picture)
    timed("embed again", embed, store)
    timed("speech input again", listen, speech)
    say("OpenMP runtimes loaded: " + (", ".join(loaded_libraries(OPENMP)) or "none"))
    store.close()
    for t in threading.enumerate():
        if t.name in BACKGROUND_THREADS:
            say(f"waiting for {t.name}")
            t.join()
    say(f"use check passed in {time.perf_counter() - start:.2f} s")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:3])
    except BaseException:
        if _report:
            import traceback
            say(traceback.format_exc())
        raise
