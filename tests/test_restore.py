import sys

import pytest

from src.backend.db import connect
from src.backend.memory import MemoryLayer
from tools import restore_snapshot


@pytest.fixture()
def snapshot(tmp_path):
    """Build a database with data and export one snapshot."""
    source = tmp_path / "source.db"
    conn = connect(source)
    layer = MemoryLayer(conn)
    layer.add_message("user", "hello there")
    layer.add_memory("the hdd is a 4TB Seagate", confirmed_by_user=True)
    folder = tmp_path / "snap"
    layer.export_jsonl(folder)
    conn.close()
    return folder


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["restore_snapshot.py", *argv])
    return restore_snapshot.main()


def _message_count(path):
    conn = connect(path)
    try:
        return conn.execute("select count(*) from messages").fetchone()[0]
    finally:
        conn.close()


def _add_message(path, text):
    conn = connect(path)
    try:
        MemoryLayer(conn).add_message("user", text)
    finally:
        conn.close()


def test_restore_into_a_new_path(monkeypatch, tmp_path, snapshot):
    target = tmp_path / "restored.db"
    code = _run(monkeypatch, "--snapshot", str(snapshot), "--db", str(target))

    assert code == 0
    assert target.exists()
    assert _message_count(target) == 1


def test_restore_refuses_to_overwrite_without_force(monkeypatch, tmp_path, snapshot):
    target = tmp_path / "aria.db"
    _add_message(target, "the current state")
    before = _message_count(target)

    code = _run(monkeypatch, "--snapshot", str(snapshot), "--db", str(target))

    assert code == 1
    assert _message_count(target) == before
    assert not (tmp_path / "aria.restoring").exists()


def test_force_restore_replaces_and_keeps_a_copy_of_the_old_db(
        monkeypatch, tmp_path, snapshot):
    target = tmp_path / "aria.db"
    _add_message(target, "data that will be replaced")
    assert _message_count(target) == 1

    snapshots = tmp_path / "snapshots"
    code = _run(monkeypatch, "--snapshot", str(snapshot), "--db", str(target),
                "--force", "--snapshots", str(snapshots))

    assert code == 0
    assert _message_count(target) == 1
    stashed = list(snapshots.glob("pre-restore-*/aria.db"))
    assert stashed, "换文件前必须留下旧库"
    assert _message_count(stashed[0]) == 1


def test_force_restore_aborts_when_counts_do_not_match(monkeypatch, tmp_path, snapshot):
    import json
    manifest = snapshot / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["counts"]["messages"] = 99
    manifest.write_text(json.dumps(data), encoding="utf-8")

    target = tmp_path / "aria.db"
    _add_message(target, "keep me")
    before = _message_count(target)

    snapshots = tmp_path / "snapshots"
    code = _run(monkeypatch, "--snapshot", str(snapshot), "--db", str(target),
                "--force", "--snapshots", str(snapshots))

    assert code == 1
    assert _message_count(target) == before
    assert not (tmp_path / "aria.restoring").exists()


def test_restore_rejects_a_folder_that_is_not_a_snapshot(monkeypatch, tmp_path):
    code = _run(monkeypatch, "--snapshot", str(tmp_path), "--db",
                str(tmp_path / "x.db"))
    assert code == 1
