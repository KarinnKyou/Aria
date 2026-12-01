
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend.db import connect  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(ROOT / "var" / "aria.db"))
    args = parser.parse_args()

    path = pathlib.Path(args.db)
    if not path.exists():
        print(f"找不到数据库：{path}")
        return 1

    conn = connect(path)
    try:
        layer = MemoryLayer(conn)
        conflicts = layer.conflicts()
    finally:
        conn.close()

    if not conflicts:
        print("没有发现同一属性多值的情况。")
        return 0

    for conflict in conflicts:
        print(f"[{conflict['attribute']}] {', '.join(conflict['values'])}")
        for item in conflict["memories"]:
            print(f"  {item['id']}  {item['content']}")
    print("\n只报告，不自动改。是矛盾还是不同状态，需要人判断。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
