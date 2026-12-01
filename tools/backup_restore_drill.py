
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend.db import connect, integrity_check  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402

RESTORED_TABLES = ("conversations", "messages", "episodes", "memories", "memory_events")


def _message_digest(conn: sqlite3.Connection) -> str:
    digest = hashlib.sha256()
    for row in conn.execute("select id, role, content, turn_id from messages order by id"):
        line = f"{row['id']}\t{row['role']}\t{row['content']}\t{row['turn_id'] or ''}\n"
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def _counts(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        table: conn.execute(f"select count(*) from {table}").fetchone()[0]
        for table in RESTORED_TABLES
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", default=str(ROOT / "var" / "aria.db"))
    parser.add_argument("--work", default=str(ROOT / "var" / "tmp"))
    args = parser.parse_args()

    source = pathlib.Path(args.source)
    if not source.exists():
        print(f"找不到源库：{source}")
        return 1

    work_root = pathlib.Path(args.work)
    work_root.mkdir(parents=True, exist_ok=True)
    work = pathlib.Path(tempfile.mkdtemp(prefix="backup_drill_", dir=str(work_root)))
    snapshot = work / "snapshot"
    target = work / "restored.db"
    bad = work / "corrupt.db"
    ok = True

    source_conn = connect(source)
    try:
        source_layer = MemoryLayer(source_conn)
        exported = source_layer.export_jsonl(snapshot)
        source_counts = _counts(source_conn)
        source_digest = _message_digest(source_conn)
    finally:
        source_conn.close()

    print(f"源库：{source}")
    print(f"快照：{snapshot}")
    print(f"导出：{exported['counts']}")

    restored_conn = connect(target)
    try:
        restored_layer = MemoryLayer(restored_conn)
        restored = restored_layer.restore_jsonl(snapshot)
        restored_counts = _counts(restored_conn)
        restored_digest = _message_digest(restored_conn)
        state = integrity_check(restored_conn)
    finally:
        restored_conn.close()

    if restored_counts != source_counts:
        ok = False
        print(f"FAIL 条数不一致：源 {source_counts}，恢复 {restored_counts}")
    else:
        print(f"PASS 条数一致：{restored_counts}")

    if restored_digest != source_digest:
        ok = False
        print("FAIL 消息内容哈希不一致")
    else:
        print(f"PASS 消息内容哈希一致：{source_digest[:16]}")

    if state != "ok":
        ok = False
        print(f"FAIL 恢复库完整性：{state}")
    else:
        print("PASS 恢复库完整性：ok")

    bad.write_bytes(b"this is not a sqlite database")
    try:
        connect(bad)
        ok = False
        print("FAIL 坏库竟然被接受了")
    except sqlite3.DatabaseError as exc:
        print(f"PASS 坏库被拒绝：{type(exc).__name__}")

    if ok:
        shutil.rmtree(work, ignore_errors=True)
        print("演练通过。")
        return 0

    print(f"演练失败；临时目录保留：{work}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
