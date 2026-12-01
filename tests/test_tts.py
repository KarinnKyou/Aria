
import asyncio
import pathlib
import wave

import httpx
import pytest

from src.backend import main
from src.backend.events import EventBus
from src.backend.llm import FakeLLM
from src.backend.state import Session
from src.backend.tts import FakeTTS
from src.backend.turns import TurnRunner


def _rig(tmp_path: pathlib.Path, grace_ms: int = 1000):
    tts = FakeTTS(tmp_path / "audio", ms_per_char=1)
    bus = EventBus()
    session = Session(bus=bus)
    runner = TurnRunner(session, bus, FakeLLM(), tts,
                        chunk_delay_ms=0, playback_grace_ms=grace_ms)
    return runner, bus, session, tts


def _payloads(bus: EventBus, event: str) -> list[dict]:
    return [m[2] for m in bus.history() if m[1] == event]


async def _ack_until_done(runner, bus):
    seen: set[str] = set()
    while True:
        for msg in bus.history():
            if msg[1] == "speech.chunk":
                utt = msg[2]["utterance_id"]
                if utt not in seen:
                    seen.add(utt)
                    runner.mark_played(utt)
        await asyncio.sleep(0.005)



def test_split_and_duration(tmp_path):
    tts = FakeTTS(tmp_path, ms_per_char=60)
    assert tts.split("One. Two! Three?") == ["One.", "Two!", "Three?"]
    assert tts.split("no punctuation") == ["no punctuation"]
    assert tts.duration_ms("ab") == 300
    assert tts.duration_ms("a" * 10) == 600


def test_fake_tts_overwrites_stale_file_for_reused_utterance_id(tmp_path):
    tts = FakeTTS(tmp_path, ms_per_char=60)
    tts.synth("utt_0001_01", "Hi.")
    first_size = (tmp_path / "utt_0001_01.wav").stat().st_size
    tts.synth("utt_0001_01", "This sentence is much longer than the first one.")
    second_size = (tmp_path / "utt_0001_01.wav").stat().st_size
    assert second_size > first_size


class _BrokenTTS(FakeTTS):
    def synth(self, utterance_id: str, sentence: str) -> tuple[str, int]:
        raise RuntimeError("tts down")


def test_tts_failure_falls_back_to_text(tmp_path):
    asyncio.run(_tts_down(tmp_path))


async def _tts_down(tmp_path):
    bus = EventBus()
    session = Session(bus=bus)
    runner = TurnRunner(session, bus, FakeLLM(),
                        _BrokenTTS(tmp_path / "audio", ms_per_char=1),
                        chunk_delay_ms=0, playback_grace_ms=0)

    await runner.start("hello")
    await runner.wait()

    assert _payloads(bus, "text.done")[-1]["text"] == "You said: hello"
    degraded = _payloads(bus, "aria.degraded")
    assert degraded and degraded[-1]["capability"] == "tts"
    assert _payloads(bus, "speech.done")
    assert session.state == "idle"


def test_synth_writes_playable_wav(tmp_path):
    tts = FakeTTS(tmp_path, ms_per_char=60)
    url, duration = tts.synth("utt_0001_01", "Hello there.")
    assert url == "/audio/utt_0001_01"
    path = tts.path("utt_0001_01")
    with wave.open(str(path), "rb") as wav:
        assert wav.getnchannels() == 1
        assert wav.getframerate() == 24000
        assert wav.getsampwidth() == 2
        assert round(1000 * wav.getnframes() / wav.getframerate()) == duration
    assert tts.path("../etc/passwd") is None



def test_turn_waits_for_playback_ack_before_idle(tmp_path):
    asyncio.run(_ack_flow(tmp_path))


async def _ack_flow(tmp_path):
    runner, bus, session, _ = _rig(tmp_path)

    await runner.start("hello", chunk_delay_ms=0)
    for _ in range(100):
        if _payloads(bus, "speech.chunk"):
            break
        await asyncio.sleep(0.005)

    assert _payloads(bus, "speech.chunk"), "应已下发语音分块"
    assert session.state == "speaking", "回传之前不能回 idle"
    assert _payloads(bus, "speech.done") == []

    acker = asyncio.create_task(_ack_until_done(runner, bus))
    try:
        await runner.wait()
    finally:
        acker.cancel()

    chunks = _payloads(bus, "speech.chunk")
    assert [c["seq"] for c in chunks] == list(range(1, len(chunks) + 1))
    assert all(c["url"] == f"/audio/{c['utterance_id']}" for c in chunks)
    assert _payloads(bus, "speech.done")[0]["utterance_id"] == chunks[-1]["utterance_id"]
    assert session.state == "idle"

    names = [m[1] for m in bus.history()]
    assert names.index("speech.done") < names.index("aria.state", names.index("speech.done"))
    assert [p["state"] for p in _payloads(bus, "aria.state")] == ["thinking", "speaking", "idle"]


def test_new_input_cancels_pending_playback(tmp_path):
    asyncio.run(_cancel_flow(tmp_path))


async def _cancel_flow(tmp_path):
    runner, bus, session, _ = _rig(tmp_path, grace_ms=5000)
    await runner.start("first", chunk_delay_ms=0)
    for _ in range(100):
        if _payloads(bus, "speech.chunk"):
            break
        await asyncio.sleep(0.005)
    assert session.state == "speaking"

    second = await runner.start("second", chunk_delay_ms=0)
    assert session.state == "thinking"

    acker = asyncio.create_task(_ack_until_done(runner, bus))
    try:
        await runner.wait()
    finally:
        acker.cancel()

    assert session.state == "idle"
    cancelled = _payloads(bus, "turn.cancelled")[0]["turn_id"]
    assert cancelled.startswith("turn_")
    assert cancelled != second


def test_playback_timeout_still_finishes(tmp_path):
    asyncio.run(_timeout_flow(tmp_path))


async def _timeout_flow(tmp_path):
    runner, bus, session, _ = _rig(tmp_path, grace_ms=0)
    await runner.start("hi", chunk_delay_ms=0)
    await runner.wait()
    assert session.state == "idle"
    assert _payloads(bus, "speech.done")


def test_next_sentence_is_synthesized_while_current_plays(tmp_path):
    asyncio.run(_prefetch(tmp_path))


async def _prefetch(tmp_path):
    calls: list[str] = []

    class _RecordingTTS(FakeTTS):
        def synth(self, utterance_id, sentence):
            calls.append(sentence)
            return super().synth(utterance_id, sentence)

    bus = EventBus()
    session = Session(bus=bus)
    tts = _RecordingTTS(tmp_path / "audio", ms_per_char=1)
    runner = TurnRunner(session, bus, FakeLLM(), tts,
                        chunk_delay_ms=0, playback_grace_ms=5000)

    await runner.start("first. second.", chunk_delay_ms=0)
    for _ in range(100):
        if _payloads(bus, "speech.chunk"):
            break
        await asyncio.sleep(0.005)

    await asyncio.sleep(0.05)
    assert len(calls) == 2
    assert calls[-1] == "second."
    assert _payloads(bus, "speech.done") == []

    runner.abort()



def test_audio_endpoint_and_range():
    asyncio.run(_audio_endpoint())


async def _audio_endpoint():
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        turn = (await c.post("/turn", json={"text": "hi.", "chunk_delay_ms": 0})).json()
        assert turn["state"] == "thinking"

        for _ in range(200):
            chunks = [m[2] for m in main.bus.history() if m[1] == "speech.chunk"]
            if chunks:
                break
            await asyncio.sleep(0.01)
        utt = chunks[0]["utterance_id"]
        url = chunks[0]["url"]

        full = await c.get(url)
        assert full.status_code == 200
        assert full.headers["content-type"] == "audio/wav"
        assert full.headers["accept-ranges"] == "bytes"
        assert len(full.content) == int(full.headers["content-length"])

        part = await c.get(url, headers={"Range": "bytes=0-43"})
        assert part.status_code == 206
        assert len(part.content) == 44
        assert part.headers["content-range"] == f"bytes 0-43/{len(full.content)}"

        assert (await c.get("/audio/utt_nope_99")).status_code == 404

        ack = await c.post(f"/utterance/{utt}/done")
        assert ack.status_code == 200
        for _ in range(200):
            if (await c.get("/state")).json()["state"] == "idle":
                break
            await asyncio.sleep(0.01)
        assert (await c.get("/state")).json()["state"] == "idle"


def test_utterance_done_rejects_unknown():
    asyncio.run(_unknown_done())


async def _unknown_done():
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        assert (await c.post("/utterance/utt_does_not_exist/done")).status_code == 404



KOKORO = pathlib.Path(__file__).resolve().parents[1] / "var" / "models" / "kokoro-v1.0.onnx"


@pytest.mark.skipif(not KOKORO.exists(), reason="本机没有 Kokoro 模型文件")
def test_kokoro_synthesizes_real_audio(tmp_path):
    import numpy as np
    import soundfile as sf

    from src.backend.tts import KokoroTTS

    tts = KokoroTTS(tmp_path / "audio")
    url, duration = tts.synth("utt_0001_01", "The sea is vast, silent, and eternal.")
    assert url == "/audio/utt_0001_01"

    path = tts.path("utt_0001_01")
    assert path is not None
    samples, rate = sf.read(str(path), dtype="int16")
    assert rate == 24000
    assert len(samples) > 0
    assert int(np.abs(samples).max()) > 100
    assert abs(1000 * len(samples) / rate - duration) <= 2
