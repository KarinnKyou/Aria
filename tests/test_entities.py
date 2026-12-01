
import json

import pytest

from src.backend import vault
from src.backend.db import connect
from src.backend.memory import MemoryLayer


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


@pytest.fixture()
def vault_dir(tmp_path):
    return tmp_path / "vault"


def _episode(layer, when="2026-10-31T06:51:00Z"):
    episode_id = layer.add_episode(title="Hello", summary="Master: Hello\nAria: Ready.")
    layer.conn.execute(
        "update episodes set started_at=?, ended_at=? where id=?", (when, when, episode_id)
    )
    layer.conn.commit()
    return episode_id


def _fact(layer, content, episode_id=None, **kwargs):
    message = layer.add_message("user", content)
    return layer.add_memory(content, source_msg_id=message, episode_id=episode_id, **kwargs)


def _entity(name, kind="topic", aliases=None, enabled=True):
    return {
        "name": name,
        "slug": vault.slugify(name),
        "kind": kind,
        "aliases": aliases or [],
        "enabled": enabled,
    }



def test_propose_extracts_proper_nouns_and_filenames(layer):
    _fact(layer, "The user's name is Alex.")
    _fact(layer, "The user lives in Wuhan.")
    _fact(layer, "The user uses VS Code for work.")
    _fact(layer, "The user has a file named notes.txt.")

    proposed = vault.propose_entities(layer.conn)
    names = [item["name"] for item in proposed]

    assert "Alex" in names
    assert "Wuhan" in names
    assert "VS Code" in names
    assert "notes.txt" in names
    assert "The" not in names
    assert "Aria" not in names


def test_propose_marks_filenames_as_files(layer):
    _fact(layer, "The user has a file named notes.txt.")
    proposed = {item["name"]: item for item in vault.propose_entities(layer.conn)}
    assert proposed["notes.txt"]["kind"] == "file"


def test_propose_skips_sentences_without_entities(layer):
    _fact(layer, "The user is lonely.")
    _fact(layer, "The user does not drink alcohol.")
    assert vault.propose_entities(layer.conn) == []


def test_propose_excludes_rejected_memories(layer):
    memory = _fact(layer, "The user lives in Hangzhou.")
    layer.reject_memory(memory)
    assert "Hangzhou" not in [item["name"] for item in vault.propose_entities(layer.conn)]


def test_propose_ranks_repeated_names_first(layer):
    _fact(layer, "The user lives in Wuhan.")
    _fact(layer, "The user is in Wuhan.")
    _fact(layer, "The user's name is Alex.")
    names = [item["name"] for item in vault.propose_entities(layer.conn)]
    assert names[0] == "Wuhan"


def test_slugify():
    assert vault.slugify("VS Code") == "vs-code"
    assert vault.slugify("notes.txt") == "notes-txt"
    assert vault.slugify("  ") == "entity"



def test_write_entities_does_not_overwrite(vault_dir):
    first = [_entity("Wuhan")]
    assert vault.write_entities(vault_dir, first) is True

    path = vault.entities_path(vault_dir)
    edited = json.loads(path.read_text(encoding="utf-8"))
    edited["entities"][0]["aliases"] = ["武汉"]
    path.write_text(json.dumps(edited, ensure_ascii=False), encoding="utf-8", newline="\n")

    assert vault.write_entities(vault_dir, [_entity("Alex")]) is False
    assert vault.load_entities(vault_dir)[0]["aliases"] == ["武汉"]
    assert vault.load_entities(vault_dir)[0]["name"] == "Wuhan"


def test_load_entities_tolerates_missing_and_corrupt(vault_dir):
    assert vault.load_entities(vault_dir) == []

    path = vault.entities_path(vault_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert vault.load_entities(vault_dir) == []


def test_load_entities_fills_defaults(vault_dir):
    path = vault.entities_path(vault_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"entities": [{"name": "VS Code"}]}), encoding="utf-8")

    loaded = vault.load_entities(vault_dir)
    assert loaded[0]["slug"] == "vs-code"
    assert loaded[0]["kind"] == "topic"
    assert loaded[0]["enabled"] is True
    assert loaded[0]["aliases"] == []



def test_entity_page_has_aliases_and_fact_links(layer, vault_dir):
    episode = _episode(layer)
    memory = _fact(layer, "The user lives in Wuhan.", episode)

    vault.export(layer.conn, vault_dir, entities=[_entity("Wuhan", "place", ["武汉"])])

    page = (vault_dir / "Entities/wuhan.md").read_text(encoding="utf-8")
    assert "kind: entity" in page
    assert "slug: wuhan" in page
    assert "entity_kind: place" in page
    assert "aliases: [武汉]" in page
    assert "Aliases: 武汉" in page
    assert f"[[{memory}|The user lives in Wuhan.]]" in page
    assert "[[2026-10-31|2026-10-31]]" in page


def test_fact_lists_mentions(layer, vault_dir):
    memory = _fact(layer, "The user lives in Wuhan.")
    vault.export(layer.conn, vault_dir, entities=[_entity("Wuhan")])

    page = (vault_dir / f"Facts/{memory}.md").read_text(encoding="utf-8")
    assert "- Mentions: [[wuhan|Wuhan]]" in page


def test_fact_without_entity_says_none(layer, vault_dir):
    memory = _fact(layer, "The user is lonely.")
    vault.export(layer.conn, vault_dir, entities=[_entity("Wuhan")])
    page = (vault_dir / f"Facts/{memory}.md").read_text(encoding="utf-8")
    assert "- Mentions: —" in page


def test_entity_without_rendered_fact_is_skipped(layer, vault_dir):
    memory = _fact(layer, "The user lives in Hangzhou.")
    layer.reject_memory(memory)

    vault.export(layer.conn, vault_dir, entities=[_entity("Hangzhou")])

    assert not (vault_dir / "Entities/hangzhou.md").exists()


def test_disabled_entity_is_skipped(layer, vault_dir):
    _fact(layer, "The user lives in Wuhan.")
    vault.export(layer.conn, vault_dir, entities=[_entity("Wuhan", enabled=False)])
    assert not (vault_dir / "Entities/wuhan.md").exists()


def test_export_reads_entity_table_from_vault(layer, vault_dir):
    _fact(layer, "The user lives in Wuhan.")
    vault.write_entities(vault_dir, [_entity("Wuhan", "place", ["武汉"])], force=True)

    result = vault.export(layer.conn, vault_dir)

    assert result["entities"] == 1
    assert (vault_dir / "Entities/wuhan.md").exists()


def test_mention_is_word_bounded_and_case_insensitive(layer):
    assert vault._mentions("The user lives in Wuhan.", "Wuhan")
    assert vault._mentions("the user lives in wuhan.", "Wuhan")
    assert not vault._mentions("The user lives in Hangzhou.", "Han")
    assert not vault._mentions("The user lives in Wuhan.", "Wan")


def test_entities_keep_all_links_resolvable(layer, vault_dir):
    episode = _episode(layer)
    _fact(layer, "The user lives in Wuhan.", episode)
    _fact(layer, "The user uses VS Code for work.", episode)
    _fact(layer, "The user's name is Alex.")

    vault.export(layer.conn, vault_dir, entities=[
        _entity("Wuhan", "place"), _entity("VS Code", "tool"), _entity("Alex", "person"),
    ])

    stems = {path.stem for path in vault_dir.rglob("*.md")}
    for path in vault_dir.rglob("*.md"):
        for target in vault._LINK_PATTERN.findall(path.read_text(encoding="utf-8")):
            assert target in stems, f"悬挂链接：{path.name} -> {target}"
