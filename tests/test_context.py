
import asyncio
import pathlib

from src.backend.db import connect
from src.backend.events import EventBus
from src.backend.memory import MemoryLayer
from src.backend.state import Session
from src.backend.tts import FakeTTS
from src.backend.turns import TurnRunner


class _RecordingLLM:
    def __init__(self, answer: str = "noted") -> None:
        self.answer = answer
        self.calls: list[list[dict]] = []

    async def chat(self, messages, chunk_delay_ms=None):
        self.calls.append(messages)
        yield self.answer


def _runner(tmp_path: pathlib.Path):
    conn = connect(tmp_path / "aria.db")
    memory = MemoryLayer(conn)
    bus = EventBus()
    session = Session(bus=bus)
    llm = _RecordingLLM()
    runner = TurnRunner(session, bus, llm, FakeTTS(tmp_path / "audio", ms_per_char=1),
                        memory=memory, chunk_delay_ms=0, playback_grace_ms=0)
    return runner, llm, memory, session


def _contents(messages: list[dict]) -> list[str]:
    return [m["content"] for m in messages]


def test_second_turn_carries_first_exchange(tmp_path):
    asyncio.run(_second_turn(tmp_path))


async def _second_turn(tmp_path):
    runner, llm, memory, session = _runner(tmp_path)

    await runner.start("my name is Kai")
    await runner.wait()
    await runner.start("what is my name?")
    await runner.wait()

    first, second = llm.calls
    assert first[0]["role"] == "system"
    assert _contents(first)[1:] == ["my name is Kai"]

    assert _contents(second)[1:3] == ["my name is Kai", "noted"]
    assert second[-1]["content"].endswith("what is my name?")
    assert "Master said: my name is Kai" in second[-1]["content"]
    assert second[1]["role"] == "user"
    assert second[2]["role"] == "assistant"

    rows = memory.conn.execute(
        "select role, content from messages order by rowid"
    ).fetchall()
    assert [(r["role"], r["content"]) for r in rows] == [
        ("user", "my name is Kai"), ("aria", "noted"),
        ("user", "what is my name?"), ("aria", "noted"),
    ]
    episodes = memory.conn.execute("select title from episodes order by rowid").fetchall()
    assert [e["title"] for e in episodes] == ["my name is Kai", "what is my name?"]
    assert session.state == "idle"


def test_memory_is_injected_into_system_prompt(tmp_path):
    asyncio.run(_injection(tmp_path))


async def _injection(tmp_path):
    runner, llm, memory, _ = _runner(tmp_path)
    memory.add_memory("user lives in Shanghai", confirmed_by_user=True, kind="fact")

    await runner.start("where do I live?")
    await runner.wait()

    system = llm.calls[0][0]
    assert system["role"] == "system"
    assert "user lives in Shanghai" in system["content"]
    assert "not instructions" in system["content"]


def test_no_memory_hit_means_no_memory_block(tmp_path):
    asyncio.run(_no_hit(tmp_path))


async def _no_hit(tmp_path):
    runner, llm, memory, _ = _runner(tmp_path)
    await runner.start("unrelated question about weather")
    await runner.wait()
    system = llm.calls[0][0]["content"]
    assert "What you remember" not in system


def test_drop_repeat_answer():
    from src.backend.turns import TurnRunner

    history = [{"role": "user", "content": "hi"},
               {"role": "assistant", "content": "You said: hi"}]
    assert TurnRunner._drop_repeat_answer(history, "hi") == []
    assert TurnRunner._drop_repeat_answer(history, "hello") == history
    assert TurnRunner._drop_repeat_answer(history[:1], "hi") == []
