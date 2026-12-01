
import json

import pytest
from fastapi.testclient import TestClient

from src.backend import main
from src.backend.db import connect
from src.backend.memory import MemoryLayer

client = TestClient(main.app)


@pytest.fixture()
def layer(tmp_path):
    return MemoryLayer(connect(tmp_path / "aria.db"))


def _seed(layer, content="The user lives in Shanghai."):
    msg = layer.add_message("user", "I live in Shanghai")
    return layer.add_memory(content, source_msg_id=msg)



def test_edit_content_supersedes_instead_of_overwriting(layer):
    old = _seed(layer)
    new = layer.edit_memory(old, content="The user lives in Beijing.")

    assert new != old
    assert layer.chain(new) == [old, new]
    assert [m["id"] for m in layer.list_memories()] == [new]
    assert layer.list_memories()[0]["content"] == "The user lives in Beijing."
    assert layer.conn.execute("select count(*) from messages").fetchone()[0] == 1


def test_edit_scalar_updates_in_place(layer):
    mem = _seed(layer)
    assert layer.edit_memory(mem, salience=0.9) == mem
    assert layer.get_memory(mem)["salience"] == 0.9
    actions = [r["action"] for r in layer.conn.execute(
        "select action from memory_events where memory_id = ?", (mem,))]
    assert "update" in actions


def test_edit_unknown_memory_raises(layer):
    with pytest.raises(ValueError):
        layer.edit_memory("mem_missing", content="x")



def test_archive_keeps_row_and_hides_from_active(layer):
    mem = _seed(layer)
    layer.archive_memory(mem)

    assert layer.get_memory(mem)["status"] == "archived"
    assert layer.list_memories(status="active") == []
    assert [m["id"] for m in layer.list_memories(status="archived")] == [mem]
    assert layer.search("Shanghai") == []


def test_reject_marks_wrong(layer):
    mem = _seed(layer)
    layer.reject_memory(mem)
    assert layer.get_memory(mem)["status"] == "rejected"
    assert layer.search("Shanghai") == []
    events = [r["action"] for r in layer.conn.execute(
        "select action from memory_events where memory_id = ?", (mem,))]
    assert "reject" in events



def test_snapshot_roundtrip(layer, tmp_path):
    _seed(layer)
    layer.add_turn_episode("hello", "hi", turn_id="turn_0001")

    folder = tmp_path / "snap"
    exported = layer.export_jsonl(folder)
    assert exported["counts"]["memories"] == 1
    assert (folder / "manifest.json").exists()
    assert json.loads((folder / "manifest.json").read_text())["counts"]["messages"] == 1

    fresh = MemoryLayer(connect(tmp_path / "restored.db"))
    restored = fresh.restore_jsonl(folder)
    assert restored["memories"] == 1
    assert fresh.list_memories()[0]["content"] == "The user lives in Shanghai."
    assert len(fresh.recent_episodes()) == 1


def test_restore_refuses_non_empty_database(layer, tmp_path):
    _seed(layer)
    folder = tmp_path / "snap"
    layer.export_jsonl(folder)
    with pytest.raises(ValueError):
        layer.restore_jsonl(folder)



def test_review_endpoints():
    created = client.post("/memories", json={
        "content": "The user is a pilot.", "confirmed_by_user": True,
    }).json()
    mem_id = created["id"]

    patched = client.patch(f"/memories/{mem_id}", json={"salience": 0.8})
    assert patched.status_code == 200

    rejected = client.post(f"/memories/{mem_id}/reject")
    assert rejected.json()["status"] == "rejected"

    deleted = client.delete(f"/memories/{mem_id}")
    assert deleted.json()["status"] == "archived"

    assert client.delete("/memories/mem_missing").status_code == 404


def test_restore_rejects_paths_outside_snapshots():
    assert client.post("/admin/restore",
                       json={"folder": "C:/Windows"}).status_code == 400
    assert client.post("/admin/restore",
                       json={"folder": "../../.."}).status_code == 400
    assert client.post("/admin/restore", json={}).status_code == 422
