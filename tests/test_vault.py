
import json
import pathlib
import re

import pytest

from src.backend import vault
from src.backend.db import connect
from src.backend.memory import MemoryLayer

_LINK = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


@pytest.fixture()
def vault_dir(tmp_path):
    return tmp_path / "vault"


def _episode(layer, when, title="Hello", summary="Master: Hello\nAria: Ready."):
    episode_id = layer.add_episode(title=title, summary=summary)
    layer.conn.execute(
        "update episodes set started_at=?, ended_at=? where id=?", (when, when, episode_id)
    )
    layer.conn.commit()
    return episode_id


def _fact(layer, content, episode_id=None, **kwargs):
    message = layer.add_message("user", content)
    return layer.add_memory(content, source_msg_id=message, episode_id=episode_id, **kwargs)


def _read(root, relative):
    return (root / relative).read_text(encoding="utf-8")


def test_episodes_do_not_get_a_facts_page(layer, vault_dir):
    """Episodes already appear under Sessions in the diary and must not pose as fact pages.

    Facts/ used to collect every memory: 356 of 372 rows were episodes while the frontmatter
    still asserted kind: fact, so every page contradicted itself and the vault could not be
    read.
    """
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    message = layer.add_message("user", "Master: I would say. / Aria: what?")
    episode_memory = layer.add_memory(
        "Master: I would say. / Aria: what?", kind="episode",
        source_msg_id=message, episode_id=episode)

    result = vault.export(layer.conn, vault_dir)

    written = result["written"]
    assert any(path.startswith("Journal/") for path in written)
    assert not any(episode_memory in path for path in written), written
    assert not (vault_dir / "Facts" / f"{episode_memory}.md").exists()


def test_fact_pages_state_their_real_kind(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    fact = _fact(layer, "The user's name is Kai.", episode)
    message = layer.add_message("user", "I like tea")
    preference = layer.add_memory("The user likes tea.", kind="preference",
                                  source_msg_id=message)

    vault.export(layer.conn, vault_dir)

    assert "kind: fact" in _read(vault_dir, f"Facts/{fact}.md")
    assert "kind: preference" in _read(vault_dir, f"Facts/{preference}.md")
    assert "Kind: preference" in _read(vault_dir, f"Facts/{preference}.md")



def _stems(root):
    return {path.stem for path in root.rglob("*.md")}


def _all_links(root):
    found = []
    for path in root.rglob("*.md"):
        found.extend(_LINK.findall(path.read_text(encoding="utf-8")))
    return found



def test_writes_journal_and_fact_pages(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    memory = _fact(layer, "The user's name is Kai.", episode)

    result = vault.export(layer.conn, vault_dir)

    assert result["written"] == [f"Facts/{memory}.md", "Journal/2026-10-29.md"]
    assert result["skipped"] == []

    journal = _read(vault_dir, "Journal/2026-10-29.md")
    assert "aria: true" in journal
    assert "derived: true" in journal
    assert f"generator: {vault.GENERATOR}" in journal
    assert "kind: journal" in journal
    assert "date: 2026-10-29" in journal
    assert "sessions: 1" in journal
    from src.backend import clock
    stamp = clock.local_stamp("2026-10-29T06:54:07Z", "%H:%M")
    assert stamp, "UTC 时间戳解析失败了"
    assert f"### {stamp} · Hello" in journal
    if stamp != "06:54":
        assert "### 06:54 · Hello" not in journal, "UTC 被当成本地时间渲染了"
    assert "> Master: Hello" in journal
    assert f"[[{memory}|The user's name is Kai.]]" in journal

    fact = _read(vault_dir, f"Facts/{memory}.md")
    assert f"memory_id: {memory}" in fact
    assert "state: active" in fact
    assert re.search(r"^recorded: \d{4}-\d{2}-\d{2}$", fact, re.MULTILINE)
    assert "Session: [[2026-10-29|2026-10-29]]" in fact
    assert fact.startswith("---\n")


def test_frontmatter_is_closed_and_scalar(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    memory = _fact(layer, "The user prefers tea.", episode)
    vault.export(layer.conn, vault_dir)

    text = _read(vault_dir, f"Facts/{memory}.md")
    block = text.split("---")[1]
    for line in block.strip().splitlines():
        assert ": " in line, line


def test_manifest_is_written(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    _fact(layer, "The user has a cat.", episode)
    vault.export(layer.conn, vault_dir)

    data = json.loads(_read(vault_dir, ".aria/manifest.json"))
    assert data["generator"] == vault.GENERATOR
    assert len(data["files"]) == 2


def test_no_recorded_section_without_facts(layer, vault_dir):
    _episode(layer, "2026-10-29T06:54:07Z")
    vault.export(layer.conn, vault_dir)
    assert "## Recorded" not in _read(vault_dir, "Journal/2026-10-29.md")


def test_fact_without_episode_has_no_session_link(layer, vault_dir):
    memory = _fact(layer, "The user is learning Rust.")
    vault.export(layer.conn, vault_dir)

    fact = _read(vault_dir, f"Facts/{memory}.md")
    assert "- Session: —" in fact
    assert "[[None" not in fact



def test_rejected_memory_is_not_rendered(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    memory = _fact(layer, "The user lives in Hangzhou.", episode)
    layer.reject_memory(memory)

    vault.export(layer.conn, vault_dir)

    assert not (vault_dir / f"Facts/{memory}.md").exists()
    journal = _read(vault_dir, "Journal/2026-10-29.md")
    assert "Hangzhou" not in journal
    assert "## Recorded" not in journal


def test_superseded_chain_links_both_directions(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    old = _fact(layer, "The user lives in Wuhan.", episode)
    new = _fact(layer, "The user lives in Hangzhou.", episode, supersedes=old)

    vault.export(layer.conn, vault_dir)

    old_page = _read(vault_dir, f"Facts/{old}.md")
    new_page = _read(vault_dir, f"Facts/{new}.md")
    assert "state: superseded" in old_page
    assert f"Replaced by: [[{new}|The user lives in Hangzhou.]]" in old_page
    assert f"Replaces: [[{old}|The user lives in Wuhan.]]" in new_page
    assert "- Replaces: —" in old_page


def test_superseded_by_rejected_memory_says_not_published(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    old = _fact(layer, "The user lives in Wuhan.", episode)
    new = _fact(layer, "The user lives in Hangzhou.", episode, supersedes=old)
    layer.reject_memory(new)

    vault.export(layer.conn, vault_dir)

    page = _read(vault_dir, f"Facts/{old}.md")
    assert "state: superseded" in page
    assert "- Replaced by: — (successor not published)" in page
    assert not (vault_dir / f"Facts/{new}.md").exists()


def test_archived_memory_is_not_rendered(layer, vault_dir):
    memory = _fact(layer, "The user drives a Toyota.")
    layer.archive_memory(memory)
    vault.export(layer.conn, vault_dir)
    assert not (vault_dir / f"Facts/{memory}.md").exists()



def test_every_wikilink_resolves(layer, vault_dir):
    first = _episode(layer, "2026-10-29T06:54:07Z", title="Hello")
    second = _episode(layer, "2026-10-31T08:00:00Z", title="Later")
    one = _fact(layer, "The user's name is Kai.", first)
    _fact(layer, "The user is in Wuhan.", second)
    _fact(layer, "The user is in Hangzhou.", second, supersedes=_fact(
        layer, "The user lives in Wuhan.", first
    ))
    assert one

    vault.export(layer.conn, vault_dir)

    stems = _stems(vault_dir)
    for target in _all_links(vault_dir):
        assert target in stems, f"悬挂链接：{target}"


def test_day_navigation_only_between_existing_days(layer, vault_dir):
    _episode(layer, "2026-10-29T06:54:07Z")
    _episode(layer, "2026-10-31T08:00:00Z")

    vault.export(layer.conn, vault_dir)

    early = _read(vault_dir, "Journal/2026-10-29.md")
    late = _read(vault_dir, "Journal/2026-10-31.md")
    assert "[[2026-10-31|" in early
    assert "← " not in early
    assert "[[2026-10-29|" in late
    assert "→ " not in late
    assert "2026-10-30" not in early


def test_code_fence_in_summary_cannot_break_layout(layer, vault_dir):
    _episode(
        layer, "2026-10-29T06:54:07Z",
        summary="Master: show me\nAria: ```python\nprint(1)\n```",
    )
    vault.export(layer.conn, vault_dir)

    journal = _read(vault_dir, "Journal/2026-10-29.md")
    assert "\\```" in journal
    assert "```" not in journal.replace("\\```", "")



def test_second_run_rewrites_nothing(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    _fact(layer, "The user's name is Kai.", episode)

    vault.export(layer.conn, vault_dir)
    again = vault.export(layer.conn, vault_dir)

    assert again["written"] == []
    assert again["skipped"] == []
    assert len(again["unchanged"]) == len(again["files"])


def test_user_edit_is_skipped_and_preserved(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    _fact(layer, "The user's name is Kai.", episode)
    vault.export(layer.conn, vault_dir)

    journal_path = vault_dir / "Journal/2026-10-29.md"
    edited = journal_path.read_text(encoding="utf-8") + "\nmy own note\n"
    journal_path.write_text(edited, encoding="utf-8", newline="\n")

    _fact(layer, "The user is in Shanghai.", episode)
    result = vault.export(layer.conn, vault_dir)

    assert "Journal/2026-10-29.md" in result["skipped"]
    assert "my own note" in journal_path.read_text(encoding="utf-8")


def test_force_overwrites_user_edit(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    _fact(layer, "The user's name is Kai.", episode)
    vault.export(layer.conn, vault_dir)

    journal_path = vault_dir / "Journal/2026-10-29.md"
    journal_path.write_text("scratch\n", encoding="utf-8", newline="\n")

    vault.export(layer.conn, vault_dir, force=True)
    assert "scratch" not in journal_path.read_text(encoding="utf-8")


def test_unknown_existing_file_is_not_clobbered(layer, vault_dir):
    journal_path = vault_dir / "Journal/2026-10-29.md"
    journal_path.parent.mkdir(parents=True)
    journal_path.write_text("handwritten\n", encoding="utf-8", newline="\n")

    _episode(layer, "2026-10-29T06:54:07Z")
    result = vault.export(layer.conn, vault_dir)

    assert "Journal/2026-10-29.md" in result["skipped"]
    assert journal_path.read_text(encoding="utf-8") == "handwritten\n"



def test_export_does_not_write_the_database(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    _fact(layer, "The user's name is Kai.", episode)
    before = _read_digest(layer)

    vault.export(layer.conn, vault_dir)

    assert _read_digest(layer) == before


def _read_digest(layer):
    rows = []
    for table in ("memories", "episodes", "messages"):
        rows.append((table, layer.conn.execute(f"select count(*) from {table}").fetchone()[0]))
    return rows


def test_one_unwritable_file_does_not_stop_the_rest(layer, vault_dir):
    episode = _episode(layer, "2026-10-29T06:54:07Z")
    _fact(layer, "The user's name is Kai.", episode)
    (vault_dir / "Journal/2026-10-29.md").mkdir(parents=True)

    result = vault.export(layer.conn, vault_dir)

    assert result["failed"]
    assert result["failed"][0]["path"] == "Journal/2026-10-29.md"
    assert any(rel.startswith("Facts/") for rel in result["written"])


def test_vault_root_honours_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("ARIA_VAULT", str(tmp_path / "from-env"))
    assert vault.vault_root() == pathlib.Path(tmp_path / "from-env")
    assert vault.vault_root(tmp_path / "explicit") == pathlib.Path(tmp_path / "explicit")
