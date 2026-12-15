"""The dedicated MCP page on ELI's own web server."""
from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import api.server as srv  # noqa: E402


def _client():
    return TestClient(srv.app, base_url="http://127.0.0.1")



def test_mcp_page_is_served():
    r = _client().get("/mcp")
    assert r.status_code == 200
    body = r.text
    assert "Model Context Protocol" in body
    assert "ELI as a server" in body


def test_mcp_page_is_theme_aware_like_the_rest_of_the_ui():
    body = _client().get("/mcp").text
    assert "eli_theme" in body and 'data-theme' in body


def test_mcp_page_is_linked_from_the_chat_ui():
    """A page nobody can find is not attached to anything."""
    assert 'href="/mcp"' in _client().get("/").text


def test_mcp_json_endpoints_sit_behind_the_same_token_gate():
    c = _client()
    for path in ("/v1/mcp/status", "/v1/mcp/tools"):
        assert c.get(path).status_code == 401, f"{path} must not be open to a LAN caller"


def test_mcp_json_endpoints_answer_when_authenticated(monkeypatch):
    monkeypatch.setenv("ELI_API_TOKEN", "testtok")
    c = _client()
    h = {"Authorization": "Bearer testtok"}
    st = c.get("/v1/mcp/status", headers=h)
    assert st.status_code == 200 and "servers" in st.json()
    tl = c.get("/v1/mcp/tools", headers=h)
    assert tl.status_code == 200 and "tools" in tl.json()


def test_mcp_status_endpoint_survives_a_broken_client(monkeypatch):
    """The page must degrade to a reported error, never a 500."""
    monkeypatch.setenv("ELI_API_TOKEN", "testtok")
    import eli.integrations.mcp.client as mc
    def boom(*a, **k):
        raise RuntimeError("config exploded")
    monkeypatch.setattr(mc, "status", boom)
    r = _client().get("/v1/mcp/status", headers={"Authorization": "Bearer testtok"})
    assert r.status_code == 200
    assert "config exploded" in r.json().get("error", "")
