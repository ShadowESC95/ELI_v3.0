"""The server's door to what ELI's applications share (/v1/bundles/{id}/shared): kept, read back,
refused where the application may not share it, and forgotten."""
from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from api.server import app  # noqa: E402


@pytest.fixture
def client(monkeypatch, tmp_path):
    import eli.runtime.api_users as api_users
    from eli.bundles import shared_memory

    monkeypatch.setattr(api_users, "rbac_enabled", lambda: False, raising=False)
    monkeypatch.setenv("ELI_API_ALLOW_TOKENLESS", "1")
    monkeypatch.delenv("ELI_API_TOKEN", raising=False)
    monkeypatch.setattr(shared_memory, "folder", lambda: tmp_path / "bundles")
    return TestClient(app, base_url="http://127.0.0.1")


def test_an_application_shares_reads_back_and_forgets(client):
    made = client.post("/v1/bundles/creation/shared", json={
        "category": "work", "title": "Made a 30 s ad for Northwind", "refs": {"path": "/out/ad.mp4"}})
    assert made.status_code == 200 and made.json()["ok"]
    got = client.get("/v1/bundles/creation/shared").json()
    assert [r["title"] for r in got["records"]] == ["Made a 30 s ad for Northwind"]
    assert got["allowed"] == {"work": 730, "preferences": None}
    assert got["dated"]
    client.post("/v1/bundles/creation/shared", json={"category": "work", "title": "Made earlier", "at": 1_790_000_000})
    assert client.get("/v1/bundles/creation/shared").json()["records"][-1]["at"] == 1_790_000_000
    client.delete(f"/v1/bundles/creation/shared?id={client.get('/v1/bundles/creation/shared').json()['records'][-1]['id']}")
    gone = client.delete("/v1/bundles/creation/shared").json()
    assert gone["forgotten"] == 1 and client.get("/v1/bundles/creation/shared").json()["records"] == []


def test_eli_legal_is_refused_anything_but_its_practitioners_preferences(client):
    refused = client.post("/v1/bundles/legal/shared", json={"category": "work", "title": "Smith v Jones"})
    assert refused.status_code == 403
    kept = client.post("/v1/bundles/legal/shared", json={
        "category": "preferences", "title": "Report style", "text": "footnoted citations", "key": "report"})
    assert kept.status_code == 200
