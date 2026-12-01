
from fastapi.testclient import TestClient

from src.backend.main import VERSION, app

client = TestClient(app)


def test_health_reports_ok():
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body == {"status": "ok", "service": "aria-backend", "version": VERSION}


def test_probe_page_served_at_root():
    r = client.get("/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "M1 PROBE" in r.text
    assert 'new EventSource("/events")' in r.text
    assert 'fetch("/state")' in r.text
    assert 'fetch("/turn"' in r.text


def test_console_is_served_beside_the_probe():
    r = client.get("/console/")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert '<div id="root">' in r.text
    assert "/console/assets/" in r.text


def test_console_rive_wasm_has_the_right_mime():
    r = client.get("/console/rive/rive.wasm")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/wasm")


def test_unknown_path_is_404():
    assert client.get("/no-such-endpoint").status_code == 404
