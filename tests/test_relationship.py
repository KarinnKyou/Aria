import pytest

from src.backend import relationship
from src.backend.db import connect
from src.backend.memory import MemoryLayer


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


def test_detects_affection_in_english_and_chinese():
    for text in ("I like you", "I really love you", "i trust you", "我喜欢你", "我爱你"):
        assert relationship.detect(text) is not None, text
        assert relationship.detect(text)[0] == "affection"


def test_detects_gratitude_and_correction():
    assert relationship.detect("thank you for that")[0] == "gratitude"
    assert relationship.detect("谢谢")[0] == "gratitude"
    assert relationship.detect("you are wrong about that")[0] == "correction"
    assert relationship.detect("你错了")[0] == "correction"


def test_ordinary_talk_is_not_a_milestone():
    for text in ("explain how a hurricane forms", "what is the capital of France",
                 "I like tea", "今天天气不错", "我的硬盘是 4TB"):
        assert relationship.detect(text) is None, text


def test_a_polite_thanks_counts_as_gratitude():
    assert relationship.detect("谢谢你的解释")[0] == "gratitude"


def test_first_affection_is_recorded_with_provenance(layer):
    message = layer.add_message("user", "I like you")

    mem_id = relationship.record(layer, "I like you", message)

    assert mem_id is not None
    row = layer.conn.execute(
        "select kind, content, source_msg_id, supersedes_id from memories where id=?",
        (mem_id,)).fetchone()
    assert row["kind"] == "relationship"
    assert row["content"] == "The user first expressed affection toward Aria."
    assert row["source_msg_id"] == message
    assert row["supersedes_id"] is None


def test_second_time_is_not_recorded_again(layer):
    first = layer.add_message("user", "I like you")
    second = layer.add_message("user", "I love you")

    assert relationship.record(layer, "I like you", first) is not None
    assert relationship.record(layer, "I love you", second) is None

    count = layer.conn.execute(
        "select count(*) from memories where kind='relationship'").fetchone()[0]
    assert count == 1


def test_no_provenance_means_no_milestone(layer):
    """A milestone must still trace back to the original words, or it is just an assertion."""
    assert relationship.record(layer, "I like you", None) is None
    assert layer.conn.execute(
        "select count(*) from memories where kind='relationship'").fetchone()[0] == 0


def test_milestones_are_retrievable_by_kind(layer):
    message = layer.add_message("user", "I like you")
    mem_id = relationship.record(layer, "I like you", message)

    hits = layer.search("affection", kinds={"relationship"})

    assert [hit["id"] for hit in hits] == [mem_id]


def test_kind_filter_keeps_milestones_out_of_fact_recall(layer):
    message = layer.add_message("user", "I like you")
    message2 = layer.add_message("user", "my hdd is a 4TB seagate")
    fact = layer.add_memory("The user's hdd is a 4TB Seagate.",
                            kind="fact", source_msg_id=message2)
    relationship.record(layer, "I like you", message)

    facts = layer.search("hdd", kinds={"fact"})
    assert [hit["id"] for hit in facts] == [fact]


def test_milestone_does_not_duplicate_an_identical_fact(layer):
    """relationship and fact are separate lines: same wording neither dedupes nor impersonates."""
    message = layer.add_message("user", "I like you")
    fact = layer.add_memory("The user first expressed affection toward Aria.",
                            kind="fact", source_msg_id=message)
    milestone = relationship.record(layer, "I like you", message)

    assert milestone is not None and milestone != fact


def test_a_real_turn_writes_the_milestone(tmp_path):
    """Go through the full TurnRunner to confirm the turns.py wiring actually runs."""
    import asyncio

    from src.backend.events import EventBus
    from src.backend.llm import FakeLLM
    from src.backend.state import Session
    from src.backend.tts import FakeTTS
    from src.backend.turns import TurnRunner

    conn = connect(tmp_path / "aria.db")
    layer = MemoryLayer(conn)
    bus = EventBus()
    session = Session(bus=bus)
    runner = TurnRunner(session, bus, FakeLLM(),
                        FakeTTS(tmp_path / "audio", ms_per_char=1),
                        memory=layer, chunk_delay_ms=0, playback_grace_ms=0)

    asyncio.run(runner._run("turn_1", "I like you", 0, None))

    rows = conn.execute(
        "select kind, content, source_msg_id from memories "
        "where kind = 'relationship'").fetchall()
    assert len(rows) == 1
    assert rows[0]["source_msg_id"] == conn.execute(
        "select id from messages where role='user'").fetchone()["id"]
    conn.close()


def test_a_plain_turn_writes_no_milestone(tmp_path):
    import asyncio

    from src.backend.events import EventBus
    from src.backend.llm import FakeLLM
    from src.backend.state import Session
    from src.backend.tts import FakeTTS
    from src.backend.turns import TurnRunner

    conn = connect(tmp_path / "aria.db")
    layer = MemoryLayer(conn)
    bus = EventBus()
    session = Session(bus=bus)
    runner = TurnRunner(session, bus, FakeLLM(),
                        FakeTTS(tmp_path / "audio", ms_per_char=1),
                        memory=layer, chunk_delay_ms=0, playback_grace_ms=0)

    asyncio.run(runner._run("turn_1", "explain how a hurricane forms", 0, None))

    assert conn.execute(
        "select count(*) from memories where kind='relationship'").fetchone()[0] == 0
    conn.close()

