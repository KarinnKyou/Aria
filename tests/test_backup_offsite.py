import sys

import pytest

from src.backend.db import connect
from src.backend.memory import MemoryLayer
from tools import backup_offsite


def _make_snapshot(root, name, files):
    folder = root / name
    folder.mkdir(parents=True)
    for filename, content in files.items():
        (folder / filename).write_text(content, encoding="utf-8")
    return folder


def _run(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["backup_offsite.py", *argv])
    return backup_offsite.main()


def test_copies_newest_snapshot_and_prunes_old_ones(monkeypatch, tmp_path):
    snapshots = tmp_path / "snapshots"
    for name in ("20260101T000000Z", "20260102T000000Z", "20260103T000000Z"):
        _make_snapshot(snapshots, name, {"messages.jsonl": name,
                                         "manifest.json": "{}"})
    offsite = tmp_path / "offsite"

    code = _run(monkeypatch, "--to", str(offsite), "--snapshots", str(snapshots),
                "--no-snapshot", "--keep", "1")

    assert code == 0
    kept = sorted(item.name for item in offsite.iterdir())
    assert kept == ["20260103T000000Z"]
    assert (offsite / "20260103T000000Z" / "messages.jsonl").read_text(
        encoding="utf-8") == "20260103T000000Z"


def test_copies_every_snapshot_file_and_reports_total(monkeypatch, tmp_path, capsys):
    snapshots = tmp_path / "snapshots"
    _make_snapshot(snapshots, "20260101T000000Z",
                   {"messages.jsonl": "a", "memories.jsonl": "bb"})
    offsite = tmp_path / "offsite"

    assert _run(monkeypatch, "--to", str(offsite), "--snapshots", str(snapshots),
                "--no-snapshot") == 0

    out = capsys.readouterr().out
    assert "哈希全部一致" in out
    assert (offsite / "20260101T000000Z" / "memories.jsonl").exists()


def test_refuses_without_a_target(monkeypatch, tmp_path, capsys):
    snapshots = tmp_path / "snapshots"
    _make_snapshot(snapshots, "20260101T000000Z", {"a": "1"})
    monkeypatch.delenv("ARIA_OFFSITE_DIR", raising=False)

    assert _run(monkeypatch, "--snapshots", str(snapshots), "--no-snapshot") == 1
    assert "没有目标目录" in capsys.readouterr().out


def test_refuses_when_there_is_no_snapshot(monkeypatch, tmp_path, capsys):
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    assert _run(monkeypatch, "--to", str(tmp_path / "offsite"),
                "--snapshots", str(snapshots), "--no-snapshot") == 1
    assert "没有可用快照" in capsys.readouterr().out


def test_warns_when_target_is_on_the_same_volume(monkeypatch, tmp_path, capsys):
    snapshots = tmp_path / "snapshots"
    _make_snapshot(snapshots, "20260101T000000Z", {"a": "1"})
    assert _run(monkeypatch, "--to", str(tmp_path / "offsite"),
                "--snapshots", str(snapshots), "--no-snapshot") == 0
    assert "同盘只能防误删" in capsys.readouterr().out


def test_takes_a_fresh_snapshot_by_default(monkeypatch, tmp_path):
    db = tmp_path / "aria.db"
    conn = connect(db)
    MemoryLayer(conn).add_message("user", "hello")
    conn.close()
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    _make_snapshot(snapshots, "20200101T000000Z", {"messages.jsonl": "old"})
    offsite = tmp_path / "offsite"

    assert _run(monkeypatch, "--to", str(offsite), "--db", str(db),
                "--snapshots", str(snapshots)) == 0

    copied = sorted(item.name for item in offsite.iterdir())
    assert len(copied) == 1
    assert copied[0] != "20200101T000000Z", "应复制新打的那份，不是旧的那份"
    assert (offsite / copied[0] / "manifest.json").exists()


def test_a_copy_that_drops_a_file_is_rejected(monkeypatch, tmp_path):
    snapshots = tmp_path / "snapshots"
    source = _make_snapshot(snapshots, "20260101T000000Z",
                            {"messages.jsonl": "a", "memories.jsonl": "b"})
    target = tmp_path / "offsite" / "20260101T000000Z"

    def lossy_copytree(src, dst, **kwargs):
        dst.mkdir(parents=True)
        (dst / "messages.jsonl").write_text("a", encoding="utf-8")

    monkeypatch.setattr(backup_offsite.shutil, "copytree", lossy_copytree)

    with pytest.raises(RuntimeError, match="目标缺文件"):
        backup_offsite.copy_and_verify(source, target)


def test_an_empty_snapshot_is_rejected(tmp_path):
    snapshots = tmp_path / "snapshots"
    source = snapshots / "20260101T000000Z"
    source.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="快照是空的"):
        backup_offsite.copy_and_verify(source, tmp_path / "offsite" / source.name)


def test_prune_keeps_zero_means_no_pruning(tmp_path):
    snapshots = tmp_path / "snapshots"
    for name in ("20260101T000000Z", "20260102T000000Z"):
        _make_snapshot(snapshots, name, {"a": "1"})
    assert backup_offsite.prune(snapshots, 0) == []
    assert len(list(snapshots.iterdir())) == 2
