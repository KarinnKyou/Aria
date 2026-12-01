
import argparse
import os
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend import vault  # noqa: E402


def _db_path(value):
    return pathlib.Path(value or os.environ.get("ARIA_DB") or ROOT / "var" / "aria.db")


def _show(root, items):
    if not items:
        print("实体表为空。")
        return
    print(f"{'name':<20} {'slug':<20} {'kind':<8} {'enabled':<8} aliases")
    for item in items:
        aliases = ", ".join(item["aliases"])
        print(f"{item['name']:<20} {item['slug']:<20} {item['kind']:<8} "
              f"{str(item['enabled']):<8} {aliases}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Aria 实体表提议")
    parser.add_argument("--vault", default=None, help="vault 根目录")
    parser.add_argument("--db", default=None, help="库路径，默认 var/aria.db")
    parser.add_argument("--force", action="store_true", help="覆盖现有实体表")
    parser.add_argument("--show", action="store_true", help="只显示现有表")
    args = parser.parse_args()

    root = vault.vault_root(args.vault)

    if args.show:
        print(f"实体表：{vault.entities_path(root)}")
        _show(root, vault.load_entities(root))
        return 0

    db_path = _db_path(args.db)
    if not db_path.exists():
        print(f"库不存在：{db_path}")
        return 1

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        proposed = vault.propose_entities(conn)
    finally:
        conn.close()

    path = vault.entities_path(root)
    if path.exists() and not args.force:
        print(f"实体表已存在，未改动：{path}")
        print("要重写加 --force（会丢掉你改过的别名与开关）。")
        _show(root, vault.load_entities(root))
        return 0

    vault.write_entities(root, proposed, force=True)
    print(f"已写：{path}")
    _show(root, proposed)
    print()
    print("下一步：加中文 aliases、关掉不想看到的条目、或直接跑 tools\\export_vault.py。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
