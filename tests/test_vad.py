
import numpy as np
from fastapi.testclient import TestClient

from src.backend import main

client = TestClient(main.app)


class StubVad:
    def __init__(self, seconds: float = 1.0) -> None:
        self.speech = False
        self.seconds = seconds
        self.resets = 0

    def accept(self, pcm: bytes):
        return [(np.zeros(int(16000 * self.seconds), dtype=np.float32), self.seconds)]

    def flush(self):
        return []

    def reset(self) -> None:
        self.resets += 1


def _install(monkeypatch, vad: StubVad) -> None:
    monkeypatch.setattr(main, "make_vad", lambda: vad)


def test_transcribes_a_segment(monkeypatch):
    vad = StubVad()
    _install(monkeypatch, vad)

    with client.websocket_connect("/listen") as ws:
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(b"\x00\x00" * 1600)
        message = ws.receive_json()
        assert message["type"] == "final"
        assert message["text"] == main.stt.text


def test_short_segment_is_dropped(monkeypatch):
    vad = StubVad(seconds=0.1)
    _install(monkeypatch, vad)

    with client.websocket_connect("/listen") as ws:
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(b"\x00\x00" * 1600)
        ws.send_text('{"type":"stop"}')


def test_drops_audio_while_aria_is_busy(monkeypatch):
    vad = StubVad()
    _install(monkeypatch, vad)
    main.session.dispatch("user_input", "busy")

    with client.websocket_connect("/listen") as ws:
        assert ws.receive_json() == {"type": "ready"}
        ws.send_bytes(b"\x00\x00" * 1600)

    assert vad.resets >= 1
