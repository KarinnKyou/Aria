
import asyncio

import pytest
from fastapi.testclient import TestClient

from src.backend import diary, main, vault
from src.backend.db import connect
from src.backend.memory import MemoryLayer

client = TestClient(main.app)


class StubLLM:
    def __init__(self, text="Master worked late. We spoke of the archive."):
        self.text = text
        self.calls = 0
        self.last_messages: list[dict] = []

    async def chat(self, messages, chunk_delay_ms=None):
        self.calls += 1
        self.last_messages = messages
        for char in self.text:
            yield char


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


def _episode(layer, when, title="Hello", summary="Master: Hello\nAria: Ready."):
    episode_id = layer.add_episode(title=title, summary=summary)
    layer.conn.execute(
        "update episodes set started_at=?, ended_at=? where id=?", (when, when, episode_id)
    )
    layer.conn.commit()
    return episode_id



def test_generate_saves_one_row(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    llm = StubLLM()

    record = asyncio.run(diary.generate(llm, layer.conn, "2026-10-31", model="stub"))

    assert record["date"] == "2026-10-31"
    assert record["samples"] == 1
    assert record["prompt_tokens"] > 0
    assert record["completion_tokens"] > 0
    assert record["elapsed_ms"] >= 0
    row = diary.get(layer.conn, "2026-10-31")
    assert row["text"] == llm.text
    assert row["model"] == "stub"


def test_generate_is_idempotent(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    llm = StubLLM()

    first = asyncio.run(diary.generate(llm, layer.conn, "2026-10-31", model="stub"))
    second = asyncio.run(diary.generate(llm, layer.conn, "2026-10-31", model="stub"))

    assert first is not None
    assert second is None
    assert llm.calls == 1


def test_force_regenerates(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    asyncio.run(diary.generate(StubLLM("first wording"), layer.conn, "2026-10-31"))

    second = StubLLM("second wording")
    asyncio.run(diary.generate(second, layer.conn, "2026-10-31", force=True, model="stub"))

    assert second.calls == 1
    assert diary.get(layer.conn, "2026-10-31")["text"] == "second wording"


def test_generate_without_episodes_is_skipped(layer):
    assert asyncio.run(diary.generate(StubLLM(), layer.conn, "2026-10-31")) is None
    assert diary.get(layer.conn, "2026-10-31") is None


def test_empty_completion_is_not_saved(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    assert asyncio.run(diary.generate(StubLLM("   "), layer.conn, "2026-10-31")) is None
    assert diary.get(layer.conn, "2026-10-31") is None



def test_sample_keeps_first_and_last(layer):
    episodes = [
        {"id": str(index), "started_at": f"2026-10-31T{index:02d}:00:00Z", "title": "",
         "summary": ""}
        for index in range(38)
    ]
    picked = diary.sample(episodes)

    assert len(picked) == diary.MAX_EPISODES
    assert picked[0] is episodes[0]
    assert picked[-1] is episodes[-1]
    assert [item["id"] for item in picked] == sorted(
        (item["id"] for item in picked), key=int
    )


def test_sample_keeps_short_days_whole(layer):
    episodes = [{"id": "1", "started_at": "2026-10-31T06:00:00Z", "title": "", "summary": ""}]
    assert diary.sample(episodes) == episodes


def test_prompt_caps_episodes_and_flattens_summary(layer):
    for minute in range(20):
        _episode(layer, f"2026-10-31T06:{minute:02d}:00Z",
                 title=f"Turn {minute}", summary="Master: a\nAria: b")
    llm = StubLLM()

    asyncio.run(diary.generate(llm, layer.conn, "2026-10-31"))

    body = llm.last_messages[-1]["content"]
    assert body.startswith("Sessions on 2026-10-31:")
    assert "Turn 0:" in body and "Turn 19:" in body
    assert "Turn 1:" not in body and "Turn 4:" not in body
    assert "\n" in body and body.count("\n") <= diary.MAX_EPISODES
    assert "a Aria: b" in body


def test_prompt_carries_current_facts_for_checking(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    message = layer.add_message("user", "I live in Wuhan")
    layer.add_memory("The user is in Wuhan.", source_msg_id=message)
    llm = StubLLM()

    asyncio.run(diary.generate(llm, layer.conn, "2026-10-31"))

    body = llm.last_messages[-1]["content"]
    assert body.startswith("Current facts")
    assert "- The user is in Wuhan." in body
    assert "Sessions on 2026-10-31:" in body


def test_diary_prompt_keeps_the_naming_rule(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    llm = StubLLM()

    asyncio.run(diary.generate(llm, layer.conn, "2026-10-31"))

    system = llm.last_messages[0]["content"]
    assert "Address him only as Master, never by name" in system


def test_rejected_fact_is_not_offered_to_the_prompt(layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    message = layer.add_message("user", "I moved to Hangzhou")
    memory = layer.add_memory("The user lives in Hangzhou.", source_msg_id=message)
    layer.reject_memory(memory)
    llm = StubLLM()

    asyncio.run(diary.generate(llm, layer.conn, "2026-10-31"))

    assert "Hangzhou" not in llm.last_messages[-1]["content"]



def test_missing_days_oldest_first(layer):
    _episode(layer, "2026-10-31T06:00:00Z")
    _episode(layer, "2026-10-29T06:00:00Z")
    assert diary.missing_days(layer.conn) == ["2026-10-29", "2026-10-31"]


def test_missing_days_skips_existing(layer):
    _episode(layer, "2026-10-31T06:00:00Z")
    diary.save(layer.conn, "2026-10-31", "done", model="stub")
    assert diary.missing_days(layer.conn) == []


def test_catch_up_respects_day_limit(layer):
    for day in ("2026-10-29", "2026-10-30", "2026-10-31"):
        _episode(layer, f"{day}T06:00:00Z")

    made = asyncio.run(diary.catch_up(StubLLM(), layer.conn, days=2))

    assert [item["date"] for item in made] == ["2026-10-29", "2026-10-30"]
    assert diary.get(layer.conn, "2026-10-31") is None


def test_catch_up_force_rewrites_recent_days(layer):
    for day in ("2026-10-29", "2026-10-30", "2026-10-31"):
        _episode(layer, f"{day}T06:00:00Z")
    asyncio.run(diary.catch_up(StubLLM("old wording"), layer.conn, days=3))

    llm = StubLLM("new wording")
    made = asyncio.run(diary.catch_up(llm, layer.conn, days=2, force=True))

    assert [item["date"] for item in made] == ["2026-10-30", "2026-10-31"]
    assert diary.get(layer.conn, "2026-10-31")["text"] == "new wording"
    assert diary.get(layer.conn, "2026-10-29")["text"] == "old wording"



def test_journal_renders_diary_before_sessions(layer, tmp_path):
    _episode(layer, "2026-10-31T06:51:00Z")
    diary.save(layer.conn, "2026-10-31", "We spoke of the archive.", model="stub")

    vault.export(layer.conn, tmp_path / "v")

    page = (tmp_path / "v/Journal/2026-10-31.md").read_text(encoding="utf-8")
    assert "## Diary" in page
    assert "We spoke of the archive." in page
    assert page.index("## Diary") < page.index("## Sessions")


def test_journal_without_diary_has_no_section(layer, tmp_path):
    _episode(layer, "2026-10-31T06:51:00Z")
    vault.export(layer.conn, tmp_path / "v")
    page = (tmp_path / "v/Journal/2026-10-31.md").read_text(encoding="utf-8")
    assert "## Diary" not in page


def test_diary_of_other_day_is_not_borrowed(layer, tmp_path):
    _episode(layer, "2026-10-31T06:51:00Z")
    _episode(layer, "2026-10-30T06:51:00Z")
    diary.save(layer.conn, "2026-10-30", "Yesterday only.", model="stub")

    vault.export(layer.conn, tmp_path / "v")

    today = (tmp_path / "v/Journal/2026-10-31.md").read_text(encoding="utf-8")
    assert "Yesterday only." not in today



def test_migration_adds_diaries_to_existing_database(tmp_path):
    path = tmp_path / "old.db"
    conn = connect(path)
    conn.execute("drop table diaries")
    conn.commit()
    conn.close()

    again = connect(path)
    try:
        names = {row[0] for row in again.execute(
            "select name from sqlite_master where type='table'"
        )}
        assert "diaries" in names
    finally:
        again.close()


def test_admin_vault_endpoint_renders(monkeypatch, tmp_path):
    monkeypatch.setenv("ARIA_VAULT", str(tmp_path / "vault"))

    response = client.post("/admin/vault", json={"days": 0})

    assert response.status_code == 200
    body = response.json()
    assert body["root"] == str(tmp_path / "vault")
    assert body["generated"] == []
    assert set(body) >= {"written", "unchanged", "skipped", "entities"}


def test_refresh_vault_generates_then_renders(monkeypatch, tmp_path, layer):
    _episode(layer, "2026-10-31T06:51:00Z")
    monkeypatch.setenv("ARIA_VAULT", str(tmp_path / "vault"))
    monkeypatch.setattr(main, "conn", layer.conn)
    monkeypatch.setattr(main, "llm", StubLLM())

    result = asyncio.run(main._refresh_vault(days=1))

    assert len(result["generated"]) == 1
    assert result["written"] >= 1
    page = (tmp_path / "vault/Journal/2026-10-31.md").read_text(encoding="utf-8")
    assert "## Diary" in page
