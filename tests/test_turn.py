
import asyncio
import re

import httpx
from fastapi.testclient import TestClient

from src.backend import main
from src.backend.events import EventBus
from src.backend.llm import FakeLLM, LLMUnavailable
from src.backend.state import Session
from src.backend.tts import FakeTTS
from src.backend.turns import STARTUP_LINES, TurnRunner

client = TestClient(main.app)


def _rig(tmp_path, **kwargs):
    bus = EventBus()
    session = Session(bus=bus)
    tts = FakeTTS(tmp_path / "audio", ms_per_char=1)
    runner = TurnRunner(session, bus, FakeLLM(), tts,
                        chunk_delay_ms=0, playback_grace_ms=0, **kwargs)
    return runner, bus, session


def _names(bus: EventBus) -> list[str]:
    return [m[1] for m in bus.history()]


def _payloads(bus: EventBus, event: str) -> list[dict]:
    return [m[2] for m in bus.history() if m[1] == event]


def _states(bus: EventBus) -> list[str]:
    return [p["state"] for p in _payloads(bus, "aria.state")]



def test_turn_emits_contract_sequence(tmp_path):
    asyncio.run(_sequence(tmp_path))


async def _sequence(tmp_path):
    runner, bus, session = _rig(tmp_path)

    turn_id = await runner.start("hello", chunk_delay_ms=0)
    await runner.wait()

    names = _names(bus)
    assert names[1] == "turn.received"
    assert names[-5:] == ["text.done", "aria.state", "speech.chunk",
                          "speech.done", "aria.state"]
    assert _states(bus) == ["thinking", "speaking", "idle"]

    deltas = _payloads(bus, "text.delta")
    assert "".join(d["delta"] for d in deltas) == "You said: hello"
    assert [d["seq"] for d in deltas] == list(range(1, len(deltas) + 1))
    assert all(d["turn_id"] == turn_id for d in deltas)
    assert _payloads(bus, "text.done")[0]["text"] == "You said: hello"
    assert session.state == "idle"


def test_turn_receipt_returns_before_stream_ends(tmp_path):
    asyncio.run(_receipt_is_early(tmp_path))


async def _receipt_is_early(tmp_path):
    runner, bus, session = _rig(tmp_path)

    turn_id = await runner.start("hello", chunk_delay_ms=5)
    assert session.state == "thinking"
    assert _payloads(bus, "text.delta") == []

    await runner.wait()
    assert _payloads(bus, "text.delta") != []
    assert turn_id == _payloads(bus, "text.done")[0]["turn_id"]



def test_new_input_cancels_previous_turn(tmp_path):
    asyncio.run(_cancel(tmp_path))


async def _cancel(tmp_path):
    runner, bus, session = _rig(tmp_path)

    first = await runner.start("first", chunk_delay_ms=5)
    await asyncio.sleep(0.02)
    second = await runner.start("second", chunk_delay_ms=0)
    await runner.wait()

    cancelled = [p["turn_id"] for p in _payloads(bus, "turn.cancelled")]
    assert cancelled == [first]
    done = _payloads(bus, "text.done")
    assert [d["turn_id"] for d in done] == [second]
    assert done[0]["text"] == "You said: second"
    assert session.state == "idle"


def test_announce_waits_for_a_newer_turn(tmp_path):
    asyncio.run(_announce_race(tmp_path))


async def _announce_race(tmp_path):
    runner, bus, session = _rig(tmp_path)

    await runner.start("first", chunk_delay_ms=10)
    notice = asyncio.create_task(runner.announce("notice"))
    await asyncio.sleep(0.01)
    second = await runner.start("second", chunk_delay_ms=10)

    await notice
    await runner.wait()

    done = _payloads(bus, "text.done")
    assert done[-1]["text"] == "notice"
    assert done[-1]["turn_id"] != second
    assert session.state == "idle"



def test_turn_endpoint_returns_receipt_then_settles():
    asyncio.run(_endpoint())


async def _endpoint():
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.post("/turn", json={"text": "hi", "chunk_delay_ms": 0})
        assert r.status_code == 200
        body = r.json()
        assert body["turn_id"].startswith("turn_")
        assert body["state"] == "thinking"

        for _ in range(300):
            if (await c.get("/state")).json()["state"] == "idle":
                break
            await asyncio.sleep(0.01)
        assert (await c.get("/state")).json()["state"] == "idle"

    text = "".join(d["delta"] for d in _payloads(main.bus, "text.delta"))
    assert text.rstrip().endswith("hi")


def test_turn_rejects_blank_text():
    assert client.post("/turn", json={"text": "   "}).status_code == 422
    assert client.post("/turn", json={}).status_code == 422


def test_file_instruction_stays_local_now_that_delegation_is_gone():
    body = client.post("/turn", json={"text": "Summarize notes.txt into summary.md",
                                      "chunk_delay_ms": 0}).json()
    assert body["route"] == "local"
    assert "task_id" not in body


def test_plain_chat_stays_local():
    body = client.post("/turn", json={"text": "hello there",
                                      "chunk_delay_ms": 0}).json()
    assert body["route"] == "local"
    assert body["turn_id"].startswith("turn_")



class _BrokenLLM:
    def reply(self, text: str) -> str:
        return ""

    async def stream(self, text: str, chunk_delay_ms: int | None = None):
        raise RuntimeError("model down")
        yield ""  # pragma: no cover


class _SilentLLM:

    def reply(self, text: str) -> str:
        return ""

    async def stream(self, text: str, chunk_delay_ms: int | None = None):
        if False:  # pragma: no cover
            yield ""


def test_llm_failure_reports_without_an_error_state(tmp_path):
    asyncio.run(_failure(tmp_path))


class _DownLLM:
    async def chat(self, messages: list[dict], chunk_delay_ms: int | None = None):
        raise LLMUnavailable("model down")
        yield ""  # pragma: no cover


def test_llm_unavailable_marks_degraded(tmp_path):
    asyncio.run(_down(tmp_path))


async def _down(tmp_path):
    bus = EventBus()
    session = Session(bus=bus)
    tts = FakeTTS(tmp_path / "audio", ms_per_char=1)
    runner = TurnRunner(session, bus, _DownLLM(), tts,
                        chunk_delay_ms=0, playback_grace_ms=0)

    await runner.start("hello", chunk_delay_ms=0)
    await runner.wait()

    degraded = _payloads(bus, "aria.degraded")
    assert degraded and degraded[-1]["capability"] == "llm"
    assert _payloads(bus, "aria.error")[0]["code"] == "turn_failed"
    assert session.state == "idle"


def test_silent_llm_is_reported_as_failure(tmp_path):
    asyncio.run(_silent(tmp_path))


async def _silent(tmp_path):
    bus = EventBus()
    session = Session(bus=bus)
    tts = FakeTTS(tmp_path / "audio", ms_per_char=1)
    runner = TurnRunner(session, bus, _SilentLLM(), tts,
                        chunk_delay_ms=0, playback_grace_ms=0)

    await runner.start("hello", chunk_delay_ms=0)
    await runner.wait()

    assert session.state == "idle"
    assert _payloads(bus, "text.done") == []
    assert _payloads(bus, "aria.error")[0]["code"] == "turn_failed"


async def _failure(tmp_path):
    bus = EventBus()
    session = Session(bus=bus)
    tts = FakeTTS(tmp_path / "audio", ms_per_char=1)
    runner = TurnRunner(session, bus, _BrokenLLM(), tts,
                        chunk_delay_ms=0, playback_grace_ms=0)

    await runner.start("hello", chunk_delay_ms=0)
    await runner.wait()

    assert session.state == "idle"
    assert _payloads(bus, "text.done") == []
    errors = _payloads(bus, "aria.error")
    assert errors and errors[0]["code"] == "turn_failed"
    assert errors[0]["recoverable"] is True



def test_startup_lines_are_correlated_with_audio(tmp_path):
    asyncio.run(_startup(tmp_path))


async def _startup(tmp_path):
    runner, bus, session = _rig(tmp_path)
    await runner.startup()
    await runner.wait()

    lines = _payloads(bus, "boot.line")
    assert [line["seq"] for line in lines] == [1, 2, 3, 4]
    assert [line["text"] for line in lines] == list(STARTUP_LINES)
    assert all(line["url"].startswith("/audio/") for line in lines)
    assert all(line["duration_ms"] > 0 for line in lines)
    assert len(_payloads(bus, "boot.done")) == 1
    assert session.state == "idle"



def test_turn_id_carries_a_process_epoch(tmp_path):
    runner, _, _ = _rig(tmp_path)
    turn_id = runner._next_id()

    assert re.fullmatch(r"turn_\d{8}t\d{6}p\d+_0001", turn_id)
    assert re.fullmatch(r"[0-9a-z_]+", turn_id[5:])
