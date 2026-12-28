"""A scrap of speech ("ply") is asked for again; a typed word, or a spoken one that says it all ("thanks"), is not a scrap."""
import contextvars
import os
import pathlib
import subprocess
import sys
import textwrap

from eli.execution.router_enhanced import route
from eli.kernel.request_context import input_channel_var

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _route_as(channel, text):
    def run():
        input_channel_var.set(channel)
        return route(text)
    return contextvars.copy_context().run(run)


def test_typed_thanks_is_conversation():
    r = _route_as("typed", "thanks")
    assert r["action"] == "CHAT" and r["args"]["message"] == "thanks"


def test_speech_fragments_are_still_asked_about():
    for heard in ("ply", "here i wi-", "th"):
        assert route(heard)["action"] == "NOOP" and _route_as("typed", heard)["action"] == "CHAT", heard


def test_a_word_that_says_it_all_is_no_fragment():
    for heard in ("thanks", "cheers", "why", "okay", "goodbye"):
        assert route(heard)["action"] == "CHAT", heard


_API_DRIVER = textwrap.dedent("""
    import os
    os.environ.pop("ELI_API_TOKEN", None)
    os.environ["ELI_API_ALLOW_TOKENLESS"] = "1"
    from fastapi.testclient import TestClient
    import api.server as S
    import eli.perception.local_whisper_stt as W
    from eli.kernel.request_context import input_channel_var
    seen = []
    class Engine:
        def process(self, text, **kw):
            seen.append(input_channel_var.get())
            return {"response": "ok"}
    S.get_engine = lambda: Engine()
    W.transcribe_file = lambda path: "thanks"
    c = TestClient(S.app, base_url="http://127.0.0.1")
    assert c.post("/v1/voice/stt?ext=wav", content=b"RIFF").json()["text"] == "thanks"
    for said in ("thanks", "thanks", "cheers"):
        assert c.post("/v1/chat", json={"message": said}).status_code == 200
    assert seen == ["spoken", "typed", "typed"], seen
    print("CHANNEL_OK")
""")


def test_the_api_says_what_was_typed_and_what_was_heard():
    """A one-word message typed in the web page got "I only caught …": only the window marked typing. What the
    server's own speech-to-text heard from a caller is spoken, once; every other message is typed."""
    r = subprocess.run([sys.executable, "-c", _API_DRIVER], cwd=str(ROOT), capture_output=True, text=True,
                       env={k: v for k, v in os.environ.items() if not k.startswith("ELI_API_")})
    assert r.returncode == 0 and "CHANNEL_OK" in r.stdout, f"{r.stdout[-1500:]}\n{r.stderr[-2500:]}"
