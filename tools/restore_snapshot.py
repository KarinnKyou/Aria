
"""Restore the database from a snapshot.

Restore never "deletes rows and re-imports"; it **builds a new database, verifies it,
then swaps it in**. The reason is in `db/schema.sql`: `messages` carries a BEFORE DELETE
trigger, `RAISE(ABORT, 'messages is append-only')`. The original layer being immutable is
the design, not an obstacle — bypassing it to restore would hand the only original record
to an operation that may fail.

When the target database already exists (the usual disaster-recovery case), `--force` is
required, and the current database is preserved in full first: a JSONL export plus a
`VACUUM INTO` copy of the raw database, both under `var/snapshots/pre-restore-<time>/`.
That copy is the way back if the swap fails.

Usage:

    python tools/restore_snapshot.py --snapshot var/snapshots/<stamp> --db var/new.db
    python tools/restore_snapshot.py --snapshot var/snapshots/<stamp> --db var/aria.db --force

Quit Aria before `--force`: on Windows a locked database file cannot be replaced, and a
failed replace errors out and keeps the original.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sqlite3
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend.db import connect, integrity_check  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402

TABLES = ("conversations", "messages", "episodes", "memories", "memory_events")


def _sidecars(path: pathlib.Path) -> list[pathlib.Path]:
    return [pathlib.Path(str(path) + suffix) for suffix in ("-wal", "-shm")]


def _checkpoint(path: pathlib.Path) -> None:
    """Fold the WAL back into the main file, or VACUUM INTO and the later swap lose data."""
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conn.close()


def _stash_current(target: pathlib.Path, body: pathlib.Path,
                   stamp: str) -> dict:
    """Keep two full copies of the current database: JSONL (human-readable) + VACUUM INTO."""
    _checkpoint(target)
    conn = connect(target)
    try:
        layer = MemoryLayer(conn)
        exported = layer.export_jsonl(body)
    finally:
        conn.close()

    vacuumed = body / "aria.db"
    src = sqlite3.connect(f"file:{target.as_posix()}?mode=ro", uri=True)
    try:
        src.execute("vacuum into ?", (str(vacuumed),))
    finally:
        src.close()
    return {"exported": exported.get("counts", {}), "db": str(vacuumed)}


def _build_from_snapshot(snapshot: pathlib.Path, path: pathlib.Path) -> dict:
    """Build a new database at path from the snapshot; on failure delete it, not the target."""
    for leftover in (path, *_sidecars(path)):
        leftover.unlink(missing_ok=True)
    conn = connect(path)
    try:
        counts = MemoryLayer(conn).restore_jsonl(snapshot)
        state = integrity_check(conn)
    finally:
        conn.close()
    if state != "ok":
        raise RuntimeError(f"新库完整性检查失败：{state}")
    return counts


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--force", action="store_true",
                        help="目标库已存在时覆盖它；会先留一份当前库")
    parser.add_argument("--snapshots", default=str(ROOT / "var" / "snapshots"),
                        help="--force 时存放当前库快照的根目录")
    args = parser.parse_args()

    snapshot = pathlib.Path(args.snapshot)
    manifest = snapshot / "manifest.json"
    if not manifest.exists():
        print(f"不是快照目录：{snapshot}")
        return 1
    expected = json.loads(manifest.read_text(encoding="utf-8")).get("counts", {})

    target = pathlib.Path(args.db)
    occupied = target.exists() and target.stat().st_size > 0
    if occupied and not args.force:
        print(f"目标库已存在，拒绝覆盖：{target}")
        print("灾难恢复请加 --force（会先留一份当前库）；"
              "只想把快照解到别处，换一个 --db 路径。")
        return 1

    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    stash_dir = pathlib.Path(args.snapshots) / f"pre-restore-{stamp}"
    stashed = None
    if occupied:
        stash_dir.mkdir(parents=True, exist_ok=True)
        try:
            stashed = _stash_current(target, stash_dir, stamp)
        except Exception as error:  # noqa: BLE001
            print(f"无法备份当前库，放弃恢复：{error}")
            return 1
        print(f"当前库已备份到：{stash_dir}")

    staging = target.with_name(target.name + ".restoring")
    try:
        counts = _build_from_snapshot(snapshot, staging)
    except Exception as error:  # noqa: BLE001
        for leftover in (staging, *_sidecars(staging)):
            leftover.unlink(missing_ok=True)
        print(f"从快照建库失败，目标库未动：{error}")
        return 1

    mismatch = {table: (expected.get(table), counts.get(table))
                for table in TABLES
                if expected.get(table) is not None
                and expected.get(table) != counts.get(table)}
    if mismatch:
        for leftover in (staging, *_sidecars(staging)):
            leftover.unlink(missing_ok=True)
        print("导入行数与快照清单不符，目标库未动：")
        for table, (want, got) in mismatch.items():
            print(f"  {table:16} 清单 {want}  实际 {got}")
        return 1

    try:
        os.replace(staging, target)
    except OSError as error:
        print(f"替换目标库失败（多半是 Aria 还在运行）：{error}")
        print(f"新库留在：{staging}")
        return 1
    for leftover in _sidecars(target):
        leftover.unlink(missing_ok=True)

    conn = connect(target)
    try:
        state = integrity_check(conn)
    finally:
        conn.close()

    print(f"已恢复到：{target}")
    for table in TABLES:
        print(f"  {table:16} {counts.get(table, 0)}")
    print(f"完整性检查：{state}")
    if stashed:
        print(f"原库留在：{stashed['db']}")
    print("向量表是空的（派生层，不随快照走）：跑 "
          "python tools/backfill_embeddings.py 重建。")
    return 0 if state == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
