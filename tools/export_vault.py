
import argparse
import os
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend import vault  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Aria -> Obsidian vault")
    parser.add_argument("--vault", default=None, help="vault 根目录")
    parser.add_argument("--db", default=None, help="库路径，默认 var/aria.db")
    parser.add_argument("--dry-run", action="store_true", help="只列出将要写的文件")
    parser.add_argument("--force", action="store_true", help="覆盖被用户改过的文件")
    args = parser.parse_args()

    db_path = pathlib.Path(args.db or os.environ.get("ARIA_DB") or ROOT / "var" / "aria.db")
    if not db_path.exists():
        print(f"库不存在：{db_path}")
        return 1

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        if args.dry_run:
            files = vault.build_files(conn)
            root = vault.vault_root(args.vault)
            print(f"vault：{root}")
            print(f"将写 {len(files)} 个文件：")
            for relative in sorted(files):
                print(f"  {relative}")
            return 0

        result = vault.export(conn, args.vault, force=args.force)
    finally:
        conn.close()

    print(f"vault：{result['root']}")
    print(f"实体 {result['entities']} 个；写入 {len(result['written'])}，"
          f"未变 {len(result['unchanged'])}，跳过 {len(result['skipped'])}")
    for relative in result["skipped"]:
        print(f"  skip（用户改过或来历不明）：{relative}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
