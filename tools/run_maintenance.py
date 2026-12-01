
import argparse
import asyncio
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backend import maintenance, vault  # noqa: E402
from src.backend.db import connect  # noqa: E402
from src.backend.llm import LlamaLLM  # noqa: E402
from src.backend.memory import MemoryLayer  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="手动执行一次每日维护")
    parser.add_argument("--db", default=None, help="库路径，默认 var/aria.db")
    parser.add_argument("--no-vault", action="store_true", help="跳过 vault 刷新")
    parser.add_argument("--vault", default=None, help="vault 根目录")
    parser.add_argument("--keep-days", type=float, default=None, help="语音保留天数")
    parser.add_argument("--keep-snapshots", type=int,
                        default=maintenance.DEFAULT_KEEP_SNAPSHOTS,
                        help="快照保留份数")
    args = parser.parse_args()

    db_path = pathlib.Path(args.db or os.environ.get("ARIA_DB")
                           or ROOT / "var" / "aria.db")
    if not db_path.exists():
        print(f"库不存在：{db_path}")
        return 1

    layer = MemoryLayer(connect(db_path))
    vault_root = None
    if not args.no_vault:
        vault_root = pathlib.Path(args.vault) if args.vault else vault.vault_root()

    print(f"库：{db_path}")
    print(f"快照根：{ROOT / 'var' / 'snapshots'}  保留 {args.keep_snapshots} 份")
    print(f"语音：保留 {args.keep_days if args.keep_days is not None else '默认'} 天")
    print(f"vault：{vault_root or '跳过'}")
    print()

    result = asyncio.run(maintenance.run_once(
        layer, LlamaLLM(),
        snapshot_root=ROOT / "var" / "snapshots",
        vault_root=vault_root,
        keep_days=args.keep_days,
        keep_snapshots=args.keep_snapshots,
    ))

    for key, value in result.items():
        print(f"{key}: {value}")

    return 0 if "snapshot_error" not in result else 1


if __name__ == "__main__":
    raise SystemExit(main())
