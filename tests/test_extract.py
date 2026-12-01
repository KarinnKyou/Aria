
import asyncio

import pytest

from src.backend.db import connect
from src.backend.extract import (
    ConflictResolver,
    MemoryExtractor,
    looks_secret,
    parse_facts,
)
from src.backend.memory import MemoryLayer
from src.backend.state import Session


def test_extraction_prompt_binds_second_person_to_aria():
    """"I like you" must not become "the AI".

    An observed failure: the user said "I want you know that I like you" and extraction
    produced "The user likes the AI." — downgrading "likes Aria" to "has a fondness for the
    AI category" and erasing Aria's identity (form of address, voice, persona) entirely. The
    prompt must bind the second person explicitly.
    """
    from src.backend.extract import EXTRACT_PROMPT

    assert "that means Aria" in EXTRACT_PROMPT
    assert "never 'the AI'" in EXTRACT_PROMPT
    assert '"The user likes Aria."' in EXTRACT_PROMPT
from src.backend.events import EventBus
from src.backend.tts import FakeTTS
from src.backend.turns import TurnRunner


class _ScriptedLLM:

    def __init__(self, extraction: str = '{"facts": []}',
                 reply: str = "Noted, Master.",
                 conflict: str = '{"supersede": []}'):
        self.extraction = extraction
        self.reply = reply
        self.conflict = conflict
        self.calls: list[list[dict]] = []

    async def chat(self, messages, chunk_delay_ms=None):
        self.calls.append(messages)
        system = messages[0]["content"] if messages else ""
        if "extract durable facts" in system:
            text = self.extraction
        elif "replaces older memories" in system:
            text = self.conflict
        else:
            text = self.reply
        for piece in (text,):
            yield piece


def _layer(tmp_path):
    conn = connect(tmp_path / "aria.db")
    return MemoryLayer(conn)


def _msg(layer, text="My name is Kai."):
    return layer.add_message("user", text)



def test_parse_plain_and_wrapped_json():
    assert parse_facts('{"facts": ["The user lives in Shanghai."]}') == [
        "The user lives in Shanghai."
    ]
    assert parse_facts('Sure! {"facts": ["A", "B"]} Hope that helps.') == ["A", "B"]


def test_parse_rejects_garbage():
    assert parse_facts("no json here") == []
    assert parse_facts('{"facts": "not a list"}') == []
    assert parse_facts('{"other": 1}') == []
    assert parse_facts('{broken') == []


def test_secret_detection():
    assert looks_secret("The user's api key is sk-abc123")
    assert looks_secret("token=abcdefghijklmnopqrstuvwxyz123456")
    assert not looks_secret("The user lives in Shanghai")



def test_extraction_writes_fact(tmp_path):
    asyncio.run(_writes(tmp_path))


async def _writes(tmp_path):
    layer = _layer(tmp_path)
    msg_id = _msg(layer)
    llm = _ScriptedLLM('{"facts": ["The user lives in Shanghai."]}')
    extractor = MemoryExtractor(layer, llm)

    assert extractor.schedule("I live in Shanghai.", "Noted.", msg_id, "turn_0001")
    await extractor.drain()

    memories = layer.list_memories()
    assert [m["content"] for m in memories] == ["The user lives in Shanghai."]
    assert memories[0]["kind"] == "fact"


def test_secret_fact_is_dropped(tmp_path):
    asyncio.run(_secret(tmp_path))


async def _secret(tmp_path):
    layer = _layer(tmp_path)
    msg_id = _msg(layer)
    llm = _ScriptedLLM('{"facts": ["The user api key is sk-deadbeef", "The user is a pilot."]}')
    extractor = MemoryExtractor(layer, llm)
    extractor.schedule("here is my key", "Noted.", msg_id)
    await extractor.drain()

    contents = [m["content"] for m in layer.list_memories()]
    assert contents == ["The user is a pilot."]


def test_duplicate_fact_not_written_twice(tmp_path):
    asyncio.run(_dup(tmp_path))


async def _dup(tmp_path):
    layer = _layer(tmp_path)
    first, second = _msg(layer, "I live in Shanghai"), _msg(layer, "Still Shanghai")
    llm = _ScriptedLLM('{"facts": ["The user lives in Shanghai."]}')
    extractor = MemoryExtractor(layer, llm)

    extractor.schedule("I live in Shanghai.", "Noted.", first)
    await extractor.drain()
    extractor.schedule("Still Shanghai", "Noted.", second)
    await extractor.drain()

    assert len(layer.list_memories()) == 1


def test_bad_model_output_writes_nothing(tmp_path):
    asyncio.run(_bad(tmp_path))


async def _bad(tmp_path):
    layer = _layer(tmp_path)
    msg_id = _msg(layer)
    extractor = MemoryExtractor(layer, _ScriptedLLM("I cannot do that."))
    extractor.schedule("hello there friend", "hi", msg_id)
    await extractor.drain()

    assert layer.list_memories() == []



def test_should_extract_skips_questions_and_short_lines():
    from src.backend.extract import should_extract

    assert should_extract("My name is Kai and I live in Shanghai.") is True
    assert should_extract("I fly a Cessna") is True
    assert should_extract("What time is it?") is False
    assert should_extract("what do I like") is False
    assert should_extract("hi") is False
    assert should_extract("   ") is False


def test_schedule_skips_question(tmp_path):
    asyncio.run(_skip(tmp_path))


async def _skip(tmp_path):
    layer = _layer(tmp_path)
    msg_id = _msg(layer, "What time is it?")
    llm = _ScriptedLLM('{"facts": ["The user asks the time."]}')
    extractor = MemoryExtractor(layer, llm)

    assert extractor.schedule("What time is it?", "Noon.", msg_id) is False
    await extractor.drain()

    assert layer.list_memories() == []
    assert llm.calls == []



def test_conflict_supersedes_old_memory(tmp_path):
    asyncio.run(_conflict(tmp_path))


async def _conflict(tmp_path):
    layer = _layer(tmp_path)
    old_msg = _msg(layer, "I live in Beijing")
    old = layer.add_memory("The user lives in Beijing.", source_msg_id=old_msg)
    new_msg = _msg(layer, "I moved to Shanghai")

    llm = _ScriptedLLM('{"facts": ["The user lives in Shanghai."]}',
                       conflict=f'{{"supersede": ["{old}"]}}')
    extractor = MemoryExtractor(layer, llm, resolver=ConflictResolver(layer, llm))
    await extractor.apply("I moved to Shanghai", new_msg)

    active = [m["content"] for m in layer.list_memories(status="active")]
    assert active == ["The user lives in Shanghai."]
    superseded = layer.list_memories(status="superseded")
    assert [m["id"] for m in superseded] == [old]
    assert layer.audit() == {}


def test_conflict_ignores_ids_not_in_candidates(tmp_path):
    asyncio.run(_bogus_id(tmp_path))


async def _bogus_id(tmp_path):
    layer = _layer(tmp_path)
    old_msg = _msg(layer, "I live in Beijing")
    old = layer.add_memory("The user lives in Beijing.", source_msg_id=old_msg)
    new_msg = _msg(layer)

    llm = _ScriptedLLM('{"facts": ["The user lives in Shanghai."]}',
                       conflict='{"supersede": ["mem_invented"]}')
    extractor = MemoryExtractor(layer, llm, resolver=ConflictResolver(layer, llm))
    await extractor.apply("I moved to Shanghai", new_msg)

    assert [m["id"] for m in layer.list_memories(status="active")].count(old) == 1


def test_compatible_fact_does_not_supersede(tmp_path):
    asyncio.run(_compatible(tmp_path))


async def _compatible(tmp_path):
    layer = _layer(tmp_path)
    first = _msg(layer, "I fly a Cessna")
    layer.add_memory("The user flies a Cessna.", source_msg_id=first)
    second = _msg(layer, "I live in Shanghai")

    llm = _ScriptedLLM('{"facts": ["The user lives in Shanghai."]}',
                       conflict='{"supersede": []}')
    extractor = MemoryExtractor(layer, llm, resolver=ConflictResolver(layer, llm))
    await extractor.apply("I live in Shanghai", second)

    assert len(layer.list_memories()) == 2


def test_no_candidates_means_no_conflict_call(tmp_path):
    asyncio.run(_no_candidates(tmp_path))


async def _no_candidates(tmp_path):
    layer = _layer(tmp_path)
    msg_id = _msg(layer)
    llm = _ScriptedLLM('{"facts": ["The user collects stamps."]}')
    extractor = MemoryExtractor(layer, llm, resolver=ConflictResolver(layer, llm))
    await extractor.apply("I collect stamps", msg_id)

    assert len(llm.calls) == 1



def test_turn_triggers_extraction(tmp_path):
    asyncio.run(_turn(tmp_path))


async def _turn(tmp_path):
    layer = _layer(tmp_path)
    bus = EventBus()
    session = Session(bus=bus)
    llm = _ScriptedLLM('{"facts": ["The user pilots a Cessna."]}', reply="Noted, Master.")
    extractor = MemoryExtractor(layer, llm)
    runner = TurnRunner(session, bus, llm, FakeTTS(tmp_path / "audio", ms_per_char=1),
                        memory=layer, extractor=extractor,
                        chunk_delay_ms=0, playback_grace_ms=0)

    await runner.start("I fly a Cessna.")
    await runner.wait()
    await extractor.drain()

    facts = layer.list_memories(kind="fact")
    assert [m["content"] for m in facts] == ["The user pilots a Cessna."]
    memory = layer.get_memory(facts[0]["id"])
    episode = layer.recent_episodes(1)[0]
    assert memory["episode_id"] == episode["id"]
    assert any("extract durable facts" in call[0]["content"] for call in llm.calls)
