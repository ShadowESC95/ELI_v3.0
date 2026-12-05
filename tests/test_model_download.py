"""The chat models the setup offers: by the owner's hardware tiers, each under a licence a paid product may
carry, each checked by its published SHA-256 and kept with its licence, each judged against the machine
before it is downloaded. The first-run offer gave one model only, judged by free VRAM alone, so a mixture
of experts that runs on an 8 GB card with its experts in RAM (the owner's 35B-A3B on one 2060 Super) was
never offered there, and a Qwen Research model (no commercial use) was the pick of a machine with no GPU."""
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


def test_every_offered_model_is_pinned_checked_and_licensed_for_a_paid_product():
    for e in md.CATALOG:
        assert e["licence"] in ("Apache-2.0", "MIT"), e["key"]
        if e.get("licence_text"):
            assert (TEXTS / e["licence_text"]).is_file(), e["key"]
        else:
            assert (TEXTS / f"{e['licence']}.txt").is_file(), e["key"]
        assert re.fullmatch(r"[0-9a-f]{40}", e["revision"]), e["key"]
        for f in e["files"]:
            assert re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) and f["size"] > 0, e["key"]
            assert f["url"].startswith(f"https://huggingface.co/{e['repo']}/resolve/{e['revision']}/")
        assert e["facts"]["parameters"] > 1 and e["facts"]["kv_mb_per_token"] is not None, e["key"]
    assert not [e for e in md.CATALOG if "qwen2.5" in e["key"]], "the Qwen Research 3B allows no paid use"


def test_each_hardware_tier_offers_several_models():
    for t in md.HARDWARE_TIERS:
        assert len([e for e in md.CATALOG if t["key"] in e["tiers"]]) >= 3, t["label"]


def test_a_mixture_of_experts_runs_with_its_experts_in_ram_on_a_small_card():
    by_key = {e["key"]: e for e in md.CATALOG}
    assert md.placement(by_key["qwen3.6-35b-a3b"], _OWNER) == "experts_in_ram"
    assert md.placement(by_key["gpt-oss-20b"], _SMALL) == "experts_in_ram"
    assert md.placement(by_key["qwen3.5-9b"], _OWNER) == "gpu"
    assert md.placement(by_key["gpt-oss-120b"], _OWNER) == "too_big"
    assert {md.placement(e, _NO_GPU) for e in md.CATALOG} <= {"cpu", "too_big"}


def test_the_recommendation_is_the_most_capable_model_the_gpu_runs_and_one_is_offered_once():
    best = md.recommend(_OWNER)
    assert md.placement(best, _OWNER) in ("gpu", "experts_in_ram")
    assert best["key"] == "qwen3.6-35b-a3b"
    offered = md.options(_OWNER)
    assert sorted(o["entry"]["key"] for o in offered) == sorted(e["key"] for e in md.CATALOG)
    assert [o["entry"]["key"] for o in offered if o["recommended"]] == [best["key"]]
    assert offered[0]["tier"] == md.machine_tier(_OWNER)["key"]
    assert md.placement(md.recommend(_NO_GPU), _NO_GPU) == "cpu"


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
    entry = md._chat_entry({
        "key": "two-parts", "name": "Two parts", "repo": "org/two-parts-GGUF", "revision": "0" * 40,
        "licence": "Apache-2.0", "tiers": ["t1"], "note": "", "facts": {},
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
    bad = md._chat_entry({**{k: v for k, v in entry.items() if k not in ("files", "url", "filename")},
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


def test_the_licence_document_lists_the_catalogue_as_it_is():
    from pathlib import Path
    doc = (Path(__file__).resolve().parents[1] / "models" / "MODEL_LICENSES.md").read_text(encoding="utf-8")
    assert md.catalogue_markdown() in doc, "models/MODEL_LICENSES.md: write the table from catalogue_markdown()"
