
import numpy as np
from fastapi.testclient import TestClient

from src.backend import main
from src.backend.stt import FakeSTT, STTError, pcm_to_float

client = TestClient(main.app)


def _pcm(seconds: float, rate: int = 16000) -> bytes:
    t = np.linspace(0.0, seconds, int(rate * seconds), endpoint=False)
    wave = (0.1 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2")
    return wave.tobytes()


def test_pcm_resamples_to_16k():
    audio = pcm_to_float(_pcm(1.0, 24000), 24000)
    assert abs(len(audio) / 16000 - 1.0) < 0.01
    assert audio.dtype == np.float32


def test_pcm_rejects_bad_input():
    for bad in (b"", b"\x00", _pcm(0.1)):
        try:
            pcm_to_float(bad)
        except STTError:
            continue
        raise AssertionError("应当拒绝：" + repr(bad[:8]))


def test_fake_stt_returns_text_and_duration():
    result = FakeSTT("hello").transcribe(_pcm(1.0))
    assert result["text"] == "hello"
    assert 990 <= result["duration_ms"] <= 1010
    assert result["confidence"] == 0.99


def test_stt_endpoint_transcribes_pcm():
    response = client.post(
        "/stt", content=_pcm(1.0),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == main.stt.text
    assert 0.0 <= body["confidence"] <= 1.0


def test_stt_endpoint_honours_sample_rate_header():
    response = client.post(
        "/stt", content=_pcm(1.0, 24000),
        headers={"Content-Type": "application/octet-stream", "X-Sample-Rate": "24000"},
    )
    assert response.status_code == 200
    assert 990 <= response.json()["duration_ms"] <= 1010


def test_stt_endpoint_rejects_bad_audio():
    assert client.post("/stt", content=b"").status_code == 422
    assert client.post("/stt", content=_pcm(0.1)).status_code == 422
