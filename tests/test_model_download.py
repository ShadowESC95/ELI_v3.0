"""The models the setup offers: chat and vision models by the owner's hardware tiers and each tier's roles
(fast, normal, large), embedders by role, each under a licence a paid product may carry, each checked by its
published SHA-256 and kept with its licence, each judged against the machine before it is downloaded. The
first-run offer gave one model only, judged by free VRAM alone, so a mixture of experts that runs on an 8 GB
card with its experts in RAM (the owner's 35B-A3B on one 2060 Super) was never offered there, a Qwen Research
model (no commercial use) was the pick of a machine with no GPU, and there was no choice of embedder or vision
model at all."""
from __future__ import annotations

import hashlib
import io
import re

import pytest

from eli.core import model_download as md
from eli.runtime.model_licences import TEXTS

_G = 2 ** 30
_OWNER = {"gpu": 7.6 * _G, "ram": 20 * _G, "shared": False}      # one 8 GB card, 32 GB of RAM
_SMALL = {"gpu": 3.6 * _G, "ram": 12 * _G, "shared": False}      # a 4 GB laptop GPU
_NO_GPU = {"gpu": 0.0, "ram": 12 * _G, "shared": False}
_MAC = {"gpu": 0.0, "ram": 12 * _G, "shared": True}               # Apple silicon: graphics share the RAM


def test_every_offered_model_is_pinned_checked_and_licensed_for_a_paid_product():
    for e in md.CATALOG + md.EMBEDDERS + md.VISION_MODELS:
        assert e["licence"] in ("Apache-2.0", "MIT"), e["key"]
        if e.get("licence_text"):
            assert (TEXTS / e["licence_text"]).is_file(), e["key"]
        else:
            assert (TEXTS / f"{e['licence']}.txt").is_file(), e["key"]
        assert re.fullmatch(r"[0-9a-f]{40}", e["revision"]), e["key"]
        for f in e["files"]:
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and f["size"] > 0, e["key"]
            assert re.match(r"https://huggingface\.co/[^/]+/[^/]+/resolve/[0-9a-f]{40}/", f["url"]), e["key"]
        if e["kind"] == "chat":
            assert f"/{e['repo']}/resolve/{e['revision']}/" in e["url"]
        if e["kind"] != "embedder":
            assert e["facts"]["parameters"] > 1 and e["facts"]["kv_mb_per_token"] is not None, e["key"]
    assert not [e for e in md.CATALOG if "qwen2.5" in e["key"]], "the Qwen Research 3B allows no paid use"


def test_each_tier_offers_several_models_in_every_role_and_every_pick_is_in_the_catalogue():
    """Five or more chat models a tier (one or two fast, one to three normal, one to three large), a vision
    model in each role, and the embedders in each role."""
    for t in md.HARDWARE_TIERS:
        chat = md.tier_picks(t, "chat")
        assert len(chat) >= 5 and {r for r, _ in chat} == set(md.ROLES), t["label"]
        assert sum(1 for r, _ in chat if r == "fast") <= 2, t["label"]
        assert {r for r, _ in md.tier_picks(t, "vision")} == set(md.ROLES), t["label"]
        named = [k for kind in ("chat", "vision") for keys in t[kind].values() for k in keys]
        assert len(named) == len(md.tier_picks(t, "chat")) + len(md.tier_picks(t, "vision")), "a pick not in the catalogue"
    assert {o["role"] for o in md.embedder_options()} == set(md.ROLES)
    assert md.machine_tier(_NO_GPU)["key"] == md.machine_tier(_MAC)["key"] == "t0"
    assert md.machine_tier(_SMALL)["key"] == "t1" and md.machine_tier(_OWNER)["key"] == "t2"


def test_a_mixture_of_experts_runs_with_its_experts_in_ram_on_a_small_card():
    by_key = {e["key"]: e for e in md.CATALOG}
    assert md.placement(by_key["qwen3.6-35b-a3b"], _OWNER) == "experts_in_ram"
    assert md.placement(by_key["gpt-oss-20b"], _SMALL) == "experts_in_ram"
    assert md.placement(by_key["qwen3.5-9b"], _OWNER) == "gpu"
    assert md.placement(by_key["gpt-oss-120b"], _OWNER) == "too_big"
    assert {md.placement(e, _NO_GPU) for e in md.CATALOG} <= {"cpu", "too_big"}
    # a Mac's graphics share its RAM: not "on the processor"
    assert {md.placement(e, _MAC) for e in md.CATALOG} <= {"shared", "too_big"}


def test_the_recommendation_is_the_most_capable_model_the_gpu_runs_and_one_is_offered_once():
    best = md.recommend(_OWNER)
    assert md.placement(best, _OWNER) in ("gpu", "experts_in_ram")
    assert best["key"] == "qwen3.6-35b-a3b"
    offered = md.options(_OWNER)
    picks = {e["key"] for t in md.HARDWARE_TIERS for _, e in md.tier_picks(t, "chat")}
    assert sorted(o["entry"]["key"] for o in offered) == sorted(picks)
    assert [o["entry"]["key"] for o in offered if o["recommended"]] == [best["key"]]
    assert offered[0]["tier"] == md.machine_tier(_OWNER)["key"]
    assert md.placement(md.recommend(_NO_GPU), _NO_GPU) == "cpu"


def test_without_a_gpu_the_recommendation_reads_no_more_per_token_than_an_everyday_model():
    """On the processor a reply waits on what each token reads: a mixture of experts can be larger and as
    quick, and Gemma's "E2B" (a 5B by parameters, a 2B by what it computes) is not taken for the larger."""
    small = md.recommend(_NO_GPU)
    normal = [e for r, e in md.tier_picks(md.HARDWARE_TIERS[0]) if r == "normal"]
    assert md._active_bytes(small) <= max(md._active_bytes(e) for e in normal)
    assert small["key"] != "gemma-4-e2b"
    big = md.recommend({"gpu": 0.0, "ram": 28 * _G, "shared": False})
    assert big["facts"]["experts"] and md._capability(big) > md._capability(small)


def test_vision_is_a_model_with_its_projector_in_a_folder_of_its_own_and_is_used_once_downloaded(tmp_path, monkeypatch):
    entry = md.get_entry("qwen3.5-4b-vision")
    assert entry["subdir"] == "vision/qwen3.5-4b-vision"
    assert [f["filename"] for f in entry["files"]] == ["Qwen3.5-4B-Q4_K_M.gguf", "mmproj-Qwen3.5-4B-F16.gguf"]
    assert md.recommend(_OWNER, "vision") in [e for r, e in md.tier_picks(md.machine_tier(_OWNER), "vision")
                                              if r == "normal"]
    saved = {}
    monkeypatch.setattr("eli.core.runtime_settings.update_settings", lambda **kw: saved.update(kw))
    md._use(entry, [tmp_path / f["filename"] for f in entry["files"]])
    assert saved == {"vision_model_path": str(tmp_path / "Qwen3.5-4B-Q4_K_M.gguf"),
                     "vision_mmproj_path": str(tmp_path / "mmproj-Qwen3.5-4B-F16.gguf")}


def test_the_embedder_chosen_is_the_one_memory_loads_with_its_own_wording(monkeypatch):
    gemma = md.get_entry("embeddinggemma-2")
    assert md.embedder_prompts("/x/" + gemma["filename"]) == ("task: search result | query: ", "title: none | text: ")
    assert md.embedder_prompts("/x/some-other-embedder.gguf") is None
    assert md.chosen_embedder()["key"] == md.EMBEDDER_DEFAULT
    monkeypatch.setattr("eli.core.runtime_settings.load_settings",
                        lambda: {"embedder_model_path": "/m/embeddings/" + gemma["filename"]})
    assert md.chosen_embedder()["key"] == "embeddinggemma-2"
    assert md.get_aux("embedder")["filename"] == gemma["filename"]
    assert [o["entry"]["key"] for o in md.embedder_options() if o["recommended"]] == ["embeddinggemma-2"]


def test_a_file_already_downloaded_is_linked_not_fetched_again(tmp_path, monkeypatch):
    body = _gguf(2 ** 20, b"m")
    monkeypatch.setattr(md, "models_dir", lambda: tmp_path)
    (tmp_path / "Same-Q4_K_M.gguf").write_bytes(body)
    f = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    target = tmp_path / "vision" / "same" / "Same-Q4_K_M.gguf"
    assert md._already_here(target, f) and target.read_bytes() == body
    other = tmp_path / "vision" / "other" / "Same-Q4_K_M.gguf"
    assert not md._already_here(other, {**f, "sha256": "0" * 64}) and not other.exists()


class _Served(io.BytesIO):
    status = 200
    headers: dict = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _gguf(n: int, fill: bytes) -> bytes:
    return b"GGUF" + fill * (n - 4)


def test_a_model_in_parts_downloads_each_checked_part_and_keeps_its_licence(tmp_path, monkeypatch):
    parts = [_gguf(2 * 2 ** 20, b"a"), _gguf(2 * 2 ** 20, b"b")]
    entry = md._pinned({
        "key": "two-parts", "name": "Two parts", "repo": "org/two-parts-GGUF", "revision": "0" * 40,
        "licence": "Apache-2.0", "note": "", "facts": {},
        "files": [{"path": f"m-0000{i + 1}-of-00002.gguf", "size": len(p), "sha256": hashlib.sha256(p).hexdigest()}
                  for i, p in enumerate(parts)]})
    served = {f["url"]: p for f, p in zip(entry["files"], parts)}
    monkeypatch.setattr(md.netguard, "guarded_urlopen", lambda req, timeout=0: _Served(served[req.full_url]))
    got = md.download_model(entry, dest_dir=tmp_path)
    assert got["ok"] and got["path"].endswith("m-00001-of-00002.gguf"), got
    assert all((tmp_path / f["filename"]).read_bytes() == p for f, p in zip(entry["files"], parts))
    licence = (tmp_path / "LICENSE.two-parts.txt").read_text(encoding="utf-8")
    assert "Licence: Apache-2.0" in licence and "org/two-parts-GGUF" in licence

    # a file that does not match its published checksum is removed, never kept as the model
    bad = md._pinned({**{k: v for k, v in entry.items() if k not in ("files", "url", "filename")},
                          "key": "bad", "files": [{"path": "bad.gguf", "size": len(parts[0]), "sha256": "f" * 64}]})
    monkeypatch.setattr(md.netguard, "guarded_urlopen", lambda req, timeout=0: _Served(parts[0]))
    got = md.download_model(bad, dest_dir=tmp_path)
    assert not got["ok"] and "checksum" in got["error"]
    assert not (tmp_path / "bad.gguf").exists() and not (tmp_path / "bad.gguf.part").exists()


@pytest.mark.parametrize("arg", ["--list"])
def test_the_terminal_list_is_by_tier_with_where_each_runs(arg, monkeypatch, capsys):
    monkeypatch.setattr(md, "machine", lambda: dict(_OWNER))
    assert md.main([arg]) == 0
    out = capsys.readouterr().out
    assert "4 to 12 GB" in out and "runs on your GPU with its experts in RAM" in out and "[recommended]" in out
    assert "Normal" in out and "Vision models" in out and "Embedders" in out and "embeddinggemma-2" in out


def test_the_licence_document_lists_the_catalogue_as_it_is():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[1] / "models" / "MODEL_LICENSES.md").read_text(encoding="utf-8")
    assert md.catalogue_markdown() in doc, "models/MODEL_LICENSES.md: write the table from catalogue_markdown()"


def test_the_first_launch_offers_a_model_for_every_job(tmp_path):
    """The first launch's dialog, built offscreen and accepted as it opens: the recommended chat model, vision
    model and embedder, each a catalogue key, and the speech model set (a fresh install had none, and the
    microphone was heard and never understood)."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    probe = (
        "import importlib.util, sys\n"
        "from PySide6.QtWidgets import QDialog\n"
        "QDialog.exec = lambda self: QDialog.Accepted\n"
        f"spec = importlib.util.spec_from_file_location('eli_entry_probe', {str(repo / 'packaging' / 'pyinstaller' / 'eli_entry.py')!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "from eli.core import model_download as md\n"
        "G = 2 ** 30\n"
        "md.machine = lambda: {'gpu': 7.6 * G, 'ram': 20 * G, 'shared': False}\n"
        "from eli.perception.local_whisper_stt import _model_settings\n"
        "print('KEYS', m._choose_models_dialog('t'))\n"
        "print('SPEECH', _model_settings()[0])\n"
    )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONPATH": str(repo)}
    out = subprocess.run([sys.executable, "-c", probe], cwd=str(tmp_path), env=env, capture_output=True, text=True,
                         timeout=300)
    assert out.returncode == 0, out.stderr[-2000:]
    lines = out.stdout.splitlines()
    keys = eval(next(line for line in lines if line.startswith("KEYS "))[5:])
    assert list(keys) == ["chat", "vision", "embedder", "speech"]
    assert {k: md.get_entry(keys[k])["kind"] for k in ("chat", "vision", "embedder")} == {
        "chat": "chat", "vision": "vision", "embedder": "embedder"}
    assert keys["chat"] == "qwen3.6-35b-a3b" and keys["embedder"] == md.EMBEDDER_DEFAULT
    assert keys["speech"] == next(line for line in lines if line.startswith("SPEECH "))[7:]
