
import pathlib

from src.backend.db import connect
from src.backend.memory import MemoryLayer
from src.backend.prompts import MEMORY_HEADER, compose


def test_memory_still_goes_into_the_system_prompt():
    messages = compose("PERSONA", "- (fact) Master lives in Hangzhou", [], "hello")
    assert messages[0]["content"] == f"PERSONA\n\n{MEMORY_HEADER}\n- (fact) Master lives in Hangzhou"
    assert messages[-1]["content"] == "hello"


def test_recent_sessions_are_attached_to_the_question():
    block = "- (episode) Terminal session: created aria-intro.md"
    messages = compose("PERSONA", "", [], "What did I just do in the terminal?", None, block)

    assert "Terminal session" not in messages[0]["content"]
    assert "what happened recently" in messages[-1]["content"]
    assert block in messages[-1]["content"]
    assert messages[-1]["content"].rstrip().endswith("What did I just do in the terminal?")


def test_recent_block_keeps_the_clock_line_closest_to_the_question():
    messages = compose("PERSONA", "", [], "hello", "2026-11-03 10:00 UTC+08:00", "- (episode) x")
    tail = messages[-1]["content"]
    assert tail.index("local time") < tail.index("what happened recently")
    assert tail.index("what happened recently") < tail.index("hello")


def test_search_can_be_limited_to_one_kind(tmp_path: pathlib.Path):
    conn = connect(tmp_path / "aria.db")
    layer = MemoryLayer(conn)
    message_id = layer.add_message("user", "terminal")
    layer.add_memory("Terminal session: fixed calc.py", kind="episode", confirmed_by_user=True)
    layer.add_memory("Master works in terminal emulators", kind="fact",
                     source_msg_id=message_id)

    episodes = layer.search("terminal", kinds={"episode"})
    facts = layer.search("terminal", kinds={"fact"})

    assert [hit["kind"] for hit in episodes] == ["episode"]
    assert [hit["kind"] for hit in facts] == ["fact"]

def test_system_prompt_allows_general_knowledge():
    from src.backend.prompts import SYSTEM_PROMPT

    assert "general knowledge" in SYSTEM_PROMPT
    assert "never describe yourself as restricted" in SYSTEM_PROMPT
    assert "memory or database lookup" in SYSTEM_PROMPT
