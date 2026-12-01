"""LAN auth: loopback passes, non-loopback needs a token, unconfigured gives 503 (ADR 0042).

TestClient's default origin is the in-process sentinel `testclient`, treated as loopback;
simulating a LAN origin requires an explicit non-loopback address.
"""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from src.backend import main

LAN_ADDR = ("203.0.113.50", 51000)
TOKEN = "test-token-123"


def lan_client() -> TestClient:
    return TestClient(main.app, client=LAN_ADDR)


def test_loopback_needs_no_token(monkeypatch):
    monkeypatch.delenv("ARIA_LAN_TOKEN", raising=False)
    assert TestClient(main.app).get("/health").status_code == 200


def test_in_process_transport_counts_as_loopback(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", TOKEN)
    assert TestClient(main.app).get("/health").status_code == 200


def test_lan_is_503_when_token_not_configured(monkeypatch):
    monkeypatch.delenv("ARIA_LAN_TOKEN", raising=False)
    response = lan_client().get("/health")
    assert response.status_code == 503
    assert "ARIA_LAN_TOKEN" in response.json()["detail"]


def test_blank_token_counts_as_unset(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", "   ")
    assert lan_client().get("/health").status_code == 503


def test_lan_is_401_without_header(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", TOKEN)
    response = lan_client().get("/health")
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Aria-Token")


def test_lan_is_401_with_wrong_header(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", TOKEN)
    assert lan_client().get("/health", headers={"X-Aria-Token": "wrong"}).status_code == 401


def test_lan_is_200_with_token(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", TOKEN)
    response = lan_client().get("/health", headers={"X-Aria-Token": TOKEN})
    assert response.status_code == 200
    assert response.json()["service"] == "aria-backend"


def test_token_covers_static_mounts(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", TOKEN)
    assert lan_client().get("/console/").status_code == 401
    allowed = lan_client().get("/console/", headers={"X-Aria-Token": TOKEN})
    assert allowed.status_code == 200


def test_lan_websocket_handshake_is_rejected(monkeypatch):
    monkeypatch.setenv("ARIA_LAN_TOKEN", TOKEN)
    with pytest.raises(WebSocketDisconnect):
        with lan_client().websocket_connect("/listen"):
            pass
