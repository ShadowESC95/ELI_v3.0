"""/v1/chat/completions, which ELI's products ask: answered as it was asked, by a real (very small, meaningless) model."""
import json

import pytest

pytest.importorskip("fastapi")
llama_cpp = pytest.importorskip("llama_cpp")
from fastapi.testclient import TestClient

CONTEXT = 1024


@pytest.fixture(scope="module")
def small(tmp_path_factory):
    from eli.core.gguf_file import tiny_llama
    path = tiny_llama(tmp_path_factory.mktemp("model") / "small.gguf", context=CONTEXT)
    return llama_cpp.Llama(str(path), n_ctx=CONTEXT, n_gpu_layers=0, verbose=False)


@pytest.fixture
def client(small, monkeypatch):
    import api.server as srv
    from eli.cognition import gguf_inference as model
    monkeypatch.setattr(model, "_llm", small)
    monkeypatch.setenv("ELI_API_ALLOW_TOKENLESS", "1")
    return TestClient(srv.app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))


def _said(*turns):
    return [{"role": who, "content": text} for who, text in turns]


ASKED = _said(("system", "Be brief."), ("user", "What colour is grass?"))


def _ask(client, **asked):
    got = client.post("/v1/chat/completions", json=asked)
    return got, (got.json() if got.status_code != 200 or "stream" not in asked else None)


def test_the_length_asked_for_is_kept_and_what_was_used_is_counted(client):
    _, out = _ask(client, messages=ASKED, max_tokens=7, temperature=0)
    assert out["choices"][0]["finish_reason"] == "length"
    used = out["usage"]
    assert 0 < used["completion_tokens"] <= 7 and used["prompt_tokens"] > len("Be brief.What colour is grass?"), "a token a byte here"
    assert used["total_tokens"] == used["prompt_tokens"] + used["completion_tokens"]


def test_a_form_asked_for_is_kept(client):
    shape = {"type": "object", "properties": {"grass": {"enum": ["green", "red"]}}, "required": ["grass"], "additionalProperties": False}
    _, out = _ask(client, messages=ASKED, max_tokens=200, temperature=0, response_format={"type": "json_schema", "json_schema": {"schema": shape}})
    assert json.loads(out["choices"][0]["message"]["content"])["grass"] in ("green", "red")
    _, out = _ask(client, messages=ASKED, max_tokens=40, response_format={"type": "json_object"})
    assert out["choices"][0]["message"]["content"].startswith("{")


def test_what_does_not_fit_is_refused_and_older_turns_give_way(client):
    long = "grass " * CONTEXT
    got, out = _ask(client, messages=_said(("user", long)))
    assert got.status_code == 400 and str(CONTEXT) in out["detail"]
    got, out = _ask(client, messages=_said(("system", "Be brief."), ("user", long), ("assistant", "Yes."), ("user", "And the sky?")), max_tokens=3)
    assert got.status_code == 200 and out["usage"]["prompt_tokens"] < CONTEXT
    got, _ = _ask(client, messages=[])
    assert got.status_code == 400


def test_a_stream_ends_with_why_it_ended(client):
    got, _ = _ask(client, messages=ASKED, max_tokens=5, stream=True)
    frames = [line[6:] for line in got.text.split("\n\n") if line.startswith("data: ")]
    assert frames[-1] == "[DONE]" and json.loads(frames[-2])["choices"][0]["finish_reason"] == "length"


def test_the_model_is_named_with_the_context_it_is_loaded_with(client):
    one, = client.get("/v1/models").json()["data"]
    assert one["id"] == "eli-local" and one["loaded"] and one["context_window"] == CONTEXT


def test_nothing_asked_here_is_a_turn_of_a_conversation(client, monkeypatch):
    import api.server as srv
    monkeypatch.setattr(srv, "get_engine", lambda: pytest.fail("the conversation engine was asked"))
    for stream in (False, True):
        got = client.post("/v1/chat/completions", json={"messages": _said(("system", "You review code."), ("user", "my name is Sam")), "max_tokens": 2, "stream": stream})
        assert got.status_code == 200


def test_a_research_answer_reads_as_many_passages_as_fit(client, monkeypatch, tmp_path):
    """The passages are documents, never a turn; the least relevant are left out when they do not all fit, and a passage too long by
    itself is said to be."""
    import api.server as srv
    from eli.cognition import persona
    from eli.runtime import research_corpus
    monkeypatch.setattr(srv, "get_engine", lambda: pytest.fail("the conversation engine was asked"))
    monkeypatch.setattr(persona, "get_persona", lambda: "Be brief.")
    hits = lambda *sizes: {"ok": True, "hits": [{"source": f"{n}.txt", "text": "tide " * size, "score": 0.9} for n, size in enumerate(sizes)]}   # noqa: E731
    for sizes, read in (((10, CONTEXT), ["0.txt"]), ((CONTEXT,), ["0.txt"])):
        monkeypatch.setattr(research_corpus, "query", lambda *_a, sizes=sizes, **_k: hits(*sizes))
        out = client.post("/v1/research/query", json={"corpus": "c", "question": "when?"}).json()
        assert [s["source"] for s in out["sources"]] == read
        assert ("longer than the local model can read" in out["answer"]) is (len(sizes) == 1)


def test_a_stream_left_half_way_frees_the_model(client):
    from eli.cognition import gguf_inference as model
    from eli.runtime.completions import Answer
    from types import SimpleNamespace as Said
    import threading
    pieces = Answer([Said(role="system", content="Be brief."), Said(role="user", content="What colour is grass?")], max_tokens=200, temperature=0).pieces()
    next(pieces)
    pieces.close()
    free = []
    asker = threading.Thread(target=lambda: free.append(model._LLM_CALL_LOCK.acquire(timeout=5)) or model._LLM_CALL_LOCK.release())
    asker.start(); asker.join()
    assert free == [True]


@pytest.mark.parametrize("stream", [False, True])
def test_what_another_program_is_answered_is_not_written_in_elis_log(client, caplog, stream):
    """The start of every answer went into ELI's log: of ELI Legal's too, which is material of a case."""
    import logging

    from eli.cognition import gguf_inference as model
    caplog.set_level(logging.DEBUG)
    logging.getLogger("eli").propagate = True
    _ask(client, messages=ASKED, max_tokens=40, temperature=0, stream=stream)
    assert "RAW_" not in caplog.text and "grass" not in caplog.text
    "".join(str(p) for p in model.generate("What colour is grass?", system="Be brief.", max_tokens=40, temperature=0, stream=True))
    assert "RAW_HEAD" in caplog.text, "ELI's own turns are still followed"
