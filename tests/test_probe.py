
import asyncio
import pathlib

import httpx

from src.backend import main

ROOT = pathlib.Path(__file__).resolve().parent.parent

SEQUENCES = {
    "idle": [],
    "thinking": [{"action": "user_input", "text": "probe"}],
    "speaking": [{"action": "user_input", "text": "probe"}, {"action": "text_done"}],
}


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                             base_url="http://t")


async def _drive(c, steps):
    assert (await c.post("/probe/reset")).json()["state"] == "idle"
    for step in steps:
        r = await c.post("/probe/event", json=step)
        assert r.status_code == 200, r.text
    return (await c.get("/state")).json()["state"]


def test_probe_sequences_reach_every_state():
    asyncio.run(_all_states())


async def _all_states():
    async with _client() as c:
        for target, steps in SEQUENCES.items():
            assert await _drive(c, steps) == target, target


def test_reset_returns_to_idle_and_announces():
    asyncio.run(_reset())


async def _reset():
    async with _client() as c:
        await c.post("/probe/event", json={"action": "user_input", "text": "probe"})
        assert (await c.get("/state")).json()["state"] == "thinking"

        before = len(main.bus.history())
        assert (await c.post("/probe/reset")).json()["state"] == "idle"
        assert (await c.get("/state")).json()["state"] == "idle"

        fresh = [m for m in main.bus.history()[before:] if m[1] == "aria.state"]
        assert fresh and fresh[-1][2]["state"] == "idle"
        assert any(m[1] == "aria.reset" for m in main.bus.history()[before:])


def test_reset_cancels_running_turn():
    asyncio.run(_reset_turn())


async def _reset_turn():
    async with _client() as c:
        turn = (await c.post("/turn", json={"text": "a longer reply", "chunk_delay_ms": 20})).json()
        assert turn["state"] == "thinking"
        await asyncio.sleep(0.05)

        await c.post("/probe/reset")
        assert (await c.get("/state")).json()["state"] == "idle"

        seen = len(main.bus.history())
        await asyncio.sleep(0.3)
        late = [m for m in main.bus.history()[seen:] if m[1] == "aria.state"]
        assert late == [], late


def test_overlays_do_not_change_state():
    asyncio.run(_overlays())


async def _overlays():
    async with _client() as c:
        await c.post("/probe/reset")

        assert (await c.post("/probe/event", json={"action": "emit_needs_input"})).status_code == 200
        assert (await c.get("/state")).json()["state"] == "idle"
        needs = [m for m in main.bus.history() if m[1] == "task.needs_input"]
        assert needs and needs[-1][2]["task_id"] == "probe_task"

        await c.post("/probe/event", json={"action": "raise_error"})
        assert (await c.get("/state")).json()["state"] == "idle"
        errors = [m for m in main.bus.history() if m[1] == "aria.error"]
        assert errors and errors[-1][2]["code"] == "probe_error"

        await c.post("/probe/event", json={"action": "emit_degraded"})
        assert (await c.get("/state")).json()["state"] == "idle"
        degraded = [m for m in main.bus.history() if m[1] == "aria.degraded"]
        assert degraded and degraded[-1][2]["capability"] == "llm"


def test_turn_failed_returns_idle_and_emits_error():
    asyncio.run(_turn_failed())


async def _turn_failed():
    async with _client() as c:
        await c.post("/probe/reset")
        await c.post("/probe/event", json={"action": "user_input", "text": "probe"})
        await c.post("/probe/event", json={"action": "turn_failed"})
        assert (await c.get("/state")).json()["state"] == "idle"
        errors = [m for m in main.bus.history() if m[1] == "aria.error"]
        assert errors and errors[-1][2]["code"] == "turn_failed"



def test_page_consumes_backend_only():
    html = (ROOT / "src" / "web" / "index.html").read_text(encoding="utf-8")
    assert 'new EventSource("/events")' in html
    assert 'fetch("/state")' in html
    assert 'fetch("/history?limit=20")' in html
    assert 'fetch("/timeline?limit=20")' in html
    assert 'fetch("/memories?status=active&limit=20")' in html
    assert "method: \"PATCH\"" in html
    assert "/reject`" in html or "/reject\"" in html
    assert 'fetch("/probe/event"' in html
    assert 'fetch("/probe/reset"' in html
    assert "stateEl.textContent = value" in html
