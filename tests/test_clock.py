
import asyncio
import datetime as dt

import pytest

from src.backend import clock, prompts
from src.backend.events import EventBus
from src.backend.llm import FakeLLM
from src.backend.memory import estimate_tokens
from src.backend.state import Session
from src.backend.tts import FakeTTS
from src.backend.turns import TurnRunner

FIXED = dt.datetime(2026, 11, 1, 14, 5, tzinfo=dt.timezone(dt.timedelta(hours=8)))



def test_line_has_date_time_offset_and_weekday():
    assert clock.line(FIXED) == "2026-11-01 14:05 UTC+08:00, Sunday"


def test_line_handles_negative_offset():
    west = dt.datetime(2026, 11, 1, 1, 5, tzinfo=dt.timezone(dt.timedelta(hours=-5)))
    assert clock.line(west) == "2026-11-01 01:05 UTC-05:00, Sunday"


def test_line_handles_utc():
    utc = dt.datetime(2026, 11, 1, 6, 5, tzinfo=dt.timezone.utc)
    assert "UTC+00:00" in clock.line(utc)


def test_clock_line_is_cheap():
    assert estimate_tokens(clock.line(FIXED)) <= 25



def test_clock_line_rides_on_the_question_not_the_system_turn():
    messages = prompts.compose("PERSONA", "MEMORY", [], "hello", "CLOCK")

    assert messages[0]["content"] == f"PERSONA\n\n{prompts.MEMORY_HEADER}\nMEMORY"
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"].endswith("hello")
    assert "CLOCK" in messages[-1]["content"]


def test_clock_line_carries_the_usage_rule():
    messages = prompts.compose("PERSONA", "", [], "hello", "CLOCK")

    injected = messages[-1]["content"]
    assert "use it only when relevant" in injected
    assert "never open a reply with it" in injected


def test_clock_line_stays_adjacent_to_the_question_behind_history():
    history = [
        {"role": "user", "content": "Do you know the time?"},
        {"role": "aria", "content": "Master, I cannot access your clock."},
    ]
    messages = prompts.compose("PERSONA", "", history, "hello", "CLOCK")

    assert messages[-2] == {"role": "assistant", "content": "Master, I cannot access your clock."}
    assert messages[-1]["role"] == "user"
    assert messages[-1]["content"].endswith("hello")


def test_without_clock_line_nothing_changes():
    messages = prompts.compose("PERSONA", "MEMORY", [], "hello")
    assert messages[0]["content"] == f"PERSONA\n\n{prompts.MEMORY_HEADER}\nMEMORY"
    assert messages[-1] == {"role": "user", "content": "hello"}


def test_clock_line_alone_does_not_break_empty_memory():
    messages = prompts.compose("PERSONA", "", [], "hello", "CLOCK")
    assert messages[0]["content"] == "PERSONA"
    assert messages[-1]["content"].startswith("[context: local time CLOCK")
    assert messages[-1]["content"].endswith("hello")



def test_enabled_switch(monkeypatch):
    monkeypatch.delenv("ARIA_CLOCK", raising=False)
    assert clock.enabled()

    monkeypatch.setenv("ARIA_CLOCK", "0")
    assert not clock.enabled()

    monkeypatch.setenv("ARIA_CLOCK", "1")
    assert clock.enabled()



def _rig(tmp_path):
    bus = EventBus()
    session = Session(bus=bus)
    tts = FakeTTS(tmp_path / "audio", ms_per_char=1)
    return TurnRunner(session, bus, FakeLLM(), tts,
                      chunk_delay_ms=0, playback_grace_ms=0)


def _capture(monkeypatch):
    seen: dict = {}
    real = prompts.compose

    def spy(system, memory_text, history, user_text, clock_line=None, recent_text="", scene_text="", time_hint=None):
        seen["clock_line"] = clock_line
        return real(system, memory_text, history, user_text, clock_line, recent_text, scene_text, time_hint=time_hint)

    monkeypatch.setattr("src.backend.turns.compose", spy)
    return seen


def test_runner_reads_the_clock_each_turn(monkeypatch, tmp_path):
    seen = _capture(monkeypatch)
    monkeypatch.setenv("ARIA_CLOCK", "1")
    monkeypatch.setattr("src.backend.turns.clock.line",
                        lambda moment=None: "CLOCK_FIXED")

    asyncio.run(_rig(tmp_path)._run("turn_1", "hello", 0, None))

    assert seen["clock_line"] == "CLOCK_FIXED"


def test_runner_omits_clock_when_disabled(monkeypatch, tmp_path):
    seen = _capture(monkeypatch)
    monkeypatch.setenv("ARIA_CLOCK", "0")

    asyncio.run(_rig(tmp_path)._run("turn_1", "hello", 0, None))

    assert seen["clock_line"] is None


def test_runner_takes_a_fresh_reading_per_turn(monkeypatch, tmp_path):
    readings = iter(["CLOCK_ONE", "CLOCK_TWO"])
    seen: list = []
    real = prompts.compose

    def spy(system, memory_text, history, user_text, clock_line=None, recent_text="", scene_text="", time_hint=None):
        seen.append(clock_line)
        return real(system, memory_text, history, user_text, clock_line, recent_text, scene_text, time_hint=time_hint)

    monkeypatch.setattr("src.backend.turns.compose", spy)
    monkeypatch.setenv("ARIA_CLOCK", "1")
    monkeypatch.setattr("src.backend.turns.clock.line",
                        lambda moment=None: next(readings))

    runner = _rig(tmp_path)
    asyncio.run(runner._run("turn_1", "hello", 0, None))
    asyncio.run(runner._run("turn_2", "again", 0, None))

    assert seen == ["CLOCK_ONE", "CLOCK_TWO"]
