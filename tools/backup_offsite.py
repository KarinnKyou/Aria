
"""Copy a snapshot to a second disk and verify it file by file.

ADR 0010 settled on "manually copy var/snapshots to a second disk, no automatic cloud".
The trouble with manual is that it usually means never, so this turns that step into one
command — still human-triggered: no scheduling, no daemon, no network.

Default behaviour: take a fresh snapshot, copy it to the target disk, compare SHA256 per
file, then prune old copies per `--keep`.

Usage:

    setx ARIA_OFFSITE_DIR "C:\\AriaBackup"     # once
    python tools/backup_offsite.py             # every time
    python tools/backup_offsite.py --to E:\\AriaBackup --keep 14
    python tools/backup_offsite.py --no-snapshot      # move the latest, take no new one

A target on the same disk as the source only warns: the same disk guards against
deletion, not against a failed disk.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DEFAULT_KEEP = 10


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def volume_of(path: pathlib.Path) -> str:
    return os.path.splitdrive(str(path.resolve()))[0].lower()


def newest_snapshot(root: pathlib.Path) -> pathlib.Path | None:
    candidates = [item for item in root.iterdir() if item.is_dir()]
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.name)


def copy_and_verify(source: pathlib.Path, target: pathlib.Path) -> dict:
    """Copy the whole directory, then compare hashes file by file. Returns {name: size}.

    A hash mismatch raises: a copy that fails verification is more dangerous than no copy at
    all, because it looks like one.
    """
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)

    copied: dict[str, int] = {}
    for item in sorted(source.rglob("*")):
        if not item.is_file():
            continue
        mirror = target / item.relative_to(source)
        if not mirror.exists():
            raise RuntimeError(f"目标缺文件：{mirror}")
        if sha256(item) != sha256(mirror):
            raise RuntimeError(f"哈希不一致：{mirror}")
        copied[str(item.relative_to(source))] = item.stat().st_size
    if not copied:
        raise RuntimeError(f"快照是空的：{source}")
    return copied


def prune(root: pathlib.Path, keep: int) -> list[str]:
    if keep <= 0:
        return []
    folders = sorted((item for item in root.iterdir() if item.is_dir()),
                     key=lambda item: item.name, reverse=True)
    removed: list[str] = []
    for folder in folders[keep:]:
        shutil.rmtree(folder, ignore_errors=True)
        removed.append(folder.name)
    return removed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--to", default=os.environ.get("ARIA_OFFSITE_DIR", ""),
                        help="目标目录；不填则读 ARIA_OFFSITE_DIR")
    parser.add_argument("--db", default=str(ROOT / "var" / "aria.db"))
    parser.add_argument("--snapshots", default=str(ROOT / "var" / "snapshots"))
    parser.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    parser.add_argument("--no-snapshot", action="store_true",
                        help="只搬最近一份，不新打快照")
    args = parser.parse_args()

    if not args.to:
        print("没有目标目录：用 --to 指定，或先设 ARIA_OFFSITE_DIR。")
        print('例：setx ARIA_OFFSITE_DIR "C:\\\\AriaBackup"')
        return 1
    target_root = pathlib.Path(args.to)
    snapshots_root = pathlib.Path(args.snapshots)

    if volume_of(target_root) == volume_of(snapshots_root):
        print(f"警告：目标与快照同在 {volume_of(target_root) or '?'} 盘。"
              "同盘只能防误删，防不了盘坏。")

    latest = None
    if not args.no_snapshot:
        from src.backend import maintenance
        from src.backend.db import connect
        from src.backend.memory import MemoryLayer

        conn = connect(pathlib.Path(args.db))
        try:
            shot = maintenance.snapshot(MemoryLayer(conn), snapshots_root)
        finally:
            conn.close()
        latest = pathlib.Path(shot["folder"])
        print(f"新快照：{latest.name}  行数 {shot['counts']}")
    else:
        latest = newest_snapshot(snapshots_root)
        if latest is None:
            print(f"没有可用快照：{snapshots_root}")
            return 1
        print(f"使用最近快照：{latest.name}")

    target_root.mkdir(parents=True, exist_ok=True)
    destination = target_root / latest.name
    try:
        copied = copy_and_verify(latest, destination)
    except Exception as error:  # noqa: BLE001
        print(f"复制失败，副本不可信：{error}")
        return 1

    total = sum(copied.values())
    print(f"已复制到：{destination}")
    for name, size in copied.items():
        print(f"  {name:24} {size:>10,} 字节")
    print(f"  合计 {total:,} 字节，{len(copied)} 个文件，哈希全部一致")

    removed = prune(target_root, args.keep)
    if removed:
        print(f"清理旧副本（保留 {args.keep} 份）：{', '.join(removed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
