
import asyncio
import sqlite3

import pytest

from src.backend.db import connect
from src.backend.memory import MemoryLayer
from src.backend.prompts import compose


@pytest.fixture()
def layer(tmp_path):
    conn = connect(tmp_path / "aria.db")
    return MemoryLayer(conn)


def _msg(layer: MemoryLayer, text: str = "I live in Shanghai") -> str:
    return layer.add_message("user", text)



def test_memory_requires_provenance(layer):
    with pytest.raises(ValueError):
        layer.add_memory("user lives in Shanghai")
    mem_id = layer.add_memory("user lives in Shanghai", confirmed_by_user=True)
    assert layer.list_memories()[0]["id"] == mem_id


def test_memory_records_source_and_event(layer):
    msg_id = _msg(layer)
    mem_id = layer.add_memory("user lives in Shanghai", source_msg_id=msg_id)
    row = layer.list_memories()[0]
    assert row["id"] == mem_id
    assert row["kind"] == "fact"
    events = layer.conn.execute(
        "select action from memory_events where memory_id = ?", (mem_id,)
    ).fetchall()
    assert [e["action"] for e in events] == ["create"]


def test_memory_links_to_episode(layer):
    msg_id = _msg(layer)
    episode_id = layer.add_episode("tea", "Master mentioned tea.", callback_eligible=True)
    mem_id = layer.add_memory(
        "The user likes jasmine tea.", source_msg_id=msg_id, episode_id=episode_id,
    )
    assert layer.get_memory(mem_id)["episode_id"] == episode_id

    hits = layer.search("jasmine tea")
    assert [hit["id"] for hit in hits] == [mem_id]


def test_conflicts_report_same_attribute_values(layer):
    msg = _msg(layer)
    layer.add_memory("The user lives in Wuhan.", source_msg_id=msg)
    layer.add_memory("The user lives in Hangzhou.", source_msg_id=msg)
    layer.add_memory("The user uses VS Code for work.", source_msg_id=msg)

    conflicts = layer.conflicts()
    assert len(conflicts) == 1
    assert conflicts[0]["attribute"] == "location"
    assert conflicts[0]["values"] == ["Hangzhou", "Wuhan"]
    assert "semantic_conflict" in layer.audit()


def test_related_facts_do_not_conflict(layer):
    msg = _msg(layer)
    layer.add_memory("The user lives in Hangzhou.", source_msg_id=msg)
    layer.add_memory("The user's sister lives in Beijing.", source_msg_id=msg)
    layer.add_memory("The user uses VS Code for work.", source_msg_id=msg)

    assert layer.conflicts() == []


def test_duplicate_from_same_message_is_idempotent(layer):
    msg_id = _msg(layer)
    first = layer.add_memory("user lives in Shanghai", source_msg_id=msg_id)
    second = layer.add_memory("user lives in Shanghai", source_msg_id=msg_id)
    assert first == second
    assert len(layer.list_memories()) == 1


def test_secret_is_rejected_both_sides(layer):
    msg_id = _msg(layer)
    with pytest.raises(ValueError):
        layer.add_memory("api key sk-123", source_msg_id=msg_id, sensitivity="secret")
    with pytest.raises(sqlite3.IntegrityError):
        layer.conn.execute(
            "insert into memories(id,kind,content,lang,sensitivity,created_at) "
            "values('mem_x','fact','api key','en','secret','2026-10-29T00:00:00Z')"
        )



def test_supersede_keeps_chain_and_hides_old(layer):
    msg1 = _msg(layer, "I live in Beijing")
    msg2 = _msg(layer, "I moved to Shanghai")
    old = layer.add_memory("user lives in Beijing", source_msg_id=msg1)
    new = layer.add_memory("user lives in Shanghai", source_msg_id=msg2,
                           supersedes=old)

    assert layer.chain(new) == [old, new]

    active = layer.list_memories(status="active")
    assert [m["id"] for m in active] == [new]
    superseded = layer.list_memories(status="superseded")
    assert [m["id"] for m in superseded] == [old]

    hits = layer.search("Shanghai")
    assert [h["id"] for h in hits] == [new]
    assert layer.search("Beijing") == []


def test_audit_flags_orphans_and_broken_chains(layer):
    assert layer.audit() == {}
    layer.conn.execute(
        "insert into memories(id,kind,content,lang,created_at) "
        "values('mem_orphan','fact','no provenance','en','2026-10-29T00:00:00Z')"
    )
    layer.conn.execute(
        "insert into memories(id,kind,content,lang,status,created_at) "
        "values('mem_lonely','fact','x','en','superseded','2026-10-29T00:00:00Z')"
    )
    layer.conn.commit()
    issues = layer.audit()
    assert "mem_orphan" in issues["orphan_memory"]
    assert "mem_lonely" in issues["superseded_without_successor"]



def test_search_ignores_stopwords_and_finds_terms(layer):
    msg = _msg(layer)
    layer.add_memory("user prefers jasmine tea", source_msg_id=msg, kind="preference")
    layer.add_memory("user works on databases", source_msg_id=msg)

    hits = layer.search("tea")
    assert [h["content"] for h in hits] == ["user prefers jasmine tea"]
    assert layer.search("what is it") == []
    ranked = layer.search("what kind of tea does the user prefer?")
    assert ranked[0]["content"] == "user prefers jasmine tea"


def test_search_survives_word_form_changes(layer):
    msg = _msg(layer)
    layer.add_memory("user lives in Shanghai", source_msg_id=msg)
    layer.add_memory("user flies a Cessna", source_msg_id=msg)

    assert [h["content"] for h in layer.search("where does the user live")] == [
        "user lives in Shanghai"]
    assert [h["content"] for h in layer.search("what do I fly")] == [
        "user flies a Cessna"]

    stored = _msg(layer, "I prefer green tea")
    layer.add_memory("user prefers green tea", source_msg_id=stored, kind="preference")
    assert [h["content"] for h in layer.search("what tea do I prefer")] == [
        "user prefers green tea"]


def test_term_variants_are_bidirectional():
    from src.backend.memory import term_variants

    assert "lives" in term_variants("live")
    assert "live" in term_variants("lives")
    assert "fly" in term_variants("flies")
    assert "flies" in term_variants("fly")


def test_search_respects_token_budget(layer):
    msg = _msg(layer)
    for i in range(6):
        layer.add_memory(f"project alpha detail number {i} " + "x" * 40,
                         source_msg_id=msg)
    hits = layer.search("project alpha detail", token_budget=20, limit=10)
    assert 0 < len(hits) < 6


def test_memory_block_is_empty_without_hits(layer):
    assert layer.memory_block("anything at all") == ""


def test_memory_block_lists_kind_and_content(layer):
    msg = _msg(layer)
    layer.add_memory("user lives in Shanghai", source_msg_id=msg)
    block = layer.memory_block("where does the user live")
    assert block.startswith("- (fact) user lives in Shanghai")



def test_recent_turns_pairs_user_and_aria(layer):
    layer.add_message("user", "hello", turn_id="turn_0001")
    layer.add_message("aria", "hi there", turn_id="turn_0001")
    layer.add_message("user", "again", turn_id="turn_0002")
    layer.add_message("aria", "sure", turn_id="turn_0002")

    turns = layer.recent_turns()
    assert [(t["user"], t["aria"]) for t in turns] == [
        ("hello", "hi there"), ("again", "sure")
    ]
    assert len(layer.recent_turns(limit=1)) == 1


def test_timeline_returns_episodes_with_turn_id(layer):
    layer.add_turn_episode("first question", "first answer", turn_id="turn_0001")
    layer.add_turn_episode("second question", "second answer", turn_id="turn_0002")

    episodes = layer.recent_episodes()
    assert [e["title"] for e in episodes] == ["second question", "first question"]
    assert episodes[0]["turn_id"] == "turn_0002"
    assert "Master: second question" in episodes[0]["summary"]


def test_messages_are_append_only(layer):
    msg_id = _msg(layer)
    with pytest.raises(sqlite3.DatabaseError):
        layer.conn.execute("update messages set content='x' where id=?", (msg_id,))
    with pytest.raises(sqlite3.DatabaseError):
        layer.conn.execute("delete from messages where id=?", (msg_id,))


def test_recent_messages_newest_within_budget(layer):
    for i in range(12):
        layer.add_message("user", f"message {i}")
    recent = layer.recent_messages(limit=20)
    assert [m["content"] for m in recent][-1] == "message 11"
    assert len(recent) <= 20
    tight = layer.recent_messages(limit=20, token_budget=3)
    assert tight == [{"role": "user", "content": "message 11"}]



def test_compose_puts_memory_in_system_and_history_before_input():
    messages = compose(
        "SYSTEM", "- (fact) user lives in Shanghai",
        [{"role": "user", "content": "hi"}, {"role": "aria", "content": "hello"}],
        "where do I live",
    )
    assert messages[0]["role"] == "system"
    assert "SYSTEM" in messages[0]["content"]
    assert "user lives in Shanghai" in messages[0]["content"]
    assert messages[1] == {"role": "user", "content": "hi"}
    assert messages[2] == {"role": "assistant", "content": "hello"}
    assert messages[-1] == {"role": "user", "content": "where do I live"}


def test_turn_episode_is_retrievable(layer):
    msg = layer.add_message("user", "I fly a Cessna")
    layer.add_turn_episode("I fly a Cessna", "Noted, Master.",
                           source_msg_id=msg)

    block = layer.memory_block("Cessna", kinds={"episode"})
    assert "- (episode " in block
    assert "I fly a Cessna" in block

    assert layer.memory_block("Cessna", kinds={"fact"}) == ""


def test_episode_search_is_scoped_to_conversation(tmp_path):
    conn = connect(tmp_path / "aria.db")
    console = MemoryLayer(conn, conversation_id="conv_main")
    qq = MemoryLayer(conn, conversation_id="conv_qq")

    msg = qq.add_message("user", "hello there")
    qq.add_turn_episode("hello there", "hi", source_msg_id=msg)

    assert qq.memory_block("hello", kinds={"episode"})
    assert console.memory_block("hello", kinds={"episode"}) == ""


def test_memory_validity_window(tmp_path):
    conn = connect(tmp_path / "aria.db")
    layer = MemoryLayer(conn)

    first = layer.add_message("user", "I live in Wuhan.")
    old = layer.add_memory("User lives in Wuhan.", kind="fact", source_msg_id=first)
    second = layer.add_message("user", "I moved to Beijing.")
    new = layer.add_memory("User lives in Beijing.", kind="fact",
                           source_msg_id=second, supersedes=old)

    old_row = conn.execute(
        "select status, valid_from, valid_to from memories where id=?", (old,)).fetchone()
    new_row = conn.execute(
        "select status, valid_from, valid_to from memories where id=?", (new,)).fetchone()
    assert old_row["status"] == "superseded"
    assert old_row["valid_from"] and old_row["valid_to"]
    assert new_row["status"] == "active" and new_row["valid_to"] is None

    current = layer.search("where does the user live", kinds={"fact"})
    assert [hit["id"] for hit in current] == [new]

    past = layer.search("where did the user live", kinds={"fact"}, include_expired=True)
    assert old in [hit["id"] for hit in past]

    block = layer.memory_block("where did the user live", kinds={"fact"},
                               include_expired=True)
    assert "Wuhan" in block and "past" in block


def test_wants_recall():
    from src.backend.memory import wants_recall

    assert wants_recall("What did I tell you about my trip?")
    assert wants_recall("上次我们聊到哪了")
    assert wants_recall("Do you remember my favourite drink?")
    assert not wants_recall("What is the capital of France?")
    assert not wants_recall("search python 3.13 release date")




def test_the_same_fact_from_two_turns_is_not_stored_twice(layer):
    first = layer.add_message("user", "my hdd is a 4TB seagate")
    second = layer.add_message("user", "the hdd is a 4TB Seagate, as I said")

    a = layer.add_memory("the hdd is a 4TB Seagate", source_msg_id=first)
    b = layer.add_memory("The HDD is a 4TB Seagate.", source_msg_id=second)

    assert a == b
    count = layer.conn.execute(
        "select count(*) from memories where kind='fact'").fetchone()[0]
    assert count == 1


def test_dedupe_ignores_case_whitespace_and_trailing_punctuation(layer):
    first = layer.add_message("user", "x")
    second = layer.add_message("user", "y")
    a = layer.add_memory("User lives in  Wuhan.", source_msg_id=first)
    b = layer.add_memory("user lives in wuhan", source_msg_id=second)
    assert a == b


def test_genuinely_different_facts_are_both_stored(layer):
    first = layer.add_message("user", "x")
    a = layer.add_memory("User lives in Wuhan.", source_msg_id=first)
    b = layer.add_memory("User works at a chip company.", source_msg_id=first)
    assert a != b


def test_episodes_are_never_deduped(layer):
    """Two identical conversations are two real events and must not be merged."""
    first = layer.add_message("user", "hello")
    a = layer.add_memory("Master said: hello", kind="episode", source_msg_id=first)
    second = layer.add_message("user", "hello")
    b = layer.add_memory("Master said: hello", kind="episode", source_msg_id=second)
    assert a != b


def test_archiving_a_fact_closes_its_validity_window(layer):
    message = layer.add_message("user", "I still live in Wuhan")
    mem = layer.add_memory("User lives in Wuhan.", source_msg_id=message)
    row = layer.conn.execute(
        "select valid_to from memories where id=?", (mem,)).fetchone()
    assert row["valid_to"] is None

    layer.archive_memory(mem)

    row = layer.conn.execute(
        "select status, valid_to from memories where id=?", (mem,)).fetchone()
    assert row["status"] == "archived"
    assert row["valid_to"], "归档了却还显示为有效"


def test_rejecting_a_memory_does_not_open_a_validity_window(layer):
    """A rejected memory never held rather than expired — so valid_to is not written."""
    message = layer.add_message("user", "noise")
    mem = layer.add_memory("User said some noise.", source_msg_id=message)
    layer.reject_memory(mem)
    row = layer.conn.execute(
        "select status, valid_to from memories where id=?", (mem,)).fetchone()
    assert row["status"] == "rejected"
    assert row["valid_to"] is None


def test_write_dedupe_and_consolidation_share_one_definition():
    """Write-time de-duplication and consolidation must share one definition of "duplicate"."""
    from src.backend import memory
    from tools import consolidate_memory

    assert consolidate_memory.normalize is memory.normalize_content
    assert consolidate_memory.MERGE_KINDS == memory.PROPOSITION_KINDS




def test_subject_aliases_point_at_the_user():
    from src.backend.memory import derive_subject

    assert derive_subject("The user lives in Wuhan.") == "user"
    assert derive_subject("Master prefers dark mode") == "user"
    assert derive_subject("I live in Wuhan") == "user"
    assert derive_subject("my hdd is a 4TB seagate") == "user"


def test_subject_keeps_aria_separate():
    from src.backend.memory import derive_subject

    assert derive_subject("Aria's voice is Isabella.") == "aria"
    assert derive_subject("aria answered briefly") == "aria"


def test_subject_takes_the_noun_after_the_article():
    from src.backend.memory import derive_subject

    assert derive_subject("the hdd is a 4TB Seagate") == "hdd"
    assert derive_subject("A lease ends in June.") == "lease"


def test_pronoun_subjects_stay_unknown():
    from src.backend.memory import derive_subject

    for text in ("It is raining.", "There is a problem.", "This is fine.",
                 "They went home.", "", "his hdd is old"):
        assert derive_subject(text) is None, text


def test_a_bare_gerund_opener_is_not_treated_as_a_subject():
    """An earlier version took the first word, so an aside got the subject `shifting`."""
    from src.backend.memory import derive_subject

    assert derive_subject(
        "Shifting focus from seeking approval to defining your own value "
        "will transform your interactions.") is None
    assert derive_subject(
        "Your tendency to over-analyze social cues distracts from your worth.") == "user"


def test_new_memories_carry_their_subject(layer):
    message = layer.add_message("user", "my hdd is a 4TB seagate")
    mem = layer.add_memory("The hdd is a 4TB Seagate.", source_msg_id=message)
    row = layer.conn.execute(
        "select subject from memories where id=?", (mem,)).fetchone()
    assert row["subject"] == "hdd"


def test_episodes_get_no_subject(layer):
    """Episodic memories have no "about what" — filling in user is just noise."""
    message = layer.add_message("user", "hello")
    mem = layer.add_memory("Master said: hello", kind="episode",
                           source_msg_id=message)
    row = layer.conn.execute(
        "select subject from memories where id=?", (mem,)).fetchone()
    assert row["subject"] is None


def test_backfill_fills_only_empty_subjects(tmp_path):
    import sys

    from tools import backfill_subjects

    path = tmp_path / "aria.db"
    conn = connect(path)
    layer = MemoryLayer(conn)
    message = layer.add_message("user", "x")
    kept = layer.add_memory("The hdd is a 4TB Seagate.", source_msg_id=message)
    blank = layer.add_memory("The user lives in Wuhan.", source_msg_id=message)
    conn.execute("update memories set subject = null where id in (?, ?)", (kept, blank))
    conn.execute("update memories set subject = 'manual' where id = ?", (kept,))
    conn.commit()
    conn.close()

    argv = sys.argv
    try:
        sys.argv = ["backfill_subjects.py", "--db", str(path)]
        assert backfill_subjects.main() == 0
    finally:
        sys.argv = argv

    conn = connect(path)
    try:
        filled = conn.execute(
            "select subject from memories where id=?", (blank,)).fetchone()["subject"]
        unchanged = conn.execute(
            "select subject from memories where id=?", (kept,)).fetchone()["subject"]
    finally:
        conn.close()
    assert filled == "user"
    assert unchanged == "manual", "已经有值的行不该被覆盖"
